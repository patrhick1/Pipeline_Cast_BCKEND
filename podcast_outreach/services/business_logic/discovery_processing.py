# podcast_outreach/services/business_logic/discovery_processing.py

import logging
import uuid
import numpy as np
import json
import re
from typing import List, Dict, Any, Optional, Tuple

from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries.match_suggestions import QuotaExceededError
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.matches.enhanced_vetting_agent import EnhancedVettingAgent
from podcast_outreach.services.enrichment.enrichment_orchestrator import EnrichmentOrchestrator
from podcast_outreach.services.enrichment.host_name_enricher import HostNameEnricher
from podcast_outreach.services.events.event_bus import get_event_bus, Event, EventType
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.enrichment.enrichment_agent import EnrichmentAgent
from podcast_outreach.services.enrichment.quality_score import QualityService
from podcast_outreach.services.enrichment.social_scraper import SocialDiscoveryService
from podcast_outreach.services.enrichment.data_merger import DataMergerService

logger = logging.getLogger(__name__)

async def process_discovery_workflow(
    campaign_id: uuid.UUID,
    media_id: int,
    discovery_keyword: str
) -> Dict[str, Any]:
    """
    Main discovery workflow processor. Handles the complete pipeline:
    1. Create/get discovery record
    2. Check enrichment needs
    3. Run vetting when ready
    4. Create matches when approved
    """
    result = {
        "status": "success",
        "discovery_id": None,
        "steps_completed": [],
        "next_step": None
    }
    
    try:
        # Step 1: Create or get discovery record
        discovery = await cmd_queries.create_or_get_discovery(
            campaign_id, media_id, discovery_keyword
        )
        
        if not discovery:
            result["status"] = "error"
            result["message"] = "Failed to create discovery record"
            return result
        
        result["discovery_id"] = discovery["id"]
        result["steps_completed"].append("discovery_created")
        
        # Step 2: Check if enrichment is needed
        enrichment_needed = await _check_enrichment_needs(media_id)
        
        if enrichment_needed and discovery["enrichment_status"] == "pending":
            # Trigger enrichment
            await cmd_queries.update_enrichment_status(discovery["id"], "in_progress")
            
            # Initialize required services for EnrichmentOrchestrator
            from podcast_outreach.services.enrichment.social_scraper import SocialDiscoveryService
            from podcast_outreach.services.enrichment.data_merger import DataMergerService
            
            gemini_service = GeminiService()
            social_discovery_service = SocialDiscoveryService()
            data_merger = DataMergerService()
            enrichment_agent = EnrichmentAgent(gemini_service, social_discovery_service, data_merger)
            quality_service = QualityService()
            host_enricher = HostNameEnricher()

            enrichment_orchestrator = EnrichmentOrchestrator(enrichment_agent, quality_service, social_discovery_service, host_enricher)
            enrichment_success = await enrichment_orchestrator.enrich_media(media_id)
            
            if enrichment_success:
                await cmd_queries.update_enrichment_status(discovery["id"], "completed")
                result["steps_completed"].append("enrichment_completed")
            else:
                await cmd_queries.update_enrichment_status(
                    discovery["id"], "failed", "Enrichment process failed"
                )
                result["status"] = "error"
                result["message"] = "Enrichment failed"
                return result
        elif discovery["enrichment_status"] == "completed":
            result["steps_completed"].append("enrichment_already_completed")
        
        # Step 3: Check if ready for vetting
        if discovery["enrichment_status"] == "completed" and discovery["vetting_status"] == "pending":
            vetting_result = await _run_vetting_for_discovery(discovery)
            
            if vetting_result["success"]:
                result["steps_completed"].append("vetting_completed")
                result["vetting_score"] = vetting_result["score"]
                
                # Step 4: Create match if score is high enough
                if vetting_result["score"] >= 5.0 and not discovery["match_created"]:
                    match_result = await _create_match_and_review_task(discovery)
                    if match_result["success"]:
                        result["steps_completed"].append("match_created")
                        result["match_suggestion_id"] = match_result["match_id"]
                        result["review_task_id"] = match_result["review_task_id"]
                    else:
                        result["status"] = "partial"
                        result["message"] = "Vetting succeeded but match creation failed"
            else:
                result["status"] = "error" 
                result["message"] = f"Vetting failed: {vetting_result['error']}"
                return result
        
        # Determine next step
        if discovery["review_task_created"]:
            result["next_step"] = "awaiting_client_review"
        elif discovery["match_created"]:
            result["next_step"] = "creating_review_task"
        elif discovery["vetting_status"] == "completed":
            if discovery["vetting_score"] >= 50:
                result["next_step"] = "creating_match"
            else:
                result["next_step"] = "vetting_score_too_low"
        elif discovery["enrichment_status"] == "completed":
            result["next_step"] = "ready_for_vetting"
        else:
            result["next_step"] = "enrichment_in_progress"
        
        return result
        
    except Exception as e:
        logger.error(f"Error in discovery workflow for campaign {campaign_id}, media {media_id}: {e}")
        return {
            "status": "error",
            "message": f"Discovery workflow failed: {str(e)}",
            "steps_completed": result.get("steps_completed", [])
        }

