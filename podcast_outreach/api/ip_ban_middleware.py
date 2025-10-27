"""
IP Ban Middleware

CRITICAL: This middleware MUST run FIRST (before rate limiter, session, auth, etc.)
to block banned IPs immediately without consuming server resources.

Supports both hardcoded IPs (for emergency bans) and database-backed bans.
"""

import logging
from typing import Set, Optional
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
import asyncio
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Emergency hardcoded banned IPs (for immediate blocking without database)
# Use this for active attacks that need instant blocking
HARDCODED_BANNED_IPS: Set[str] = {
    "165.231.183.16",  # Bot attack 2025-10-26 - massive registration spam
}


class IPBanMiddleware(BaseHTTPMiddleware):
    """
    Lightweight middleware that blocks banned IPs before any other processing.

    Features:
    - Checks hardcoded emergency bans (instant, no database)
    - Checks database-backed bans (for admin-managed bans)
    - Minimal logging to prevent spam
    - Fast path: returns 403 immediately without processing request
    - Caches database results to avoid query on every request
    - Exempts static files from IP checks (performance optimization)
    """

    # Paths that should bypass IP ban checks (static assets, health checks)
    EXEMPT_PATHS = {'/static/', '/api-status', '/health'}

    def __init__(self, app):
        super().__init__(app)
        self._db_banned_ips_cache: Set[str] = set()
        self._cache_last_updated: Optional[datetime] = None
        self._cache_ttl_seconds = 120  # Refresh database bans every 120 seconds (reduced frequency)
        self._db_check_enabled = False  # Will be enabled after first successful DB query
        self._is_warming_up = True  # Skip DB checks during initial warmup

        logger.info(f"IPBanMiddleware initialized with {len(HARDCODED_BANNED_IPS)} hardcoded banned IPs")

    async def dispatch(self, request: Request, call_next):
        """
        Check if IP is banned and block if necessary.
        Runs before ALL other middleware and processing.
        """
        # Fast path: Skip IP checks for static files and health endpoints
        if self._is_exempt_path(request.url.path):
            return await call_next(request)

        # Get client IP (handle proxies)
        client_ip = self._get_client_ip(request)

        if not client_ip or client_ip == "unknown":
            # Can't determine IP, allow through (logged elsewhere)
            return await call_next(request)

        # Check hardcoded bans first (fastest, no database)
        if client_ip in HARDCODED_BANNED_IPS:
            # Don't log at WARNING level for known attackers - reduces spam
            logger.debug(f"Blocked hardcoded banned IP: {client_ip}")
            return self._create_ban_response(client_ip, "permanent")

        # Check database bans (with caching)
        # Skip DB checks during initial warmup to prevent blocking first requests
        if not self._is_warming_up and await self._is_ip_banned_in_db(client_ip):
            logger.debug(f"Blocked database banned IP: {client_ip}")
            return self._create_ban_response(client_ip, "database")

        # IP is not banned, proceed with request
        return await call_next(request)

    def _is_exempt_path(self, path: str) -> bool:
        """
        Check if the request path should be exempted from IP ban checks.

        Exempts:
        - Static files (/static/*)
        - Health checks (/health, /api-status)

        This improves performance for high-frequency, low-risk requests.
        """
        for exempt_path in self.EXEMPT_PATHS:
            if path.startswith(exempt_path):
                return True
        return False

    def _get_client_ip(self, request: Request) -> str:
        """
        Get real client IP accounting for proxies (Render, Cloudflare, etc.)

        Checks in order:
        1. X-Forwarded-For (most proxies/CDNs)
        2. X-Real-IP (nginx)
        3. request.client.host (direct connection)
        """
        # Check X-Forwarded-For header (proxy/CDN)
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            # Take the first IP (original client IP)
            return forwarded_for.split(",")[0].strip()

        # Check X-Real-IP header (nginx)
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()

        # Fall back to direct connection IP
        if request.client:
            return request.client.host

        return "unknown"

    async def _is_ip_banned_in_db(self, ip: str) -> bool:
        """
        Check if IP is banned in database (with caching).

        Cache is refreshed every 60 seconds to balance:
        - Performance (no DB query on every request)
        - Freshness (new bans take effect within 60 seconds)
        """
        # Check if cache needs refresh
        now = datetime.now(timezone.utc)
        cache_is_stale = (
            self._cache_last_updated is None or
            (now - self._cache_last_updated).total_seconds() > self._cache_ttl_seconds
        )

        if cache_is_stale:
            await self._refresh_db_ban_cache()

        # Return cached result
        return ip in self._db_banned_ips_cache

    async def _refresh_db_ban_cache(self):
        """Refresh the banned IPs cache from database."""
        try:
            # Import here to avoid circular imports
            from podcast_outreach.database.queries import banned_ips_queries

            # Get active bans from database
            active_bans = await banned_ips_queries.get_active_banned_ips()

            # Update cache
            self._db_banned_ips_cache = set(ban['ip_address'] for ban in active_bans)
            self._cache_last_updated = datetime.now(timezone.utc)
            self._db_check_enabled = True
            self._is_warming_up = False  # Warmup complete

            if active_bans:
                logger.info(f"Refreshed IP ban cache: {len(active_bans)} active bans")
            else:
                logger.debug("IP ban cache refreshed: no active bans")

        except ImportError:
            # banned_ips_queries doesn't exist yet - table not migrated
            if not self._db_check_enabled:
                logger.info("Database-backed IP bans not yet available (table not migrated)")
            self._db_check_enabled = False
            self._is_warming_up = False  # Skip warmup if table doesn't exist
        except Exception as e:
            # Database error - log but don't crash
            # Fall back to hardcoded bans only
            logger.warning(f"Error refreshing IP ban cache (will retry): {e}")
            self._db_check_enabled = False
            # Don't set _is_warming_up = False here, allow retry on next cache refresh

    def _create_ban_response(self, ip: str, ban_source: str) -> JSONResponse:
        """
        Create standardized response for banned IPs.

        Returns 403 Forbidden with minimal information.
        Does NOT reveal ban details to attacker.
        """
        return JSONResponse(
            status_code=403,
            content={"detail": "Access denied"},
            headers={
                "X-Banned": "true",
                "X-Ban-Source": ban_source,
                # Don't include IP in response (security)
            }
        )


# Global function to add an emergency ban at runtime (without restart)
async def add_emergency_ban(ip: str):
    """
    Add an IP to the hardcoded emergency ban list at runtime.

    Usage: For active attacks that need immediate blocking.
    Note: This only affects the current process. For persistent bans, use database.
    """
    HARDCODED_BANNED_IPS.add(ip)
    logger.warning(f"Added emergency ban for IP: {ip}")


async def remove_emergency_ban(ip: str):
    """Remove an IP from the hardcoded emergency ban list."""
    if ip in HARDCODED_BANNED_IPS:
        HARDCODED_BANNED_IPS.discard(ip)
        logger.info(f"Removed emergency ban for IP: {ip}")
