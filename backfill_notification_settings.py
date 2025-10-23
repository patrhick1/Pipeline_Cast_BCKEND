#!/usr/bin/env python3
"""
Backfill notification_settings for existing users.

This migration script updates all users who have empty or null notification_settings
with proper default values based on their user type.

Usage:
    python backfill_notification_settings.py [--dry-run]

Options:
    --dry-run    Show what would be updated without making changes
"""

import asyncio
import logging
import sys
import os
from typing import Dict, Any, List
from dotenv import load_dotenv

# Add the project root to the path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.utils.notification_defaults import get_default_notification_settings
import json

# Load environment variables
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def get_users_needing_backfill() -> List[Dict[str, Any]]:
    """
    Get all CLIENT users who have empty or null notification_settings.
    Only backfills users with role = 'client'.

    Returns:
        List of user records that need backfilling
    """
    query = """
    SELECT
        person_id,
        email,
        full_name,
        role,
        notification_settings
    FROM people
    WHERE
        role = 'client'
        AND (
            notification_settings IS NULL
            OR notification_settings = '{}'::jsonb
            OR notification_settings = 'null'::jsonb
        )
    ORDER BY person_id
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(query)
        return [dict(row) for row in rows]


async def backfill_user_notification_settings(person_id: int, role: str, dry_run: bool = False) -> bool:
    """
    Update notification_settings for a single user.

    Args:
        person_id: The user's person_id
        role: The user's role (client, prospect, staff, admin)
        dry_run: If True, don't actually update, just log what would happen

    Returns:
        True if successful (or would be successful in dry-run mode)
    """
    # Determine user type for defaults
    user_type = "client"  # Default
    if role in ["prospect"]:
        user_type = "prospect"
    elif role in ["staff", "admin"]:
        user_type = "staff"

    # Get appropriate defaults
    default_settings = get_default_notification_settings(user_type)

    if dry_run:
        logger.info(f"[DRY RUN] Would update person_id={person_id} (role={role}) with: {default_settings}")
        return True

    # Update the database
    query = """
    UPDATE people
    SET
        notification_settings = $1::jsonb,
        updated_at = CURRENT_TIMESTAMP
    WHERE person_id = $2
    RETURNING person_id
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.fetchrow(
                query,
                json.dumps(default_settings),
                person_id
            )
            if result:
                logger.info(f"✓ Updated person_id={person_id} (role={role})")
                return True
            else:
                logger.error(f"✗ Failed to update person_id={person_id}")
                return False
        except Exception as e:
            logger.error(f"✗ Error updating person_id={person_id}: {e}")
            return False


async def run_backfill(dry_run: bool = False):
    """
    Run the backfill migration.

    Args:
        dry_run: If True, don't actually update, just show what would happen
    """
    logger.info("=" * 70)
    logger.info("NOTIFICATION SETTINGS BACKFILL MIGRATION")
    logger.info("=" * 70)

    if dry_run:
        logger.info("🔍 DRY RUN MODE - No changes will be made")
    else:
        logger.info("⚠️  LIVE MODE - Database will be updated")

    logger.info("")

    # Get users needing backfill
    logger.info("Fetching users with empty notification_settings...")
    users = await get_users_needing_backfill()

    if not users:
        logger.info("✓ No client users found needing backfill. All clients already have notification_settings!")
        return

    logger.info(f"Found {len(users)} client users needing backfill")
    logger.info("")

    if dry_run:
        logger.info("Sample of client users to be updated:")
        for user in users[:5]:  # Show first 5
            logger.info(f"  • ID={user['person_id']}, Email={user.get('email', 'N/A')}")
        if len(users) > 5:
            logger.info(f"  ... and {len(users) - 5} more")
        logger.info("")

    # Confirm if not dry run
    if not dry_run:
        logger.info("")
        response = input(f"Proceed with updating {len(users)} client users? (yes/no): ")
        if response.lower() != 'yes':
            logger.info("❌ Migration cancelled by user")
            return
        logger.info("")

    # Process each user
    logger.info("Processing client users...")
    success_count = 0
    fail_count = 0

    for user in users:
        success = await backfill_user_notification_settings(
            person_id=user['person_id'],
            role='client',  # All users in the query are clients
            dry_run=dry_run
        )

        if success:
            success_count += 1
        else:
            fail_count += 1

    # Summary
    logger.info("")
    logger.info("=" * 70)
    logger.info("MIGRATION COMPLETE")
    logger.info("=" * 70)

    if dry_run:
        logger.info(f"Would update: {success_count} users")
    else:
        logger.info(f"✓ Successfully updated: {success_count} users")
        if fail_count > 0:
            logger.error(f"✗ Failed to update: {fail_count} users")

    logger.info("")


async def verify_backfill():
    """
    Verify that all CLIENT users now have notification_settings.
    """
    logger.info("Verifying backfill...")

    query = """
    SELECT COUNT(*) as count
    FROM people
    WHERE
        role = 'client'
        AND (
            notification_settings IS NULL
            OR notification_settings = '{}'::jsonb
            OR notification_settings = 'null'::jsonb
        )
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        result = await conn.fetchrow(query)
        remaining = result['count']

        if remaining == 0:
            logger.info("✓ Verification passed: All client users have notification_settings!")
        else:
            logger.warning(f"⚠️  Verification found {remaining} client users still missing notification_settings")

        return remaining == 0


async def main_async(dry_run: bool = False, verify_only: bool = False):
    """Async main function"""
    if verify_only:
        # Just verify the current state
        await verify_backfill()
    else:
        # Run the backfill
        await run_backfill(dry_run=dry_run)

        # If not dry-run, verify after completion
        if not dry_run:
            print("\n")
            await verify_backfill()


def main():
    """Main entry point"""
    # Check for dry-run flag
    dry_run = '--dry-run' in sys.argv or '-d' in sys.argv
    verify_only = '--verify' in sys.argv or '-v' in sys.argv

    # Run everything in a single event loop
    asyncio.run(main_async(dry_run=dry_run, verify_only=verify_only))


if __name__ == "__main__":
    main()