async def _check_enrichment_needs(media_id: int) -> bool:
    """Check if media needs enrichment."""
    media = await media_queries.get_media_by_id_from_db(media_id)
    if not media:
        return True
    
    # Check if we have basic enrichment
    needs_enrichment = (
        media.get("last_enriched_timestamp") is None or
        media.get("quality_score") is None or
        media.get("ai_description") is None
    )
    
    # Check if we have enough analyzed episodes
    transcribed_count = await media_queries.count_transcribed_episodes_for_media(media_id)
    if transcribed_count < 3:
        needs_enrichment = True
    
    return needs_enrichment

async def _run_vetting_for_discovery(discovery: Dict[str, Any]) -> Dict[str, Any]:
    """Run vetting for a specific discovery."""
    try:
        # Get campaign and media data
        campaign_data = await campaign_queries.get_campaign_by_id(discovery["campaign_id"])
        if not campaign_data:
            return {"success": False, "error": "Campaign not found"}
        
        if not campaign_data.get("ideal_podcast_description"):
            return {"success": False, "error": "Campaign missing ideal_podcast_description"}
        
        # Run vetting
        vetting_agent = EnhancedVettingAgent(model_name="claude-sonnet-4-5")
        vetting_result = await vetting_agent.vet_media_for_campaign(
            discovery["media_id"], campaign_data
        )
        
        if vetting_result.get("status") == "success":
            # Store vetting results
            await cmd_queries.update_vetting_results(
                discovery["id"],
                vetting_result["vetting_score"],
                vetting_result.get("vetting_reasoning", ""),
                vetting_result.get("vetting_criteria_met", {}),
                "completed"
            )
            
            # Emit vetting completed event for notifications
            try:
                event_bus = get_event_bus()
                media_data = await media_queries.get_media_by_id_from_db(discovery["media_id"])
                
                vetting_event = Event(
                    event_type=EventType.VETTING_COMPLETED,
                    entity_id=str(discovery["media_id"]),  # Use media_id as entity
                    entity_type="media",
                    data={
                        "campaign_id": str(discovery["campaign_id"]),
                        "media_id": discovery["media_id"],
                        "media_name": media_data.get("name", "Unknown") if media_data else "Unknown",
                        "vetting_score": vetting_result["vetting_score"],
                        "vetting_reasoning": vetting_result.get("vetting_reasoning", ""),
                        "discovery_keyword": discovery["discovery_keyword"]
                    },
                    source="discovery_workflow"
                )
                await event_bus.publish(vetting_event)
                logger.info(f"Published vetting completed event for media {discovery['media_id']}")
            except Exception as event_error:
                logger.error(f"Error publishing vetting completed event: {event_error}")
            
            return {
                "success": True,
                "score": vetting_result["vetting_score"],
                "reasoning": vetting_result.get("vetting_reasoning", "")
            }
        else:
            # Store failure
            await cmd_queries.update_vetting_results(
                discovery["id"],
                0.0,
                vetting_result.get("message", "Vetting failed"),
                {},
                "failed"
            )
            
            return {
                "success": False,
                "error": vetting_result.get("message", "Vetting failed")
            }
    
    except Exception as e:
        logger.error(f"Error vetting discovery {discovery['id']}: {e}")
        return {"success": False, "error": str(e)}

