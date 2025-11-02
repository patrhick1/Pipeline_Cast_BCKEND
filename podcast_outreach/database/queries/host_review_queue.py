"""
Database queries for the Host Name Review Queue.

This module provides specialized queries for fetching and prioritizing
media records that need manual host name review to unblock vetting.
"""

import logging
import json
from typing import Dict, List, Any, Optional
from uuid import UUID

from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)


async def get_queue_stats() -> Dict[str, Any]:
    """
    Get overall statistics for the host review queue.

    Returns:
        Dict with total counts by plan type
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        stats = await conn.fetchrow("""
            SELECT
                COUNT(DISTINCT cmd.id) as total_pending,
                COUNT(DISTINCT cmd.id) FILTER (WHERE cp.plan_type = 'paid_premium') as premium_count,
                COUNT(DISTINCT cmd.id) FILTER (WHERE cp.plan_type = 'paid_basic') as basic_count,
                COUNT(DISTINCT cmd.id) FILTER (WHERE cp.plan_type = 'free') as free_count,
                COUNT(DISTINCT c.campaign_id) as affected_campaigns
            FROM campaign_media_discoveries cmd
            JOIN media m ON cmd.media_id = m.media_id
            JOIN campaigns c ON cmd.campaign_id = c.campaign_id
            JOIN client_profiles cp ON c.person_id = cp.person_id
            WHERE cmd.enrichment_status = 'completed'
            AND cmd.vetting_status = 'pending'
            AND m.ai_description IS NOT NULL
            AND (
                m.host_names IS NULL
                OR array_length(m.host_names, 1) = 0
                OR m.host_names_confidence < 0.8
            )
        """)

        return {
            "total_pending": stats['total_pending'] or 0,
            "premium_count": stats['premium_count'] or 0,
            "basic_count": stats['basic_count'] or 0,
            "free_count": stats['free_count'] or 0,
            "affected_campaigns": stats['affected_campaigns'] or 0
        }


async def get_prioritized_campaigns(
    plan_type_filter: Optional[str] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """
    Get campaigns with stuck records, prioritized by plan type and stuck count.

    Priority order:
    1. paid_premium campaigns (tier 1)
    2. paid_basic campaigns (tier 2)
    3. free campaigns (tier 3)

    Within each tier, sort by number of stuck records (DESC).

    Args:
        plan_type_filter: Optional filter for specific plan type
        limit: Maximum campaigns to return

    Returns:
        List of campaign dicts with stuck count and metadata
    """
    pool = await get_db_pool()

    plan_filter_clause = ""
    if plan_type_filter:
        plan_filter_clause = f"AND cp.plan_type = '{plan_type_filter}'"

    async with pool.acquire() as conn:
        campaigns = await conn.fetch(f"""
            SELECT
                c.campaign_id,
                c.campaign_name,
                cp.plan_type,
                p.full_name as client_name,
                p.email as client_email,
                COUNT(cmd.id) as stuck_count,
                (
                    SELECT COUNT(*)
                    FROM campaign_media_discoveries
                    WHERE campaign_id = c.campaign_id
                    AND vetting_status = 'completed'
                ) as completed_count,
                (
                    SELECT COUNT(*)
                    FROM campaign_media_discoveries
                    WHERE campaign_id = c.campaign_id
                ) as total_discoveries,
                MIN(cmd.discovered_at) as oldest_discovery,
                MAX(cmd.discovered_at) as newest_discovery
            FROM campaigns c
            JOIN client_profiles cp ON c.person_id = cp.person_id
            JOIN people p ON c.person_id = p.person_id
            JOIN campaign_media_discoveries cmd ON c.campaign_id = cmd.campaign_id
            JOIN media m ON cmd.media_id = m.media_id
            WHERE cmd.enrichment_status = 'completed'
            AND cmd.vetting_status = 'pending'
            AND m.ai_description IS NOT NULL
            AND (
                m.host_names IS NULL
                OR array_length(m.host_names, 1) = 0
                OR m.host_names_confidence < 0.8
            )
            {plan_filter_clause}
            GROUP BY c.campaign_id, c.campaign_name, cp.plan_type, p.full_name, p.email
            HAVING COUNT(cmd.id) > 0
            ORDER BY
                CASE cp.plan_type
                    WHEN 'paid_premium' THEN 1
                    WHEN 'paid_basic' THEN 2
                    WHEN 'free' THEN 3
                    ELSE 4
                END,
                COUNT(cmd.id) DESC
            LIMIT $1
        """, limit)

        return [
            {
                "campaign_id": str(row['campaign_id']),
                "campaign_name": row['campaign_name'],
                "plan_type": row['plan_type'],
                "client_name": row['client_name'],
                "client_email": row['client_email'],
                "stuck_count": row['stuck_count'],
                "completed_count": row['completed_count'],
                "total_discoveries": row['total_discoveries'],
                "completion_percentage": (row['completed_count'] / row['total_discoveries'] * 100) if row['total_discoveries'] > 0 else 0,
                "oldest_discovery": row['oldest_discovery'].isoformat() if row['oldest_discovery'] else None,
                "newest_discovery": row['newest_discovery'].isoformat() if row['newest_discovery'] else None
            }
            for row in campaigns
        ]


async def get_campaign_review_records(
    campaign_id: UUID,
    skip: int = 0,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """
    Get detailed records for a specific campaign that need review.

    Includes:
    - Media metadata
    - AI-suggested host names with confidence
    - Evidence/source of AI suggestions
    - Recent episodes for context

    Args:
        campaign_id: Campaign UUID
        skip: Number of records to skip (pagination)
        limit: Maximum records to return

    Returns:
        List of media records needing review
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        records = await conn.fetch("""
            SELECT
                cmd.id as discovery_id,
                m.media_id,
                m.name as podcast_name,
                m.title as podcast_title,
                m.description,
                m.ai_description,
                m.website,
                m.rss_url,
                m.host_names as ai_suggested_hosts,
                m.host_names_confidence as current_confidence,
                m.host_names_discovery_sources,
                m.host_names_last_verified,
                m.host_enrichment_attempts,
                m.contact_email,
                m.quality_score,
                m.total_episodes,
                cmd.discovery_keyword,
                cmd.discovered_at,
                -- Get recent episodes for context
                (
                    SELECT json_agg(
                        json_build_object(
                            'episode_id', e.episode_id,
                            'title', e.title,
                            'description', e.episode_summary,
                            'publish_date', e.publish_date,
                            'host_names', e.host_names
                        ) ORDER BY e.publish_date DESC
                    )
                    FROM episodes e
                    WHERE e.media_id = m.media_id
                    LIMIT 3
                ) as recent_episodes
            FROM campaign_media_discoveries cmd
            JOIN media m ON cmd.media_id = m.media_id
            WHERE cmd.campaign_id = $1
            AND cmd.enrichment_status = 'completed'
            AND cmd.vetting_status = 'pending'
            AND m.ai_description IS NOT NULL
            AND (
                m.host_names IS NULL
                OR array_length(m.host_names, 1) = 0
                OR m.host_names_confidence < 0.8
            )
            ORDER BY
                m.host_enrichment_attempts ASC,  -- Show records with fewer attempts first
                cmd.discovered_at ASC  -- Then by oldest first
            OFFSET $2
            LIMIT $3
        """, campaign_id, skip, limit)

        return [
            {
                "discovery_id": row['discovery_id'],
                "media_id": row['media_id'],
                "podcast_name": row['podcast_name'],
                "podcast_title": row['podcast_title'],
                "description": row['description'],
                "ai_description": row['ai_description'],
                "website": row['website'],
                "rss_url": row['rss_url'],
                "ai_suggested_hosts": row['ai_suggested_hosts'],
                "current_confidence": float(row['current_confidence']) if row['current_confidence'] else None,
                "host_names_discovery_sources": row['host_names_discovery_sources'],
                "host_names_last_verified": row['host_names_last_verified'].isoformat() if row['host_names_last_verified'] else None,
                "enrichment_attempts": row['host_enrichment_attempts'] or 0,
                "contact_email": row['contact_email'],
                "quality_score": float(row['quality_score']) if row['quality_score'] else None,
                "total_episodes": row['total_episodes'],
                "discovery_keyword": row['discovery_keyword'],
                "discovered_at": row['discovered_at'].isoformat() if row['discovered_at'] else None,
                "recent_episodes": json.loads(row['recent_episodes']) if row['recent_episodes'] and isinstance(row['recent_episodes'], str) else (row['recent_episodes'] or [])
            }
            for row in records
        ]


