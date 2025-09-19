#!/usr/bin/env python3
"""
Add guest enrichment tracking to episodes table.

This migration adds fields to track guest enrichment attempts
to prevent infinite retries of failed enrichments.
"""

import psycopg2
from psycopg2 import sql
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

def run_migration():
    """Add guest enrichment tracking columns to episodes table."""

    conn = psycopg2.connect(
        dbname=os.environ.get("PGDATABASE"),
        user=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST"),
        port=os.environ.get("PGPORT")
    )

    try:
        with conn.cursor() as cursor:
            # Add guest_enrichment_attempts column
            cursor.execute("""
                ALTER TABLE episodes
                ADD COLUMN IF NOT EXISTS guest_enrichment_attempts INTEGER DEFAULT 0;
            """)

            # Add guest_enrichment_status column for better tracking
            cursor.execute("""
                ALTER TABLE episodes
                ADD COLUMN IF NOT EXISTS guest_enrichment_status VARCHAR(50) DEFAULT 'pending'
                    CHECK (guest_enrichment_status IN ('pending', 'in_progress', 'completed', 'failed', 'skipped'));
            """)

            # Add last enrichment attempt timestamp
            cursor.execute("""
                ALTER TABLE episodes
                ADD COLUMN IF NOT EXISTS guest_enrichment_last_attempt TIMESTAMPTZ;
            """)

            # Add enrichment error message for debugging
            cursor.execute("""
                ALTER TABLE episodes
                ADD COLUMN IF NOT EXISTS guest_enrichment_error TEXT;
            """)

            # Add index for efficient querying of episodes to enrich
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_episodes_guest_enrichment_status
                ON episodes(guest_enrichment_status)
                WHERE guest_enrichment_status IN ('pending', 'in_progress');
            """)

            # Add index for tracking failed attempts
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_episodes_guest_enrichment_attempts
                ON episodes(guest_enrichment_attempts)
                WHERE guest_enrichment_attempts < 2;
            """)

            # Update existing episodes with guest_contacts to 'completed' status
            cursor.execute("""
                UPDATE episodes
                SET guest_enrichment_status = 'completed'
                WHERE guest_contacts IS NOT NULL
                AND jsonb_array_length(guest_contacts) > 0
                AND guest_enrichment_status = 'pending';
            """)

            # Add comments for documentation
            cursor.execute("""
                COMMENT ON COLUMN episodes.guest_enrichment_attempts IS
                    'Number of times guest enrichment has been attempted. Max 2 attempts.';
            """)

            cursor.execute("""
                COMMENT ON COLUMN episodes.guest_enrichment_status IS
                    'Status of guest enrichment: pending, in_progress, completed, failed, or skipped.';
            """)

            cursor.execute("""
                COMMENT ON COLUMN episodes.guest_enrichment_last_attempt IS
                    'Timestamp of the last enrichment attempt.';
            """)

            cursor.execute("""
                COMMENT ON COLUMN episodes.guest_enrichment_error IS
                    'Error message from the last failed enrichment attempt.';
            """)

            conn.commit()
            print("[OK] Successfully added guest enrichment tracking columns to episodes table")

            # Get statistics
            cursor.execute("""
                SELECT
                    COUNT(*) FILTER (WHERE guest_enrichment_status = 'pending') as pending,
                    COUNT(*) FILTER (WHERE guest_enrichment_status = 'completed') as completed,
                    COUNT(*) FILTER (WHERE guest_enrichment_status = 'failed') as failed,
                    COUNT(*) FILTER (WHERE guest_enrichment_status = 'skipped') as skipped
                FROM episodes;
            """)
            stats = cursor.fetchone()

            print(f"\nCurrent episode enrichment status:")
            print(f"  Pending: {stats[0]}")
            print(f"  Completed: {stats[1]}")
            print(f"  Failed: {stats[2]}")
            print(f"  Skipped: {stats[3]}")

    except psycopg2.Error as e:
        print(f"[ERROR] Error during migration: {e}")
        conn.rollback()
        raise
    finally:
        conn.close()

if __name__ == "__main__":
    run_migration()