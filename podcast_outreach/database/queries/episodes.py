# podcast_outreach/database/queries/episodes.py
import logging
import re
import json
import numpy as np
from typing import Any, Dict, Optional, List, Set, Tuple
from datetime import datetime, date
import asyncpg
 
from podcast_outreach.database.connection import get_db_pool, get_background_task_pool
 
logger = logging.getLogger(__name__)
 
async def insert_episode(episode_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Insert a single episode record and return it."""
    query = """
    INSERT INTO episodes (
        media_id, title, publish_date, duration_sec, episode_summary,
        episode_url, direct_audio_url, transcript, transcribe, downloaded, guest_names,
        host_names, source_api, api_episode_id, ai_episode_summary, embedding,
        episode_themes, episode_keywords, ai_analysis_done
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19)
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                episode_data["media_id"],
                episode_data["title"],
                episode_data["publish_date"],
                episode_data.get("duration_sec"),
                episode_data.get("episode_summary"),
                episode_data.get("episode_url"),
                episode_data.get("direct_audio_url"),
                episode_data.get("transcript"),
                episode_data.get("transcribe", False), # Default to False
                episode_data.get("downloaded", False),
                episode_data.get("guest_names"),
                episode_data.get("host_names"),
                episode_data.get("source_api"),
                episode_data.get("api_episode_id"),
                episode_data.get("ai_episode_summary"),
                episode_data.get("embedding"),
                episode_data.get("episode_themes"),
                episode_data.get("episode_keywords"),
                episode_data.get("ai_analysis_done", False),
            )
            return dict(row) if row else None
        except Exception as e:
            logger.exception("Error inserting episode for media_id %s: %s", episode_data.get("media_id"), e)
            return None

async def insert_episodes_batch(episodes_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Inserts multiple episode records in a single batch operation."""
    if not episodes_data:
        return []

    # Column list for clarity and easier modification
    columns = [
        "media_id", "title", "publish_date", "duration_sec", "episode_summary",
        "episode_url", "transcript", "transcribe", "downloaded", "guest_names",
        "host_names", "source_api", "api_episode_id", "ai_episode_summary", "embedding",
        "episode_themes", "episode_keywords", "ai_analysis_done"
    ]
    
    # Generate placeholders like $1, $2, ..., $N
    placeholders = ", ".join([f"${i+1}" for i in range(len(columns))])
    
    query = f"""
    INSERT INTO episodes ({', '.join(columns)}) 
    VALUES ({placeholders})
    ON CONFLICT DO NOTHING -- Added to prevent errors if an episode is somehow processed twice
    RETURNING *;
    """
    
    records = []
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                for episode_data in episodes_data:
                    # Prepare values in the correct order corresponding to columns list
                    values_tuple = tuple(episode_data.get(col) for col in columns)
                    current_values = list(values_tuple)
                    if episode_data.get("transcribe") is None:
                        current_values[columns.index("transcribe")] = False
                    if episode_data.get("downloaded") is None:
                        current_values[columns.index("downloaded")] = False
                    if episode_data.get("ai_analysis_done") is None:
                        current_values[columns.index("ai_analysis_done")] = False
                    
                    row = await conn.fetchrow(query, *current_values)
                    if row:
                        records.append(dict(row))
                logger.info(f"Successfully inserted {len(records)} episodes in batch.")
                return records
            except Exception as e:
                logger.exception("Error inserting episodes batch: %s", e)
                raise # Re-raise to trigger transaction rollback
 
async def delete_oldest_episodes(media_id: int, keep_count: int = 10) -> int:
    """Delete episodes beyond the most recent `keep_count` for a media."""
    query = """
    DELETE FROM episodes
    WHERE media_id = $1 AND episode_id NOT IN (
        SELECT episode_id FROM episodes
        WHERE media_id = $1
        ORDER BY publish_date DESC, episode_id DESC
        LIMIT $2
    )
    RETURNING episode_id;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, keep_count)
            deleted = len(rows)
            logger.info("Deleted %s old episodes for media_id %s", deleted, media_id)
            return deleted
        except Exception as e:
            logger.exception("Error deleting old episodes for media_id %s: %s", media_id, e)
            return 0
 
async def flag_specific_episodes_for_transcription(media_id: int, episode_ids_to_flag: List[int]) -> int:
    """
    Atomically sets `transcribe` to TRUE for specific episode IDs and FALSE for all others of that media.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                # Step 1: Set all to FALSE first for this media_id
                await conn.execute(
                    "UPDATE episodes SET transcribe = FALSE WHERE media_id = $1",
                    media_id
                )
                
                # Step 2: Set specific episodes to TRUE
                if episode_ids_to_flag:
                    # Use `unnest` for performance with a list of IDs
                    update_query = """
                    UPDATE episodes
                    SET transcribe = TRUE
                    WHERE media_id = $1 AND episode_id = ANY($2::int[])
                    RETURNING episode_id;
                    """
                    flagged_rows = await conn.fetch(update_query, media_id, episode_ids_to_flag)
                    flagged_count = len(flagged_rows)
                    logger.info(f"Specifically flagged {flagged_count} episodes for transcription for media_id {media_id}")
                    return flagged_count
                return 0
            except Exception as e:
                logger.exception(f"Error in flag_specific_episodes_for_transcription for media_id {media_id}: {e}")
                raise

async def fetch_episodes_for_transcription(limit: int = 20, pool: Optional[Any] = None) -> list[Dict[str, Any]]:
    """
    Return episodes that need transcription, prioritized by campaign relevance.

    Prioritization tiers (calculated dynamically from campaign_media_discoveries):
    - TIER 1 (Highest): Episodes blocking enrichment completion (enrichment_status IN 'pending', 'in_progress')
    - TIER 2 (High): Episodes needed for AI description generation (enrichment done, vetting pending, no ai_description)
    - TIER 3 (Normal): Other campaign-relevant episodes
    - TIER 4 (Low): Non-campaign episodes

    Within each tier, prefer recent episodes (publish_date DESC).

    IMPORTANT: When no pool is provided, this function uses get_background_task_pool()
    instead of get_db_pool() because it's primarily called from background transcription
    tasks. Using the frontend pool can cause timeout errors during long-running operations.

    See: Database connection issues fix - 2025-06-20
    See: Campaign prioritization implementation - 2025-11-21
    """
    query = """
    WITH campaign_media AS (
        SELECT DISTINCT
            cmd.media_id,
            -- Calculate priority tier dynamically from existing fields
            CASE
                -- TIER 1: Blocking enrichment (highest priority)
                WHEN cmd.enrichment_status IN ('pending', 'in_progress') THEN 1

                -- TIER 2: Enrichment done, vetting pending, needs ai_description
                WHEN cmd.enrichment_status = 'completed'
                    AND cmd.vetting_status = 'pending'
                    AND NOT EXISTS (
                        SELECT 1 FROM media m
                        WHERE m.media_id = cmd.media_id
                        AND m.ai_description IS NOT NULL
                        AND m.ai_description != ''
                    ) THEN 2

                -- TIER 3: Other campaign-relevant media
                ELSE 3
            END as priority_tier
        FROM campaign_media_discoveries cmd
        WHERE cmd.created_at >= NOW() - INTERVAL '90 days'  -- Active campaigns only
    )
    SELECT
        e.episode_id,
        e.media_id,
        e.episode_url,
        e.title,
        e.direct_audio_url,
        e.duration_sec,
        COALESCE(cm.priority_tier, 4) as priority_tier
    FROM episodes e
    LEFT JOIN campaign_media cm ON e.media_id = cm.media_id
    WHERE e.transcribe = TRUE
        AND (e.transcript IS NULL OR e.transcript = '')
        AND (e.audio_url_status IS NULL OR e.audio_url_status IN ('available', 'refreshed'))
        AND (e.audio_url_failure_count IS NULL OR e.audio_url_failure_count < 3)
    ORDER BY
        COALESCE(cm.priority_tier, 4) ASC,  -- Lower tier number = higher priority
        e.publish_date DESC NULLS LAST,      -- Within same tier, prefer recent episodes
        e.episode_id DESC                     -- Tie-breaker
    LIMIT $1;
    """
    # Use background task pool when no specific pool provided (transcription is a background task)
    if pool is None:
        pool_to_use = await get_background_task_pool()
    else:
        pool_to_use = pool
    async with pool_to_use.acquire() as conn:
        try:
            rows = await conn.fetch(query, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception("Error fetching episodes for transcription: %s", e)
            return []

async def get_transcription_queue_stats(pool: Optional[Any] = None) -> Dict[str, Any]:
    """
    Get statistics about the transcription queue by priority tier.

    Returns distribution of episodes across the 4 priority tiers:
    - TIER 1: Episodes blocking enrichment completion
    - TIER 2: Episodes needed for AI description generation
    - TIER 3: Other campaign-relevant episodes
    - TIER 4: Non-campaign episodes

    Useful for monitoring prioritization effectiveness.

    See: Campaign prioritization implementation - 2025-11-21
    """
    query = """
    WITH campaign_media AS (
        SELECT DISTINCT
            cmd.media_id,
            CASE
                WHEN cmd.enrichment_status IN ('pending', 'in_progress') THEN 1
                WHEN cmd.enrichment_status = 'completed'
                    AND cmd.vetting_status = 'pending'
                    AND NOT EXISTS (
                        SELECT 1 FROM media m
                        WHERE m.media_id = cmd.media_id
                        AND m.ai_description IS NOT NULL
                        AND m.ai_description != ''
                    ) THEN 2
                ELSE 3
            END as priority_tier
        FROM campaign_media_discoveries cmd
        WHERE cmd.created_at >= NOW() - INTERVAL '90 days'
    )
    SELECT
        COALESCE(cm.priority_tier, 4) as tier,
        COUNT(*) as episode_count,
        COUNT(DISTINCT e.media_id) as podcast_count
    FROM episodes e
    LEFT JOIN campaign_media cm ON e.media_id = cm.media_id
    WHERE e.transcribe = TRUE
        AND (e.transcript IS NULL OR e.transcript = '')
        AND (e.direct_audio_url IS NOT NULL OR e.episode_url IS NOT NULL)
    GROUP BY COALESCE(cm.priority_tier, 4)
    ORDER BY tier ASC
    """

    if pool is None:
        pool_to_use = await get_background_task_pool()
    else:
        pool_to_use = pool

    async with pool_to_use.acquire() as conn:
        try:
            rows = await conn.fetch(query)

            # Convert to dict with tier names
            tier_names = {
                1: 'blocking_enrichment',
                2: 'blocking_vetting',
                3: 'campaign_relevant',
                4: 'non_campaign'
            }

            stats = {
                'by_tier': {},
                'total_episodes': 0,
                'total_podcasts': set()
            }

            for row in rows:
                tier = row['tier']
                tier_name = tier_names.get(tier, f'tier_{tier}')
                stats['by_tier'][tier_name] = {
                    'tier_number': tier,
                    'episode_count': row['episode_count'],
                    'podcast_count': row['podcast_count']
                }
                stats['total_episodes'] += row['episode_count']

            return stats

        except Exception as e:
            logger.exception("Error fetching transcription queue stats: %s", e)
            return {
                'by_tier': {},
                'total_episodes': 0,
                'error': str(e)
            }

async def fetch_episodes_for_analysis(limit: int = 20, pool: Optional[Any] = None) -> list[Dict[str, Any]]:
    """Return episodes that need AI analysis (have transcript/summary but no analysis done)."""
    query = """
    SELECT episode_id, media_id, title, transcript, ai_episode_summary, episode_summary
    FROM episodes
    WHERE ai_analysis_done = FALSE 
    AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL OR episode_summary IS NOT NULL)
    AND (transcript != '' OR ai_episode_summary != '' OR episode_summary != '')
    ORDER BY created_at ASC
    LIMIT $1;
    """
    if pool is None:
        pool_to_use = await get_db_pool()
    else:
        pool_to_use = pool
    async with pool_to_use.acquire() as conn:
        try:
            rows = await conn.fetch(query, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception("Error fetching episodes for analysis: %s", e)
            return []
 
async def update_episode_transcription(
    episode_id: int,
    transcript: str,
    summary: str | None = None,
    embedding: list[float] | None = None,
    max_retries: int = 3,
    pool: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """
    Update an episode with its transcript and optional summary/embedding.
    
    IMPORTANT: When no pool is provided, this function uses get_background_task_pool()
    instead of get_db_pool() because it's called from background transcription tasks.
    This prevents "TimeoutError" and "Control plane request failed" errors that occur
    when using the frontend pool for long-running operations.
    
    See: Database connection issues fix - 2025-06-20
    """
    set_clauses = ["transcript = $1", "downloaded = TRUE", "updated_at = NOW()"]
    values = [transcript]
    idx = 2
    if summary is not None:
        set_clauses.append(f"ai_episode_summary = ${idx}")
        values.append(summary)
        idx += 1
    if embedding is not None:
        set_clauses.append(f"embedding = ${idx}")
        # Convert to proper pgvector format
        import numpy as np
        
        # Debug logging to see what type of embedding we're getting
        logger.debug(f"Embedding type: {type(embedding)}, first 100 chars: {str(embedding)[:100]}")
        
        # Handle different input types
        if isinstance(embedding, (list, tuple)):
            # Convert list/tuple to vector string
            embedding_str = '[' + ','.join(map(str, embedding)) + ']'
            values.append(embedding_str)
        elif isinstance(embedding, np.ndarray):
            # Convert numpy array to vector string
            embedding_str = '[' + ','.join(map(str, embedding.tolist())) + ']'
            values.append(embedding_str)
        elif isinstance(embedding, str):
            # If it's already a string, check if it's a numpy string representation
            if embedding.startswith("np.str_('") and embedding.endswith("')"):
                # Extract the actual vector string from numpy representation
                clean_embedding = embedding[9:-2]  # Remove np.str_(' and ')
                values.append(clean_embedding)
            elif embedding.startswith("np.float") or embedding.startswith("array("):
                # Handle other numpy string representations
                import re
                # Extract numbers from numpy string using regex
                numbers = re.findall(r'-?\d+\.?\d*(?:[eE][+-]?\d+)?', embedding)
                if numbers:
                    embedding_str = '[' + ','.join(numbers) + ']'
                    values.append(embedding_str)
                else:
                    values.append(embedding)
            elif embedding.startswith('[') and embedding.endswith(']'):
                # Already in correct format
                values.append(embedding)
            else:
                # Try to parse as comma-separated values
                try:
                    # Convert to list and back to proper format
                    nums = [float(x.strip()) for x in embedding.split(',')]
                    embedding_str = '[' + ','.join(map(str, nums)) + ']'
                    values.append(embedding_str)
                except:
                    # If all else fails, pass as is
                    values.append(embedding)
        else:
            values.append(str(embedding))
        idx += 1
    query = f"""
    UPDATE episodes
    SET {', '.join(set_clauses)}
    WHERE episode_id = ${idx}
    RETURNING *;
    """
    values.append(episode_id)
    
    for attempt in range(max_retries + 1):
        try:
            # Use background task pool when no specific pool provided (this is called from background tasks)
            if pool is None:
                pool_to_use = await get_background_task_pool()
            else:
                pool_to_use = pool
            async with pool_to_use.acquire() as conn:
                row = await conn.fetchrow(query, *values)
                return dict(row) if row else None
        except Exception as e:
            if attempt < max_retries and "connection is closed" in str(e).lower():
                logger.warning(f"Connection closed during episode update (attempt {attempt + 1}/{max_retries + 1}), retrying...")
                # Force background task pool reset and retry (not frontend pool)
                from podcast_outreach.database.connection import reset_background_task_pool
                try:
                    await reset_background_task_pool()
                except:
                    pass  # If reset fails, continue with retry anyway
                import asyncio
                await asyncio.sleep(0.5)  # Brief delay before retry
                continue
            else:
                logger.exception("Error updating transcription for episode %s: %s", episode_id, e)
                return None
    
    return None

async def update_episode_audio_url(episode_id: int, audio_url: str, pool: Optional[Any] = None) -> bool:
    """Update an episode's audio URL."""
    query = """
    UPDATE episodes 
    SET direct_audio_url = $1, updated_at = NOW()
    WHERE episode_id = $2
    """
    try:
        if pool is None:
            pool_to_use = await get_db_pool()
        else:
            pool_to_use = pool
        async with pool_to_use.acquire() as conn:
            await conn.execute(query, audio_url, episode_id)
            return True
    except Exception as e:
        logger.error(f"Error updating audio URL for episode {episode_id}: {e}")
        return False

