"""
Migration: Add email thread archival support for account disconnection scenarios

This migration adds fields to track:
1. Which grant_id was used to send emails in a thread
2. Whether a thread is archived due to grant revocation
3. The reason for archival

This enables read-only access to old threads after email account changes.
"""

import asyncio
from podcast_outreach.database.connection import get_db_async


async def run_migration():
    """Add archival support fields to email_threads table"""

    async with get_db_async() as db:
        print("Adding archival support to email_threads table...")

        # Add new columns for grant tracking and archival
        await db.execute("""
            -- Track which grant was used for this thread
            ALTER TABLE email_threads
            ADD COLUMN IF NOT EXISTS original_grant_id VARCHAR(255);

            -- Track if thread is archived due to account disconnection
            ALTER TABLE email_threads
            ADD COLUMN IF NOT EXISTS is_archived BOOLEAN DEFAULT FALSE;

            -- Reason for archival (e.g., 'grant_revoked', 'account_disconnected')
            ALTER TABLE email_threads
            ADD COLUMN IF NOT EXISTS archive_reason VARCHAR(100);

            -- When was it archived
            ALTER TABLE email_threads
            ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;
        """)

        print("✓ Added archival columns to email_threads")

        # Create index for querying archived threads
        await db.execute("""
            CREATE INDEX IF NOT EXISTS idx_email_threads_archived
            ON email_threads(is_archived, campaign_id)
            WHERE is_archived = TRUE;
        """)

        print("✓ Created index for archived threads")

        # Add helpful comments
        await db.execute("""
            COMMENT ON COLUMN email_threads.original_grant_id IS
                'Nylas grant_id that was used to send emails in this thread. Used to determine if thread should be archived when grant is revoked.';

            COMMENT ON COLUMN email_threads.is_archived IS
                'Whether this thread is read-only due to the associated email account being disconnected.';

            COMMENT ON COLUMN email_threads.archive_reason IS
                'Why this thread was archived: grant_revoked, account_disconnected, etc.';
        """)

        print("✓ Added column comments")

        # Backfill existing threads with grant_id from campaign_email_accounts
        await db.execute("""
            -- Try to populate original_grant_id for existing threads
            UPDATE email_threads et
            SET original_grant_id = (
                SELECT cea.nylas_grant_id
                FROM campaign_email_accounts cea
                WHERE cea.campaign_id = et.campaign_id
                AND cea.is_active = TRUE
                LIMIT 1
            )
            WHERE et.original_grant_id IS NULL
            AND et.campaign_id IS NOT NULL;
        """)

        print("✓ Backfilled original_grant_id for existing threads")

        print("\n✅ Migration completed successfully!")
        print("\nNext steps:")
        print("1. Update inbox.py to check is_archived before allowing replies")
        print("2. Add archive_threads_for_grant() function to mark threads as archived")
        print("3. Update frontend to show read-only badge for archived threads")


if __name__ == "__main__":
    asyncio.run(run_migration())