async def _create_match_and_review_task(discovery: Dict[str, Any]) -> Dict[str, Any]:
    """Create match suggestion and review task for approved discovery."""
    try:
        # Check weekly match limit before creating
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Get person_id from campaign
            person_id = await conn.fetchval(
                "SELECT person_id FROM campaigns WHERE campaign_id = $1",
                discovery["campaign_id"]
            )
            
            if not person_id:
                return {"success": False, "error": "Campaign not found"}
            
            # Check and increment match count atomically
            result = await conn.fetchrow(
                "SELECT * FROM check_and_increment_weekly_matches($1, $2)",
                person_id, 1
            )
            
            if not result or not result['allowed']:
                logger.warning(f"Weekly match limit reached for person {person_id}: {result['message'] if result else 'Unknown error'}")
                # Mark discovery as limit reached
                await cmd_queries.update_vetting_results(
                    discovery["id"],
                    discovery["vetting_score"],
                    f"Match limit reached: {result['message'] if result else 'Weekly limit exceeded'}",
                    discovery.get("vetting_criteria_met", {}),
                    "limit_reached"
                )
                return {
                    "success": False, 
                    "error": f"Weekly match limit reached ({result['current_count']}/{result['weekly_limit']})" if result else "Match limit exceeded"
                }
        
        # ========================================================================
        # CHECKPOINT #2: Check email verification status BEFORE creating match
        # Based on: podcast_contact_verifier.md v2.5 - Phase 3
        # ========================================================================
        # Check that at least ONE email is verified and deliverable
        media_row = await conn.fetchrow(
            "SELECT media_id, contact_email FROM media WHERE media_id = $1",
            discovery["media_id"]
        )

        if not media_row or not media_row['contact_email']:
            logger.warning(f"Match creation blocked - no contact email for media {discovery['media_id']}")
            await cmd_queries.update_vetting_results(
                discovery["id"],
                discovery["vetting_score"],
                "No contact email available",
                discovery.get("vetting_criteria_met", {}),
                "blocked_no_email"
            )
            return {"success": False, "error": "No contact email"}

        # Parse comma-separated emails
        contact_email_raw = media_row['contact_email']
        contact_email_list = [e.strip().lower() for e in contact_email_raw.split(',') if e.strip()]

        if not contact_email_list:
            logger.warning(f"Match creation blocked - empty contact email for media {discovery['media_id']}")
            return {"success": False, "error": "No valid contact email"}

        # Check if email verification is enabled
        from podcast_outreach.services.verification.email_verifier import VERIFICATION_ENABLED

        if not VERIFICATION_ENABLED:
            # Bypass verification - use all emails from media.contact_email
            logger.info(
                f"Email verification DISABLED - bypassing checks for media {discovery['media_id']} "
                f"using all {len(contact_email_list)} email(s): {contact_email_list}"
            )
            verified_emails_string = contact_email_raw
        else:
            # Check verification status for ALL emails
            verified_emails = []
            pending_emails = []
            undeliverable_emails = []

            # Import EmailVerificationService for queueing/retry
            from podcast_outreach.services.verification.email_verifier import EmailVerificationService
            verifier = EmailVerificationService()

            for email in contact_email_list:
                email_status = await conn.fetchrow("""
                    SELECT
                        email,
                        verification_status,
                        is_deliverable,
                        do_not_contact,
                        status,
                        verification_checked_at,
                        is_disposable,
                        is_role_address,
                        accepts_all,
                        updated_at
                    FROM contact_status
                    WHERE email = $1
                """, email)

                if not email_status:
                    # Email not in contact_status table at all - queue for bulk verification
                    logger.info(f"Queueing {email} for bulk verification (not in contact_status)")

                    try:
                        # Queue for bulk verification (cheaper: $0.006/email)
                        await verifier.verify_email(email, verification_mode='bulk')

                        # SAFEGUARD 1: Verify database state - did queue actually work?
                        queue_check = await conn.fetchrow("""
                            SELECT email, verification_status FROM contact_status WHERE email = $1
                        """, email)

                        if not queue_check:
                            # BUG: Queue failed silently
                            logger.error(
                                f"CRITICAL: Email {email} failed to queue for verification. "
                                f"Bulk verification may have encountered API error."
                            )
                            # Mark as pending for retry
                            pending_emails.append(email)
                        else:
                            logger.info(f"Successfully queued {email} (status: {queue_check['verification_status']})")
                            pending_emails.append(email)

                    except Exception as queue_error:
                        logger.error(f"Error queueing {email} for bulk verification: {queue_error}")
                        pending_emails.append(email)

                elif email_status['verification_status'] == 'error':
                    # SAFEGUARD 2: Previous bulk verification failed with API error - retry queueing
                    logger.warning(
                        f"Email {email} has error status (previous bulk verification failed), "
                        f"re-queueing for bulk verification"
                    )

                    try:
                        # Force re-queue
                        await verifier.verify_email(email, verification_mode='bulk', force_refresh=True)
                        pending_emails.append(email)
                    except Exception as retry_error:
                        logger.error(f"Error re-queueing {email}: {retry_error}")
                        pending_emails.append(email)

                elif email_status['verification_status'] in ('queued', 'pending', 'processing'):
                    # SAFEGUARD 3: Check if email has been stuck in queued status for >48 hours
                    queued_at = email_status.get('updated_at')

                    if queued_at:
                        hours_queued = (datetime.now(timezone.utc) - queued_at).total_seconds() / 3600

                        if hours_queued > 48:
                            # Stuck for >48 hours - bulk verification may have failed/skipped
                            logger.warning(
                                f"Email {email} stuck in '{email_status['verification_status']}' status "
                                f"for {hours_queued:.1f} hours (>48h threshold), re-queueing"
                            )

                            try:
                                # Force re-queue
                                await verifier.verify_email(email, verification_mode='bulk', force_refresh=True)
                            except Exception as retry_error:
                                logger.error(f"Error re-queueing stuck email {email}: {retry_error}")

                    # Still pending verification
                    pending_emails.append(email)

                elif email_status['verification_status'] == 'deliverable' and \
                     email_status['is_deliverable'] and \
                     not email_status['do_not_contact'] and \
                     email_status['status'] not in ('bounced', 'cleaned'):
                    # SAFEGUARD 4: STRICT MODE - Only use 'deliverable' status (hardcoded safety)
                    # This prevents using emails with uncertain status ('unknown', 'risky')
                    verified_emails.append({
                        'email': email,
                        'verification_status': email_status['verification_status'],
                        'is_disposable': email_status.get('is_disposable', False),
                        'is_role_address': email_status.get('is_role_address', False),
                        'accepts_all': email_status.get('accepts_all', False)
                    })

                elif email_status['verification_status'] in ('unknown', 'risky'):
                    # Uncertain status - re-queue for verification
                    logger.info(
                        f"Email {email} has uncertain status '{email_status['verification_status']}', "
                        f"re-queueing for fresh verification"
                    )

                    try:
                        await verifier.verify_email(email, verification_mode='bulk', force_refresh=True)
                        pending_emails.append(email)
                    except Exception as retry_error:
                        logger.error(f"Error re-queueing uncertain email {email}: {retry_error}")
                        pending_emails.append(email)

                else:
                    # Email is undeliverable or blocked
                    undeliverable_emails.append(email)

            # Decision logic: Require at least ONE deliverable email
            if verified_emails:
                # SUCCESS: We have at least one deliverable email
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
                    f"Match creation approved for media {discovery['media_id']} - "
                    f"using {len(verified_emails)} verified email(s): {verified_email_addresses} "
                    f"({len(undeliverable_emails)} undeliverable, {len(pending_emails)} pending)"
                )

                # Store ALL verified emails (comma-separated, best first)
                # This will be saved to match_suggestions.verified_recipient_emails
                verified_emails_string = ', '.join(verified_email_addresses)

            elif pending_emails:
                # RETRY: Some emails still pending verification
                logger.info(
                    f"Match creation skipped - {len(pending_emails)} emails pending verification "
                    f"for media {discovery['media_id']}"
                )
                # Don't update vetting status - let it retry naturally
                return {
                    "success": False,
                    "error": "Email verification pending",
                    "retry_later": True,
                    "pending_emails": pending_emails
                }
            else:
                # SKIP: All emails are undeliverable (keep as pending for potential retry)
                logger.warning(
                    f"Match creation BLOCKED - all {len(undeliverable_emails)} emails undeliverable "
                    f"for media {discovery['media_id']} (will retry later)"
                )
                # Keep as 'pending' to allow retry if emails become deliverable or new ones are added
                # Store error for visibility without permanently blocking the discovery
                await cmd_queries.update_vetting_status(
                    discovery["id"],
                    "pending",
                    f"All contact emails undeliverable: {', '.join(undeliverable_emails)}"
                )
                return {
                    "success": False,
                    "error": "All contact emails undeliverable",
                    "verification_blocked": True,
                    "undeliverable_emails": undeliverable_emails
                }
        # ========================================================================

        # First, find the best matching episode
        best_episode_id = await _find_best_matching_episode(
            discovery["campaign_id"],
            discovery["media_id"]
        )

        # Create match suggestion
        match_payload = {
            "campaign_id": discovery["campaign_id"],
            "media_id": discovery["media_id"],
            "status": "pending_client_review",
            "quantitative_score": discovery["vetting_score"],
            "qualitative_assessment": discovery["vetting_reasoning"],
            "match_keywords": [discovery["discovery_keyword"]],
            "vetting_score": discovery["vetting_score"],
            "vetting_reasoning": discovery["vetting_reasoning"],
            "vetting_checklist": discovery.get("vetting_criteria_met", {}),
            "best_matching_episode_id": best_episode_id,  # Include best episode
            "verified_recipient_emails": verified_emails_string  # NEW: Store verified emails (quality-sorted)
        }

        try:
            match_suggestion = await match_queries.create_match_suggestion_in_db(match_payload)
            if not match_suggestion:
                return {"success": False, "error": "Failed to create match suggestion"}
        except QuotaExceededError as e:
            logger.warning(f"Match creation blocked due to quota limit: {e}")
            return {"success": False, "error": "Weekly match quota exceeded", "quota_exceeded": True}
        
        match_id = match_suggestion["match_id"]
        
        # Mark match created in discovery
        await cmd_queries.mark_match_created(discovery["id"], match_id)
        
        # Create review task for client
        review_task_payload = {
            "task_type": "match_suggestion",
            "related_id": match_id,
            "campaign_id": discovery["campaign_id"],
            "status": "pending",
            "notes": f"Pre-vetted match ready for client review. Vetting Score: {discovery['vetting_score']}"
        }
        
        review_task = await review_task_queries.create_review_task_in_db(review_task_payload)
        if review_task:
            review_task_id = review_task.get("review_task_id")
            await cmd_queries.mark_review_task_created(discovery["id"], review_task_id)
        
        return {
            "success": True,
            "match_id": match_id,
            "review_task_id": review_task.get("review_task_id") if review_task else None
        }
        
    except Exception as e:
        logger.error(f"Error creating match and review task for discovery {discovery['id']}: {e}")
        return {"success": False, "error": str(e)}