async def get_episode_by_id(episode_id: int, pool: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    """Get episode by ID."""
    query = "SELECT * FROM episodes WHERE episode_id = $1"
    try:
        if pool is None:
            pool_to_use = await get_db_pool()
        else:
            pool_to_use = pool
        async with pool_to_use.acquire() as conn:
            row = await conn.fetchrow(query, episode_id)
            return dict(row) if row else None
    except Exception as e:
        logger.error(f"Error fetching episode {episode_id}: {e}")
        return None
 
async def get_episodes_needing_analysis(media_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    """
    Get episodes that need quality score analysis.

    Returns episodes WHERE:
    - Has content (transcript, ai_episode_summary, or episode_summary)
    - Missing quality scores OR not analyzed yet

    This catches both:
    - New episodes that haven't been analyzed
    - Old episodes with summaries but missing quality scores (from pre-quality-scoring system)
    """
    query = """
    SELECT episode_id, title, publish_date, transcript, episode_summary, ai_episode_summary
    FROM episodes
    WHERE media_id = $1
    AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL OR episode_summary IS NOT NULL)
    AND (
        ai_analysis_done = FALSE
        OR ai_analysis_done IS NULL
        OR guest_caliber_score IS NULL
        OR host_professionalism_score IS NULL
    )
    ORDER BY publish_date DESC
    LIMIT $2;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching episodes needing analysis for media {media_id}: {e}")
            return []

async def get_episodes_for_media_with_content(media_id: int, limit: int = None) -> List[Dict[str, Any]]:
    """
    Fetches episodes for a given media_id that have either an AI summary or a transcript,
    and their embeddings if available.
    """
    if limit is not None:
        query = """
        SELECT episode_id, title, publish_date, episode_summary, ai_episode_summary, transcript, embedding
        FROM episodes
        WHERE media_id = $1 AND (ai_episode_summary IS NOT NULL OR transcript IS NOT NULL)
        ORDER BY publish_date DESC
        LIMIT $2;
        """
    else:
        query = """
        SELECT episode_id, title, publish_date, episode_summary, ai_episode_summary, transcript, embedding
        FROM episodes
        WHERE media_id = $1 AND (ai_episode_summary IS NOT NULL OR transcript IS NOT NULL)
        ORDER BY publish_date DESC;
        """
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            if limit is not None:
                rows = await conn.fetch(query, media_id, limit)
            else:
                rows = await conn.fetch(query, media_id)
            
            results = []
            for row in rows:
                episode = dict(row)
                # Convert vector string to numpy array if needed
                if episode.get('embedding') and isinstance(episode['embedding'], str):
                    # PostgreSQL returns vectors as strings like '[0.1, 0.2, ...]'
                    try:
                        episode['embedding'] = np.array(eval(episode['embedding']))
                    except:
                        # If eval fails, try parsing as JSON
                        try:
                            episode['embedding'] = np.array(json.loads(episode['embedding']))
                        except:
                            logger.warning(f"Could not parse embedding for episode {episode['episode_id']}")
                            episode['embedding'] = None
                results.append(episode)
            return results
    except Exception as e:
        logger.exception(f"Error fetching episodes with content for media_id {media_id}: {e}")
        return []

async def get_existing_episode_identifiers(media_id: int) -> Set[Tuple[str, datetime.date]]:
    """
    Fetches a set of (title, publish_date) tuples for existing episodes of a given media.
    Used to prevent duplicate insertions.
    """
    query = """
    SELECT title, publish_date FROM episodes WHERE media_id = $1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id)
            return {(r['title'], r['publish_date']) for r in rows}
        except Exception as e:
            logger.exception(f"Error fetching existing episode identifiers for media_id {media_id}: {e}")
            return set()

# NEW: Function to fetch a single episode by ID
async def get_episode_by_id(episode_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a single episode record by its ID."""
    query = "SELECT * FROM episodes WHERE episode_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, episode_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching episode {episode_id}: {e}")
            return None

# NEW: Function to update episode analysis data
async def update_episode_analysis_data(
    episode_id: int,
    host_names: Optional[List[str]] = None,
    guest_names: Optional[List[str]] = None,
    episode_themes: Optional[List[str]] = None,
    episode_keywords: Optional[List[str]] = None,
    guest_caliber_score: Optional[int] = None,
    guest_caliber_rationale: Optional[str] = None,
    host_professionalism_score: Optional[int] = None,
    host_professionalism_rationale: Optional[str] = None,
    ai_analysis_done: bool = True
) -> Optional[Dict[str, Any]]:
    """
    Updates an episode record with AI analysis results including quality scores.

    Args:
        episode_id: Episode ID to update
        host_names: List of host names identified
        guest_names: List of guest names identified
        episode_themes: List of main themes
        episode_keywords: List of keywords
        guest_caliber_score: Guest expertise level (0-100)
        guest_caliber_rationale: Explanation for guest score
        host_professionalism_score: Host professionalism (0-100)
        host_professionalism_rationale: Explanation for host score
        ai_analysis_done: Mark as analyzed

    Returns:
        Updated episode record or None if update failed
    """
    set_clauses = ["updated_at = NOW()", "ai_analysis_done = $1"]
    values = [ai_analysis_done]
    idx = 2

    if host_names is not None:
        set_clauses.append(f"host_names = ${idx}")
        values.append(host_names)
        idx += 1
    if guest_names is not None:
        # Converting guest_names list to a comma-separated string since guest_names is TEXT, not TEXT[]
        guest_names_str = ', '.join(guest_names) if isinstance(guest_names, list) else guest_names
        set_clauses.append(f"guest_names = ${idx}")
        values.append(guest_names_str)
        idx += 1

    if episode_themes is not None:
        set_clauses.append(f"episode_themes = ${idx}")
        values.append(episode_themes)
        idx += 1
    if episode_keywords is not None:
        set_clauses.append(f"episode_keywords = ${idx}")
        values.append(episode_keywords)
        idx += 1

    # Add quality score fields
    if guest_caliber_score is not None:
        set_clauses.append(f"guest_caliber_score = ${idx}")
        values.append(guest_caliber_score)
        idx += 1
    if guest_caliber_rationale is not None:
        set_clauses.append(f"guest_caliber_rationale = ${idx}")
        values.append(guest_caliber_rationale)
        idx += 1
    if host_professionalism_score is not None:
        set_clauses.append(f"host_professionalism_score = ${idx}")
        values.append(host_professionalism_score)
        idx += 1
    if host_professionalism_rationale is not None:
        set_clauses.append(f"host_professionalism_rationale = ${idx}")
        values.append(host_professionalism_rationale)
        idx += 1

    query = f"""
    UPDATE episodes
    SET {', '.join(set_clauses)}
    WHERE episode_id = ${idx}
    RETURNING *;
    """
    values.append(episode_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating episode analysis data for episode {episode_id}: {e}")
            return None

async def update_episode_by_dict(episode_id: int, update_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Updates an episode with data from a dictionary.

    Args:
        episode_id: The ID of the episode to update
        update_data: Dictionary containing column names and values to update

    Returns:
        Updated episode data or None if update failed
    """
    if not update_data:
        return None

    # Build the SET clause dynamically
    set_clauses = []
    values = []
    idx = 1

    for key, value in update_data.items():
        # Handle embedding field specially - convert to PostgreSQL vector format
        if key == 'embedding':
            if isinstance(value, (list, tuple)):
                # Convert list/tuple to vector string format [val1,val2,...]
                embedding_str = '[' + ','.join(map(str, value)) + ']'
                set_clauses.append(f"{key} = ${idx}::vector")
                values.append(embedding_str)
            elif value is not None:
                # If it's already formatted or another type, pass it through
                set_clauses.append(f"{key} = ${idx}::vector")
                values.append(value)
            else:
                # Skip None values
                continue
        else:
            set_clauses.append(f"{key} = ${idx}")
            values.append(value)
        idx += 1

    # Always update the updated_at timestamp using SQL function
    set_clauses.append("updated_at = NOW()")

    # Add episode_id for WHERE clause
    values.append(episode_id)

    query = f"""
        UPDATE episodes
        SET {', '.join(set_clauses)}
        WHERE episode_id = ${idx}
        RETURNING *
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Execute raw query since we're building it dynamically
            row = await conn.fetchrow(query, *values)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating episode {episode_id} with dict: {e}")
            return None

async def fetch_episodes_for_embedding_generation(limit: int = 20, pool: Optional[Any] = None) -> List[Dict[str, Any]]:
    """
    Return episodes that have content but are missing embeddings.
    
    IMPORTANT: When no pool is provided, this function uses get_background_task_pool()
    instead of get_db_pool() because it's called from background embedding generation
    tasks. Using the frontend pool can cause timeout errors during AI operations.
    
    See: Database connection issues fix - 2025-06-20
    """
    query = """
    SELECT episode_id, media_id, title, transcript, ai_episode_summary, episode_summary
    FROM episodes
    WHERE embedding IS NULL 
    AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL OR episode_summary IS NOT NULL)
    AND (transcript != '' OR ai_episode_summary != '' OR episode_summary != '')
    ORDER BY created_at ASC
    LIMIT $1;
    """
    # Use background task pool when no specific pool provided (embedding generation is a background task)
    if pool is None:
        pool_to_use = await get_background_task_pool()
    else:
        pool_to_use = pool
    async with pool_to_use.acquire() as conn:
        try:
            rows = await conn.fetch(query, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception("Error fetching episodes for embedding generation: %s", e)
            return []

async def get_episodes_for_media_with_embeddings(media_id: int, limit: int = 5) -> List[Dict[str, Any]]:
    """
    Fetches recent episodes for a given media_id that have embeddings.
    Orders by publish_date descending to get the most recent ones.
    """
    query = """
    SELECT episode_id, title, publish_date, episode_summary, ai_episode_summary, transcript, embedding
    FROM episodes
    WHERE media_id = $1 AND embedding IS NOT NULL
    ORDER BY publish_date DESC, episode_id DESC
    LIMIT $2;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, limit)
            results = []
            for row in rows:
                episode = dict(row)
                
                if episode.get('embedding') and isinstance(episode['embedding'], str):
                    # PostgreSQL returns vectors as strings like '[0.1, 0.2, ...]'
                    try:
                        episode['embedding'] = np.array(eval(episode['embedding']))
                    except:
                        # If eval fails, try parsing as JSON
                        try:
                            episode['embedding'] = np.array(json.loads(episode['embedding']))
                        except:
                            logger.warning(f"Could not parse embedding for episode {episode['episode_id']}")
                            episode['embedding'] = None
                results.append(episode)
            return results
        except Exception as e:
            logger.error(f"Error fetching episodes with embeddings for media_id {media_id}: {e}", exc_info=True)
            return []

async def get_episodes_for_media_paginated(media_id: int, offset: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
    """Fetches episodes for a given media_id with pagination, ordered by publish_date descending."""
    query = """
    SELECT *
    FROM episodes
    WHERE media_id = $1
    ORDER BY publish_date DESC, episode_id DESC
    LIMIT $2 OFFSET $3;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, limit, offset)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching paginated episodes for media_id {media_id}: {e}", exc_info=True)
            return []

async def get_episode_by_api_id(api_episode_id: str, media_id: int, source_api: str) -> Optional[Dict[str, Any]]:
    """Fetches a single episode by its API-specific ID, media_id, and source_api."""
    query = """
    SELECT * FROM episodes 
    WHERE api_episode_id = $1 AND media_id = $2 AND source_api = $3;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, api_episode_id, media_id, source_api)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching episode by api_episode_id '{api_episode_id}' for media_id {media_id}: {e}")
            return None

async def get_episode_by_title_and_date(media_id: int, title: str, publish_date: date) -> Optional[Dict[str, Any]]:
    """
    Fetches a single episode by media_id, title, and publish_date.
    This is more stable than API IDs which can change when source_api changes.
    Used as a fallback for duplicate detection.
    """
    query = """
    SELECT * FROM episodes 
    WHERE media_id = $1 AND title = $2 AND publish_date = $3
    LIMIT 1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id, title, publish_date)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching episode by title '{title}' and date {publish_date} for media_id {media_id}: {e}")
            return None

async def get_comprehensive_episode_details(episode_id: int, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    """
    Fetches comprehensive episode details including all available information except full transcript.
    Includes audio URL for playback, summaries, themes, keywords, and guest information.
    """
    query = """
    SELECT 
        e.*,
        -- Exclude transcript from main select, but indicate if it exists
        CASE WHEN e.transcript IS NOT NULL AND e.transcript != '' THEN true ELSE false END as has_transcript,
        LENGTH(e.transcript) as transcript_length,
        -- Get media information
        m.name as podcast_name,
        m.image_url as podcast_image,
        m.website as podcast_website,
        m.host_names as podcast_hosts
    FROM episodes e
    JOIN media m ON e.media_id = m.media_id
    WHERE e.episode_id = $1;
    """
    
    if pool is None:
        pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, episode_id)
            if not row:
                logger.debug(f"Episode not found: {episode_id}")
                return None
            
            episode_data = dict(row)
            
            # Remove transcript from response but keep the indicator
            if 'transcript' in episode_data:
                del episode_data['transcript']
            
            # Format duration for display
            if episode_data.get('duration_sec'):
                duration = episode_data['duration_sec']
                episode_data['duration_formatted'] = f"{duration // 60}:{duration % 60:02d}"
            
            # Add playback information
            episode_data['playback_available'] = bool(
                episode_data.get('direct_audio_url') or 
                episode_data.get('episode_url')
            )
            
            # Clean up host names if they're stored as array
            if episode_data.get('host_names') and isinstance(episode_data['host_names'], list):
                episode_data['host_names_display'] = ', '.join(episode_data['host_names'])
            
            logger.info(f"Retrieved comprehensive details for episode {episode_id}")
            return episode_data
            
        except Exception as e:
            logger.exception(f"Error fetching comprehensive episode details for {episode_id}: {e}")
            return None

async def get_episodes_detailed_for_media(
    media_id: int, 
    offset: int = 0, 
    limit: int = 50,
    include_summaries: bool = True,
    pool: Optional[asyncpg.Pool] = None
) -> List[Dict[str, Any]]:
    """
    Fetches detailed episode information for a media, excluding transcripts.
    Perfect for displaying episode lists with rich information.
    """
    if include_summaries:
        query = """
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
            episode_summary,
            ai_episode_summary,
            episode_url,
            direct_audio_url,
            guest_names,
            host_names,
            episode_themes,
            episode_keywords,
            ai_analysis_done,
            CASE WHEN transcript IS NOT NULL AND transcript != '' THEN true ELSE false END as has_transcript,
            CASE 
                WHEN direct_audio_url IS NOT NULL OR episode_url IS NOT NULL 
                THEN true 
                ELSE false 
            END as playback_available,
            created_at,
            updated_at
        FROM episodes
        WHERE media_id = $1
        ORDER BY publish_date DESC, episode_id DESC
        LIMIT $2 OFFSET $3;
        """
    else:
        # Lighter query without summaries for faster loading
        query = """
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
            episode_url,
            direct_audio_url,
            guest_names,
            episode_themes,
            CASE 
                WHEN direct_audio_url IS NOT NULL OR episode_url IS NOT NULL 
                THEN true 
                ELSE false 
            END as playback_available
        FROM episodes
        WHERE media_id = $1
        ORDER BY publish_date DESC, episode_id DESC
        LIMIT $2 OFFSET $3;
        """
    
    if pool is None:
        pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, limit, offset)
            episodes = []
            for row in rows:
                episode = dict(row)
                # Clean up host_names display if it's an array
                if episode.get('host_names') and isinstance(episode['host_names'], list):
                    episode['host_names_display'] = ', '.join(episode['host_names'])
                episodes.append(episode)
            
            logger.info(f"Retrieved {len(episodes)} detailed episodes for media {media_id}")
            return episodes
            
        except Exception as e:
            logger.exception(f"Error fetching detailed episodes for media {media_id}: {e}")
            return []

async def update_episode_api_identifiers(episode_id: int, source_api: str, api_episode_id: str) -> Optional[Dict[str, Any]]:
    """
    Updates the source_api and api_episode_id for an episode.
    This is needed when episodes from Airtable migration get discovered through ListenNotes/Podscan.
    """
    query = """
    UPDATE episodes
    SET source_api = $2, api_episode_id = $3, updated_at = NOW()
    WHERE episode_id = $1
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, episode_id, source_api, api_episode_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating API identifiers for episode {episode_id}: {e}")
            return None

# DEPRECATED: This function is too broad. Use flag_specific_episodes_for_transcription instead.
async def flag_recent_episodes_for_transcription(media_id: int, count: int = 4) -> int:
    """DEPRECATED: Flag the most recent episodes for transcription."""
    logger.warning("flag_recent_episodes_for_transcription is deprecated. Use flag_specific_episodes_for_transcription.")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                candidate_rows = await conn.fetch(
                    """
                    SELECT episode_id FROM episodes
                    WHERE media_id = $1 AND downloaded = FALSE
                          AND (transcript IS NULL OR transcript = '')
                    ORDER BY COALESCE(publish_date, '1970-01-01') DESC, episode_id DESC
                    LIMIT $2;
                    """,
                    media_id,
                    count,
                )
                candidate_ids = [row["episode_id"] for row in candidate_rows]
 
                if candidate_ids:
                    # Set existing 'transcribe = TRUE' episodes to FALSE if they are not in the new candidate list
                    await conn.execute(
                        f"""
                        UPDATE episodes
                        SET transcribe = FALSE, updated_at = NOW()
                        WHERE media_id = $1 AND transcribe = TRUE AND downloaded = FALSE
                              AND episode_id NOT IN ({','.join(map(str, candidate_ids))});
                        """,
                        media_id,
                    )
                    # Set new candidates to TRUE
                    flagged = await conn.fetch(
                        f"""
                        UPDATE episodes
                        SET transcribe = TRUE, updated_at = NOW()
                        WHERE episode_id IN ({','.join(map(str, candidate_ids))})
                        RETURNING episode_id;
                        """
                    )
                    logger.info("Flagged %s episodes for transcription for media_id %s", len(flagged), media_id)
                    return len(flagged)
                else:
                    # If no candidates, ensure all existing 'transcribe = TRUE' episodes are set to FALSE
                    await conn.execute(
                        "UPDATE episodes SET transcribe = FALSE, updated_at = NOW() "
                        "WHERE media_id = $1 AND transcribe = TRUE AND downloaded = FALSE;",
                        media_id,
                    )
                    return 0
            except Exception as e:
                logger.exception("Error flagging episodes for transcription for media_id %s: %s", media_id, e)
                raise

