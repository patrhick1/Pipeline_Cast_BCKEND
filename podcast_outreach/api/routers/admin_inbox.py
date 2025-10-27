# podcast_outreach/api/routers/admin_inbox.py

"""
Admin inbox router for managing email conversations from shared admin accounts.
This provides a unified inbox experience for administrators to view and reply
to emails sent from the admin_sending_accounts without leaving the platform.
"""

import logging
from typing import List, Optional, Dict, Any
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel

from podcast_outreach.api.dependencies import get_admin_user, get_staff_user
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.integrations.nylas import NylasAPIClient
from podcast_outreach.services.email.draft_manager import DraftManager
from podcast_outreach.services.inbox.booking_reply_assistant import booking_reply_assistant
from podcast_outreach.api.schemas.inbox_schemas import (
    ReplyMessageRequest,
    SendEmailRequest,
    SendEmailResponse,
    ThreadsResponse,
    ThreadDetailsResponse,
    InboxMessage,
    EmailThread
)

logger = logging.getLogger(__name__)

# Create router with admin/staff access
router = APIRouter(
    prefix="/api/admin/inbox",
    tags=["Admin Inbox"]
)


# --- Request Schemas ---

class UpdateThreadFolderRequest(BaseModel):
    folder: str  # inbox, archive, trash, sent, etc.


class CreateDraftRequest(BaseModel):
    to: List[str]
    subject: str
    body: str
    cc: Optional[List[str]] = None
    bcc: Optional[List[str]] = None
    thread_id: Optional[str] = None
    reply_to_message_id: Optional[str] = None
    scheduled_send_at: Optional[datetime] = None


class UpdateDraftRequest(BaseModel):
    to: Optional[List[str]] = None
    cc: Optional[List[str]] = None
    bcc: Optional[List[str]] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    scheduled_send_at: Optional[datetime] = None


# --- Helper Functions ---

async def get_grant_id_for_account(account_id: int) -> str:
    """
    Helper function to get grant_id for a given admin account ID.

    Args:
        account_id: The ID of the admin sending account

    Returns:
        The Nylas grant_id for the account

    Raises:
        HTTPException: If account not found or grant_id missing
    """
    admin_account = await admin_account_queries.get_admin_sending_account_by_id(account_id)
    if not admin_account:
        raise HTTPException(
            status_code=404,
            detail=f"Admin sending account with ID {account_id} not found."
        )

    grant_id = admin_account.get("nylas_grant_id")
    if not grant_id:
        raise HTTPException(
            status_code=404,
            detail=f"Nylas grant_id not found for admin account {account_id}."
        )

    return grant_id


@router.get("/threads", summary="Get Threads for a Shared Admin Account")
async def get_admin_inbox_threads(
    account_id: int = Query(..., description="The ID of the admin sending account."),
    folder: Optional[str] = Query("inbox", description="Email folder to fetch from"),
    unread_only: bool = Query(False, description="Filter to unread messages only"),
    classification: Optional[str] = Query(None, description="Filter by AI classification (Accepted, Conditional, Rejection types, etc.)"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Page size"),
    current_user: dict = Depends(get_staff_user)  # Allow both admin and staff
):
    """
    Fetches email threads for a specific shared admin account.
    This is the admin equivalent of the client-facing /inbox/threads endpoint.

    Returns:
        Paginated list of email threads for the specified admin account
    """
    try:
        # Get the grant_id for this admin account
        grant_id = await get_grant_id_for_account(account_id)
        offset = (page - 1) * size

        async with get_db_async() as db:
            # IMPROVED LOGIC: Show all threads where the admin account is involved
            # This includes threads where:
            # 1. Admin sent a message (has grant_id)
            # 2. Admin received a reply (might not have grant_id but is in the same thread)

            # First, get all thread IDs where this grant_id has sent messages
            thread_ids_query = """
                SELECT DISTINCT et.thread_id
                FROM email_threads et
                INNER JOIN email_messages em ON em.thread_id = et.thread_id
                WHERE em.grant_id = $1
            """
            thread_ids_result = await db.fetch_all(thread_ids_query, grant_id)
            thread_ids = [row["thread_id"] for row in thread_ids_result] if thread_ids_result else []

            if not thread_ids:
                # No threads found for this grant_id
                return {
                    "threads": [],
                    "total": 0,
                    "page": page,
                    "size": size,
                    "pages": 0
                }

            # Now build query for threads with optional folder filtering
            base_conditions = ["et.thread_id = ANY($1::int[])"]
            params = [thread_ids]

            # For folder filtering, check if thread has ANY messages in the requested folder
            folder_join = ""
            if folder and folder != "all":
                # Show thread if it contains any non-draft messages in the requested folder
                # This matches Gmail/email client behavior where threads appear in multiple folders
                base_conditions.append(f"""
                    EXISTS (
                        SELECT 1
                        FROM email_messages em_folder
                        WHERE em_folder.thread_id = et.thread_id
                          AND em_folder.folder = ${len(params) + 1}
                          AND em_folder.message_status NOT IN ('draft', 'scheduled', 'failed')
                    )
                """)
                params.append(folder)

            # Add classification filter (AI-based content classification)
            if classification:
                base_conditions.append(f"et.classification = ${len(params) + 1}")
                params.append(classification)

            # Query to get threads with their latest message info
            thread_query = f"""
                WITH thread_details AS (
                    SELECT
                        et.thread_id,
                        et.nylas_thread_id,
                        et.subject,
                        (SELECT COUNT(*) FROM email_messages WHERE thread_id = et.thread_id) as message_count,
                        et.last_message_at,
                        et.participant_emails,
                        et.campaign_id,  -- Add campaign_id to identify which campaign this thread belongs to
                        -- Get media_id, fallback to pitch's media_id if null
                        COALESCE(et.media_id, (SELECT media_id FROM pitches WHERE pitch_id = et.pitch_id)) as media_id,
                        -- Get media information using the resolved media_id
                        (SELECT name FROM media WHERE media_id = COALESCE(et.media_id, (SELECT media_id FROM pitches WHERE pitch_id = et.pitch_id))) as media_name,
                        -- Get latest NON-DRAFT message details
                        (SELECT snippet FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as snippet,
                        (SELECT sender_name FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as from_name,
                        (SELECT sender_email FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as from_email,
                        (SELECT recipient_emails FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as recipient_emails,
                        (SELECT unread FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as unread,
                        (SELECT starred FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as starred,
                        (SELECT folder FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as folder,
                        (SELECT direction FROM email_messages WHERE thread_id = et.thread_id AND message_status NOT IN ('draft', 'scheduled', 'failed') ORDER BY message_date DESC LIMIT 1) as direction,
                        -- Check if there are any unread messages in the thread
                        EXISTS (SELECT 1 FROM email_messages WHERE thread_id = et.thread_id AND unread = true) as has_unread,
                        -- AI-generated classification (null if not yet classified)
                        et.classification
                    FROM email_threads et
                    {folder_join}
                    WHERE {" AND ".join(base_conditions)}
                )
                SELECT * FROM thread_details
                {"WHERE has_unread = true" if unread_only else ""}
                ORDER BY last_message_at DESC
                LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
            """

            threads = await db.fetch_all(thread_query, *params, size, offset)

            # Get total count for pagination
            count_query = """
                SELECT COUNT(*)
                FROM email_threads et
                WHERE et.thread_id = ANY($1::int[])
            """
            total = await db.fetch_val(count_query, thread_ids)

        # Format the response
        thread_list = []
        for thread in threads:
            thread_list.append({
                "thread_id": thread["nylas_thread_id"],
                "subject": thread["subject"],
                "snippet": thread["snippet"],
                "from_name": thread["from_name"],
                "from_email": thread["from_email"],
                "date": thread["last_message_at"],
                "unread": thread["unread"],
                "starred": thread["starred"],
                "folder": thread["folder"],
                "message_count": thread["message_count"],
                "campaign_id": str(thread["campaign_id"]) if thread["campaign_id"] else None,
                "media_id": thread["media_id"],
                "media_name": thread["media_name"],
                "classification": thread["classification"]
            })

        return {
            "threads": thread_list,
            "total": total or 0,
            "page": page,
            "size": size,
            "pages": ((total or 0) + size - 1) // size if total else 0
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching admin inbox threads: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/threads/{thread_id}", summary="Get Full Thread Details for Admin")
async def get_admin_thread_details(
    thread_id: str,
    current_user: dict = Depends(get_staff_user)
):
    """
    Fetches the full content and messages of a specific email thread.
    The logic is similar to the client-facing endpoint but for admin access.
    Automatically marks all messages in the thread as read.

    Args:
        thread_id: The Nylas thread ID

    Returns:
        Thread details with all messages in the conversation
    """
    try:
        async with get_db_async() as db:
            # Get thread details
            thread_details_query = """
                SELECT
                    et.thread_id as internal_thread_id,
                    et.nylas_thread_id,
                    et.subject,
                    (SELECT COUNT(*) FROM email_messages WHERE thread_id = et.thread_id) as message_count,
                    et.participant_emails as participants,
                    et.pitch_id,
                    et.placement_id,
                    et.campaign_id,
                    -- Get media_id, fallback to pitch's media_id if null
                    COALESCE(et.media_id, p.media_id) as media_id,
                    et.first_reply_at,
                    et.last_reply_at,
                    -- Get media information using resolved media_id
                    m.name as media_name,
                    m.image_url as media_image_url,
                    m.website as media_website
                FROM email_threads et
                LEFT JOIN pitches p ON et.pitch_id = p.pitch_id
                LEFT JOIN media m ON COALESCE(et.media_id, p.media_id) = m.media_id
                WHERE et.nylas_thread_id = $1
            """
            thread = await db.fetch_one(thread_details_query, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Mark all messages in this thread as read (auto-mark on open)
            await db.execute("""
                UPDATE email_messages
                SET unread = false
                WHERE thread_id = $1 AND unread = true
            """, thread["internal_thread_id"])

            # Get all messages in the thread
            messages_query = """
                SELECT
                    em.message_id as internal_message_id,
                    em.nylas_message_id,
                    em.message_status,
                    em.sender_email,
                    em.sender_name,
                    em.recipient_emails,
                    em.cc_emails,
                    em.bcc_emails,
                    em.subject,
                    em.body_text,
                    em.body_html,
                    em.snippet,
                    em.message_date,
                    em.direction,
                    em.is_reply,
                    em.unread,
                    em.starred,
                    em.folder,
                    em.grant_id,
                    em.scheduled_send_at,
                    em.created_at,
                    em.last_edited_at
                FROM email_messages em
                WHERE em.thread_id = $1
                ORDER BY em.message_date ASC NULLS LAST, em.created_at ASC
            """
            messages = await db.fetch_all(messages_query, thread["internal_thread_id"])

            # Check which admin account this thread belongs to
            grant_ids = set(m["grant_id"] for m in messages if m["grant_id"])
            admin_account = None
            if grant_ids:
                # Get the admin account info for the first grant_id found
                first_grant = list(grant_ids)[0]
                account_query = """
                    SELECT id, email_address, sending_name
                    FROM admin_sending_accounts
                    WHERE nylas_grant_id = $1
                """
                admin_account = await db.fetch_one(account_query, first_grant)

        # Format messages
        formatted_messages = []
        for msg in messages:
            formatted_messages.append({
                "message_id": msg["internal_message_id"],  # Always use internal ID
                "nylas_message_id": msg["nylas_message_id"],
                "message_status": msg["message_status"],
                "from_email": msg["sender_email"],
                "from_name": msg["sender_name"],
                "to_emails": msg["recipient_emails"],
                "cc_emails": msg["cc_emails"],
                "bcc_emails": msg["bcc_emails"],
                "subject": msg["subject"],
                "body_plain": msg["body_text"],
                "body_html": msg["body_html"],
                "snippet": msg["snippet"],
                "date": msg["message_date"],
                "direction": msg["direction"],
                "is_reply": msg["is_reply"],
                "unread": msg["unread"],
                "starred": msg["starred"],
                "folder": msg["folder"],
                "scheduled_send_at": msg["scheduled_send_at"],
                "created_at": msg["created_at"],
                "last_edited_at": msg["last_edited_at"]
            })

        return {
            "thread": {
                "thread_id": thread["nylas_thread_id"],
                "subject": thread["subject"],
                "participants": thread["participants"],
                "message_count": thread["message_count"],
                "pitch_id": thread["pitch_id"],
                "placement_id": thread["placement_id"],
                "campaign_id": str(thread["campaign_id"]) if thread["campaign_id"] else None,
                "media_id": thread["media_id"],
                "media_name": thread["media_name"],
                "media_image_url": thread["media_image_url"],
                "media_website": thread["media_website"],
                "first_reply_at": thread["first_reply_at"],
                "last_reply_at": thread["last_reply_at"]
            },
            "messages": formatted_messages,
            "admin_account": dict(admin_account) if admin_account else None
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching admin thread details: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reply", response_model=SendEmailResponse, summary="Reply to a Thread as Admin")
async def admin_reply_to_thread(
    request: ReplyMessageRequest,
    thread_id: str = Query(..., description="Thread ID to reply to"),
    message_id: Optional[str] = Query(None, description="Specific message ID to reply to"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Sends a reply to a specific thread using the correct shared admin account.

    Args:
        request: Reply message details
        thread_id: The thread to reply to
        message_id: Optional specific message to reply to

    Returns:
        Details of the sent message
    """
    try:
        async with get_db_async() as db:
            # Find the grant_id from any message in the thread
            message_query = """
                SELECT DISTINCT em.grant_id, em.sender_email,
                       asa.sending_name, asa.email_address
                FROM email_messages em
                JOIN email_threads et ON em.thread_id = et.thread_id
                LEFT JOIN admin_sending_accounts asa ON asa.nylas_grant_id = em.grant_id
                WHERE et.nylas_thread_id = $1
                AND em.grant_id IS NOT NULL
                LIMIT 1
            """
            admin_info = await db.fetch_one(message_query, thread_id)

            if not admin_info or not admin_info["grant_id"]:
                raise HTTPException(
                    status_code=404,
                    detail="Could not find a valid grant_id for this thread."
                )

            grant_id = admin_info["grant_id"]
            from_email = admin_info["email_address"] or admin_info["sender_email"]

            # Get the original message details for proper reply
            if message_id:
                original_msg_query = """
                    SELECT nylas_message_id, sender_email, recipient_emails, cc_emails, em.subject
                    FROM email_messages em
                    WHERE nylas_message_id = $1
                """
                original_msg = await db.fetch_one(original_msg_query, message_id)
                reply_to_msg_id = message_id
            else:
                # Get the latest message in the thread
                original_msg_query = """
                    SELECT em.nylas_message_id, em.sender_email, em.recipient_emails, em.cc_emails, em.subject
                    FROM email_messages em
                    JOIN email_threads et ON em.thread_id = et.thread_id
                    WHERE et.nylas_thread_id = $1
                    ORDER BY em.message_date DESC
                    LIMIT 1
                """
                original_msg = await db.fetch_one(original_msg_query, thread_id)
                reply_to_msg_id = original_msg["nylas_message_id"] if original_msg else None

        # Prepare recipients for the reply
        to_emails = request.to if request.to else [original_msg["sender_email"]]
        cc_emails = request.cc if request.cc else []

        # If reply_all, include original recipients
        if request.reply_all and original_msg:
            # Add original recipients to CC, excluding our own email
            original_recipients = original_msg["recipient_emails"] or []
            original_cc = original_msg["cc_emails"] or []

            for email in original_recipients + original_cc:
                if email != from_email and email not in cc_emails and email not in to_emails:
                    cc_emails.append(email)

        # Use the subject from the original message if not provided
        subject = request.subject if request.subject else original_msg.get("subject", "Re: ")
        if not subject.startswith("Re:"):
            subject = f"Re: {subject}"

        # Send the reply using Nylas
        client = NylasAPIClient(grant_id=grant_id)

        # Use the v3 send method with thread context
        result = client.send_email(
            to_emails=to_emails,
            cc_emails=cc_emails if cc_emails else None,
            bcc_emails=request.bcc if request.bcc else None,
            subject=subject,
            body=request.body,
            thread_id=thread_id,
            reply_to_message_id=reply_to_msg_id  # Use the message ID we extracted
        )

        logger.info(
            f"Admin {current_user.get('email')} sent reply to thread {thread_id} "
            f"using grant {grant_id}"
        )

        # Store the sent message in the database
        if result.get("id"):
            async with get_db_async() as db:
                # First, get the internal thread_id
                thread_lookup = await db.fetch_one(
                    "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                    thread_id
                )

                if not thread_lookup:
                    logger.error(f"Thread {thread_id} not found in database when trying to store admin reply")
                    raise HTTPException(
                        status_code=404,
                        detail=f"Thread {thread_id} not found in database"
                    )

                internal_thread_id = thread_lookup["thread_id"]

                # Store as an outbound message with proper error handling
                store_message_query = """
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, sender_email, sender_name,
                        recipient_emails, cc_emails, subject, body_html, body_text,
                        message_date, direction, is_reply, grant_id, folder, message_status
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, NOW(), 'outbound', true, $10, 'sent', 'sent')
                    ON CONFLICT (nylas_message_id) DO UPDATE
                    SET body_html = EXCLUDED.body_html,
                        body_text = EXCLUDED.body_text,
                        grant_id = EXCLUDED.grant_id
                    RETURNING message_id
                """

                try:
                    msg_id = await db.fetch_val(
                        store_message_query,
                        result["id"],
                        internal_thread_id,
                        from_email,
                        admin_info["sending_name"],
                        to_emails,
                        cc_emails if cc_emails else [],
                        subject,
                        request.body,
                        request.body,  # Store plain text version too
                        grant_id
                    )
                    logger.info(f"Stored admin reply message {msg_id} in database for thread {thread_id}")

                    # Clean up any pending drafts for this thread to prevent duplicate sends
                    # This fixes the issue where a user types a reply (which auto-saves as draft),
                    # clicks Send (which uses /reply endpoint), but the draft remains visible,
                    # leading them to think the send failed and sending the draft again
                    cleanup_query = """
                        DELETE FROM email_messages
                        WHERE thread_id = $1
                          AND message_status IN ('draft', 'scheduled')
                          AND direction = 'outbound'
                          AND grant_id = $2
                          AND created_at < NOW()
                        RETURNING message_id
                    """
                    deleted_drafts = await db.fetch_all(cleanup_query, internal_thread_id, grant_id)
                    if deleted_drafts:
                        draft_ids = [str(d["message_id"]) for d in deleted_drafts]
                        logger.info(f"Deleted {len(deleted_drafts)} pending draft(s) {draft_ids} after sending reply to thread {thread_id}")

                except Exception as store_error:
                    logger.error(f"Failed to store admin reply in database: {store_error}")
                    # Don't fail the whole request, message was sent successfully
                    logger.warning("Message was sent via Nylas but storage in database failed")

        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": result.get("thread_id", thread_id)
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error sending admin reply to thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/send", response_model=SendEmailResponse, summary="Send New Email from Admin Account")
async def send_admin_email(
    request: SendEmailRequest,
    account_id: int = Query(..., description="The ID of the admin sending account to use"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Send a new email (not a reply) from a specific admin sending account.

    This allows admins to compose and send brand new emails using the shared accounts,
    useful for initial outreach or starting new conversations.

    Args:
        request: Email details including recipients, subject, and body
        account_id: The admin sending account to use

    Returns:
        Details of the sent message including message_id and thread_id
    """
    try:
        # Get the admin account details
        admin_account = await admin_account_queries.get_admin_sending_account_by_id(account_id)
        if not admin_account:
            raise HTTPException(
                status_code=404,
                detail=f"Admin sending account with ID {account_id} not found."
            )

        if not admin_account.get("is_active"):
            raise HTTPException(
                status_code=400,
                detail=f"Admin sending account {account_id} is not active."
            )

        grant_id = admin_account.get("nylas_grant_id")
        if not grant_id:
            raise HTTPException(
                status_code=400,
                detail=f"Admin sending account {account_id} does not have a valid Nylas grant."
            )

        # Check daily send limit
        sends_today = admin_account.get("sends_today", 0)
        daily_limit = admin_account.get("daily_send_limit", 25)

        if sends_today >= daily_limit:
            raise HTTPException(
                status_code=429,
                detail=f"Admin account has reached daily send limit of {daily_limit} emails."
            )

        # Send the email using Nylas
        client = NylasAPIClient(grant_id=grant_id)

        result = client.send_email(
            to_emails=request.to,
            cc_emails=request.cc if request.cc else None,
            bcc_emails=request.bcc if request.bcc else None,
            subject=request.subject,
            body=request.body,
            track_opens=False,  # Disabled for better deliverability
            track_links=True  # Keep link tracking for engagement metrics
        )

        logger.info(
            f"Admin {current_user.get('email')} sent new email using account {account_id} "
            f"to {request.to} with subject: {request.subject[:50]}..."
        )

        # Update send count for the admin account
        await admin_account_queries.increment_send_count(account_id)

        # --- START: IMPROVED DATABASE LOGIC ---
        # More robust database handling based on client implementation pattern
        if result.get("id"):
            async with get_db_async() as db:
                nylas_thread_id = result.get("thread_id")
                internal_thread_id = None

                if nylas_thread_id:
                    # 1. Check if the thread already exists in our database
                    thread_record = await db.fetch_one(
                        "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                        nylas_thread_id
                    )

                    if thread_record:
                        # 2a. If thread exists, update it
                        internal_thread_id = thread_record["thread_id"]
                        await db.execute(
                            """
                            UPDATE email_threads
                            SET message_count = message_count + 1,
                                last_message_at = NOW(),
                                updated_at = NOW()
                            WHERE thread_id = $1
                            """,
                            internal_thread_id
                        )
                        logger.info(f"Updated existing thread {internal_thread_id} for nylas_thread_id {nylas_thread_id}")
                    else:
                        # 2b. If thread does not exist, create it
                        # Include sender email in participants
                        all_participants = request.to + (request.cc or []) + [admin_account["email_address"]]

                        insert_result = await db.fetch_one(
                            """
                            INSERT INTO email_threads (
                                nylas_thread_id, subject, participant_emails,
                                message_count, last_message_at, thread_status, created_at, updated_at
                            ) VALUES ($1, $2, $3, 1, NOW(), 'active', NOW(), NOW())
                            RETURNING thread_id
                            """,
                            nylas_thread_id,
                            request.subject,
                            all_participants
                        )

                        if insert_result:
                            internal_thread_id = insert_result["thread_id"]
                            logger.info(f"Created new thread {internal_thread_id} for nylas_thread_id {nylas_thread_id}")
                        else:
                            # Fallback: re-fetch if insert didn't return (shouldn't happen)
                            new_thread_record = await db.fetch_one(
                                "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                                nylas_thread_id
                            )
                            if new_thread_record:
                                internal_thread_id = new_thread_record["thread_id"]
                else:
                    # No nylas_thread_id - this shouldn't happen but log it
                    logger.warning(f"No thread_id returned from Nylas for message {result.get('id')}")

                if internal_thread_id:
                    # 3. Securely insert the new message, linked to the thread
                    # Direct INSERT with all values, no complex SELECT
                    await db.execute(
                        """
                        INSERT INTO email_messages (
                            nylas_message_id, thread_id, sender_email, sender_name,
                            recipient_emails, cc_emails, bcc_emails, subject,
                            body_html, body_text, snippet, message_date, direction,
                            is_reply, grant_id, folder, unread, starred
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, NOW(), 'outbound', false, $12, 'sent', false, false)
                        ON CONFLICT (nylas_message_id) DO NOTHING
                        """,
                        result["id"],
                        internal_thread_id,
                        admin_account["email_address"],
                        admin_account["sending_name"],
                        request.to,
                        request.cc or [],
                        request.bcc or [],
                        request.subject,
                        request.body,
                        request.body,  # Store as plain text too (could be improved with HTML-to-text conversion)
                        request.body[:200] if request.body else '',  # Snippet
                        grant_id
                    )
                    logger.info(f"Successfully stored sent message {result['id']} in email_messages with thread_id {internal_thread_id}")
                else:
                    logger.error(
                        f"Failed to find or create an internal thread_id for nylas_thread_id {nylas_thread_id}. "
                        f"Message {result['id']} was sent but not stored in database."
                    )
        else:
            logger.warning("No message ID returned from Nylas - email may have been sent but cannot be tracked")
        # --- END: IMPROVED DATABASE LOGIC ---

        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": result.get("thread_id"),
            "from_account": admin_account["email_address"]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error sending admin email: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads/{thread_id}/mark-read", summary="Mark Thread as Read")
async def mark_admin_thread_read(
    thread_id: str,
    current_user: dict = Depends(get_staff_user)
):
    """
    Mark all messages in a thread as read.

    Args:
        thread_id: The Nylas thread ID

    Returns:
        Success status with count of messages updated
    """
    try:
        async with get_db_async() as db:
            # First get the internal thread_id from nylas_thread_id
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Update all messages in the thread to mark as read
            result = await db.execute("""
                UPDATE email_messages
                SET unread = false
                WHERE thread_id = $1 AND unread = true
            """, thread["thread_id"])

            logger.info(f"Admin {current_user.get('email')} marked thread {thread_id} as read")

            return {
                "status": "success",
                "thread_id": thread_id,
                "messages_updated": result
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error marking admin thread as read: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads/{thread_id}/star", summary="Star/Unstar a Thread")
async def toggle_admin_thread_star(
    thread_id: str,
    starred: Optional[bool] = None,
    current_user: dict = Depends(get_staff_user)
):
    """
    Toggle or set star status for a thread.

    Args:
        thread_id: The Nylas thread ID
        starred: Optional boolean to set specific state. If None, toggles current state.

    Returns:
        Success status with new starred state
    """
    try:
        async with get_db_async() as db:
            # First get the internal thread_id from nylas_thread_id
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Get current star status if toggling
            if starred is None:
                current = await db.fetch_one("""
                    SELECT starred FROM email_messages
                    WHERE thread_id = $1
                    ORDER BY message_date DESC LIMIT 1
                """, thread["thread_id"])

                new_starred = not (current["starred"] if current else False)
            else:
                new_starred = starred

            # Update all messages in thread
            await db.execute("""
                UPDATE email_messages
                SET starred = $1
                WHERE thread_id = $2
            """, new_starred, thread["thread_id"])

            logger.info(f"Admin {current_user.get('email')} {'starred' if new_starred else 'unstarred'} thread {thread_id}")

            return {"status": "success", "thread_id": thread_id, "starred": new_starred}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error toggling star status for admin thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/threads/{thread_id}/folder", summary="Update Thread Folder")
async def update_admin_thread_folder(
    thread_id: str,
    request: UpdateThreadFolderRequest,
    current_user: dict = Depends(get_staff_user)
):
    """
    Update the folder for all messages in a thread.

    Args:
        thread_id: The Nylas thread ID
        request: Contains the folder to move the thread to (inbox, archive, trash, sent, etc.)

    Returns:
        Success status with thread_id and folder
    """
    try:
        async with get_db_async() as db:
            # First get the internal thread_id from nylas_thread_id
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Update all messages in thread to the specified folder
            await db.execute("""
                UPDATE email_messages
                SET folder = $1
                WHERE thread_id = $2
            """, request.folder, thread["thread_id"])

            logger.info(f"Admin {current_user.get('email')} moved thread {thread_id} to folder '{request.folder}'")

            return {
                "status": "success",
                "thread_id": thread_id,
                "folder": request.folder
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating folder for admin thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/threads/{thread_id}/classification", summary="Update Thread Classification")
async def update_thread_classification(
    thread_id: str,
    classification: str = Body(..., embed=True, description="New classification value"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Manually update the AI classification for a thread.

    This allows admins to override the AI-generated classification when needed.

    Args:
        thread_id: The Nylas thread ID
        classification: New classification (Accepted, Conditional, No Guests, etc.)
        current_user: Current authenticated admin/staff user

    Returns:
        Success status with thread_id and updated classification

    Example:
        PATCH /api/admin/inbox/threads/abc123/classification
        Body: {"classification": "Accepted"}
    """
    try:
        async with get_db_async() as db:
            # Update classification in email_threads table
            result = await db.execute("""
                UPDATE email_threads
                SET classification = $1,
                    updated_at = NOW()
                WHERE nylas_thread_id = $2
            """, classification, thread_id)

            if result == "UPDATE 0":
                raise HTTPException(status_code=404, detail="Thread not found")

            logger.info(
                f"Admin {current_user.get('email')} manually updated classification "
                f"for thread {thread_id} to '{classification}'"
            )

            # If manually classified as Pay-to-Play, flag the media as paid-to-play
            if classification == "Pay-to-Play":
                media_update_result = await db.execute("""
                    UPDATE media
                    SET is_paid_to_play = TRUE,
                        updated_at = NOW()
                    WHERE media_id = (
                        SELECT media_id
                        FROM email_threads
                        WHERE nylas_thread_id = $1
                        AND media_id IS NOT NULL
                    )
                """, thread_id)

                # Get the media_id for logging
                media_info = await db.fetch_one("""
                    SELECT media_id, m.name as media_name
                    FROM email_threads et
                    LEFT JOIN media m ON et.media_id = m.media_id
                    WHERE et.nylas_thread_id = $1
                """, thread_id)

                if media_info and media_info['media_id']:
                    logger.info(
                        f"Admin {current_user.get('email')} manually marked media {media_info['media_id']} "
                        f"('{media_info['media_name']}') as paid-to-play"
                    )
                else:
                    logger.warning(
                        f"Pay-to-Play classification set by admin but no media_id found for thread {thread_id}"
                    )

            return {
                "status": "success",
                "thread_id": thread_id,
                "classification": classification,
                "updated_by": current_user.get('email')
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating classification for thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads/{thread_id}/archive", summary="Archive Thread")
async def archive_admin_thread(
    thread_id: str,
    current_user: dict = Depends(get_staff_user)
):
    """
    Archive an email thread by moving all messages to the archive folder.

    Args:
        thread_id: The Nylas thread ID

    Returns:
        Success status with thread_id
    """
    try:
        async with get_db_async() as db:
            # First get the internal thread_id from nylas_thread_id
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Update all messages in thread to archived folder
            await db.execute("""
                UPDATE email_messages
                SET folder = 'archive'
                WHERE thread_id = $1
            """, thread["thread_id"])

            logger.info(f"Admin {current_user.get('email')} archived thread {thread_id}")

            return {"status": "success", "thread_id": thread_id, "action": "archived"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error archiving admin thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/threads/{thread_id}", summary="Delete Thread (Move to Trash)")
async def delete_admin_thread(
    thread_id: str,
    current_user: dict = Depends(get_staff_user)
):
    """
    Move an email thread to trash (soft delete).

    Args:
        thread_id: The Nylas thread ID

    Returns:
        Success status with thread_id
    """
    try:
        async with get_db_async() as db:
            # First get the internal thread_id from nylas_thread_id
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Move all messages in thread to trash folder
            await db.execute("""
                UPDATE email_messages
                SET folder = 'trash'
                WHERE thread_id = $1
            """, thread["thread_id"])

            logger.info(f"Admin {current_user.get('email')} deleted thread {thread_id}")

            return {"status": "success", "thread_id": thread_id, "action": "deleted"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting admin thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/accounts", summary="List Available Admin Sending Accounts")
async def list_admin_accounts(
    active_only: bool = Query(False, description="Only show active accounts"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Get list of available admin sending accounts that can be used for viewing emails.

    Returns:
        List of admin accounts with their current usage stats
    """
    try:
        if active_only:
            accounts = await admin_account_queries.get_active_admin_accounts()
        else:
            accounts = await admin_account_queries.get_all_admin_accounts()

        # Format the response
        formatted_accounts = []
        for account in accounts:
            formatted_accounts.append({
                "id": account["id"],
                "email_address": account["email_address"],
                "sending_name": account["sending_name"],
                "is_active": account["is_active"],
                "daily_send_limit": account["daily_send_limit"],
                "sends_today": account["sends_today"],
                "last_used_at": account["last_used_at"],
                "has_grant": bool(account.get("nylas_grant_id"))
            })

        return {
            "accounts": formatted_accounts,
            "total": len(formatted_accounts)
        }

    except Exception as e:
        logger.error(f"Error listing admin accounts: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# --- Draft Management Endpoints ---

@router.post("/drafts", summary="Create Email Draft")
async def create_admin_draft(
    request: CreateDraftRequest,
    account_id: int = Query(..., description="Admin sending account ID to use"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Create a new email draft for later editing or sending.

    Args:
        request: Draft details including recipients, subject, and body
        account_id: The admin sending account to create the draft from

    Returns:
        Created draft details including draft_id
    """
    try:
        # Get admin account and grant_id
        grant_id = await get_grant_id_for_account(account_id)

        # Get admin account email to exclude from recipients
        admin_account = await admin_account_queries.get_admin_sending_account_by_id(account_id)
        admin_email = admin_account.get("email_address")

        # Smart recipient detection for replies
        to_emails = request.to
        if request.thread_id or request.reply_to_message_id:
            # This is a reply - find the OTHER participant (podcast host)
            async with get_db_async() as db:
                # First, try to get recipient from thread participants
                thread_info = await db.fetch_one("""
                    SELECT et.participant_emails, et.pitch_id
                    FROM email_threads et
                    WHERE et.nylas_thread_id = $1
                """, request.thread_id)

                host_email = None

                if thread_info:
                    # Get the participant who is NOT the admin
                    participants = thread_info.get("participant_emails", [])
                    for participant in participants:
                        if participant != admin_email:
                            host_email = participant
                            break

                    # If we still don't have host email, try pitch table
                    if not host_email and thread_info.get("pitch_id"):
                        pitch = await db.fetch_one("""
                            SELECT recipient_email
                            FROM pitches
                            WHERE pitch_id = $1
                        """, thread_info["pitch_id"])
                        if pitch:
                            host_email = pitch["recipient_email"]

                # If we found the host email, use it for auto-correction
                if host_email:
                    # If user provided their own admin email or no email, use host email
                    if not request.to or admin_email in request.to:
                        to_emails = [host_email]
                        logger.info(f"Auto-corrected draft recipient to {host_email}")
                    # If they provided a different email, keep it
                    elif request.to and request.to[0] != admin_email:
                        to_emails = request.to

        # Check for existing draft in this thread to prevent duplicate autosave drafts
        # This fixes the issue where rapid autosaves create multiple drafts (586, 587, 588, 589)
        # instead of updating the same draft
        if request.thread_id:
            async with get_db_async() as db:
                # Get internal thread_id
                thread_lookup = await db.fetch_one(
                    "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                    request.thread_id
                )

                if thread_lookup:
                    # Look for recent draft in this thread by this admin
                    existing_draft = await db.fetch_one("""
                        SELECT message_id
                        FROM email_messages
                        WHERE thread_id = $1
                          AND grant_id = $2
                          AND message_status IN ('draft', 'scheduled')
                          AND direction = 'outbound'
                          AND created_at > NOW() - INTERVAL '5 minutes'
                        ORDER BY created_at DESC
                        LIMIT 1
                    """, thread_lookup["thread_id"], grant_id)

                    if existing_draft:
                        # Update existing draft instead of creating new
                        updated_draft = await DraftManager.update_draft(
                            draft_id=existing_draft["message_id"],
                            to_emails=to_emails if to_emails else None,
                            cc_emails=request.cc if request.cc else None,
                            bcc_emails=request.bcc if request.bcc else None,
                            subject=request.subject if request.subject else None,
                            body=request.body if request.body else None,
                            scheduled_send_at=request.scheduled_send_at if request.scheduled_send_at else None
                        )
                        logger.info(f"Updated existing draft {existing_draft['message_id']} instead of creating new draft for thread {request.thread_id}")
                        return updated_draft

        # If no existing draft found, create new one
        draft = await DraftManager.create_draft(
            grant_id=grant_id,
            to_emails=to_emails,
            subject=request.subject,
            body=request.body,
            created_by=current_user.get("person_id"),
            cc_emails=request.cc,
            bcc_emails=request.bcc,
            thread_id=request.thread_id,
            reply_to_message_id=request.reply_to_message_id,
            scheduled_send_at=request.scheduled_send_at
        )

        logger.info(
            f"Admin {current_user.get('email')} created draft {draft['message_id']} "
            f"using account {account_id}"
        )

        return {
            "status": "success",
            "draft_id": draft["message_id"],
            "message_status": draft["message_status"],
            "scheduled_send_at": draft.get("scheduled_send_at"),
            "created_at": draft["created_at"]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating admin draft: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/drafts", summary="List Email Drafts")
async def list_admin_drafts(
    account_id: int = Query(..., description="Admin sending account ID"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_staff_user)
):
    """
    List all drafts for a specific admin sending account.

    Args:
        account_id: The admin sending account to list drafts for
        limit: Maximum number of drafts to return
        offset: Pagination offset

    Returns:
        List of drafts with details
    """
    try:
        # Get admin account and grant_id
        grant_id = await get_grant_id_for_account(account_id)

        # Get drafts using DraftManager
        drafts = await DraftManager.list_drafts(
            grant_id=grant_id,
            limit=limit,
            offset=offset
        )

        # Format drafts for response
        formatted_drafts = []
        for draft in drafts:
            formatted_drafts.append({
                "draft_id": draft["message_id"],
                "to": draft["recipient_emails"],
                "cc": draft.get("cc_emails"),
                "subject": draft["subject"],
                "snippet": draft.get("snippet") or (draft.get("body_html", "")[:100] if draft.get("body_html") else ""),
                "status": draft["message_status"],
                "scheduled_send_at": draft.get("scheduled_send_at"),
                "last_edited_at": draft.get("last_edited_at"),
                "created_at": draft["created_at"]
            })

        return {
            "drafts": formatted_drafts,
            "total": len(formatted_drafts),
            "limit": limit,
            "offset": offset
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing admin drafts: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/drafts/{draft_id}", summary="Get Draft Details")
async def get_admin_draft(
    draft_id: int,
    current_user: dict = Depends(get_staff_user)
):
    """
    Get full details of a specific draft.

    Args:
        draft_id: The draft message_id to retrieve

    Returns:
        Complete draft details
    """
    try:
        draft = await DraftManager.get_draft(draft_id)

        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found")

        return {
            "draft_id": draft["message_id"],
            "to": draft["recipient_emails"],
            "cc": draft.get("cc_emails"),
            "bcc": draft.get("bcc_emails"),
            "subject": draft["subject"],
            "body": draft.get("body_html"),
            "status": draft["message_status"],
            "scheduled_send_at": draft.get("scheduled_send_at"),
            "thread_id": draft.get("thread_id"),
            "last_edited_at": draft.get("last_edited_at"),
            "created_at": draft["created_at"]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting admin draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/drafts/{draft_id}", summary="Update Draft")
async def update_admin_draft(
    draft_id: int,
    request: UpdateDraftRequest,
    current_user: dict = Depends(get_staff_user)
):
    """
    Update an existing draft.

    Args:
        draft_id: The draft message_id to update
        request: Fields to update

    Returns:
        Updated draft details
    """
    try:
        updated = await DraftManager.update_draft(
            draft_id=draft_id,
            to_emails=request.to,
            cc_emails=request.cc,
            bcc_emails=request.bcc,
            subject=request.subject,
            body=request.body,
            scheduled_send_at=request.scheduled_send_at
        )

        logger.info(f"Admin {current_user.get('email')} updated draft {draft_id}")

        return {
            "status": "success",
            "draft_id": updated["message_id"],
            "message_status": updated["message_status"],
            "scheduled_send_at": updated.get("scheduled_send_at"),
            "last_edited_at": updated["last_edited_at"]
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error updating admin draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/drafts/{draft_id}", summary="Delete Draft")
async def delete_admin_draft(
    draft_id: int,
    account_id: int = Query(..., description="Admin sending account ID"),
    current_user: dict = Depends(get_staff_user)
):
    """
    Delete a draft permanently.

    Args:
        draft_id: The draft message_id to delete
        account_id: Admin account ID for Nylas deletion

    Returns:
        Success confirmation
    """
    try:
        # Get grant_id for Nylas deletion
        grant_id = await get_grant_id_for_account(account_id)

        await DraftManager.delete_draft(draft_id=draft_id, grant_id=grant_id)

        logger.info(f"Admin {current_user.get('email')} deleted draft {draft_id}")

        return {
            "status": "success",
            "message": "Draft deleted successfully"
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error deleting admin draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/drafts/{draft_id}/send", summary="Send Draft Immediately")
async def send_admin_draft(
    draft_id: int,
    current_user: dict = Depends(get_staff_user)
):
    """
    Send a draft immediately.

    Args:
        draft_id: The draft message_id to send

    Returns:
        Sent message details
    """
    try:
        sent_message = await DraftManager.send_draft(draft_id)

        logger.info(
            f"Admin {current_user.get('email')} sent draft {draft_id} "
            f"as message {sent_message.get('nylas_message_id')}"
        )

        return {
            "status": "success",
            "message_id": sent_message.get("nylas_message_id"),
            "sent_at": sent_message.get("message_date")
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error sending admin draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads/{thread_id}/generate-reply", summary="Generate AI Draft Reply (Admin)")
async def generate_ai_reply_for_admin_thread(
    thread_id: str,
    current_user: dict = Depends(get_staff_user)
):
    """
    Generate an AI-powered draft reply for a specific thread using the booking reply assistant.
    This is the admin version of the client endpoint.

    This endpoint:
    1. Classifies the latest email in the thread (Accepted, Conditional, Rejection, etc.)
    2. Extracts campaign/media kit context from PostgreSQL
    3. Retrieves example successful threads for AI training
    4. Generates a context-aware draft response
    5. Handles rejection counter-offers intelligently
    6. Saves the draft to the database for admin review

    Args:
        thread_id: The Nylas thread ID to generate a reply for
        current_user: Current authenticated admin/staff user

    Returns:
        Generated draft details including classification, draft text, and draft ID

    Example Response:
        {
            "status": "success",
            "classification": "Accepted",
            "draft": "Thank you for the opportunity! I'd love to...",
            "final_draft": "Thank you for the opportunity! I'd love to...",
            "draft_id": 123,
            "draft_status": "draft",
            "context_used": true,
            "rejection_type": null,
            "campaign_id": "abc-123",
            "sender_email": "host@podcast.com",
            "sender_name": "Jane Doe",
            "subject": "Re: Guest Inquiry"
        }
    """
    try:
        async with get_db_async() as db:
            # Get the latest message in the thread to analyze
            latest_message = await db.fetch_one("""
                SELECT
                    em.body_text,
                    em.subject,
                    em.sender_email,
                    em.sender_name,
                    et.campaign_id
                FROM email_messages em
                JOIN email_threads et ON em.thread_id = et.thread_id
                WHERE et.nylas_thread_id = $1
                  AND em.direction = 'inbound'
                  AND em.message_status = 'sent'
                ORDER BY em.message_date DESC
                LIMIT 1
            """, thread_id)

            if not latest_message:
                raise HTTPException(
                    status_code=404,
                    detail="No inbound messages found in this thread"
                )

            # Admin/staff can generate replies for any thread, no ownership check needed

        # Generate AI draft using the booking reply assistant
        result = await booking_reply_assistant.generate_reply_draft(
            nylas_thread_id=thread_id,
            email_text=latest_message["body_text"] or "",
            subject=latest_message["subject"] or "",
            sender_email=latest_message["sender_email"] or "",
            sender_name=latest_message["sender_name"]
        )

        logger.info(
            f"Admin {current_user.get('email')} generated AI reply for thread {thread_id}. "
            f"Classification: {result.get('classification')}, "
            f"Draft ID: {result.get('draft_id')}"
        )

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating AI reply for admin thread {thread_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate AI reply: {str(e)}"
        )