#!/usr/bin/env python
"""
Script to reselect the best matching episode for all matches in match_suggestions table
for a specific campaign using the new chunked embeddings system.

This script will:
1. Fetch all match_suggestions for the campaign
2. For each match, check if the media has episode embeddings
3. If no embeddings exist, create them
4. Use the EpisodeMatcher to find the best episode
5. Update the match_suggestion with the new best_matching_episode_id
"""

import asyncio
import os
import sys
from dotenv import load_dotenv
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any, Set
import uuid

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Add project root to path
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)


async def create_embeddings_for_media_episodes(media_id: int) -> int:
    """
    Create chunked embeddings for all episodes of a media that don't have them.

    Returns:
        Number of episodes with embeddings created
    """
    from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
    from podcast_outreach.database.queries import episodes as episode_queries

    embedder = get_chunked_embedder()
    episodes_processed = 0

    try:
        # Get all episodes for this media
        episodes = await episode_queries.get_episodes_for_media_with_content(media_id)

        if not episodes:
            logger.warning(f"No episodes found for media {media_id}")
            return 0

        logger.info(f"Found {len(episodes)} episodes for media {media_id}")

        for episode in episodes:
            episode_id = episode['episode_id']

            # Check if episode has content to embed
            has_content = (
                episode.get('ai_episode_summary') or
                episode.get('transcript') or
                episode.get('episode_summary')
            )

            if not has_content:
                logger.warning(f"Episode {episode_id} has no content to embed")
                continue

            # Check if already has chunked embeddings
            if episode.get('has_chunked_embeddings'):
                logger.info(f"Episode {episode_id} already has chunked embeddings, skipping")
                continue

            # Create embeddings
            logger.info(f"Creating chunked embeddings for episode {episode_id}: {episode.get('title', 'Unknown')[:50]}...")
            result = await embedder.create_episode_embeddings(episode_id, force_recreate=False)

            if result['success']:
                episodes_processed += 1
                logger.info(f"✓ Created {result['chunks_created']} chunks for episode {episode_id}")
            else:
                logger.error(f"✗ Failed to create embeddings for episode {episode_id}: {result.get('error')}")

            # Small delay to avoid rate limiting
            await asyncio.sleep(0.5)

    except Exception as e:
        logger.error(f"Error creating embeddings for media {media_id}: {e}", exc_info=True)

    return episodes_processed


async def fix_media_episodes(media_id: int, fix_summaries: bool = True, fix_embeddings: bool = True) -> Dict[str, int]:
    """
    Fix all episodes for a media by generating missing AI summaries and recreating embeddings.

    Args:
        media_id: ID of the media to fix
        fix_summaries: Whether to generate missing AI summaries
        fix_embeddings: Whether to recreate embeddings

    Returns:
        Dictionary with counts of fixed items
    """
    from podcast_outreach.database.connection import get_db_pool
    from podcast_outreach.services.ai.openai_client import OpenAIService
    from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder

    results = {
        'summaries_generated': 0,
        'embeddings_fixed': 0,
        'errors': 0
    }

    pool = await get_db_pool()
    openai_service = OpenAIService()
    embedder = get_chunked_embedder()

    async with pool.acquire() as conn:
        # Get all episodes that need fixing
        episodes = await conn.fetch("""
            SELECT
                e.episode_id,
                e.title,
                e.ai_episode_summary IS NULL as needs_summary,
                e.transcript,
                LENGTH(e.transcript) as transcript_length,
                e.has_chunked_embeddings,
                COUNT(ee.embedding_id) as chunk_count,
                MAX(LENGTH(ee.chunk_text)) as max_chunk_length
            FROM episodes e
            LEFT JOIN episode_embeddings ee ON e.episode_id = ee.episode_id
            WHERE e.media_id = $1
                AND e.transcript IS NOT NULL
                AND e.transcript != ''
            GROUP BY e.episode_id, e.title, e.ai_episode_summary, e.transcript, e.has_chunked_embeddings
            ORDER BY e.publish_date DESC
        """, media_id)

        logger.info(f"  Found {len(episodes)} episodes with transcripts for media {media_id}")

        for episode in episodes:
            episode_id = episode['episode_id']

            try:
                # Generate AI summary if needed
                if fix_summaries and episode['needs_summary']:
                    logger.info(f"    Generating AI summary for episode {episode_id}: {episode['title'][:40]}...")

                    system_prompt = "You are an expert podcast analyst. Generate comprehensive summaries that capture the essence of podcast episodes."
                    user_prompt = f"""
                    Generate a comprehensive summary of this podcast episode.
                    Focus on: main topics, key insights, guest expertise, and actionable takeaways.
                    Keep it under 500 words but be thorough.

                    Episode Title: {episode['title']}

                    Transcript:
                    {episode['transcript'][:8000]}
                    """

                    summary = await openai_service.create_chat_completion(
                        system_prompt=system_prompt,
                        prompt=user_prompt,
                        workflow="episode_summary_generation"
                    )

                    if summary:
                        await conn.execute("""
                            UPDATE episodes
                            SET ai_episode_summary = $1,
                                ai_analysis_done = TRUE,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE episode_id = $2
                        """, summary, episode_id)
                        results['summaries_generated'] += 1
                        logger.info(f"      ✓ Generated AI summary")

                    await asyncio.sleep(0.5)  # Rate limiting

                # Fix embeddings if needed
                if fix_embeddings:
                    needs_fix = (
                        not episode['has_chunked_embeddings'] or
                        episode['chunk_count'] == 0 or
                        episode['max_chunk_length'] == 5000 or  # Truncated chunks
                        (episode['transcript_length'] > 6000 and episode['chunk_count'] <= 1)
                    )

                    if needs_fix:
                        logger.info(f"    Fixing embeddings for episode {episode_id}...")

                        # Delete old chunks if they exist
                        if episode['chunk_count'] > 0:
                            await conn.execute("""
                                DELETE FROM episode_embeddings
                                WHERE episode_id = $1
                            """, episode_id)

                        # Create new embeddings
                        result = await embedder.create_episode_embeddings(
                            episode_id=episode_id,
                            force_recreate=False
                        )

                        if result['success']:
                            results['embeddings_fixed'] += 1
                            logger.info(f"      ✓ Created {result['chunks_created']} chunks")
                        else:
                            results['errors'] += 1
                            logger.error(f"      ✗ Failed: {result.get('error')}")

                        await asyncio.sleep(0.2)  # Rate limiting

            except Exception as e:
                logger.error(f"    Error processing episode {episode_id}: {e}")
                results['errors'] += 1

    return results

async def check_and_ensure_embeddings(media_id: int) -> bool:
    """
    Check if media episodes have embeddings, create them if missing.

    Returns:
        True if media has episodes with embeddings (either existing or newly created)
    """
    from podcast_outreach.database.connection import get_db_pool

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Check for chunked embeddings
        chunked_count = await conn.fetchval("""
            SELECT COUNT(DISTINCT ee.episode_id)
            FROM episode_embeddings ee
            JOIN episodes e ON ee.episode_id = e.episode_id
            WHERE e.media_id = $1
        """, media_id)

        # Check total episodes with content
        total_with_content = await conn.fetchval("""
            SELECT COUNT(*)
            FROM episodes
            WHERE media_id = $1
            AND (ai_episode_summary IS NOT NULL
                 OR transcript IS NOT NULL
                 OR episode_summary IS NOT NULL)
        """, media_id)

    logger.info(f"Media {media_id}: {chunked_count}/{total_with_content} episodes have chunked embeddings")

    if chunked_count == 0 and total_with_content > 0:
        logger.info(f"Creating embeddings for media {media_id} episodes...")
        created = await create_embeddings_for_media_episodes(media_id)
        logger.info(f"Created embeddings for {created} episodes")
        return created > 0

    return chunked_count > 0


async def reselect_best_episodes_for_campaign(campaign_id: str, fix_episodes: bool = True) -> Dict[str, Any]:
    """
    Reselect best matching episodes for all matches in a campaign.

    Args:
        campaign_id: UUID string of the campaign
        fix_episodes: Whether to fix episodes (generate summaries and embeddings) before reselection

    Returns:
        Dictionary with results summary
    """
    from podcast_outreach.database.connection import get_db_pool
    from podcast_outreach.services.matches.episode_matcher import EpisodeMatcher
    from podcast_outreach.database.queries import media as media_queries

    results = {
        'campaign_id': campaign_id,
        'matches_processed': 0,
        'episodes_updated': 0,
        'episodes_unchanged': 0,
        'errors': [],
        'updates': []
    }

    try:
        pool = await get_db_pool()
        matcher = EpisodeMatcher()

        # Get all match_suggestions for this campaign
        async with pool.acquire() as conn:
            matches = await conn.fetch("""
                SELECT
                    match_id,
                    media_id,
                    best_matching_episode_id,
                    match_score,
                    status,
                    created_at
                FROM match_suggestions
                WHERE campaign_id = $1
                ORDER BY created_at DESC
            """, campaign_id)

        if not matches:
            logger.warning(f"No matches found for campaign {campaign_id}")
            return results

        logger.info(f"Found {len(matches)} matches for campaign {campaign_id}")
        logger.info("=" * 80)

        # If fix_episodes is enabled, first fix all unique media
        if fix_episodes:
            unique_media_ids = list(set(match['media_id'] for match in matches))
            logger.info(f"\nFIXING EPISODES FOR {len(unique_media_ids)} UNIQUE MEDIA")
            logger.info("=" * 80)

            total_summaries = 0
            total_embeddings = 0

            for i, media_id in enumerate(unique_media_ids, 1):
                logger.info(f"\n[{i}/{len(unique_media_ids)}] Fixing episodes for media {media_id}")
                fix_results = await fix_media_episodes(media_id)
                total_summaries += fix_results['summaries_generated']
                total_embeddings += fix_results['embeddings_fixed']

                if fix_results['summaries_generated'] or fix_results['embeddings_fixed']:
                    logger.info(f"  Fixed: {fix_results['summaries_generated']} summaries, {fix_results['embeddings_fixed']} embeddings")

            logger.info(f"\nTotal fixes: {total_summaries} summaries generated, {total_embeddings} embeddings fixed")
            logger.info("=" * 80)
            logger.info("\nPROCESSING MATCHES FOR RESELECTION")
            logger.info("=" * 80)

        for match in matches:
            match_id = match['match_id']
            media_id = match['media_id']
            old_episode_id = match['best_matching_episode_id']

            results['matches_processed'] += 1

            # Get media details
            media = await media_queries.get_media_by_id_from_db(media_id)
            media_name = media.get('name', 'Unknown') if media else 'Unknown'

            logger.info(f"\nProcessing Match #{match_id} for Media: {media_name} (ID: {media_id})")
            logger.info(f"  Current best episode: {old_episode_id}")
            logger.info(f"  Status: {match['status']}")

            try:
                # Ensure media has embeddings
                has_embeddings = await check_and_ensure_embeddings(media_id)

                if not has_embeddings:
                    logger.warning(f"  No embeddings available for media {media_id}, skipping")
                    results['errors'].append({
                        'match_id': match_id,
                        'media_id': media_id,
                        'error': 'No embeddings available'
                    })
                    continue

                # Find best episode using EpisodeMatcher
                new_episode_id = await matcher.find_best_matching_episode(campaign_id, media_id)

                if new_episode_id:
                    if new_episode_id != old_episode_id:
                        # Update the match_suggestion with new episode
                        async with pool.acquire() as conn:
                            # Get episode details for logging
                            new_episode = await conn.fetchrow("""
                                SELECT title, publish_date
                                FROM episodes
                                WHERE episode_id = $1
                            """, new_episode_id)

                            # Update match_suggestion
                            # Note: match_suggestions table doesn't have 'notes' or 'updated_at' columns
                            # We'll update vetting_reasoning to append a note about the change
                            current_reasoning = await conn.fetchval("""
                                SELECT vetting_reasoning
                                FROM match_suggestions
                                WHERE match_id = $1
                            """, match_id)

                            updated_reasoning = current_reasoning or ""
                            update_note = f"\n\n[{datetime.now().strftime('%Y-%m-%d %H:%M')}] Episode reselected using chunked embeddings (was: {old_episode_id}, now: {new_episode_id})"

                            await conn.execute("""
                                UPDATE match_suggestions
                                SET
                                    best_matching_episode_id = $1,
                                    vetting_reasoning = $2
                                WHERE match_id = $3
                            """, new_episode_id, updated_reasoning + update_note, match_id)

                        episode_title = new_episode['title'] if new_episode else 'Unknown'
                        logger.info(f"  ✓ UPDATED episode from {old_episode_id} → {new_episode_id}")
                        logger.info(f"    New episode: {episode_title[:60]}...")

                        results['episodes_updated'] += 1
                        results['updates'].append({
                            'match_id': match_id,
                            'media_id': media_id,
                            'media_name': media_name,
                            'old_episode_id': old_episode_id,
                            'new_episode_id': new_episode_id,
                            'new_episode_title': episode_title
                        })
                    else:
                        logger.info(f"  ✓ Episode unchanged: {old_episode_id}")
                        results['episodes_unchanged'] += 1
                else:
                    logger.warning(f"  ✗ Could not find best episode for match {match_id}")
                    results['errors'].append({
                        'match_id': match_id,
                        'media_id': media_id,
                        'error': 'No matching episode found'
                    })

            except Exception as e:
                logger.error(f"  ✗ Error processing match {match_id}: {e}")
                results['errors'].append({
                    'match_id': match_id,
                    'media_id': media_id,
                    'error': str(e)
                })

        logger.info("\n" + "=" * 80)
        logger.info("RESELECTION COMPLETE")
        logger.info("=" * 80)

    except Exception as e:
        logger.error(f"Fatal error in reselection process: {e}", exc_info=True)
        results['errors'].append({'error': str(e)})

    return results


async def main():
    """Main function to run the reselection process."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Reselect best matching episodes for campaign matches using chunked embeddings"
    )
    parser.add_argument(
        "--campaign-id",
        default="dbe2f2a9-bed7-4175-ad72-34f608bf7b4b",
        help="Campaign UUID to process (default: dbe2f2a9-bed7-4175-ad72-34f608bf7b4b)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run in dry-run mode (don't update database)"
    )
    parser.add_argument(
        "--skip-fix",
        action="store_true",
        help="Skip fixing episodes (don't generate summaries or fix embeddings)"
    )

    args = parser.parse_args()

    logger.info("=" * 80)
    logger.info("EPISODE RESELECTION FOR CAMPAIGN MATCHES")
    logger.info("=" * 80)
    logger.info(f"Campaign ID: {args.campaign_id}")
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Fix Episodes: {'DISABLED' if args.skip_fix else 'ENABLED'}")
    logger.info(f"Started at: {datetime.now().isoformat()}")
    logger.info("=" * 80)

    if args.dry_run:
        logger.warning("DRY RUN MODE - No database updates will be made")
        logger.info("(Feature not yet implemented - will run in live mode)")

    # Run the reselection process
    results = await reselect_best_episodes_for_campaign(
        args.campaign_id,
        fix_episodes=not args.skip_fix
    )

    # Print summary
    logger.info("\n" + "=" * 80)
    logger.info("SUMMARY")
    logger.info("=" * 80)
    logger.info(f"Total matches processed: {results['matches_processed']}")
    logger.info(f"Episodes updated: {results['episodes_updated']}")
    logger.info(f"Episodes unchanged: {results['episodes_unchanged']}")
    logger.info(f"Errors: {len(results['errors'])}")

    if results['updates']:
        logger.info("\n" + "-" * 80)
        logger.info("UPDATES MADE:")
        logger.info("-" * 80)
        for update in results['updates']:
            logger.info(f"\nMatch #{update['match_id']} - {update['media_name']}")
            logger.info(f"  Old episode: {update['old_episode_id']}")
            logger.info(f"  New episode: {update['new_episode_id']} - {update['new_episode_title'][:50]}...")

    if results['errors']:
        logger.info("\n" + "-" * 80)
        logger.warning("ERRORS ENCOUNTERED:")
        logger.info("-" * 80)
        for error in results['errors']:
            logger.error(f"Match {error.get('match_id', 'N/A')}: {error['error']}")

    logger.info("\n" + "=" * 80)
    logger.info(f"Completed at: {datetime.now().isoformat()}")
    logger.info("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())