async def run_enrichment_pipeline() -> bool:
    """Process discoveries that need enrichment."""
    try:
        discoveries = await cmd_queries.get_discoveries_needing_enrichment(limit=50)
        
        if not discoveries:
            logger.info("No discoveries need enrichment at this time")
            return True
        
        logger.info(f"Processing enrichment for {len(discoveries)} discoveries")
        
        # Initialize required services for EnrichmentOrchestrator
        gemini_service = GeminiService()
        social_discovery_service = SocialDiscoveryService()
        data_merger = DataMergerService()
        enrichment_agent = EnrichmentAgent(gemini_service, social_discovery_service, data_merger)
        quality_service = QualityService()
        host_enricher = HostNameEnricher()

        enrichment_orchestrator = EnrichmentOrchestrator(enrichment_agent, quality_service, social_discovery_service, host_enricher)
        
        for discovery in discoveries:
            try:
                await cmd_queries.update_enrichment_status(discovery["id"], "in_progress")
                
                success = await enrichment_orchestrator.enrich_media(discovery["media_id"])
                
                if success:
                    await cmd_queries.update_enrichment_status(discovery["id"], "completed")
                    logger.info(f"Enrichment completed for discovery {discovery['id']}")
                else:
                    await cmd_queries.update_enrichment_status(
                        discovery["id"], "failed", "Enrichment process failed"
                    )
                    logger.error(f"Enrichment failed for discovery {discovery['id']}")
                    
            except Exception as e:
                await cmd_queries.update_enrichment_status(
                    discovery["id"], "failed", str(e)
                )
                logger.error(f"Error enriching discovery {discovery['id']}: {e}")
        
        return True
        
    except Exception as e:
        logger.error(f"Error in enrichment pipeline: {e}")
        return False

