#!/usr/bin/env python3
"""
Test script to verify that the episode deduplication fix works correctly.
This simulates the scenario where episodes from Airtable migration
get re-discovered through ListenNotes/Podscan APIs.
"""

import asyncio
import logging
from datetime import date, datetime
from typing import Dict, Any
from dotenv import load_dotenv

# Load environment variables before importing database modules
load_dotenv()

from podcast_outreach.database.connection import get_db_pool, close_db_pool
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.services.media.episode_handler import EpisodeHandlerService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def test_episode_deduplication():
    """Test the episode deduplication logic."""
    
    logger.info("=" * 60)
    logger.info("TESTING EPISODE DEDUPLICATION FIX")
    logger.info("=" * 60)
    
    try:
        pool = await get_db_pool()
        
        # Test parameters
        test_media_id = 1  # You may need to adjust this based on your database
        test_episode_title = "Test Episode - Migration Fix"
        test_publish_date = date(2024, 1, 15)
        
        logger.info(f"\nTest Setup:")
        logger.info(f"  Media ID: {test_media_id}")
        logger.info(f"  Episode Title: {test_episode_title}")
        logger.info(f"  Publish Date: {test_publish_date}")
        
        # Step 1: Clean up any existing test episodes
        logger.info("\n1. Cleaning up existing test episodes...")
        async with pool.acquire() as conn:
            cleanup_query = """
            DELETE FROM episodes 
            WHERE media_id = $1 AND title = $2;
            """
            await conn.execute(cleanup_query, test_media_id, test_episode_title)
        
        # Step 2: Create an episode as if it came from Airtable migration
        logger.info("\n2. Creating episode with Airtable source (simulating migration)...")
        airtable_episode = {
            'media_id': test_media_id,
            'title': test_episode_title,
            'publish_date': test_publish_date,
            'source_api': 'Airtable',
            'api_episode_id': 'airtable_rec12345',
            'episode_summary': 'This is a test episode from Airtable migration',
            'duration_sec': 1800,
        }
        
        created_episode = await episode_queries.insert_episode(airtable_episode)
        if created_episode:
            logger.info(f"   ✓ Created episode ID {created_episode['episode_id']} with source_api='Airtable'")
        else:
            logger.error("   ✗ Failed to create test episode")
            return False
        
        original_episode_id = created_episode['episode_id']
        
        # Step 3: Try to insert the same episode with ListenNotes source
        logger.info("\n3. Attempting to create same episode with ListenNotes source...")
        logger.info("   (This simulates discovery finding the same episode)")
        
        # Initialize episode handler
        handler = EpisodeHandlerService()
        
        # Create raw episode data as if from ListenNotes
        listennotes_raw = {
            'id': 'ln_episode_67890',  # Different API ID
            'title': test_episode_title,  # Same title
            'pub_date_ms': int(datetime(2024, 1, 15).timestamp() * 1000),  # Same date
            'description': 'Updated description from ListenNotes',
            'audio_length_sec': 1800,
        }
        
        # Standardize the episode data
        standardized = handler._standardize_episode_data(listennotes_raw, 'ListenNotes', test_media_id)
        
        if standardized:
            logger.info(f"   Standardized episode: source_api={standardized['source_api']}, "
                       f"api_episode_id={standardized['api_episode_id']}")
        
        # Now test the duplicate detection logic directly
        logger.info("\n4. Testing duplicate detection logic...")
        
        # First check: by API ID (should not find anything)
        existing_by_api = await episode_queries.get_episode_by_api_id(
            api_episode_id=standardized['api_episode_id'],
            media_id=test_media_id,
            source_api='ListenNotes'
        )
        
        if existing_by_api:
            logger.warning("   ✗ Found episode by API ID (unexpected - should be different)")
        else:
            logger.info("   ✓ No episode found by API ID (expected - different source)")
        
        # Second check: by title and date (should find the Airtable episode)
        existing_by_title_date = await episode_queries.get_episode_by_title_and_date(
            media_id=test_media_id,
            title=test_episode_title,
            publish_date=test_publish_date
        )
        
        if existing_by_title_date:
            logger.info(f"   ✓ Found existing episode by title/date: ID {existing_by_title_date['episode_id']}")
            logger.info(f"     Original source_api: {existing_by_title_date['source_api']}")
            logger.info(f"     Original api_episode_id: {existing_by_title_date['api_episode_id']}")
        else:
            logger.error("   ✗ No episode found by title/date (unexpected - should find Airtable episode)")
            return False
        
        # Step 5: Update the API identifiers (as the handler would do)
        logger.info("\n5. Updating episode with new API identifiers...")
        updated = await episode_queries.update_episode_api_identifiers(
            episode_id=original_episode_id,
            source_api='ListenNotes',
            api_episode_id=standardized['api_episode_id']
        )
        
        if updated:
            logger.info(f"   ✓ Updated episode ID {original_episode_id}")
            logger.info(f"     New source_api: {updated['source_api']}")
            logger.info(f"     New api_episode_id: {updated['api_episode_id']}")
        else:
            logger.error("   ✗ Failed to update episode API identifiers")
            return False
        
        # Step 6: Verify no duplicates were created
        logger.info("\n6. Verifying no duplicates exist...")
        async with pool.acquire() as conn:
            count_query = """
            SELECT COUNT(*) as count
            FROM episodes
            WHERE media_id = $1 AND title = $2;
            """
            result = await conn.fetchrow(count_query, test_media_id, test_episode_title)
            episode_count = result['count']
            
            if episode_count == 1:
                logger.info(f"   ✓ Only 1 episode exists (no duplicates)")
            else:
                logger.error(f"   ✗ Found {episode_count} episodes (duplicates exist!)")
                return False
        
        # Step 7: Test with database constraint (if migration was run)
        logger.info("\n7. Testing database constraint (if exists)...")
        try:
            # Try to insert a duplicate directly
            duplicate_episode = {
                'media_id': test_media_id,
                'title': test_episode_title,
                'publish_date': test_publish_date,
                'source_api': 'PodscanFM',
                'api_episode_id': 'podscan_99999',
                'episode_summary': 'Duplicate attempt',
            }
            await episode_queries.insert_episode(duplicate_episode)
            logger.warning("   ⚠ Duplicate insert succeeded (constraint may not be active)")
            logger.warning("   Run 'python run_episode_dedup_migration.py' to add the constraint")
        except Exception as e:
            if 'unique_episode_per_media_title_date' in str(e) or 'duplicate key' in str(e):
                logger.info("   ✓ Database constraint prevented duplicate (good!)")
            else:
                logger.warning(f"   ⚠ Insert failed with unexpected error: {e}")
        
        # Clean up test data
        logger.info("\n8. Cleaning up test data...")
        async with pool.acquire() as conn:
            await conn.execute(cleanup_query, test_media_id, test_episode_title)
        logger.info("   ✓ Test data cleaned up")
        
        logger.info("\n" + "=" * 60)
        logger.info("TEST COMPLETED SUCCESSFULLY")
        logger.info("The episode deduplication fix is working correctly!")
        logger.info("=" * 60)
        return True
        
    except Exception as e:
        logger.error(f"Test failed with error: {e}", exc_info=True)
        return False
    finally:
        await close_db_pool()


async def check_for_existing_duplicates():
    """Check if there are existing duplicate episodes in the database."""
    
    logger.info("\n" + "=" * 60)
    logger.info("CHECKING FOR EXISTING DUPLICATE EPISODES")
    logger.info("=" * 60)
    
    try:
        pool = await get_db_pool()
        
        async with pool.acquire() as conn:
            # Check for duplicates
            query = """
            WITH duplicates AS (
                SELECT 
                    media_id,
                    title,
                    publish_date,
                    COUNT(*) as count,
                    array_agg(source_api ORDER BY created_at) as sources,
                    array_agg(api_episode_id ORDER BY created_at) as api_ids
                FROM episodes
                WHERE title IS NOT NULL AND publish_date IS NOT NULL
                GROUP BY media_id, title, publish_date
                HAVING COUNT(*) > 1
            )
            SELECT * FROM duplicates
            ORDER BY count DESC
            LIMIT 10;
            """
            
            results = await conn.fetch(query)
            
            if results:
                logger.warning(f"\nFound {len(results)} sets of duplicate episodes!")
                logger.warning("\nTop duplicates:")
                for i, row in enumerate(results, 1):
                    logger.warning(f"{i}. Media {row['media_id']}: '{row['title'][:50]}...'")
                    logger.warning(f"   Date: {row['publish_date']}, Count: {row['count']}")
                    logger.warning(f"   Sources: {row['sources']}")
                    logger.warning(f"   API IDs: {row['api_ids'][:3]}...")
                
                logger.warning("\n⚠ Run 'python run_episode_dedup_migration.py' to clean these up!")
            else:
                logger.info("\n✓ No duplicate episodes found in the database")
        
    except Exception as e:
        logger.error(f"Check failed: {e}", exc_info=True)
    finally:
        await close_db_pool()


async def main():
    """Main test runner."""
    
    # First check for existing duplicates
    await check_for_existing_duplicates()
    
    # Then run the deduplication test
    success = await test_episode_deduplication()
    
    if success:
        logger.info("\n✅ All tests passed!")
    else:
        logger.error("\n❌ Some tests failed!")
        exit(1)


if __name__ == "__main__":
    asyncio.run(main())