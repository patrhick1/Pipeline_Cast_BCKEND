#!/usr/bin/env python3
"""
Migration script to standardize placement statuses in the database.

Old status mapping to new statuses:
- pending → responded (but we don't create placements with pending, so this shouldn't exist)
- initial_reply → responded
- confirmed_interest → interested
- confirmed → scheduling
- recording_booked → scheduled
- live → published
- form_submitted → scheduling (if they submitted a form, they're in scheduling)
- meeting_booked → scheduling

Status progression:
responded → interested → scheduling → scheduled → recorded → published → paid

Alternative branches:
- rejected (negative response)
- cancelled (after scheduling)
"""

import asyncio
import logging
from datetime import datetime
from podcast_outreach.database.connection import get_db_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Define status mappings
STATUS_MAPPINGS = {
    # Old status → New status
    'pending': 'responded',  # Shouldn't exist, but handle it
    'initial_reply': 'responded',
    'confirmed_interest': 'interested',
    'confirmed': 'scheduling',
    'recording_booked': 'scheduled',
    'live': 'published',
    'form_submitted': 'scheduling',
    'meeting_booked': 'scheduling',
    # These remain the same
    'responded': 'responded',
    'interested': 'interested',
    'scheduling': 'scheduling',
    'scheduled': 'scheduled',
    'recorded': 'recorded',
    'published': 'published',
    'paid': 'paid',
    'rejected': 'rejected',
    'cancelled': 'cancelled',
    'declined': 'rejected',  # Alternative form
}

async def get_current_status_counts():
    """Get counts of current placement statuses."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        query = """
        SELECT current_status, COUNT(*) as count 
        FROM placements 
        GROUP BY current_status 
        ORDER BY count DESC
        """
        results = await conn.fetch(query)
        return {row['current_status']: row['count'] for row in results}

async def update_placement_statuses():
    """Update placement statuses to new standardized values."""
    pool = await get_db_pool()
    
    # Get current status counts before migration
    logger.info("Getting current status counts...")
    before_counts = await get_current_status_counts()
    logger.info(f"Current status distribution: {before_counts}")
    
    # Track updates
    update_counts = {}
    
    async with pool.acquire() as conn:
        async with conn.transaction():
            for old_status, new_status in STATUS_MAPPINGS.items():
                if old_status != new_status:  # Only update if different
                    query = """
                    UPDATE placements 
                    SET current_status = $1 
                    WHERE current_status = $2
                    RETURNING placement_id
                    """
                    
                    results = await conn.fetch(query, new_status, old_status)
                    count = len(results)
                    
                    if count > 0:
                        update_counts[f"{old_status} → {new_status}"] = count
                        logger.info(f"Updated {count} placements from '{old_status}' to '{new_status}'")
                        
                        # Also update status_history records
                        history_query = """
                        UPDATE status_history 
                        SET old_status = CASE 
                            WHEN old_status = $2 THEN $1 
                            ELSE old_status 
                        END,
                        new_status = CASE 
                            WHEN new_status = $2 THEN $1 
                            ELSE new_status 
                        END
                        WHERE old_status = $2 OR new_status = $2
                        """
                        await conn.execute(history_query, new_status, old_status)
    
    # Get status counts after migration
    after_counts = await get_current_status_counts()
    logger.info(f"New status distribution: {after_counts}")
    
    return {
        'before': before_counts,
        'after': after_counts,
        'updates': update_counts
    }

async def validate_migration():
    """Validate that all statuses are now standardized."""
    pool = await get_db_pool()
    
    valid_statuses = {
        'responded', 'interested', 'scheduling', 'scheduled', 
        'recorded', 'published', 'paid', 'rejected', 'cancelled'
    }
    
    async with pool.acquire() as conn:
        query = """
        SELECT DISTINCT current_status 
        FROM placements 
        WHERE current_status IS NOT NULL
        """
        results = await conn.fetch(query)
        current_statuses = {row['current_status'] for row in results}
        
        invalid_statuses = current_statuses - valid_statuses
        
        if invalid_statuses:
            logger.warning(f"Found invalid statuses after migration: {invalid_statuses}")
            return False
        else:
            logger.info("All placement statuses are now standardized!")
            return True

async def main():
    """Run the migration."""
    try:
        logger.info("Starting placement status standardization migration...")
        
        # Run the migration
        results = await update_placement_statuses()
        
        # Log summary
        logger.info("\n=== Migration Summary ===")
        logger.info(f"Total updates made: {sum(results['updates'].values())}")
        for change, count in results['updates'].items():
            logger.info(f"  {change}: {count}")
        
        # Validate migration
        is_valid = await validate_migration()
        
        if is_valid:
            logger.info("\nMigration completed successfully!")
        else:
            logger.warning("\nMigration completed but found non-standard statuses.")
            logger.info("These may be custom statuses that need manual review.")
        
        return results
        
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        raise

if __name__ == "__main__":
    asyncio.run(main())