async def run_vetting_pipeline() -> bool:
    """Process discoveries ready for vetting, respecting weekly match limits."""
    try:
        discoveries = await cmd_queries.get_discoveries_ready_for_vetting(limit=20)

        if not discoveries:
            logger.info("No discoveries ready for vetting at this time")
            return True

        logger.info(f"Processing vetting for {len(discoveries)} discoveries")

        # Group discoveries by campaign to check limits efficiently
        discoveries_by_campaign = {}
        for discovery in discoveries:
            campaign_id = discovery["campaign_id"]
            if campaign_id not in discoveries_by_campaign:
                discoveries_by_campaign[campaign_id] = []
            discoveries_by_campaign[campaign_id].append(discovery)

        vetted_count = 0
        skipped_count = 0

        # Process each campaign's discoveries
        for campaign_id, campaign_discoveries in discoveries_by_campaign.items():
            # Check current match count for this campaign's user
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                match_status = await conn.fetchrow("""
                    SELECT
                        c.person_id,
                        cp.plan_type,
                        cp.current_weekly_matches,
                        cp.weekly_match_allowance,
                        cp.weekly_match_allowance - cp.current_weekly_matches as remaining_matches
                    FROM campaigns c
                    JOIN client_profiles cp ON c.person_id = cp.person_id
                    WHERE c.campaign_id = $1
                """, campaign_id)

                if not match_status:
                    logger.warning(f"Could not get match status for campaign {campaign_id}")
                    continue

                remaining_matches = match_status['remaining_matches']

                # Skip vetting if user is at or over limit
                if remaining_matches <= 0:
                    logger.info(
                        f"Skipping vetting for campaign {campaign_id}: "
                        f"User at limit ({match_status['current_weekly_matches']}/{match_status['weekly_match_allowance']})"
                    )

                    # Mark these discoveries as waiting for limit reset
                    for discovery in campaign_discoveries:
                        await cmd_queries.update_vetting_results(
                            discovery["id"],
                            discovery.get("vetting_score", 0),
                            f"Vetting paused - weekly match limit reached ({match_status['current_weekly_matches']}/{match_status['weekly_match_allowance']})",
                            {},
                            "limit_reached"
                        )
                        skipped_count += 1
                    continue

            # Process discoveries for this campaign
            for discovery in campaign_discoveries:
                try:
                    # Check if we still have room for matches
                    if remaining_matches <= 0:
                        await cmd_queries.update_vetting_results(
                            discovery["id"],
                            0,
                            "Vetting paused - weekly match limit reached during processing",
                            {},
                            "limit_reached"
                        )
                        skipped_count += 1
                        logger.info(f"Skipping discovery {discovery['id']} - limit reached during processing")
                        continue

                    await cmd_queries.update_enrichment_status(discovery["id"], "in_progress")

                    vetting_result = await _run_vetting_for_discovery(discovery)

                    if vetting_result["success"]:
                        logger.info(f"Vetting completed for discovery {discovery['id']}: score {vetting_result['score']}")
                        vetted_count += 1

                        # Auto-create matches for high scores
                        if vetting_result["score"] >= 5.0:
                            match_result = await _create_match_and_review_task(discovery)
                            if match_result["success"]:
                                logger.info(f"Match created for discovery {discovery['id']}: match {match_result['match_id']}")
                                # Decrement remaining matches after successful creation
                                remaining_matches -= 1
                    else:
                        logger.info(f"Vetting failed for discovery {discovery['id']}: {vetting_result['error']}")

                except Exception as e:
                    logger.error(f"Error vetting discovery {discovery['id']}: {e}")

        logger.info(f"Vetting pipeline completed: {vetted_count} vetted, {skipped_count} skipped due to limits")
        return True

    except Exception as e:
        logger.error(f"Error in vetting pipeline: {e}")
        return False

