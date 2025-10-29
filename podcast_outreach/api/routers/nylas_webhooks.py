# podcast_outreach/api/routers/nylas_webhooks.py

from fastapi import APIRouter, Request, HTTPException, status, Header, Query, BackgroundTasks
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.requests import ClientDisconnect
import logging
import hmac
import hashlib
from datetime import datetime, timezone
from typing import Optional
import json
import asyncio

from podcast_outreach.services.email.monitor import NylasEmailMonitor
from podcast_outreach.services.events.processor import event_processor
from podcast_outreach.services.inbox.external_booking_assistant import BookingAssistantService, map_classification
from podcast_outreach.services.inbox.booking_reply_assistant import booking_reply_assistant
from podcast_outreach.services.placements import placement_service
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitches_nylas
from podcast_outreach.database.queries import placements as placement_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.integrations.attio import update_attio_when_email_sent, update_correspondent_on_attio
import os
from typing import Dict, Any

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/nylas", tags=["Nylas Webhooks"])

# Get webhook secret from environment
NYLAS_WEBHOOK_SECRET = os.getenv("NYLAS_WEBHOOK_SECRET")


async def store_email_message(
    nylas_message_id: str,
    nylas_thread_id: str,
    pitch_id: int,
    campaign_id: str,
    media_id: int,
    sender_email: str,
    sender_name: str,
    subject: str,
    snippet: str,
    body: str,
    message_date: Optional[int],
    direction: str,
    raw_message: Dict[str, Any],
    grant_id: Optional[str] = None
):
    """Store email message content in the database."""
    async with get_db_async() as db:
        try:
            # Get or create thread record
            thread_query = """
                SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1
            """
            thread = await db.fetch_one(thread_query, nylas_thread_id)
            
            if not thread:
                # Create thread record
                create_thread = """
                    INSERT INTO email_threads (
                        nylas_thread_id, pitch_id, campaign_id, media_id,
                        subject, thread_status, created_at
                    ) VALUES ($1, $2, $3, $4, $5, 'active', NOW())
                    RETURNING thread_id
                """
                thread_id = await db.fetch_val(
                    create_thread,
                    nylas_thread_id, pitch_id, campaign_id, media_id, subject
                )
            else:
                thread_id = thread['thread_id']
            
            # Store the message
            insert_message = """
                INSERT INTO email_messages (
                    nylas_message_id, thread_id, sender_email, sender_name,
                    subject, body_text, snippet, message_date, direction,
                    is_reply, raw_message, grant_id, created_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, NOW())
                ON CONFLICT (nylas_message_id) DO UPDATE
                SET body_text = EXCLUDED.body_text,
                    snippet = EXCLUDED.snippet,
                    grant_id = EXCLUDED.grant_id
                RETURNING message_id
            """

            message_timestamp = datetime.fromtimestamp(message_date, timezone.utc) if message_date else datetime.now(timezone.utc)

            msg_id = await db.fetch_val(
                insert_message,
                nylas_message_id,
                thread_id,
                sender_email,
                sender_name,
                subject,
                body,
                snippet,
                message_timestamp,
                direction,
                True,  # is_reply
                json.dumps(raw_message),
                grant_id
            )
            
            # Update thread participant
            upsert_participant = """
                INSERT INTO thread_participants (
                    thread_id, email, name, first_message_at, last_message_at, message_count
                ) VALUES ($1, $2, $3, $4, $4, 1)
                ON CONFLICT (thread_id, email) DO UPDATE
                SET last_message_at = EXCLUDED.last_message_at,
                    message_count = thread_participants.message_count + 1,
                    name = COALESCE(thread_participants.name, EXCLUDED.name)
            """
            
            await db.execute(
                upsert_participant,
                thread_id,
                sender_email.lower(),
                sender_name,
                message_timestamp
            )
            
            # Update thread stats
            update_thread = """
                UPDATE email_threads
                SET message_count = message_count + 1,
                    last_message_at = $2,
                    last_reply_at = $2,
                    host_last_sent_at = $2,
                    updated_at = NOW()
                WHERE thread_id = $1
            """
            
            await db.execute(update_thread, thread_id, message_timestamp)
            
            logger.info(f"Stored email message {nylas_message_id} in thread {thread_id}")
            
        except Exception as e:
            logger.error(f"Error storing email message: {e}")
            # Don't fail the webhook processing if storage fails
            pass


