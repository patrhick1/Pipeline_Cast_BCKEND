# podcast_outreach/scripts/transcribe_episodes.py

import asyncio
import logging
import os
import gc
import aiohttp

# Corrected imports to use the new service class and queries
from podcast_outreach.services.media.transcriber import MediaTranscriber, AudioNotFoundError
from podcast_outreach.services.media.analyzer import MediaAnalyzerService
from podcast_outreach.services.matches.match_creation import MatchCreationService
from podcast_outreach.database.queries import episodes as episode_queries, campaigns as campaign_queries, media as media_queries
from podcast_outreach.database.connection import init_db_pool, close_db_pool, reset_db_pool
from podcast_outreach.config import ORCHESTRATOR_CONFIG
from podcast_outreach.services.enrichment.quality_score import QualityService
from podcast_outreach.database.models.media_models import EnrichedPodcastProfile
from podcast_outreach.utils.memory_monitor import cleanup_memory, get_memory_info

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# Batch size - reduced to prevent memory exhaustion
BATCH_SIZE = int(os.getenv("TRANSCRIPTION_BATCH_SIZE", "4"))  # Reduced from 10 to 4 for memory stability

async def preflight_url_check(episode, pool_to_use, max_retries=2):
    """
    Perform a HEAD request to check if audio URL is valid before processing.
    Includes retry logic for transient connection issues.
    Returns True if URL is accessible, False if it should be skipped.
    """
    from podcast_outreach.database.queries.episodes import mark_episode_as_failed

    episode_id = episode["episode_id"]
    audio_url = episode.get("direct_audio_url") or episode.get("episode_url")

    if not audio_url:
        logger.warning(f"Episode {episode_id} has no audio URL")
        return False

    # Browser-like headers to avoid bot detection
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36',
        'Accept': '*/*',
        'Accept-Encoding': 'gzip, deflate, br',
        'Accept-Language': 'en-US,en;q=0.9',
        'Cache-Control': 'no-cache',
        'Pragma': 'no-cache'
    }

    # Try the preflight check with retries for connection issues
    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                # Wait before retry (exponential backoff: 1s, 2s, 4s)
                wait_time = 2 ** (attempt - 1)
                logger.info(f"Pre-flight retry {attempt}/{max_retries} for episode {episode_id} after {wait_time}s...")
                await asyncio.sleep(wait_time)

            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                # Try HEAD request first with browser headers
                try:
                    async with session.head(audio_url, headers=headers, allow_redirects=True) as response:
                        if response.status == 404:
                            logger.warning(f"Pre-flight: Episode {episode_id} returns 404 (attempt {attempt + 1}/{max_retries + 1})")
                            if attempt == max_retries:
                                # Only fail after all retries
                                await mark_episode_as_failed(
                                    episode_id,
                                    error_type='failed_404',
                                    error_message=f"Pre-flight: Audio file not found (404) after {max_retries + 1} attempts",
                                    pool=pool_to_use
                                )
                                return False
                            continue  # Retry

                        elif response.status == 403:
                            # With proper headers, 403s should be less common, but keep special handling for known services
                            if 'listennotes.com' in audio_url or 'audio.listennotes.com' in audio_url:
                                logger.info(f"Pre-flight: Episode {episode_id} from Listen Notes returned 403 despite browser headers - proceeding anyway")
                                return True  # Listen Notes might still block some requests
                            else:
                                logger.warning(f"Pre-flight: Episode {episode_id} returned 403 even with browser headers (attempt {attempt + 1}/{max_retries + 1})")
                                if attempt == max_retries:
                                    # Persistent 403 even with browser headers likely means real access denial
                                    await mark_episode_as_failed(
                                        episode_id,
                                        error_type='failed_temp',
                                        error_message=f"Pre-flight: Access forbidden (403) after {max_retries + 1} attempts with browser headers",
                                        pool=pool_to_use
                                    )
                                    return False
                                continue  # Retry

                        elif response.status >= 500:
                            # Server errors might be temporary
                            logger.warning(f"Pre-flight: Episode {episode_id} server error {response.status} (attempt {attempt + 1})")
                            if attempt < max_retries:
                                continue  # Retry
                            # After all retries for 5xx, mark as failed (server is having issues)
                            await mark_episode_as_failed(
                                episode_id,
                                error_type='failed_temp',
                                error_message=f"Pre-flight: Server error {response.status} after {max_retries + 1} attempts",
                                pool=pool_to_use
                            )
                            return False

                        elif response.status >= 400:
                            # Other 4xx errors are likely permanent
                            logger.warning(f"Pre-flight: Episode {episode_id} error {response.status} (attempt {attempt + 1})")
                            if attempt == max_retries:
                                # Persistent 4xx error - fail it
                                await mark_episode_as_failed(
                                    episode_id,
                                    error_type='failed_temp',
                                    error_message=f"Pre-flight: HTTP error {response.status} after {max_retries + 1} attempts",
                                    pool=pool_to_use
                                )
                                return False
                            continue  # Retry to be sure

                        else:
                            # Success!
                            logger.debug(f"Pre-flight: Episode {episode_id} accessible (status: {response.status})")
                            return True

                except aiohttp.ClientError as head_error:
                    # HEAD failed, try a quick GET with minimal data
                    logger.debug(f"Pre-flight HEAD failed for episode {episode_id}, trying GET: {head_error}")
                    try:
                        # Request only first 2 bytes to minimize data transfer
                        # Combine browser headers with Range header
                        get_headers = {**headers, 'Range': 'bytes=0-1'}
                        async with session.get(
                            audio_url,
                            allow_redirects=True,
                            headers=get_headers
                        ) as response:
                            if response.status in [200, 206]:  # 206 is partial content
                                logger.info(f"Pre-flight: Episode {episode_id} accessible via GET")
                                return True
                            elif response.status == 404:
                                if attempt == max_retries:
                                    await mark_episode_as_failed(
                                        episode_id,
                                        error_type='failed_404',
                                        error_message=f"Pre-flight: 404 on GET after {max_retries + 1} attempts",
                                        pool=pool_to_use
                                    )
                                    return False
                                continue  # Retry
                            elif response.status == 403:
                                # Check if this is Listen Notes
                                if 'listennotes.com' in audio_url or 'audio.listennotes.com' in audio_url:
                                    logger.info(f"Pre-flight: Listen Notes returned 403 on GET test - proceeding (full GET usually works)")
                                    return True
                                else:
                                    logger.warning(f"Pre-flight: GET returned 403 for episode {episode_id} (attempt {attempt + 1})")
                                    if attempt == max_retries:
                                        await mark_episode_as_failed(
                                            episode_id,
                                            error_type='failed_temp',
                                            error_message=f"Pre-flight: Access forbidden (403) on GET after {max_retries + 1} attempts",
                                            pool=pool_to_use
                                        )
                                        return False
                                    continue  # Retry
                            elif response.status >= 400:
                                logger.warning(f"Pre-flight: GET returned {response.status} for episode {episode_id}")
                                if attempt == max_retries:
                                    # Persistent error - fail it
                                    await mark_episode_as_failed(
                                        episode_id,
                                        error_type='failed_temp',
                                        error_message=f"Pre-flight: HTTP error {response.status} on GET after {max_retries + 1} attempts",
                                        pool=pool_to_use
                                    )
                                    return False
                                continue  # Retry

                    except Exception as get_error:
                        logger.debug(f"Pre-flight GET test failed for episode {episode_id}: {get_error}")
                        if attempt < max_retries:
                            continue  # Retry
                        # After all retries, proceed anyway (might be temporary)
                        return True

        except asyncio.TimeoutError:
            logger.warning(f"Pre-flight timeout for episode {episode_id} (attempt {attempt + 1})")
            if attempt < max_retries:
                continue  # Retry
            # Don't fail on timeout - might work during actual download
            return True

        except aiohttp.ClientError as e:
            # Connection errors (DNS, SSL, etc)
            error_str = str(e).lower()
            if 'getaddrinfo failed' in error_str or 'cannot connect' in error_str:
                logger.warning(f"Pre-flight connection error for episode {episode_id} (attempt {attempt + 1}): {e}")
                if attempt < max_retries:
                    continue  # Retry for connection issues
                # After retries, still proceed (might be temporary network issue)
                return True
            else:
                logger.warning(f"Pre-flight client error for episode {episode_id}: {e}")
                return True

        except Exception as e:
            logger.warning(f"Pre-flight unexpected error for episode {episode_id}: {e}")
            return True

    # Should not reach here, but if we do, proceed with download
    return True

