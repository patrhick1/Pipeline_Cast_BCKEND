# podcast_outreach/services/business_logic/media_processing.py

import asyncio
import logging
import os
from podcast_outreach.services.database_service import DatabaseService
from podcast_outreach.services.media.episode_sync import main_episode_sync_orchestrator

logger = logging.getLogger(__name__)

async def sync_episodes(db_service: DatabaseService) -> bool:
    """
    Pure business logic function for episode synchronization.
    Assumes database resources are available via db_service.
    """
    # Temporarily set the global pool for this event loop
    from podcast_outreach.database import connection
    original_pool = connection.DB_POOL
    connection.DB_POOL = db_service.pool
    
    try:
        logger.info("Running episode sync")
        await main_episode_sync_orchestrator()
        logger.info("Episode sync completed")
        return True
    except Exception as e:
        logger.error(f"Error during episode sync: {e}", exc_info=True)
        return False
    finally:
        # Restore original pool
        connection.DB_POOL = original_pool

async def transcribe_episodes(db_service: DatabaseService) -> bool:
    """
    Pure business logic function for episode transcription.
    Assumes database resources are available via db_service.

    Note: The IS_PRODUCTION check was removed to allow transcription in all environments.
    The task scheduler already has top-level production protection.
    This allows manual triggering and testing in development.
    """
    try:
        logger.info("Running episode transcription")
        # Import here to avoid circular imports
        try:
            from podcast_outreach.scripts.transcribe_episodes import run_transcription_logic
            await run_transcription_logic(db_service)
            logger.info("Episode transcription completed")
            return True
        except (ImportError, ModuleNotFoundError) as e:
            logger.warning(f"Transcription module not available: {e}. Skipping transcription in this environment.")
            # In production, transcription might be handled separately or the scripts folder might not be deployed
            return True  # Return True to avoid blocking other tasks
    except Exception as e:
        logger.error(f"Error during episode transcription: {e}", exc_info=True)
        return False

async def generate_episode_embeddings(db_service: DatabaseService, batch_size: int = 20) -> bool:
    """
    Generate chunked embeddings for episodes following the correct workflow:
    1. Ensure episode has AI summary (generate if needed from transcript)
    2. Then generate embeddings from AI summary + transcript

    This enables high-quality semantic episode matching.

    Args:
        db_service: Database service with connection pool
        batch_size: Number of episodes to process in one run (default: 20)

    Returns:
        bool: True if successful, False on error
    """
    try:
        logger.info(f"Running embedding generation for up to {batch_size} episodes")

        # Import services
        from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
        from podcast_outreach.services.media.transcriber import MediaTranscriber
        from podcast_outreach.database.queries import episodes as episode_queries
        from podcast_outreach.database.queries import media as media_queries

        chunked_embedder = get_chunked_embedder()
        transcriber = MediaTranscriber()

        # Get episodes needing embeddings
        # Accepts episodes with EITHER transcript OR episode_summary
        # Excludes episodes pending transcription (transcribe=TRUE but no content yet)
        #
        # OPTIMIZATION: This query now uses idx_episodes_embedding_generation index
        # for fast filtering. The complex OR conditions are simplified to avoid full table scan.
        # Use the background task pool passed via db_service for long-running queries
        pool = db_service.pool
        async with pool.acquire() as conn:
            # Optimized query with simplified conditions
            # The index on (has_chunked_embeddings, publish_date) makes this fast
            episodes_needing_embeddings = await conn.fetch("""
                SELECT
                    e.episode_id,
                    e.title,
                    e.media_id,
                    e.transcript,
                    e.ai_episode_summary,
                    e.episode_summary,
                    e.transcribe,
                    m.name as podcast_name
                FROM episodes e
                INNER JOIN media m ON e.media_id = m.media_id
                WHERE e.has_chunked_embeddings = FALSE
                    -- Defensive check: ensure no embeddings actually exist (in case flag is out of sync)
                    AND NOT EXISTS (
                        SELECT 1 FROM episode_embeddings ee
                        WHERE ee.episode_id = e.episode_id
                    )
                    -- At least one content source must exist
                    AND (
                        e.ai_episode_summary IS NOT NULL
                        OR e.transcript IS NOT NULL
                        OR (e.episode_summary IS NOT NULL AND e.episode_summary != '')
                    )
                    -- Exclude episodes pending transcription (no content yet)
                    AND NOT (
                        e.transcribe = TRUE
                        AND e.transcript IS NULL
                        AND (e.episode_summary IS NULL OR e.episode_summary = '')
                    )
                ORDER BY e.publish_date DESC NULLS LAST
                LIMIT $1
            """, batch_size)

        if not episodes_needing_embeddings:
            logger.info("No episodes need embedding generation at this time")
            return True

        logger.info(f"Found {len(episodes_needing_embeddings)} episodes needing embeddings")

        processed = 0
        failed = 0

        for episode_row in episodes_needing_embeddings:
            episode_id = episode_row['episode_id']
            title = episode_row['title'] or "Untitled"
            podcast_name = episode_row['podcast_name'] or "Unknown"
            transcript = episode_row['transcript']
            episode_summary = episode_row['episode_summary']
            ai_summary = episode_row['ai_episode_summary']

            try:
                # STEP 1: Ensure AI summary exists
                if not ai_summary:
                    # Check if episode is pending transcription
                    # FIXED: Skip ALL transcribe=TRUE episodes without transcript, even if they have episode_summary
                    # This ensures we wait for rich transcript-based summaries instead of using Podscan data
                    if episode_row.get('transcribe') and not transcript:
                        logger.info(f"Episode {episode_id} marked for transcription (transcribe=TRUE), waiting for transcript before generating AI summary")
                        continue

                    # Use transcript if available, otherwise use episode_summary
                    if transcript:
                        logger.info(f"Episode {episode_id} needs AI summary from transcript...")
                        ai_summary = await transcriber.summarize_transcript(
                            transcript=transcript,
                            episode_title=title,
                            podcast_name=podcast_name,
                            episode_summary=episode_summary or ''
                        )
                    elif episode_summary:
                        logger.info(f"Episode {episode_id} needs AI summary from episode_summary (no transcript)...")
                        # Use episode_summary as the "transcript" input
                        ai_summary = await transcriber.summarize_transcript(
                            transcript=episode_summary,
                            episode_title=title,
                            podcast_name=podcast_name,
                            episode_summary=episode_summary
                        )
                    else:
                        logger.warning(f"Episode {episode_id} has no content source, skipping")
                        failed += 1
                        continue

                    if ai_summary:
                        # Save AI summary
                        await episode_queries.update_episode_by_dict(episode_id, {
                            'ai_episode_summary': ai_summary
                        })
                        logger.info(f"[OK] Generated AI summary for episode {episode_id} ({len(ai_summary)} chars)")
                    else:
                        logger.warning(f"Failed to generate AI summary for episode {episode_id}, skipping embeddings")
                        failed += 1
                        continue

                # STEP 2: Now generate embeddings (uses AI summary + transcript)
                logger.info(f"Generating embeddings for episode {episode_id}: {title[:50]}...")

                embedding_result = await chunked_embedder.create_episode_embeddings(
                    episode_id=episode_id,
                    force_recreate=False
                )

                if embedding_result['success']:
                    logger.info(f"[OK] Created {embedding_result['chunks_created']} embedding chunks for episode {episode_id}")
                    processed += 1
                else:
                    logger.error(f"[FAIL] Chunked embedding failed for episode {episode_id}: {embedding_result.get('error')}")
                    failed += 1

                # Rate limiting: small delay between episodes
                import asyncio
                await asyncio.sleep(0.2)

            except Exception as e:
                logger.error(f"✗ Error generating embeddings for episode {episode_id}: {e}")
                failed += 1
                continue

        logger.info(f"Embedding generation completed: {processed} processed, {failed} failed out of {len(episodes_needing_embeddings)} episodes")
        return True

    except Exception as e:
        logger.error(f"Error during embedding generation: {e}", exc_info=True)
        return False