def verify_nylas_signature(request_body: bytes, signature: str) -> bool:
    """
    Verify Nylas webhook signature for security.
    
    Args:
        request_body: Raw request body bytes
        signature: X-Nylas-Signature header value
        
    Returns:
        bool: True if signature is valid
    """
    if not NYLAS_WEBHOOK_SECRET:
        logger.warning("NYLAS_WEBHOOK_SECRET not configured, skipping signature verification")
        return True
    
    expected_signature = hmac.new(
        NYLAS_WEBHOOK_SECRET.encode('utf-8'),
        request_body,
        hashlib.sha256
    ).hexdigest()
    
    return hmac.compare_digest(expected_signature, signature)


@router.get("/challenge", status_code=status.HTTP_200_OK, summary="Nylas v3 Webhook Challenge (Legacy)")
async def nylas_webhook_challenge(challenge: str = Query(...)):
    """
    Legacy endpoint - kept for backward compatibility.
    Nylas v3 actually sends challenge to the same URL as events (/events).
    """
    logger.info(f"Responding to Nylas v3 webhook challenge (legacy endpoint): {challenge}")
    return PlainTextResponse(content=challenge)


@router.get("/events", status_code=status.HTTP_200_OK, summary="Nylas v3 Challenge (same URL as events)")
async def nylas_webhook_events_challenge(challenge: Optional[str] = Query(None)):
    """
    Handle Nylas v3 webhook challenge for verification.
    Nylas v3 sends GET request with ?challenge=... to the SAME URL used for events.
    Must return the raw challenge string (not JSON) within 10 seconds.
    """
    if challenge:
        logger.info(f"Responding to Nylas v3 webhook challenge: {challenge}")
        return PlainTextResponse(content=challenge)
    # If someone GETs without a challenge, return 200 anyway
    return PlainTextResponse(content="ok")


@router.post("/events", status_code=status.HTTP_200_OK, summary="Nylas Webhook Events")
async def nylas_webhook_events(
    request: Request,
    background_tasks: BackgroundTasks,
    x_nylas_signature: Optional[str] = Header(None)
):
    """
    Handle Nylas v3 webhook events for email tracking.

    Responds immediately (<1 second) and processes in background to prevent timeouts.

    Supported v3 events:
    - message.created: New message created/received
    - message.updated: Message changed (labels/folder, flags, etc.)
    - message.opened: Email was opened (no longer tracked - disabled for deliverability)
    - message.link_clicked: Link in email was clicked (tracking must be enabled)
    - thread.replied: Someone replied in the thread (tracking must be enabled)
    - message.bounce_detected: Email bounced
    - message.send_success: Scheduled message sent successfully
    - message.send_failed: Scheduled message failed to send
    """
    try:
        # Read body IMMEDIATELY before Nylas disconnects
        body = await request.body()

        # Quick signature verification (fast operation)
        if NYLAS_WEBHOOK_SECRET and x_nylas_signature:
            if not verify_nylas_signature(body, x_nylas_signature):
                logger.warning("Invalid Nylas webhook signature")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid webhook signature"
                )

        # Parse JSON quickly
        data = json.loads(body)

        # Extract event type for logging
        event_type = data.get("type", "unknown")
        event_data = data.get("data", {})
        grant_id = event_data.get("grant_id")

        # Log receipt immediately
        logger.info(f"Nylas webhook received: {event_type} for grant: {grant_id}")

        # Schedule background processing (non-blocking)
        background_tasks.add_task(_process_nylas_webhook_async, data)

        # Return 200 IMMEDIATELY (within <1 second) to prevent Nylas timeout
        return JSONResponse(content={
            "status": "received",
            "event_type": event_type
        })

    except ClientDisconnect:
        # Handle disconnect gracefully - Nylas closed connection before we could read body
        logger.warning("Client disconnected before webhook body could be read")
        return JSONResponse(content={"status": "disconnected"}, status_code=200)
    except json.JSONDecodeError:
        logger.error("Invalid JSON in Nylas webhook")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload"
        )
    except Exception as e:
        logger.exception(f"Error receiving Nylas webhook: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to receive webhook: {str(e)}"
        )


