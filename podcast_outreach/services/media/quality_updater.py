"""
Service for updating podcast quality scores without full enrichment overhead.

This module provides targeted quality score updates that:
- Analyze only unanalyzed episodes (via smart query filtering)
- Calculate and update podcast-level quality aggregates
- Skip expensive social scraping and host discovery steps
- Work with episodes that have ai_episode_summary but missing quality scores

Used by vetting agent to auto-trigger quality analysis when scores are missing.
"""

from podcast_outreach.services.media.analyzer import MediaAnalyzerService
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import media as media_queries
import logging

logger = logging.getLogger(__name__)


async def update_media_quality_scores(media_id: int) -> dict:
    """
    Analyze unanalyzed episodes and update podcast quality aggregates.

    This function is idempotent - safe to call multiple times.
    It only analyzes episodes that don't have quality scores yet,
    including older episodes that have ai_episode_summary but missing
    guest_caliber_score and host_professionalism_score.

    Args:
        media_id: The podcast media ID to analyze

    Returns:
        dict with keys:
            - episodes_analyzed: Number of episodes newly analyzed
            - total_episodes_checked: Total episodes found needing analysis
            - quality_aggregates: Dict with calculated aggregates

    Example:
        result = await update_media_quality_scores(50203)
        print(f"Analyzed {result['episodes_analyzed']} episodes")
        print(f"Average guest caliber: {result['quality_aggregates']['average_guest_caliber']}")
    """
    analyzer = MediaAnalyzerService()

    # 1. Get episodes needing quality scoring
    # This query now includes episodes with ai_episode_summary but missing quality scores
    unanalyzed = await episode_queries.get_episodes_needing_analysis(media_id, limit=10)

    episodes_analyzed = 0
    if unanalyzed:
        logger.info(f"Found {len(unanalyzed)} episodes needing quality scoring for media {media_id}")
        for episode in unanalyzed:
            try:
                result = await analyzer.analyze_episode(episode['episode_id'])
                if result.get('status') == 'success':
                    episodes_analyzed += 1
                    logger.debug(
                        f"Successfully analyzed episode {episode['episode_id']} "
                        f"for media {media_id}"
                    )
            except Exception as e:
                logger.error(
                    f"Error analyzing episode {episode['episode_id']} "
                    f"for media {media_id}: {e}"
                )
    else:
        logger.info(f"No episodes needing analysis for media {media_id}")

    # 2. Calculate podcast-level quality aggregates
    # This aggregates data from ALL analyzed episodes (old and new)
    quality_aggregates = await analyzer.calculate_podcast_quality_aggregates(media_id)

    # 3. Update media table with aggregates
    if quality_aggregates.get('quality_sample_size', 0) > 0:
        await media_queries.update_media_quality_aggregates(
            media_id=media_id,
            average_guest_caliber=quality_aggregates['average_guest_caliber'],
            average_professionalism=quality_aggregates['average_professionalism'],
            content_depth=quality_aggregates['content_depth'],
            quality_sample_size=quality_aggregates['quality_sample_size']
        )
        logger.info(
            f"Updated quality aggregates for media {media_id}: "
            f"guest_caliber={quality_aggregates['average_guest_caliber']:.1f}, "
            f"professionalism={quality_aggregates['average_professionalism']:.1f}, "
            f"content_depth={quality_aggregates['content_depth']}, "
            f"sample_size={quality_aggregates['quality_sample_size']}"
        )
    else:
        logger.warning(
            f"No analyzed episodes found for media {media_id} - "
            f"cannot calculate quality aggregates"
        )

    return {
        'episodes_analyzed': episodes_analyzed,
        'total_episodes_checked': len(unanalyzed),
        'quality_aggregates': quality_aggregates
    }
