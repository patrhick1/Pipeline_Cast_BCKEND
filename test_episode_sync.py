#!/usr/bin/env python3
"""
Manual test script for episode sync pipeline.
This runs the episode sync immediately without waiting for the scheduler.
Use this to test the optimized episode sync with:
- 90-day interval
- Priority scoring
- ListenNotes API integration
- 1000 podcast batch size
"""

import asyncio
import logging
import sys
import os
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.database.connection import init_db_pool, close_db_pool
from podcast_outreach.services.media.episode_sync import main_episode_sync_orchestrator
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)


async def test_episode_sync():
    """
    Test the episode sync pipeline with all optimizations.

    This will:
    1. Query for podcasts using priority scoring (new, active campaigns, then others)
    2. Process up to 1000 podcasts
    3. Use APIs first (Podscan → ListenNotes → RSS)
    4. Only sync podcasts meeting time criteria (90 days default, 30 days for active)
    5. Flag episodes for transcription (checking existing transcript status)
    """
    try:
        logger.info("=" * 60)
        logger.info("EPISODE SYNC TEST - Testing Optimized Pipeline")
        logger.info("=" * 60)

        # Initialize database connection pool
        logger.info("Initializing database connection...")
        await init_db_pool()

        logger.info("\n" + "=" * 60)
        logger.info("Configuration:")
        logger.info("- Batch Size: 1000 podcasts")
        logger.info("- Default Interval: 90 days (quarterly)")
        logger.info("- Active Campaign Interval: 30 days (monthly)")
        logger.info("- API Priority: Podscan → ListenNotes → RSS")
        logger.info("- Concurrency: 30 parallel syncs")
        logger.info("=" * 60 + "\n")

        # Run the main episode sync orchestrator
        start_time = datetime.now()
        logger.info("Starting episode sync orchestrator...")

        # This calls the main sync function that:
        # - Queries media using get_media_to_sync_episodes() with priority scoring
        # - Syncs episodes using API-first approach
        # - Flags episodes for transcription intelligently
        await main_episode_sync_orchestrator()

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        logger.info("\n" + "=" * 60)
        logger.info("EPISODE SYNC TEST COMPLETED")
        logger.info(f"Duration: {duration:.2f} seconds")
        logger.info("=" * 60)

        logger.info("\n✅ Test completed successfully!")
        logger.info("\nWhat was tested:")
        logger.info("1. Priority query (new podcasts first, then active campaigns)")
        logger.info("2. ListenNotes API integration (should see API calls before RSS)")
        logger.info("3. 90-day interval enforcement (most podcasts should be skipped)")
        logger.info("4. Transcript status checking (only flags episodes without transcripts)")

        logger.info("\n📝 Note: Transcription runs separately every 30 minutes")
        logger.info("The episode sync only flags episodes with needs_transcription=true")

    except KeyboardInterrupt:
        logger.info("\n\nTest interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Error during test: {e}", exc_info=True)
        sys.exit(1)
    finally:
        # Clean up database connection
        logger.info("\nClosing database connection...")
        await close_db_pool()


async def check_sync_status():
    """
    Optional: Check what will be synced before running.
    Shows which podcasts are due for syncing based on priority.
    """
    from podcast_outreach.database.queries import media as media_queries

    logger.info("\n" + "=" * 60)
    logger.info("Checking what will be synced...")
    logger.info("=" * 60)

    # Get the podcasts that would be synced
    media_to_sync = await media_queries.get_media_to_sync_episodes()

    if not media_to_sync:
        logger.info("No podcasts need syncing at this time")
    else:
        logger.info(f"Found {len(media_to_sync)} podcasts to sync:")

        # Show first 10 as examples
        for i, media in enumerate(media_to_sync[:10], 1):
            logger.info(f"{i}. {media['name']} (ID: {media['media_id']}, Source: {media.get('source_api', 'Unknown')})")

        if len(media_to_sync) > 10:
            logger.info(f"... and {len(media_to_sync) - 10} more")

    return len(media_to_sync)


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("EPISODE SYNC TEST")
    print("=" * 60)
    print("This will run the optimized episode sync pipeline:")
    print("- Priority scoring (new -> active -> others)")
    print("- API-first (Podscan -> ListenNotes -> RSS)")
    print("- 90-day default interval")
    print("- Up to 1000 podcasts per batch")
    print("=" * 60)

    # Option to check first or run immediately
    choice = input("\nOptions:\n1. Check what will be synced\n2. Run sync immediately\n\nChoice (1 or 2): ")

    async def main():
        await init_db_pool()

        try:
            if choice == "1":
                count = await check_sync_status()
                if count > 0:
                    confirm = input(f"\nProceed with syncing {count} podcasts? (yes/no): ")
                    if confirm.lower() == 'yes':
                        await test_episode_sync()
            elif choice == "2":
                await test_episode_sync()
            else:
                print("Invalid choice")
        finally:
            await close_db_pool()

    # Run the async main function
    asyncio.run(main())