async def _process_nylas_webhook_async(data: dict):
    """
    Process Nylas webhook in background - can take as long as needed.
    This prevents Nylas timeouts while still processing all events.
    """
    try:
        # Extract v3 CloudEvent fields
        event_type = data.get("type")
        event_time = data.get("time")
        event_data = data.get("data", {})
        grant_id = event_data.get("grant_id")
        event_object = event_data.get("object", {})

        logger.info(f"Processing Nylas webhook in background: {event_type} for grant: {grant_id}")

        # Process event using the event processor for deduplication and persistence
        # Convert v3 format to internal format for processor
        internal_event = {
            "type": event_type,
            "time": event_time,
            "grant_id": grant_id,
            "data": event_object
        }

        result = await event_processor.process_webhook_event(internal_event)

        # LAYER 1 DEDUPLICATION: Exit early for duplicate events
        if result.get("duplicate"):
            logger.info(f"[DEDUP-L1] Duplicate event detected: {event_type}, event_id={result.get('event_id')}")
            return

        # Handle specific event types with v3 names
        if result.get("success"):
            # Map v3 events to handlers
            if event_type == "message.created":
                # Check if this is a message we sent or a reply to our thread
                message_id = event_object.get("id")
                thread_id = event_object.get("thread_id")
                
                if message_id:
                    # First check if this is a message we sent
                    pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
                    if pitch_record:
                        await handle_message_sent(event_object)
                    elif thread_id:
                        # Check if this is a reply in one of our threads
                        pitch_in_thread = await pitches_nylas.get_pitch_by_nylas_thread_id(thread_id)
                        if pitch_in_thread:
                            # Extract email content from the webhook payload
                            from_email = (event_object.get("from") or [{}])[0].get("email", "")
                            from_name = (event_object.get("from") or [{}])[0].get("name", "")
                            subject = event_object.get("subject", "")
                            snippet = event_object.get("snippet", "")
                            body = event_object.get("body", "")
                            message_date = event_object.get("date")

                            # CRITICAL: Filter out our own sent messages from being treated as HOST replies
                            # but STILL store them in the database for thread continuity
                            # Query admin_sending_accounts table to get list of system email addresses
                            from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries

                            # IMPORTANT: Check ALL admin accounts (both active and inactive)
                            # Inactive accounts can still send messages and should not be treated as host replies
                            admin_accounts = await admin_account_queries.get_all_admin_accounts()
                            admin_emails = {account['email_address'].lower() for account in admin_accounts}

                            # Also check for noreply@ addresses and known admin domains
                            admin_domains = [
                                '@podcastguestlaunch.com',
                                '@podcastguestonline.com',
                                '@podcastguestoutreach.com',
                                '@podcastguestmedia.com',
                                '@trypodcastguestlaunch.com',
                                '@mypodcastguestlaunch.com'
                            ]

                            is_admin_message = (
                                from_email.lower() in admin_emails or
                                from_email.lower().startswith('noreply@') or
                                any(domain in from_email.lower() for domain in admin_domains)
                            )

                            if is_admin_message:
                                logger.info(f"Admin/system message detected in thread {thread_id} from {from_email} - storing but not treating as host reply")

                                # Get the grant_id for this admin account
                                admin_grant_id = None
                                for account in admin_accounts:
                                    if account['email_address'].lower() == from_email.lower():
                                        admin_grant_id = account.get('nylas_grant_id')
                                        break

                                # Store the admin's follow-up message for thread continuity
                                admin_msg_result = await store_email_message(
                                    nylas_message_id=message_id,
                                    nylas_thread_id=thread_id,
                                    pitch_id=pitch_in_thread['pitch_id'],
                                    campaign_id=pitch_in_thread['campaign_id'],
                                    media_id=pitch_in_thread['media_id'],
                                    sender_email=from_email,
                                    sender_name=from_name,
                                    subject=subject,
                                    snippet=snippet,
                                    body=body,
                                    message_date=message_date,
                                    direction="outbound",  # Admin message is outbound
                                    raw_message=event_object,
                                    grant_id=admin_grant_id or grant_id  # Use admin's grant_id or webhook grant_id
                                )

                                # Don't treat as a host reply - just acknowledge storage
                                return JSONResponse(content={
                                    "status": "stored",
                                    "message": "Admin message stored (not treated as host reply)",
                                    "is_new": admin_msg_result.get('is_new', False)
                                })

                            # This is a REAL reply from a podcast host!
                            logger.info(f"Detected REAL reply in thread {thread_id} for pitch {pitch_in_thread['pitch_id']}")

                            # Log the email content
                            logger.info(f"Reply from: {from_name} <{from_email}>")
                            logger.info(f"Subject: {subject}")
                            logger.info(f"Snippet: {snippet[:200] if snippet else 'No snippet'}")

                            # Update pitch state to replied
                            await pitch_queries.update_pitch_in_db(
                                pitch_in_thread['pitch_id'],
                                {
                                    "pitch_state": "replied",
                                    "reply_bool": True,
                                    "reply_ts": datetime.now(timezone.utc),
                                    "nylas_thread_id": thread_id  # Ensure thread ID is stored
                                }
                            )
                            logger.info(f"Updated pitch {pitch_in_thread['pitch_id']} to 'replied' state")

                            # --- Kill Switch Logic for Scheduled Follow-ups ---
                            pitch_gen_id = pitch_in_thread.get('pitch_gen_id')
                            if pitch_gen_id:
                                from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
                                pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
                                if pitch_gen_record and pitch_gen_record.get('match_id'):
                                    match_id = pitch_gen_record.get('match_id')
                                    logger.info(f"Reply detected for match_id {match_id}. Updating sequence_status for all related pitches.")
                                    await pitch_queries.update_sequence_status_by_match_id(match_id, 'replied')

                            # LAYER 2 DEDUPLICATION: Store message and check if it's new
                            # This prevents duplicate draft generation for the same inbound message
                            # IMPORTANT: Store grant_id so draft generation knows which account to use for replies
                            message_result = await store_email_message(
                                nylas_message_id=message_id,
                                nylas_thread_id=thread_id,
                                pitch_id=pitch_in_thread['pitch_id'],
                                campaign_id=pitch_in_thread['campaign_id'],
                                media_id=pitch_in_thread['media_id'],
                                sender_email=from_email,
                                sender_name=from_name,
                                subject=subject,
                                snippet=snippet,
                                body=body,
                                message_date=message_date,
                                direction="inbound",
                                raw_message=event_object,
                                grant_id=grant_id  # Store the grant_id from webhook - this is the account receiving the email
                            )

                            # Only generate draft if this is a NEW message (not a duplicate webhook)
                            if not message_result.get('is_new'):
                                logger.info(f"[DEDUP-L2] Message {message_id} already exists - skipping draft generation to prevent duplicates")
                                # Still auto-create placement if needed (placement creation is idempotent)
                                # Continue to placement creation below...
                            else:
                                # LAYER 3: Background draft generation for FAST webhook response
                                # Move draft generation to background task to respond within 1-2 seconds
                                logger.info(f"[DRAFT-GEN] Scheduling background draft generation for NEW message {message_id} in thread {thread_id}")

                                # Create background task (non-blocking)
                                asyncio.create_task(
                                    _generate_draft_background(
                                        thread_id=thread_id,
                                        nylas_message_id=message_id,
                                        email_text=body or snippet or "",
                                        subject=subject or "",
                                        sender_email=from_email,
                                        sender_name=from_name
                                    )
                                )

                            # Auto-create placement if one doesn't exist
                            if not pitch_in_thread.get('placement_id'):
                                placement_data = {
                                    "campaign_id": pitch_in_thread['campaign_id'],
                                    "media_id": pitch_in_thread['media_id'],
                                    "pitch_id": pitch_in_thread['pitch_id'],
                                    "current_status": "responded",
                                    "status_ts": datetime.now(timezone.utc),
                                    "system_messages": [{
                                        "timestamp": datetime.now(timezone.utc).isoformat(),
                                        "event": "placement_auto_created",
                                        "message": f"Auto-created from reply by {from_name} <{from_email}>",
                                        "source": "nylas_webhook_reply"
                                    }],
                                    "email_thread": [{
                                        "type": "reply_detected",
                                        "thread_id": thread_id,
                                        "message_id": message_id,
                                        "from": from_email,
                                        "subject": subject,
                                        "snippet": snippet[:200] if snippet else "",
                                        "timestamp": datetime.now(timezone.utc).isoformat()
                                    }]
                                }
                                
                                # Webhook-created placements use created_by = -1 (system)
                                placement = await placement_queries.create_placement_in_db(placement_data, created_by=-1)
                                if placement:
                                    # Update pitch with placement reference (system update)
                                    await pitch_queries.update_pitch_in_db(
                                        pitch_in_thread['pitch_id'],
                                        {"placement_id": placement['placement_id']},
                                        updated_by=-1
                                    )
                                    logger.info(f"Auto-created placement {placement['placement_id']} for reply in thread {thread_id}")

                            # External BookingAssistant removed - using internal booking_reply_assistant instead (lines 377-405)
            elif event_type == "thread.replied":
                # External BookingAssistant removed - using internal booking_reply_assistant instead
                pass
            elif event_type == "message.opened":
                # Open tracking disabled for deliverability - skip processing
                logger.info(f"Ignoring message.opened event - open tracking disabled")
                pass
            elif event_type == "message.link_clicked":
                await handle_link_clicked(event_object)
            elif event_type == "message.bounce_detected":
                await handle_message_bounce_detected(event_object)
            elif event_type == "message.send_success":
                # For scheduled sends only
                await handle_scheduled_send_success(event_object)
            elif event_type == "message.send_failed":
                # For scheduled sends only
                await handle_scheduled_send_failed(event_object)
            # Handle transformed/truncated variants
            elif event_type.endswith(".transformed") or event_type.endswith(".truncated"):
                logger.info(f"Received {event_type} variant, processing base event")
                # You may need to fetch full message if truncated

        logger.info(f"Webhook background processing completed: {event_type}")

    except Exception as e:
        # Log error but don't raise - background task failures shouldn't crash the app
        logger.exception(f"Error processing Nylas webhook in background: {e}")


async def handle_message_sent(event_data: dict):
    """Handle message sent detection via message.created event (v3)."""
    message_id = event_data.get("id")  # v3 uses 'id' not 'message_id'
    thread_id = event_data.get("thread_id")
    
    if not message_id:
        logger.warning("No id in message.created event")
        return
    
    # Find pitch by Nylas message ID
    pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
    
    if pitch_record:
        # Update pitch state to sent
        update_data = {
            "pitch_state": "sent",
            "send_ts": datetime.now(timezone.utc),
            "nylas_thread_id": thread_id
        }
        await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)
        logger.info(f"Updated pitch {pitch_record['pitch_id']} to 'sent' state")
        
        # Update Attio if configured
        try:
            # Get recipient email from 'to' field (v3)
            to_email = (event_data.get("to") or [{}])[0].get("email", "")
            
            # Convert to format expected by Attio integration
            attio_data = {
                "pitch_gen_id": pitch_record.get("pitch_gen_id"),
                "campaign_id": str(pitch_record.get("campaign_id")),
                "media_id": str(pitch_record.get("media_id")),
                "email": to_email,
                "Subject": pitch_record.get("subject_line", "")
            }
            await update_attio_when_email_sent(attio_data)
        except Exception as e:
            logger.warning(f"Failed to update Attio: {e}")
    else:
        logger.warning(f"No pitch found for Nylas message ID: {message_id}")


