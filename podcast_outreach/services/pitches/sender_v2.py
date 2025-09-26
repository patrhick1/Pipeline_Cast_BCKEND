# podcast_outreach/services/pitches/sender_v2.py

"""
Enhanced pitch sender service that supports both Nylas and Instantly.
This version allows gradual migration from Instantly to Nylas.
"""

import json
import logging
from typing import Any, Dict, Optional, List, Tuple
import uuid
from datetime import datetime, timezone
import asyncio
from enum import Enum

# Project imports
from podcast_outreach.logging_config import get_logger
from podcast_outreach.integrations.instantly import InstantlyAPIClient
from podcast_outreach.integrations.nylas import NylasAPIClient
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries
from podcast_outreach.services.scheduler.scheduling_utils import schedule_next_pitch_in_sequence

logger = get_logger(__name__)


class EmailProvider(Enum):
    """Supported email providers."""
    INSTANTLY = "instantly"
    NYLAS = "nylas"


class PitchSenderServiceV2:
    """
    Enhanced pitch sender that supports multiple email providers.
    Allows campaigns to use either Instantly or Nylas for sending.
    """
    
    def __init__(self):
        self.instantly_client = InstantlyAPIClient()
        self.nylas_clients = {}  # Cache of Nylas clients by grant_id
        logger.info("PitchSenderServiceV2 initialized with multi-provider support")
    
    def _get_nylas_client(self, grant_id: str) -> NylasAPIClient:
        """Get or create a Nylas client for a specific grant ID."""
        if grant_id not in self.nylas_clients:
            self.nylas_clients[grant_id] = NylasAPIClient(grant_id=grant_id)
        return self.nylas_clients[grant_id]

    async def _determine_nylas_grant_id(self,
                                      campaign_data: Dict[str, Any],
                                      current_user: Optional[Dict[str, Any]] = None) -> Optional[Any]:
        """
        Determine which Nylas grant ID to use for sending.

        For admin/staff sending for paid_premium clients:
        - Select from the admin sending accounts pool

        For all other cases:
        - Use the campaign's configured grant_id

        Args:
            campaign_data: Campaign information
            current_user: Current user context (optional)

        Returns:
            Either a string grant_id or a dict with admin account info, or None
        """
        # Check if we should use an admin sending account
        use_admin_account = False

        if current_user:
            user_role = current_user.get('role')

            # Check if user is admin or staff
            if user_role in ['admin', 'staff']:
                # Get the client's plan type
                person_id = campaign_data.get('person_id')
                if person_id:
                    client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
                    if client_profile and client_profile.get('plan_type') == 'paid_premium':
                        use_admin_account = True
                        logger.info(f"Admin/staff {current_user.get('email')} sending for premium client")

        if use_admin_account:
            # Get an available admin sending account
            admin_account = await admin_account_queries.get_available_admin_sending_account()
            if admin_account:
                # Return the full account object so we can track usage
                return admin_account
            else:
                logger.warning("No available admin sending accounts, falling back to campaign grant_id")
                # Fall back to campaign's grant_id if no admin accounts available
                return campaign_data.get('nylas_grant_id')

        # Default: Use the campaign's grant_id
        return campaign_data.get('nylas_grant_id')
    
    async def send_pitch(self, pitch_gen_id: int, current_user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Send a pitch using the appropriate email provider.
        
        Args:
            pitch_gen_id: ID of the pitch generation to send
            
        Returns:
            Dict with success status and details
        """
        logger.info(f"Attempting to send pitch generation {pitch_gen_id}")
        result = {"success": False, "message": "Failed to send pitch.", "provider": None}
        
        try:
            # Get pitch generation details
            pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
            if not pitch_gen:
                result["message"] = f"Pitch generation {pitch_gen_id} not found."
                return result
            
            if not pitch_gen.get('send_ready_bool'):
                result["message"] = f"Pitch generation {pitch_gen_id} is not marked as send-ready."
                return result
            
            # Get related data
            campaign_id = pitch_gen['campaign_id']
            media_id = pitch_gen['media_id']
            
            campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
            media_data = await media_queries.get_media_by_id_from_db(media_id)
            
            if not campaign_data or not media_data:
                result["message"] = "Related campaign or media data not found."
                return result
            
            # Determine email provider
            # For admin/staff users sending for premium clients, always use Nylas
            if current_user and current_user.get('role') in ['admin', 'staff']:
                person_id = campaign_data.get('person_id')
                if person_id:
                    client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
                    if client_profile and client_profile.get('plan_type') == 'paid_premium':
                        # Override to use Nylas for admin sending
                        email_provider = EmailProvider.NYLAS
                        logger.info(f"Overriding email provider to Nylas for admin sending to premium client")
                    else:
                        email_provider = EmailProvider(campaign_data.get('email_provider', 'instantly'))
                else:
                    email_provider = EmailProvider(campaign_data.get('email_provider', 'instantly'))
            else:
                email_provider = EmailProvider(campaign_data.get('email_provider', 'instantly'))

            result["provider"] = email_provider.value
            
            # Get or create pitch record
            pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(pitch_gen_id)
            if not pitch_record:
                # Create new pitch record with recipient email from media
                pitch_data = {
                    "campaign_id": campaign_id,
                    "media_id": media_id,
                    "pitch_gen_id": pitch_gen_id,
                    "subject_line": self._generate_subject_line(pitch_gen, campaign_data, media_data),
                    "body_snippet": (pitch_gen.get('final_text') or pitch_gen.get('draft_text'))[:500],
                    "pitch_state": "draft",
                    "email_provider": email_provider.value,
                    "created_by": "system",
                    "recipient_email": media_data.get('contact_email')  # Copy from media by default
                }
                pitch_record = await pitch_queries.create_pitch_in_db(pitch_data)
            
            # Send using appropriate provider
            if email_provider == EmailProvider.NYLAS:
                result = await self._send_via_nylas(
                    pitch_gen, pitch_record, campaign_data, media_data, current_user
                )
            else:
                result = await self._send_via_instantly(
                    pitch_gen, pitch_record, campaign_data, media_data
                )
            
        except Exception as e:
            logger.exception(f"Error sending pitch {pitch_gen_id}: {e}")
            result["message"] = f"Failed to send pitch: {str(e)}"
        
        return result
    
    async def _send_via_nylas(self,
                             pitch_gen: Dict[str, Any],
                             pitch_record: Dict[str, Any],
                             campaign_data: Dict[str, Any],
                             media_data: Dict[str, Any],
                             current_user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Send pitch using Nylas to all available emails."""
        result = {"success": False, "message": "", "provider": "nylas", "sent_to": [], "failed": []}
        admin_account_used = None
        sender_email = None  # Initialize sender_email
        sender_name = None   # Initialize sender_name

        # Determine which Nylas grant ID to use
        grant_id = await self._determine_nylas_grant_id(
            campaign_data, current_user
        )

        if isinstance(grant_id, dict):
            # Admin account was selected
            admin_account_used = grant_id
            grant_id = admin_account_used['nylas_grant_id']
            sender_email = admin_account_used['email_address']  # Set sender_email from admin account
            sender_name = admin_account_used.get('sending_name', admin_account_used['email_address'])  # Set sender_name
            logger.info(f"Using admin sending account: {sender_email}")
        else:
            # Using campaign's own Nylas grant
            # Try to get email from campaign_email_accounts table or use a default
            try:
                from podcast_outreach.database.connection import get_db_async
                async with get_db_async() as db:
                    # Try to get email from campaign_email_accounts
                    email_account = await db.fetch_one(
                        """
                        SELECT email_address, display_name
                        FROM campaign_email_accounts
                        WHERE campaign_id = $1 AND nylas_grant_id = $2
                        LIMIT 1
                        """,
                        campaign_data.get('campaign_id'),
                        grant_id
                    )
                    if email_account:
                        sender_email = email_account['email_address']
                        sender_name = email_account.get('display_name', email_account['email_address'])
                        logger.info(f"Using campaign email account: {sender_email}")
                    else:
                        # Fallback - use campaign name or a default
                        sender_email = campaign_data.get('campaign_email') or f"noreply@{campaign_data.get('campaign_id', 'system')}.podcastguestlaunch.com"
                        sender_name = campaign_data.get('campaign_name', 'Podcast Guest Launch')
                        logger.warning(f"No campaign email found, using fallback: {sender_email}")
            except Exception as e:
                logger.warning(f"Error getting campaign email: {e}, using fallback")
                sender_email = f"noreply@{campaign_data.get('campaign_id', 'system')}.podcastguestlaunch.com"
                sender_name = campaign_data.get('campaign_name', 'Podcast Guest Launch')

        if not grant_id:
            result["message"] = "No Nylas grant ID available for sending"
            return result
        
        # Get recipient email - prefer pitch record's recipient_email, fallback to media contact_email
        recipient_email = pitch_record.get('recipient_email') or media_data.get('contact_email')
        if not recipient_email:
            result["message"] = f"No recipient email found for pitch {pitch_record.get('pitch_id')} or media {media_data.get('media_id')}"
            return result
        
        # Parse multiple emails if comma-separated
        email_list = [e.strip() for e in recipient_email.split(',') if e.strip()]
        if not email_list:
            result["message"] = f"No valid email addresses found for media {media_data.get('media_id')}"
            return result
        
        # Log if we have multiple emails
        if len(email_list) > 1:
            logger.info(f"Found {len(email_list)} emails for media {media_data.get('media_id')}: {email_list}")
        
        # Prepare email content
        subject = pitch_record.get('subject_line')
        body = pitch_gen.get('final_text') or pitch_gen.get('draft_text')
        
        # Add tracking headers
        custom_headers = {
            "X-PGL-Campaign-ID": str(campaign_data.get('campaign_id')),
            "X-PGL-Media-ID": str(media_data.get('media_id')),
            "X-PGL-Pitch-Gen-ID": str(pitch_gen.get('pitch_gen_id')),
            "X-PGL-Pitch-ID": str(pitch_record.get('pitch_id'))
        }
        
        # Get host name
        host_names = media_data.get('host_names', [])
        host_name = host_names[0] if host_names else None
        
        # Generate tracking label for this campaign
        campaign_name = campaign_data.get('campaign_name', 'unknown')
        tracking_label = f"campaign-{campaign_data.get('campaign_id')}-{campaign_name}"
        
        # Send email with comprehensive tracking using v3 API
        nylas_client = self._get_nylas_client(grant_id)
        
        # Convert body to proper HTML if needed
        if not body.strip().startswith('<'):
            body = f"<html><body>{body.replace(chr(10), '<br>')}</body></html>"
        elif '<html>' not in body.lower():
            body = f"<html><body>{body}</body></html>"
        
        # Check if this is a follow-up that should reply to its parent
        thread_id = None
        reply_to_message_id = None
        
        if pitch_gen.get('parent_pitch_gen_id'):
            # This is a follow-up - get the parent pitch info for threading
            parent_pitch_gen_id = pitch_gen['parent_pitch_gen_id']
            parent_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(parent_pitch_gen_id)
            
            if parent_pitch_record:
                # Get the message ID and thread ID from parent
                reply_to_message_id = parent_pitch_record.get('nylas_message_id')
                thread_id = parent_pitch_record.get('nylas_thread_id')
                
                if reply_to_message_id:
                    logger.info(f"Follow-up will reply to parent message {reply_to_message_id} in thread {thread_id}")
                    # Adjust subject for reply format if not already done
                    if not subject.startswith("Re:"):
                        subject = f"Re: {subject}"
                else:
                    logger.warning(f"Parent pitch {parent_pitch_gen_id} has no message ID - sending as new thread")
        
        # Send to ALL emails in the list
        message_ids = []
        any_success = False
        
        for email in email_list:
            try:
                # Use v3 send method directly (no draft creation)
                send_result = nylas_client.send_email_v3(
                    to_emails=[email],
                    subject=subject,
                    body=body,
                    thread_id=thread_id,  # Include thread_id if this is a follow-up
                    reply_to_message_id=reply_to_message_id,  # Make it a reply to parent
                    tracking=False,  # Disabled for better deliverability
                    track_opens=False,  # Open tracking disabled to improve deliverability
                    track_links=True  # Keep link tracking for engagement metrics
                )
                
                message_id = send_result.get("id") or send_result.get("message_id")
                message_ids.append(message_id)
                result["sent_to"].append(email)
                any_success = True
                
                # Store the thread_id from response if this is an initial pitch
                if not thread_id and send_result.get("thread_id"):
                    thread_id = send_result.get("thread_id")
                
                logger.info(f"Successfully sent to {email}. Message ID: {message_id}, Thread ID: {thread_id}")
                
            except Exception as e:
                logger.error(f"Failed to send to {email} via Nylas v3: {e}")
                result["failed"].append({"email": email, "error": str(e)})
        
        if any_success:
            # Update pitch record with tracking info and all emails used
            # Store all emails that were successfully sent to
            successful_emails = ', '.join(result["sent_to"])

            update_data = {
                "send_ts": datetime.now(timezone.utc),
                "pitch_state": "sent",
                "nylas_message_id": message_ids[0] if message_ids else None,  # Store first message ID
                "nylas_thread_id": thread_id,  # Store thread_id from response or parent
                "nylas_draft_id": None,
                "tracking_label": tracking_label,
                "send_status": "sent",
                "recipient_email": successful_emails  # Store all successful emails
            }
            await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)

            # Record usage if admin account was used
            if admin_account_used:
                await admin_account_queries.record_admin_account_send(admin_account_used['id'])
                logger.info(f"Recorded send for admin account {admin_account_used['id']}")

            # --- SAVE TO EMAIL_MESSAGES TABLE ---
            # This is crucial for inbox functionality and proper tracking
            if message_ids and thread_id:
                try:
                    from podcast_outreach.database.connection import get_db_async
                    import uuid

                    async with get_db_async() as db:
                        # First ensure thread exists in email_threads table
                        thread_record = await db.fetch_one(
                            "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                            thread_id
                        )

                        if not thread_record:
                            # Create new thread
                            all_participants = result["sent_to"] + [sender_email]
                            insert_result = await db.fetch_one(
                                """
                                INSERT INTO email_threads (
                                    nylas_thread_id, subject, participant_emails,
                                    message_count, last_message_at, thread_status,
                                    pitch_id, campaign_id, created_at, updated_at
                                ) VALUES ($1, $2, $3, 1, NOW(), 'active', $4, $5, NOW(), NOW())
                                RETURNING thread_id
                                """,
                                thread_id,
                                subject,
                                all_participants,
                                pitch_record.get('pitch_id'),
                                campaign_data.get('campaign_id')
                            )
                            internal_thread_id = insert_result["thread_id"] if insert_result else None
                            logger.info(f"Created new email_thread {internal_thread_id} for nylas_thread_id {thread_id}")
                        else:
                            internal_thread_id = thread_record["thread_id"]
                            # Update existing thread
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
                            logger.info(f"Updated existing email_thread {internal_thread_id}")

                        if internal_thread_id:
                            # Save the sent message to email_messages table
                            # This is what was missing and causing the issue!
                            await db.execute(
                                """
                                INSERT INTO email_messages (
                                    nylas_message_id, thread_id, sender_email, sender_name,
                                    recipient_emails, cc_emails, bcc_emails, subject,
                                    body_html, body_text, snippet, message_date, direction,
                                    is_reply, grant_id, folder, unread, starred
                                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, NOW(),
                                         'outbound', $12, $13, 'sent', false, false)
                                ON CONFLICT (nylas_message_id) DO NOTHING
                                """,
                                message_ids[0],  # Primary message ID
                                internal_thread_id,
                                sender_email,
                                sender_name,
                                result["sent_to"],  # recipient_emails as array
                                [],  # cc_emails
                                [],  # bcc_emails
                                subject,
                                body,  # body_html
                                body,  # body_text (could be improved with HTML-to-text)
                                body[:200] if body else '',  # snippet
                                pitch_gen.get('pitch_type') != 'initial',  # is_reply
                                grant_id  # The Nylas grant_id used
                            )
                            logger.info(f"Successfully saved sent message {message_ids[0]} to email_messages table")
                        else:
                            logger.error(f"Failed to get internal_thread_id for saving message to email_messages")

                except Exception as e:
                    # Don't fail the whole send operation if saving to email_messages fails
                    logger.error(f"Failed to save sent message to email_messages table: {e}")
                    # But log it prominently so it can be fixed
                    logger.error(f"Message {message_ids[0]} was sent but not saved to database!")
            # --- END: SAVE TO EMAIL_MESSAGES TABLE ---

            # --- NEW: Schedule next follow-up if this was the initial pitch ---
            if pitch_gen.get('pitch_type') == 'initial':
                logger.info(f"Initial pitch {pitch_record['pitch_id']} sent. Attempting to schedule next follow-up.")
                await schedule_next_pitch_in_sequence(
                    match_id=pitch_gen['match_id'],
                    current_sequence_number=pitch_gen['sequence_number'],
                    last_send_time=update_data['send_ts']
                )
            # --- END NEW ---
            
            result["success"] = True
            result["message"] = f"Pitch sent via Nylas to {len(result['sent_to'])} email(s)"
            if result["failed"]:
                result["message"] += f", failed for {len(result['failed'])} email(s)"
            result["nylas_message_ids"] = message_ids
            
            logger.info(f"Pitch {pitch_record['pitch_id']} sent via Nylas to {len(result['sent_to'])} recipients")
        else:
            result["message"] = f"Failed to send to all {len(email_list)} email(s)"
            logger.error(result["message"])
        
        return result
    
    async def _send_via_instantly(self,
                                pitch_gen: Dict[str, Any],
                                pitch_record: Dict[str, Any],
                                campaign_data: Dict[str, Any],
                                media_data: Dict[str, Any]) -> Dict[str, Any]:
        """Send pitch using Instantly to all available emails."""
        result = {"success": False, "message": "", "provider": "instantly", "sent_to": [], "failed": []}
        
        instantly_campaign_id = campaign_data.get('instantly_campaign_id')
        if not instantly_campaign_id:
            result["message"] = f"Instantly Campaign ID not found for campaign {campaign_data.get('campaign_id')}"
            return result
        
        # Get recipient email - prefer pitch record's recipient_email, fallback to media contact_email
        recipient_email = pitch_record.get('recipient_email') or media_data.get('contact_email')
        if not recipient_email:
            result["message"] = f"No recipient email found for pitch {pitch_record.get('pitch_id')} or media {media_data.get('media_id')}"
            return result
        
        email_list = [e.strip() for e in recipient_email.split(',') if e.strip()]
        if not email_list:
            result["message"] = f"No valid email addresses found for media {media_data.get('media_id')}"
            return result
        
        # Log if we have multiple emails
        if len(email_list) > 1:
            logger.info(f"Found {len(email_list)} emails for media {media_data.get('media_id')}: {email_list}")
        
        # Send to ALL emails in the list
        lead_ids = []
        any_success = False
        
        for email in email_list:
            # Prepare Instantly API data for this specific email
            api_data = await self._prepare_instantly_api_data(
                campaign_data, media_data, pitch_gen, pitch_record, email
            )
            
            logger.info(f"Sending pitch {pitch_gen.get('pitch_gen_id')} to Instantly for {email}...")
            
            try:
                response_data = await asyncio.to_thread(self.instantly_client.add_lead_v2, api_data)
                
                if response_data and response_data.get('id'):
                    lead_id = response_data['id']
                    lead_ids.append(lead_id)
                    result["sent_to"].append(email)
                    any_success = True
                    
                    logger.info(f"Successfully sent to {email}. Lead ID: {lead_id}")
                else:
                    error_msg = f"Instantly API did not return a lead ID for {email}"
                    logger.error(error_msg)
                    result["failed"].append({"email": email, "error": error_msg})
                    
            except Exception as e:
                error_msg = f"Instantly API error for {email}: {str(e)}"
                logger.error(error_msg)
                result["failed"].append({"email": email, "error": str(e)})
        
        if any_success:
            # Update pitch record with all successful emails
            successful_emails = ', '.join(result["sent_to"])
            
            update_data = {
                "send_ts": datetime.now(timezone.utc),
                "pitch_state": "sent",
                "instantly_lead_id": lead_ids[0] if lead_ids else None,  # Store first lead ID
                "recipient_email": successful_emails  # Store all successful emails
            }
            await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)

            # --- NEW: Schedule next follow-up if this was the initial pitch ---
            if pitch_gen.get('pitch_type') == 'initial':
                logger.info(f"Initial pitch {pitch_record['pitch_id']} sent. Attempting to schedule next follow-up.")
                await schedule_next_pitch_in_sequence(
                    match_id=pitch_gen['match_id'],
                    current_sequence_number=pitch_gen['sequence_number'],
                    last_send_time=datetime.now(timezone.utc)
                )
            # --- END NEW ---
            
            result["success"] = True
            result["message"] = f"Pitch sent via Instantly to {len(result['sent_to'])} email(s)"
            if result["failed"]:
                result["message"] += f", failed for {len(result['failed'])} email(s)"
            result["instantly_lead_ids"] = lead_ids
            
            logger.info(f"Pitch {pitch_record['pitch_id']} sent via Instantly to {len(result['sent_to'])} recipients")
        else:
            result["message"] = f"Failed to send to all {len(email_list)} email(s)"
            logger.error(result["message"])
        
        return result
    
    async def _prepare_instantly_api_data(self,
                                       campaign_data: Dict[str, Any],
                                       media_data: Dict[str, Any],
                                       pitch_gen_data: Dict[str, Any],
                                       pitch_data: Dict[str, Any],
                                       recipient_email: str) -> Dict[str, Any]:
        """Prepare data for Instantly API (original implementation)."""
        instantly_campaign_id = campaign_data.get('instantly_campaign_id')
        client_name = campaign_data.get('campaign_name')
        podcast_name = media_data.get('name')
        host_name = media_data.get('host_names', [''])[0] if media_data.get('host_names') else ''
        subject_line = pitch_data.get('subject_line') or "No Subject"
        pitch_body = pitch_gen_data.get('final_text') or pitch_gen_data.get('draft_text')
        
        custom_variables = {
            "Client_Name": client_name,
            "Subject": subject_line,
            "pitch_gen_id": pitch_gen_data.get('pitch_gen_id'),
            "campaign_id": str(campaign_data.get('campaign_id')),
            "media_id": media_data.get('media_id')
        }
        
        data = {
            "campaign": instantly_campaign_id,
            "skip_if_in_campaign": True,
            "email": recipient_email,
            "first_name": host_name,
            "company_name": podcast_name,
            "personalization": pitch_body,
            "verify_leads_for_lead_finder": True,
            "verify_leads_on_import": True,
            "custom_variables": custom_variables
        }
        
        return data
    
    def _generate_subject_line(self,
                             pitch_gen: Dict[str, Any],
                             campaign_data: Dict[str, Any],
                             media_data: Dict[str, Any]) -> str:
        """Generate a subject line if not already present."""
        # You can implement custom subject line generation logic here
        # For now, use a simple template
        client_name = campaign_data.get('campaign_name', 'Guest')
        podcast_name = media_data.get('name', 'your podcast')
        
        return f"{client_name} - Perfect Guest for {podcast_name}"
    
    async def record_response(self,
                            lead_id: Optional[str] = None,
                            message_id: Optional[str] = None,
                            response_type: str = "replied",
                            timestamp: Optional[datetime] = None,
                            content_snippet: Optional[str] = None) -> Dict[str, Any]:
        """
        Record an email response for either Instantly or Nylas.
        
        Args:
            lead_id: Instantly lead ID
            message_id: Nylas message ID
            response_type: Type of response (opened, replied, clicked)
            timestamp: When the response occurred
            content_snippet: Preview of response content
            
        Returns:
            Dict with processing results
        """
        if not timestamp:
            timestamp = datetime.now(timezone.utc)
        
        result = {"success": False, "message": "Failed to record response."}
        
        try:
            # Find the pitch record
            pitch_record = None
            
            if lead_id:
                pitch_record = await pitch_queries.get_pitch_by_instantly_lead_id(lead_id)
            elif message_id:
                pitch_record = await pitch_queries.get_pitch_by_nylas_message_id(message_id)
            
            if not pitch_record:
                result["message"] = f"No pitch record found for lead_id={lead_id}, message_id={message_id}"
                logger.warning(result["message"])
                return result
            
            # Update pitch based on response type
            pitch_id = pitch_record['pitch_id']
            update_data = {}
            
            if response_type == 'opened':
                update_data['pitch_state'] = 'opened'
                update_data['opened_ts'] = timestamp
            elif response_type == 'replied':
                update_data['pitch_state'] = 'replied'
                update_data['reply_bool'] = True
                update_data['reply_ts'] = timestamp
            elif response_type == 'clicked':
                update_data['pitch_state'] = 'clicked'
                update_data['clicked_ts'] = timestamp
            elif response_type == 'bounced':
                update_data['pitch_state'] = 'bounced'
                update_data['bounced_ts'] = timestamp
            else:
                result["message"] = f"Unknown response type: {response_type}"
                return result
            
            updated_pitch = await pitch_queries.update_pitch_in_db(pitch_id, update_data)
            
            if updated_pitch:
                result["success"] = True
                result["message"] = f"Pitch {pitch_id} updated with {response_type} status"
                result["pitch_id"] = pitch_id
                logger.info(result["message"])
            else:
                result["message"] = f"Failed to update pitch {pitch_id} in database"
                
        except Exception as e:
            logger.exception(f"Error recording response: {e}")
            result["message"] = f"Failed to record response: {str(e)}"
        
        return result


# Singleton instance for backward compatibility
pitch_sender_service = PitchSenderServiceV2()