async def analyze_episodes(db_service: DatabaseService, batch_size: int = 10) -> bool:
    """
    Analyze episodes for quality scoring.

    Finds episodes with transcript or AI summary but not yet analyzed,
    and runs quality analysis (guest caliber, host professionalism, themes, keywords).

    Args:
        db_service: Database service with connection pool
        batch_size: Number of episodes to process in one run (default: 10)

    Returns:
        bool: True if successful, False on error
    """
    try:
        logger.info(f"Running episode analysis for up to {batch_size} episodes")

        # Import MediaAnalyzerService
        from podcast_outreach.services.media.analyzer import MediaAnalyzerService

        analyzer = MediaAnalyzerService()
        pool = db_service.pool

        # Find episodes needing analysis
        async with pool.acquire() as conn:
            episodes_needing_analysis = await conn.fetch("""
                SELECT
                    e.episode_id,
                    e.title,
                    e.media_id,
                    e.transcript IS NOT NULL as has_transcript,
                    e.ai_episode_summary IS NOT NULL as has_summary
                FROM episodes e
                WHERE (e.transcript IS NOT NULL OR e.ai_episode_summary IS NOT NULL)
                  AND (e.ai_analysis_done = FALSE OR e.ai_analysis_done IS NULL)
                ORDER BY e.episode_id DESC
                LIMIT $1
            """, batch_size)

        if not episodes_needing_analysis:
            logger.info("No episodes need analysis at this time")
            return True

        logger.info(f"Found {len(episodes_needing_analysis)} episodes needing analysis")

        analyzed_success = 0
        analyzed_failed = 0

        # Process each episode
        for episode_row in episodes_needing_analysis:
            episode_id = episode_row['episode_id']
            title = episode_row['title'] or "Untitled"

            try:
                result = await analyzer.analyze_episode(episode_id)

                if result['status'] == 'success':
                    logger.info(f"Episode {episode_id} analyzed successfully")
                    analyzed_success += 1
                elif result['status'] == 'skipped_no_content':
                    logger.info(f"Episode {episode_id} skipped (no content)")
                    analyzed_success += 1  # Count as success since handled
                else:
                    logger.error(f"Episode {episode_id} analysis failed: {result.get('message')}")
                    analyzed_failed += 1

                # Small delay between episodes to avoid overwhelming the system
                await asyncio.sleep(0.2)

            except Exception as e:
                logger.error(f"Error analyzing episode {episode_id}: {e}", exc_info=True)
                analyzed_failed += 1
                continue

        logger.info(
            f"Episode analysis completed: {analyzed_success} successful, "
            f"{analyzed_failed} failed out of {len(episodes_needing_analysis)} episodes"
        )
        return True

    except Exception as e:
        logger.error(f"Error during episode analysis: {e}", exc_info=True)
        return False