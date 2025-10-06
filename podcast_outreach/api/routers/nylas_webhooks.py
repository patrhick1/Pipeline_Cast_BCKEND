# podcast_outreach/api/routers/nylas_webhooks.py

from fastapi import APIRouter, Request, HTTPException, status, Header, Query
from fastapi.responses import JSONResponse, PlainTextResponse
import logging
import hmac
import hashlib
from datetime import datetime, timezone
from typing import Optional
import json

from podcast_outreach.services.email.monitor import NylasEmailMonitor
from podcast_outreach.services.events.processor import event_processor
from podcast_outreach.services.inbox.booking_assistant import BookingAssistantService, map_classification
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
    x_nylas_signature: Optional[str] = Header(None)
):
    """
    Handle Nylas v3 webhook events for email tracking.
    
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
        # Get raw body for signature verification
        body = await request.body()
        
        # Verify signature if configured
        if NYLAS_WEBHOOK_SECRET and x_nylas_signature:
            if not verify_nylas_signature(body, x_nylas_signature):
                logger.warning("Invalid Nylas webhook signature")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid webhook signature"
                )
        
        # Parse JSON - Nylas v3 uses CloudEvents format (single event per webhook)
        data = json.loads(body)
        
        # Extract v3 CloudEvent fields
        event_type = data.get("type")  # e.g., "message.opened", "thread.replied"
        event_time = data.get("time")
        event_data = data.get("data", {})
        grant_id = event_data.get("grant_id")
        event_object = event_data.get("object", {})
        
        logger.info(f"Processing Nylas v3 webhook event: {event_type} for grant: {grant_id}")
        
        # Process event using the event processor for deduplication and persistence
        # Convert v3 format to internal format for processor
        internal_event = {
            "type": event_type,
            "time": event_time,
            "grant_id": grant_id,
            "data": event_object
        }
        
        result = await event_processor.process_webhook_event(internal_event)
        
        if result.get("duplicate"):
            return JSONResponse(content={
                "status": "duplicate",
                "message": "Event already processed"
            })
        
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

                            admin_accounts = await admin_account_queries.get_active_admin_accounts()
                            admin_emails = {account['email_address'].lower() for account in admin_accounts}

                            # Also check for noreply@ addresses (fallback sender)
                            is_admin_message = (
                                from_email.lower() in admin_emails or
                                from_email.lower().startswith('noreply@') or
                                '@podcastguestlaunch.com' in from_email.lower()  # Fallback domain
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
                                await store_email_message(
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
                                    "message": "Admin message stored (not treated as host reply)"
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

                            # --- NEW: Kill Switch Logic for Scheduled Follow-ups ---
                            pitch_gen_id = pitch_in_thread.get('pitch_gen_id')
                            if pitch_gen_id:
                                from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
                                pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
                                if pitch_gen_record and pitch_gen_record.get('match_id'):
                                    match_id = pitch_gen_record.get('match_id')
                                    logger.info(f"Reply detected for match_id {match_id}. Updating sequence_status for all related pitches.")
                                    await pitch_queries.update_sequence_status_by_match_id(match_id, 'replied')
                            # --- END NEW ---
                            
                            # Store the email content in the database
                            await store_email_message(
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
                                raw_message=event_object
                            )
                            
                            # Auto-create placement if one doesn't exist
                            if not pitch_in_thread.get('placement_id'):
                                placement_data = {
                                    "campaign_id": pitch_in_thread['campaign_id'],
                                    "media_id": pitch_in_thread['media_id'],
                                    "pitch_id": pitch_in_thread['pitch_id'],
                                    "current_status": "in_discussion",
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
                                
                                placement = await placement_queries.create_placement_in_db(placement_data)
                                if placement:
                                    # Update pitch with placement reference
                                    await pitch_queries.update_pitch_in_db(
                                        pitch_in_thread['pitch_id'],
                                        {"placement_id": placement['placement_id']}
                                    )
                                    logger.info(f"Auto-created placement {placement['placement_id']} for reply in thread {thread_id}")
                            
                            # If we have grant_id, also process through BookingAssistant for classification
                            if grant_id:
                                await handle_thread_replied(event_object, grant_id)
            elif event_type == "thread.replied":
                await handle_thread_replied(event_object, grant_id)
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
        
        return JSONResponse(content={
            "status": "success",
            "event_type": event_type,
            "processed": result.get("success", False)
        })
        
    except json.JSONDecodeError:
        logger.error("Invalid JSON in Nylas webhook")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload"
        )
    except Exception as e:
        logger.exception(f"Error processing Nylas webhook: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process webhook: {str(e)}"
        )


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


async def handle_thread_replied(event_data: dict, grant_id: str):
    """Handle thread.replied event (v3) with BookingAssistant integration."""
    
    # v3 thread.replied sends the reply message_id, not a thread object
    # When called from message.created, the ID is in 'id' field
    # When called from thread.replied, it's in 'message_id' field
    reply_message_id = event_data.get("message_id") or event_data.get("id")
    
    if not reply_message_id:
        logger.warning("No message_id in thread.replied event")
        return
    
    # Get the reply message details using the grant_id
    monitor = NylasEmailMonitor(grant_id=grant_id)
    reply_message = monitor.nylas_client.get_message(reply_message_id)
    
    if not reply_message:
        logger.warning(f"Could not fetch reply message: {reply_message_id}")
        return
    
    # Get thread_id from the reply message
    thread_id = reply_message.get("thread_id")
    
    # Find the original pitch using thread_id
    pitch_record = await pitches_nylas.get_pitch_by_nylas_thread_id(thread_id)
    
    if not pitch_record:
        logger.warning(f"No pitch found for thread ID: {thread_id}")
        return
    
    original_message_id = pitch_record.get("nylas_message_id")
    
    # Process through BookingAssistant
    booking_assistant = BookingAssistantService()
    classification_result = await booking_assistant.process_email({
        "email_text": reply_message.get("snippet", ""),
        "subject": reply_message.get("subject", ""),
        "sender_email": reply_message.get("from", [{}])[0].get("email", ""),
        "sender_name": reply_message.get("from", [{}])[0].get("name", ""),
        "thread_id": thread_id,
        "message_id": reply_message_id
    })
    
    # Store classification in database
    await store_email_classification(
        message_id=reply_message_id,
        thread_id=thread_id,
        classification_result=classification_result
    )
    
    # Map classification to action
    classification = classification_result.get("classification")
    mapped_action = map_classification(classification)
    
    # Execute automated actions based on classification
    if mapped_action == "podcast_booking":
        await handle_booking_confirmation(pitch_record, reply_message, classification_result)
    elif mapped_action == "rejection":
        await handle_rejection(pitch_record, reply_message, classification_result)
    elif mapped_action == "question":
        await handle_question(pitch_record, reply_message, classification_result)
    elif mapped_action == "guest_followup":
        await handle_followup(pitch_record, reply_message, classification_result)
    elif mapped_action == "scheduling":
        # Treat scheduling requests as questions that need human response
        await handle_question(pitch_record, reply_message, classification_result)
    elif mapped_action in ["unknown", "other", "general"]:
        # For unknown/unclear emails, create a review task
        logger.info(f"Unknown/unclear classification for pitch {pitch_record['pitch_id']}: {classification}")
        await create_review_task({
            "task_type": "review_unclear_reply",
            "related_id": pitch_record['pitch_id'],
            "campaign_id": pitch_record['campaign_id'],
            "priority": "normal",
            "notes": f"Unclear reply from {reply_message.get('from', [{}])[0].get('email', '')}. Classification: {classification}"
        })
    else:
        logger.warning(f"Unhandled classification action: {mapped_action} for pitch {pitch_record['pitch_id']}")
    
    # Continue with existing reply processing for placement creation
    result = await monitor.process_reply(reply_message)
    
    if result.get("success"):
        logger.info(f"Processed reply via webhook: {result}")
        
        # Update Attio
        try:
            attio_data = {
                "pitch_gen_id": pitch_record.get("pitch_gen_id"),
                "campaign_id": str(pitch_record.get("campaign_id")),
                "media_id": str(pitch_record.get("media_id")),
                "email": reply_message.get("from", [{}])[0].get("email", ""),
                "reply_text_snippet": reply_message.get("snippet", "")
            }
            await update_correspondent_on_attio(attio_data)
        except Exception as e:
            logger.warning(f"Failed to update Attio for reply: {e}")
    else:
        logger.warning(f"Failed to process reply: {result}")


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
        
        # You might want to update the media record to mark the email as invalid
        # This prevents future pitches to this email


async def store_email_classification(
    message_id: str,
    thread_id: str,
    classification_result: Dict[str, Any]
):
    """Store email classification results in database."""
    
    async with get_db_async() as db:
        query = """
            INSERT INTO email_classifications (
                message_id, thread_id, sender_email, sender_name,
                subject, classification, confidence_score,
                draft_generated, booking_assistant_session_id,
                raw_response, processed_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, NOW())
            ON CONFLICT (message_id) DO UPDATE SET
                classification = EXCLUDED.classification,
                confidence_score = EXCLUDED.confidence_score,
                processed_at = NOW()
        """
        
        await db.execute(
            query,
            message_id,
            thread_id,
            classification_result.get("sender_email"),
            classification_result.get("sender_name"),
            classification_result.get("subject"),
            classification_result.get("classification"),
            classification_result.get("confidence", 0.0),
            classification_result.get("draft") is not None,
            classification_result.get("session_id"),
            json.dumps(classification_result.get("raw_response", {}))
        )
        
        # Store draft if generated
        if classification_result.get("draft"):
            await store_email_draft(
                thread_id=thread_id,
                message_id=message_id,
                draft_content=classification_result["draft"],
                context=classification_result.get("relevant_threads", [])
            )


async def store_email_draft(
    thread_id: str,
    message_id: str,
    draft_content: str,
    context: list = None,
    pitch_id: int = None,
    campaign_id: str = None
):
    """Store AI-generated email draft."""
    
    async with get_db_async() as db:
        query = """
            INSERT INTO email_drafts (
                thread_id, message_id, draft_content,
                context, pitch_id, campaign_id,
                status, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, 'pending', NOW())
            RETURNING draft_id
        """
        
        draft_id = await db.fetch_val(
            query,
            thread_id,
            message_id,
            draft_content,
            json.dumps(context or []),
            pitch_id,
            campaign_id
        )
        
        return draft_id


async def handle_booking_confirmation(
    pitch_record: Dict[str, Any],
    reply_message: Dict[str, Any],
    classification_result: Dict[str, Any]
):
    """Handle emails classified as booking confirmations."""
    
    logger.info(f"Processing booking confirmation for pitch {pitch_record['pitch_id']}")
    
    # Check if placement already exists
    existing_placement = await placement_queries.get_placement_by_id(
        pitch_record.get('placement_id')
    ) if pitch_record.get('placement_id') else None
    
    if existing_placement:
        logger.info(f"Placement already exists for pitch {pitch_record['pitch_id']}")
        # Update existing placement with new information
        # Append to system_messages array
        existing_system_messages = existing_placement.get('system_messages', [])
        existing_system_messages.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": "status_updated",
            "message": f"Scheduling discussion via email classification: {classification_result.get('classification')}",
            "source": "nylas_webhook_booking_assistant"
        })
        await placement_queries.update_placement_in_db(
            existing_placement['placement_id'],
            {
                "current_status": "scheduling",
                "system_messages": existing_system_messages
            }
        )
        return existing_placement
    
    # Build email thread
    monitor = NylasEmailMonitor()
    email_thread = await monitor._build_email_thread(pitch_record, reply_message)
    
    # Create new placement
    placement_data = {
        "campaign_id": pitch_record['campaign_id'],
        "media_id": pitch_record['media_id'],
        "pitch_id": pitch_record['pitch_id'],
        "current_status": "scheduling",
        "status_ts": datetime.now(timezone.utc),
        "system_messages": [{
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": "placement_auto_created",
            "message": f"Auto-created from email classification: {classification_result.get('classification')}",
            "source": "nylas_webhook_booking_assistant"
        }],
        "email_thread": email_thread,
        "outreach_topic": pitch_record.get('body_snippet', '')[:200]  # First 200 chars
    }
    
    placement = await placement_queries.create_placement_in_db(placement_data)
    
    # Update pitch with placement_id
    await pitch_queries.update_pitch_in_db(
        pitch_record['pitch_id'],
        {
            "placement_id": placement['placement_id'],
            "pitch_state": "booked",
            "reply_bool": True,
            "reply_ts": datetime.now(timezone.utc)
        }
    )
    
    # Create status history entry
    await placement_service.create_status_history(
        placement_id=placement['placement_id'],
        old_status=None,
        new_status="scheduling",
        changed_by="BookingAssistant"
    )
    
    # Create review task for human verification
    await create_review_task({
        "task_type": "verify_booking",
        "related_id": placement['placement_id'],
        "campaign_id": pitch_record['campaign_id'],
        "notes": f"Please verify auto-created booking from {reply_message.get('from', [{}])[0].get('email', '')}"
    })
    
    logger.info(f"Created placement {placement['placement_id']} for pitch {pitch_record['pitch_id']}")
    return placement


async def handle_rejection(
    pitch_record: Dict[str, Any],
    reply_message: Dict[str, Any],
    classification_result: Dict[str, Any]
):
    """Handle emails classified as rejections."""
    
    logger.info(f"Processing rejection for pitch {pitch_record['pitch_id']}")
    
    # Update pitch status
    await pitch_queries.update_pitch_in_db(
        pitch_record['pitch_id'],
        {
            "pitch_state": "rejected",
            "reply_bool": True,
            "reply_ts": datetime.now(timezone.utc)
        }
    )
    
    # Check if we should stop the campaign
    campaign_id = pitch_record['campaign_id']
    
    # Count rejections for this campaign
    rejection_count = await count_campaign_rejections(campaign_id)
    
    if rejection_count >= 5:  # Threshold for auto-stopping
        # Create review task instead of auto-stopping
        await create_review_task({
            "task_type": "high_rejection_rate",
            "related_id": campaign_id,
            "campaign_id": campaign_id,
            "notes": f"Campaign has {rejection_count} rejections. Consider pausing or adjusting strategy."
        })
    
    # Update contact status to prevent future outreach
    media_record = await media_queries.get_media_by_id_from_db(pitch_record['media_id'])
    if media_record and media_record.get('contact_email'):
        await update_contact_status(
            email=media_record['contact_email'],
            status="do_not_contact",
            reason=f"Rejected outreach: {classification_result.get('classification')}"
        )
    
    logger.info(f"Marked pitch {pitch_record['pitch_id']} as rejected")


async def handle_question(
    pitch_record: Dict[str, Any],
    reply_message: Dict[str, Any],
    classification_result: Dict[str, Any]
):
    """Handle emails classified as questions needing human response."""
    
    logger.info(f"Processing question for pitch {pitch_record['pitch_id']}")
    
    # Update pitch status
    await pitch_queries.update_pitch_in_db(
        pitch_record['pitch_id'],
        {
            "pitch_state": "needs_response",
            "reply_bool": True,
            "reply_ts": datetime.now(timezone.utc)
        }
    )
    
    # Store the AI-generated draft if available
    draft_id = None
    if classification_result.get("draft"):
        draft_id = await store_email_draft(
            thread_id=reply_message.get("thread_id"),
            message_id=reply_message.get("id"),
            draft_content=classification_result["draft"],
            pitch_id=pitch_record['pitch_id'],
            campaign_id=str(pitch_record['campaign_id'])
        )
    
    # Create high-priority review task
    await create_review_task({
        "task_type": "respond_to_question",
        "related_id": pitch_record['pitch_id'],
        "campaign_id": pitch_record['campaign_id'],
        "priority": "high",
        "notes": f"Question from {reply_message.get('from', [{}])[0].get('email', '')}. "
                 f"Draft available: {'Yes' if draft_id else 'No'}"
    })
    
    logger.info(f"Created review task for question on pitch {pitch_record['pitch_id']}")


async def handle_followup(
    pitch_record: Dict[str, Any],
    reply_message: Dict[str, Any],
    classification_result: Dict[str, Any]
):
    """Handle emails classified as follow-ups from guests."""
    
    logger.info(f"Processing follow-up for pitch {pitch_record['pitch_id']}")
    
    # Update pitch status
    await pitch_queries.update_pitch_in_db(
        pitch_record['pitch_id'],
        {
            "pitch_state": "followup_received",
            "reply_bool": True,
            "reply_ts": datetime.now(timezone.utc)
        }
    )
    
    # Store the AI-generated draft if available
    if classification_result.get("draft"):
        await store_email_draft(
            thread_id=reply_message.get("thread_id"),
            message_id=reply_message.get("id"),
            draft_content=classification_result["draft"],
            pitch_id=pitch_record['pitch_id'],
            campaign_id=str(pitch_record['campaign_id'])
        )
    
    logger.info(f"Processed follow-up for pitch {pitch_record['pitch_id']}")





async def create_review_task(task_data: Dict[str, Any]):
    """Create a review task for human verification."""
    
    async with get_db_async() as db:
        query = """
            INSERT INTO review_tasks (
                task_type, related_id, campaign_id,
                priority, notes, status, created_at
            ) VALUES ($1, $2, $3, $4, $5, 'pending', NOW())
            RETURNING task_id
        """
        
        task_id = await db.fetch_val(
            query,
            task_data['task_type'],
            str(task_data['related_id']),
            str(task_data.get('campaign_id')),
            task_data.get('priority', 'normal'),
            task_data.get('notes', '')
        )
        
        logger.info(f"Created review task {task_id}: {task_data['task_type']}")
        return task_id


async def count_campaign_rejections(campaign_id: str) -> int:
    """Count number of rejections for a campaign."""
    
    async with get_db_async() as db:
        query = """
            SELECT COUNT(*) 
            FROM pitches 
            WHERE campaign_id = $1::uuid 
            AND pitch_state = 'rejected'
        """
        
        count = await db.fetch_val(query, campaign_id)
        return count or 0


async def update_contact_status(email: str, status: str, reason: str):
    """Update contact status in media table."""
    
    async with get_db_async() as db:
        query = """
            UPDATE media 
            SET contact_status = $2,
                contact_status_reason = $3,
                updated_at = NOW()
            WHERE LOWER(contact_email) = LOWER($1)
        """
        
        await db.execute(query, email, status, reason)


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
    raw_message: dict
):
    """
    Store email message content in the database.
    This function ensures email content is stored for thread tracking.
    """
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
            
            # Check if message already exists
            msg_check = """
                SELECT message_id FROM email_messages 
                WHERE nylas_message_id = $1
            """
            existing = await db.fetch_one(msg_check, nylas_message_id)
            
            if not existing:
                # Store the message
                insert_msg = """
                    INSERT INTO email_messages (
                        nylas_message_id, thread_id, sender_email, sender_name,
                        subject, body_text, snippet, message_date, 
                        direction, is_reply, raw_message
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                """
                
                msg_timestamp = datetime.fromtimestamp(
                    message_date, timezone.utc
                ) if message_date else datetime.now(timezone.utc)
                
                await db.execute(
                    insert_msg,
                    nylas_message_id, thread_id, sender_email, sender_name,
                    subject, body or snippet, snippet, msg_timestamp,
                    direction, "Re:" in (subject or ""), json.dumps(raw_message)
                )
                
                logger.info(f"Stored email message {nylas_message_id} in thread {nylas_thread_id}")
                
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
                logger.info(f"Message {nylas_message_id} already exists in database")
            
    except Exception as e:
        logger.error(f"Error storing email message: {e}")
        # Don't fail the webhook processing if storage fails
        pass


@router.get("/health", status_code=status.HTTP_200_OK, summary="Webhook Health Check")
async def webhook_health():
    """Health check endpoint for Nylas webhooks."""
    return {
        "status": "healthy",
        "webhook_type": "nylas",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }