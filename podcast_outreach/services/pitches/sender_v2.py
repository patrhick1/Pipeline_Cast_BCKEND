# podcast_outreach/services/pitches/sender_v2.py

"""
Pitch sender service using Nylas for email delivery.
Supports both admin sending accounts and campaign-specific Gmail connections.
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
from podcast_outreach.integrations.nylas import NylasAPIClient
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries
from podcast_outreach.services.scheduler.scheduling_utils import schedule_next_pitch_in_sequence, schedule_all_remaining_followups

logger = get_logger(__name__)


class EmailProvider(Enum):
    """Supported email providers."""
    NYLAS = "nylas"


class PitchSenderServiceV2:
    """
    Pitch sender service using Nylas for email delivery.
    Requires campaigns to have a connected Gmail account via Nylas.
    """

    def __init__(self):
        self.nylas_clients = {}  # Cache of Nylas clients by grant_id
        logger.info("PitchSenderServiceV2 initialized with Nylas support")
    
    def _get_nylas_client(self, grant_id: str) -> NylasAPIClient:
        """Get or create a Nylas client for a specific grant ID."""
        if grant_id not in self.nylas_clients:
            self.nylas_clients[grant_id] = NylasAPIClient(grant_id=grant_id)
        return self.nylas_clients[grant_id]

    async def _get_parent_grant_id(self, parent_pitch_gen_id: int) -> Optional[str]:
        """
        Get the grant_id that was used to send the parent pitch.
        This ensures follow-ups use the SAME sender email for thread consistency.

        Args:
            parent_pitch_gen_id: The pitch_gen_id of the parent pitch

        Returns:
            The grant_id used to send the parent, or None if not found
        """
        # Get parent pitch record
        parent_pitch = await pitch_queries.get_pitch_by_pitch_gen_id(parent_pitch_gen_id)
        if not parent_pitch or not parent_pitch.get('nylas_message_id'):
            logger.warning(f"Parent pitch_gen_id {parent_pitch_gen_id} has no nylas_message_id")
            return None

        # Look up the grant_id from email_messages table
        from podcast_outreach.database.connection import get_db_async
        async with get_db_async() as db:
            query = """
            SELECT grant_id FROM email_messages
            WHERE nylas_message_id = $1
            LIMIT 1
            """
            result = await db.fetch_one(query, parent_pitch['nylas_message_id'])

            if result and result.get('grant_id'):
                logger.info(f"Found parent's grant_id: {result['grant_id']}")
                return result['grant_id']
            else:
                logger.warning(f"No grant_id found in email_messages for nylas_message_id: {parent_pitch['nylas_message_id']}")
                return None

    async def _determine_nylas_grant_id(self,
                                      campaign_data: Dict[str, Any],
                                      current_user: Optional[Dict[str, Any]] = None,
                                      pitch_gen: Optional[Dict[str, Any]] = None) -> Optional[Any]:
        """
        Determine which Nylas grant ID to use for sending.

        Priority order:
        1. If follow-up: Use SAME grant_id as parent (for thread consistency)
        2. If paid_premium client: Use admin sending account
        3. Otherwise: Use campaign's configured grant_id

        Args:
            campaign_data: Campaign information
            current_user: Current user context (optional, only used for logging)
            pitch_gen: Pitch generation data (optional, used to check for parent)

        Returns:
            Either a string grant_id or a dict with admin account info, or None
        """
        # HIGHEST PRIORITY: If this is a follow-up, use parent's SAME grant_id
        # This ensures all emails in a thread come from the same sender email
        if pitch_gen and pitch_gen.get('parent_pitch_gen_id'):
            parent_grant_id = await self._get_parent_grant_id(pitch_gen['parent_pitch_gen_id'])
            if parent_grant_id:
                logger.info(f"Follow-up: Reusing parent's grant_id for thread consistency")
                # Check if this grant_id belongs to an admin account
                admin_account = await admin_account_queries.get_admin_account_by_grant_id(parent_grant_id)
                if admin_account:
                    logger.info(f"Follow-up using admin account: {admin_account['email_address']}")
                    return admin_account  # Return full admin account dict
                else:
                    # Check if it's a campaign account (include inactive for thread consistency)
                    from podcast_outreach.database.queries import campaign_email_accounts as cea_queries
                    campaign_account = await cea_queries.get_campaign_account_by_grant_id(
                        campaign_data.get('campaign_id'),
                        parent_grant_id,
                        include_inactive=True  # Allow inactive accounts for follow-ups
                    )
                    if campaign_account:
                        logger.info(f"Follow-up using campaign account: {campaign_account['email_address']} "
                                   f"(active={campaign_account.get('is_active')})")
                        return campaign_account
                    else:
                        logger.warning(f"Follow-up: Parent grant_id {parent_grant_id} not found in any account pool")
                        return parent_grant_id  # Fallback to string grant_id
            else:
                logger.warning(f"Follow-up: Could not find parent's grant_id, falling back to normal logic")

        # Check plan type for premium clients
        person_id = campaign_data.get('person_id')
        if person_id:
            client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
            if client_profile and client_profile.get('plan_type') == 'paid_premium':
                # Premium client - ALWAYS use admin account (manual or automated)
                admin_account = await admin_account_queries.get_available_admin_sending_account()
                if admin_account:
                    sender_context = current_user.get('email') if current_user else 'automated'
                    logger.info(f"Using admin account for premium client (sent by: {sender_context})")
                    return admin_account
                else:
                    logger.warning("No available admin sending accounts for premium client, falling back to campaign email accounts")
                    # Fall back to campaign's email accounts with rotation
                    from podcast_outreach.database.queries import campaign_email_accounts as cea_queries

                    account = await cea_queries.get_available_campaign_account(campaign_data.get('campaign_id'))
                    if account:
                        logger.info(f"Fallback: Using campaign account {account['email_address']}")
                        return account
                    logger.error(f"No available campaign accounts for campaign {campaign_data.get('campaign_id')}")
                    return None

        # Default: Use rotation for free/basic plans
        from podcast_outreach.database.queries import campaign_email_accounts as cea_queries

        account = await cea_queries.get_available_campaign_account(campaign_data.get('campaign_id'))
        if account:
            logger.info(f"Using campaign account (rotation): {account['email_address']} "
                       f"(sends today: {account['current_daily_sends']}/{account['daily_send_limit']})")
            return account  # Return full dict (like admin accounts)
        else:
            logger.error(f"No available campaign accounts with capacity for campaign {campaign_data.get('campaign_id')}")
            return None
    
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
            # Always use Nylas
            email_provider = EmailProvider.NYLAS
            result["provider"] = "nylas"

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
                    "email_provider": "nylas",
                    "recipient_email": media_data.get('contact_email')  # Copy from media by default
                }
                # System-created pitches use created_by = -1 (system)
                pitch_record = await pitch_queries.create_pitch_in_db(pitch_data, created_by=-1)

            # Send via Nylas
            result = await self._send_via_nylas(
                pitch_gen, pitch_record, campaign_data, media_data, current_user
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
            campaign_data, current_user, pitch_gen
        )

        # Check immediately if no grant_id available (all accounts at capacity)
        if not grant_id:
            result["message"] = "No sending accounts available - all accounts at daily capacity limit"
            result["no_accounts_available"] = True
            result["should_retry"] = True  # This is a retryable condition, not a permanent failure
            # Note: This should rarely happen due to pre-flight checks in smart_sender.py (lines 126-172)
            # If it does occur, it's likely a race condition and should be retried
            logger.warning(
                f"Cannot send pitch {pitch_record.get('pitch_id')} - no available sending accounts. "
                f"Pre-flight check may have missed this (race condition). Pitch will be retried."
            )
            return result

        if isinstance(grant_id, dict):
            # Account dict was returned (admin or campaign account)
            account_used = grant_id

            # Check if it's an admin account (has 'sending_name') or campaign account (has 'display_name')
            if 'sending_name' in account_used:
                # Admin account
                admin_account_used = account_used
                grant_id = admin_account_used['nylas_grant_id']
                sender_email = admin_account_used['email_address']
                sender_name = admin_account_used.get('sending_name', admin_account_used['email_address'])
                logger.info(f"Using admin sending account: {sender_email}")
            else:
                # Campaign account
                grant_id = account_used['nylas_grant_id']
                sender_email = account_used['email_address']
                sender_name = account_used.get('display_name') or account_used['email_address']
                logger.info(f"Using campaign email account: {sender_email}")
        elif isinstance(grant_id, str):
            # Legacy: string grant_id returned (shouldn't happen after rotation changes)
            logger.warning(f"Received string grant_id (legacy path), attempting lookup...")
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
                        logger.info(f"Using campaign email account (legacy lookup): {sender_email}")
                    else:
                        # Fallback - use campaign name or a default
                        sender_email = campaign_data.get('campaign_email') or f"noreply@{campaign_data.get('campaign_id', 'system')}.podcastguestlaunch.com"
                        sender_name = campaign_data.get('campaign_name', 'Podcast Guest Launch')
                        logger.warning(f"No campaign email found, using fallback: {sender_email}")
            except Exception as e:
                logger.warning(f"Error getting campaign email: {e}, using fallback")
                sender_email = f"noreply@{campaign_data.get('campaign_id', 'system')}.podcastguestlaunch.com"
                sender_name = campaign_data.get('campaign_name', 'Podcast Guest Launch')
        else:
            # Unexpected grant_id type (defensive programming)
            result["message"] = f"Invalid grant_id type: {type(grant_id)}. Expected dict or str."
            logger.error(f"Unexpected grant_id type for pitch {pitch_record.get('pitch_id')}: {type(grant_id)}")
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

        # ========================================================================
        # CHECKPOINT #3: Pre-Send Verification Gate (CACHE-ONLY)
        # Based on: podcast_contact_verifier.md v2.5 - Phase 4
        # ========================================================================
        # Check ALL emails in contact_status table (cache-only, no inline verification)
        # This is the final gate before sending to ensure emails are still deliverable
        try:
            # Check if email verification is enabled
            from podcast_outreach.services.verification.email_verifier import VERIFICATION_ENABLED

            if not VERIFICATION_ENABLED:
                # Bypass verification - proceed with all emails
                logger.info(
                    f"Email verification DISABLED - bypassing pre-send checks for pitch {pitch_record.get('pitch_id')} "
                    f"proceeding with {len(email_list)} email(s): {email_list}"
                )
            else:
                # Perform verification checks
                from podcast_outreach.database.connection import get_db_pool
                pool = await get_db_pool()

                verified_to_send = []
                undeliverable_emails = []
                pending_verification_emails = []

                async with pool.acquire() as conn:
                    for email in email_list:
                        email_lower = email.lower()
                        email_check = await conn.fetchrow("""
                            SELECT
                                is_deliverable,
                                verification_status,
                                do_not_contact,
                                status,
                                verification_checked_at
                            FROM contact_status
                            WHERE email = $1
                        """, email_lower)

                        if not email_check:
                            # Email not in cache - could be:
                            # 1. Legacy pitch created before email verification feature
                            # 2. New pitch with verification still pending

                            # Check if this is a LEGACY pitch (created before verification system)
                            # by checking pitch creation date against verification feature rollout
                            pitch_created_at = pitch_record.get('created_at')

                            # Import rollout date and config from centralized config
                            from podcast_outreach.services.verification.email_verifier import (
                                VERIFICATION_FEATURE_ROLLOUT_DATE,
                                VERIFY_LEGACY_PITCHES_INLINE,
                                EmailVerificationService
                            )

                            if pitch_created_at and pitch_created_at < VERIFICATION_FEATURE_ROLLOUT_DATE:
                                # LEGACY PITCH: Decide whether to verify inline or bypass
                                if VERIFY_LEGACY_PITCHES_INLINE:
                                    # Just-in-time inline verification for legacy pitch
                                    # This populates contact_status table for future use
                                    logger.info(
                                        f"Pre-send: {email_lower} is LEGACY (created {pitch_created_at.date()}), "
                                        f"performing just-in-time verification (pitch_id: {pitch_record.get('pitch_id')})"
                                    )

                                    try:
                                        verifier = EmailVerificationService()
                                        is_valid, verification_info = await verifier.verify_email(
                                            email_lower,
                                            verification_mode='inline'  # Real-time verification
                                        )

                                        # CRITICAL: Verify that contact_status record was actually created
                                        # This prevents the bug where API error returns True but doesn't store data
                                        verification_check = await conn.fetchrow("""
                                            SELECT verification_status, is_deliverable
                                            FROM contact_status
                                            WHERE email = $1
                                        """, email_lower)

                                        if not verification_check:
                                            # BUG: Verification claimed success but no record was created
                                            logger.error(
                                                f"Pre-send: CRITICAL BUG - Inline verification for {email_lower} "
                                                f"returned but NO contact_status record exists. Marking as pending for retry."
                                            )
                                            pending_verification_emails.append(email_lower)
                                        elif is_valid:
                                            verified_to_send.append(email_lower)
                                            logger.info(
                                                f"Pre-send: Legacy email {email_lower} verified inline ✓ "
                                                f"(status: {verification_info.get('status')}) - added to contact_status"
                                            )
                                        else:
                                            undeliverable_emails.append(email_lower)
                                            logger.warning(
                                                f"Pre-send: Legacy email {email_lower} failed verification ✗ "
                                                f"(reason: {verification_info.get('reason')})"
                                            )
                                    except Exception as verify_error:
                                        # If verification fails unexpectedly, log but allow send (fail-open for legacy)
                                        logger.error(
                                            f"Pre-send: Error verifying legacy email {email_lower}: {verify_error}. "
                                            f"Allowing send (fail-open for legacy data)"
                                        )
                                        verified_to_send.append(email_lower)
                                else:
                                    # Legacy bypass mode (original behavior)
                                    logger.info(
                                        f"Pre-send: {email_lower} is LEGACY (created {pitch_created_at.date()}), "
                                        f"bypassing verification (VERIFY_LEGACY_PITCHES_INLINE=false) "
                                        f"(pitch_id: {pitch_record.get('pitch_id')})"
                                    )
                                    verified_to_send.append(email_lower)
                            else:
                                # NEW PITCH: Email not in cache - perform inline verification
                                logger.info(
                                    f"Pre-send: {email_lower} is NEW pitch (created {pitch_created_at}) "
                                    f"but not in cache - performing INLINE verification "
                                    f"(pitch_id: {pitch_record.get('pitch_id')})"
                                )

                                try:
                                    verifier = EmailVerificationService()
                                    is_valid, verification_info = await verifier.verify_email(
                                        email_lower,
                                        verification_mode='inline'  # Real-time verification
                                    )

                                    # CRITICAL: Verify that contact_status record was actually created
                                    # This prevents the bug where API error returns True but doesn't store data
                                    verification_check = await conn.fetchrow("""
                                        SELECT verification_status, is_deliverable
                                        FROM contact_status
                                        WHERE email = $1
                                    """, email_lower)

                                    if not verification_check:
                                        # BUG: Verification claimed success but no record was created
                                        logger.error(
                                            f"Pre-send: CRITICAL BUG - Inline verification for {email_lower} "
                                            f"returned but NO contact_status record exists. Marking as pending for retry."
                                        )
                                        pending_verification_emails.append(email_lower)
                                    elif is_valid:
                                        verified_to_send.append(email_lower)
                                        logger.info(
                                            f"Pre-send: NEW pitch email {email_lower} verified inline ✓ "
                                            f"(status: {verification_info.get('status')}) - added to contact_status"
                                        )
                                    else:
                                        undeliverable_emails.append(email_lower)
                                        logger.warning(
                                            f"Pre-send: NEW pitch email {email_lower} failed inline verification ✗ "
                                            f"(reason: {verification_info.get('reason')})"
                                        )
                                except Exception as verify_error:
                                    # If inline verification fails unexpectedly, mark as pending (fail-safe)
                                    logger.error(
                                        f"Pre-send: Error during inline verification for {email_lower}: {verify_error}. "
                                        f"Marking as pending verification (will retry later)"
                                    )
                                    pending_verification_emails.append(email_lower)
                            continue

                        # ============================================================================
                        # SAFETY-CRITICAL: Email Deliverability Check (HARDCODED - DO NOT MODIFY)
                        # ============================================================================
                        # This check ensures ONLY verified-deliverable emails are sent.
                        #
                        # WHY THIS IS HARDCODED:
                        # - Sending to uncertain emails causes bounces (e.g., pitch 985 bounced)
                        # - Bounces damage sender reputation and deliverability
                        # - This cannot be a configuration option - the risk is too high
                        # - Prevents accidental bypass through misconfiguration
                        #
                        # BEHAVIOR:
                        # - ALLOW: verification_status='deliverable' only
                        # - RETRY: verification_status in ('error', 'unknown', 'risky')
                        # - BLOCK: All other statuses
                        # ============================================================================
                        verification_status = email_check.get('verification_status')

                        # STRICT MODE (ALWAYS ENFORCED): Only allow confirmed deliverable status
                        if (verification_status == 'deliverable' and
                            email_check['is_deliverable'] and
                            not email_check['do_not_contact'] and
                            email_check['status'] not in ('bounced', 'cleaned')):
                            # Email is confirmed deliverable
                            verified_to_send.append(email_lower)

                        elif verification_status in ('error', 'unknown', 'risky'):
                            # Uncertain status - retry verification before giving up
                            logger.info(
                                f"Pre-send: {email_lower} has uncertain status '{verification_status}', "
                                f"retrying verification (safety-critical check)"
                            )

                            try:
                                verifier = EmailVerificationService()
                                is_valid, verification_info = await verifier.verify_email(
                                    email_lower,
                                    verification_mode='inline',  # Real-time retry
                                    force_refresh=True  # Force fresh verification, skip cache
                                )

                                new_status = verification_info.get('status')
                                logger.info(
                                    f"Pre-send: Retry verification for {email_lower} completed - "
                                    f"new status: {new_status} (was: {verification_status})"
                                )

                                if new_status == 'deliverable' and is_valid:
                                    # Retry succeeded - email is now deliverable
                                    verified_to_send.append(email_lower)
                                    logger.info(f"Pre-send: {email_lower} verified on retry ✓")
                                elif new_status in ('error', 'unknown', 'risky'):
                                    # Still uncertain - mark as pending for future retry
                                    pending_verification_emails.append(email_lower)
                                    logger.warning(
                                        f"Pre-send: {email_lower} still uncertain after retry "
                                        f"(status: {new_status}), will retry later"
                                    )
                                else:
                                    # Confirmed undeliverable
                                    undeliverable_emails.append(email_lower)
                                    logger.warning(
                                        f"Pre-send: {email_lower} confirmed undeliverable on retry "
                                        f"(status: {new_status})"
                                    )
                            except Exception as retry_error:
                                # Retry failed - mark as pending for future retry
                                logger.error(
                                    f"Pre-send: Retry verification failed for {email_lower}: {retry_error}. "
                                    f"Marking as pending for future retry"
                                )
                                pending_verification_emails.append(email_lower)

                        else:
                            # Undeliverable or other status
                            undeliverable_emails.append(email_lower)
                            logger.warning(
                                f"Pre-send: {email_lower} is undeliverable "
                                f"(status: {verification_status}), excluding from send"
                            )

                # Decision: Send if we have AT LEAST ONE verified email
                if verified_to_send:
                    # SUCCESS: At least one email is still deliverable
                    logger.info(
                        f"Pre-send check passed - sending to {len(verified_to_send)} verified email(s): {verified_to_send} "
                        f"(pitch_id: {pitch_record.get('pitch_id')})"
                    )
                    # Update email_list to only include verified emails
                    email_list = verified_to_send

                elif pending_verification_emails:
                    # PENDING: Email verification not complete yet
                    logger.warning(
                        f"Pre-send PENDING: {len(pending_verification_emails)} emails pending verification "
                        f"(pitch_id: {pitch_record.get('pitch_id')})"
                    )
                    # Update pitch to pending_verification state
                    await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], {
                        "pitch_state": "pending_verification",
                        "send_status": "pending",
                        "bounce_reason": f"Email verification pending for: {', '.join(pending_verification_emails)}"
                    })
                    result["message"] = f"Email verification pending - will retry later"
                    result["pending_verification"] = True
                    return result

                else:
                    # BLOCK: All emails undeliverable
                    logger.error(
                        f"Pre-send BLOCKED: All {len(undeliverable_emails)} emails now undeliverable "
                        f"(pitch_id: {pitch_record.get('pitch_id')})"
                    )
                    # Permanently block this pitch
                    await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], {
                        "pitch_state": "blocked_undeliverable",
                        "send_status": "blocked",
                        "bounce_reason": f"All emails undeliverable at pre-send check: {', '.join(undeliverable_emails)}"
                    })
                    result["message"] = f"All emails undeliverable"
                    result["verification_blocked"] = True
                    return result

        except Exception as e:
            # CRITICAL: Fail-closed for safety - block sends if verification system fails
            # This prevents unverified emails from being sent if verification check errors
            logger.error(
                f"Pre-send verification check FAILED with exception: {e}. "
                f"BLOCKING send for pitch {pitch_record.get('pitch_id')} for safety. "
                f"Exception type: {type(e).__name__}"
            )

            # Update pitch state to blocked
            await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], {
                "pitch_state": "send_failed",
                "send_status": "blocked",
                "bounce_reason": f"Verification system error: {type(e).__name__}: {str(e)[:200]}"
            })

            result["message"] = "Verification system error - send blocked for safety"
            result["verification_error"] = True
            result["error_details"] = str(e)
            return result
        # ========================================================================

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
        # Build a mapping of email -> thread info for proper threading
        parent_thread_map = {}  # email -> {thread_id, message_id}

        if pitch_gen.get('parent_pitch_gen_id'):
            # This is a follow-up - get the parent pitch info for threading
            parent_pitch_gen_id = pitch_gen['parent_pitch_gen_id']
            parent_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(parent_pitch_gen_id)

            if parent_pitch_record:
                # Get the primary thread info (first recipient)
                primary_thread_id = parent_pitch_record.get('nylas_thread_id')
                primary_message_id = parent_pitch_record.get('nylas_message_id')
                primary_recipient = parent_pitch_record.get('recipient_email', '')

                # Parse primary recipient (could be comma-separated list)
                primary_emails = [e.strip().lower() for e in primary_recipient.split(',') if e.strip()]
                if primary_emails and primary_thread_id:
                    # Map first email to primary thread
                    parent_thread_map[primary_emails[0]] = {
                        'thread_id': primary_thread_id,
                        'message_id': primary_message_id
                    }
                    logger.info(f"Follow-up: Mapped primary recipient {primary_emails[0]} to thread {primary_thread_id}")

                # Get additional threads (other recipients)
                additional_threads_str = parent_pitch_record.get('additional_threads')
                if additional_threads_str:
                    try:
                        additional_threads = json.loads(additional_threads_str) if isinstance(additional_threads_str, str) else additional_threads_str
                        for thread_info in additional_threads:
                            email = thread_info.get('email', '').strip().lower()
                            if email:
                                parent_thread_map[email] = {
                                    'thread_id': thread_info.get('thread_id'),
                                    'message_id': thread_info.get('message_id')
                                }
                                logger.info(f"Follow-up: Mapped additional recipient {email} to thread {thread_info.get('thread_id')}")
                    except (json.JSONDecodeError, TypeError) as e:
                        logger.warning(f"Failed to parse additional_threads: {e}")

                # Adjust subject for reply format if we have thread info
                if parent_thread_map and not subject.startswith("Re:"):
                    subject = f"Re: {subject}"
            else:
                logger.warning(f"Parent pitch record not found for pitch_gen_id {parent_pitch_gen_id}")
        
        # Send INDIVIDUAL emails to each recipient (better deliverability)
        # Each email creates its own thread, stored in pitch record
        sent_results = []
        failed_results = []

        for email in email_list:
            try:
                # Get recipient-specific thread info for follow-ups
                recipient_email_lower = email.lower()
                recipient_thread_id = None
                recipient_message_id = None

                if parent_thread_map:
                    # This is a follow-up - use recipient-specific thread
                    thread_info = parent_thread_map.get(recipient_email_lower)
                    if thread_info:
                        recipient_thread_id = thread_info.get('thread_id')
                        recipient_message_id = thread_info.get('message_id')
                        logger.info(f"Follow-up: Using recipient-specific thread for {email}: thread={recipient_thread_id}, message={recipient_message_id}")
                    else:
                        logger.warning(f"Follow-up: No thread mapping found for {email}, sending as new thread")

                # Use v3 send method directly (no draft creation)
                send_result = nylas_client.send_email(
                    to_emails=[email],  # Single recipient only
                    cc_emails=None,     # No CC for cold outreach
                    bcc_emails=None,    # No BCC
                    subject=subject,
                    body=body,
                    thread_id=recipient_thread_id,  # Use recipient-specific thread_id
                    reply_to_message_id=recipient_message_id,  # Use recipient-specific message_id
                    tracking=False,  # Disabled for better deliverability
                    track_opens=False,  # Open tracking disabled to improve deliverability
                    track_links=True  # Keep link tracking for engagement metrics
                )

                sent_message_id = send_result.get("id") or send_result.get("message_id")
                sent_thread_id = send_result.get("thread_id")

                sent_results.append({
                    "email": email,
                    "message_id": sent_message_id,
                    "thread_id": sent_thread_id
                })

                logger.info(f"Successfully sent to {email}. Message ID: {sent_message_id}, Thread ID: {sent_thread_id}")

            except Exception as e:
                logger.error(f"Failed to send email to {email}: {e}")
                failed_results.append({"email": email, "error": str(e)})
                result["failed"].append({"email": email, "error": str(e)})

        # Store first successful send as primary
        if sent_results:
            primary_send = sent_results[0]
            message_id = primary_send["message_id"]
            thread_id = primary_send["thread_id"]
            result["sent_to"] = [s["email"] for s in sent_results]
        else:
            message_id = None
            thread_id = None

        if message_id and result["sent_to"]:
            # Format additional threads (all except first)
            additional_threads = []
            if len(sent_results) > 1:
                additional_threads = [
                    {
                        "email": send["email"],
                        "thread_id": send["thread_id"],
                        "message_id": send["message_id"]
                    }
                    for send in sent_results[1:]  # Skip first (primary)
                ]

            # Store all emails as comma-separated list
            successful_emails = ', '.join([s["email"] for s in sent_results])

            update_data = {
                "send_ts": datetime.now(timezone.utc),
                "pitch_state": "sent",
                "nylas_message_id": message_id,  # Primary message ID
                "nylas_thread_id": thread_id,  # Primary thread ID
                "additional_threads": json.dumps(additional_threads) if additional_threads else None,  # Convert to JSON string for JSONB field
                "nylas_draft_id": None,
                "tracking_label": tracking_label,
                "send_status": "sent",
                "recipient_email": successful_emails,  # Comma-separated list of all sent emails
                "email_provider": "nylas"  # CRITICAL: Mark that this was sent via Nylas
            }
            await pitch_queries.update_pitch_in_db(pitch_record['pitch_id'], update_data)

            # Record usage if admin account was used
            if admin_account_used:
                await admin_account_queries.record_admin_account_send(admin_account_used['id'])
                logger.info(f"Recorded send for admin account {admin_account_used['id']}")

            # --- SAVE TO EMAIL_MESSAGES TABLE ---
            # Create one email_threads and email_messages record per sent email
            # This is crucial for inbox functionality and proper tracking
            if sent_results:
                try:
                    from podcast_outreach.database.connection import get_db_async
                    import uuid

                    async with get_db_async() as db:
                        # Process each sent email individually
                        for send_info in sent_results:
                            send_message_id = send_info["message_id"]
                            send_thread_id = send_info["thread_id"]
                            send_email = send_info["email"]

                            # First ensure thread exists in email_threads table
                            thread_record = await db.fetch_one(
                                "SELECT thread_id FROM email_threads WHERE nylas_thread_id = $1",
                                send_thread_id
                            )

                            if not thread_record:
                                # Create new thread for this email
                                participants = [send_email, sender_email]
                                insert_result = await db.fetch_one(
                                    """
                                    INSERT INTO email_threads (
                                        nylas_thread_id, subject, participant_emails,
                                        message_count, last_message_at, thread_status,
                                        pitch_id, campaign_id, media_id, created_at, updated_at
                                    ) VALUES ($1, $2, $3, 1, NOW(), 'active', $4, $5, $6, NOW(), NOW())
                                    RETURNING thread_id
                                    """,
                                    send_thread_id,
                                    subject,
                                    participants,
                                    pitch_record.get('pitch_id'),
                                    campaign_data.get('campaign_id'),
                                    media_data.get('media_id')
                                )
                                internal_thread_id = insert_result["thread_id"] if insert_result else None
                                logger.info(f"Created email_thread {internal_thread_id} for {send_email} (nylas: {send_thread_id})")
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
                                logger.info(f"Updated email_thread {internal_thread_id}")

                            if internal_thread_id:
                                # Save this sent message to email_messages table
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
                                    send_message_id,
                                    internal_thread_id,
                                    sender_email,
                                    sender_name,
                                    [send_email],  # Single recipient
                                    [],  # No CC
                                    [],  # No BCC
                                    subject,
                                    body,  # body_html
                                    body,  # body_text
                                    body[:200] if body else '',  # snippet
                                    pitch_gen.get('pitch_type') != 'initial',  # is_reply - true for follow-ups
                                    grant_id  # The Nylas grant_id used
                                )
                                logger.info(f"Saved message {send_message_id} to email_messages for {send_email}")
                            else:
                                logger.error(f"Failed to get internal_thread_id for {send_email}")

                except Exception as e:
                    # Don't fail the whole send operation if saving to email_messages fails
                    logger.error(f"Failed to save sent messages to email_messages table: {e}")
                    logger.error(f"Messages were sent but not saved to database!")
            # --- END: SAVE TO EMAIL_MESSAGES TABLE ---

            # --- Schedule ALL remaining follow-ups in the sequence ---
            if pitch_gen.get('match_id'):
                logger.info(f"Pitch {pitch_record['pitch_id']} sent. Scheduling all remaining follow-ups.")
                try:
                    scheduled_followups = await schedule_all_remaining_followups(
                        match_id=pitch_gen['match_id'],
                        current_sequence_number=pitch_gen.get('sequence_number', 1),
                        last_send_time=update_data['send_ts'],
                        campaign_id=campaign_data.get('campaign_id'),
                        media_id=media_data.get('media_id')
                    )
                    logger.info(f"Scheduled {len(scheduled_followups)} follow-ups for match {pitch_gen['match_id']}")
                except Exception as e:
                    logger.error(f"Failed to schedule follow-ups for match {pitch_gen['match_id']}: {e}")
                    # Don't fail the send if scheduling fails
            # --- END: Schedule follow-ups ---

            # --- START: Increment account usage counters ---
            try:
                if admin_account_used:
                    # Increment admin account usage
                    await admin_account_queries.record_admin_account_send(
                        admin_account_used['id']
                    )
                    logger.debug(f"Incremented usage for admin account {admin_account_used['email_address']}")
                elif isinstance(grant_id, dict):
                    # This shouldn't happen now, but handle just in case
                    logger.warning("Unexpected: grant_id is dict but not marked as admin account")
                elif grant_id:
                    # Campaign email account - increment usage
                    from podcast_outreach.database.queries import campaign_email_accounts as cea_queries
                    await cea_queries.increment_campaign_account_usage(
                        campaign_data.get('campaign_id'),
                        grant_id
                    )
                    logger.debug(f"Incremented usage for campaign account grant_id {grant_id}")
            except Exception as e:
                logger.error(f"Failed to increment account usage counters: {e}")
                # Don't fail the send if usage tracking fails
            # --- END: Increment account usage counters ---

            result["success"] = True
            result["message"] = f"Pitch sent via Nylas to {len(result['sent_to'])} email(s)"
            if result["failed"]:
                result["message"] += f", failed for {len(result['failed'])} email(s)"
            result["nylas_message_id"] = message_id

            logger.info(f"Pitch {pitch_record['pitch_id']} sent via Nylas to {len(result['sent_to'])} recipients")
        else:
            result["message"] = f"Failed to send to all {len(email_list)} email(s)"
            logger.error(result["message"])
        
        return result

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
                            message_id: str,
                            response_type: str = "replied",
                            timestamp: Optional[datetime] = None,
                            content_snippet: Optional[str] = None) -> Dict[str, Any]:
        """
        Record an email response from Nylas.

        Args:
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
            # Find the pitch record by Nylas message ID
            pitch_record = await pitch_queries.get_pitch_by_nylas_message_id(message_id)

            if not pitch_record:
                result["message"] = f"No pitch record found for message_id={message_id}"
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