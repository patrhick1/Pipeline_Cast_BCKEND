#!/usr/bin/env python3
"""
Background task for bulk email verification.

This task runs periodically (recommended: daily at 2 AM) to process queued emails
in batches using the Kickbox bulk verification API.

Schedule: Daily at 2:00 AM via TaskScheduler
Batch size: 500 emails per job (Kickbox limit)
Processing time: ~5-10 minutes per batch

Usage:
    # Run manually
    python -m podcast_outreach.tasks.bulk_email_verification

    # Or with venv
    venv/Scripts/python.exe -m podcast_outreach.tasks.bulk_email_verification

Based on: podcast_contact_verifier.md v2.5
"""

import asyncio
import logging
import sys
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv('.env')

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.verification.email_verifier import EmailVerificationService

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
BATCH_SIZE = int(os.getenv("EMAIL_VERIFICATION_BULK_BATCH_SIZE", "500"))


async def process_bulk_verification_queue():
    """
    Process queued emails for bulk verification.

    This task should run periodically (e.g., daily) to verify
    emails that were queued during podcast discovery.

    Returns:
        Dict with processing results and statistics
    """
    logger.info("=" * 80)
    logger.info("Starting bulk email verification processing")
    logger.info("=" * 80)

    verifier = EmailVerificationService()

    # Record bulk job start time (for deduplication logic)
    await verifier._record_bulk_job_start()

    try:
        # Get emails queued for verification
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            queued_emails = await conn.fetch("""
                SELECT email
                FROM contact_status
                WHERE verification_status = 'queued'
                ORDER BY updated_at ASC
                LIMIT $1
            """, BATCH_SIZE)

        if not queued_emails:
            logger.info("No emails in verification queue")
            return {
                "status": "completed",
                "queued": 0,
                "processed": 0,
                "deliverable": 0,
                "undeliverable": 0
            }

        emails = [row['email'] for row in queued_emails]
        logger.info(f"Found {len(emails)} queued emails for bulk verification")

        # Perform bulk verification
        logger.info("-" * 80)
        result = await verifier.verify_bulk(emails)
        logger.info("-" * 80)

        logger.info("=" * 80)
        logger.info("Bulk verification completed successfully!")
        logger.info(f"  Total emails: {result.get('total', 0)}")
        logger.info(f"  Verified: {result.get('verified', 0)}")
        logger.info(f"  Deliverable: {result.get('deliverable', 0)}")
        logger.info(f"  Undeliverable: {result.get('undeliverable', 0)}")
        logger.info(f"  Skipped (cached): {result.get('skipped_cached', 0)}")
        logger.info("=" * 80)

        return result

    except Exception as e:
        logger.error(f"Bulk verification processing error: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "queued": len(queued_emails) if 'queued_emails' in locals() else 0,
            "processed": 0
        }


async def retry_pending_verification_pitches():
    """
    Retry pitches that were blocked due to pending email verification.

    This function checks for pitches in 'pending_verification' state where
    the email has now been verified, and updates them to 'ready_to_send'.

    Should run after bulk verification completes (e.g., 3:00 AM daily).

    Returns:
        Dict with retry results
    """
    logger.info("=" * 80)
    logger.info("Starting pending verification pitch retry")
    logger.info("=" * 80)

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Get pitches pending verification for > 1 hour
            pending_pitches = await conn.fetch("""
                SELECT p.pitch_id, p.recipient_email
                FROM pitches p
                WHERE p.pitch_state = 'pending_verification'
                  AND p.updated_at < NOW() - INTERVAL '1 hour'
                LIMIT 100
            """)

            if not pending_pitches:
                logger.info("No pending_verification pitches to retry")
                return {
                    "status": "completed",
                    "retried": 0,
                    "updated": 0
                }

            logger.info(f"Found {len(pending_pitches)} pending_verification pitches to retry")

            updated_count = 0
            for pitch in pending_pitches:
                # Get primary email (first in comma-separated list)
                recipient_email = pitch['recipient_email'] or ''
                email = recipient_email.split(',')[0].strip().lower()

                if not email:
                    continue

                # Check if email is now verified
                email_status = await conn.fetchrow("""
                    SELECT is_deliverable, verification_status
                    FROM contact_status
                    WHERE email = $1
                """, email)

                if email_status and email_status['is_deliverable']:
                    # Email is now verified - update to ready_to_send
                    await conn.execute("""
                        UPDATE pitches
                        SET pitch_state = 'ready_to_send',
                            send_status = 'queued',
                            updated_at = NOW()
                        WHERE pitch_id = $1
                    """, pitch['pitch_id'])
                    updated_count += 1
                    logger.info(f"Pitch {pitch['pitch_id']} ready to send (email {email} now verified)")

            logger.info("=" * 80)
            logger.info(f"Pending verification retry completed!")
            logger.info(f"  Retried: {len(pending_pitches)}")
            logger.info(f"  Updated to ready_to_send: {updated_count}")
            logger.info("=" * 80)

            return {
                "status": "completed",
                "retried": len(pending_pitches),
                "updated": updated_count
            }

    except Exception as e:
        logger.error(f"Pending verification retry error: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e)
        }


async def main():
    """Main task runner"""
    logger.info("Starting bulk email verification task...")

    exit_code = 0

    try:
        # Step 1: Process bulk verification queue
        bulk_result = await process_bulk_verification_queue()

        if bulk_result['status'] == 'error':
            logger.error(f"Bulk verification failed: {bulk_result.get('error')}")
            exit_code = 1
        else:
            logger.info("Bulk verification completed successfully")

        # Step 2: Retry pending verification pitches (optional - runs after bulk)
        # Wait a bit for database to update
        await asyncio.sleep(5)

        retry_result = await retry_pending_verification_pitches()

        if retry_result['status'] == 'error':
            logger.error(f"Pending verification retry failed: {retry_result.get('error')}")
            exit_code = 1
        else:
            logger.info("Pending verification retry completed successfully")

        # Summary
        logger.info("")
        logger.info("=" * 80)
        logger.info("TASK SUMMARY")
        logger.info("=" * 80)
        logger.info("Bulk Verification:")
        logger.info(f"  Status: {bulk_result.get('status')}")
        logger.info(f"  Verified: {bulk_result.get('verified', 0)}")
        logger.info(f"  Deliverable: {bulk_result.get('deliverable', 0)}")
        logger.info(f"  Undeliverable: {bulk_result.get('undeliverable', 0)}")
        logger.info("")
        logger.info("Pending Verification Retry:")
        logger.info(f"  Status: {retry_result.get('status')}")
        logger.info(f"  Updated: {retry_result.get('updated', 0)}")
        logger.info("=" * 80)

    except Exception as e:
        logger.error(f"Error in bulk email verification task: {e}", exc_info=True)
        exit_code = 1

    finally:
        # Clean up database connection pool
        try:
            pool = await get_db_pool()
            if pool and not pool._closed:
                await pool.close()
                logger.info("Database connection pool closed")
        except Exception as e:
            logger.warning(f"Error closing database pool: {e}")

    return exit_code


if __name__ == "__main__":
    """
    Run the bulk email verification task.

    This can be executed manually or scheduled via TaskScheduler.
    Recommended schedule: Daily at 2:00 AM
    """
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
