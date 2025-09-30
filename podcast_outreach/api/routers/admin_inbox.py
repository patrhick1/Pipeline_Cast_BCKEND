# podcast_outreach/api/routers/admin_inbox.py

"""
Admin inbox router for managing email conversations from shared admin accounts.
This provides a unified inbox experience for administrators to view and reply
to emails sent from the admin_sending_accounts without leaving the platform.
"""

import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query

from podcast_outreach.api.dependencies import get_admin_user, get_staff_user
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.integrations.nylas import NylasAPIClient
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

            # For folder filtering, we look at the latest message in each thread
            folder_join = ""
            if folder and folder != "all":
                # Special handling for folder filtering - check the latest message's folder
                folder_join = f"""
                    INNER JOIN LATERAL (
                        SELECT folder, direction
                        FROM email_messages
                        WHERE thread_id = et.thread_id
                        ORDER BY message_date DESC
                        LIMIT 1
                    ) latest_msg ON latest_msg.folder = ${len(params) + 1}
                """
                params.append(folder)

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
                        -- Get latest message details
                        (SELECT snippet FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as snippet,
                        (SELECT sender_name FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as from_name,
                        (SELECT sender_email FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as from_email,
                        (SELECT recipient_emails FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as recipient_emails,
                        (SELECT unread FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as unread,
                        (SELECT starred FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as starred,
                        (SELECT folder FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as folder,
                        (SELECT direction FROM email_messages WHERE thread_id = et.thread_id ORDER BY message_date DESC LIMIT 1) as direction,
                        -- Check if there are any unread messages in the thread
                        EXISTS (SELECT 1 FROM email_messages WHERE thread_id = et.thread_id AND unread = true) as has_unread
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
                "media_name": thread["media_name"]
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
                    em.nylas_message_id as message_id,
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
                    em.grant_id
                FROM email_messages em
                WHERE em.thread_id = $1
                ORDER BY em.message_date ASC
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
                "message_id": msg["message_id"],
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
                "folder": msg["folder"]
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
        result = client.send_email_v3(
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
                # Store as an outbound message
                store_message_query = """
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, sender_email, sender_name,
                        recipient_emails, cc_emails, subject, body_html, body_text,
                        message_date, direction, is_reply, grant_id
                    )
                    SELECT
                        $1, et.thread_id, $2, $3, $4, $5, $6, $7, $8,
                        NOW(), 'outbound', true, $9
                    FROM email_threads et
                    WHERE et.nylas_thread_id = $10
                    ON CONFLICT (nylas_message_id) DO NOTHING
                """
                await db.execute(
                    store_message_query,
                    result["id"],
                    from_email,
                    admin_info["sending_name"],
                    to_emails,
                    cc_emails if cc_emails else [],
                    subject,
                    request.body,
                    request.body,  # Store plain text version too
                    grant_id,
                    thread_id
                )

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

        result = client.send_email_v3(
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


@router.get("/accounts", summary="List Available Admin Sending Accounts")
async def list_admin_accounts(
    active_only: bool = Query(True, description="Only show active accounts"),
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