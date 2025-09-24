# podcast_outreach/services/matches/episode_matcher.py

import logging
from typing import Optional, List, Dict, Any
import numpy as np

from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import campaigns as campaign_queries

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

        Returns:
            episode_id of the best match, or None if no episodes found
        """
        try:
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
            from podcast_outreach.database.connection import get_db_pool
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
    
    async def _get_fallback_episode(self, media_id: int) -> Optional[int]:
        """Get the most recent episode as a fallback when no embeddings are available."""
        try:
            # First try to get the most recent episode
            most_recent = await episode_queries.get_most_recent_episode_for_media(media_id)
            if most_recent:
                logger.info(f"Selected most recent episode {most_recent['episode_id']} as fallback for media {media_id}")
                return most_recent['episode_id']
            
            # If that doesn't work, try getting any episode
            from podcast_outreach.database.connection import get_db_pool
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