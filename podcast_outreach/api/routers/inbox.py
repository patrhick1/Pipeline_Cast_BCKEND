# podcast_outreach/api/routers/inbox.py

from fastapi import APIRouter, HTTPException, Depends, Query, Form, File, UploadFile, Body
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta, timezone
import json
from pydantic import BaseModel

from podcast_outreach.database.connection import get_db_async
from podcast_outreach.services.inbox.external_booking_assistant import BookingAssistantService
from podcast_outreach.services.inbox.booking_reply_assistant import booking_reply_assistant
from podcast_outreach.services.email.draft_manager import DraftManager
from podcast_outreach.api.dependencies import get_current_user
from podcast_outreach.api.schemas.inbox_schemas import (
    SendEmailRequest,
    ReplyMessageRequest,
    SendEmailResponse,
    NylasStatusResponse,
    InboxMessagesResponse,
    ThreadDetailsResponse,
    ThreadsResponse,
    ClassificationSummaryResponse,
    ReviewTasksResponse,
    SmartRepliesResponse,
    NylasConnectResponse,
    NylasCallbackResponse,
    SyncInboxResponse,
    GenericMessageResponse
)
from podcast_outreach.logging_config import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/inbox", tags=["Inbox"])


@router.get("/nylas-status")
async def get_nylas_status(current_user: dict = Depends(get_current_user)):
    """Check Nylas connection status for the current user."""
    try:
        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")
        
        # Get user's campaigns and their email accounts
        async with get_db_async() as db:
            # First check if nylas_grants table exists, otherwise use campaign_email_accounts
            try:
                # Try nylas_grants table first (if it exists)
                grants = await db.fetch_all("""
                    SELECT DISTINCT cea.nylas_grant_id as grant_id, cea.email_address as email, cea.is_active 
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 
                    AND cea.is_active = true
                    AND cea.nylas_grant_id IS NOT NULL
                    LIMIT 5
                """, person_id)
            except Exception:
                # Fallback to campaign_email_accounts only
                grants = await db.fetch_all("""
                    SELECT DISTINCT cea.nylas_grant_id as grant_id, cea.email_address as email, cea.is_active 
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 
                    AND cea.is_active = true
                    AND cea.nylas_grant_id IS NOT NULL
                    LIMIT 5
                """, person_id)
        
        return {
            "connected": len(grants) > 0 if grants else False,
            "grants": [{"grant_id": g["grant_id"], "email": g["email"]} for g in grants] if grants else [],
            "status": "connected" if grants and len(grants) > 0 else "not_configured"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error checking Nylas status for user {current_user.get('person_id')}: {e}")
        return {
            "connected": False,
            "grants": [],
            "status": "error",
            "error": str(e)
        }


@router.get("/messages")
async def get_inbox_messages(
    grant_id: Optional[str] = Query(None),
    folder: Optional[str] = Query("inbox"),
    unread_only: bool = Query(False),
    has_classification: bool = Query(False),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=100)
):
    """Get inbox messages with optional filters."""
    
    offset = (page - 1) * size
    
    async with get_db_async() as db:
        query = """
            SELECT 
                im.*,
                ec.classification,
                ec.confidence_score,
                ed.draft_id,
                ed.draft_content,
                p.pitch_id,
                p.campaign_id
            FROM inbox_messages im
            LEFT JOIN email_classifications ec ON im.message_id = ec.message_id
            LEFT JOIN email_drafts ed ON im.thread_id = ed.thread_id
            LEFT JOIN pitches p ON im.thread_id = p.nylas_thread_id
            WHERE 1=1
        """
        
        params = []
        
        if grant_id:
            query += f" AND im.grant_id = ${len(params) + 1}"
            params.append(grant_id)
        
        if unread_only:
            query += " AND im.unread = true"
        
        if has_classification:
            query += " AND ec.classification IS NOT NULL"
        
        query += f" ORDER BY im.date DESC LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}"
        params.extend([size, offset])
        
        messages = await db.fetch_all(query, *params)
        
        # Count total
        count_query = query.split("ORDER BY")[0].replace("SELECT im.*", "SELECT COUNT(*)")
        total = await db.fetch_val(count_query, *params[:-2])
        
    return {
        "messages": messages,
        "total": total,
        "page": page,
        "size": size,
        "pages": (total + size - 1) // size if total else 0
    }


@router.get("/threads/{thread_id}")
async def get_thread_details(thread_id: str):
    """Get full thread with all messages and classifications. Automatically marks all messages as read."""

    async with get_db_async() as db:
        # Get thread info from email_threads
        thread = await db.fetch_one("""
            SELECT
                et.thread_id as internal_thread_id,
                et.nylas_thread_id as thread_id,
                et.subject,
                (SELECT COUNT(*) FROM email_messages WHERE thread_id = et.thread_id) as message_count,
                false as has_attachments,
                et.pitch_id,
                et.placement_id,
                et.campaign_id,
                -- Get media_id, fallback to pitch's media_id if null
                COALESCE(et.media_id, p.media_id) as media_id,
                -- Get participants from thread_participants
                (SELECT array_agg(DISTINCT email)
                 FROM thread_participants
                 WHERE thread_id = et.thread_id) as participants,
                -- Get media information using resolved media_id
                m.name as media_name,
                m.image_url as media_image_url,
                m.website as media_website
            FROM email_threads et
            LEFT JOIN pitches p ON et.pitch_id = p.pitch_id
            LEFT JOIN media m ON COALESCE(et.media_id, p.media_id) = m.media_id
            WHERE et.nylas_thread_id = $1
        """, thread_id)

        if not thread:
            # Return empty structure if thread not found
            return {
                "thread": None,
                "messages": []
            }

        # Mark all messages in this thread as read (auto-mark on open)
        await db.execute("""
            UPDATE email_messages
            SET unread = false
            WHERE thread_id = $1 AND unread = true
        """, thread["internal_thread_id"])

        # Get all messages in thread from email_messages
        messages = await db.fetch_all("""
            SELECT
                em.message_id,
                em.nylas_message_id,
                em.message_status,
                em.sender_email,
                em.sender_name,
                em.recipient_emails,
                em.cc_emails,
                em.bcc_emails,
                em.subject,
                em.snippet,
                em.body_text,
                em.body_html,
                em.message_date,
                em.direction,
                em.folder,
                em.unread,
                em.starred,
                false as has_attachments,
                em.is_reply,
                em.scheduled_send_at,
                em.created_at,
                em.last_edited_at
            FROM email_messages em
            WHERE em.thread_id = $1
            ORDER BY em.message_date ASC NULLS LAST, em.created_at ASC
        """, thread["internal_thread_id"])
        
        # Get associated pitch and placement if exists
        pitch_info = None
        if thread["pitch_id"]:
            pitch_info = await db.fetch_one("""
                SELECT 
                    p.pitch_id,
                    p.subject_line as subject,
                    p.body_snippet as content,
                    p.created_at,
                    p.send_ts as sent_at,
                    p.pitch_state as status,
                    pl.placement_id,
                    pl.current_status as placement_status
                FROM pitches p
                LEFT JOIN placements pl ON p.pitch_id = pl.pitch_id
                WHERE p.pitch_id = $1
            """, thread["pitch_id"])
        
    # Return in the documented format
    return {
        "thread": {
            "thread_id": thread["thread_id"],
            "subject": thread["subject"],
            "participants": thread["participants"] or [],
            "message_count": thread["message_count"],
            "has_attachments": thread["has_attachments"],
            "pitch_id": thread["pitch_id"],
            "placement_id": thread["placement_id"],
            "media_id": thread["media_id"],
            "media_name": thread["media_name"],
            "media_image_url": thread["media_image_url"],
            "media_website": thread["media_website"]
        },
        "messages": [dict(m) for m in messages] if messages else [],
        "pitch": dict(pitch_info) if pitch_info else None
    }


