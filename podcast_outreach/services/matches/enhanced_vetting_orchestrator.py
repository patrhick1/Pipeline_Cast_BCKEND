# podcast_outreach/services/matches/enhanced_vetting_orchestrator.py

import logging
import asyncio
from typing import List, Dict, Any
from datetime import datetime, timezone

from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries.match_suggestions import QuotaExceededError
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.enrichment.host_name_enricher import HostNameEnricher
from .enhanced_vetting_agent import EnhancedVettingAgent
from .episode_matcher import EpisodeMatcher

logger = logging.getLogger(__name__)

class EnhancedVettingOrchestrator:
    """
    Enhanced vetting orchestrator that works with campaign_media_discoveries
    instead of looking for review tasks. This processes discoveries that
    are ready for vetting (enrichment completed).
    """

    def __init__(self):
        self.vetting_agent = EnhancedVettingAgent()
        self.episode_matcher = EpisodeMatcher()
        self.host_enricher = HostNameEnricher()
        logger.info("EnhancedVettingOrchestrator initialized.")

    async def run_vetting_pipeline(self, batch_size: int = 50):
        """
        Process discoveries that are ready for vetting.
        Looks for records in campaign_media_discoveries where:
        - enrichment_status = 'completed'
        - vetting_status = 'pending'
        - media has ai_description
        - campaign has ideal_podcast_description
        """
        logger.info("Starting enhanced vetting pipeline run...")

        # First, enrich any missing host names for media waiting to be vetted
        logger.info("Checking for media needing host name enrichment...")
        try:
            # Increased limit to match batch_size for better throughput
            enrichment_results = await self.host_enricher.enrich_hosts_for_vetting_queue(limit=batch_size)
            if enrichment_results['enriched'] > 0:
                logger.info(
                    f"Enriched host names for {enrichment_results['enriched']} media items "
                    f"(out of {enrichment_results['total']} that needed it)"
                )
        except Exception as e:
            logger.error(f"Error during host name enrichment: {e}")
            # Continue with vetting even if enrichment fails

        # Clean up any stale vetting locks from previous runs
        cleaned = await cmd_queries.cleanup_stale_vetting_locks(stale_minutes=60)
        if cleaned > 0:
            logger.info(f"Cleaned up {cleaned} stale vetting locks")

        # Get discoveries ready for vetting
        # Use atomic work acquisition to prevent race conditions
        discoveries_to_vet = await cmd_queries.acquire_vetting_work_batch(limit=batch_size)
        
        if not discoveries_to_vet:
            logger.info("No discoveries ready for vetting at this time.")
            return
        
        logger.info(f"Found {len(discoveries_to_vet)} discoveries to vet.")
        
        processed = 0
        successful = 0
        
        for discovery in discoveries_to_vet:
            discovery_id = discovery['id']
            campaign_id = discovery['campaign_id']
            media_id = discovery['media_id']

            logger.info(f"Vetting discovery_id: {discovery_id} (campaign: {campaign_id}, media: {media_id})")

            try:
                # Update vetting status to in_progress (not enrichment!)
                # This was a bug - we were updating enrichment_status instead of vetting_status
                await cmd_queries.update_vetting_status(discovery_id, "in_progress")

                # ========================================================================
                # CHECKPOINT #2: Email Verification Gate BEFORE Vetting (Cost Optimization)
                # Verify emails BEFORE running expensive AI vetting to save costs
                # ========================================================================
                email_verified = await self._verify_emails_before_vetting(discovery)
                if not email_verified:
                    # Email verification failed - skip this discovery
                    logger.info(f"Skipping vetting for discovery {discovery_id} - email verification failed")
                    processed += 1
                    continue

                # Get full campaign data including questionnaire responses
                campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
                if not campaign_data:
                    logger.error(f"Could not find campaign {campaign_id}. Skipping.")
                    await self._mark_vetting_failed(
                        discovery_id, 
                        "Campaign data not found"
                    )
                    continue
                
                # Ensure we have ideal_podcast_description
                if not campaign_data.get('ideal_podcast_description'):
                    logger.error(f"Campaign {campaign_id} missing ideal_podcast_description. Skipping.")
                    await self._mark_vetting_failed(
                        discovery_id,
                        "Campaign missing ideal_podcast_description"
                    )
                    continue
                
                # Run the vetting agent
                vetting_results = await self.vetting_agent.vet_match(campaign_data, media_id)
                
                if vetting_results:
                    # Update discovery with vetting results
                    # Store ALL vetting data in vetting_criteria_met for backward compatibility
                    vetting_criteria_met = {
                        'vetting_checklist': vetting_results.get('vetting_checklist', {}),
                        'topic_match_analysis': vetting_results.get('topic_match_analysis', ''),
                        'vetting_criteria_scores': vetting_results.get('vetting_criteria_scores', []),
                        'client_expertise_matched': vetting_results.get('client_expertise_matched', [])
                    }
                    
                    # Check if we have the enhanced columns available
                    try:
                        # Try to use the enhanced function first
                        await cmd_queries.update_vetting_results_enhanced(
                            discovery_id,
                            vetting_results['vetting_score'],
                            vetting_results.get('vetting_reasoning', ''),
                            vetting_criteria_met,
                            vetting_results.get('topic_match_analysis', ''),
                            vetting_results.get('vetting_criteria_scores', []),
                            vetting_results.get('client_expertise_matched', []),
                            'completed'
                        )
                    except Exception as e:
                        # Fall back to regular function if enhanced columns don't exist
                        logger.warning(f"Enhanced vetting update failed, falling back to regular update: {e}")
                        await cmd_queries.update_vetting_results(
                            discovery_id,
                            vetting_results['vetting_score'],
                            vetting_results.get('vetting_reasoning', ''),
                            vetting_criteria_met,
                            'completed'
                        )
                    
                    logger.info(
                        f"Successfully vetted discovery {discovery_id}. "
                        f"Score: {vetting_results['vetting_score']}"
                    )
                    
                    successful += 1
                    
                    # If score is high enough, automatically create match suggestion
                    if vetting_results['vetting_score'] >= 50:
                        match_created = await self._create_match_suggestion(
                            discovery, 
                            vetting_results
                        )
                        if match_created:
                            logger.info(f"Match suggestion created for discovery {discovery_id}")
                        
                    # Publish vetting completed event
                    await self._publish_vetting_event(discovery, vetting_results)
                    
                else:
                    # Vetting failed to produce results
                    await self._mark_vetting_failed(
                        discovery_id,
                        "Vetting agent failed to produce results"
                    )
                    logger.error(f"Vetting failed for discovery {discovery_id}")
                
            except Exception as e:
                logger.error(f"Error vetting discovery {discovery_id}: {e}", exc_info=True)
                await self._mark_vetting_failed(
                    discovery_id,
                    f"Vetting error: {str(e)}"
                )
            
            processed += 1
            
            # Small delay between vettings to avoid overwhelming AI services
            if processed < len(discoveries_to_vet):
                await asyncio.sleep(1)
        
        logger.info(
            f"Vetting pipeline completed. "
            f"Processed: {processed}, Successful: {successful}"
        )
    
    async def _verify_emails_before_vetting(self, discovery: Dict[str, Any]) -> bool:
        """
        Verify contact emails BEFORE vetting to save AI costs.

        Args:
            discovery: Discovery record with media_id

        Returns:
            True if at least one email is deliverable, False otherwise
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Get contact email from media
            media_row = await conn.fetchrow(
                "SELECT media_id, contact_email FROM media WHERE media_id = $1",
                discovery["media_id"]
            )

            if not media_row or not media_row['contact_email']:
                logger.warning(
                    f"Pre-vetting email check FAILED - no contact email for media {discovery['media_id']}"
                )
                await cmd_queries.update_vetting_results(
                    discovery["id"],
                    0.0,
                    "No contact email available",
                    {},
                    "blocked_no_email"
                )
                return False

            # Parse comma-separated emails
            contact_email_raw = media_row['contact_email']
            contact_email_list = [e.strip().lower() for e in contact_email_raw.split(',') if e.strip()]

            if not contact_email_list:
                logger.warning(
                    f"Pre-vetting email check FAILED - empty contact email for media {discovery['media_id']}"
                )
                await cmd_queries.update_vetting_results(
                    discovery["id"],
                    0.0,
                    "Empty contact email",
                    {},
                    "blocked_no_email"
                )
                return False

            # Check if email verification is enabled
            from podcast_outreach.services.verification.email_verifier import VERIFICATION_ENABLED

            if not VERIFICATION_ENABLED:
                # Bypass verification - allow all emails
                logger.info(
                    f"Pre-vetting email check BYPASSED (verification disabled) - "
                    f"media {discovery['media_id']} has {len(contact_email_list)} email(s)"
                )
                return True

            # Check verification status for ALL emails
            verified_emails = []
            pending_emails = []
            undeliverable_emails = []

            for email in contact_email_list:
                email_status = await conn.fetchrow("""
                    SELECT
                        email,
                        verification_status,
                        is_deliverable,
                        do_not_contact,
                        status
                    FROM contact_status
                    WHERE email = $1
                """, email)

                if not email_status:
                    # Email not in cache - perform INLINE verification
                    logger.info(
                        f"Pre-vetting: {email} not in cache - performing INLINE verification "
                        f"(media_id: {discovery['media_id']})"
                    )

                    try:
                        from podcast_outreach.services.verification.email_verifier import EmailVerificationService
                        verifier = EmailVerificationService()
                        is_valid, verification_info = await verifier.verify_email(
                            email,
                            verification_mode='inline'  # Real-time verification
                        )

                        if is_valid:
                            verified_emails.append(email)
                            logger.info(f"Pre-vetting: {email} verified inline ✓")
                        else:
                            undeliverable_emails.append(email)
                            logger.warning(f"Pre-vetting: {email} failed inline verification ✗")
                    except Exception as verify_error:
                        logger.error(
                            f"Pre-vetting: Error during inline verification for {email}: {verify_error}. "
                            f"Marking as pending"
                        )
                        pending_emails.append(email)

                elif email_status['verification_status'] in ('queued', 'pending', 'processing'):
                    # Email queued - use smart logic to decide: wait or verify inline
                    from podcast_outreach.services.verification.email_verifier import EmailVerificationService
                    verifier = EmailVerificationService()

                    # Check if we should wait for bulk verification
                    should_wait = await verifier._should_wait_for_bulk(email_status.get('updated_at'))

                    if should_wait:
                        # Bulk task should process soon - wait for it
                        logger.info(
                            f"Pre-vetting: {email} status '{email_status['verification_status']}' - "
                            f"waiting for bulk verification (will retry later)"
                        )
                        pending_emails.append(email)
                    else:
                        # Bulk task delayed - verify inline to avoid blocking
                        logger.info(
                            f"Pre-vetting: {email} status '{email_status['verification_status']}' - "
                            f"bulk task delayed, performing INLINE verification"
                        )

                        try:
                            is_valid, verification_info = await verifier.verify_email(
                                email,
                                verification_mode='inline'  # Real-time verification
                            )

                            if is_valid:
                                verified_emails.append(email)
                                logger.info(f"Pre-vetting: {email} verified inline ✓")
                            else:
                                undeliverable_emails.append(email)
                                logger.warning(f"Pre-vetting: {email} failed inline verification ✗")
                        except Exception as verify_error:
                            logger.error(
                                f"Pre-vetting: Error during inline verification for {email}: {verify_error}. "
                                f"Marking as pending"
                            )
                            pending_emails.append(email)

                elif (email_status['is_deliverable'] and
                      not email_status['do_not_contact'] and
                      email_status['status'] not in ('bounced', 'cleaned')):
                    # Email is deliverable
                    verified_emails.append(email)
                else:
                    # Email is undeliverable
                    undeliverable_emails.append(email)

            # Decision logic
            if verified_emails:
                # SUCCESS: At least one deliverable email
                logger.info(
                    f"Pre-vetting email check PASSED for media {discovery['media_id']} - "
                    f"{len(verified_emails)} verified, {len(undeliverable_emails)} undeliverable, "
                    f"{len(pending_emails)} pending"
                )
                return True

            elif pending_emails:
                # RETRY: Some emails still pending verification
                logger.info(
                    f"Pre-vetting email check PENDING for media {discovery['media_id']} - "
                    f"{len(pending_emails)} emails awaiting bulk verification (will retry later)"
                )
                # Don't block permanently - just skip for now and retry later
                await cmd_queries.update_vetting_status(discovery["id"], "pending")
                return False

            else:
                # SKIP: All emails undeliverable (keep as pending for potential retry)
                logger.warning(
                    f"Pre-vetting email check BLOCKED for media {discovery['media_id']} - "
                    f"all {len(undeliverable_emails)} emails undeliverable (will retry later)"
                )
                # Keep as 'pending' to allow retry if emails become deliverable or new ones are added
                # Store error for visibility without permanently blocking the discovery
                await cmd_queries.update_vetting_status(
                    discovery["id"],
                    "pending",
                    f"All contact emails undeliverable: {', '.join(undeliverable_emails)}"
                )
                return False

    async def _mark_vetting_failed(self, discovery_id: int, error_message: str):
        """Mark a discovery as having failed vetting."""
        await cmd_queries.update_vetting_results(
            discovery_id,
            0.0,  # score
            error_message,  # reasoning
            {},  # criteria_met
            'failed'  # status
        )
    
    async def _create_match_suggestion(
        self,
        discovery: Dict[str, Any],
        vetting_results: Dict[str, Any]
    ) -> bool:
        """
        Create a match suggestion for a successfully vetted discovery.

        Note: Email verification is now performed BEFORE vetting in run_vetting_pipeline(),
        so we can assume emails are already verified at this point.
        We just need to fetch and rank them by quality.
        """
        try:
            # Check if match already exists
            if discovery.get('match_created'):
                logger.info(f"Match already created for discovery {discovery['id']}")
                return False

            # ========================================================================
            # Fetch verified emails (already verified before vetting)
            # ========================================================================
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                # Get contact email from media
                media_row = await conn.fetchrow(
                    "SELECT media_id, contact_email FROM media WHERE media_id = $1",
                    discovery["media_id"]
                )

                if not media_row or not media_row['contact_email']:
                    logger.warning(f"Match creation blocked - no contact email for media {discovery['media_id']}")
                    return False

                # Parse comma-separated emails
                contact_email_raw = media_row['contact_email']
                contact_email_list = [e.strip().lower() for e in contact_email_raw.split(',') if e.strip()]

                if not contact_email_list:
                    logger.warning(f"Match creation blocked - empty contact email for media {discovery['media_id']}")
                    return False

                # Check if email verification is enabled
                from podcast_outreach.services.verification.email_verifier import VERIFICATION_ENABLED

                if not VERIFICATION_ENABLED:
                    # Bypass verification - use all emails
                    verified_emails_string = contact_email_raw
                else:
                    # Fetch verified emails (already verified in pre-vetting check)
                    verified_emails = []

                    for email in contact_email_list:
                        email_status = await conn.fetchrow("""
                            SELECT
                                email,
                                verification_status,
                                is_deliverable,
                                do_not_contact,
                                status,
                                is_disposable,
                                is_role_address,
                                accepts_all
                            FROM contact_status
                            WHERE email = $1
                        """, email)

                        if (email_status and
                            email_status['is_deliverable'] and
                            not email_status['do_not_contact'] and
                            email_status['status'] not in ('bounced', 'cleaned')):
                            # Email is deliverable - add to verified list with quality metrics
                            verified_emails.append({
                                'email': email,
                                'verification_status': email_status['verification_status'],
                                'is_disposable': email_status.get('is_disposable', False),
                                'is_role_address': email_status.get('is_role_address', False),
                                'accepts_all': email_status.get('accepts_all', False)
                            })

                    if not verified_emails:
                        # This shouldn't happen since we verify before vetting
                        # But handle gracefully just in case
                        logger.warning(
                            f"Match creation blocked - no verified emails found for media {discovery['media_id']} "
                            f"(this should not happen - emails should be verified before vetting)"
                        )
                        return False

                    # Sort emails by quality (best first) for TO/CC ordering
                    def calculate_quality_score(email_info: Dict[str, Any]) -> int:
                        """Calculate quality score for email (higher is better)"""
                        score = 0
                        if not email_info.get('is_disposable'):
                            score += 10
                        if not email_info.get('is_role_address'):
                            score += 5
                        if not email_info.get('accepts_all'):
                            score += 3
                        return score

                    sorted_emails = sorted(verified_emails, key=calculate_quality_score, reverse=True)
                    verified_email_addresses = [e['email'] for e in sorted_emails]

                    logger.info(
                        f"Match creation: using {len(verified_emails)} verified email(s) for media {discovery['media_id']}: "
                        f"{verified_email_addresses}"
                    )

                    # Store ALL verified emails (comma-separated, best first)
                    verified_emails_string = ', '.join(verified_email_addresses)
            # ========================================================================

            # Find best matching episode
            best_episode_id = await self.episode_matcher.find_best_matching_episode(
                discovery['campaign_id'],
                discovery['media_id']
            )

            # Create match suggestion
            match_data = {
                'campaign_id': discovery['campaign_id'],
                'media_id': discovery['media_id'],
                'status': 'pending_client_review',
                'match_score': vetting_results['vetting_score'],
                'matched_keywords': [discovery['discovery_keyword']],
                'ai_reasoning': vetting_results.get('vetting_reasoning', ''),
                'vetting_score': vetting_results['vetting_score'],
                'vetting_reasoning': vetting_results.get('vetting_reasoning', ''),
                'last_vetted_at': datetime.now(timezone.utc),
                'best_matching_episode_id': best_episode_id,
                'verified_recipient_emails': verified_emails_string  # NEW: Checkpoint #2
            }

            try:
                created_match = await match_queries.create_match_suggestion_in_db(match_data)
            except QuotaExceededError as e:
                logger.warning(f"Match creation blocked due to quota limit for campaign {discovery['campaign_id']}: {e}")
                # Mark vetting as completed but don't create match
                await cmd_queries.update_vetting_results(
                    discovery['id'],
                    vetting_results['vetting_score'],
                    vetting_results.get('vetting_reasoning', ''),
                    vetting_results.get('vetting_criteria_met', {}),
                    'completed'
                )
                return False  # Quota exceeded prevents match creation

            if created_match and created_match.get('match_id'):
                match_id = created_match['match_id']
                
                # Update discovery to mark match created
                await cmd_queries.mark_match_created(discovery['id'], match_id)
                
                # Create review task for client
                review_task_data = {
                    'task_type': 'match_suggestion',
                    'related_id': match_id,
                    'campaign_id': discovery['campaign_id'],
                    'status': 'pending',
                    'notes': f"AI-vetted match ready for client review. Score: {vetting_results['vetting_score']}/100"
                }
                
                review_task = await review_task_queries.create_review_task_in_db(review_task_data)
                if review_task and review_task.get('review_task_id'):
                    await cmd_queries.mark_review_task_created(
                        discovery['id'], 
                        review_task['review_task_id']
                    )
                
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"Error creating match suggestion: {e}", exc_info=True)
            return False
    
    async def _publish_vetting_event(
        self, 
        discovery: Dict[str, Any], 
        vetting_results: Dict[str, Any]
    ):
        """Publish vetting completed event for notifications."""
        try:
            from podcast_outreach.services.events.event_bus import get_event_bus, Event, EventType
            
            event_bus = get_event_bus()
            
            # Get media name for the event
            media_name = discovery.get('media_name', 'Unknown')
            
            event = Event(
                event_type=EventType.VETTING_COMPLETED,
                entity_id=str(discovery['media_id']),
                entity_type="media",
                data={
                    "campaign_id": str(discovery['campaign_id']),
                    "media_id": discovery['media_id'],
                    "media_name": media_name,
                    "vetting_score": vetting_results['vetting_score'],
                    "vetting_reasoning": vetting_results.get('vetting_reasoning', ''),
                    "discovery_keyword": discovery['discovery_keyword'],
                    "discovery_id": discovery['id']
                },
                source="enhanced_vetting_orchestrator"
            )
            
            await event_bus.publish(event)
            logger.info(f"Published VETTING_COMPLETED event for discovery {discovery['id']}")
            
        except Exception as e:
            logger.error(f"Error publishing vetting completed event: {e}")