"""
Database queries for IP ban management.

Used by:
- IPBanMiddleware (checking if IP is banned)
- Admin endpoints (managing bans)
- Scheduled cleanup tasks (removing expired bans)
"""

import logging
import json
from typing import List, Dict, Optional, Any
from datetime import datetime, timedelta, timezone
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)


async def get_active_banned_ips() -> List[Dict[str, Any]]:
    """
    Get all currently active IP bans.

    Returns:
        List of banned IP records with active bans (not expired, is_active=true)

    Used by: IPBanMiddleware cache refresh
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        now = datetime.now(timezone.utc)

        # Get bans that are:
        # 1. is_active = true
        # 2. Either permanent (expires_at IS NULL) OR not yet expired
        rows = await conn.fetch("""
            SELECT
                ip_address,
                reason,
                banned_at,
                banned_by,
                expires_at,
                ban_type,
                metadata
            FROM banned_ips
            WHERE is_active = TRUE
                AND (expires_at IS NULL OR expires_at > $1)
            ORDER BY banned_at DESC
        """, now)

        return [dict(row) for row in rows]


async def is_ip_banned(ip_address: str) -> bool:
    """
    Check if a specific IP is currently banned.

    Args:
        ip_address: IP address to check

    Returns:
        True if IP is banned, False otherwise

    Note: Most code should use get_active_banned_ips() with caching instead.
    This is for one-off checks.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        now = datetime.now(timezone.utc)

        row = await conn.fetchrow("""
            SELECT ip_address
            FROM banned_ips
            WHERE ip_address = $1
                AND is_active = TRUE
                AND (expires_at IS NULL OR expires_at > $2)
            LIMIT 1
        """, ip_address, now)

        return row is not None


async def ban_ip(
    ip_address: str,
    reason: str,
    banned_by: Optional[int] = None,
    ban_type: str = 'permanent',
    duration_hours: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Ban an IP address.

    Args:
        ip_address: IP to ban
        reason: Reason for ban (shown to admins, not to user)
        banned_by: person_id of admin who created the ban (None for system)
        ban_type: 'permanent' or 'temporary'
        duration_hours: For temporary bans, how many hours until expiry
        metadata: Additional context (attack type, request count, etc.)

    Returns:
        Created ban record

    Raises:
        Exception if IP already banned
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Check if already banned
        existing = await conn.fetchrow("""
            SELECT ip_address
            FROM banned_ips
            WHERE ip_address = $1 AND is_active = TRUE
        """, ip_address)

        if existing:
            raise ValueError(f"IP {ip_address} is already banned")

        # Calculate expiry for temporary bans
        expires_at = None
        if ban_type == 'temporary' and duration_hours:
            expires_at = datetime.now(timezone.utc) + timedelta(hours=duration_hours)

        # Convert metadata dict to JSON string for JSONB column
        metadata_json = json.dumps(metadata or {})

        # Insert ban record
        row = await conn.fetchrow("""
            INSERT INTO banned_ips (
                ip_address,
                reason,
                banned_by,
                ban_type,
                expires_at,
                metadata
            ) VALUES ($1, $2, $3, $4, $5, $6::jsonb)
            RETURNING *
        """, ip_address, reason, banned_by, ban_type, expires_at, metadata_json)

        logger.warning(
            f"IP banned: {ip_address} | Reason: {reason} | "
            f"Type: {ban_type} | Expires: {expires_at}"
        )

        return dict(row)


async def unban_ip(ip_address: str, unbanned_by: Optional[int] = None) -> bool:
    """
    Remove a ban (set is_active = false).

    Args:
        ip_address: IP to unban
        unbanned_by: person_id of admin who lifted the ban

    Returns:
        True if ban was lifted, False if IP wasn't banned

    Note: Preserves ban record for audit trail (doesn't delete)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        result = await conn.execute("""
            UPDATE banned_ips
            SET is_active = FALSE,
                updated_at = NOW()
            WHERE ip_address = $1
                AND is_active = TRUE
            RETURNING ip_address
        """, ip_address)

        # result is like "UPDATE 1" or "UPDATE 0"
        rows_updated = int(result.split()[-1])

        if rows_updated > 0:
            logger.info(f"IP unbanned: {ip_address} | Unbanned by: {unbanned_by or 'system'}")
            return True

        return False


async def cleanup_expired_bans() -> int:
    """
    Deactivate expired temporary bans.

    Returns:
        Number of bans cleaned up

    Should be run periodically (e.g., every hour) by scheduled task.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        now = datetime.now(timezone.utc)

        result = await conn.execute("""
            UPDATE banned_ips
            SET is_active = FALSE,
                updated_at = NOW()
            WHERE is_active = TRUE
                AND expires_at IS NOT NULL
                AND expires_at <= $1
        """, now)

        rows_updated = int(result.split()[-1])

        if rows_updated > 0:
            logger.info(f"Cleaned up {rows_updated} expired IP bans")

        return rows_updated


async def get_all_banned_ips(
    include_inactive: bool = False,
    limit: int = 100,
    offset: int = 0
) -> List[Dict[str, Any]]:
    """
    Get all banned IPs (for admin UI).

    Args:
        include_inactive: Include inactive/expired bans
        limit: Max results to return
        offset: Pagination offset

    Returns:
        List of ban records with metadata
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        query = """
            SELECT
                b.ip_address,
                b.reason,
                b.banned_at,
                b.banned_by,
                b.expires_at,
                b.ban_type,
                b.is_active,
                b.metadata,
                b.created_at,
                b.updated_at,
                p.full_name as banned_by_name
            FROM banned_ips b
            LEFT JOIN people p ON b.banned_by = p.person_id
        """

        if not include_inactive:
            query += " WHERE b.is_active = TRUE"

        query += " ORDER BY b.banned_at DESC LIMIT $1 OFFSET $2"

        rows = await conn.fetch(query, limit, offset)

        return [dict(row) for row in rows]


async def get_ban_stats() -> Dict[str, int]:
    """
    Get statistics about IP bans (for admin dashboard).

    Returns:
        Dictionary with ban counts by type and status
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        now = datetime.now(timezone.utc)

        row = await conn.fetchrow("""
            SELECT
                COUNT(*) as total_bans,
                COUNT(*) FILTER (WHERE is_active = TRUE) as active_bans,
                COUNT(*) FILTER (WHERE is_active = TRUE AND ban_type = 'permanent') as permanent_bans,
                COUNT(*) FILTER (WHERE is_active = TRUE AND ban_type = 'temporary') as temporary_bans,
                COUNT(*) FILTER (
                    WHERE is_active = TRUE
                    AND ban_type = 'temporary'
                    AND expires_at IS NOT NULL
                    AND expires_at <= $1
                ) as expired_but_not_cleaned
            FROM banned_ips
        """, now)

        return dict(row)