async def run_transcription_logic(db_service=None):
    """
    Core logic for the transcription and analysis process. Can accept a database service or use global pool.
    """
    # Determine which pool to use for database operations
    if db_service:
        pool_to_use = db_service.pool
    else:
        # For standalone runs, ensure we have the latest pool configuration
        await reset_db_pool()
        from podcast_outreach.database.connection import get_db_pool
        pool_to_use = await get_db_pool()
        
    try:
        transcriber = MediaTranscriber()
        analyzer = MediaAnalyzerService()
        match_creator = MatchCreationService()
        quality_service = QualityService()

        # Process episodes that need transcription
        to_transcribe = await episode_queries.fetch_episodes_for_transcription(BATCH_SIZE, pool_to_use)
        if to_transcribe:
            logger.info(f"Found {len(to_transcribe)} episodes to transcribe. Running pre-flight URL checks...")

            # Pre-flight check: Filter out episodes with invalid/404 URLs (run checks in parallel)
            preflight_tasks = [preflight_url_check(ep, pool_to_use) for ep in to_transcribe]
            preflight_results = await asyncio.gather(*preflight_tasks)

            valid_episodes = []
            for ep, is_valid in zip(to_transcribe, preflight_results):
                if is_valid:
                    valid_episodes.append(ep)
                else:
                    logger.info(f"Skipping episode {ep['episode_id']} due to failed pre-flight check")

            if not valid_episodes:
                logger.info("No episodes passed pre-flight checks.")
            else:
                # Limit concurrent tasks to prevent memory exhaustion
                MAX_CONCURRENT_TASKS = int(os.getenv("MAX_CONCURRENT_TRANSCRIPTIONS", "2"))  # Reduced from 5 to 2 for memory stability
                semaphore = asyncio.Semaphore(MAX_CONCURRENT_TASKS)
                logger.info(f"{len(valid_episodes)} episodes passed pre-flight checks. Processing up to {MAX_CONCURRENT_TASKS} in parallel.")

                async def process_with_semaphore(ep):
                    async with semaphore:
                        # Memory check before processing
                        memory_info = get_memory_info()
                        if memory_info["process_percent"] > 50:
                            logger.warning(f"High memory usage ({memory_info['process_percent']:.1f}%), cleaning up before processing episode")
                            gc.collect()
                            cleanup_memory()
                            await asyncio.sleep(2)

                        success = await process_single_episode_with_retry(
                            ep, transcriber, analyzer, match_creator, quality_service, pool_to_use
                        )

                        # Clean up memory after each episode
                        gc.collect()
                        cleanup_memory()
                        await asyncio.sleep(1)  # Give OS time to reclaim memory

                        return ep["episode_id"], success

                tasks = [process_with_semaphore(ep) for ep in valid_episodes]
                results = await asyncio.gather(*tasks, return_exceptions=True)

            for result in results:
                if isinstance(result, Exception):
                    logger.error(f"A task failed with an exception during parallel processing: {result}")
                else:
                    episode_id, success = result
                    if not success:
                        logger.error(f"Failed to process episode {episode_id} after all retries.")
        else:
            logger.info("No episodes require transcription at this time.")
        
        # Process episodes that need embeddings (including Podscan episodes with existing content)
        to_embed = await episode_queries.fetch_episodes_for_embedding_generation(BATCH_SIZE, pool_to_use)
        if to_embed:
            logger.info(f"Found {len(to_embed)} episodes needing embeddings.")
            for ep in to_embed:
                episode_id = ep["episode_id"]
                success = await generate_embedding_for_existing_episode(ep, transcriber, pool_to_use)
                if success:
                    logger.info(f"Generated embedding for episode {episode_id}")
                else:
                    logger.warning(f"Failed to generate embedding for episode {episode_id}")
        else:
            logger.info("No episodes need embeddings at this time.")
        
        # Process episodes that need analysis (including Podscan episodes with existing transcripts)
        to_analyze = await episode_queries.fetch_episodes_for_analysis(BATCH_SIZE, pool_to_use)
        if to_analyze:
            logger.info(f"Found {len(to_analyze)} episodes to analyze.")
            media_ids_analyzed = set()
            
            for ep in to_analyze:
                episode_id = ep["episode_id"]
                media_id = ep["media_id"]
                
                # Analyze the episode
                analysis_result = await analyzer.analyze_episode(episode_id)
                if analysis_result.get("status") == "success":
                    logger.info(f"Episode {episode_id} analysis successful.")
                    media_ids_analyzed.add(media_id)
                else:
                    logger.warning(f"Episode {episode_id} analysis failed: {analysis_result.get('message')}")
            
            # Run podcast-level analysis for media that had episodes analyzed
            for media_id in media_ids_analyzed:
                logger.info(f"Running podcast-level analysis for media {media_id}")
                podcast_analysis_result = await analyzer.analyze_podcast_from_episodes(media_id)
                status = podcast_analysis_result.get("status")
                if status == "success":
                    logger.info(f"Podcast-level analysis successful for media {media_id}")
                elif status == "safety_blocked":
                    logger.warning(f"Podcast-level analysis blocked by safety filters for media {media_id}. Using fallback description.")
                else:
                    logger.warning(f"Podcast-level analysis failed for media {media_id}: {podcast_analysis_result.get('message')}")
        else:
            logger.info("No episodes require analysis at this time.")
    
    finally:
        # Clean up resources if needed
        pass