async def get_most_recent_episode_for_media(media_id: int) -> Optional[Dict[str, Any]]:
    """Get the most recent episode for a specific media."""
    query = """
    SELECT episode_id, title, publish_date
    FROM episodes
    WHERE media_id = $1
    ORDER BY publish_date DESC
    LIMIT 1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, media_id)
            return dict(row) if row else None
        except Exception as e:
            logger.error(f"Error fetching most recent episode for media {media_id}: {e}")
            return None


async def get_episodes_with_embeddings_for_media(media_id: int, limit: int = 1000) -> List[Dict[str, Any]]:
    """Get episodes with embeddings for a specific media with a safety limit."""
    query = """
    SELECT episode_id, title, publish_date, embedding
    FROM episodes
    WHERE media_id = $1 
    AND embedding IS NOT NULL
    ORDER BY publish_date DESC
    LIMIT $2;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, media_id, limit)
            results = []
            for row in rows:
                episode = dict(row)
                # Convert vector string to numpy array if needed
                embedding = episode.get('embedding')
                if embedding:
                    if isinstance(embedding, str):
                        # PostgreSQL returns vectors as strings like '[0.1, 0.2, ...]'
                        try:
                            # Safe parsing: remove brackets and split by comma
                            vector_str = embedding.strip('[]')
                            values = [float(x.strip()) for x in vector_str.split(',')]
                            episode['embedding'] = np.array(values)
                        except Exception as e:
                            logger.warning(f"Could not parse embedding for episode {episode['episode_id']}: {e}")
                            episode['embedding'] = None
                    elif isinstance(embedding, (list, np.ndarray)):
                        # Already in proper format
                        episode['embedding'] = np.array(embedding)
                    else:
                        logger.warning(f"Unexpected embedding type for episode {episode['episode_id']}: {type(embedding)}")
                        episode['embedding'] = None
                
                # Only include episodes with valid embeddings
                if episode.get('embedding') is not None:
                    results.append(episode)
            return results
        except Exception as e:
            logger.error(f"Error fetching episodes with embeddings for media {media_id}: {e}")
            return []


