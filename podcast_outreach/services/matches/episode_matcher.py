# podcast_outreach/services/matches/episode_matcher.py

import logging
from typing import Optional, List, Dict, Any
import numpy as np

from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.media.analyzer import MediaAnalyzerService
from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
from podcast_outreach.services.ai.openai_client import OpenAIService

logger = logging.getLogger(__name__)

class EpisodeMatcher:
    """Service to find the best matching episode for a campaign using chunked embeddings."""

    async def find_best_matching_episode(
        self,
        campaign_id: str,
        media_id: int
    ) -> Optional[int]:
        """
        Find the best matching episode for a campaign from a specific podcast.
        Uses chunked embeddings for better semantic matching across full episode content.

        Before selecting, ensures episodes have:
        1. AI analysis (if needed)
        2. Embeddings (generates if missing)

        Returns:
            episode_id of the best match, or None if no episodes found
        """
        try:
            # PROACTIVE STEP: Ensure episodes are ready for semantic matching
            await self._ensure_episodes_ready_for_matching(media_id)

            # Continue with normal matching logic
            # Get campaign embedding
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign:
                logger.warning(f"Campaign {campaign_id} not found")
                return None

            campaign_embedding = campaign.get('embedding')
            if campaign_embedding is None:
                logger.warning(f"Campaign {campaign_id} has no embedding")
                return None

            # Convert embedding to proper format for PostgreSQL
            if isinstance(campaign_embedding, np.ndarray):
                campaign_embedding_list = campaign_embedding.tolist()
            elif isinstance(campaign_embedding, list):
                campaign_embedding_list = campaign_embedding
            else:
                campaign_embedding_list = list(campaign_embedding)

            # Convert to PostgreSQL vector string format
            campaign_embedding_str = '[' + ','.join(map(str, campaign_embedding_list)) + ']'

            # Keep numpy array for cosine similarity calculations
            campaign_embedding_np = np.array(campaign_embedding_list)

            # Use chunked embeddings for better matching
            pool = await get_db_pool()

            async with pool.acquire() as conn:
                # Find best episode using chunked embeddings
                # This query finds the episode with the highest average similarity across all chunks
                result = await conn.fetchrow("""
                    WITH episode_chunk_similarities AS (
                        SELECT
                            ee.episode_id,
                            ee.chunk_index,
                            1 - (ee.embedding <=> $1::vector) as similarity
                        FROM episode_embeddings ee
                        JOIN episodes e ON ee.episode_id = e.episode_id
                        WHERE e.media_id = $2
                    ),
                    episode_scores AS (
                        SELECT
                            episode_id,
                            AVG(similarity) as avg_similarity,
                            MAX(similarity) as max_similarity,
                            COUNT(*) as chunk_count
                        FROM episode_chunk_similarities
                        GROUP BY episode_id
                    )
                    SELECT
                        es.episode_id,
                        es.avg_similarity,
                        es.max_similarity,
                        es.chunk_count,
                        e.title
                    FROM episode_scores es
                    JOIN episodes e ON es.episode_id = e.episode_id
                    ORDER BY
                        -- Prioritize episodes with higher average similarity
                        es.avg_similarity DESC,
                        -- Then by max similarity for tiebreaking
                        es.max_similarity DESC
                    LIMIT 1
                """, campaign_embedding_str, media_id)

                if result:
                    best_episode_id = result['episode_id']
                    avg_similarity = result['avg_similarity']
                    max_similarity = result['max_similarity']
                    chunk_count = result['chunk_count']
                    title = result['title']

                    logger.info(
                        f"Best matching episode {best_episode_id} ('{title[:50]}...') for campaign {campaign_id} "
                        f"and media {media_id} with avg similarity {avg_similarity:.3f} "
                        f"(max: {max_similarity:.3f}, chunks: {chunk_count})"
                    )

                    return best_episode_id

                # Fallback to old single-embedding method if no chunked embeddings
                logger.info(f"No chunked embeddings found for media {media_id}, trying single embeddings")
                episodes = await episode_queries.get_episodes_with_embeddings_for_media(media_id)

                if not episodes:
                    logger.info(f"No episodes with embeddings found for media {media_id}, trying fallback methods")
                    return await self._get_fallback_episode(media_id)

                # Calculate cosine similarities for single embeddings
                best_episode_id = None
                best_similarity = -1.0

                for episode in episodes:
                    episode_embedding = episode.get('embedding')
                    if episode_embedding is not None:
                        if not isinstance(episode_embedding, np.ndarray):
                            episode_embedding = np.array(episode_embedding)

                        similarity = self._cosine_similarity(campaign_embedding_np, episode_embedding)

                        if similarity > best_similarity:
                            best_similarity = similarity
                            best_episode_id = episode['episode_id']

                if best_episode_id:
                    logger.info(
                        f"Best matching episode {best_episode_id} for campaign {campaign_id} "
                        f"and media {media_id} with similarity {best_similarity:.3f} (single embedding)"
                    )

                return best_episode_id

        except Exception as e:
            logger.error(f"Error finding best matching episode: {e}")
            return None
    
    def _cosine_similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """Calculate cosine similarity between two vectors."""
        try:
            dot_product = np.dot(a, b)
            norm_a = np.linalg.norm(a)
            norm_b = np.linalg.norm(b)
            
            if norm_a == 0 or norm_b == 0:
                return 0.0
            
            return dot_product / (norm_a * norm_b)
        except Exception as e:
            logger.error(f"Error calculating cosine similarity: {e}")
            return 0.0
    
    async def _ensure_episodes_ready_for_matching(self, media_id: int) -> bool:
        """
        Proactively ensure episodes for this media have AI analysis and embeddings.
        This runs BEFORE attempting episode selection to ensure quality matches.

        Steps:
        1. Check if episodes exist for this media
        2. Check if they have AI analysis (themes, keywords, etc.)
        3. Check if they have embeddings
        4. Generate missing analysis/embeddings if needed

        Args:
            media_id: The podcast media ID

        Returns:
            bool: True if episodes are ready, False if issues occurred
        """
        try:
            pool = await get_db_pool()

            async with pool.acquire() as conn:
                # Check status of episodes for this media
                status = await conn.fetchrow("""
                    SELECT
                        COUNT(*) as total_episodes,
                        COUNT(CASE WHEN transcript IS NOT NULL OR ai_episode_summary IS NOT NULL THEN 1 END) as has_content,
                        COUNT(CASE WHEN ai_analysis_done = TRUE THEN 1 END) as analyzed,
                        COUNT(CASE WHEN has_chunked_embeddings = TRUE THEN 1 END) as has_embeddings
                    FROM episodes
                    WHERE media_id = $1
                """, media_id)

                if not status or status['total_episodes'] == 0:
                    logger.info(f"No episodes found for media {media_id}")
                    return False

                total = status['total_episodes']
                has_content = status['has_content']
                analyzed = status['analyzed']
                has_embeddings = status['has_embeddings']

                logger.info(
                    f"Media {media_id} episodes status: {total} total, "
                    f"{has_content} with content, {analyzed} analyzed, {has_embeddings} with embeddings"
                )

                # If most episodes lack embeddings, proactively generate them
                if has_content > 0 and has_embeddings < has_content * 0.5:  # Less than 50% have embeddings
                    logger.info(
                        f"Media {media_id} needs embeddings: only {has_embeddings}/{has_content} episodes have embeddings. "
                        "Generating now before episode selection..."
                    )
                    await self._generate_embeddings_for_media(media_id, limit=5)

                # If episodes lack AI analysis, run it
                if has_content > 0 and analyzed < has_content * 0.5:  # Less than 50% analyzed
                    logger.info(
                        f"Media {media_id} needs AI analysis: only {analyzed}/{has_content} episodes analyzed. "
                        "Running analysis now..."
                    )
                    await self._analyze_episodes_for_media(media_id, limit=5)

                return True

        except Exception as e:
            logger.error(f"Error ensuring episodes ready for media {media_id}: {e}")
            return False

    async def _analyze_episodes_for_media(self, media_id: int, limit: int = 5) -> int:
        """
        Run AI analysis on episodes that lack it.
        Uses existing MediaAnalyzerService.analyze_episode() method.

        Args:
            media_id: The podcast media ID
            limit: Max number of episodes to analyze

        Returns:
            int: Number of episodes analyzed
        """
        try:
            analyzer = MediaAnalyzerService()
            pool = await get_db_pool()

            # Get episodes needing analysis
            async with pool.acquire() as conn:
                episodes = await conn.fetch("""
                    SELECT episode_id
                    FROM episodes
                    WHERE media_id = $1
                        AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL)
                        AND ai_analysis_done = FALSE
                    ORDER BY publish_date DESC
                    LIMIT $2
                """, media_id, limit)

            analyzed = 0
            for episode in episodes:
                try:
                    # REUSING: MediaAnalyzerService.analyze_episode() from services/media/analyzer.py
                    result = await analyzer.analyze_episode(episode['episode_id'])
                    if result.get('status') == 'success':
                        analyzed += 1
                        logger.info(f"✓ Analyzed episode {episode['episode_id']}")
                except Exception as e:
                    logger.error(f"Failed to analyze episode {episode['episode_id']}: {e}")

            if analyzed > 0:
                logger.info(f"Completed AI analysis for {analyzed} episodes of media {media_id}")

            return analyzed

        except Exception as e:
            logger.error(f"Error analyzing episodes for media {media_id}: {e}")
            return 0

    async def _generate_embeddings_for_media(self, media_id: int, limit: int = 5) -> int:
        """
        Generate embeddings for episodes that lack them.
        Follows correct workflow: AI summary → Embeddings
        Uses existing ChunkedEmbeddingService.create_episode_embeddings() method.

        Args:
            media_id: The podcast media ID
            limit: Max number of episodes to process

        Returns:
            int: Number of episodes with embeddings generated
        """
        try:
            from podcast_outreach.services.media.transcriber import MediaTranscriber
            from podcast_outreach.database.queries import media as media_queries

            chunked_embedder = get_chunked_embedder()
            transcriber = MediaTranscriber()
            pool = await get_db_pool()

            # Get podcast name for AI summary generation
            media_data = await media_queries.get_media_by_id_from_db(media_id)
            podcast_name = media_data.get('name', '') if media_data else ''

            # Get episodes needing embeddings (must have content available)
            # Excludes episodes pending transcription (transcribe=TRUE but no content yet)
            async with pool.acquire() as conn:
                episodes = await conn.fetch("""
                    SELECT episode_id, title, transcript, ai_episode_summary, episode_summary, transcribe
                    FROM episodes
                    WHERE media_id = $1
                        AND has_chunked_embeddings = FALSE
                        AND (
                            ai_episode_summary IS NOT NULL
                            OR transcript IS NOT NULL
                            OR (episode_summary IS NOT NULL AND episode_summary != '')
                        )
                        -- Exclude episodes pending transcription
                        AND NOT (
                            transcribe = TRUE
                            AND transcript IS NULL
                            AND (episode_summary IS NULL OR episode_summary = '')
                        )
                    ORDER BY publish_date DESC
                    LIMIT $2
                """, media_id, limit)

            processed = 0
            for episode in episodes:
                episode_id = episode['episode_id']
                title = episode['title'] or "Untitled"
                transcript = episode['transcript']
                episode_summary = episode['episode_summary']
                ai_summary = episode['ai_episode_summary']

                try:
                    # STEP 1: Ensure AI summary exists
                    if not ai_summary:
                        # Check if episode is pending transcription
                        # FIXED: Skip ALL transcribe=TRUE episodes without transcript, even if they have episode_summary
                        # This ensures we wait for rich transcript-based summaries instead of using Podscan data
                        if episode.get('transcribe') and not transcript:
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
                            continue

                        if ai_summary:
                            await episode_queries.update_episode_by_dict(episode_id, {
                                'ai_episode_summary': ai_summary
                            })
                            logger.info(f"[OK] Generated AI summary for episode {episode_id}")

                    # STEP 2: Generate embeddings
                    # REUSING: ChunkedEmbeddingService.create_episode_embeddings() from services/embeddings/chunked_embedder.py
                    result = await chunked_embedder.create_episode_embeddings(
                        episode_id=episode_id,
                        force_recreate=False
                    )

                    if result['success']:
                        logger.info(f"[OK] Created {result['chunks_created']} chunks for episode {episode_id}")
                        processed += 1
                    else:
                        logger.warning(f"Embedding generation failed for episode {episode_id}: {result.get('error')}")

                    # Rate limiting
                    import asyncio
                    await asyncio.sleep(0.2)

                except Exception as e:
                    logger.error(f"Failed to generate embeddings for episode {episode_id}: {e}")

            if processed > 0:
                logger.info(f"Completed embedding generation for {processed} episodes of media {media_id}")

            return processed

        except Exception as e:
            logger.error(f"Error generating embeddings for media {media_id}: {e}")
            return 0

    async def _get_fallback_episode(self, media_id: int) -> Optional[int]:
        """Get the most recent episode as a fallback when no embeddings are available."""
        try:
            # First try to get the most recent episode
            most_recent = await episode_queries.get_most_recent_episode_for_media(media_id)
            if most_recent:
                logger.info(f"Selected most recent episode {most_recent['episode_id']} as fallback for media {media_id}")
                return most_recent['episode_id']

            # If that doesn't work, try getting any episode
            pool = await get_db_pool()

            async with pool.acquire() as conn:
                episode_id = await conn.fetchval(
                    "SELECT episode_id FROM episodes WHERE media_id = $1 LIMIT 1",
                    media_id
                )
                if episode_id:
                    logger.info(f"Selected episode {episode_id} as last resort fallback for media {media_id}")
                    return episode_id

            logger.warning(f"No episodes found at all for media {media_id}")
            return None

        except Exception as e:
            logger.error(f"Error getting fallback episode: {e}")
            return None