def parse_embedding(embedding: Any) -> Optional[np.ndarray]:
    """Convert various embedding formats to numpy array."""
    if embedding is None:
        return None
        
    # If it's already a numpy array
    if isinstance(embedding, np.ndarray):
        return embedding
    
    # If it's a list of numbers
    if isinstance(embedding, list) and all(isinstance(x, (int, float)) for x in embedding):
        return np.array(embedding)
    
    # If it's a string representation from PostgreSQL
    if isinstance(embedding, str):
        # Handle PostgreSQL vector format '[0.1, 0.2, ...]'
        if embedding.startswith('[') and embedding.endswith(']'):
            try:
                # Remove brackets and split by comma
                values = embedding[1:-1].split(',')
                return np.array([float(v.strip()) for v in values])
            except:
                pass
        
        # Handle numpy string representation like np.str_('[-0.009, 0.015, ...]')
        if embedding.startswith("np.str_('") and embedding.endswith("')"):
            clean_embedding = embedding[9:-2]  # Remove np.str_(' and ')
            try:
                return np.array(json.loads(clean_embedding))
            except:
                # Try regex parsing
                numbers = re.findall(r'-?\d+\.?\d*(?:[eE][+-]?\d+)?', clean_embedding)
                if numbers:
                    return np.array([float(x) for x in numbers])
    
    logger.warning(f"Could not parse embedding of type {type(embedding)}")
    return None