# Removed handle_message_opened - open tracking disabled for deliverability


async def handle_link_clicked(event_data: dict):
    """Handle message.link_clicked event (v3)."""
    # v3 schema: message_id at top level; link_data is a list with {url, count}
    message_id = event_data.get("message_id")
    link_items = event_data.get("link_data") or []
    link_url = (link_items[0].get("url") if link_items else None)
    
    # Get timestamp from recents array or message_data
    recents = event_data.get("recents") or []
    clicked_at = None
    if recents:
        # Get the most recent click timestamp
        clicked_at = recents[-1].get("timestamp")
    if not clicked_at:
        clicked_at = (event_data.get("message_data") or {}).get("timestamp")
    
    if not message_id:
        return
    
    pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
    
    if pitch_record:
        # Update pitch state to clicked if not already in a more advanced state
        if pitch_record.get("pitch_state") not in ["replied", "clicked"]:
            update_data = {
                "pitch_state": "clicked",
                "clicked_ts": datetime.fromtimestamp(clicked_at, timezone.utc) if clicked_at else datetime.now(timezone.utc)
            }
            await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)
            logger.info(f"Updated pitch {pitch_record['pitch_id']} to 'clicked' state (link: {link_url})")


# DEPRECATED: External BookingAssistant integration - now using internal booking_reply_assistant
# This function and related helpers below are kept for reference but are no longer used
# The internal system (booking_reply_assistant) handles draft generation at lines 377-405

