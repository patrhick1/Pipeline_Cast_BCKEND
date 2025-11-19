# podcast_outreach/database/queries/media.py

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, date
import uuid # For UUID types if needed for related entities

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool, get_background_task_pool
import asyncpg

logger = get_logger(__name__)

async def get_media_by_ids(media_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Batch fetch media by multiple IDs for performance optimization."""
    if not media_ids:
        return {}
    
    query = """
    SELECT * FROM media 
    WHERE media_id = ANY($1::int[])
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_ids)
            result = {}
            for row in rows:
                result[row['media_id']] = dict(row)
            return result
        except Exception as e:
            logger.error(f"Error batch fetching media: {e}")
            return {}

async def get_media_by_id_from_db(media_id: int, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM media WHERE media_id = $1;"
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id)
            if not row:
                logger.debug(f"Media not found: {media_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching media {media_id}: {e}")
            raise

async def get_media_by_rss_url_from_db(rss_url: str, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM media WHERE rss_url = $1;"
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, rss_url)
            if not row:
                logger.debug(f"Media not found by RSS URL: {rss_url}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching media by RSS URL {rss_url}: {e}")
            raise

async def get_all_media_from_db(skip: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
    # Always use a limit to prevent performance issues
    query = "SELECT * FROM media ORDER BY created_at DESC OFFSET $1 LIMIT $2;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, skip, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching all media: {e}")
            raise

async def get_all_media_from_db_prioritized(
    skip: int = 0,
    limit: int = 100,
    sort_by: str = "priority",
    sort_order: str = "asc",
    filter_priority: Optional[str] = None,
    min_quality_score: Optional[float] = None,
    has_contact_email: Optional[bool] = None,
    min_confidence: Optional[float] = None,
    max_enrichment_attempts: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None
) -> List[Dict[str, Any]]:
    """
    Get media with intelligent prioritization for admin review.

    Prioritization tiers:
    1. Problem media (2 attempts, confidence < 0.8) - NEEDS MANUAL REVIEW
    2. Low confidence (< 2 attempts, confidence < 0.8) - Can be re-enriched
    3. Good media (confidence >= 0.8) - Ready for vetting

    Args:
        skip: Number of records to skip (pagination)
        limit: Max records to return
        sort_by: Field to sort by (priority, quality_score, created_at, host_names_confidence, total_reach)
        sort_order: Sort direction (asc, desc)
        filter_priority: Filter by priority tier (problem, low_confidence, good, all)
        min_quality_score: Minimum quality score filter
        has_contact_email: Filter by contact email presence
        min_confidence: Minimum host_names_confidence filter
        max_enrichment_attempts: Maximum enrichment attempts filter
        campaign_id: Filter by campaign (shows only media associated with this campaign)

    Returns:
        List of media dictionaries with priority_tier field added
    """
    pool = await get_db_pool()

    # Build WHERE clauses
    where_clauses = []
    params = []
    param_count = 1

    # Campaign filter - CRITICAL for fixing host name bottleneck
    # When filtering by campaign, only show media associated with that campaign
    if campaign_id is not None:
        where_clauses.append(f"m.media_id IN (SELECT media_id FROM campaign_media_discoveries WHERE campaign_id = ${param_count})")
        params.append(campaign_id)
        param_count += 1

    # Priority filter
    if filter_priority == "problem":
        where_clauses.append(
            f"(m.host_enrichment_attempts >= 2 AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL))"
        )
    elif filter_priority == "low_confidence":
        where_clauses.append(
            f"(m.host_enrichment_attempts < 2 AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL))"
        )
    elif filter_priority == "good":
        where_clauses.append(f"(m.host_names_confidence >= 0.8)")

    # Quality score filter
    if min_quality_score is not None:
        where_clauses.append(f"m.quality_score >= ${param_count}")
        params.append(min_quality_score)
        param_count += 1

    # Contact email filter
    if has_contact_email is not None:
        if has_contact_email:
            where_clauses.append("m.contact_email IS NOT NULL AND m.contact_email != ''")
        else:
            where_clauses.append("(m.contact_email IS NULL OR m.contact_email = '')")

    # Confidence filter
    if min_confidence is not None:
        where_clauses.append(f"m.host_names_confidence >= ${param_count}")
        params.append(min_confidence)
        param_count += 1

    # Enrichment attempts filter
    if max_enrichment_attempts is not None:
        where_clauses.append(f"COALESCE(m.host_enrichment_attempts, 0) <= ${param_count}")
        params.append(max_enrichment_attempts)
        param_count += 1

    # Build WHERE clause
    where_sql = ""
    if where_clauses:
        where_sql = "WHERE " + " AND ".join(where_clauses)

    # Build ORDER BY clause
    order_by_sql = ""
    if sort_by == "priority":
        # Default priority-based sorting
        order_by_sql = """
        ORDER BY
            CASE
                WHEN m.host_enrichment_attempts >= 2
                     AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL)
                THEN 1  -- Problem media (TOP PRIORITY)

                WHEN COALESCE(m.host_enrichment_attempts, 0) < 2
                     AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL)
                THEN 2  -- Low confidence (enrichable)

                ELSE 3  -- Good media
            END ASC,
            m.quality_score DESC NULLS LAST,
            m.created_at DESC
        """
    else:
        # Custom sorting
        sort_field_map = {
            "quality_score": "m.quality_score",
            "created_at": "m.created_at",
            "host_names_confidence": "m.host_names_confidence",
            "total_reach": "m.total_reach"
        }
        sort_field = sort_field_map.get(sort_by, "m.created_at")
        sort_dir = "DESC" if sort_order.lower() == "desc" else "ASC"
        order_by_sql = f"ORDER BY {sort_field} {sort_dir} NULLS LAST"

    # Build final query with priority_tier calculation
    query = f"""
    SELECT m.*,
        CASE
            WHEN m.host_enrichment_attempts >= 2
                 AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL)
            THEN 1  -- Problem media

            WHEN COALESCE(m.host_enrichment_attempts, 0) < 2
                 AND (m.host_names_confidence < 0.8 OR m.host_names_confidence IS NULL)
            THEN 2  -- Low confidence

            ELSE 3  -- Good media
        END as priority_tier
    FROM media m
    {where_sql}
    {order_by_sql}
    OFFSET ${param_count} LIMIT ${param_count + 1}
    """

    params.extend([skip, limit])

    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching prioritized media: {e}")
            raise

async def search_media_by_name(search_term: str, skip: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
    """
    Enhanced search for media by ID, name, title, host names, contact email, website, or description.
    Prioritizes exact ID matches first, then searches across multiple fields.
    """
    pool = await get_db_pool()

    # Check if search term is a number (potential ID search)
    if search_term.isdigit():
        media_id = int(search_term)

        # First, try to find exact ID match
        exact_query = "SELECT * FROM media WHERE media_id = $1;"
        async with pool.acquire() as conn:
            try:
                row = await conn.fetchrow(exact_query, media_id)
                if row:
                    # If exact match found, return it
                    return [dict(row)]
            except Exception:
                pass  # Continue to fuzzy search if exact match fails

        # If no exact match, do fuzzy search including the number in name
        query = """
            SELECT * FROM media
            WHERE media_id = $1
               OR LOWER(name) LIKE LOWER($2)
               OR LOWER(title) LIKE LOWER($2)
               OR LOWER(contact_email) LIKE LOWER($2)
               OR LOWER(website) LIKE LOWER($2)
            ORDER BY
                CASE WHEN media_id = $1 THEN 0 ELSE 1 END,
                created_at DESC
            OFFSET $3 LIMIT $4;
        """
        search_pattern = f"%{search_term}%"
        params = [media_id, search_pattern, skip, limit]
    else:
        # Text search - search across multiple fields
        # Use array_to_string for host_names array field
        query = """
            SELECT * FROM media
            WHERE LOWER(name) LIKE LOWER($1)
               OR LOWER(title) LIKE LOWER($1)
               OR LOWER(description) LIKE LOWER($1)
               OR LOWER(contact_email) LIKE LOWER($1)
               OR LOWER(website) LIKE LOWER($1)
               OR LOWER(array_to_string(host_names, ', ')) LIKE LOWER($1)
            ORDER BY
                -- Prioritize exact name matches
                CASE
                    WHEN LOWER(name) = LOWER($1) THEN 0
                    WHEN LOWER(title) = LOWER($1) THEN 1
                    ELSE 2
                END,
                created_at DESC
            OFFSET $2 LIMIT $3;
        """
        search_pattern = f"%{search_term}%"
        params = [search_pattern, skip, limit]

    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error searching media: {e}")
            raise

async def delete_media_from_db(media_id: int) -> bool:
    query = "DELETE FROM media WHERE media_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.execute(query, media_id)
            deleted_count = int(result.split(" ")[1]) if result.startswith("DELETE ") else 0
            if deleted_count > 0:
                logger.info(f"Media deleted: {media_id}")
                return True
            logger.warning(f"Media not found for deletion or delete failed: {media_id}")
            return False
        except Exception as e:
            logger.exception(f"Error deleting media {media_id} from DB: {e}")
            raise

async def upsert_media_in_db(media_data: Dict[str, Any], pool: Optional[asyncpg.Pool] = None, imported_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Atomically creates a new media record or updates an existing one based on the `api_id`.
    This version uses a standard, non-dynamic ON CONFLICT statement for robustness.
    A UNIQUE index on `api_id` is required in the `media` table.

    Args:
        media_data: Dictionary containing media data
        pool: Optional database pool to use
        imported_by: person_id of the user who imported this media (for audit trail, only on INSERT)
    """
    # Clean the data before processing
    cleaned_data = media_data.copy()
    
    # URL fields that should contain valid URLs
    url_fields = [
        'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url',
        'podcast_facebook_url', 'podcast_youtube_url', 'podcast_tiktok_url',
        'podcast_other_social_url', 'website', 'image_url', 'rss_url'
    ]
    
    # Clean URL fields - move emails to contact_email if needed
    for field in url_fields:
        if field in cleaned_data and cleaned_data[field]:
            value = str(cleaned_data[field]).strip()
            # Check if it's an email (contains @ but not a valid URL)
            if '@' in value and not value.startswith(('http://', 'https://')):
                logger.warning(f"Found email '{value}' in URL field '{field}', moving to contact_email")
                # Move email to contact_email field if it's not already set
                if not cleaned_data.get('contact_email'):
                    cleaned_data['contact_email'] = value
                # Clear the URL field
                cleaned_data[field] = None
    
    # Calculate total_reach from available audience metrics
    # NOTE: Database trigger will also calculate this, but we include it here
    # for completeness and to ensure consistency even if trigger is temporarily disabled
    social_fields = ['twitter_followers', 'linkedin_connections', 'instagram_followers',
                    'tiktok_followers', 'facebook_likes', 'youtube_subscribers', 'audience_size']
    total_reach = 0
    for field in social_fields:
        value = cleaned_data.get(field)
        if value and isinstance(value, (int, float)) and value > 0:
            total_reach += int(value)

    # Add total_reach to cleaned_data
    cleaned_data['total_reach'] = total_reach

    # Define the full list of columns that can be inserted or updated.
    # This order MUST match the order of values provided in the query.
    cols = [
        'api_id', 'source_api', 'name', 'title', 'rss_url', 'website', 'description',
        'contact_email', 'language', 'category', 'image_url', 'total_episodes',
        'itunes_id', 'podcast_spotify_id', 'listen_score', 'listen_score_global_rank',
        'itunes_rating_average', 'itunes_rating_count', 'audience_size', 'last_posted_at',
        'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url',
        'podcast_facebook_url', 'podcast_youtube_url', 'podcast_tiktok_url',
        'podcast_other_social_url', 'host_names', 'last_enriched_timestamp',
        'total_reach',  # Include calculated total_reach
        'imported_by'  # Audit trail - only set on INSERT
    ]

    # Prepare values tuple, using .get(col, None) to prevent KeyErrors
    values = [cleaned_data.get(c) for c in cols[:-1]]  # All except imported_by
    values.append(imported_by)  # Add imported_by at the end

    # Build the SET clause for the UPDATE part of the query
    # This will update every column (except api_id and imported_by) with the new value if it's not NULL,
    # otherwise it keeps the existing value.
    # NOTE: imported_by is excluded from UPDATE to preserve original importer
    update_set_parts = [f"{col} = COALESCE(EXCLUDED.{col}, media.{col})" for col in cols if col not in ('api_id', 'imported_by')]
    update_set_parts.append("updated_at = NOW()") # Always update the timestamp
    update_set_clause = ", ".join(update_set_parts)

    # Build the placeholders for the INSERT values, e.g., $1, $2, $3...
    placeholders = ", ".join([f"${i+1}" for i in range(len(cols))])

    query = f"""
    INSERT INTO media ({', '.join(cols)})
    VALUES ({placeholders})
    ON CONFLICT (api_id) DO UPDATE 
    SET {update_set_clause}
    RETURNING *;
    """
    
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Important: Ensure the number of values in the `values` list
            # matches the number of placeholders in the query string.
            row = await conn.fetchrow(query, *values)
            if row:
                logger.info(f"Media upserted successfully: '{row['name']}' (ID: {row['media_id']})")
                return dict(row)
            else:
                logger.error(f"Upsert for '{media_data.get('name')}' returned no row.")
                return None
        except Exception as e:
            logger.exception(f"Error during robust upsert for media '{media_data.get('name')}': {e}")
            raise # Re-raise the exception to be handled by the caller

async def update_media_after_sync(media_id: int) -> Optional[Dict[str, Any]]:
    """Updates last_fetched_at for a media item after episode sync."""
    query = """
    UPDATE media
    SET last_fetched_at = NOW(),
        fetched_episodes = TRUE
    WHERE media_id = $1
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id)
            if row:
                logger.info(f"Media {media_id} last_fetched_at updated.")
                return dict(row)
            logger.warning(f"Media {media_id} not found for last_fetched_at update.")
            return None
        except Exception as e:
            logger.exception(f"Error updating media {media_id} last_fetched_at: {e}")
            raise

async def update_media_latest_episode_date(media_id: int) -> Optional[Dict[str, Any]]:
    """Updates the latest_episode_date for a media item based on its episodes."""
    query = """
    UPDATE media
    SET latest_episode_date = (
        SELECT MAX(publish_date) FROM episodes WHERE media_id = $1
    )
    WHERE media_id = $1
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id)
            if row:
                logger.info(f"Media {media_id} latest_episode_date updated to {row.get('latest_episode_date')}.")
                return dict(row)
            logger.warning(f"Media {media_id} not found for latest_episode_date update.")
            return None
        except Exception as e:
            logger.exception(f"Error updating media {media_id} latest_episode_date: {e}")
            raise

async def update_media_api_source(media_id: int, source_api: str, api_id: str) -> Optional[Dict[str, Any]]:
    """
    Updates a media item's source_api and api_id when we discover it on a new platform.
    This is used when we find an Airtable podcast on Podscan or ListenNotes.
    """
    query = """
    UPDATE media
    SET source_api = $2, api_id = $3
    WHERE media_id = $1
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id, source_api, api_id)
            if row:
                logger.info(f"Media {media_id} updated: source_api={source_api}, api_id={api_id}")
                return dict(row)
            logger.warning(f"Media {media_id} not found for API source update.")
            return None
        except Exception as e:
            logger.exception(f"Error updating media {media_id} API source: {e}")
            raise

async def get_media_to_sync_episodes(interval_hours: int = 2160) -> List[Dict[str, Any]]:
    """
    Fetches media items that need their episodes synced with priority scoring.
    Default interval: 2160 hours (90 days) for cost efficiency.
    Active campaigns get monthly updates (720 hours).
    New podcasts (never synced) get immediate priority.
    """
    query = """
    WITH prioritized_media AS (
        SELECT
            m.media_id,
            m.name,
            m.rss_url,
            m.api_id,
            m.source_api,
            m.last_fetched_at,
            CASE
                -- Priority 1: Never synced (new podcasts)
                WHEN m.last_fetched_at IS NULL THEN 1
                -- Priority 2: Active campaign podcasts (sync monthly)
                WHEN EXISTS (
                    SELECT 1 FROM campaign_media_discoveries cmd
                    JOIN campaigns c ON cmd.campaign_id = c.campaign_id
                    WHERE cmd.media_id = m.media_id
                    AND c.auto_discovery_enabled = true
                    AND cmd.created_at > NOW() - INTERVAL '30 days'
                ) AND m.last_fetched_at < NOW() - INTERVAL '30 days' THEN 2
                -- Priority 3: Everything else (sync quarterly)
                WHEN m.last_fetched_at < NOW() - make_interval(hours => $1) THEN 3
                ELSE 4  -- Don't sync yet
            END as priority
        FROM media m
    )
    SELECT media_id, name, rss_url, api_id, source_api
    FROM prioritized_media
    WHERE priority <= 3
    ORDER BY priority, last_fetched_at ASC NULLS FIRST
    LIMIT 1000; -- Process 1000 podcasts daily (handles 30k/month)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, interval_hours)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching media to sync episodes: {e}")
            raise

async def get_media_for_enrichment(batch_size: int = 10, enriched_before_hours: int = 24 * 7, only_new: bool = False) -> List[Dict[str, Any]]:
    """
    Fetches media items that need enrichment or re-enrichment.
    
    Args:
        batch_size: Number of records to return
        enriched_before_hours: Consider re-enrichment if older than this (default: 1 week)
        only_new: If True, only return media that have NEVER been enriched (core enrichment)
    """
    if only_new:
        # Core enrichment: only media that have never been enriched
        query = """
        SELECT *
        FROM media
        WHERE last_enriched_timestamp IS NULL
        ORDER BY created_at ASC
        LIMIT $1;
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            try:
                rows = await conn.fetch(query, batch_size)
                return [dict(row) for row in rows]
            except Exception as e:
                logger.exception(f"Error fetching new media for core enrichment: {e}")
                raise
    else:
        # Regular enrichment: includes re-enrichment of old data
        query = """
        SELECT *
        FROM media
        WHERE last_enriched_timestamp IS NULL OR last_enriched_timestamp < NOW() - INTERVAL '%d hours'
        ORDER BY last_enriched_timestamp ASC NULLS FIRST
        LIMIT $1;
        """ % enriched_before_hours
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            try:
                rows = await conn.fetch(query, batch_size)
                return [dict(row) for row in rows]
            except Exception as e:
                logger.exception(f"Error fetching media for enrichment: {e}")
                raise

async def get_media_for_social_refresh(batch_size: int = 20, stale_hours: int = 24 * 7) -> List[Dict[str, Any]]:
    """
    Fetches media items that need social stats refresh (weekly updates).
    Only returns media that have social URLs and need stats refreshing.
    """
    query = """
    SELECT media_id, podcast_twitter_url, podcast_instagram_url, podcast_tiktok_url, 
           podcast_linkedin_url, podcast_facebook_url, podcast_youtube_url,
           social_stats_last_fetched_at
    FROM media
    WHERE (
        social_stats_last_fetched_at IS NULL OR 
        social_stats_last_fetched_at < NOW() - INTERVAL '%d hours'
    )
    AND (
        podcast_twitter_url IS NOT NULL OR 
        podcast_instagram_url IS NOT NULL OR 
        podcast_tiktok_url IS NOT NULL OR 
        podcast_linkedin_url IS NOT NULL OR
        podcast_facebook_url IS NOT NULL OR
        podcast_youtube_url IS NOT NULL
    )
    AND last_enriched_timestamp IS NOT NULL  -- Only refresh stats for already enriched media
    ORDER BY social_stats_last_fetched_at ASC NULLS FIRST
    LIMIT $1;
    """ % stale_hours
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, batch_size)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching media for social refresh: {e}")
            raise

async def get_media_for_quality_score_update(batch_size: int = 20, stale_hours: int = 24 * 7) -> List[Dict[str, Any]]:
    """
    Fetches media items that need quality score updates.
    Only returns enriched media with sufficient episodes for scoring.
    """
    query = """
    SELECT m.*
    FROM media m
    WHERE m.last_enriched_timestamp IS NOT NULL  -- Must be enriched first
    AND (
        m.quality_score IS NULL OR 
        m.updated_at < NOW() - INTERVAL '%d hours'
    )
    AND EXISTS (
        SELECT 1 FROM episodes e 
        WHERE e.media_id = m.media_id 
        AND (e.transcript IS NOT NULL OR e.ai_episode_summary IS NOT NULL)
        LIMIT 3  -- Need at least 3 episodes with content
    )
    ORDER BY m.updated_at ASC NULLS FIRST
    LIMIT $1;
    """ % stale_hours
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, batch_size)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching media for quality score update: {e}")
            raise

async def update_media_enrichment_data(media_id: int, update_fields: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates a media record with enriched data.

    Args:
        media_id: The ID of the media record to update
        update_fields: Dictionary of fields to update
        updated_by: person_id of the user who updated this record (for audit trail)
    """
    if not update_fields:
        logger.warning(f"No enrichment update data for media {media_id}.")
        return await get_media_by_id_from_db(media_id)

    # Add audit trail field if provided
    if updated_by is not None:
        update_fields = {**update_fields, 'updated_by': updated_by}

    # Clean the update fields before processing
    cleaned_fields = update_fields.copy()
    
    # URL fields that should contain valid URLs
    url_fields = [
        'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url',
        'podcast_facebook_url', 'podcast_youtube_url', 'podcast_tiktok_url',
        'podcast_other_social_url', 'website', 'image_url', 'rss_url'
    ]
    
    # Clean URL fields - move emails to contact_email if needed
    for field in url_fields:
        if field in cleaned_fields and cleaned_fields[field]:
            value = str(cleaned_fields[field]).strip()
            # Check if it's an email (contains @ but not a valid URL)
            if '@' in value and not value.startswith(('http://', 'https://')):
                logger.warning(f"Found email '{value}' in URL field '{field}', moving to contact_email")
                # Move email to contact_email field if it's not already set
                if not cleaned_fields.get('contact_email'):
                    cleaned_fields['contact_email'] = value
                # Clear the URL field
                cleaned_fields[field] = None

    # Known JSONB fields in the media table that need JSON serialization
    jsonb_fields = {
        'host_names_discovery_sources', 
        'host_names_discovery_confidence',
        'notification_settings',
        'privacy_settings',
        'social_media_stats',
        'enrichment_metadata'
    }
    
    set_clauses = []
    values = []
    idx = 1
    for key, val in cleaned_fields.items():
        if key in ["media_id", "created_at", "updated_at", "last_enriched_timestamp"]: continue

        # For JSONB fields, asyncpg needs JSON strings, not Python objects
        if key in jsonb_fields and val is not None:
            if isinstance(val, (list, dict)):
                import json
                val = json.dumps(val)
            # If it's already a string (pre-serialized JSON), leave it as is

        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    # NOTE: total_reach calculation is now handled automatically by database trigger
    # (see migration: add_total_reach_trigger.py)
    # The trigger recalculates total_reach on every UPDATE, so we don't need to do it here
    
    # Always update last_enriched_timestamp
    set_clauses.append(f"last_enriched_timestamp = NOW()")

    if not set_clauses:
        return await get_media_by_id_from_db(media_id)

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE media SET {set_clause_str} WHERE media_id = ${idx} RETURNING *;"
    values.append(media_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            if row:
                logger.info(f"Media {media_id} enrichment data updated.")
                
                # Update all pending discovery statuses for this media to 'completed'
                # since core enrichment is now complete (last_enriched_timestamp set)
                discovery_update_query = """
                UPDATE campaign_media_discoveries 
                SET enrichment_status = 'completed',
                    enrichment_completed_at = NOW(),
                    updated_at = NOW()
                WHERE media_id = $1 AND enrichment_status = 'pending'
                RETURNING id;
                """
                updated_discoveries = await conn.fetch(discovery_update_query, media_id)
                if updated_discoveries:
                    discovery_count = len(updated_discoveries)
                    logger.info(f"Updated {discovery_count} discovery statuses to 'completed' for media {media_id}")
                
            return dict(row) if row else None
        except Exception as e:
            # Enhanced error logging to debug data type issues
            if "expected str, got list" in str(e) or "invalid input for query argument" in str(e):
                logger.error(f"Data type error updating media {media_id}. Query: {query}")
                logger.error(f"Values passed: {[f'${i+1}: {v} (type: {type(v).__name__})' for i, v in enumerate(values)]}")
                logger.error(f"Update fields: {list(cleaned_fields.keys())}")
            logger.exception(f"Error updating media {media_id} enrichment data: {e}")
            raise

async def update_media_with_confidence_check(media_id: int, update_fields: Dict[str, Any], source: str = "api", confidence: float = 0.8) -> Optional[Dict[str, Any]]:
    """
    Updates media data while respecting manual overrides and confidence levels.
    
    Args:
        media_id: ID of media to update
        update_fields: Fields to update
        source: Source of the data ('api', 'llm', 'manual')
        confidence: Confidence level (0.0-1.0, where 1.0 = manual/certain)
    
    Rules:
        - Manual data (confidence 1.0) is never overridden
        - Higher confidence data can override lower confidence
        - Always respect last_manual_update_ts
    """
    if not update_fields:
        return await get_media_by_id_from_db(media_id)
    
    # Clean the update fields before processing
    cleaned_update_fields = update_fields.copy()
    
    # URL fields that should contain valid URLs
    url_fields = [
        'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url',
        'podcast_facebook_url', 'podcast_youtube_url', 'podcast_tiktok_url',
        'podcast_other_social_url', 'website', 'image_url', 'rss_url'
    ]
    
    # Clean URL fields - move emails to contact_email if needed
    for field in url_fields:
        if field in cleaned_update_fields and cleaned_update_fields[field]:
            value = str(cleaned_update_fields[field]).strip()
            # Check if it's an email (contains @ but not a valid URL)
            if '@' in value and not value.startswith(('http://', 'https://')):
                logger.warning(f"Found email '{value}' in URL field '{field}', moving to contact_email")
                # Move email to contact_email field if it's not already set
                if not cleaned_update_fields.get('contact_email'):
                    cleaned_update_fields['contact_email'] = value
                # Clear the URL field
                cleaned_update_fields[field] = None
    
    # Get current media data to check existing confidence levels
    current_media = await get_media_by_id_from_db(media_id)
    if not current_media:
        logger.warning(f"Media {media_id} not found for confidence-based update")
        return None
    
    # Fields that have confidence tracking with both source and confidence columns
    # Note: host_names is handled separately since it doesn't have a source column
    confidence_fields = {
        'website': ('website_source', 'website_confidence'),
        'contact_email': ('contact_email_source', 'contact_email_confidence'),
    }
    
    filtered_updates = {}
    confidence_updates = {}
    
    for field, value in cleaned_update_fields.items():
        if field == 'host_names':
            # Special handling for host_names which uses JSONB columns
            current_sources = current_media.get('host_names_discovery_sources', [])
            current_confidences = current_media.get('host_names_discovery_confidence', {})
            
            # Check if we should override based on confidence
            should_update = False
            
            if source == "manual":
                # Manual updates always win
                should_update = True
            elif isinstance(current_sources, list) and "manual" in current_sources:
                # Never override manual data with API/LLM data
                logger.info(f"Skipping update to host_names for media {media_id} - manual data takes precedence")
                continue
            else:
                # For non-manual sources, allow updates
                should_update = True
            
            if should_update:
                filtered_updates[field] = value
                # Update confidence field and JSONB tracking fields for host_names
                # Note: There's no host_names_source column, only host_names_confidence
                confidence_updates['host_names_confidence'] = confidence
                if value:  # If host_names are provided
                    from datetime import datetime, timezone
                    sources = [source for _ in value]
                    confidence_map = {name: confidence for name in value}
                    confidence_updates['host_names_discovery_sources'] = sources
                    confidence_updates['host_names_discovery_confidence'] = confidence_map
                    confidence_updates['host_names_last_verified'] = datetime.now(timezone.utc)
        elif field in confidence_fields:
            source_field, confidence_field = confidence_fields[field]
            current_confidence = current_media.get(confidence_field, 0.0) or 0.0
            current_source = current_media.get(source_field)
            
            # Check if we should override based on confidence
            should_update = False
            
            if source == "manual":
                # Manual updates always win
                should_update = True
                confidence = 1.0
            elif current_source == "manual":
                # Never override manual data with API/LLM data
                logger.info(f"Skipping update to {field} for media {media_id} - manual data takes precedence")
                continue
            elif confidence > current_confidence:
                # Higher confidence can override lower confidence
                should_update = True
            elif confidence == current_confidence and current_media.get(field) is None:
                # Same confidence but no existing data
                should_update = True
            
            if should_update:
                filtered_updates[field] = value
                confidence_updates[source_field] = source
                confidence_updates[confidence_field] = confidence
        else:
            # Fields without confidence tracking - update normally
            filtered_updates[field] = value
    
    # Add confidence tracking updates
    filtered_updates.update(confidence_updates)
    
    # Add manual update timestamp if this is a manual update
    if source == "manual":
        from datetime import datetime, timezone
        filtered_updates["last_manual_update_ts"] = datetime.now(timezone.utc)
    
    if not filtered_updates:
        logger.info(f"No updates applied to media {media_id} after confidence checks")
        return current_media
    
    # Use existing update function
    return await update_media_enrichment_data(media_id, filtered_updates)

async def update_media_manual_override(media_id: int, update_fields: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates media data with manual overrides. These always have the highest confidence (1.0)
    and will not be overridden by API or LLM data.

    Args:
        media_id: The ID of the media record to update
        update_fields: Dictionary of fields to update
        updated_by: person_id of the user who updated this record (for audit trail)
    """
    # Add audit trail field if provided
    if updated_by is not None:
        update_fields = {**update_fields, 'updated_by': updated_by}

    return await update_media_with_confidence_check(
        media_id, update_fields, source="manual", confidence=1.0
    )

async def update_media_quality_score(media_id: int, quality_score: float) -> bool:
    """Updates the quality_score for a media item and compiles episode summaries."""
    # First, compile episode summaries
    compile_query = """
    WITH episode_summaries AS (
        SELECT 
            media_id,
            string_agg(
                COALESCE(ai_episode_summary, episode_summary, ''), 
                E'\n\n---\n\n'
                ORDER BY publish_date DESC
            ) as compiled_summaries
        FROM episodes
        WHERE media_id = $1
        AND (ai_episode_summary IS NOT NULL OR episode_summary IS NOT NULL)
        GROUP BY media_id
    )
    UPDATE media m
    SET quality_score = $2,
        episode_summaries_compiled = es.compiled_summaries,
        updated_at = NOW()
    FROM episode_summaries es
    WHERE m.media_id = $1 AND m.media_id = es.media_id
    RETURNING m.media_id;
    """
    
    # Fallback query if no episodes have summaries
    fallback_query = """
    UPDATE media
    SET quality_score = $1,
        updated_at = NOW()
    WHERE media_id = $2
    RETURNING media_id;
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Try to update with episode summaries compilation
            row = await conn.fetchrow(compile_query, media_id, quality_score)
            
            # If no row returned (no episodes with summaries), use fallback
            if not row:
                row = await conn.fetchrow(fallback_query, quality_score, media_id)
            
            if row:
                logger.info(f"Media {media_id} quality score updated to {quality_score} and episode summaries compiled.")
                return True
            logger.warning(f"Media {media_id} not found for quality score update.")
            return False
        except Exception as e:
            logger.exception(f"Error updating media {media_id} quality score: {e}")
            raise

async def count_transcribed_episodes_for_media(media_id: int) -> int:
    """Counts the number of episodes for a media item that have a transcript."""
    query = """
    SELECT COUNT(*) FROM episodes
    WHERE media_id = $1 AND (transcript IS NOT NULL AND transcript != '');
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            count = await conn.fetchval(query, media_id)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting transcribed episodes for media {media_id}: {e}")
            return 0

async def get_media_for_recommendation(limit: int = 3, min_quality_score: Optional[float] = None) -> List[Dict[str, Any]]:
    """Fetches media items for recommendation, e.g., by recency or quality score."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            conditions = []
            params = []
            
            if min_quality_score is not None:
                conditions.append(f"quality_score >= ${len(params) + 1}")
                params.append(min_quality_score)
            
            # Add other conditions like "has contact_email", "is not in a 'do not contact' list", etc.
            conditions.append("contact_email IS NOT NULL AND contact_email != ''")


            where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
            
            # Order by quality_score desc (if available), then by recency of last_posted_at or creation
            query = f"""
                SELECT * FROM media
                {where_clause}
                ORDER BY quality_score DESC NULLS LAST, last_posted_at DESC NULLS LAST, created_at DESC
                LIMIT ${len(params) + 1};
            """
            params.append(limit)
            
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching media for recommendation: {e}")
            return []
        
async def link_person_to_media(media_id: int, person_id: int, role: str) -> bool:
    """
    Creates a link in the media_people table between a media and a person (e.g., a host).
    Uses ON CONFLICT DO NOTHING to avoid errors if the link already exists.
    """
    query = """
    INSERT INTO media_people (media_id, person_id, show_role)
    VALUES ($1, $2, $3)
    ON CONFLICT (media_id, person_id) DO NOTHING;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            await conn.execute(query, media_id, person_id, role)
            logger.info(f"Ensured link between media_id {media_id} and person_id {person_id} with role '{role}'.")
            return True
        except Exception as e:
            logger.error(f"Error linking person {person_id} to media {media_id}: {e}", exc_info=True)
            return False

async def check_campaign_media_discovery_exists(campaign_id: uuid.UUID, media_id: int, pool: Optional[asyncpg.Pool] = None) -> bool:
    """
    Check if a campaign-media discovery record already exists.
    """
    query = """
    SELECT EXISTS(
        SELECT 1 FROM campaign_media_discoveries 
        WHERE campaign_id = $1 AND media_id = $2
    );
    """
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.fetchval(query, campaign_id, media_id)
            return result
        except Exception as e:
            logger.debug(f"Could not check campaign media discovery (table may not exist): {e}")
            return False

async def track_campaign_media_discovery(campaign_id: uuid.UUID, media_id: int, keyword: str, pool: Optional[asyncpg.Pool] = None) -> bool:
    """
    Track that a media was discovered for a campaign during discovery phase.
    This will be used later to create match suggestions after enrichment.
    Returns True if a NEW record was created, False if it already existed or on error.
    """
    query = """
    INSERT INTO campaign_media_discoveries (campaign_id, media_id, discovery_keyword, discovered_at)
    VALUES ($1, $2, $3, NOW())
    ON CONFLICT (campaign_id, media_id) 
    DO UPDATE SET 
        discovery_keyword = EXCLUDED.discovery_keyword,
        discovered_at = NOW()
    RETURNING (xmax = 0) AS inserted;
    """
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.fetchrow(query, campaign_id, media_id, keyword)
            is_new = result['inserted'] if result else False
            logger.debug(f"{'Created new' if is_new else 'Updated existing'} discovery for media {media_id}, campaign {campaign_id}")
            return is_new
        except Exception as e:
            # Table might not exist yet - this is expected during transition
            logger.debug(f"Could not track campaign media discovery (table may not exist): {e}")
            return False

async def get_enriched_media_for_campaigns() -> List[Dict[str, Any]]:
    """
    Get media that have been discovered for campaigns and are ready for match creation.
    Returns media that are enriched and have episodes analyzed.
    """
    query = """
    SELECT DISTINCT cmd.campaign_id, cmd.media_id, cmd.discovery_keyword, m.name as media_name
    FROM campaign_media_discoveries cmd
    JOIN media m ON cmd.media_id = m.media_id
    LEFT JOIN match_suggestions ms ON cmd.campaign_id = ms.campaign_id AND cmd.media_id = ms.media_id
    WHERE ms.match_id IS NULL  -- No match suggestion created yet
    AND m.last_enriched_timestamp IS NOT NULL  -- Has been enriched
    AND m.quality_score IS NOT NULL  -- Quality score calculated
    AND EXISTS (
        SELECT 1 FROM episodes e 
        WHERE e.media_id = m.media_id 
        AND e.ai_analysis_done = TRUE
        LIMIT 3  -- At least 3 episodes analyzed
    )
    ORDER BY cmd.discovered_at ASC
    LIMIT 100;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query)
            return [dict(row) for row in rows]
        except Exception as e:
            # Table might not exist yet - this is expected during transition
            logger.debug(f"Could not fetch enriched media for campaigns (table may not exist): {e}")
            return []

async def update_media_ai_description(media_id: int, ai_description: str) -> bool:
    """Updates the AI-generated description for a media item."""
    query = """
    UPDATE media
    SET ai_description = $1, updated_at = NOW()
    WHERE media_id = $2
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            await conn.execute(query, ai_description, media_id)
            logger.info(f"Updated AI description for media {media_id}")
            return True
        except Exception as e:
            logger.error(f"Error updating AI description for media {media_id}: {e}")
            return False

async def update_media_embedding(media_id: int, embedding: list) -> bool:
    """Updates the embedding vector for a media item."""
    query = """
    UPDATE media
    SET embedding = $1, updated_at = NOW()
    WHERE media_id = $2
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Convert embedding to proper vector format
            if isinstance(embedding, list):
                embedding_str = '[' + ','.join(map(str, embedding)) + ']'
            else:
                embedding_str = str(embedding)
            
            await conn.execute(query, embedding_str, media_id)
            logger.info(f"Updated embedding for media {media_id}")
            return True
        except Exception as e:
            logger.error(f"Error updating embedding for media {media_id}: {e}")
            return False

async def search_media_by_keywords(keywords: List[str], limit: int = 20) -> List[Dict[str, Any]]:
    """Performs a full-text search on the media table against name, description, and ai_description."""
    if not keywords:
        return []

    # Process keywords to handle multi-word terms properly
    processed_keywords = []
    for keyword in keywords:
        # Remove leading/trailing whitespace
        keyword = keyword.strip()
        if not keyword:
            continue
            
        # For multi-word terms, replace spaces with & to create a phrase
        if ' ' in keyword:
            # Use & to connect words within a phrase
            processed_keyword = keyword.replace(' ', ' & ')
            # Wrap in parentheses to group them
            processed_keywords.append(f"({processed_keyword})")
        else:
            # Single word keywords can be used as-is
            processed_keywords.append(keyword)
    
    if not processed_keywords:
        return []
    
    # Join with OR operator
    tsquery_str = " | ".join(processed_keywords)
    logger.debug(f"Processed tsquery: {tsquery_str} from keywords: {keywords}")

    query = """
    SELECT
        media_id,
        name,
        description,
        ai_description,
        image_url,
        website,
        host_names,
        source_api,
        total_reach,
        audience_size,
        ts_rank_cd(to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, '') || ' ' || coalesce(ai_description, '')), to_tsquery('english', $1)) AS rank
    FROM media
    WHERE to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, '') || ' ' || coalesce(ai_description, '')) @@ to_tsquery('english', $1)
    ORDER BY rank DESC
    LIMIT $2;
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, tsquery_str, limit)
            logger.info(f"Found {len(rows)} media records matching keywords: {keywords}")
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error searching media by keywords: {e}")
            return []

async def get_comprehensive_media_details(media_id: int, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    """
    Fetches comprehensive media details for user viewing.
    Returns only information relevant to podcast guests/clients making decisions.
    """
    # Main query to get user-relevant media details
    media_query = """
    SELECT
        m.media_id,
        m.name,
        m.title,
        m.description,
        m.ai_description,
        m.website,
        m.image_url,
        m.language,
        m.category,
        m.rss_categories,
        m.host_names,
        m.audience_size,
        m.total_reach,
        -- Social media links
        m.podcast_twitter_url,
        m.podcast_linkedin_url,
        m.podcast_instagram_url,
        m.podcast_facebook_url,
        m.podcast_youtube_url,
        m.podcast_tiktok_url,
        m.podcast_other_social_url,
        -- Social follower counts
        m.twitter_followers,
        m.linkedin_connections,
        m.instagram_followers,
        m.tiktok_followers,
        m.facebook_likes,
        m.youtube_subscribers,
        -- Ratings
        m.itunes_rating_average,
        m.itunes_rating_count,
        m.spotify_rating_average,
        m.spotify_rating_count,
        m.listen_score,
        m.listen_score_global_rank,
        -- Calculate total reach if not already stored
        COALESCE(m.total_reach, 
            COALESCE(m.audience_size, 0) + 
            COALESCE(m.twitter_followers, 0) + 
            COALESCE(m.linkedin_connections, 0) + 
            COALESCE(m.instagram_followers, 0) + 
            COALESCE(m.tiktok_followers, 0) + 
            COALESCE(m.facebook_likes, 0) + 
            COALESCE(m.youtube_subscribers, 0)
        ) as calculated_total_reach,
        -- User-relevant episode statistics
        m.total_episodes,  -- Use the total_episodes field from media table (actual podcast total)
        (SELECT MAX(publish_date) FROM episodes WHERE media_id = m.media_id) as latest_episode_date,
        (SELECT MIN(publish_date) FROM episodes WHERE media_id = m.media_id) as first_episode_date,
        -- Average episode duration in minutes
        (SELECT AVG(duration_sec)/60 FROM episodes WHERE media_id = m.media_id AND duration_sec IS NOT NULL) as avg_episode_duration_minutes,
        -- Publishing frequency in days
        m.publishing_frequency_days,
        -- Recent themes and keywords for user interest
        (SELECT array_agg(DISTINCT theme ORDER BY theme)
         FROM (
             SELECT unnest(episode_themes) as theme
             FROM episodes 
             WHERE media_id = m.media_id 
             AND episode_themes IS NOT NULL
             AND publish_date > CURRENT_DATE - INTERVAL '90 days'
             LIMIT 30
         ) t) as recent_themes,
        (SELECT array_agg(DISTINCT keyword ORDER BY keyword)
         FROM (
             SELECT unnest(episode_keywords) as keyword
             FROM episodes 
             WHERE media_id = m.media_id 
             AND episode_keywords IS NOT NULL
             AND publish_date > CURRENT_DATE - INTERVAL '90 days'
             LIMIT 30
         ) t) as recent_topics,
        -- Notable guests
        (SELECT array_agg(DISTINCT guest_names ORDER BY guest_names) 
         FROM episodes 
         WHERE media_id = m.media_id 
         AND guest_names IS NOT NULL 
         AND guest_names != ''
         AND publish_date > CURRENT_DATE - INTERVAL '180 days'
         LIMIT 20) as notable_guests,
        -- Is the podcast currently active?
        CASE 
            WHEN (SELECT MAX(publish_date) FROM episodes WHERE media_id = m.media_id) > CURRENT_DATE - INTERVAL '90 days'
            THEN true 
            ELSE false 
        END as is_active
    FROM media m
    WHERE m.media_id = $1;
    """
    
    # Query for recent episodes - user-friendly info only
    recent_episodes_query = """
    SELECT 
        episode_id,
        title,
        publish_date,
        duration_sec,
        CASE 
            WHEN duration_sec IS NOT NULL 
            THEN CONCAT(duration_sec / 60, ':', LPAD((duration_sec % 60)::text, 2, '0'))
            ELSE NULL 
        END as duration_formatted,
        COALESCE(ai_episode_summary, episode_summary) as summary,
        episode_url,
        direct_audio_url,
        guest_names,
        episode_themes,
        episode_keywords
    FROM episodes
    WHERE media_id = $1
    ORDER BY publish_date DESC
    LIMIT 10;
    """
    
    if pool is None:
        pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        try:
            # Fetch main media data
            media_row = await conn.fetchrow(media_query, media_id)
            if not media_row:
                logger.debug(f"Media not found: {media_id}")
                return None
            
            media_data = dict(media_row)
            
            # Clean up internal fields that might have leaked through
            fields_to_remove = [
                'embedding', 'fetched_episodes', 'source_api', 'api_id', 
                'last_enriched_timestamp', 'last_fetched_at', 'company_id',
                'social_stats_last_fetched_at', 'last_manual_update_ts',
                'website_source', 'website_confidence', 'contact_email_source',
                'contact_email_confidence', 'host_names_source', 'host_names_confidence',
                'host_names_discovery_sources', 'host_names_discovery_confidence',
                'host_names_last_verified', 'quality_score_recency', 'quality_score_frequency',
                'quality_score_audience', 'quality_score_social', 'quality_score_last_calculated',
                'episode_summaries_compiled', 'created_at', 'updated_at',
                'rss_owner_name', 'rss_owner_email', 'rss_explicit', 'rss_url', 'rss_feed_url'
            ]
            
            for field in fields_to_remove:
                media_data.pop(field, None)
            
            # Fetch recent episodes
            episodes_rows = await conn.fetch(recent_episodes_query, media_id)
            media_data['recent_episodes'] = [dict(row) for row in episodes_rows]
            
            # Add user-friendly social media presence summary
            social_presence = {
                'total_followers': media_data.get('calculated_total_reach', 0),
                'platforms': []
            }
            
            if media_data.get('podcast_twitter_url'):
                social_presence['platforms'].append({
                    'name': 'Twitter',
                    'url': media_data['podcast_twitter_url'],
                    'followers': media_data.get('twitter_followers')
                })
            if media_data.get('podcast_linkedin_url'):
                social_presence['platforms'].append({
                    'name': 'LinkedIn', 
                    'url': media_data['podcast_linkedin_url'],
                    'followers': media_data.get('linkedin_connections')
                })
            if media_data.get('podcast_instagram_url'):
                social_presence['platforms'].append({
                    'name': 'Instagram',
                    'url': media_data['podcast_instagram_url'],
                    'followers': media_data.get('instagram_followers')
                })
            if media_data.get('podcast_youtube_url'):
                social_presence['platforms'].append({
                    'name': 'YouTube',
                    'url': media_data['podcast_youtube_url'],
                    'subscribers': media_data.get('youtube_subscribers')
                })
            if media_data.get('podcast_facebook_url'):
                social_presence['platforms'].append({
                    'name': 'Facebook',
                    'url': media_data['podcast_facebook_url'],
                    'followers': media_data.get('facebook_likes')
                })
            if media_data.get('podcast_tiktok_url'):
                social_presence['platforms'].append({
                    'name': 'TikTok',
                    'url': media_data['podcast_tiktok_url'],
                    'followers': media_data.get('tiktok_followers')
                })
                
            media_data['social_presence'] = social_presence
            
            # Format publishing frequency for display
            if media_data.get('publishing_frequency_days'):
                freq = media_data['publishing_frequency_days']
                if freq <= 1:
                    media_data['publishing_schedule'] = 'Daily'
                elif freq <= 3:
                    media_data['publishing_schedule'] = 'Multiple times per week'
                elif freq <= 7:
                    media_data['publishing_schedule'] = 'Weekly'
                elif freq <= 14:
                    media_data['publishing_schedule'] = 'Bi-weekly'
                elif freq <= 30:
                    media_data['publishing_schedule'] = 'Monthly'
                else:
                    media_data['publishing_schedule'] = f'Every {int(freq)} days'
            
            logger.info(f"Retrieved user-friendly comprehensive details for media {media_id}")
            return media_data
            
        except Exception as e:
            logger.exception(f"Error fetching comprehensive media details for {media_id}: {e}")
            raise

def calculate_data_completeness(media_data: Dict[str, Any]) -> float:
    """Calculate how complete the media data is as a percentage."""
    important_fields = [
        'name', 'description', 'website', 'contact_email', 'image_url',
        'host_names', 'total_episodes', 'audience_size',
        'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url'
    ]

    filled_fields = sum(1 for field in important_fields if media_data.get(field))
    return round((filled_fields / len(important_fields)) * 100, 2)

async def get_media_by_spotify_id(spotify_id: str, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    """
    Get media by Spotify ID for deduplication.
    Used to detect duplicates when discovering podcasts.
    """
    query = "SELECT * FROM media WHERE podcast_spotify_id = $1 LIMIT 1;"
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, spotify_id)
            if not row:
                logger.debug(f"Media not found by Spotify ID: {spotify_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching media by Spotify ID {spotify_id}: {e}")
            raise

async def get_media_by_itunes_id(itunes_id: str, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    """
    Get media by iTunes ID for deduplication.
    Used to detect duplicates when discovering podcasts.
    """
    query = "SELECT * FROM media WHERE itunes_id = $1 LIMIT 1;"
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, itunes_id)
            if not row:
                logger.debug(f"Media not found by iTunes ID: {itunes_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching media by iTunes ID {itunes_id}: {e}")
            raise


async def update_media_quality_aggregates(
    media_id: int,
    average_guest_caliber: Optional[float] = None,
    average_professionalism: Optional[float] = None,
    content_depth: Optional[str] = None,
    quality_sample_size: Optional[int] = None,
    pool: Optional[asyncpg.Pool] = None
) -> Optional[Dict[str, Any]]:
    """
    Update quality aggregate fields for a media/podcast.

    Args:
        media_id: The media ID to update
        average_guest_caliber: Average guest caliber score (0-100) across analyzed episodes
        average_professionalism: Average host professionalism score (0-100) across analyzed episodes
        content_depth: Content depth tier ('high', 'medium', 'low') based on average_guest_caliber
        quality_sample_size: Number of episodes used to calculate aggregates
        pool: Optional database connection pool

    Returns:
        Dictionary with updated media data, or None if media not found

    Example:
        >>> result = await update_media_quality_aggregates(
        ...     media_id=123,
        ...     average_guest_caliber=78.5,
        ...     average_professionalism=82.3,
        ...     content_depth='high',
        ...     quality_sample_size=10
        ... )
    """
    # Build dynamic update query based on provided parameters
    update_fields = []
    params = [media_id]
    param_counter = 2

    if average_guest_caliber is not None:
        update_fields.append(f"average_guest_caliber = ${param_counter}")
        params.append(average_guest_caliber)
        param_counter += 1

    if average_professionalism is not None:
        update_fields.append(f"average_professionalism = ${param_counter}")
        params.append(average_professionalism)
        param_counter += 1

    if content_depth is not None:
        update_fields.append(f"content_depth = ${param_counter}")
        params.append(content_depth)
        param_counter += 1

    if quality_sample_size is not None:
        update_fields.append(f"quality_sample_size = ${param_counter}")
        params.append(quality_sample_size)
        param_counter += 1

    # If no fields to update, return current data
    if not update_fields:
        logger.warning(f"No quality aggregate fields provided for media {media_id}")
        return await get_media_by_id(media_id, pool=pool)

    query = f"""
    UPDATE media
    SET {', '.join(update_fields)}
    WHERE media_id = $1
    RETURNING *;
    """

    if pool is None:
        pool = await get_db_pool()

    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *params)

            if not row:
                logger.warning(f"Media {media_id} not found during quality aggregate update")
                return None

            logger.info(
                f"Updated quality aggregates for media {media_id}: "
                f"guest_caliber={average_guest_caliber}, "
                f"professionalism={average_professionalism}, "
                f"content_depth={content_depth}, "
                f"sample_size={quality_sample_size}"
            )

            return dict(row)

        except Exception as e:
            logger.exception(f"Error updating quality aggregates for media {media_id}: {e}")
            raise