@router.get("/classifications/summary")
async def get_classification_summary(
    days: int = Query(7, ge=1, le=90),
    campaign_id: Optional[str] = None
):
    """Get summary of email classifications."""
    
    since_date = datetime.now() - timedelta(days=days)
    
    async with get_db_async() as db:
        query = """
            SELECT 
                classification,
                COUNT(*) as count,
                AVG(confidence_score) as avg_confidence
            FROM email_classifications ec
            LEFT JOIN pitches p ON ec.thread_id = p.nylas_thread_id
            WHERE ec.processed_at >= $1
        """
        
        params = [since_date]
        
        if campaign_id:
            query += " AND p.campaign_id = $2"
            params.append(campaign_id)
        
        query += " GROUP BY classification ORDER BY count DESC"
        
        results = await db.fetch_all(query, *params)
    
    return {
        "period_days": days,
        "campaign_id": campaign_id,
        "classifications": [dict(r) for r in results] if results else [],
        "total": sum(r["count"] for r in results) if results else 0
    }


@router.get("/review-tasks")
async def get_review_tasks(
    task_type: Optional[str] = None,
    campaign_id: Optional[str] = None,
    status: Optional[str] = Query("pending", enum=["pending", "in_progress", "completed", "cancelled"]),
    priority: Optional[str] = Query(None, enum=["low", "normal", "high"]),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100)
):
    """Get review tasks for human verification."""
    
    offset = (page - 1) * size
    
    async with get_db_async() as db:
        query = """
            SELECT * FROM review_tasks
            WHERE 1=1
        """
        
        params = []
        
        if task_type:
            query += f" AND task_type = ${len(params) + 1}"
            params.append(task_type)
        
        if campaign_id:
            query += f" AND campaign_id = ${len(params) + 1}::uuid"
            params.append(campaign_id)
        
        if status:
            query += f" AND status = ${len(params) + 1}"
            params.append(status)
        
        if priority:
            query += f" AND priority = ${len(params) + 1}"
            params.append(priority)
        
        query += f" ORDER BY created_at DESC LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}"
        params.extend([size, offset])
        
        tasks = await db.fetch_all(query, *params)
        
        # Count total
        count_query = query.split("ORDER BY")[0].replace("SELECT *", "SELECT COUNT(*)")
        total = await db.fetch_val(count_query, *params[:-2])
    
    return {
        "tasks": [dict(t) for t in tasks] if tasks else [],
        "total": total,
        "page": page,
        "size": size,
        "pages": (total + size - 1) // size if total else 0
    }


@router.put("/review-tasks/{task_id}/status")
async def update_review_task_status(
    task_id: int,
    status: str = Query(..., enum=["pending", "in_progress", "completed", "cancelled"]),
    notes: Optional[str] = None
):
    """Update the status of a review task."""
    
    async with get_db_async() as db:
        query = """
            UPDATE review_tasks
            SET status = $2,
                updated_at = NOW()
        """
        params = [task_id, status]
        
        if notes:
            query = query.replace("updated_at = NOW()", "updated_at = NOW(), notes = notes || E'\\n\\n' || $3")
            params.append(notes)
        
        query += " WHERE task_id = $1 RETURNING *"
        
        updated_task = await db.fetch_one(query, *params)
        
        if not updated_task:
            raise HTTPException(status_code=404, detail="Task not found")
    
    return dict(updated_task)


@router.get("/threads")
async def get_inbox_threads(
    grant_id: Optional[str] = Query(None),
    folder: Optional[str] = Query("inbox"),
    unread_only: bool = Query(False),
    starred_only: bool = Query(False),
    search_query: Optional[str] = Query(None),
    pitch_id: Optional[int] = Query(None, description="Filter threads by pitch ID"),
    classification: Optional[str] = Query(None, description="Filter by AI classification (Accepted, Conditional, Rejection types, etc.)"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user)
):
    """Get email threads with optional filters for the current user."""
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    offset = (page - 1) * size
    
    async with get_db_async() as db:
        # First get valid grant_ids for this user
        user_grants = await db.fetch_all("""
            SELECT DISTINCT cea.nylas_grant_id 
            FROM campaign_email_accounts cea
            JOIN campaigns c ON cea.campaign_id = c.campaign_id
            WHERE c.person_id = $1 
            AND cea.nylas_grant_id IS NOT NULL
        """, person_id)
        
        valid_grant_ids = [g["nylas_grant_id"] for g in user_grants] if user_grants else []
        
        if not valid_grant_ids:
            return {
                "threads": [],
                "total": 0,
                "page": page,
                "size": size,
                "pages": 0
            }
        
        # Get threads from our stored email data (populated by webhooks)
        # This queries email_threads and email_messages instead of empty inbox_messages
        
        # Handle special folder cases
        if folder == "starred":
            # For starred, we show starred messages from any folder
            starred_only = True
            folder = None  # Don't filter by folder when showing starred
        
        query = """
            SELECT DISTINCT
                et.nylas_thread_id as thread_id,
                et.subject,
                et.thread_id as internal_thread_id,
                -- Get latest NON-DRAFT message details
                (SELECT snippet FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as snippet,
                (SELECT sender_email FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as from_email,
                (SELECT sender_name FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as from_name,
                et.last_message_at as date,
                -- Get folder from latest non-draft message
                (SELECT folder FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as folder,
                -- Get status from latest non-draft message
                (SELECT unread FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as unread,
                (SELECT starred FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as starred,
                -- Get body content from latest non-draft message
                (SELECT body_text FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as body_text,
                (SELECT body_html FROM email_messages
                 WHERE thread_id = et.thread_id
                   AND message_status NOT IN ('draft', 'scheduled', 'failed')
                 ORDER BY message_date DESC LIMIT 1) as body_html,
                -- has_attachments field doesn't exist in email_threads, set false as default
                false as has_attachments,
                (SELECT COUNT(*) FROM email_messages WHERE thread_id = et.thread_id) as message_count,
                -- AI-generated classification from booking assistant (null if not yet classified)
                et.classification as classification,
                p.pitch_id,
                et.campaign_id,
                pl.placement_id,
                -- Get media_id, fallback to pitch's media_id if null
                COALESCE(et.media_id, p.media_id) as media_id,
                m.name as media_name
            FROM email_threads et
            LEFT JOIN pitches p ON et.pitch_id = p.pitch_id
            LEFT JOIN placements pl ON et.placement_id = pl.placement_id
            LEFT JOIN media m ON COALESCE(et.media_id, p.media_id) = m.media_id
            WHERE EXISTS (
                SELECT 1 FROM email_messages em
                WHERE em.thread_id = et.thread_id
            )
        """
        
        params = []
        
        # Filter by user's campaigns instead of grant_ids
        # Get campaigns for this user
        user_campaigns = await db.fetch_all("""
            SELECT campaign_id FROM campaigns 
            WHERE person_id = $1
        """, person_id)
        
        if user_campaigns:
            campaign_ids = [str(c["campaign_id"]) for c in user_campaigns]
            query += f" AND et.campaign_id = ANY(${len(params) + 1}::uuid[])"
            params.append(campaign_ids)
        
        # Apply folder filter
        if folder and folder != "starred":
            query += f" AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.folder = ${len(params) + 1})"
            params.append(folder)
        
        # Apply unread filter
        if unread_only:
            query += f" AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.unread = true)"
        
        # Apply starred filter
        if starred_only:
            query += f" AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.starred = true)"
        
        # Apply pitch_id filter
        if pitch_id:
            query += f" AND et.pitch_id = ${len(params) + 1}"
            params.append(pitch_id)

        # Apply classification filter (AI-based content classification)
        if classification:
            query += f" AND et.classification = ${len(params) + 1}"
            params.append(classification)

        if search_query:
            query += f" AND (et.subject ILIKE ${len(params) + 1})"
            params.append(f"%{search_query}%")
        
        query += " ORDER BY et.nylas_thread_id, et.last_message_at DESC"
        
        # Wrap in subquery for pagination
        paginated_query = f"""
            SELECT * FROM ({query}) t
            ORDER BY date DESC
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        """
        params.extend([size, offset])
        
        threads = await db.fetch_all(paginated_query, *params)
        
        # Count total threads with same filters
        count_query = "SELECT COUNT(DISTINCT et.thread_id) FROM email_threads et WHERE EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id)"
        count_params = []
        
        if user_campaigns:
            count_query += f" AND et.campaign_id = ANY(${len(count_params) + 1}::uuid[])"
            count_params.append(campaign_ids)
        
        if folder and folder != "starred":
            count_query += f" AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.folder = ${len(count_params) + 1})"
            count_params.append(folder)
        
        if unread_only:
            count_query += " AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.unread = true)"
        
        if starred_only:
            count_query += " AND EXISTS (SELECT 1 FROM email_messages em WHERE em.thread_id = et.thread_id AND em.starred = true)"
        
        if pitch_id:
            count_query += f" AND et.pitch_id = ${len(count_params) + 1}"
            count_params.append(pitch_id)

        if classification:
            count_query += f" AND et.classification = ${len(count_params) + 1}"
            count_params.append(classification)

        if search_query:
            count_query += f" AND et.subject ILIKE ${len(count_params) + 1}"
            count_params.append(f"%{search_query}%")
        
        total = await db.fetch_val(count_query, *count_params) if count_params else await db.fetch_val(count_query)
        
    # Format threads to ensure campaign_id is properly formatted
    formatted_threads = []
    for thread in threads:
        thread_dict = dict(thread)
        # Ensure campaign_id is formatted as string
        if "campaign_id" in thread_dict:
            thread_dict["campaign_id"] = str(thread_dict["campaign_id"]) if thread_dict["campaign_id"] else None
        formatted_threads.append(thread_dict)

    return {
        "threads": formatted_threads,
        "total": total,
        "page": page,
        "size": size,
        "pages": (total + size - 1) // size if total else 0
    }


class UpdateThreadFolderRequest(BaseModel):
    folder: str  # inbox, archive, trash, sent, etc.


@router.patch("/threads/{thread_id}/folder")
async def update_thread_folder(
    thread_id: str,
    request: UpdateThreadFolderRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    Update the folder for all messages in a thread.

    Args:
        thread_id: The Nylas thread ID
        request: Contains the folder to move the thread to

    Returns:
        Success status with thread_id and folder
    """
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")

    async with get_db_async() as db:
        # First get the internal thread_id and verify user has access
        thread = await db.fetch_one("""
            SELECT et.thread_id, et.campaign_id, c.person_id
            FROM email_threads et
            LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
            WHERE et.nylas_thread_id = $1
        """, thread_id)

        if not thread:
            raise HTTPException(status_code=404, detail="Thread not found")

        # Verify user owns this thread
        if thread["person_id"] != person_id:
            raise HTTPException(status_code=403, detail="Not authorized to modify this thread")

        # Update all messages in thread to the specified folder
        await db.execute("""
            UPDATE email_messages
            SET folder = $1
            WHERE thread_id = $2
        """, request.folder, thread["thread_id"])

        logger.info(f"User {person_id} moved thread {thread_id} to folder '{request.folder}'")

        return {
            "status": "success",
            "thread_id": thread_id,
            "folder": request.folder
        }


@router.post("/threads/{thread_id}/archive")
async def archive_thread(thread_id: str, current_user: dict = Depends(get_current_user)):
    """Archive an email thread."""

    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")

    async with get_db_async() as db:
        # First get the internal thread_id and verify user has access
        thread = await db.fetch_one("""
            SELECT et.thread_id, et.campaign_id, c.person_id
            FROM email_threads et
            LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
            WHERE et.nylas_thread_id = $1
        """, thread_id)

        if not thread:
            return {"status": "error", "message": "Thread not found"}

        # Verify user owns this thread
        if thread["person_id"] != person_id:
            raise HTTPException(status_code=403, detail="Not authorized to modify this thread")

        # Update all messages in thread to archived folder
        await db.execute("""
            UPDATE email_messages
            SET folder = 'archive'
            WHERE thread_id = $1
        """, thread["thread_id"])

        logger.info(f"User {person_id} archived thread {thread_id}")

        return {"status": "success", "thread_id": thread_id, "action": "archived"}


@router.delete("/threads/{thread_id}")
async def delete_thread(thread_id: str, current_user: dict = Depends(get_current_user)):
    """Move an email thread to trash (soft delete)."""

    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")

    async with get_db_async() as db:
        # First get the internal thread_id and verify user has access
        thread = await db.fetch_one("""
            SELECT et.thread_id, et.campaign_id, c.person_id
            FROM email_threads et
            LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
            WHERE et.nylas_thread_id = $1
        """, thread_id)

        if not thread:
            return {"status": "error", "message": "Thread not found"}

        # Verify user owns this thread
        if thread["person_id"] != person_id:
            raise HTTPException(status_code=403, detail="Not authorized to modify this thread")

        # Move all messages in thread to trash folder
        await db.execute("""
            UPDATE email_messages
            SET folder = 'trash'
            WHERE thread_id = $1
        """, thread["thread_id"])

        logger.info(f"User {person_id} deleted thread {thread_id}")

        return {"status": "success", "thread_id": thread_id, "action": "deleted"}


@router.post("/threads/{thread_id}/mark-read")
async def mark_thread_read(thread_id: str):
    """Mark all messages in a thread as read."""
    
    async with get_db_async() as db:
        # First get the internal thread_id from nylas_thread_id
        thread = await db.fetch_one("""
            SELECT thread_id FROM email_threads 
            WHERE nylas_thread_id = $1
        """, thread_id)
        
        if thread:
            # Update all messages in the thread
            result = await db.execute("""
                UPDATE email_messages 
                SET unread = false
                WHERE thread_id = $1 AND unread = true
            """, thread["thread_id"])
            
            return {"status": "success", "thread_id": thread_id, "messages_updated": result}
        
    return {"status": "error", "message": "Thread not found"}


@router.post("/threads/{thread_id}/star")
async def toggle_thread_star(thread_id: str, starred: Optional[bool] = None):
    """Toggle or set star status for a thread."""

    async with get_db_async() as db:
        # First get the internal thread_id from nylas_thread_id
        thread = await db.fetch_one("""
            SELECT thread_id FROM email_threads
            WHERE nylas_thread_id = $1
        """, thread_id)

        if thread:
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

            return {"status": "success", "thread_id": thread_id, "starred": new_starred}

    return {"status": "error", "message": "Thread not found"}


class UpdateClassificationRequest(BaseModel):
    classification: str


@router.patch("/threads/{thread_id}/classification", summary="Update Thread Classification")
async def update_thread_classification(
    thread_id: str,
    request: UpdateClassificationRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    Update the AI classification for a thread.

    This allows clients to manually categorize their email threads.

    Args:
        thread_id: The Nylas thread ID
        request: Contains the new classification value
        current_user: Current authenticated user

    Returns:
        Success status with thread_id and updated classification

    Example:
        PATCH /api/inbox/threads/abc123/classification
        Body: {"classification": "Archive later"}
    """
    try:
        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        async with get_db_async() as db:
            # First verify the user owns this thread
            thread = await db.fetch_one("""
                SELECT et.thread_id, et.campaign_id, c.person_id
                FROM email_threads et
                LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
                WHERE et.nylas_thread_id = $1
            """, thread_id)

            if not thread:
                raise HTTPException(status_code=404, detail="Thread not found")

            # Verify user owns this thread
            if thread["person_id"] != person_id:
                raise HTTPException(status_code=403, detail="Not authorized to modify this thread")

            # Update classification in email_threads table
            await db.execute("""
                UPDATE email_threads
                SET classification = $1,
                    updated_at = NOW()
                WHERE nylas_thread_id = $2
            """, request.classification, thread_id)

            logger.info(
                f"User {current_user.get('email')} updated classification "
                f"for thread {thread_id} to '{request.classification}'"
            )

            return {
                "status": "success",
                "thread_id": thread_id,
                "classification": request.classification
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating classification for thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/threads/{thread_id}/smart-replies")
async def get_smart_replies(thread_id: str):
    """Get AI-generated smart reply suggestions for a thread."""
    
    async with get_db_async() as db:
        # First get the internal thread_id from nylas_thread_id
        thread = await db.fetch_one("""
            SELECT thread_id FROM email_threads 
            WHERE nylas_thread_id = $1
        """, thread_id)
        
        if not thread:
            raise HTTPException(status_code=404, detail="Thread not found")
        
        # Get the latest message in thread from email_messages
        message = await db.fetch_one("""
            SELECT body_text, body_html, subject, sender_email, sender_name
            FROM email_messages 
            WHERE thread_id = $1
            ORDER BY message_date DESC LIMIT 1
        """, thread["thread_id"])
        
    if not message:
        raise HTTPException(status_code=404, detail="Thread not found")
    
    # Generate smart replies using AI
    from podcast_outreach.services.ai.gemini_client import GeminiService
    gemini = GeminiService()
    
    # Use body_text if available, otherwise strip HTML from body_html
    message_content = message['body_text'] if message['body_text'] else ''
    if not message_content and message['body_html']:
        import re
        # Simple HTML stripping
        message_content = re.sub(r'<[^>]+>', '', message['body_html'])
    
    prompt = f"""
    Generate 3 short, professional reply options for this email:
    
    Subject: {message['subject']}
    From: {message['sender_name'] or 'Unknown'} <{message['sender_email']}>
    Message: {message_content[:500]}
    
    Provide 3 different reply options:
    1. A positive/accepting response
    2. A neutral/need more info response  
    3. A polite declining response
    
    Keep each reply under 100 words. Return as JSON array with 'type' and 'text' fields.
    """
    
    try:
        response = await gemini.create_message(
            prompt, 
            workflow="smart_replies"
        )
        
        # Parse response as JSON
        import json
        replies = json.loads(response) if isinstance(response, str) else response
        
        return {
            "thread_id": thread_id,
            "replies": replies
        }
    except Exception as e:
        logger.error(f"Error generating smart replies: {e}")
        # Return default replies
        return {
            "thread_id": thread_id,
            "replies": [
                {"type": "positive", "text": "Thank you for reaching out! I'd be happy to discuss this further."},
                {"type": "neutral", "text": "Thanks for your message. Could you provide more details about your proposal?"},
                {"type": "decline", "text": "Thank you for thinking of me, but this isn't a good fit at this time."}
            ]
        }


@router.post("/nylas/connect")
async def connect_nylas_account(
    provider: Optional[str] = Query(None, description="Email provider (optional - Nylas can auto-detect)"),
    login_hint: Optional[str] = Query(None, description="User's email to pre-fill"),
    state: Optional[str] = Query(None, description="CSRF/session token"),
    current_user: dict = Depends(get_current_user)
):
    """Initiate Nylas OAuth flow to connect email account."""
    
    from podcast_outreach.config import NYLAS_CLIENT_ID, FRONTEND_ORIGIN, NYLAS_API_URI
    import secrets
    
    if not NYLAS_CLIENT_ID:
        raise HTTPException(status_code=500, detail="Nylas client ID not configured")
    
    # Generate state token if not provided (for CSRF protection)
    if not state:
        state = secrets.token_urlsafe(32)
        # Store state in session/database for verification in callback
        # For now, we'll pass it through
    
    redirect_uri = f"{FRONTEND_ORIGIN}/nylas/callback"
    
    # Build OAuth URL with proper parameters for Nylas v3 Hosted Authentication
    oauth_params = {
        "client_id": NYLAS_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "access_type": "offline",  # Use offline for refresh tokens
        "state": state,
        # IMPORTANT: With Nylas Hosted Auth, we DO specify the scopes we need
        "scope": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.modify"
    }

    # DO NOT add provider parameter - let Nylas handle provider detection
    # Adding provider parameter causes "integration_not_found" errors
    # if provider and provider != "detect":
    #     oauth_params["provider"] = provider

    # Add login hint if provided
    if login_hint:
        oauth_params["login_hint"] = login_hint
    
    # Build query string
    from urllib.parse import urlencode
    query_string = urlencode(oauth_params)
    oauth_url = f"{NYLAS_API_URI}/v3/connect/auth?{query_string}"
    
    return {
        "oauth_url": oauth_url,
        "state": state,
        "message": "Redirect user to OAuth URL to connect their email account"
    }


@router.get("/nylas/callback")
async def nylas_oauth_callback(
    code: str = Query(..., description="Authorization code from Nylas"),
    state: str = Query(..., description="State token for CSRF protection"),
    campaign_id: Optional[str] = Query(None, description="Campaign to associate email with"),
    current_user: dict = Depends(get_current_user)
):
    """
    Handle Nylas OAuth callback to exchange code for grant_id.
    This is called after user authorizes their email account.
    """
    from podcast_outreach.config import NYLAS_API_KEY, NYLAS_API_URI, FRONTEND_ORIGIN
    import httpx
    
    if not NYLAS_API_KEY:
        raise HTTPException(status_code=500, detail="Nylas API key not configured")
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    # TODO: Verify state matches stored state for CSRF protection
    # For now, we'll skip this check but it should be implemented in production
    
    # Exchange code for grant
    from podcast_outreach.config import NYLAS_CLIENT_ID, FRONTEND_ORIGIN
    
    if not NYLAS_CLIENT_ID:
        raise HTTPException(status_code=500, detail="Nylas client ID not configured")
    
    # Build the redirect URI - must match exactly what was used in the authorization request
    redirect_uri = f"{FRONTEND_ORIGIN}/nylas/callback"
    
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            # Nylas v3 token exchange - client_secret is the API key
            response = await client.post(
                f"{NYLAS_API_URI}/v3/connect/token",
                headers={
                    "Content-Type": "application/json"
                },
                json={
                    "code": code,
                    "client_id": NYLAS_CLIENT_ID,
                    "client_secret": NYLAS_API_KEY,  # In v3, this is the API key
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": "nylas"  # Recommended per Nylas docs
                }
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"Nylas token exchange failed: {e.response.text}")
            raise HTTPException(
                status_code=400, 
                detail=f"Failed to exchange code for grant: {e.response.text}"
            )
        except Exception as e:
            logger.error(f"Unexpected error during token exchange: {e}")
            raise HTTPException(status_code=500, detail="Token exchange failed")
    
    data = response.json()
    grant_id = data.get("grant_id")
    email = data.get("email", "")
    provider = data.get("provider", "google")
    
    if not grant_id:
        raise HTTPException(status_code=400, detail="No grant_id received from Nylas")
    
    # Save grant_id to database
    async with get_db_async() as db:
        # If campaign_id provided, update that specific campaign
        if campaign_id:
            # Update the campaign with the Nylas grant_id and email
            await db.execute("""
                UPDATE campaigns 
                SET nylas_grant_id = $1,
                    email_account = $2,
                    email_provider = 'nylas'
                WHERE campaign_id = $3
            """, grant_id, email, campaign_id)
            
            # Also check/update campaign_email_accounts table if it exists
            try:
                existing = await db.fetch_one("""
                    SELECT id FROM campaign_email_accounts 
                    WHERE campaign_id = $1 AND email_address = $2
                """, campaign_id, email)
                
                if existing:
                    await db.execute("""
                        UPDATE campaign_email_accounts 
                        SET nylas_grant_id = $1, 
                            is_active = true,
                            email_provider = 'nylas',
                            updated_at = NOW()
                        WHERE id = $2
                    """, grant_id, existing["id"])
                else:
                    await db.execute("""
                        INSERT INTO campaign_email_accounts 
                        (campaign_id, email_address, nylas_grant_id, email_provider, is_active, is_primary)
                        VALUES ($1, $2, $3, 'nylas', true, false)
                    """, campaign_id, email, grant_id)
            except Exception as e:
                logger.warning(f"campaign_email_accounts table may not exist: {e}")
        else:
            # Get user's most recent campaign
            campaign = await db.fetch_one("""
                SELECT campaign_id FROM campaigns 
                WHERE person_id = $1 
                ORDER BY created_at DESC 
                LIMIT 1
            """, person_id)
            
            if campaign:
                campaign_id = campaign["campaign_id"]
                
                # Update the campaign with Nylas grant_id
                await db.execute("""
                    UPDATE campaigns 
                    SET nylas_grant_id = $1,
                        email_account = $2,
                        email_provider = 'nylas'
                    WHERE campaign_id = $3
                """, grant_id, email, campaign_id)
                
                # Also try to update campaign_email_accounts if it exists
                try:
                    existing = await db.fetch_one("""
                        SELECT id FROM campaign_email_accounts 
                        WHERE campaign_id = $1 AND email_address = $2
                    """, campaign_id, email)
                    
                    if existing:
                        await db.execute("""
                            UPDATE campaign_email_accounts 
                            SET nylas_grant_id = $1, 
                                is_active = true,
                                email_provider = 'nylas',
                                updated_at = NOW()
                            WHERE id = $2
                        """, grant_id, existing["id"])
                    else:
                        await db.execute("""
                            INSERT INTO campaign_email_accounts 
                            (campaign_id, email_address, nylas_grant_id, email_provider, is_active, is_primary)
                            VALUES ($1, $2, $3, 'nylas', true, false)
                        """, campaign_id, email, grant_id)
                except Exception as e:
                    logger.warning(f"campaign_email_accounts table may not exist: {e}")
    
    logger.info(f"Successfully connected email {email} for user {person_id}")
    
    # Return success with redirect URL
    redirect_url = f"{FRONTEND_ORIGIN}/settings/integrations?connected=success&email={email}"
    
    return {
        "status": "success",
        "grant_id": grant_id,
        "email": email,
        "provider": provider,
        "redirect_url": redirect_url,
        "message": f"Successfully connected {email}"
    }


@router.post("/nylas/disconnect")
async def disconnect_nylas_account(
    grant_id: str, 
    campaign_id: Optional[str] = Query(None, description="Specific campaign to disconnect"),
    current_user: dict = Depends(get_current_user)
):
    """Disconnect a Nylas email account and revoke the grant."""
    
    from podcast_outreach.config import NYLAS_API_KEY, NYLAS_API_URI
    import httpx
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    async with get_db_async() as db:
        # Verify grant belongs to user (check campaigns table)
        if campaign_id:
            grant_check = await db.fetch_one("""
                SELECT campaign_id, nylas_grant_id 
                FROM campaigns 
                WHERE campaign_id = $1 AND person_id = $2 AND nylas_grant_id = $3
            """, campaign_id, person_id, grant_id)
        else:
            grant_check = await db.fetch_one("""
                SELECT campaign_id, nylas_grant_id 
                FROM campaigns 
                WHERE person_id = $1 AND nylas_grant_id = $2
            """, person_id, grant_id)
        
        if not grant_check:
            # Also check campaign_email_accounts table if exists
            try:
                grant_check = await db.fetch_one("""
                    SELECT cea.id
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 AND cea.nylas_grant_id = $2
                """, person_id, grant_id)
                
                if not grant_check:
                    raise HTTPException(status_code=403, detail="Access denied to this grant")
            except:
                raise HTTPException(status_code=403, detail="Access denied to this grant")
        
        # Clear grant from campaigns table
        if campaign_id:
            await db.execute("""
                UPDATE campaigns 
                SET nylas_grant_id = NULL,
                    email_account = NULL,
                    email_provider = 'instantly'
                WHERE campaign_id = $1
            """, campaign_id)
        else:
            # Clear from all user's campaigns
            await db.execute("""
                UPDATE campaigns 
                SET nylas_grant_id = NULL,
                    email_account = NULL,
                    email_provider = 'instantly'
                WHERE person_id = $1 AND nylas_grant_id = $2
            """, person_id, grant_id)
        
        # Also mark as inactive in campaign_email_accounts if exists
        try:
            await db.execute("""
                UPDATE campaign_email_accounts 
                SET is_active = false,
                    updated_at = NOW()
                WHERE nylas_grant_id = $1
            """, grant_id)
        except:
            pass  # Table might not exist
        
        # Revoke grant via Nylas API
        if NYLAS_API_KEY:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.delete(
                        f"{NYLAS_API_URI}/v3/grants/{grant_id}",
                        headers={"Authorization": f"Bearer {NYLAS_API_KEY}"}
                    )
                    
                    if response.status_code == 200:
                        logger.info(f"Successfully revoked Nylas grant {grant_id}")
                    else:
                        logger.warning(f"Failed to revoke grant {grant_id}: {response.status_code}")
            except Exception as e:
                logger.error(f"Error revoking Nylas grant: {e}")
                # Continue even if revocation fails - we've already removed from our DB
    
    return {"status": "success", "message": "Email account disconnected", "grant_id": grant_id}


@router.post("/send-json")
async def send_email_json(
    request: SendEmailRequest,
    current_user: dict = Depends(get_current_user)
):
    """Send a new email through Nylas (JSON version)."""
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    from podcast_outreach.integrations.nylas import NylasAPIClient
    
    # Extract from request object
    to = request.to
    subject = request.subject
    body = request.body
    cc = request.cc
    bcc = request.bcc
    grant_id = request.grant_id
    
    if not grant_id:
        # Get default grant for user's campaigns
        async with get_db_async() as db:
            grant = await db.fetch_one("""
                SELECT nylas_grant_id as grant_id 
                FROM campaigns
                WHERE person_id = $1 
                AND nylas_grant_id IS NOT NULL
                ORDER BY created_at DESC
                LIMIT 1
            """, person_id)
            
            if not grant:
                # Try campaign_email_accounts as fallback
                grant = await db.fetch_one("""
                    SELECT cea.nylas_grant_id as grant_id 
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 
                    AND cea.is_active = true 
                    AND cea.nylas_grant_id IS NOT NULL
                    LIMIT 1
                """, person_id)
                
            if not grant:
                raise HTTPException(status_code=400, detail="No active email account connected")
            grant_id = grant["grant_id"]
    else:
        # Verify the provided grant_id belongs to the user
        async with get_db_async() as db:
            grant_check = await db.fetch_one("""
                SELECT campaign_id
                FROM campaigns
                WHERE person_id = $1 AND nylas_grant_id = $2
            """, person_id, grant_id)
            
            if not grant_check:
                # Try campaign_email_accounts as fallback
                grant_check = await db.fetch_one("""
                    SELECT cea.id
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 AND cea.nylas_grant_id = $2
                """, person_id, grant_id)
                
                if not grant_check:
                    raise HTTPException(status_code=403, detail="Access denied to this grant")
    
    client = NylasAPIClient(grant_id=grant_id)
    
    # Ensure HTML is properly formatted if not already
    if body and not body.strip().startswith('<'):
        # Plain text - convert to HTML
        body = f"<html><body><p>{body.replace(chr(10), '<br>')}</p></body></html>"
    elif body and '<html>' not in body.lower():
        # Partial HTML - wrap it
        body = f"<html><body>{body}</body></html>"
    
    try:
        result = client.send_email(
            to_emails=to,
            subject=subject,
            body=body,
            cc_emails=cc,
            bcc_emails=bcc,
            tracking=False  # Disable tracking to avoid spam filters
        )
        
        # Store the sent message in email_messages table
        async with get_db_async() as db:
            import re
            from datetime import datetime, timezone
            import uuid
            
            # Extract plain text from HTML
            def html_to_plain(html_text):
                # Remove HTML tags
                plain = re.sub(r'<br\s*/?>', '\n', html_text)
                plain = re.sub(r'</p>', '\n', plain)
                plain = re.sub(r'<[^>]+>', '', plain)
                return plain.strip()
            
            # Get sender email from grant
            sender_info = await db.fetch_one("""
                SELECT email_account FROM campaigns 
                WHERE nylas_grant_id = $1 
                LIMIT 1
            """, grant_id)
            sender_email = sender_info["email_account"] if sender_info else ""
            
            # Check if thread exists or create new one
            nylas_thread_id = result.get("thread_id")
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads 
                WHERE nylas_thread_id = $1
            """, nylas_thread_id)
            
            if not thread:
                # Create new thread
                thread_id = str(uuid.uuid4())
                await db.execute("""
                    INSERT INTO email_threads (
                        thread_id, nylas_thread_id, subject,
                        last_message_date, message_count, 
                        created_at, updated_at
                    ) VALUES ($1, $2, $3, $4, $5, NOW(), NOW())
                """, thread_id, nylas_thread_id, subject,
                    datetime.now(timezone.utc), 1)
            else:
                thread_id = thread["thread_id"]
                # Update thread
                await db.execute("""
                    UPDATE email_threads 
                    SET last_message_date = $1,
                        message_count = message_count + 1,
                        updated_at = NOW()
                    WHERE thread_id = $2
                """, datetime.now(timezone.utc), thread_id)
            
            # Store message
            message_id = str(uuid.uuid4())
            await db.execute("""
                INSERT INTO email_messages (
                    message_id, thread_id, nylas_message_id,
                    sender_email, sender_name,
                    recipient_emails, cc_emails, bcc_emails,
                    subject, snippet, body,
                    message_date, direction,
                    folder, unread, starred, grant_id
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
            """,
                message_id,
                thread_id,
                result.get("id"),
                sender_email,
                current_user.get("name", ""),
                to,  # Already a list
                cc or [],
                bcc or [],
                subject,
                body[:200] if body else '',
                body,
                datetime.now(timezone.utc),
                'outbound',
                'sent',
                False,  # Not unread
                False,  # Not starred
                grant_id
            )
        
        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": result.get("thread_id"),
            "stored": True  # Indicate message was stored
        }
    except Exception as e:
        logger.error(f"Error sending email: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/send")
async def send_email(
    subject: str = Form(...),
    body: str = Form(...),
    to: str = Form(...),  # JSON string like '["email@example.com"]'
    cc: Optional[str] = Form(None),  # JSON string
    bcc: Optional[str] = Form(None),  # JSON string
    grant_id: Optional[str] = Form(None),
    attachments: Optional[List[UploadFile]] = File(None),
    current_user: dict = Depends(get_current_user)
):
    """Send a new email through Nylas (multipart/form-data version)."""
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    from podcast_outreach.integrations.nylas import NylasAPIClient
    import json
    
    # Parse JSON strings from form data
    try:
        to = json.loads(to) if isinstance(to, str) else to
        cc = json.loads(cc) if cc else None
        bcc = json.loads(bcc) if bcc else None
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON in email addresses: {e}")
    
    # Validate email addresses
    if not to or not isinstance(to, list):
        raise HTTPException(status_code=400, detail="'to' must be a list of email addresses")
    
    if not grant_id:
        # Get default grant for user's campaigns
        async with get_db_async() as db:
            # First try campaigns table
            grant = await db.fetch_one("""
                SELECT nylas_grant_id as grant_id 
                FROM campaigns
                WHERE person_id = $1 
                AND nylas_grant_id IS NOT NULL
                ORDER BY created_at DESC
                LIMIT 1
            """, person_id)
            
            if not grant:
                # Try campaign_email_accounts as fallback
                grant = await db.fetch_one("""
                    SELECT cea.nylas_grant_id as grant_id 
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 
                    AND cea.is_active = true 
                    AND cea.nylas_grant_id IS NOT NULL
                    LIMIT 1
                """, person_id)
                
            if not grant:
                raise HTTPException(status_code=400, detail="No active email account connected")
            grant_id = grant["grant_id"]
    else:
        # Verify the provided grant_id belongs to the user
        async with get_db_async() as db:
            # First try campaigns table
            grant_check = await db.fetch_one("""
                SELECT campaign_id
                FROM campaigns
                WHERE person_id = $1 AND nylas_grant_id = $2
            """, person_id, grant_id)
            
            if not grant_check:
                # Try campaign_email_accounts as fallback
                grant_check = await db.fetch_one("""
                    SELECT cea.id
                    FROM campaign_email_accounts cea
                    JOIN campaigns c ON cea.campaign_id = c.campaign_id
                    WHERE c.person_id = $1 AND cea.nylas_grant_id = $2
                """, person_id, grant_id)
                
                if not grant_check:
                    raise HTTPException(status_code=403, detail="Access denied to this grant")
    
    client = NylasAPIClient(grant_id=grant_id)
    
    # Ensure HTML is properly formatted if not already
    if body and not body.strip().startswith('<'):
        # Plain text - convert to HTML
        body = f"<html><body><p>{body.replace(chr(10), '<br>')}</p></body></html>"
    elif body and '<html>' not in body.lower():
        # Partial HTML - wrap it
        body = f"<html><body>{body}</body></html>"
    
    try:
        result = client.send_email(
            to_emails=to,
            subject=subject,
            body=body,
            cc_emails=cc,
            bcc_emails=bcc,
            tracking=False  # Disable tracking to avoid spam filters
        )
        
        # Store the sent message in email_messages table
        async with get_db_async() as db:
            import re
            from datetime import datetime, timezone
            import uuid
            
            # Extract plain text from HTML
            def html_to_plain(html_text):
                # Remove HTML tags
                plain = re.sub(r'<br\s*/?>', '\n', html_text)
                plain = re.sub(r'</p>', '\n', plain)
                plain = re.sub(r'<[^>]+>', '', plain)
                return plain.strip()
            
            # Get sender email from grant
            sender_info = await db.fetch_one("""
                SELECT email_account FROM campaigns 
                WHERE nylas_grant_id = $1 
                LIMIT 1
            """, grant_id)
            sender_email = sender_info["email_account"] if sender_info else ""
            
            # Check if thread exists or create new one
            nylas_thread_id = result.get("thread_id")
            thread = await db.fetch_one("""
                SELECT thread_id FROM email_threads 
                WHERE nylas_thread_id = $1
            """, nylas_thread_id)
            
            if not thread:
                # Create new thread
                thread_id = str(uuid.uuid4())
                await db.execute("""
                    INSERT INTO email_threads (
                        thread_id, nylas_thread_id, subject,
                        last_message_date, message_count, 
                        created_at, updated_at
                    ) VALUES ($1, $2, $3, $4, $5, NOW(), NOW())
                """, thread_id, nylas_thread_id, subject,
                    datetime.now(timezone.utc), 1)
            else:
                thread_id = thread["thread_id"]
                # Update thread
                await db.execute("""
                    UPDATE email_threads 
                    SET last_message_date = $1,
                        message_count = message_count + 1,
                        updated_at = NOW()
                    WHERE thread_id = $2
                """, datetime.now(timezone.utc), thread_id)
            
            # Store message
            message_id = str(uuid.uuid4())
            await db.execute("""
                INSERT INTO email_messages (
                    message_id, thread_id, nylas_message_id,
                    sender_email, sender_name,
                    recipient_emails, cc_emails, bcc_emails,
                    subject, snippet, body,
                    message_date, direction,
                    folder, unread, starred, grant_id
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
            """,
                message_id,
                thread_id,
                result.get("id"),
                sender_email,
                current_user.get("name", ""),
                to,  # Already a list
                cc or [],
                bcc or [],
                subject,
                body[:200] if body else '',
                body,
                datetime.now(timezone.utc),
                'outbound',
                'sent',
                False,  # Not unread
                False,  # Not starred
                grant_id
            )
        
        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": result.get("thread_id"),
            "stored": True  # Indicate message was stored
        }
    except Exception as e:
        logger.error(f"Error sending email: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/messages/{message_id}/reply", response_model=SendEmailResponse)
async def reply_to_message(
    message_id: str,
    request: ReplyMessageRequest
):
    """Reply to a specific message (legacy endpoint - use /reply with thread_id instead)."""

    async with get_db_async() as db:
        # Get original message details
        message = await db.fetch_one("""
            SELECT * FROM inbox_messages
            WHERE message_id = $1
        """, message_id)

    if not message:
        raise HTTPException(status_code=404, detail="Message not found")

    from podcast_outreach.integrations.nylas import NylasAPIClient
    client = NylasAPIClient(grant_id=message["grant_id"])

    # Prepare recipients
    to_emails = [message["from_email"]]
    cc_emails = []

    if request.reply_all and message.get("to_json"):
        import json
        original_recipients = json.loads(message["to_json"]) if isinstance(message["to_json"], str) else message["to_json"]
        cc_emails = [email for email in original_recipients if email != message["from_email"]]

    try:
        result = client.send_email(
            to_emails=to_emails,
            cc_emails=cc_emails if request.reply_all else None,
            subject=f"Re: {message['subject']}",
            body=request.body,
            thread_id=message["thread_id"]
        )

        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": message["thread_id"]
        }
    except Exception as e:
        logger.error(f"Error sending reply: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reply", response_model=SendEmailResponse, summary="Reply to a Thread")
async def reply_to_thread(
    request: ReplyMessageRequest,
    thread_id: str = Query(..., description="Thread ID to reply to"),
    message_id: Optional[str] = Query(None, description="Specific message ID to reply to"),
    current_user: dict = Depends(get_current_user)
):
    """
    Send a reply to a specific thread using proper email threading.
    This endpoint ensures replies stay in the same email conversation.

    Args:
        request: Reply message details
        thread_id: The thread to reply to (nylas_thread_id)
        message_id: Optional specific message to reply to

    Returns:
        Details of the sent message
    """
    try:
        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        async with get_db_async() as db:
            # Get the grant_id for the thread and verify access
            thread_query = """
                SELECT DISTINCT cea.nylas_grant_id, cea.email_address,
                       c.person_id, et.campaign_id
                FROM email_threads et
                LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
                LEFT JOIN campaign_email_accounts cea ON c.campaign_id = cea.campaign_id
                WHERE et.nylas_thread_id = $1
                AND cea.is_active = true
                LIMIT 1
            """
            thread_info = await db.fetch_one(thread_query, thread_id)

            if not thread_info:
                raise HTTPException(
                    status_code=404,
                    detail="Thread not found or no active email account available"
                )

            # Verify user has access to this thread
            if thread_info["person_id"] != person_id:
                raise HTTPException(
                    status_code=403,
                    detail="You don't have permission to reply to this thread"
                )

            grant_id = thread_info["nylas_grant_id"]
            from_email = thread_info["email_address"]

            # Get the original message details for proper reply
            if message_id:
                original_msg_query = """
                    SELECT em.nylas_message_id, em.sender_email, em.recipient_emails,
                           em.cc_emails, em.subject
                    FROM email_messages em
                    WHERE em.nylas_message_id = $1
                """
                original_msg = await db.fetch_one(original_msg_query, message_id)
                reply_to_msg_id = message_id
            else:
                # Get the latest message in the thread
                original_msg_query = """
                    SELECT em.nylas_message_id, em.sender_email, em.recipient_emails,
                           em.cc_emails, em.subject
                    FROM email_messages em
                    JOIN email_threads et ON em.thread_id = et.thread_id
                    WHERE et.nylas_thread_id = $1
                    ORDER BY em.message_date DESC
                    LIMIT 1
                """
                original_msg = await db.fetch_one(original_msg_query, thread_id)
                reply_to_msg_id = original_msg["nylas_message_id"] if original_msg else None

            if not original_msg:
                raise HTTPException(
                    status_code=404,
                    detail="No messages found in thread"
                )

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

        # Send the reply using Nylas with proper threading
        from podcast_outreach.integrations.nylas import NylasAPIClient
        client = NylasAPIClient(grant_id=grant_id)

        # Use the v3 send method with thread context for proper threading
        result = client.send_email(
            to_emails=to_emails,
            cc_emails=cc_emails if cc_emails else None,
            bcc_emails=request.bcc if request.bcc else None,
            subject=subject,
            body=request.body,
            thread_id=thread_id,
            reply_to_message_id=reply_to_msg_id  # This ensures proper email threading
        )

        logger.info(
            f"User {current_user.get('email')} sent reply to thread {thread_id} "
            f"with message_id {reply_to_msg_id}"
        )

        # Store the sent message in the database
        if result.get("id"):
            async with get_db_async() as db:
                # Store as an outbound message
                store_message_query = """
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, sender_email, sender_name,
                        recipient_emails, cc_emails, subject, body_html, body_text,
                        message_date, direction, is_reply, grant_id, folder
                    )
                    SELECT
                        $1, et.thread_id, $2, $3, $4, $5, $6, $7, $8,
                        NOW(), 'outbound', true, $9, 'sent'
                    FROM email_threads et
                    WHERE et.nylas_thread_id = $10
                    ON CONFLICT (nylas_message_id) DO NOTHING
                """
                await db.execute(
                    store_message_query,
                    result["id"],
                    from_email,
                    current_user.get("full_name", ""),
                    to_emails,
                    cc_emails if cc_emails else [],
                    subject,
                    request.body,
                    request.body,  # Store plain text version too
                    grant_id,
                    thread_id
                )

                # Clean up any pending drafts for this thread to prevent duplicate sends
                # This fixes the issue where a user types a reply (which auto-saves as draft),
                # clicks Send (which uses /reply endpoint), but the draft remains visible,
                # leading them to think the send failed and sending the draft again
                cleanup_query = """
                    DELETE FROM email_messages
                    WHERE thread_id = (SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1)
                      AND message_status IN ('draft', 'scheduled')
                      AND direction = 'outbound'
                      AND grant_id = $2
                      AND created_at < NOW()
                    RETURNING message_id
                """
                deleted_drafts = await db.fetch_all(cleanup_query, thread_id, grant_id)
                if deleted_drafts:
                    draft_ids = [str(d["message_id"]) for d in deleted_drafts]
                    logger.info(f"Deleted {len(deleted_drafts)} pending draft(s) {draft_ids} after sending reply to thread {thread_id}")

        return {
            "status": "success",
            "message_id": result.get("id"),
            "thread_id": result.get("thread_id", thread_id)
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error sending client reply to thread {thread_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync")
async def sync_inbox_messages(
    grant_id: Optional[str] = Query(None),
    folder: Optional[str] = Query(None, description="Specific folder to sync (inbox, sent, trash, etc.)"),
    limit: int = Query(100, ge=1, le=500),
    current_user: dict = Depends(get_current_user)
):
    """Sync inbox messages from Nylas for the current user."""
    
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=400, detail="User not properly authenticated")
    
    # Verify grant belongs to user
    async with get_db_async() as db:
        grant_check = await db.fetch_one("""
            SELECT cea.id
            FROM campaign_email_accounts cea
            JOIN campaigns c ON cea.campaign_id = c.campaign_id
            WHERE c.person_id = $1 AND cea.nylas_grant_id = $2
        """, person_id, grant_id)
        
        if not grant_check:
            raise HTTPException(status_code=403, detail="Access denied to this grant")
    
    try:
        from podcast_outreach.integrations.nylas import NylasAPIClient
        
        # Initialize Nylas client
        nylas_client = NylasAPIClient(grant_id=grant_id)
        
        # Get recent messages (with folder filter if specified)
        search_params = {
            "after_date": datetime.now() - timedelta(days=7),
            "limit": limit
        }
        
        # Add folder filter if specified
        if folder:
            search_params["folder"] = folder
            
        messages = nylas_client.search_messages(**search_params)
        
        # Store messages in inbox_messages table
        async with get_db_async() as db:
            for message in messages:
                query = """
                    INSERT INTO inbox_messages (
                        message_id, thread_id, grant_id,
                        subject, snippet, body_plain, body_html,
                        from_email, from_name, to_emails,
                        date, unread, folders, created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, NOW())
                    ON CONFLICT (message_id) DO UPDATE SET
                        unread = EXCLUDED.unread,
                        folders = EXCLUDED.folders,
                        updated_at = NOW()
                """
                
                await db.execute(
                    query,
                    message.get("id"),
                    message.get("thread_id"),
                    grant_id,
                    message.get("subject"),
                    message.get("snippet"),
                    message.get("body_plain"),
                    message.get("body"),
                    message.get("from", [{}])[0].get("email"),
                    message.get("from", [{}])[0].get("name"),
                    json.dumps([p.get("email") for p in message.get("to", [])]),
                    datetime.fromtimestamp(message.get("date", 0)),
                    message.get("unread", False),
                    json.dumps(message.get("folders", []))
                )
        
        return {
            "status": "success",
            "messages_synced": len(messages),
            "grant_id": grant_id
        }
        
    except Exception as e:
        logger.exception(f"Error syncing inbox messages: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to sync messages: {str(e)}"
        )


# --- Draft Management Schemas ---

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


# --- Draft Management Endpoints ---

@router.post("/drafts", summary="Create Email Draft")
async def create_draft(
    request: CreateDraftRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    Create a new email draft for later editing or sending.

    Args:
        request: Draft details including recipients, subject, and body

    Returns:
        Created draft details including draft_id
    """
    try:
        # Get user's grant_id and email from campaign_email_accounts
        async with get_db_async() as db:
            user_grant = await db.fetch_one("""
                SELECT cea.nylas_grant_id, cea.email_address as email
                FROM campaign_email_accounts cea
                JOIN campaigns c ON cea.campaign_id = c.campaign_id
                WHERE c.person_id = $1
                AND cea.is_active = true
                AND cea.nylas_grant_id IS NOT NULL
                ORDER BY cea.created_at DESC
                LIMIT 1
            """, current_user.get("person_id"))

            if not user_grant or not user_grant.get("nylas_grant_id"):
                raise HTTPException(
                    status_code=400,
                    detail="User does not have email account connected"
                )

            grant_id = user_grant["nylas_grant_id"]
            user_email = user_grant["email"]

            # Smart recipient detection for replies
            to_emails = request.to
            if request.thread_id or request.reply_to_message_id:
                # This is a reply - find the OTHER participant (podcast host)
                # First, try to get recipient from thread participants
                thread_info = await db.fetch_one("""
                    SELECT et.participant_emails, et.pitch_id
                    FROM email_threads et
                    WHERE et.nylas_thread_id = $1
                """, request.thread_id)

                host_email = None

                if thread_info:
                    # Get the participant who is NOT the client
                    participants = thread_info.get("participant_emails", [])
                    for participant in participants:
                        if participant != user_email:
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
                    # If user provided their own email or no email, use host email
                    if not request.to or user_email in request.to:
                        to_emails = [host_email]
                        logger.info(f"Auto-corrected draft recipient to {host_email}")
                    # If they provided a different email, keep it
                    elif request.to and request.to[0] != user_email:
                        to_emails = request.to

        # Check for existing draft in this thread to prevent duplicate autosave drafts
        # This fixes the issue where rapid autosaves create multiple drafts (one per keystroke)
        # instead of updating the same draft
        if request.thread_id:
            async with get_db_async() as db:
                # Get internal thread_id
                thread_lookup = await db.fetch_one(
                    "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                    request.thread_id
                )

                if thread_lookup:
                    # Look for recent draft in this thread by this user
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
                        return {
                            "status": "success",
                            "draft_id": updated_draft["message_id"],
                            "message_status": updated_draft["message_status"],
                            "scheduled_send_at": updated_draft.get("scheduled_send_at"),
                            "created_at": updated_draft["created_at"]
                        }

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
            f"User {current_user.get('email')} created draft {draft['message_id']}"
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
        logger.error(f"Error creating draft: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/drafts", summary="List Email Drafts")
async def list_drafts(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user)
):
    """
    List all drafts for the current user.

    Args:
        limit: Maximum number of drafts to return
        offset: Pagination offset

    Returns:
        List of drafts with details
    """
    try:
        # Get user's grant_id from campaign_email_accounts
        async with get_db_async() as db:
            user_grant = await db.fetch_one("""
                SELECT cea.nylas_grant_id
                FROM campaign_email_accounts cea
                JOIN campaigns c ON cea.campaign_id = c.campaign_id
                WHERE c.person_id = $1
                AND cea.is_active = true
                AND cea.nylas_grant_id IS NOT NULL
                ORDER BY cea.created_at DESC
                LIMIT 1
            """, current_user.get("person_id"))

            if not user_grant or not user_grant.get("nylas_grant_id"):
                return {"drafts": [], "total": 0, "limit": limit, "offset": offset}

        grant_id = user_grant["nylas_grant_id"]

        # Get drafts using DraftManager
        drafts = await DraftManager.list_drafts(
            grant_id=grant_id,
            created_by=current_user.get("person_id"),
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
        logger.error(f"Error listing drafts: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/drafts/{draft_id}", summary="Get Draft Details")
async def get_draft(
    draft_id: int,
    current_user: dict = Depends(get_current_user)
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

        # Verify ownership
        if draft.get("created_by") != current_user.get("person_id"):
            raise HTTPException(status_code=403, detail="Not authorized to access this draft")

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
        logger.error(f"Error getting draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/drafts/{draft_id}", summary="Update Draft")
async def update_draft(
    draft_id: int,
    request: UpdateDraftRequest,
    current_user: dict = Depends(get_current_user)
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
        # Verify ownership first
        existing_draft = await DraftManager.get_draft(draft_id)
        if not existing_draft:
            raise HTTPException(status_code=404, detail="Draft not found")

        if existing_draft.get("created_by") != current_user.get("person_id"):
            raise HTTPException(status_code=403, detail="Not authorized to update this draft")

        updated = await DraftManager.update_draft(
            draft_id=draft_id,
            to_emails=request.to,
            cc_emails=request.cc,
            bcc_emails=request.bcc,
            subject=request.subject,
            body=request.body,
            scheduled_send_at=request.scheduled_send_at
        )

        logger.info(f"User {current_user.get('email')} updated draft {draft_id}")

        return {
            "status": "success",
            "draft_id": updated["message_id"],
            "message_status": updated["message_status"],
            "scheduled_send_at": updated.get("scheduled_send_at"),
            "last_edited_at": updated["last_edited_at"]
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/drafts/{draft_id}", summary="Delete Draft")
async def delete_draft(
    draft_id: int,
    current_user: dict = Depends(get_current_user)
):
    """
    Delete a draft permanently.

    Args:
        draft_id: The draft message_id to delete

    Returns:
        Success confirmation
    """
    try:
        # Get draft to verify ownership and get grant_id
        existing_draft = await DraftManager.get_draft(draft_id)
        if not existing_draft:
            raise HTTPException(status_code=404, detail="Draft not found")

        if existing_draft.get("created_by") != current_user.get("person_id"):
            raise HTTPException(status_code=403, detail="Not authorized to delete this draft")

        grant_id = existing_draft["grant_id"]
        await DraftManager.delete_draft(draft_id=draft_id, grant_id=grant_id)

        logger.info(f"User {current_user.get('email')} deleted draft {draft_id}")

        return {
            "status": "success",
            "message": "Draft deleted successfully"
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/drafts/{draft_id}/send", summary="Send Draft Immediately")
async def send_draft(
    draft_id: int,
    current_user: dict = Depends(get_current_user)
):
    """
    Send a draft immediately.

    Args:
        draft_id: The draft message_id to send

    Returns:
        Sent message details
    """
    try:
        # Verify ownership first
        existing_draft = await DraftManager.get_draft(draft_id)
        if not existing_draft:
            raise HTTPException(status_code=404, detail="Draft not found")

        if existing_draft.get("created_by") != current_user.get("person_id"):
            raise HTTPException(status_code=403, detail="Not authorized to send this draft")

        sent_message = await DraftManager.send_draft(draft_id)

        logger.info(
            f"User {current_user.get('email')} sent draft {draft_id} "
            f"as message {sent_message.get('nylas_message_id')}"
        )

        return {
            "status": "success",
            "message_id": sent_message.get("nylas_message_id"),
            "sent_at": sent_message.get("message_date")
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error sending draft {draft_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads/{thread_id}/generate-reply", summary="Generate AI Draft Reply")
async def generate_ai_reply_for_thread(
    thread_id: str,
    current_user: dict = Depends(get_current_user)
):
    """
    Generate an AI-powered draft reply for a specific thread using the booking reply assistant.

    This endpoint:
    1. Classifies the latest email in the thread (Accepted, Conditional, Rejection, etc.)
    2. Extracts campaign/media kit context from PostgreSQL
    3. Retrieves example successful threads for AI training
    4. Generates a context-aware draft response
    5. Handles rejection counter-offers intelligently
    6. Saves the draft to the database for client review

    Args:
        thread_id: The Nylas thread ID to generate a reply for
        current_user: Current authenticated user (injected by dependency)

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
        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        async with get_db_async() as db:
            # Get the latest message in the thread to analyze
            latest_message = await db.fetch_one("""
                SELECT
                    em.body_text,
                    em.subject,
                    em.sender_email,
                    em.sender_name,
                    et.campaign_id,
                    c.person_id
                FROM email_messages em
                JOIN email_threads et ON em.thread_id = et.thread_id
                LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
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

            # Verify user has access to this thread
            if latest_message["person_id"] != person_id:
                raise HTTPException(
                    status_code=403,
                    detail="You don't have permission to generate replies for this thread"
                )

        # Generate AI draft using the booking reply assistant
        result = await booking_reply_assistant.generate_reply_draft(
            nylas_thread_id=thread_id,
            email_text=latest_message["body_text"] or "",
            subject=latest_message["subject"] or "",
            sender_email=latest_message["sender_email"] or "",
            sender_name=latest_message["sender_name"]
        )

        logger.info(
            f"User {current_user.get('email')} generated AI reply for thread {thread_id}. "
            f"Classification: {result.get('classification')}, "
            f"Draft ID: {result.get('draft_id')}"
        )

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating AI reply for thread {thread_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate AI reply: {str(e)}"
        )