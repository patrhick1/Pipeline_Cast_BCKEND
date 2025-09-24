"""
Script to process existing transcripts that lack AI summaries and embeddings.
This fixes the issue where episodes imported with transcripts never get AI-processed.
Uses chunked embeddings and the MediaAnalyzerService for comprehensive analysis.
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

async def process_episodes_with_existing_transcripts(
    media_id: Optional[int] = None,
    limit: int = 1000,
    dry_run: bool = False,
    use_analyzer: bool = True
) -> Dict[str, Any]:
    """
    Process episodes that have transcripts but lack AI summaries, embeddings, and analysis.
    Uses chunked embeddings and MediaAnalyzerService for comprehensive processing.

    Args:
        media_id: Optional media_id to filter episodes (if None, processes all)
        limit: Maximum number of episodes to process
        dry_run: If True, only shows what would be processed without making changes
        use_analyzer: If True, uses MediaAnalyzerService for comprehensive analysis

    Returns:
        Dictionary with processing results
    """
    # Import after adding to path
    from podcast_outreach.database.queries import episodes as episode_queries
    from podcast_outreach.services.media.transcriber import MediaTranscriber
    from podcast_outreach.services.media.analyzer import MediaAnalyzerService
    from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
    from podcast_outreach.services.ai.openai_client import OpenAIService
    from podcast_outreach.database.queries import media as media_queries
    from podcast_outreach.database.connection import get_db_pool

    results = {
        "total_found": 0,
        "processed": 0,
        "failed": 0,
        "skipped": 0,
        "errors": [],
        "episodes_processed": [],
        "analysis_completed": 0,
        "chunked_embeddings_created": 0
    }

    try:
        # Initialize services
        transcriber = MediaTranscriber()
        media_analyzer = MediaAnalyzerService() if use_analyzer else None
        chunked_embedder = get_chunked_embedder()
        openai_service = OpenAIService()

        # Get episodes that need processing
        logger.info("Searching for episodes with transcripts that need processing...")

        # Build the query - also check for missing chunked embeddings and analysis
        if media_id:
            query = """
                SELECT
                    e.episode_id,
                    e.media_id,
                    e.title,
                    e.publish_date,
                    LENGTH(e.transcript) as transcript_length,
                    e.ai_episode_summary IS NOT NULL as has_ai_summary,
                    e.embedding IS NOT NULL as has_embedding,
                    e.has_chunked_embeddings,
                    e.ai_analysis_done,
                    m.name as podcast_name
                FROM episodes e
                JOIN media m ON e.media_id = m.media_id
                WHERE e.transcript IS NOT NULL
                    AND e.transcript != ''
                    AND (
                        e.ai_episode_summary IS NULL
                        OR e.has_chunked_embeddings = FALSE
                        OR e.ai_analysis_done = FALSE
                    )
                    AND e.media_id = %s
                ORDER BY e.publish_date DESC
                LIMIT %s
            """
            params = (media_id, limit)
        else:
            query = """
                SELECT
                    e.episode_id,
                    e.media_id,
                    e.title,
                    e.publish_date,
                    LENGTH(e.transcript) as transcript_length,
                    e.ai_episode_summary IS NOT NULL as has_ai_summary,
                    e.embedding IS NOT NULL as has_embedding,
                    e.has_chunked_embeddings,
                    e.ai_analysis_done,
                    m.name as podcast_name
                FROM episodes e
                JOIN media m ON e.media_id = m.media_id
                WHERE e.transcript IS NOT NULL
                    AND e.transcript != ''
                    AND (
                        e.ai_episode_summary IS NULL
                        OR e.has_chunked_embeddings = FALSE
                        OR e.ai_analysis_done = FALSE
                    )
                ORDER BY e.publish_date DESC
                LIMIT %s
            """
            params = (limit,)

        # Execute query directly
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
            logger.info("No episodes found that need processing.")
            return results

        logger.info(f"Found {len(episodes)} episodes to process")

        # Process each episode
        for i, episode in enumerate(episodes, 1):
            episode_id = episode['episode_id']
            title = episode['title']
            podcast_name = episode['podcast_name']
            has_ai_summary = episode['has_ai_summary']
            has_embedding = episode['has_embedding']
            has_chunked_embeddings = episode.get('has_chunked_embeddings', False)
            ai_analysis_done = episode.get('ai_analysis_done', False)

            logger.info(f"\n[{i}/{len(episodes)}] Processing episode {episode_id}: {title[:50]}...")
            logger.info(f"  Podcast: {podcast_name}")
            logger.info(f"  Transcript length: {episode['transcript_length']} chars")
            logger.info(f"  Status: AI Summary: {has_ai_summary}, Embedding: {has_embedding}, "
                       f"Chunked: {has_chunked_embeddings}, Analysis: {ai_analysis_done}")

            if dry_run:
                logger.info("  [DRY RUN] Would process this episode")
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

                transcript = episode_data.get('transcript', '')
                processing_steps = []

                # Step 1: Generate AI summary if missing
                ai_summary = episode_data.get('ai_episode_summary')
                if not ai_summary:
                    logger.info("  Step 1: Generating AI summary...")
                    ai_summary = await transcriber.summarize_transcript(
                        transcript=transcript,
                        episode_title=title,
                        podcast_name=podcast_name,
                        episode_summary=episode_data.get('episode_summary', '')
                    )

                    if not ai_summary:
                        logger.error("  Failed to generate AI summary")
                        results["failed"] += 1
                        results["errors"].append(f"Episode {episode_id}: Failed to generate AI summary")
                        continue

                    # Save AI summary immediately
                    await episode_queries.update_episode_by_dict(episode_id, {
                        'ai_episode_summary': ai_summary
                    })
                    logger.info(f"  Generated and saved AI summary ({len(ai_summary)} chars)")
                    processing_steps.append("ai_summary")
                else:
                    logger.info("  AI summary already exists")

                # Step 2: Generate chunked embeddings if missing
                if not has_chunked_embeddings:
                    logger.info("  Step 2: Generating chunked embeddings...")
                    embedding_result = await chunked_embedder.create_episode_embeddings(
                        episode_id=episode_id,
                        force_recreate=False
                    )

                    if embedding_result['success']:
                        logger.info(f"  Created {embedding_result['chunks_created']} embedding chunks")
                        results["chunked_embeddings_created"] += embedding_result['chunks_created']
                        processing_steps.append("chunked_embeddings")
                    else:
                        # Try single embedding as fallback
                        logger.warning("  Chunked embedding failed, trying single embedding...")
                        embedding_text = f"Title: {title}\nSummary: {ai_summary}"
                        embedding = await openai_service.get_embedding(
                            text=embedding_text,
                            workflow="episode_embedding",
                            related_ids={"episode_id": episode_id}
                        )

                        if embedding:
                            await episode_queries.update_episode_by_dict(episode_id, {
                                'embedding': embedding
                            })
                            logger.info("  Generated single embedding as fallback")
                            processing_steps.append("single_embedding")
                        else:
                            logger.error("  Failed to generate any embeddings")
                else:
                    logger.info("  Chunked embeddings already exist")

                # Step 3: Run AI analysis if enabled and not done
                if use_analyzer and not ai_analysis_done:
                    logger.info("  Step 3: Running AI analysis for metadata extraction...")
                    analysis_result = await media_analyzer.analyze_episode(episode_id)

                    if analysis_result['status'] == 'success':
                        logger.info(f"  Analysis complete. Extracted hosts, guests, themes, and keywords")
                        results["analysis_completed"] += 1
                        processing_steps.append("ai_analysis")
                    elif analysis_result['status'] == 'skipped_no_content':
                        logger.info("  Analysis skipped - no content available")
                    else:
                        logger.warning(f"  Analysis failed: {analysis_result.get('message', 'Unknown error')}")
                else:
                    if ai_analysis_done:
                        logger.info("  AI analysis already completed")
                    elif not use_analyzer:
                        logger.info("  AI analysis skipped (disabled)")

                # Record processing
                if processing_steps:
                    results["processed"] += 1
                    results["episodes_processed"].append({
                        "episode_id": episode_id,
                        "title": title,
                        "podcast": podcast_name,
                        "steps_completed": processing_steps
                    })
                    logger.info(f"  Completed processing. Steps: {', '.join(processing_steps)}")
                else:
                    logger.info("  Episode already fully processed")

                # Small delay to avoid overwhelming the API
                await asyncio.sleep(0.5)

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
    """Main function to run the processing script."""

    import argparse
    parser = argparse.ArgumentParser(
        description="Process existing transcripts to generate AI summaries, chunked embeddings, and AI analysis"
    )
    parser.add_argument("--media-id", type=int, help="Process episodes for a specific media ID only")
    parser.add_argument("--limit", type=int, default=10, help="Maximum number of episodes to process (default: 10)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be processed without making changes")
    parser.add_argument("--no-analysis", action="store_true", help="Skip AI analysis for metadata extraction")

    args = parser.parse_args()

    print("=" * 80)
    print("ENHANCED TRANSCRIPT PROCESSING SCRIPT")
    print("=" * 80)
    print(f"Media ID: {args.media_id if args.media_id else 'All'}")
    print(f"Limit: {args.limit}")
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"AI Analysis: {'DISABLED' if args.no_analysis else 'ENABLED'}")
    print("\nFeatures:")
    print("  - AI Summaries from transcripts")
    print("  - Chunked embeddings for better semantic search")
    print("  - AI metadata extraction (hosts, guests, themes, keywords)")
    print("=" * 80)

    if not args.dry_run:
        confirm = input("\nThis will modify the database. Continue? (y/N): ")
        if confirm.lower() != 'y':
            print("Aborted.")
            return

    results = await process_episodes_with_existing_transcripts(
        media_id=args.media_id,
        limit=args.limit,
        dry_run=args.dry_run,
        use_analyzer=not args.no_analysis
    )

    # Print summary
    print("\n" + "=" * 80)
    print("PROCESSING SUMMARY")
    print("=" * 80)
    print(f"Total episodes found: {results['total_found']}")
    print(f"Successfully processed: {results['processed']}")
    print(f"Failed: {results['failed']}")
    print(f"Skipped (dry run): {results['skipped']}")

    if results.get('chunked_embeddings_created', 0) > 0:
        print(f"\nChunked Embeddings:")
        print(f"  Total chunks created: {results['chunked_embeddings_created']}")

    if results.get('analysis_completed', 0) > 0:
        print(f"\nAI Analysis:")
        print(f"  Episodes analyzed: {results['analysis_completed']}")

    if results['episodes_processed']:
        print("\nProcessed Episodes (showing first 10):")
        for ep in results['episodes_processed'][:10]:
            print(f"  - [{ep['episode_id']}] {ep['title'][:50]}...")
            print(f"    Podcast: {ep['podcast']}")
            if ep.get('steps_completed'):
                steps_display = []
                for step in ep['steps_completed']:
                    if step == 'ai_summary':
                        steps_display.append("AI Summary")
                    elif step == 'chunked_embeddings':
                        steps_display.append("Chunked Embeddings")
                    elif step == 'single_embedding':
                        steps_display.append("Single Embedding (fallback)")
                    elif step == 'ai_analysis':
                        steps_display.append("AI Analysis")
                print(f"    Steps completed: {', '.join(steps_display)}")

    if results['errors']:
        print("\nErrors encountered (showing first 10):")
        for error in results['errors'][:10]:
            print(f"  - {error}")

    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())