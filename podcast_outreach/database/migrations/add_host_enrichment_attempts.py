"""
Migration to add host_enrichment_attempts column to track enrichment retry attempts
"""

import asyncio
import logging
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)

async def up():
    """Add host_enrichment_attempts column to media table"""
    pool = await get_db_pool()

    try:
        async with pool.acquire() as conn:
            # Add the column with default value of 0
            await conn.execute("""
                ALTER TABLE media
                ADD COLUMN IF NOT EXISTS host_enrichment_attempts INTEGER DEFAULT 0;
            """)

            # Add a comment for documentation
            await conn.execute("""
                COMMENT ON COLUMN media.host_enrichment_attempts IS
                'Number of times host name enrichment has been attempted. Max 2 attempts to prevent infinite loops.';
            """)

            # Create an index for efficient querying
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_media_host_enrichment_attempts
                ON media(host_enrichment_attempts)
                WHERE host_enrichment_attempts < 2;
            """)

            logger.info("Successfully added host_enrichment_attempts column to media table")

    except Exception as e:
        logger.error(f"Error adding host_enrichment_attempts column: {e}")
        raise

async def down():
    """Remove host_enrichment_attempts column from media table"""
    pool = await get_db_pool()

    try:
        async with pool.acquire() as conn:
            # Drop the index first
            await conn.execute("""
                DROP INDEX IF EXISTS idx_media_host_enrichment_attempts;
            """)

            # Drop the column
            await conn.execute("""
                ALTER TABLE media
                DROP COLUMN IF EXISTS host_enrichment_attempts;
            """)

            logger.info("Successfully removed host_enrichment_attempts column from media table")

    except Exception as e:
        logger.error(f"Error removing host_enrichment_attempts column: {e}")
        raise

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(up())