async def get_campaign_review_count(campaign_id: UUID) -> int:
    """
    Get total count of records needing review for a campaign.

    Args:
        campaign_id: Campaign UUID

    Returns:
        Count of records needing review
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        count = await conn.fetchval("""
            SELECT COUNT(cmd.id)
            FROM campaign_media_discoveries cmd
            JOIN media m ON cmd.media_id = m.media_id
            WHERE cmd.campaign_id = $1
            AND cmd.enrichment_status = 'completed'
            AND cmd.vetting_status = 'pending'
            AND m.ai_description IS NOT NULL
            AND (
                m.host_names IS NULL
                OR array_length(m.host_names, 1) = 0
                OR m.host_names_confidence < 0.8
            )
        """, campaign_id)

        return count or 0


async def approve_ai_host_suggestion(media_id: int, approved_by_user_id: int) -> Dict[str, Any]:
    """
    Approve the AI-suggested host names for a media record.

    This sets the confidence to 1.0 (perfect) and marks as manually verified,
    immediately making the record eligible for vetting.

    Args:
        media_id: Media ID to approve
        approved_by_user_id: User ID of the approving staff member

    Returns:
        Updated media record
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        # First get current host names
        current = await conn.fetchrow("""
            SELECT host_names, host_names_discovery_sources
            FROM media
            WHERE media_id = $1
        """, media_id)

        if not current or not current['host_names']:
            raise ValueError(f"Media {media_id} has no AI-suggested host names to approve")

        # Update with perfect confidence and manual verification flag
        updated = await conn.fetchrow("""
            UPDATE media
            SET
                host_names_confidence = 1.0,
                last_manual_update_ts = NOW(),
                updated_by = $2,
                host_names_last_verified = NOW()
            WHERE media_id = $1
            RETURNING media_id, name, host_names, host_names_confidence
        """, media_id, approved_by_user_id)

        logger.info(
            f"Approved AI host suggestion for media {media_id}: {updated['host_names']} "
            f"(confidence boosted to 1.0 by user {approved_by_user_id})"
        )

        return {
            "media_id": updated['media_id'],
            "podcast_name": updated['name'],
            "host_names": updated['host_names'],
            "confidence": float(updated['host_names_confidence'])
        }


async def update_host_names_manual(
    media_id: int,
    host_names: List[str],
    updated_by_user_id: int
) -> Dict[str, Any]:
    """
    Manually update host names for a media record.

    Sets confidence to 1.0 and marks as manual entry.

    Args:
        media_id: Media ID to update
        host_names: List of host names (already parsed from comma-separated input)
        updated_by_user_id: User ID of the staff member making the update

    Returns:
        Updated media record
    """
    pool = await get_db_pool()

    # Filter out empty strings
    clean_host_names = [name.strip() for name in host_names if name and name.strip()]

    if not clean_host_names:
        raise ValueError("At least one host name is required")

    async with pool.acquire() as conn:
        updated = await conn.fetchrow("""
            UPDATE media
            SET
                host_names = $2,
                host_names_confidence = 1.0,
                last_manual_update_ts = NOW(),
                updated_by = $3,
                host_names_last_verified = NOW()
            WHERE media_id = $1
            RETURNING media_id, name, host_names, host_names_confidence
        """, media_id, clean_host_names, updated_by_user_id)

        if not updated:
            raise ValueError(f"Media {media_id} not found")

        logger.info(
            f"Manually updated host names for media {media_id}: {updated['host_names']} "
            f"(confidence set to 1.0 by user {updated_by_user_id})"
        )

        return {
            "media_id": updated['media_id'],
            "podcast_name": updated['name'],
            "host_names": updated['host_names'],
            "confidence": float(updated['host_names_confidence'])
        }


# ============================================================================
# Lock Management Functions for Concurrent Review
# ============================================================================

async def acquire_review_lock(
    media_id: int,
    campaign_id: UUID,
    user_id: int,
    username: str
) -> Dict[str, Any]:
    """
    Acquire a lock on a media record for review.

    Args:
        media_id: Media ID to lock
        campaign_id: Campaign UUID (for filtering)
        user_id: person_id of staff member
        username: Username for display

    Returns:
        Lock info dict with success status

    Raises:
        ValueError: If record is already locked by someone else
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        # Check if already locked by someone else
        existing = await conn.fetchrow("""
            SELECT locked_by_user_id, locked_by_username, locked_at, last_heartbeat
            FROM host_review_locks
            WHERE media_id = $1
            AND last_heartbeat > NOW() - INTERVAL '2 minutes'
        """, media_id)

        if existing and existing['locked_by_user_id'] != user_id:
            # Locked by someone else
            raise ValueError(
                f"Record is currently being reviewed by {existing['locked_by_username']}"
            )

        # Acquire or refresh lock
        await conn.execute("""
            INSERT INTO host_review_locks (
                media_id, campaign_id, locked_by_user_id, locked_by_username,
                locked_at, last_heartbeat
            )
            VALUES ($1, $2, $3, $4, NOW(), NOW())
            ON CONFLICT (media_id) DO UPDATE SET
                last_heartbeat = NOW(),
                locked_by_user_id = $3,
                locked_by_username = $4
        """, media_id, campaign_id, user_id, username)

        logger.info(f"Lock acquired on media {media_id} by user {user_id} ({username})")

        return {
            "success": True,
            "media_id": media_id,
            "locked_by": username,
            "locked_at": "now"
        }


async def refresh_review_lock(media_id: int, user_id: int) -> bool:
    """
    Refresh the heartbeat on an existing lock.

    Args:
        media_id: Media ID
        user_id: person_id of staff member who owns the lock

    Returns:
        True if lock was refreshed, False if lock not found or owned by someone else
    """
    import asyncio
    import logging

    logger = logging.getLogger(__name__)
    pool = await get_db_pool()

    try:
        # Add timeout to prevent indefinite waiting for connection
        async with asyncio.timeout(5):  # 5 second timeout for connection acquisition
            async with pool.acquire() as conn:
                result = await conn.execute("""
                    UPDATE host_review_locks
                    SET last_heartbeat = NOW()
                    WHERE media_id = $1
                    AND locked_by_user_id = $2
                """, media_id, user_id)

                # Check if any rows were updated
                rows_updated = int(result.split()[-1])
                return rows_updated > 0
    except asyncio.TimeoutError:
        logger.warning(f"Heartbeat timeout for media_id={media_id}, user_id={user_id} - connection pool saturated")
        # Return True to prevent frontend from thinking lock is lost
        # The lock will expire naturally if heartbeats consistently fail
        return True
    except Exception as e:
        logger.error(f"Error refreshing lock for media_id={media_id}: {e}")
        return False


async def release_review_lock(media_id: int, user_id: int) -> bool:
    """
    Release a lock on a media record.

    Args:
        media_id: Media ID
        user_id: person_id of staff member who owns the lock

    Returns:
        True if lock was released, False if lock not found or owned by someone else
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        result = await conn.execute("""
            DELETE FROM host_review_locks
            WHERE media_id = $1
            AND locked_by_user_id = $2
        """, media_id, user_id)

        rows_deleted = int(result.split()[-1])
        if rows_deleted > 0:
            logger.info(f"Lock released on media {media_id} by user {user_id}")

        return rows_deleted > 0


async def get_campaign_active_locks(campaign_id: UUID) -> List[Dict[str, Any]]:
    """
    Get all active locks for a campaign.

    Args:
        campaign_id: Campaign UUID

    Returns:
        List of active lock records
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        locks = await conn.fetch("""
            SELECT
                l.media_id,
                l.locked_by_user_id,
                l.locked_by_username,
                l.locked_at,
                l.last_heartbeat,
                m.name as podcast_name
            FROM host_review_locks l
            JOIN media m ON l.media_id = m.media_id
            WHERE l.campaign_id = $1
            AND l.last_heartbeat > NOW() - INTERVAL '2 minutes'
            ORDER BY l.locked_at DESC
        """, campaign_id)

        return [
            {
                "media_id": lock['media_id'],
                "locked_by_user_id": lock['locked_by_user_id'],
                "locked_by_username": lock['locked_by_username'],
                "locked_at": lock['locked_at'].isoformat(),
                "last_heartbeat": lock['last_heartbeat'].isoformat(),
                "podcast_name": lock['podcast_name']
            }
            for lock in locks
        ]


async def cleanup_expired_locks() -> int:
    """
    Remove locks that haven't received a heartbeat in 2+ minutes.

    Returns:
        Number of expired locks removed
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        result = await conn.execute("""
            DELETE FROM host_review_locks
            WHERE last_heartbeat < NOW() - INTERVAL '2 minutes'
        """)

        rows_deleted = int(result.split()[-1])
        if rows_deleted > 0:
            logger.info(f"Cleaned up {rows_deleted} expired review locks")

        return rows_deleted


async def check_lock_ownership(media_id: int, user_id: int) -> bool:
    """
    Check if a user owns the lock on a media record.

    Args:
        media_id: Media ID
        user_id: person_id of staff member

    Returns:
        True if user owns the lock, False otherwise
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        lock = await conn.fetchval("""
            SELECT 1
            FROM host_review_locks
            WHERE media_id = $1
            AND locked_by_user_id = $2
            AND last_heartbeat > NOW() - INTERVAL '2 minutes'
        """, media_id, user_id)

        return lock is not None
