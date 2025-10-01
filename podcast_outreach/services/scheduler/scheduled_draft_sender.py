"""
Scheduled Draft Sender

Processes scheduled drafts and sends them at their scheduled time.
Runs as a background task integrated with the existing task scheduler.
"""

import logging
import asyncio
from datetime import datetime, timedelta
from typing import List, Dict, Any
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.services.email.draft_manager import DraftManager

logger = logging.getLogger(__name__)


class ScheduledDraftSender:
    """Service for processing and sending scheduled drafts"""

    @staticmethod
    async def get_drafts_ready_to_send() -> List[Dict[str, Any]]:
        """
        Get all drafts that are scheduled to be sent now or in the past.

        Returns:
            List of draft dictionaries ready to send
        """
        try:
            async with get_db_async() as db:
                drafts = await db.fetch_all("""
                    SELECT
                        message_id, nylas_message_id, grant_id, recipient_emails,
                        cc_emails, bcc_emails, subject, body_html, thread_id,
                        scheduled_send_at, created_by
                    FROM email_messages
                    WHERE message_status = 'scheduled'
                      AND scheduled_send_at <= NOW()
                    ORDER BY scheduled_send_at ASC
                    LIMIT 100
                """)

                return [dict(draft) for draft in drafts]

        except Exception as e:
            logger.error(f"Error getting scheduled drafts: {e}")
            return []

    @staticmethod
    async def send_scheduled_draft(draft_id: int) -> bool:
        """
        Send a single scheduled draft.

        Args:
            draft_id: The message_id of the draft to send

        Returns:
            True if sent successfully, False otherwise
        """
        try:
            await DraftManager.send_draft(draft_id)
            logger.info(f"Successfully sent scheduled draft {draft_id}")
            return True

        except Exception as e:
            logger.error(f"Error sending scheduled draft {draft_id}: {e}")

            # Mark as failed
            try:
                async with get_db_async() as db:
                    await db.execute("""
                        UPDATE email_messages
                        SET message_status = 'failed'
                        WHERE message_id = $1
                    """, draft_id)
            except Exception as update_error:
                logger.error(f"Error marking draft {draft_id} as failed: {update_error}")

            return False

    @staticmethod
    async def process_scheduled_drafts() -> Dict[str, int]:
        """
        Main processing function to send all drafts that are ready.
        This should be called periodically (e.g., every minute).

        Returns:
            Dictionary with processing stats
        """
        logger.info("Starting scheduled draft processing...")

        try:
            # Get drafts ready to send
            drafts = await ScheduledDraftSender.get_drafts_ready_to_send()

            if not drafts:
                logger.debug("No scheduled drafts ready to send")
                return {"total": 0, "sent": 0, "failed": 0}

            logger.info(f"Found {len(drafts)} scheduled drafts ready to send")

            sent_count = 0
            failed_count = 0

            # Process each draft
            for draft in drafts:
                draft_id = draft["message_id"]
                scheduled_time = draft["scheduled_send_at"]

                logger.info(
                    f"Processing scheduled draft {draft_id} "
                    f"(scheduled for {scheduled_time})"
                )

                success = await ScheduledDraftSender.send_scheduled_draft(draft_id)

                if success:
                    sent_count += 1
                else:
                    failed_count += 1

                # Small delay between sends to avoid rate limiting
                await asyncio.sleep(0.5)

            logger.info(
                f"Scheduled draft processing complete. "
                f"Sent: {sent_count}, Failed: {failed_count}"
            )

            return {
                "total": len(drafts),
                "sent": sent_count,
                "failed": failed_count
            }

        except Exception as e:
            logger.error(f"Error in process_scheduled_drafts: {e}")
            return {"total": 0, "sent": 0, "failed": 0, "error": str(e)}

    @staticmethod
    async def get_scheduled_drafts_count() -> int:
        """Get count of pending scheduled drafts"""
        try:
            async with get_db_async() as db:
                count = await db.fetch_val("""
                    SELECT COUNT(*)
                    FROM email_messages
                    WHERE message_status = 'scheduled'
                """)
                return count or 0

        except Exception as e:
            logger.error(f"Error getting scheduled drafts count: {e}")
            return 0

    @staticmethod
    async def reschedule_draft(draft_id: int, new_scheduled_time: datetime) -> bool:
        """
        Reschedule a draft to a new send time.

        Args:
            draft_id: The message_id of the draft
            new_scheduled_time: New datetime to send

        Returns:
            True if rescheduled successfully
        """
        try:
            async with get_db_async() as db:
                result = await db.execute("""
                    UPDATE email_messages
                    SET scheduled_send_at = $1,
                        message_status = 'scheduled',
                        last_edited_at = NOW()
                    WHERE message_id = $2
                      AND message_status IN ('scheduled', 'draft', 'failed')
                """, new_scheduled_time, draft_id)

                if result:
                    logger.info(f"Rescheduled draft {draft_id} to {new_scheduled_time}")
                    return True
                else:
                    logger.warning(f"Could not reschedule draft {draft_id}")
                    return False

        except Exception as e:
            logger.error(f"Error rescheduling draft {draft_id}: {e}")
            return False

    @staticmethod
    async def cancel_scheduled_send(draft_id: int) -> bool:
        """
        Cancel a scheduled send and revert to draft status.

        Args:
            draft_id: The message_id of the draft

        Returns:
            True if cancelled successfully
        """
        try:
            async with get_db_async() as db:
                result = await db.execute("""
                    UPDATE email_messages
                    SET message_status = 'draft',
                        scheduled_send_at = NULL,
                        last_edited_at = NOW()
                    WHERE message_id = $1
                      AND message_status = 'scheduled'
                """, draft_id)

                if result:
                    logger.info(f"Cancelled scheduled send for draft {draft_id}")
                    return True
                else:
                    logger.warning(f"Could not cancel scheduled send for draft {draft_id}")
                    return False

        except Exception as e:
            logger.error(f"Error cancelling scheduled send for draft {draft_id}: {e}")
            return False


# Background task runner
async def run_scheduled_draft_sender_loop():
    """
    Continuous loop to process scheduled drafts.
    This should be started as a background task when the application starts.
    """
    logger.info("Scheduled draft sender loop started")

    while True:
        try:
            await ScheduledDraftSender.process_scheduled_drafts()

            # Wait 1 minute before next check
            await asyncio.sleep(60)

        except Exception as e:
            logger.error(f"Error in scheduled draft sender loop: {e}")
            # Wait a bit longer on error to avoid rapid error loops
            await asyncio.sleep(120)
