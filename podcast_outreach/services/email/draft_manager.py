"""
Draft Manager Service

Handles creating, updating, deleting, and sending email drafts.
Supports both admin and client inboxes with Nylas integration.
"""

import logging
import re
from typing import Optional, List, Dict, Any
from datetime import datetime
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.integrations.nylas import NylasAPIClient

logger = logging.getLogger(__name__)


class DraftManager:
    """Service for managing email drafts"""

    @staticmethod
    async def create_draft(
        grant_id: str,
        to_emails: List[str],
        subject: str,
        body: str,
        created_by: int,
        cc_emails: Optional[List[str]] = None,
        bcc_emails: Optional[List[str]] = None,
        thread_id: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
        scheduled_send_at: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Create a new email draft.

        Args:
            grant_id: Nylas grant ID for the account
            to_emails: List of recipient email addresses
            subject: Email subject
            body: Email body (HTML or plain text)
            created_by: Person ID of the creator
            cc_emails: Optional CC recipients
            bcc_emails: Optional BCC recipients
            thread_id: Optional thread ID if this is a reply
            reply_to_message_id: Optional message ID being replied to
            scheduled_send_at: Optional scheduled send time

        Returns:
            Dict with draft details including draft_id
        """
        try:
            # Validate that at least one recipient is provided
            if not to_emails or len(to_emails) == 0:
                raise ValueError(
                    "Cannot create draft: at least one recipient email address is required in to_emails"
                )
            # Create draft in Nylas first (for sync)
            nylas_client = NylasAPIClient(grant_id=grant_id)

            # Note: Current Nylas integration only supports single recipient
            # We'll store the draft in DB and create Nylas draft with first recipient
            nylas_draft_id = None
            if to_emails:
                success, nylas_result = nylas_client.create_draft(
                    to_email=to_emails[0],
                    subject=subject,
                    body=body
                )
                if success:
                    nylas_draft_id = nylas_result.get("draft_id")

            # Store in our database
            async with get_db_async() as db:
                # Get or create thread
                # The thread_id parameter can be either:
                # 1. A Nylas thread ID (string like "19986dcf6893c48f") - most common
                # 2. An internal thread_id (integer) - less common but should be supported
                internal_thread_id = None
                if thread_id:
                    # Try to convert to integer first (in case it's an internal thread_id)
                    try:
                        internal_thread_id = int(thread_id)
                        # Verify this internal thread_id exists
                        thread_check = await db.fetch_one(
                            "SELECT thread_id FROM email_threads WHERE thread_id = $1",
                            internal_thread_id
                        )
                        if not thread_check:
                            internal_thread_id = None
                    except (ValueError, TypeError):
                        # It's not an integer, so it must be a Nylas thread ID
                        thread = await db.fetch_one(
                            "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                            thread_id
                        )
                        if thread:
                            internal_thread_id = thread["thread_id"]
                        else:
                            logger.warning(f"Thread with nylas_thread_id {thread_id} not found when creating draft")

                # Get sender details from grant_id
                sender_email = None
                sender_name = None

                # Try admin sending account first
                admin_account = await db.fetch_one(
                    "SELECT email_address, sending_name FROM admin_sending_accounts WHERE nylas_grant_id = $1",
                    grant_id
                )

                if admin_account:
                    sender_email = admin_account["email_address"]
                    sender_name = admin_account["sending_name"]
                else:
                    # Try campaign email account (for client inbox)
                    campaign_account = await db.fetch_one(
                        "SELECT email_address, display_name FROM campaign_email_accounts WHERE nylas_grant_id = $1",
                        grant_id
                    )
                    if campaign_account:
                        sender_email = campaign_account["email_address"]
                        sender_name = campaign_account["display_name"]
                    else:
                        # Fallback: get from people table using created_by
                        person = await db.fetch_one(
                            "SELECT email, full_name FROM people WHERE person_id = $1",
                            created_by
                        )
                        if person:
                            sender_email = person["email"]
                            sender_name = person["full_name"]

                # Generate snippet from body (first 150 chars, strip HTML tags)
                snippet = re.sub(r'<[^>]+>', '', body)[:150] if body else ""

                # Determine message status
                status = 'scheduled' if scheduled_send_at else 'draft'

                # Insert draft into email_messages
                draft = await db.fetch_one("""
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, recipient_emails, cc_emails, bcc_emails,
                        subject, body_html, body_text, folder, message_status,
                        scheduled_send_at, created_by, last_edited_at, grant_id,
                        direction, is_reply, sender_email, sender_name, snippet, created_at
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, 'drafts', $9, $10, $11, NOW(), $12,
                        'outbound', $13, $14, $15, $16, NOW()
                    )
                    RETURNING message_id, nylas_message_id, subject, recipient_emails,
                              message_status, scheduled_send_at, sender_email, sender_name, created_at
                """,
                    nylas_draft_id, internal_thread_id, to_emails, cc_emails or [],
                    bcc_emails or [], subject, body, body, status, scheduled_send_at,
                    created_by, grant_id, reply_to_message_id is not None,
                    sender_email, sender_name, snippet
                )

                logger.info(
                    f"Draft created: draft_id={draft['message_id']}, "
                    f"status={status}, created_by={created_by}"
                )

                return dict(draft)

        except Exception as e:
            logger.error(f"Error creating draft: {e}")
            raise

    @staticmethod
    async def update_draft(
        draft_id: int,
        to_emails: Optional[List[str]] = None,
        cc_emails: Optional[List[str]] = None,
        bcc_emails: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        scheduled_send_at: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Update an existing draft.

        Args:
            draft_id: Internal message_id of the draft
            to_emails: Updated recipient list
            cc_emails: Updated CC list
            bcc_emails: Updated BCC list
            subject: Updated subject
            body: Updated body
            scheduled_send_at: Updated scheduled send time

        Returns:
            Updated draft details
        """
        try:
            async with get_db_async() as db:
                # Get existing draft (include failed for editing)
                draft = await db.fetch_one("""
                    SELECT message_id, nylas_message_id, grant_id, message_status
                    FROM email_messages
                    WHERE message_id = $1 AND message_status IN ('draft', 'scheduled', 'failed')
                """, draft_id)

                if not draft:
                    raise ValueError(f"Draft {draft_id} not found or already sent")

                # Build update query dynamically
                updates = []
                params = []
                param_count = 1

                # Only update recipients if a non-empty list is provided
                # This prevents accidentally clearing recipients when only updating other fields
                if to_emails is not None and to_emails:
                    updates.append(f"recipient_emails = ${param_count}")
                    params.append(to_emails)
                    param_count += 1

                if cc_emails is not None and cc_emails:
                    updates.append(f"cc_emails = ${param_count}")
                    params.append(cc_emails)
                    param_count += 1

                if bcc_emails is not None and bcc_emails:
                    updates.append(f"bcc_emails = ${param_count}")
                    params.append(bcc_emails)
                    param_count += 1

                if subject is not None:
                    updates.append(f"subject = ${param_count}")
                    params.append(subject)
                    param_count += 1

                if body is not None:
                    updates.append(f"body_html = ${param_count}, body_text = ${param_count}")
                    params.append(body)
                    param_count += 1
                    # Also update snippet when body changes
                    snippet = re.sub(r'<[^>]+>', '', body)[:150] if body else ""
                    updates.append(f"snippet = ${param_count}")
                    params.append(snippet)
                    param_count += 1

                if scheduled_send_at is not None:
                    updates.append(f"scheduled_send_at = ${param_count}")
                    params.append(scheduled_send_at)
                    param_count += 1
                    # Update status to scheduled if a time is set
                    updates.append(f"message_status = ${param_count}")
                    params.append('scheduled')
                    param_count += 1

                # Always update last_edited_at
                updates.append("last_edited_at = NOW()")
                params.append(draft_id)

                if not updates:
                    return dict(draft)

                query = f"""
                    UPDATE email_messages
                    SET {', '.join(updates)}
                    WHERE message_id = ${param_count}
                    RETURNING message_id, subject, recipient_emails, message_status,
                              scheduled_send_at, last_edited_at
                """

                updated = await db.fetch_one(query, *params)

                # TODO: Update draft in Nylas as well for sync
                # This would require Nylas draft update API call

                logger.info(f"Draft {draft_id} updated successfully")
                return dict(updated)

        except Exception as e:
            logger.error(f"Error updating draft {draft_id}: {e}")
            raise

    @staticmethod
    async def delete_draft(draft_id: int, grant_id: str) -> bool:
        """
        Delete a draft.

        Args:
            draft_id: Internal message_id of the draft
            grant_id: Nylas grant ID to delete from Nylas

        Returns:
            True if deleted successfully
        """
        try:
            async with get_db_async() as db:
                # Get draft details
                draft = await db.fetch_one("""
                    SELECT nylas_message_id, message_status
                    FROM email_messages
                    WHERE message_id = $1 AND message_status IN ('draft', 'scheduled')
                """, draft_id)

                if not draft:
                    raise ValueError(f"Draft {draft_id} not found or already sent")

                # Delete from Nylas if it has a Nylas ID
                if draft["nylas_message_id"]:
                    try:
                        nylas_client = NylasAPIClient(grant_id=grant_id)
                        # Use Nylas SDK to delete draft
                        nylas_client.client.drafts.destroy(grant_id, draft["nylas_message_id"])
                        logger.info(f"Deleted draft from Nylas: {draft['nylas_message_id']}")
                    except Exception as e:
                        logger.warning(f"Failed to delete draft from Nylas: {e}")

                # Delete from database
                await db.execute(
                    "DELETE FROM email_messages WHERE message_id = $1",
                    draft_id
                )

                logger.info(f"Draft {draft_id} deleted successfully")
                return True

        except Exception as e:
            logger.error(f"Error deleting draft {draft_id}: {e}")
            raise

    @staticmethod
    async def get_draft(draft_id: int) -> Optional[Dict[str, Any]]:
        """Get a single draft by ID (includes failed drafts for retry)"""
        try:
            async with get_db_async() as db:
                draft = await db.fetch_one("""
                    SELECT
                        message_id, nylas_message_id, thread_id, recipient_emails,
                        cc_emails, bcc_emails, subject, body_html, body_text,
                        message_status, scheduled_send_at, created_by,
                        last_edited_at, created_at, grant_id, sender_email, sender_name, snippet
                    FROM email_messages
                    WHERE message_id = $1 AND message_status IN ('draft', 'scheduled', 'failed')
                """, draft_id)

                return dict(draft) if draft else None

        except Exception as e:
            logger.error(f"Error getting draft {draft_id}: {e}")
            raise

    @staticmethod
    async def list_drafts(
        grant_id: str,
        created_by: Optional[int] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        List all drafts for an account.

        Args:
            grant_id: Nylas grant ID to filter by
            created_by: Optional person_id to filter by creator
            limit: Maximum number of drafts to return
            offset: Pagination offset

        Returns:
            List of draft dictionaries
        """
        try:
            async with get_db_async() as db:
                query = """
                    SELECT
                        message_id, nylas_message_id, thread_id, recipient_emails,
                        cc_emails, subject, body_html, snippet, message_status,
                        scheduled_send_at, created_by, last_edited_at, created_at,
                        sender_email, sender_name
                    FROM email_messages
                    WHERE grant_id = $1
                      AND message_status IN ('draft', 'scheduled')
                """
                params = [grant_id]

                if created_by:
                    query += f" AND created_by = ${len(params) + 1}"
                    params.append(created_by)

                query += f" ORDER BY last_edited_at DESC NULLS LAST, created_at DESC LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}"
                params.extend([limit, offset])

                drafts = await db.fetch_all(query, *params)
                return [dict(draft) for draft in drafts]

        except Exception as e:
            logger.error(f"Error listing drafts: {e}")
            raise

    @staticmethod
    async def send_draft(draft_id: int) -> Dict[str, Any]:
        """
        Send a draft immediately. Can also retry failed drafts.

        Args:
            draft_id: Internal message_id of the draft

        Returns:
            Sent message details
        """
        try:
            async with get_db_async() as db:
                # Get draft details (include 'failed' status for retry)
                draft = await db.fetch_one("""
                    SELECT
                        em.message_id, em.nylas_message_id, em.grant_id, em.recipient_emails,
                        em.cc_emails, em.bcc_emails, em.subject, em.body_html, em.thread_id,
                        em.sender_email, em.sender_name, em.is_reply,
                        et.nylas_thread_id,
                        -- Get the latest message in the thread to use as reply_to_message_id
                        (SELECT nylas_message_id FROM email_messages
                         WHERE thread_id = em.thread_id
                         AND nylas_message_id IS NOT NULL
                         AND message_status = 'sent'
                         ORDER BY message_date DESC
                         LIMIT 1) as reply_to_message_id
                    FROM email_messages em
                    LEFT JOIN email_threads et ON em.thread_id = et.thread_id
                    WHERE em.message_id = $1 AND em.message_status IN ('draft', 'scheduled', 'failed')
                """, draft_id)

                if not draft:
                    raise ValueError(f"Draft {draft_id} not found or already sent")

                # Validate that draft has recipients
                if not draft["recipient_emails"] or len(draft["recipient_emails"]) == 0:
                    raise ValueError(
                        f"Cannot send draft {draft_id}: no recipients specified. "
                        "Please add at least one recipient email address before sending."
                    )

                # Get sender details if not already set (for old drafts)
                sender_email = draft["sender_email"]
                sender_name = draft["sender_name"]

                if not sender_email:
                    # Try admin sending account first
                    admin_account = await db.fetch_one(
                        "SELECT email_address, sending_name FROM admin_sending_accounts WHERE nylas_grant_id = $1",
                        draft["grant_id"]
                    )
                    if admin_account:
                        sender_email = admin_account["email_address"]
                        sender_name = admin_account["sending_name"]
                    else:
                        # Try campaign email account (for client inbox)
                        campaign_account = await db.fetch_one(
                            "SELECT email_address, display_name FROM campaign_email_accounts WHERE nylas_grant_id = $1",
                            draft["grant_id"]
                        )
                        if campaign_account:
                            sender_email = campaign_account["email_address"]
                            sender_name = campaign_account["display_name"]

                # Send via Nylas
                nylas_client = NylasAPIClient(grant_id=draft["grant_id"])

                # For proper email threading in Gmail/Outlook, we need both:
                # 1. thread_id - tells Nylas which conversation this belongs to
                # 2. reply_to_message_id - adds proper In-Reply-To and References headers
                result = nylas_client.send_email(
                    to_emails=draft["recipient_emails"],
                    cc_emails=draft["cc_emails"] if draft["cc_emails"] else None,
                    bcc_emails=draft["bcc_emails"] if draft["bcc_emails"] else None,
                    subject=draft["subject"],
                    body=draft["body_html"],
                    thread_id=draft["nylas_thread_id"] if draft["nylas_thread_id"] else None,
                    reply_to_message_id=draft["reply_to_message_id"] if draft.get("reply_to_message_id") else None
                )

                # If draft was sent without a thread_id but Nylas created/returned one,
                # we should link the message to the proper thread
                returned_thread_id = result.get("thread_id")
                if returned_thread_id and not draft["thread_id"]:
                    # Find or create the thread record for this nylas_thread_id
                    thread_record = await db.fetch_one(
                        "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                        returned_thread_id
                    )

                    if thread_record:
                        # Update the message to link it to the thread
                        await db.execute(
                            "UPDATE email_messages SET thread_id = $1 WHERE message_id = $2",
                            thread_record["thread_id"],
                            draft_id
                        )
                        logger.info(f"Linked draft {draft_id} to existing thread {thread_record['thread_id']}")

                # Update draft to sent status with sender info
                sent_message = await db.fetch_one("""
                    UPDATE email_messages
                    SET
                        message_status = 'sent',
                        folder = 'sent',
                        nylas_message_id = $1,
                        message_date = NOW(),
                        scheduled_send_at = NULL,
                        sender_email = $3,
                        sender_name = $4
                    WHERE message_id = $2
                    RETURNING message_id, nylas_message_id, message_status, message_date, sender_email, sender_name
                """, result.get("id"), draft_id, sender_email, sender_name)

                logger.info(f"Draft {draft_id} sent successfully as message {result.get('id')}")
                return dict(sent_message)

        except Exception as e:
            logger.error(f"Error sending draft {draft_id}: {e}")
            # Mark as failed
            async with get_db_async() as db:
                await db.execute("""
                    UPDATE email_messages
                    SET message_status = 'failed'
                    WHERE message_id = $1
                """, draft_id)
            raise