async def get_episodes_with_quality_scores(
    media_id: int,
    min_guest_caliber: Optional[int] = None,
    min_professionalism: Optional[int] = None,
    limit: int = 10,
    pool: Optional[asyncpg.Pool] = None
) -> List[Dict[str, Any]]:
    """
    Get episodes with quality scores for aggregation and filtering.

    Args:
        media_id: Media ID to get episodes for
        min_guest_caliber: Minimum guest caliber score filter
        min_professionalism: Minimum host professionalism filter
        limit: Maximum number of episodes to return
        pool: Optional connection pool

    Returns:
        List of episode dictionaries with quality scores
    """
    pool_to_use = pool if pool else await get_db_pool()

    where_clauses = ["media_id = $1", "ai_analysis_done = TRUE"]
    params = [media_id]
    param_counter = 2

    if min_guest_caliber is not None:
        where_clauses.append(f"guest_caliber_score >= ${param_counter}")
        params.append(min_guest_caliber)
        param_counter += 1

    if min_professionalism is not None:
        where_clauses.append(f"host_professionalism_score >= ${param_counter}")
        params.append(min_professionalism)
        param_counter += 1

    where_clause = " AND ".join(where_clauses)

    query = f"""
    SELECT
        episode_id,
        title,
        publish_date,
        guest_caliber_score,
        guest_caliber_rationale,
        host_professionalism_score,
        host_professionalism_rationale,
        episode_themes,
        episode_keywords,
        ai_episode_summary
    FROM episodes
    WHERE {where_clause}
    ORDER BY publish_date DESC
    LIMIT ${param_counter};
    """

    params.append(limit)

    async with pool_to_use.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching episodes with quality scores for media {media_id}: {e}")
            return []


async def mark_episode_as_failed(episode_id: int, error_type: str = 'failed_temp', error_message: str = '', pool: Optional[asyncpg.Pool] = None) -> bool:
    """
    Mark an episode as failed and update its audio URL status.
    This is used when transcription fails due to memory or other issues.
    """
    if pool is None:
        pool = await get_db_pool()
    
    query = """
    UPDATE episodes 
    SET 
        audio_url_status = $2,
        audio_url_last_checked = CURRENT_TIMESTAMP,
        audio_url_failure_count = audio_url_failure_count + 1,
        audio_url_last_error = $3,
        transcribe = FALSE  -- Don't try to transcribe again
    WHERE episode_id = $1
    RETURNING episode_id;
    """
    
    async with pool.acquire() as conn:
        try:
            # Truncate error message to prevent database overflow
            truncated_error = error_message[:500] if error_message else ''
            
            result = await conn.fetchval(query, episode_id, error_type, truncated_error)
            if result:
                logger.info(f"Marked episode {episode_id} as {error_type} with error: {truncated_error}")
                return True
            else:
                logger.warning(f"Failed to mark episode {episode_id} as failed - episode not found")
                return False
        except Exception as e:
            logger.error(f"Error marking episode {episode_id} as failed: {e}")
            return False