async def process_single_episode_with_retry(
    ep, transcriber, analyzer, match_creator, quality_service, pool_to_use, max_retries=3
):
    """
    Process a single episode with retry mechanism for failed transcriptions.
    """
    episode_id = ep["episode_id"]
    media_id = ep["media_id"]
    local_audio_path = None
    
    # Check duration before processing
    from podcast_outreach.config import MAX_EPISODE_DURATION_SEC
    duration_sec = ep.get("duration_sec", 0)
    if duration_sec and duration_sec > MAX_EPISODE_DURATION_SEC:
        logger.warning(f"Skipping episode {episode_id} - duration {duration_sec}s exceeds max {MAX_EPISODE_DURATION_SEC}s")
        from podcast_outreach.database.queries.episodes import mark_episode_as_failed
        await mark_episode_as_failed(
            episode_id,
            error_type='failed_temp',
            error_message=f"Episode too long: {duration_sec}s (max: {MAX_EPISODE_DURATION_SEC}s)",
            pool=pool_to_use
        )
        return False
    
    for attempt in range(max_retries + 1):  # +1 because we want max_retries actual retries
        try:
            if attempt > 0:
                logger.info(f"--- RETRY {attempt}/{max_retries} for episode {episode_id}: '{ep.get('title')}' ---")
                # Exponential backoff: wait 2^attempt * 30 seconds
                wait_time = (2 ** attempt) * 30
                logger.info(f"Waiting {wait_time} seconds before retry...")
                await asyncio.sleep(wait_time)
            else:
                logger.info(f"--- Processing episode {episode_id}: '{ep.get('title')}' ---")
            
            # Use direct_audio_url if available, otherwise fall back to episode_url
            audio_url = ep.get("direct_audio_url") or ep["episode_url"]
            
            try:
                download_result = await transcriber.download_audio(audio_url, episode_id=episode_id)
                if download_result:
                    local_audio_path, needs_compression = download_result

                    # Compress if needed
                    if needs_compression:
                        logger.info(f"Compressing large audio file for episode {episode_id}...")
                        local_audio_path = transcriber.compress_audio(local_audio_path)
                        logger.info(f"Compression complete, using: {local_audio_path}")
                else:
                    local_audio_path = None
            except Exception as download_error:
                # Check if it's a timeout error
                error_str = str(download_error).lower()
                if 'timeout' in error_str or 'timed out' in error_str:
                    logger.warning(f"Timeout error downloading audio for episode {episode_id}: {download_error}")
                    # For timeout errors, fail faster (after 1 retry)
                    if attempt >= 1:
                        logger.error(f"Persistent timeout error for episode {episode_id}, marking as expired")
                        from podcast_outreach.database.queries.episodes import mark_episode_as_failed
                        await mark_episode_as_failed(
                            episode_id,
                            error_type='expired',
                            error_message=f"Persistent timeout: {str(download_error)[:200]}",
                            pool=pool_to_use
                        )
                        return False
                # Re-raise to be handled by outer exception handler
                raise
            except AudioNotFoundError as e:
                # Re-raise to be handled at the outer level (no retries for 404s)
                raise
            except ValueError as e:
                # Check if it's a file size error (permanent error, no retries)
                if "File too large" in str(e) or "too large even for compression" in str(e):
                    logger.warning(f"Episode {episode_id} file is too large, skipping retries: {e}")
                    await episode_queries.mark_episode_as_failed(
                        episode_id,
                        error_type='failed_temp',
                        error_message=str(e),
                        pool=pool_to_use
                    )
                    return False  # Don't retry file size errors
                else:
                    # Re-raise other ValueErrors for retry logic
                    raise
            
            if not local_audio_path:
                # Check if this is a timeout error that should be marked as failed
                if attempt >= 1:  # After 1 retry for timeout errors
                    logger.error(f"Failed to download audio for episode {episode_id} after {attempt + 1} attempts (likely timeout/expired URL)")
                    # Mark episode as failed with timeout status
                    from podcast_outreach.database.queries.episodes import mark_episode_as_failed
                    await mark_episode_as_failed(
                        episode_id,
                        error_type='expired',  # Mark as expired URL
                        error_message=f"Audio URL timeout/expired after {attempt + 1} attempts",
                        pool=pool_to_use
                    )
                    return False
                elif attempt < max_retries:
                    logger.warning(f"Failed to download audio for episode {episode_id}. Will retry.")
                    continue
                else:
                    logger.error(f"Failed to download audio for episode {episode_id} after {max_retries} retries.")
                    return False

            # Process transcription without holding database connections
            transcript, summary, embedding = await transcriber.transcribe_audio(
                local_audio_path, episode_id=episode_id, episode_title=ep.get("title")
            )
            
            if not transcript or "ERROR in chunk" in transcript:
                if attempt < max_retries:
                    logger.warning(f"Transcription failed for episode {episode_id}. Will retry.")
                    # Clean up the audio file before retry
                    if local_audio_path and os.path.exists(local_audio_path):
                        os.remove(local_audio_path)
                        local_audio_path = None
                    continue
                else:
                    logger.error(f"Transcription failed for episode {episode_id} after {max_retries} retries.")
                    # Retry database update once if it fails
                    for db_attempt in range(2):
                        try:
                            await episode_queries.update_episode_transcription(episode_id, transcript or "[TRANSCRIPTION FAILED]", summary, None, 3, pool_to_use)
                            break
                        except Exception as db_e:
                            if db_attempt == 0:
                                logger.warning(f"Database update failed for episode {episode_id}, retrying: {db_e}")
                                await asyncio.sleep(1)
                            else:
                                logger.error(f"Database update failed for episode {episode_id} after retry: {db_e}")
                    return False

            # Retry database update once if it fails
            updated_episode = None
            for db_attempt in range(2):
                try:
                    updated_episode = await episode_queries.update_episode_transcription(
                        episode_id, transcript, summary, embedding, 3, pool_to_use
                    )
                    break
                except Exception as db_e:
                    if db_attempt == 0:
                        logger.warning(f"Database update failed for episode {episode_id}, retrying: {db_e}")
                        await asyncio.sleep(1)
                    else:
                        logger.error(f"Database update failed for episode {episode_id} after retry: {db_e}")
                        return False
            logger.info(f"Episode {episode_id} transcribed and updated in DB.")
            
            # Publish episode transcribed event
            try:
                from podcast_outreach.services.events.event_bus import get_event_bus, Event, EventType
                event_bus = get_event_bus()
                event = Event(
                    event_type=EventType.EPISODE_TRANSCRIBED,
                    entity_id=str(episode_id),
                    entity_type="episode",
                    data={
                        "media_id": media_id,
                        "has_embedding": bool(embedding),
                        "transcript_length": len(transcript) if transcript else 0
                    },
                    source="transcribe_episodes"
                )
                await event_bus.publish(event)
                logger.info(f"Published EPISODE_TRANSCRIBED event for episode {episode_id}")
            except Exception as e:
                logger.error(f"Error publishing episode transcribed event: {e}")

            # --- Post-Transcription Pipeline ---
            if updated_episode:
                # 1. Analyze Content
                analysis_result = await analyzer.analyze_episode(episode_id)
                if analysis_result.get("status") == "success":
                    logger.info(f"Episode {episode_id} analysis successful.")
                else:
                    logger.warning(f"Episode {episode_id} analysis failed: {analysis_result.get('message')}")

                # 2. Match Creation Optimization: Removed automatic match creation
                # Matches are now created via enrichment pipeline after full enrichment is complete
                # This ensures higher quality matches with complete podcast data

                # 3. Update Quality Score
                transcribed_count = await media_queries.count_transcribed_episodes_for_media(media_id)
                min_episodes_needed = ORCHESTRATOR_CONFIG.get("quality_score_min_transcribed_episodes", 3)
                if transcribed_count >= min_episodes_needed:
                    logger.info(f"Media {media_id} has enough transcripts. Updating quality score.")
                    media_data = await media_queries.get_media_by_id_from_db(media_id)
                    if media_data:
                        # Handle None value for last_enriched_timestamp
                        if media_data.get('last_enriched_timestamp') is None:
                            from datetime import datetime, timezone
                            media_data['last_enriched_timestamp'] = datetime.now(timezone.utc)
                        profile = EnrichedPodcastProfile(**media_data)
                        score, components = await quality_service.calculate_podcast_quality_score(profile, media_id=media_id)
                        if score is not None:
                            await media_queries.update_media_quality_score(media_id, score)
                            logger.info(f"Updated quality score for media {media_id} to {score:.2f}. Components: {components}")
            
            # Success - episode processed successfully
            return True

        except MemoryError as e:
            # Memory errors should not be retried - mark episode as failed
            logger.error(f"Memory error processing episode {episode_id}: {e}")
            from podcast_outreach.database.queries.episodes import mark_episode_as_failed
            await mark_episode_as_failed(
                episode_id,
                error_type='failed_temp',
                error_message=f"Memory error: {str(e)}",
                pool=pool_to_use
            )
            return False  # Don't retry memory errors
        except AudioNotFoundError as e:
            # 404 errors should not be retried - mark episode as failed immediately
            logger.error(f"Audio not found (404) for episode {episode_id}: {e}")
            from podcast_outreach.database.queries.episodes import mark_episode_as_failed
            await mark_episode_as_failed(
                episode_id,
                error_type='failed_404',
                error_message=f"Audio file not found (404): {str(e)}",
                pool=pool_to_use
            )
            return False  # Don't retry 404 errors
        except Exception as e:
            if attempt < max_retries:
                logger.warning(f"Error processing episode {episode_id} (attempt {attempt + 1}): {e}. Will retry.")
            else:
                logger.exception(f"Error processing episode {episode_id} after {max_retries} retries: {e}")
                # Mark as failed after all retries exhausted
                from podcast_outreach.database.queries.episodes import mark_episode_as_failed
                await mark_episode_as_failed(
                    episode_id,
                    error_type='failed_temp',
                    error_message=f"Failed after {max_retries} retries: {str(e)}",
                    pool=pool_to_use
                )
                return False
        finally:
            if local_audio_path and os.path.exists(local_audio_path):
                try:
                    os.remove(local_audio_path)
                    logger.info(f"Cleaned up temporary audio file: {local_audio_path}")
                except OSError as e:
                    logger.error(f"Error removing temporary audio file {local_audio_path}: {e}")
                local_audio_path = None  # Reset for next attempt
    
    # If we get here, all retries failed
    logger.error(f"Episode {episode_id} failed after all {max_retries} retry attempts")
    return False

