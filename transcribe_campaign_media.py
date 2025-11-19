"""
Script to transcribe episodes for media discovered in a specific campaign.
Finds episodes needing transcription via campaign_media_discoveries table.
"""

import asyncio
import os
import sys
from dotenv import load_dotenv
import logging
from typing import List, Dict, Any, Optional

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Add project root to path
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)


async def transcribe_campaign_episodes(
    campaign_id: str,
    media_id: Optional[int] = None,
    limit: int = 10,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Transcribe episodes for media discovered in a specific campaign.

    Args:
        campaign_id: UUID of the campaign to process
        media_id: Optional media_id to filter to specific podcast
        limit: Maximum number of episodes to process
        dry_run: If True, only shows what would be processed without making changes

    Returns:
        Dictionary with processing results
    """
    # Import after adding to path
    from podcast_outreach.database.queries import episodes as episode_queries
    from podcast_outreach.services.media.transcriber import MediaTranscriber
    from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
    from podcast_outreach.services.ai.openai_client import OpenAIService

    results = {
        "total_found": 0,
        "processed": 0,
        "failed": 0,
        "skipped": 0,
        "errors": [],
        "episodes_processed": [],
        "transcriptions_created": 0,
        "ai_summaries_created": 0,
        "chunked_embeddings_created": 0
    }

    try:
        # Initialize services
        transcriber = MediaTranscriber()
        chunked_embedder = get_chunked_embedder()
        openai_service = OpenAIService()

        # Get episodes that need transcription for this campaign
        logger.info(f"Searching for episodes needing transcription for campaign {campaign_id}...")

        # Build query to find episodes via campaign_media_discoveries
        if media_id:
            query = """
                SELECT DISTINCT
                    e.episode_id,
                    e.media_id,
                    e.title,
                    e.publish_date,
                    e.direct_audio_url,
                    e.duration_sec,
                    e.transcript IS NOT NULL as has_transcript,
                    e.ai_episode_summary IS NOT NULL as has_ai_summary,
                    e.has_chunked_embeddings,
                    m.name as podcast_name,
                    m.rss_url
                FROM campaign_media_discoveries cmd
                JOIN media m ON cmd.media_id = m.media_id
                JOIN episodes e ON e.media_id = m.media_id
                WHERE cmd.campaign_id = %s
                    AND e.transcribe = TRUE
                    AND e.transcript IS NULL
                    AND e.direct_audio_url IS NOT NULL
                    AND e.direct_audio_url != ''
                    AND m.media_id = %s
                ORDER BY e.publish_date DESC
                LIMIT %s
            """
            params = (campaign_id, media_id, limit)
        else:
            query = """
                SELECT DISTINCT
                    e.episode_id,
                    e.media_id,
                    e.title,
                    e.publish_date,
                    e.direct_audio_url,
                    e.duration_sec,
                    e.transcript IS NOT NULL as has_transcript,
                    e.ai_episode_summary IS NOT NULL as has_ai_summary,
                    e.has_chunked_embeddings,
                    m.name as podcast_name,
                    m.rss_url
                FROM campaign_media_discoveries cmd
                JOIN media m ON cmd.media_id = m.media_id
                JOIN episodes e ON e.media_id = m.media_id
                WHERE cmd.campaign_id = %s
                    AND e.transcribe = TRUE
                    AND e.transcript IS NULL
                    AND e.direct_audio_url IS NOT NULL
                    AND e.direct_audio_url != ''
                ORDER BY e.publish_date DESC
                LIMIT %s
            """
            params = (campaign_id, limit)

        # Execute query
        import psycopg2
        from psycopg2.extras import RealDictCursor

        database_url = os.getenv('DATABASE_URL')
        if not database_url:
            raise ValueError("DATABASE_URL not found in environment variables")

        conn = psycopg2.connect(database_url)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(query, params)
        episodes = cur.fetchall()

        results["total_found"] = len(episodes)

        if not episodes:
            logger.info("No episodes found that need transcription.")
            return results

        logger.info(f"Found {len(episodes)} episodes to transcribe")

        # Process each episode
        for i, episode in enumerate(episodes, 1):
            episode_id = episode['episode_id']
            title = episode['title']
            podcast_name = episode['podcast_name']
            audio_url = episode['direct_audio_url']
            duration_sec = episode.get('duration_sec')
            duration = f"{duration_sec // 60}m {duration_sec % 60}s" if duration_sec else 'unknown'

            logger.info(f"\n[{i}/{len(episodes)}] Processing episode {episode_id}")
            logger.info(f"  Title: {title[:60]}...")
            logger.info(f"  Podcast: {podcast_name}")
            logger.info(f"  Duration: {duration}")
            logger.info(f"  Audio URL: {audio_url[:80]}...")

            if dry_run:
                logger.info("  [DRY RUN] Would transcribe this episode")
                results["skipped"] += 1
                continue

            try:
                # Get full episode data
                episode_data = await episode_queries.get_episode_by_id(episode_id)
                if not episode_data:
                    logger.error(f"  Failed to fetch full episode data")
                    results["failed"] += 1
                    results["errors"].append(f"Episode {episode_id}: Failed to fetch data")
                    continue

                processing_steps = []

                # Step 1: Download audio
                logger.info("  Step 1: Downloading audio...")
                download_result = await transcriber.download_audio(audio_url, episode_id)

                if not download_result:
                    logger.error("  Failed to download audio")
                    results["failed"] += 1
                    results["errors"].append(f"Episode {episode_id}: Failed to download audio")
                    continue

                audio_file_path, needs_compression = download_result
                logger.info(f"  Downloaded to: {audio_file_path}")

                # Step 2: Compress if needed
                if needs_compression:
                    logger.info("  Step 2: Compressing large audio file...")
                    audio_file_path = await transcriber.compress_audio(audio_file_path)
                    logger.info(f"  Compressed to: {audio_file_path}")
                    processing_steps.append("compression")

                # Step 3: Transcribe audio
                logger.info("  Step 3: Transcribing audio with Gemini...")
                logger.info("  This may take several minutes depending on episode length...")

                try:
                    # transcribe_audio returns: (transcript, ai_summary, embedding)
                    transcript, ai_summary, embedding = await transcriber.transcribe_audio(
                        audio_path=audio_file_path,
                        episode_id=episode_id,
                        episode_title=title
                    )

                    if transcript:
                        logger.info(f"  Successfully transcribed ({len(transcript)} chars)")
                        results["transcriptions_created"] += 1
                        processing_steps.append("transcription")

                        # Update database with transcript
                        await episode_queries.update_episode_by_dict(episode_id, {
                            'transcript': transcript
                        })

                        # Check if AI summary was created
                        if ai_summary:
                            logger.info(f"  AI summary created ({len(ai_summary)} chars)")
                            results["ai_summaries_created"] += 1
                            processing_steps.append("ai_summary")

                            # Update database with AI summary
                            await episode_queries.update_episode_by_dict(episode_id, {
                                'ai_episode_summary': ai_summary
                            })

                        # Check if embedding was created
                        if embedding:
                            logger.info("  Embedding created")
                            processing_steps.append("embedding")

                            # Update database with embedding
                            await episode_queries.update_episode_by_dict(episode_id, {
                                'embedding': embedding
                            })
                    else:
                        logger.error("  Transcription returned empty result")
                        results["failed"] += 1
                        results["errors"].append(f"Episode {episode_id}: Empty transcription result")
                        continue

                except Exception as transcribe_error:
                    logger.error(f"  Transcription error: {transcribe_error}")
                    results["failed"] += 1
                    results["errors"].append(f"Episode {episode_id}: {str(transcribe_error)}")
                    continue

                # Step 4: Ensure chunked embeddings exist
                # Refresh episode data to check current state
                episode_data = await episode_queries.get_episode_by_id(episode_id)
                has_chunked_embeddings = episode_data.get('has_chunked_embeddings', False)

                if not has_chunked_embeddings:
                    logger.info("  Step 4: Creating chunked embeddings...")
                    embedding_result = await chunked_embedder.create_episode_embeddings(
                        episode_id=episode_id,
                        force_recreate=False
                    )

                    if embedding_result['success']:
                        logger.info(f"  Created {embedding_result['chunks_created']} embedding chunks")
                        results["chunked_embeddings_created"] += embedding_result['chunks_created']
                        processing_steps.append("chunked_embeddings")
                    else:
                        logger.warning(f"  Chunked embedding creation failed: {embedding_result.get('message')}")
                else:
                    logger.info("  Chunked embeddings already exist")

                # Record successful processing
                results["processed"] += 1
                results["episodes_processed"].append({
                    "episode_id": episode_id,
                    "title": title,
                    "podcast": podcast_name,
                    "steps_completed": processing_steps
                })
                logger.info(f"  Completed processing. Steps: {', '.join(processing_steps)}")

                # Delay to avoid overwhelming APIs
                await asyncio.sleep(1)

            except Exception as e:
                logger.error(f"  Error processing episode {episode_id}: {e}")
                results["failed"] += 1
                results["errors"].append(f"Episode {episode_id}: {str(e)}")

        conn.close()

    except Exception as e:
        logger.error(f"Critical error in processing: {e}")
        results["errors"].append(f"Critical error: {str(e)}")

    return results


async def main():
    """Main function to run the transcription script."""

    import argparse
    parser = argparse.ArgumentParser(
        description="Transcribe episodes for media discovered in a specific campaign"
    )
    parser.add_argument("--campaign-id", required=True, help="Campaign UUID to process")
    parser.add_argument("--media-id", type=int, help="Process episodes for a specific media ID only")
    parser.add_argument("--limit", type=int, default=10, help="Maximum number of episodes to process (default: 10)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be processed without making changes")

    args = parser.parse_args()

    print("=" * 80)
    print("CAMPAIGN MEDIA TRANSCRIPTION SCRIPT")
    print("=" * 80)
    print(f"Campaign ID: {args.campaign_id}")
    print(f"Media ID: {args.media_id if args.media_id else 'All'}")
    print(f"Limit: {args.limit}")
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print("\nThis script will:")
    print("  1. Find media discovered for the campaign via campaign_media_discoveries")
    print("  2. Identify episodes that need transcription (transcribe=TRUE, transcript=NULL)")
    print("  3. Download and transcribe audio using Gemini 2.0 Flash")
    print("  4. Generate AI summaries optimized for matching")
    print("  5. Create chunked embeddings for semantic search")
    print("=" * 80)

    if not args.dry_run:
        confirm = input("\nThis will download audio and consume API credits. Continue? (y/N): ")
        if confirm.lower() != 'y':
            print("Aborted.")
            return

    results = await transcribe_campaign_episodes(
        campaign_id=args.campaign_id,
        media_id=args.media_id,
        limit=args.limit,
        dry_run=args.dry_run
    )

    # Print summary
    print("\n" + "=" * 80)
    print("PROCESSING SUMMARY")
    print("=" * 80)
    print(f"Total episodes found: {results['total_found']}")
    print(f"Successfully processed: {results['processed']}")
    print(f"Failed: {results['failed']}")
    print(f"Skipped (dry run): {results['skipped']}")

    if results.get('transcriptions_created', 0) > 0:
        print(f"\nTranscriptions:")
        print(f"  Episodes transcribed: {results['transcriptions_created']}")

    if results.get('ai_summaries_created', 0) > 0:
        print(f"  AI summaries created: {results['ai_summaries_created']}")

    if results.get('chunked_embeddings_created', 0) > 0:
        print(f"\nChunked Embeddings:")
        print(f"  Total chunks created: {results['chunked_embeddings_created']}")

    if results['episodes_processed']:
        print(f"\nProcessed Episodes:")
        for ep in results['episodes_processed']:
            print(f"  - [{ep['episode_id']}] {ep['title'][:60]}...")
            print(f"    Podcast: {ep['podcast']}")
            if ep.get('steps_completed'):
                steps_display = []
                for step in ep['steps_completed']:
                    if step == 'transcription':
                        steps_display.append("Transcription")
                    elif step == 'ai_summary':
                        steps_display.append("AI Summary")
                    elif step == 'embeddings':
                        steps_display.append("Embeddings")
                    elif step == 'chunked_embeddings':
                        steps_display.append("Chunked Embeddings")
                print(f"    Steps completed: {', '.join(steps_display)}")

    if results['errors']:
        print("\nErrors encountered:")
        for error in results['errors']:
            print(f"  - {error}")

    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