def cosine_similarity(vec1: np.ndarray, vec2: np.ndarray) -> float:
    """Calculate cosine similarity between two vectors."""
    try:
        norm_v1 = np.linalg.norm(vec1)
        norm_v2 = np.linalg.norm(vec2)
        
        if norm_v1 == 0 or norm_v2 == 0:
            return 0.0
        
        similarity = np.dot(vec1, vec2) / (norm_v1 * norm_v2)
        return float(similarity) if not np.isnan(similarity) else 0.0
    except Exception as e:
        logger.error(f"Error calculating cosine similarity: {e}")
        return 0.0

async def _find_best_matching_episode(
    campaign_id: uuid.UUID,
    media_id: int
) -> Optional[int]:
    """Find the best matching episode for a campaign and media pair using chunked embeddings."""
    try:
        # Use the new EpisodeMatcher that supports chunked embeddings
        from podcast_outreach.services.matches.episode_matcher import EpisodeMatcher

        matcher = EpisodeMatcher()
        best_episode_id = await matcher.find_best_matching_episode(str(campaign_id), media_id)

        if best_episode_id:
            logger.info(f"Found best episode {best_episode_id} for campaign {campaign_id} and media {media_id} using chunked embeddings")
        else:
            logger.info(f"No matching episode found for campaign {campaign_id} and media {media_id}")

        return best_episode_id

    except Exception as e:
        logger.error(f"Error finding best episode: {e}", exc_info=True)
        return None