# async def handle_thread_replied(event_data: dict, grant_id: str):
#     """Handle thread.replied event (v3) with BookingAssistant integration."""
#     pass


async def handle_message_bounce_detected(event_data: dict):
    """Handle message.bounce_detected event (v3)."""
    # v3 bounce structure has origin object with original message details
    origin = event_data.get("origin", {})
    message_id = origin.get("id")  # Provider ID of the original message
    bounce_type = event_data.get("type", "hard_bounce")
    bounce_reason = event_data.get("bounce_reason", "")
    bounced_recipients = origin.get("to", [])
    
    if not message_id:
        # Try to match by recipient email if no message ID
        if bounced_recipients:
            recipient_email = bounced_recipients[0].get("email", "").lower()
            # Get recent pitch to this email
            recent_pitches = await pitches_nylas.get_recent_pitches_by_recipient_email(
                recipient_email, days_back=7
            )
            if recent_pitches:
                pitch_record = recent_pitches[0]
            else:
                logger.warning(f"No pitch found for bounced email: {recipient_email}")
                return
        else:
            logger.warning("No message ID or recipients in bounce event")
            return
    else:
        pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
    
    if pitch_record:
        # Update pitch state to bounced
        update_data = {
            "pitch_state": "bounced",
            "bounce_type": bounce_type,
            "bounce_reason": bounce_reason,
            "bounced_ts": datetime.now(timezone.utc)
        }
        await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)
        logger.warning(f"Pitch {pitch_record['pitch_id']} bounced: {bounce_type} - {bounce_reason}")

        # ========================================================================
        # CHECKPOINT #4: Update contact_status for future prevention
        # Based on: podcast_contact_verifier.md v2.5 - Phase 6
        # ========================================================================
        # Update contact_status table to mark email as undeliverable
        # This prevents future sends to this email at Checkpoints #2 and #3
        recipient_email = pitch_record.get('recipient_email') or ''

        if recipient_email:
            # Parse out primary email if comma-separated
            # Note: recipient_email is stored as simple TEXT (no RFC 5322 formatting)
            # Format: "email@domain.com" or "email1@domain.com, email2@domain.com"
            primary_email = recipient_email.split(',')[0].strip().lower()

            from podcast_outreach.database.connection import get_db_pool
            pool = await get_db_pool()

            # Determine if hard or soft bounce
            is_hard_bounce = bounce_type in ('hard_bounce', 'invalid_email', 'does_not_exist')

            async with pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO contact_status (
                        email,
                        status,
                        verification_status,
                        is_deliverable,
                        do_not_contact,
                        last_bounce_reason,
                        bounce_count,
                        hard_bounce_count,
                        soft_bounce_count,
                        updated_at
                    ) VALUES (
                        $1, 'bounced', 'undeliverable', FALSE, $2, $3, 1, $4, $5, NOW()
                    )
                    ON CONFLICT (email) DO UPDATE
                    SET
                        status = 'bounced',
                        verification_status = 'undeliverable',
                        is_deliverable = FALSE,
                        do_not_contact = CASE WHEN $2 THEN TRUE ELSE contact_status.do_not_contact END,
                        last_bounce_reason = $3,
                        bounce_count = contact_status.bounce_count + 1,
                        hard_bounce_count = contact_status.hard_bounce_count + $4,
                        soft_bounce_count = contact_status.soft_bounce_count + $5,
                        updated_at = NOW()
                """,
                    primary_email,
                    is_hard_bounce,  # do_not_contact if hard bounce
                    bounce_reason,
                    1 if is_hard_bounce else 0,  # hard_bounce_count
                    0 if is_hard_bounce else 1   # soft_bounce_count
                )

                logger.info(
                    f"Updated contact_status for {primary_email}: "
                    f"marked as undeliverable ({bounce_type})"
                )
        # ========================================================================


# DEPRECATED: External BookingAssistant helper functions - no longer used
# The internal booking_reply_assistant handles all draft generation
# These functions are kept commented for reference only

# async def store_email_classification(...): pass
# async def store_email_draft(...): pass
# async def handle_booking_confirmation(...): pass
# async def handle_rejection(...): pass
# async def handle_question(...): pass
# async def handle_followup(...): pass
# async def create_review_task(...): pass
# async def count_campaign_rejections(...): pass
# async def update_contact_status(...): pass


async def handle_scheduled_send_success(event_data: dict):
    """Handle message.send_success event for scheduled sends (v3)."""
    message_id = event_data.get("id")
    thread_id = event_data.get("thread_id")
    
    if not message_id:
        logger.warning("No message_id in message.send_success event")
        return
    
    # Find pitch by Nylas message ID
    pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
    
    if pitch_record:
        # Update pitch state to sent
        update_data = {
            "pitch_state": "sent",
            "send_ts": datetime.now(timezone.utc),
            "nylas_thread_id": thread_id
        }
        await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)
        logger.info(f"Scheduled pitch {pitch_record['pitch_id']} successfully sent")


async def handle_scheduled_send_failed(event_data: dict):
    """Handle message.send_failed event for scheduled sends (v3)."""
    message_id = event_data.get("id")
    error_message = event_data.get("error_message") or event_data.get("reason")
    
    if not message_id:
        logger.warning("No message_id in message.send_failed event")
        return
    
    # Find pitch by Nylas message ID
    pitch_record = await pitches_nylas.get_pitch_by_nylas_message_id(message_id)
    
    if pitch_record:
        # Update pitch state to failed
        update_data = {
            "pitch_state": "failed",
            "error_message": error_message,
            "failed_ts": datetime.now(timezone.utc)
        }
        await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)
        logger.error(f"Scheduled pitch {pitch_record['pitch_id']} failed to send: {error_message}")
        
        # Create review task for failed send
        await create_review_task({
            "task_type": "send_failed",
            "related_id": pitch_record['pitch_id'],
            "campaign_id": pitch_record['campaign_id'],
            "priority": "high",
            "notes": f"Scheduled send failed: {error_message}"
        })


async def store_email_message(
    nylas_message_id: str,
    nylas_thread_id: str,
    pitch_id: int,
    campaign_id: str,
    media_id: int,
    sender_email: str,
    sender_name: str,
    subject: str,
    snippet: str,
    body: str,
    message_date: Optional[int],
    direction: str,
    raw_message: dict,
    grant_id: Optional[str] = None
) -> dict:
    """
    Store email message content in the database.
    This function ensures email content is stored for thread tracking.

    Args:
        grant_id: The Nylas grant_id that received this message (for inbound) or sent it (for outbound)

    Returns:
        dict: {
            'is_new': bool,  # True if message was newly created, False if already existed
            'thread_id': int,
            'message_id': int or None
        }
    """
    result = {
        'is_new': False,
        'thread_id': None,
        'message_id': None
    }

    try:
        async with get_db_async() as db:
            # First ensure thread exists
            thread_check = """
                SELECT thread_id FROM email_threads
                WHERE nylas_thread_id = $1
            """
            thread = await db.fetch_one(thread_check, nylas_thread_id)

            if not thread:
                # Create thread record
                create_thread = """
                    INSERT INTO email_threads (
                        nylas_thread_id, pitch_id, campaign_id, media_id,
                        subject, thread_status, created_at
                    )
                    VALUES ($1, $2, $3, $4, $5, 'active', NOW())
                    RETURNING thread_id
                """
                thread = await db.fetch_one(
                    create_thread,
                    nylas_thread_id, pitch_id, campaign_id,
                    media_id, subject
                )

            thread_id = thread["thread_id"]
            result['thread_id'] = thread_id

            # Check if message already exists
            msg_check = """
                SELECT message_id FROM email_messages
                WHERE nylas_message_id = $1
            """
            existing = await db.fetch_one(msg_check, nylas_message_id)

            if not existing:
                # Store the message with grant_id
                insert_msg = """
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, sender_email, sender_name,
                        subject, body_text, snippet, message_date,
                        direction, is_reply, raw_message, grant_id, folder
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                    RETURNING message_id
                """

                msg_timestamp = datetime.fromtimestamp(
                    message_date, timezone.utc
                ) if message_date else datetime.now(timezone.utc)

                message_row = await db.fetch_one(
                    insert_msg,
                    nylas_message_id, thread_id, sender_email, sender_name,
                    subject, body or snippet, snippet, msg_timestamp,
                    direction, "Re:" in (subject or ""), json.dumps(raw_message), grant_id, 'inbox'
                )

                result['is_new'] = True
                result['message_id'] = message_row['message_id']

                logger.info(f"Stored NEW email message {nylas_message_id} (message_id={result['message_id']}) in thread {nylas_thread_id}")

                # Update thread stats
                update_thread = """
                    UPDATE email_threads
                    SET last_message_at = $2,
                        message_count = COALESCE(message_count, 0) + 1,
                        last_reply_at = CASE WHEN $3 = 'inbound' THEN $2 ELSE last_reply_at END,
                        updated_at = NOW()
                    WHERE thread_id = $1
                """
                await db.execute(update_thread, thread_id, msg_timestamp, direction)

                logger.info(f"Updated thread stats for thread {thread_id}")
            else:
                result['is_new'] = False
                result['message_id'] = existing['message_id']
                logger.info(f"Message {nylas_message_id} already exists in database (message_id={result['message_id']}) - DUPLICATE DETECTED")

            return result

    except Exception as e:
        logger.error(f"Error storing email message: {e}")
        # Return error state but don't fail the webhook
        return result


async def _generate_draft_background(
    thread_id: str,
    nylas_message_id: str,
    email_text: str,
    subject: str,
    sender_email: str,
    sender_name: str
):
    """
    Background task for generating AI draft replies.
    Runs asynchronously to allow fast webhook response (< 2 seconds).

    This function runs in the background and does NOT block the webhook response.
    Any errors here are logged but do not affect webhook processing.

    Args:
        thread_id: Nylas thread ID
        nylas_message_id: The inbound message that triggered this draft
        email_text: Email body content
        subject: Email subject
        sender_email: Sender's email address
        sender_name: Sender's name
    """
    try:
        logger.info(f"[DRAFT-BG] Starting background draft generation for message {nylas_message_id} in thread {thread_id}")

        start_time = datetime.now(timezone.utc)

        draft_result = await booking_reply_assistant.generate_reply_draft(
            nylas_thread_id=thread_id,
            email_text=email_text,
            subject=subject,
            sender_email=sender_email,
            sender_name=sender_name
        )

        elapsed_time = (datetime.now(timezone.utc) - start_time).total_seconds()

        if draft_result.get("status") == "success":
            classification = draft_result.get('classification')

            logger.info(
                f"[DRAFT-BG] ✅ AI draft generated successfully in {elapsed_time:.2f}s. "
                f"Thread: {thread_id}, Message: {nylas_message_id}, "
                f"Classification: {classification}, "
                f"Draft ID: {draft_result.get('draft_id')}"
            )

            # Update email_threads with AI classification
            if classification:
                try:
                    async with get_db_async() as db:
                        await db.execute("""
                            UPDATE email_threads
                            SET classification = $1,
                                updated_at = NOW()
                            WHERE nylas_thread_id = $2
                        """, classification, thread_id)

                        logger.info(f"[DRAFT-BG] Updated thread {thread_id} with classification: {classification}")

                        # If classified as Pay-to-Play, flag the media as paid-to-play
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
                                    f"[DRAFT-BG] 💰 Automatically marked media {media_info['media_id']} "
                                    f"('{media_info['media_name']}') as paid-to-play based on AI classification"
                                )
                            else:
                                logger.warning(
                                    f"[DRAFT-BG] Pay-to-Play classification detected but no media_id found for thread {thread_id}"
                                )

                except Exception as class_error:
                    logger.error(f"[DRAFT-BG] Failed to update classification for thread {thread_id}: {class_error}")
                    # Don't fail draft generation if classification update fails
        elif draft_result.get("status") == "skipped":
            logger.info(
                f"[DRAFT-BG] ⏭️  Draft generation skipped for thread {thread_id}: "
                f"{draft_result.get('reason')}"
            )
        else:
            logger.warning(
                f"[DRAFT-BG] ⚠️  Draft generation had issues for thread {thread_id}: "
                f"Status={draft_result.get('status')}, "
                f"Error={draft_result.get('error')}, "
                f"Elapsed: {elapsed_time:.2f}s"
            )

    except Exception as draft_error:
        # Background task errors should not affect webhook processing
        # Just log the error for monitoring
        logger.error(
            f"[DRAFT-BG] ❌ Error in background draft generation for thread {thread_id}: {draft_error}",
            exc_info=True
        )


@router.get("/health", status_code=status.HTTP_200_OK, summary="Webhook Health Check")
async def webhook_health():
    """Health check endpoint for Nylas webhooks."""
    return {
        "status": "healthy",
        "webhook_type": "nylas",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }