#!/usr/bin/env python3
"""
Test script to fetch podcasts from ListenNotes and Podscan using existing MediaFetcher functions.
This script uses the same methods as the automated discovery service.
"""

import asyncio
import logging
import sys
import os
import uuid
from typing import List, Tuple, Set
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.database.connection import init_db_pool, get_db_pool, close_db_pool, get_background_task_pool
from podcast_outreach.services.media.podcast_fetcher import MediaFetcher
from podcast_outreach.services.ai.utils import generate_genre_ids, generate_podscan_category_ids
from podcast_outreach.services.ai.openai_client import OpenAIService
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)

# Test keyword
TEST_KEYWORD = "bioavailable extracts"
# Use a test campaign ID (you can use the Anna Sitkoff campaign or create a test UUID)
TEST_CAMPAIGN_ID = uuid.UUID("dbe2f2a9-bed7-4175-ad72-34f608bf7b4b")  # Anna Sitkoff's campaign


async def test_listennotes_search(media_fetcher: MediaFetcher, keyword: str, genre_ids: str) -> List[dict]:
    """Test ListenNotes search using the existing MediaFetcher method."""
    logger.info(f"\n{'='*60}")
    logger.info(f"TESTING LISTENNOTES SEARCH")
    logger.info(f"{'='*60}")
    logger.info(f"Keyword: '{keyword}'")
    logger.info(f"Genre IDs: {genre_ids}")

    try:
        # Use the existing tracking method from MediaFetcher
        processed_ids_session = set()

        # Call the internal ListenNotes search method with tracking
        results = await media_fetcher._search_listennotes_with_tracking(
            keyword=keyword,
            genre_ids_str=genre_ids,
            campaign_uuid=TEST_CAMPAIGN_ID,
            processed_ids_session=processed_ids_session
        )

        logger.info(f"\n✓ ListenNotes returned {len(results)} results")

        # Display first 5 results
        podcasts_info = []
        for i, (media_id, is_new) in enumerate(results[:5], 1):
            # Get media details from database
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                query = """
                SELECT media_id, name, description, rss_url, total_episodes, host_names
                FROM media
                WHERE media_id = $1
                """
                media = await conn.fetchrow(query, media_id)
                if media:
                    media_dict = dict(media)
                    media_dict['is_new'] = is_new
                    podcasts_info.append(media_dict)
                    logger.info(f"\n{i}. {media['name']}")
                    logger.info(f"   Media ID: {media_id} ({'NEW' if is_new else 'EXISTING'})")
                    logger.info(f"   Episodes: {media['total_episodes'] or 'Unknown'}")
                    logger.info(f"   Hosts: {', '.join(media['host_names']) if media['host_names'] else 'Unknown'}")
                    logger.info(f"   Description: {media['description'][:150]}..." if media['description'] else "   Description: N/A")

        return podcasts_info

    except Exception as e:
        logger.error(f"Error in ListenNotes search: {e}", exc_info=True)
        return []


async def test_podscan_search(media_fetcher: MediaFetcher, keyword: str, category_ids: str) -> List[dict]:
    """Test Podscan search using the existing MediaFetcher method."""
    logger.info(f"\n{'='*60}")
    logger.info(f"TESTING PODSCAN SEARCH")
    logger.info(f"{'='*60}")
    logger.info(f"Keyword: '{keyword}'")
    logger.info(f"Category IDs: {category_ids}")

    try:
        # Use the existing tracking method from MediaFetcher
        processed_ids_session = set()

        # Call the internal Podscan search method with tracking
        results = await media_fetcher._search_podscan_with_tracking(
            keyword=keyword,
            campaign_uuid=TEST_CAMPAIGN_ID,
            processed_ids_session=processed_ids_session,
            podscan_category_ids_override=category_ids
        )

        logger.info(f"\n✓ Podscan returned {len(results)} results")

        # Display first 5 results
        podcasts_info = []
        for i, (media_id, is_new) in enumerate(results[:5], 1):
            # Get media details from database
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                query = """
                SELECT media_id, name, description, rss_url, total_episodes, host_names
                FROM media
                WHERE media_id = $1
                """
                media = await conn.fetchrow(query, media_id)
                if media:
                    media_dict = dict(media)
                    media_dict['is_new'] = is_new
                    podcasts_info.append(media_dict)
                    logger.info(f"\n{i}. {media['name']}")
                    logger.info(f"   Media ID: {media_id} ({'NEW' if is_new else 'EXISTING'})")
                    logger.info(f"   Episodes: {media['total_episodes'] or 'Unknown'}")
                    logger.info(f"   Hosts: {', '.join(media['host_names']) if media['host_names'] else 'Unknown'}")
                    logger.info(f"   Description: {media['description'][:150]}..." if media['description'] else "   Description: N/A")

        return podcasts_info

    except Exception as e:
        logger.error(f"Error in Podscan search: {e}", exc_info=True)
        return []


async def main():
    """Main function to test podcast searching."""
    try:
        # Initialize database connection pool
        logger.info("Initializing database connection...")
        await init_db_pool()

        # Also initialize background task pool (MediaFetcher might need it)
        bg_pool = await get_background_task_pool()

        # Initialize MediaFetcher with background pool
        media_fetcher = MediaFetcher(db_pool=bg_pool)

        # Initialize OpenAI service for generating category IDs
        openai_service = OpenAIService()

        logger.info(f"\n{'='*60}")
        logger.info(f"PODCAST SEARCH TEST")
        logger.info(f"{'='*60}")
        logger.info(f"Testing keyword: '{TEST_KEYWORD}'")
        logger.info(f"Campaign ID: {TEST_CAMPAIGN_ID}")

        # Generate category IDs for the keyword
        logger.info(f"\n{'='*60}")
        logger.info("GENERATING CATEGORY IDs")
        logger.info(f"{'='*60}")

        # Generate ListenNotes genre IDs
        logger.info("Generating ListenNotes genre IDs...")
        listennotes_genre_ids = await generate_genre_ids(
            openai_service,
            TEST_KEYWORD,
            str(TEST_CAMPAIGN_ID)
        )
        logger.info(f"✓ ListenNotes Genre IDs: {listennotes_genre_ids}")

        # Generate Podscan category IDs
        logger.info("\nGenerating Podscan category IDs...")
        podscan_category_ids = await generate_podscan_category_ids(
            openai_service,
            TEST_KEYWORD,
            str(TEST_CAMPAIGN_ID)
        )
        logger.info(f"✓ Podscan Category IDs: {podscan_category_ids}")

        # Test ListenNotes search
        listennotes_results = await test_listennotes_search(
            media_fetcher,
            TEST_KEYWORD,
            listennotes_genre_ids
        )

        # Small delay between API calls
        await asyncio.sleep(2)

        # Test Podscan search
        podscan_results = await test_podscan_search(
            media_fetcher,
            TEST_KEYWORD,
            podscan_category_ids
        )

        # Summary
        logger.info(f"\n{'='*60}")
        logger.info("SEARCH SUMMARY")
        logger.info(f"{'='*60}")
        logger.info(f"Keyword: '{TEST_KEYWORD}'")
        logger.info(f"ListenNotes Results: {len(listennotes_results)} podcasts found")
        logger.info(f"Podscan Results: {len(podscan_results)} podcasts found")

        # Check for overlaps (podcasts found by both services)
        if listennotes_results and podscan_results:
            ln_names = {p['name'].lower() for p in listennotes_results}
            ps_names = {p['name'].lower() for p in podscan_results}
            overlaps = ln_names & ps_names
            if overlaps:
                logger.info(f"\nPodcasts found by BOTH services: {len(overlaps)}")
                for name in list(overlaps)[:3]:
                    logger.info(f"  - {name}")

        # Display category relevance
        logger.info(f"\n{'='*60}")
        logger.info("CATEGORY ID ANALYSIS")
        logger.info(f"{'='*60}")
        logger.info(f"The keyword '{TEST_KEYWORD}' was mapped to:")
        logger.info(f"- ListenNotes genres: {listennotes_genre_ids}")
        logger.info(f"- Podscan categories: {podscan_category_ids}")
        logger.info("\nThese IDs help find podcasts in relevant categories for the keyword.")

        logger.info(f"\n✅ Test completed successfully!")

    except Exception as e:
        logger.error(f"Error during test: {e}", exc_info=True)

    finally:
        # Clean up
        if 'media_fetcher' in locals():
            media_fetcher.cleanup()

        # Close database connections
        logger.info("\nClosing database connections...")
        await close_db_pool()


if __name__ == "__main__":
    print("\n" + "="*60)
    print("PODCAST SEARCH TEST")
    print("="*60)
    print(f"Testing keyword: '{TEST_KEYWORD}'")
    print("This will search both ListenNotes and Podscan APIs")
    print("="*60)

    confirm = input("\nDo you want to run the test? (yes/no): ")
    if confirm.lower() != 'yes':
        print("Test cancelled.")
        sys.exit(0)

    # Run the async main function
    asyncio.run(main())