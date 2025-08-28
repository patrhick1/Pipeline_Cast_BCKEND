#!/usr/bin/env python3
"""
Migration script to add unique constraint for episodes and remove duplicates.
This fixes the issue where episodes from Airtable migration get duplicated
when the same podcast is discovered through ListenNotes/Podscan.
"""

import asyncio
import logging
from datetime import datetime
import asyncpg
from dotenv import load_dotenv

# Load environment variables before importing database modules
load_dotenv()

from podcast_outreach.database.connection import get_db_pool, close_db_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run_migration():
    """Run the episode deduplication and unique constraint migration."""
    
    logger.info("=" * 60)
    logger.info("EPISODE DEDUPLICATION MIGRATION")
    logger.info(f"Started at: {datetime.now()}")
    logger.info("=" * 60)
    
    try:
        pool = await get_db_pool()
        
        async with pool.acquire() as conn:
            # First, analyze duplicates
            logger.info("Analyzing duplicate episodes...")
            
            duplicate_query = """
            WITH duplicates AS (
                SELECT 
                    media_id,
                    title,
                    publish_date,
                    COUNT(*) as duplicate_count,
                    array_agg(episode_id ORDER BY 
                        CASE WHEN transcript IS NOT NULL THEN 1 ELSE 0 END DESC,
                        CASE WHEN ai_episode_summary IS NOT NULL THEN 1 ELSE 0 END DESC,
                        CASE WHEN embedding IS NOT NULL THEN 1 ELSE 0 END DESC,
                        created_at ASC
                    ) as episode_ids
                FROM episodes
                WHERE title IS NOT NULL 
                  AND publish_date IS NOT NULL
                GROUP BY media_id, title, publish_date
                HAVING COUNT(*) > 1
            )
            SELECT 
                media_id,
                title,
                publish_date,
                duplicate_count,
                episode_ids
            FROM duplicates
            ORDER BY duplicate_count DESC
            LIMIT 20;
            """
            
            duplicates = await conn.fetch(duplicate_query)
            
            if duplicates:
                logger.info(f"Found {len(duplicates)} sets of duplicate episodes")
                logger.info("\nTop duplicate episodes (showing first 5):")
                for i, dup in enumerate(duplicates[:5], 1):
                    logger.info(f"  {i}. Media {dup['media_id']}: '{dup['title'][:50]}...' "
                               f"on {dup['publish_date']} - {dup['duplicate_count']} copies")
                
                # Count total duplicates that will be removed
                total_dups_query = """
                SELECT COUNT(*) as total_duplicates
                FROM episodes e1
                WHERE EXISTS (
                    SELECT 1
                    FROM episodes e2
                    WHERE e2.media_id = e1.media_id
                      AND e2.title = e1.title
                      AND e2.publish_date = e1.publish_date
                      AND e2.episode_id < e1.episode_id
                      AND e1.title IS NOT NULL
                      AND e1.publish_date IS NOT NULL
                );
                """
                
                total_result = await conn.fetchrow(total_dups_query)
                total_to_remove = total_result['total_duplicates']
                
                logger.info(f"\nTotal duplicate episodes to be removed: {total_to_remove}")
                
                # Ask for confirmation
                logger.info("\n" + "!" * 60)
                logger.info("WARNING: This will permanently delete duplicate episodes!")
                logger.info("The episode with the most data (transcript, summary, etc.) will be kept.")
                logger.info("!" * 60)
                
                response = input("\nDo you want to proceed? (yes/no): ").strip().lower()
                
                if response != 'yes':
                    logger.info("Migration cancelled by user.")
                    return
                
                # Remove duplicates
                logger.info("\nRemoving duplicate episodes...")
                
                delete_query = """
                DELETE FROM episodes
                WHERE episode_id IN (
                    SELECT e1.episode_id
                    FROM episodes e1
                    JOIN (
                        SELECT 
                            media_id,
                            title,
                            publish_date,
                            MIN(episode_id) as keep_episode_id
                        FROM episodes
                        WHERE title IS NOT NULL 
                          AND publish_date IS NOT NULL
                        GROUP BY media_id, title, publish_date
                        HAVING COUNT(*) > 1
                    ) dups ON 
                        e1.media_id = dups.media_id 
                        AND e1.title = dups.title 
                        AND e1.publish_date = dups.publish_date
                    WHERE e1.episode_id != dups.keep_episode_id
                    ORDER BY 
                        CASE WHEN e1.transcript IS NOT NULL THEN 0 ELSE 1 END,
                        CASE WHEN e1.ai_episode_summary IS NOT NULL THEN 0 ELSE 1 END,
                        CASE WHEN e1.embedding IS NOT NULL THEN 0 ELSE 1 END,
                        e1.created_at DESC
                );
                """
                
                await conn.execute(delete_query)
                logger.info(f"Removed {total_to_remove} duplicate episodes")
                
            else:
                logger.info("No duplicate episodes found!")
            
            # Now add the unique constraint
            logger.info("\nAdding unique constraint to prevent future duplicates...")
            
            # Check PostgreSQL version
            version_query = "SELECT version();"
            version_result = await conn.fetchrow(version_query)
            pg_version = version_result['version']
            logger.info(f"PostgreSQL version: {pg_version}")
            
            # Check if constraint already exists
            constraint_check = """
            SELECT COUNT(*) as count
            FROM pg_constraint
            WHERE conname = 'unique_episode_per_media_title_date';
            """
            constraint_exists = await conn.fetchrow(constraint_check)
            
            if constraint_exists['count'] > 0:
                logger.info("Unique constraint already exists, skipping...")
            else:
                try:
                    # Try PostgreSQL 15+ syntax
                    constraint_query = """
                    ALTER TABLE episodes
                    ADD CONSTRAINT unique_episode_per_media_title_date 
                    UNIQUE NULLS NOT DISTINCT (media_id, title, publish_date);
                    """
                    await conn.execute(constraint_query)
                    logger.info("Added unique constraint (PostgreSQL 15+ syntax)")
                except asyncpg.PostgresSyntaxError:
                    # Fallback for older versions
                    logger.info("PostgreSQL < 15 detected, using unique index instead...")
                    index_query = """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_episode_per_media_title_date
                    ON episodes (media_id, title, publish_date)
                    WHERE title IS NOT NULL AND publish_date IS NOT NULL;
                    """
                    await conn.execute(index_query)
                    logger.info("Added unique index for non-null values")
            
            # Add performance index
            logger.info("\nAdding performance index...")
            perf_index_query = """
            CREATE INDEX IF NOT EXISTS idx_episodes_title_date 
            ON episodes (media_id, title, publish_date);
            """
            await conn.execute(perf_index_query)
            logger.info("Performance index added")
            
            # Final verification
            logger.info("\n" + "=" * 60)
            logger.info("MIGRATION COMPLETED SUCCESSFULLY")
            logger.info("Episodes are now unique by (media_id, title, publish_date)")
            logger.info("=" * 60)
            
    except Exception as e:
        logger.error(f"Migration failed: {e}", exc_info=True)
        raise
    finally:
        await close_db_pool()
        logger.info(f"\nCompleted at: {datetime.now()}")


if __name__ == "__main__":
    asyncio.run(run_migration())