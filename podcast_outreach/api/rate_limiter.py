"""
Rate Limiter Configuration using SlowAPI

Provides rate limiting for API endpoints to prevent abuse and bot attacks.
Uses in-memory storage (suitable for single-instance deployments on Render).
"""

from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi import Request
from fastapi.responses import JSONResponse
import logging

logger = logging.getLogger(__name__)

# Create limiter instance with in-memory storage
# Key function uses remote address (IP) to identify clients
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["100/minute"],  # Global default rate limit
    storage_uri="memory://",  # In-memory storage (no Redis needed)
    headers_enabled=True,  # Add X-RateLimit-* headers to responses
)


def get_real_ip(request: Request) -> str:
    """
    Get the real client IP, accounting for proxies (Render, Cloudflare, etc.)

    Checks in order:
    1. X-Forwarded-For (most proxies)
    2. X-Real-IP (nginx)
    3. request.client.host (direct connection)
    """
    # Check X-Forwarded-For header (proxy/CDN)
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # Take the first IP (client IP)
        return forwarded_for.split(",")[0].strip()

    # Check X-Real-IP header (nginx)
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()

    # Fall back to direct connection IP
    if request.client:
        return request.client.host

    return "unknown"


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    """
    Custom handler for rate limit exceeded errors.
    Logs the event and returns a user-friendly error message.
    """
    client_ip = get_real_ip(request)
    path = request.url.path

    logger.warning(
        f"Rate limit exceeded for IP {client_ip} on path {path}. "
        f"Limit: {exc.detail}"
    )

    return JSONResponse(
        status_code=429,
        content={
            "error": "rate_limit_exceeded",
            "message": "Too many requests. Please slow down and try again later.",
            "retry_after": "60 seconds"
        },
        headers={
            "Retry-After": "60"
        }
    )