async def generate_embedding_for_existing_episode(ep, transcriber, pool_to_use) -> bool:
    """
    Generate embedding for an episode that already has content but missing embedding.
    Used for Podscan episodes and other pre-existing content.
    """
    episode_id = ep["episode_id"]
    title = ep.get("title", "")
    transcript = ep.get("transcript", "")
    ai_episode_summary = ep.get("ai_episode_summary", "")
    episode_summary = ep.get("episode_summary", "")
    
    try:
        # Use the best available content for embedding
        summary_for_embedding = ai_episode_summary or episode_summary or ""
        
        if not transcript and not summary_for_embedding:
            logger.warning(f"Episode {episode_id} has no content for embedding generation")
            return False
        
        # Generate embedding using AI summary only (no transcript truncation)
        from podcast_outreach.services.ai.openai_client import OpenAIService
        openai_service = OpenAIService()
        
        # Use only title + AI summary for embeddings (semantic-focused)
        if summary_for_embedding:
            # Truncate summary to avoid token limit issues
            MAX_SUMMARY_LENGTH = 20000  # Conservative limit
            if len(summary_for_embedding) > MAX_SUMMARY_LENGTH:
                logger.warning(f"Summary too long for episode {episode_id} ({len(summary_for_embedding)} chars), truncating to {MAX_SUMMARY_LENGTH}")
                summary_for_embedding = summary_for_embedding[:MAX_SUMMARY_LENGTH] + "..."

            embedding_text = f"Title: {title}\nSummary: {summary_for_embedding}"

            # Final safety check - ensure total text is under 25000 chars (well under 8192 tokens)
            if len(embedding_text) > 25000:
                logger.warning(f"Total embedding text still too long ({len(embedding_text)} chars), truncating further")
                embedding_text = embedding_text[:25000] + "..."
        else:
            # Fallback: create summary from transcript if no summary exists
            logger.info(f"No summary available for episode {episode_id}, creating one from transcript")
            if transcript:
                # Use transcriber to create summary for embedding
                from podcast_outreach.services.media.transcriber import MediaTranscriber
                transcriber_service = MediaTranscriber()
                generated_summary = await transcriber_service.summarize_transcript(
                    transcript=transcript,
                    episode_title=title,
                    podcast_name="",  # Could fetch from media table if needed
                    episode_summary=""
                )

                # Also truncate generated summary
                MAX_SUMMARY_LENGTH = 20000
                if len(generated_summary) > MAX_SUMMARY_LENGTH:
                    logger.warning(f"Generated summary too long for episode {episode_id}, truncating")
                    generated_summary = generated_summary[:MAX_SUMMARY_LENGTH] + "..."

                embedding_text = f"Title: {title}\nSummary: {generated_summary}"

                # Final safety check
                if len(embedding_text) > 25000:
                    embedding_text = embedding_text[:25000] + "..."
            else:
                embedding_text = f"Title: {title}"
        
        embedding = await openai_service.get_embedding(
            text=embedding_text, 
            workflow="episode_embedding", 
            related_ids={"episode_id": episode_id}
        )
        
        if not embedding:
            logger.error(f"Failed to generate embedding for episode {episode_id}")
            return False
        
        # Update episode with embedding
        updated_episode = await episode_queries.update_episode_transcription(
            episode_id, 
            transcript or "[NO_TRANSCRIPT]",  # Keep existing transcript or mark as none
            ai_episode_summary,  # Keep existing AI summary
            embedding,
            3,  # max_retries
            pool_to_use
        )
        
        if updated_episode:
            logger.info(f"Successfully generated embedding for episode {episode_id}")
            return True
        else:
            logger.error(f"Failed to update episode {episode_id} with embedding")
            return False
            
    except Exception as e:
        logger.error(f"Error generating embedding for episode {episode_id}: {e}")
        return False

async def main():
    """Main entry point for running the script directly."""
    await init_db_pool()
    try:
        await run_transcription_logic()
    finally:
        await close_db_pool()

if __name__ == "__main__":
    asyncio.run(main())