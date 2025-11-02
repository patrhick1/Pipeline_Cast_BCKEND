# podcast_outreach/api/routers/pitches.py

import uuid
import asyncio
from fastapi import APIRouter, HTTPException, Depends, status, Query
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta, timezone

# Import schemas
from ..schemas.pitch_schemas import (
    PitchGenerationRequest,
    PitchGenerationResponse,
    PitchInDB,
    PitchGenerationInDB,
    PitchGenerationContentUpdate,
    ManualPitchCreateRequest,
    FollowUpPitchRequest,
    EmailTemplateInfo,
    TemplatePreviewRequest,
    TemplatePreviewResponse,
    BatchSendRequest,
    BulkPitchApprovalRequest
)

# Import services
from podcast_outreach.services.pitches.generator import PitchGeneratorService
from podcast_outreach.services.pitches.sender_v2 import PitchSenderServiceV2
from podcast_outreach.services.pitches.template_selector import get_followup_template_id, get_initial_pitch_template_id
from podcast_outreach.services.scheduler.scheduling_utils import add_business_days, schedule_all_remaining_followups, schedule_single_followup_pitch

# Import modular queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import campaigns as campaign_queries # For validation
from podcast_outreach.database.queries import media as media_queries # For validation
from podcast_outreach.database.queries import people as people_queries # For enrichment
from podcast_outreach.database.queries import client_profiles as client_profile_queries # For plan checking
from podcast_outreach.database.queries import match_suggestions as match_queries # For match validation

# Import dependencies for authentication
from ..dependencies import get_current_user, get_admin_user

import logging
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/pitches", tags=["Pitches"])


# ====== Helper Functions for Access Control ======

async def check_pitch_generation_access(user: dict) -> bool:
    """
    Check if user can access AI pitch generation based on their role and plan.
    
    Args:
        user: The current user dictionary from authentication
        
    Returns:
        True if user can access AI generation, False otherwise
    """
    # Admin and staff always have access
    if user.get("role") in ["admin", "staff"]:
        return True
    
    # For client users, check their plan type
    if user.get("role") == "client":
        person_id = user.get("person_id")
        if not person_id:
            logger.warning("Client user without person_id attempted AI pitch generation")
            return False
            
        client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
        
        if client_profile and client_profile.get("plan_type") in ["paid_basic", "paid_premium"]:
            return True
    
    return False


async def validate_campaign_ownership(campaign_id: uuid.UUID, user: dict) -> bool:
    """
    Validate that the user owns the campaign or has admin/staff privileges.
    
    Args:
        campaign_id: The UUID of the campaign
        user: The current user dictionary
        
    Returns:
        True if user owns the campaign or is admin/staff, False otherwise
    """
    # Admin/staff can access all campaigns
    if user.get("role") in ["admin", "staff"]:
        return True
    
    # Check if the user owns the campaign
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if campaign and campaign.get("person_id") == user.get("person_id"):
        return True
    
    return False


async def validate_match_ownership(match_id: int, user: dict) -> bool:
    """
    Validate that the user owns the match (through campaign ownership).
    
    Args:
        match_id: The ID of the match suggestion
        user: The current user dictionary
        
    Returns:
        True if user owns the match's campaign or is admin/staff, False otherwise
    """
    # Admin/staff can access all matches
    if user.get("role") in ["admin", "staff"]:
        return True
    
    # Get the match and check campaign ownership
    match = await match_queries.get_match_suggestion_by_id_from_db(match_id)
    if not match:
        return False
    
    return await validate_campaign_ownership(match.get("campaign_id"), user)

@router.get("/templates", response_model=List[EmailTemplateInfo], summary="Get Available Email Templates")
async def get_email_templates(
    user: dict = Depends(get_current_user)
):
    """
    Get list of available email templates for manual pitch creation.  
    Available to all users (free and paid).
    Returns templates sorted by recommended usage order.
    """
    from podcast_outreach.services.pitches.mail_merge import mail_merge_service
    
    try:
        templates = await mail_merge_service.get_available_templates(target_media_type='podcast')
        return templates
    except Exception as e:
        logger.error(f"Error fetching email templates: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch email templates: {str(e)}"
        )

@router.post("/templates/preview", response_model=TemplatePreviewResponse, summary="Preview Email Template")
async def preview_email_template(
    request: TemplatePreviewRequest,
    user: dict = Depends(get_current_user)
):
    """
    Preview how an email template will look with actual data from a match.
    Available to all users for their own matches.
    """
    from podcast_outreach.services.pitches.mail_merge import mail_merge_service
    
    # Validate match ownership
    if not await validate_match_ownership(request.match_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to preview templates for this match"
        )
    
    try:
        preview = await mail_merge_service.preview_template(
            template_id=request.template_id,
            match_id=request.match_id,
            user=user
        )
        return TemplatePreviewResponse(**preview)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"Error previewing template: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to preview template: {str(e)}"
        )

@router.get("/capabilities", summary="Check User's Pitch Generation Capabilities")
async def get_pitch_generation_capabilities(
    user: dict = Depends(get_current_user)
):
    """
    Check what pitch generation features are available to the current user.
    Returns information about manual and AI pitch generation access.
    """
    try:
        # Get user's plan information
        person_id = user.get("person_id")
        plan_type = "admin"  # Default for admin/staff
        
        if user.get("role") == "client" and person_id:
            client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
            if client_profile:
                plan_type = client_profile.get("plan_type", "free")
            else:
                # Create a default profile if none exists
                await client_profile_queries.ensure_client_profile_exists(person_id)
                plan_type = "free"
        elif user.get("role") in ["admin", "staff"]:
            plan_type = "admin"
        
        # Check AI generation access
        has_ai_access = await check_pitch_generation_access(user)
        
        return {
            "user_role": user.get("role"),
            "plan_type": plan_type,
            "capabilities": {
                "manual_pitch_creation": True,  # Everyone can create manual pitches
                "ai_pitch_generation": has_ai_access,
                "view_templates": True,  # Everyone can view templates
                "use_templates": has_ai_access,  # Only paid users can use templates for AI generation
                "send_via_nylas": True,  # Email sending via Nylas
            },
            "limits": {
                "ai_generations_per_month": "unlimited" if has_ai_access else 0,
                "manual_pitches": "unlimited"
            },
            "upgrade_message": None if has_ai_access else "Upgrade to Premium to unlock AI-powered pitch generation and save hours of writing time."
        }
        
    except Exception as e:
        logger.error(f"Error checking pitch generation capabilities: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to check capabilities: {str(e)}"
        )

@router.get("/metrics", summary="Get Pitch Metrics for Current User")
async def get_pitch_metrics(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    days: int = Query(30, ge=1, le=365, description="Number of days to look back"),
    user: dict = Depends(get_current_user)
):
    """
    Get pitch performance metrics for the current user.
    Returns statistics on pitch states, open rates, reply rates, etc.
    Can be filtered by campaign and time period.
    """
    from datetime import timedelta
    from podcast_outreach.database.connection import get_db_pool

    try:
        person_id = user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        pool = await get_db_pool()

        # Build the base query with user filtering
        base_conditions = ["c.person_id = $1"]
        params = [person_id]

        # Add campaign filter if provided
        if campaign_id:
            base_conditions.append(f"p.campaign_id = ${len(params) + 1}")
            params.append(campaign_id)

        # Add date filter
        if days:
            base_conditions.append(f"p.created_at >= NOW() - INTERVAL '{days} days'")

        where_clause = " AND ".join(base_conditions)

        async with pool.acquire() as conn:
            # Get overall pitch metrics
            metrics_query = f"""
            SELECT
                COUNT(*) as total_pitches,
                COUNT(CASE WHEN p.pitch_state = 'sent' THEN 1 END) as sent,
                COUNT(CASE WHEN p.pitch_state = 'clicked' THEN 1 END) as clicked,
                COUNT(CASE WHEN p.pitch_state IN ('replied', 'replied_interested') THEN 1 END) as replied,
                COUNT(CASE WHEN p.pitch_state = 'bounced' THEN 1 END) as bounced,
                COUNT(CASE WHEN p.pitch_state IN ('live', 'paid') THEN 1 END) as converted,
                COUNT(CASE WHEN p.click_count > 0 THEN 1 END) as total_clicked,
                AVG(p.click_count) as avg_clicks_per_pitch
            FROM pitches p
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            WHERE {where_clause}
            """

            metrics = await conn.fetchrow(metrics_query, *params)

        # Calculate rates
        total = metrics['total_pitches'] or 0
        sent = metrics['sent'] or 0
        clicked = metrics['total_clicked'] or 0
        replied = metrics['replied'] or 0
        converted = metrics['converted'] or 0

        return {
            "total_sent": sent,
            "click_rate": round((clicked / sent * 100) if sent > 0 else 0, 2),
            "reply_rate": round((replied / sent * 100) if sent > 0 else 0, 2),
            "acceptance_rate": round((converted / sent * 100) if sent > 0 else 0, 2),
            "average_response_time": -1, # Placeholder
            "by_status": {
              "pending": total - sent,
              "clicked": clicked,
              "replied": replied,
              "accepted": converted,
              "rejected": metrics['bounced'] or 0
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching pitch metrics: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch pitch metrics: {str(e)}"
        )

@router.post("/generate-batch", status_code=status.HTTP_202_ACCEPTED, summary="Generate Pitches for Multiple Matches")
async def generate_pitches_batch_api(
    requests: List[PitchGenerationRequest],
    user: dict = Depends(get_current_user)
):
    """
    Generate pitches for multiple approved matches with different templates.
    Each request can specify a different template for each match.
    Available to paid users and admin/staff.

    PERFORMANCE: Batches of 5+ pitches use parallel generation (10x faster).

    Example request body:
    [
        {"match_id": 1, "pitch_template_id": "template_1"},
        {"match_id": 2, "pitch_template_id": "template_2"},
        {"match_id": 3, "pitch_template_id": "template_1"}
    ]
    """
    # Check if user has access to AI pitch generation
    has_ai_access = await check_pitch_generation_access(user)
    if not has_ai_access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="AI pitch generation is a paid feature. Please upgrade your plan."
        )

    generator_service = PitchGeneratorService()

    # Import config for parallel threshold
    from podcast_outreach.services.pitches.config import PARALLEL_BATCH_THRESHOLD

    # Decide whether to use parallel or sequential based on batch size
    use_parallel = len(requests) >= PARALLEL_BATCH_THRESHOLD

    if use_parallel:
        logger.info(f"Using PARALLEL generation for {len(requests)} pitches (threshold: {PARALLEL_BATCH_THRESHOLD})")

        # Validate all matches upfront for parallel processing
        validated_requests = []
        validation_failures = []

        for request in requests:
            # Validate match ownership for client users
            if user.get("role") == "client":
                if not await validate_match_ownership(request.match_id, user):
                    validation_failures.append({
                        "match_id": request.match_id,
                        "error": "You don't have permission to generate pitches for this match"
                    })
                    continue

            # Select appropriate template based on pitch type and user role
            pitch_type = getattr(request, 'pitch_type', 'initial')
            if pitch_type == "initial":
                selected_template_id = get_initial_pitch_template_id(
                    user=user,
                    requested_template_id=request.pitch_template_id
                )
            else:
                selected_template_id = get_followup_template_id(
                    pitch_type=pitch_type,
                    user=user,
                    requested_template_id=request.pitch_template_id
                )

            validated_requests.append({
                "match_id": request.match_id,
                "pitch_template_id": selected_template_id,
                "pitch_type": pitch_type,
                "parent_pitch_gen_id": getattr(request, 'parent_pitch_gen_id', None),
                "follow_up_delay_days": getattr(request, 'follow_up_delay_days', None)
            })

        # Generate pitches in parallel
        batch_result = await generator_service.generate_pitches_for_matches_parallel(
            match_requests=validated_requests
        )

        # Format results to match expected structure
        results = {
            "successful": [
                {
                    "match_id": p.get("match_id"),
                    "pitch_gen_id": p.get("pitch_gen_id"),
                    "message": p.get("message")
                }
                for p in batch_result.get("successful_pitches", [])
            ],
            "failed": [
                {
                    "match_id": p.get("match_id"),
                    "error": p.get("message") or p.get("error_details")
                }
                for p in batch_result.get("failed_pitches", [])
            ] + validation_failures,
            "duplicates": [
                {
                    "match_id": p.get("match_id"),
                    "message": p.get("message"),
                    "existing_pitch_gen_id": p.get("pitch_gen_id")
                }
                for p in batch_result.get("duplicate_pitches", [])
            ]
        }

        return {
            "status": "completed",
            "message": (
                f"Parallel batch generation completed in {batch_result.get('elapsed_time_seconds', 0)}s. "
                f"Success: {batch_result.get('successful', 0)}, "
                f"Failed: {batch_result.get('failed', 0)}, "
                f"Duplicates: {batch_result.get('duplicates', 0)}"
            ),
            "results": results,
            "performance": {
                "mode": "parallel",
                "total_time_seconds": batch_result.get('elapsed_time_seconds', 0),
                "average_time_per_pitch": batch_result.get('average_time_per_pitch', 0),
                "total_token_usage": batch_result.get('total_token_usage', {})
            }
        }

    else:
        # Use sequential generation for small batches (< 5 pitches)
        logger.info(f"Using SEQUENTIAL generation for {len(requests)} pitches (threshold: {PARALLEL_BATCH_THRESHOLD})")
        results = {"successful": [], "failed": []}

        for request in requests:
            try:
                # Validate match ownership for client users
                if user.get("role") == "client":
                    if not await validate_match_ownership(request.match_id, user):
                        results["failed"].append({
                            "match_id": request.match_id,
                            "error": "You don't have permission to generate pitches for this match"
                        })
                        continue
                # Select appropriate template based on pitch type and user role
                pitch_type = getattr(request, 'pitch_type', 'initial')
                if pitch_type == "initial":
                    selected_template_id = get_initial_pitch_template_id(
                        user=user,
                        requested_template_id=request.pitch_template_id
                    )
                else:
                    selected_template_id = get_followup_template_id(
                        pitch_type=pitch_type,
                        user=user,
                        requested_template_id=request.pitch_template_id
                    )

                result = await generator_service.generate_pitch_for_match(
                    match_id=request.match_id,
                    pitch_template_id=selected_template_id,
                    pitch_type=pitch_type,
                    parent_pitch_gen_id=getattr(request, 'parent_pitch_gen_id', None),
                    follow_up_delay_days=getattr(request, 'follow_up_delay_days', None)
                )

                if result.get("status") == "success":
                    results["successful"].append({
                        "match_id": request.match_id,
                        "pitch_gen_id": result.get("pitch_gen_id"),
                        "message": result.get("message")
                    })
                else:
                    results["failed"].append({
                        "match_id": request.match_id,
                        "error": result.get("message")
                    })

            except Exception as e:
                logger.exception(f"Error generating pitch for match {request.match_id}: {e}")
                results["failed"].append({
                    "match_id": request.match_id,
                    "error": str(e)
                })

        return {
            "status": "completed",
            "message": f"Sequential batch generation completed. Success: {len(results['successful'])}, Failed: {len(results['failed'])}",
            "results": results,
            "performance": {
                "mode": "sequential"
            }
        }

@router.post("/generate", response_model=PitchGenerationResponse, status_code=status.HTTP_202_ACCEPTED, summary="Generate Pitch for Approved Match")
async def generate_pitch_for_match_api(
    request_data: PitchGenerationRequest,
    user: dict = Depends(get_current_user)
):
    """
    Triggers the AI-powered generation of a pitch email for an approved match suggestion.
    Available to paid users and admin/staff.
    """
    # Check if user has access to AI pitch generation
    has_ai_access = await check_pitch_generation_access(user)
    if not has_ai_access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, 
            detail="AI pitch generation is a paid feature. Please upgrade your plan."
        )
    
    # Validate match ownership for client users
    if user.get("role") == "client":
        if not await validate_match_ownership(request_data.match_id, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to generate pitches for this match"
            )
    generator_service = PitchGeneratorService()
    try:
        # Select appropriate template based on pitch type and user role
        if request_data.pitch_type == "initial":
            selected_template_id = get_initial_pitch_template_id(
                user=user,
                requested_template_id=request_data.pitch_template_id
            )
        else:
            selected_template_id = get_followup_template_id(
                pitch_type=request_data.pitch_type,
                user=user,
                requested_template_id=request_data.pitch_template_id
            )

        result = await generator_service.generate_pitch_for_match(
            match_id=request_data.match_id,
            pitch_template_id=selected_template_id,
            pitch_type=request_data.pitch_type,
            parent_pitch_gen_id=request_data.parent_pitch_gen_id,
            follow_up_delay_days=request_data.follow_up_delay_days
        )
        
        if result.get("status") == "failed":
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result.get("message"))
        
        return PitchGenerationResponse(**result)
    except HTTPException:
        raise # Re-raise FastAPI HTTPExceptions
    except Exception as e:
        logger.exception(f"Error generating pitch for match {request_data.match_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred during pitch generation: {str(e)}")

@router.post("/create-manual", response_model=PitchGenerationResponse, status_code=status.HTTP_201_CREATED, summary="Create Manual Pitch")
async def create_manual_pitch(
    request_data: ManualPitchCreateRequest,
    user: dict = Depends(get_current_user)
):
    """
    Create a manual pitch without AI generation.
    Available to all users (free and paid) for their own campaigns.
    
    Two modes:
    1. Template mode: Use template_id for mail merge (recommended for free users)
    2. Manual mode: Provide subject_line and body_text directly
    """
    # Import mail merge service
    from podcast_outreach.services.pitches.mail_merge import mail_merge_service
    
    # Validate that either template_id OR (subject_line AND body_text) is provided
    if request_data.template_id:
        # Template mode
        if request_data.subject_line or request_data.body_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot provide both template_id and manual content. Choose one method."
            )
    else:
        # Manual mode
        if not request_data.subject_line or not request_data.body_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Must provide either template_id or both subject_line and body_text"
            )
    
    # Validate match ownership
    if not await validate_match_ownership(request_data.match_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to create pitches for this match"
        )
    
    try:
        # Get match details
        match = await match_queries.get_match_suggestion_by_id_from_db(request_data.match_id)
        if not match:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Match with ID {request_data.match_id} not found"
            )
        
        if not match.get("client_approved"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Match must be approved before creating a pitch"
            )
        
        campaign_id = match.get("campaign_id")
        media_id = match.get("media_id")
        
        # Get media data for default email if not provided
        media_data = await media_queries.get_media_by_id_from_db(media_id)
        recipient_email = request_data.recipient_email or (media_data.get('contact_email') if media_data else None)
        
        # Determine subject and body based on mode
        if request_data.template_id:
            # Template mode - use mail merge
            try:
                merge_result = await mail_merge_service.preview_template(
                    template_id=request_data.template_id,
                    match_id=request_data.match_id,
                    user=user
                )
                subject_line = merge_result['subject']
                body_text = merge_result['body']
                template_used = request_data.template_id
            except Exception as e:
                logger.error(f"Mail merge failed: {e}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to merge template: {str(e)}"
                )
        else:
            # Manual mode - use provided content
            subject_line = request_data.subject_line
            body_text = request_data.body_text
            template_used = None
        
        # Get the next sequence number for this match
        sequence_number = await pitch_gen_queries.get_next_sequence_number(request_data.match_id)
        
        # Create pitch generation record (marked as manual)
        pitch_gen_data = {
            "campaign_id": campaign_id,
            "media_id": media_id,
            "match_id": request_data.match_id,
            "pitch_type": request_data.pitch_type,
            "sequence_number": sequence_number,
            "parent_pitch_gen_id": request_data.parent_pitch_gen_id,
            "template_id": template_used,  # Will be the template_id if used, None if manual
            "draft_text": body_text,
            "ai_model_used": "manual",  # Indicates manual creation
            "pitch_topic": "Manual Pitch",
            "temperature": 0.0,  # No AI temperature for manual
            "generation_status": "manual",
            "send_ready_bool": True,  # Manual pitches are immediately ready
            "follow_up_delay_days": request_data.follow_up_delay_days
        }
        
        created_pitch_gen = await pitch_gen_queries.create_pitch_generation_in_db(pitch_gen_data)
        if not created_pitch_gen:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to save pitch generation to database"
            )
        
        # Create pitch record
        pitch_data = {
            "campaign_id": campaign_id,
            "media_id": media_id,
            "attempt_no": 1,
            "match_score": match.get("match_score"),
            "matched_keywords": match.get("matched_keywords"),
            "score_evaluated_at": datetime.utcnow(),
            "outreach_type": "cold_email",
            "subject_line": subject_line,
            "body_snippet": body_text[:250] if body_text else "",
            "pitch_gen_id": created_pitch_gen['pitch_gen_id'],
            "pitch_state": "ready_to_send",  # Manual pitches are immediately ready to send
            "client_approval_status": "approved",  # Manual pitches are pre-approved by the creator
            "recipient_email": recipient_email  # Include recipient email
        }

        # Extract person_id from authenticated user for audit trail
        user_person_id = user.get('person_id')

        created_pitch = await pitch_queries.create_pitch_in_db(pitch_data, created_by=user_person_id)
        if not created_pitch:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to save pitch record to database"
            )
        
        # Return response in same format as AI generation
        return PitchGenerationResponse(
            pitch_gen_id=created_pitch_gen['pitch_gen_id'],
            campaign_id=campaign_id,
            media_id=media_id,
            generated_at=created_pitch_gen.get('generated_at', datetime.utcnow()),
            status="success",
            message="Manual pitch created successfully" + (f" using template {template_used}" if template_used else ""),
            pitch_text_preview=body_text[:500] + "..." if len(body_text) > 500 else body_text,
            subject_line_preview=subject_line
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error creating manual pitch for match {request_data.match_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An unexpected error occurred during manual pitch creation: {str(e)}"
        )

@router.patch("/generations/{pitch_gen_id}/approve", response_model=PitchGenerationInDB, summary="Approve a Generated Pitch")
async def approve_pitch_generation_api(
    pitch_gen_id: int,
    user: dict = Depends(get_current_user)
):
    """
    Approves a generated pitch, marking it as ready to send.
    Staff or Admin access required.
    """
    try:
        approved_pitch_gen = await pitch_gen_queries.approve_pitch_generation(
            pitch_gen_id=pitch_gen_id,
            reviewer_id=user["username"]
        )
        if not approved_pitch_gen:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation with ID {pitch_gen_id} not found or could not be approved.")

        return PitchGenerationInDB(**approved_pitch_gen)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error approving pitch generation {pitch_gen_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred during pitch approval: {str(e)}")

@router.post("/generations/bulk-approve", status_code=status.HTTP_200_OK, summary="Bulk Approve Multiple Pitch Generations")
async def bulk_approve_pitch_generations_api(
    request: BulkPitchApprovalRequest,
    user: dict = Depends(get_current_user)
):
    """
    Bulk approve multiple AI-generated pitches (initial and follow-ups) at once.

    This endpoint allows approving entire pitch sequences or multiple pitches from
    different campaigns in a single request. Each pitch is marked as send-ready
    and its associated review task is completed.

    Access:
    - Clients can approve pitches from their own campaigns
    - Admin/staff can approve any pitches

    Example request body:
    {
        "pitch_gen_ids": [435, 434, 433, 432, 245, 244, 243],
        "notes": "Approved batch of initial and follow-up pitches"
    }

    Returns:
    - Summary of successful and failed approvals
    - Detailed results for each pitch_gen_id
    """
    try:
        # Validate that at least one pitch_gen_id is provided
        if not request.pitch_gen_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No pitch generation IDs provided"
            )

        # For client users, verify ownership of all pitches first
        if user.get("role") == "client":
            person_id = user.get("person_id")
            for pitch_gen_id in request.pitch_gen_ids:
                pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
                if not pitch_gen:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Pitch generation {pitch_gen_id} not found"
                    )

                # Get campaign and verify ownership
                campaign = await campaign_queries.get_campaign_by_id(pitch_gen.get("campaign_id"))
                if not campaign or campaign.get("person_id") != person_id:
                    logger.warning(
                        f"Client {user.get('username')} attempted to bulk approve pitch_gen_id "
                        f"{pitch_gen_id} for campaign they don't own"
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"You don't have permission to approve pitch generation {pitch_gen_id}"
                    )

        # Process bulk approval
        results = await pitch_gen_queries.bulk_approve_pitch_generations(
            pitch_gen_ids=request.pitch_gen_ids,
            reviewer_id=user.get("username")
        )

        # Log the operation
        logger.info(
            f"User {user.get('username')} bulk approved {len(request.pitch_gen_ids)} pitch generations: "
            f"{len(results['successful'])} successful, {len(results['failed'])} failed"
        )

        return {
            "message": f"Bulk approval completed",
            "total": results["total"],
            "successful_count": len(results["successful"]),
            "failed_count": len(results["failed"]),
            "successful_ids": results["successful"],
            "failed_ids": results["failed"],
            "details": results["details"]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in bulk pitch approval: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An unexpected error occurred during bulk approval: {str(e)}"
        )

@router.post("/{pitch_id}/send", status_code=status.HTTP_202_ACCEPTED, summary="Send Pitch via Nylas")
async def send_pitch_api(
    pitch_id: int,
    user: dict = Depends(get_current_user)
):
    """
    Sends an approved pitch via Nylas email service.
    Staff or Admin access required.

    Note: If the pitch has sequence_number > 1 (follow-up), it will be scheduled instead of sent immediately.
    """
    sender_service = PitchSenderServiceV2()
    try:
        pitch_record = await pitch_queries.get_pitch_by_id(pitch_id)
        if not pitch_record:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch record with ID {pitch_id} not found.")

        pitch_gen_id = pitch_record.get('pitch_gen_id')
        if not pitch_gen_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Pitch record {pitch_id} is not linked to a pitch generation.")

        pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
        if not pitch_gen_record or not pitch_gen_record.get('send_ready_bool'):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Pitch generation {pitch_gen_id} is not marked as send-ready.")

        # CHECK SEQUENCE NUMBER - Schedule if follow-up (seq 2+)
        sequence_number = pitch_gen_record.get('sequence_number', 1)
        if sequence_number > 1:
            # This is a follow-up - schedule it instead of sending
            logger.info(f"Pitch {pitch_gen_id} is a follow-up (sequence {sequence_number}) - scheduling instead of sending")
            schedule_result = await schedule_single_followup_pitch(pitch_gen_id)

            if not schedule_result.get("success"):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=schedule_result.get("message")
                )

            return {
                "message": schedule_result.get("message"),
                "status": "scheduled",
                "action": "scheduled",
                "scheduled_for": schedule_result.get("scheduled_for"),
                "sequence_number": schedule_result.get("sequence_number"),
                "pitch_type": schedule_result.get("pitch_type")
            }

        # Sequence 1 (initial pitch) - send immediately
        result = await sender_service.send_pitch(pitch_gen_id=pitch_gen_id)

        if not result.get("success"):
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result.get("message"))

        return {
            "message": result.get("message"),
            "status": "accepted",
            "action": "sent"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error sending pitch {pitch_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred during pitch sending: {str(e)}")

@router.post("/send-nylas/{pitch_gen_id}", status_code=status.HTTP_202_ACCEPTED, summary="Send Pitch via Nylas")
async def send_pitch_via_nylas(
    pitch_gen_id: int,
    user: dict = Depends(get_current_user)
):
    """
    Sends an approved pitch via Nylas email service.
    Requires the campaign to have a configured Nylas grant ID.
    Clients can send their own pitches, admin/staff can send any pitch.

    Note: If the pitch has sequence_number > 1 (follow-up), it will be scheduled instead of sent immediately.
    """
    sender_service_v2 = PitchSenderServiceV2()

    try:
        # Verify pitch generation exists and is ready to send
        pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
        if not pitch_gen_record:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation {pitch_gen_id} not found.")

        if not pitch_gen_record.get('send_ready_bool'):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Pitch generation {pitch_gen_id} is not marked as send-ready.")

        # Get campaign and verify it has Nylas configured
        campaign_id = pitch_gen_record.get('campaign_id')
        campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)

        # Authorization check - clients can only send their own pitches
        if user.get("role") == "client":
            if not campaign_data or campaign_data.get('person_id') != user.get('person_id'):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to send this pitch.")

        if not campaign_data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign {campaign_id} not found.")

        # Verify campaign has at least one active Nylas account configured
        grant_ids = await campaign_queries.get_campaign_grant_ids(campaign_id)
        if not grant_ids:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Campaign {campaign_id} does not have any active Nylas email accounts configured.")

        # CHECK SEQUENCE NUMBER - Schedule if follow-up (seq 2+)
        sequence_number = pitch_gen_record.get('sequence_number', 1)
        if sequence_number > 1:
            # This is a follow-up - schedule it instead of sending
            logger.info(f"Pitch {pitch_gen_id} is a follow-up (sequence {sequence_number}) - scheduling instead of sending")
            schedule_result = await schedule_single_followup_pitch(pitch_gen_id)

            if not schedule_result.get("success"):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=schedule_result.get("message")
                )

            return {
                "message": schedule_result.get("message"),
                "status": "scheduled",
                "action": "scheduled",
                "scheduled_for": schedule_result.get("scheduled_for"),
                "sequence_number": schedule_result.get("sequence_number"),
                "pitch_type": schedule_result.get("pitch_type"),
                "delay_days": schedule_result.get("delay_days")
            }

        # Sequence 1 (initial pitch) - send immediately
        # Force the email provider to Nylas for this send
        campaign_data['email_provider'] = 'nylas'

        # Send the pitch using the V2 service (which will use Nylas)
        result = await sender_service_v2.send_pitch(pitch_gen_id=pitch_gen_id, current_user=user)

        if not result.get("success"):
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result.get("message"))

        return {
            "message": result.get("message"),
            "status": "accepted",
            "action": "sent",
            "provider": "nylas",
            "nylas_message_id": result.get("nylas_message_id")
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error sending pitch {pitch_gen_id} via Nylas: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {str(e)}")

@router.post("/send-batch-nylas", status_code=status.HTTP_202_ACCEPTED, summary="Send Multiple Pitches via Nylas")
async def send_pitches_batch_nylas(
    request: BatchSendRequest,
    user: dict = Depends(get_current_user)
):
    """
    Sends multiple approved pitches via Nylas email service.
    Each pitch generation must be from a campaign with a configured Nylas grant ID.
    Clients can send their own pitches, admin/staff can send any pitch.

    Important: Pitches with sequence_number = 1 (initial) are sent immediately.
               Pitches with sequence_number > 1 (follow-ups) are scheduled instead.

    Example request body:
    {"pitch_gen_ids": [1, 2, 3, 4, 5]}
    """

    sender_service_v2 = PitchSenderServiceV2()
    results = {"sent": [], "scheduled": [], "failed": []}

    for pitch_gen_id in request.pitch_gen_ids:
        try:
            # Verify pitch generation exists and is ready to send
            pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
            if not pitch_gen_record:
                results["failed"].append({
                    "pitch_gen_id": pitch_gen_id,
                    "error": f"Pitch generation {pitch_gen_id} not found."
                })
                continue

            if not pitch_gen_record.get('send_ready_bool'):
                results["failed"].append({
                    "pitch_gen_id": pitch_gen_id,
                    "error": f"Pitch generation {pitch_gen_id} is not marked as send-ready."
                })
                continue

            # Get campaign and verify it has Nylas configured
            campaign_id = pitch_gen_record.get('campaign_id')
            campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)

            # Authorization check - clients can only send their own pitches
            if user.get("role") == "client":
                if not campaign_data or campaign_data.get('person_id') != user.get('person_id'):
                    results["failed"].append({
                        "pitch_gen_id": pitch_gen_id,
                        "error": "Not authorized to send this pitch."
                    })
                    continue

            if not campaign_data:
                results["failed"].append({
                    "pitch_gen_id": pitch_gen_id,
                    "error": f"Campaign {campaign_id} not found."
                })
                continue

            # Verify campaign has at least one active Nylas account configured
            grant_ids = await campaign_queries.get_campaign_grant_ids(campaign_id)
            if not grant_ids:
                results["failed"].append({
                    "pitch_gen_id": pitch_gen_id,
                    "error": f"Campaign {campaign_id} does not have any active Nylas email accounts configured."
                })
                continue

            # CHECK SEQUENCE NUMBER - Schedule if follow-up (seq 2+)
            sequence_number = pitch_gen_record.get('sequence_number', 1)

            if sequence_number > 1:
                # This is a follow-up - schedule it instead of sending
                logger.info(f"Pitch {pitch_gen_id} is a follow-up (sequence {sequence_number}) - scheduling instead of sending")
                schedule_result = await schedule_single_followup_pitch(pitch_gen_id)

                if schedule_result.get("success"):
                    results["scheduled"].append({
                        "pitch_gen_id": pitch_gen_id,
                        "sequence_number": schedule_result.get("sequence_number"),
                        "pitch_type": schedule_result.get("pitch_type"),
                        "scheduled_for": schedule_result.get("scheduled_for"),
                        "message": schedule_result.get("message")
                    })
                else:
                    results["failed"].append({
                        "pitch_gen_id": pitch_gen_id,
                        "error": schedule_result.get("message")
                    })
            else:
                # Sequence 1 (initial pitch) - send immediately
                # Force the email provider to Nylas for this send
                campaign_data['email_provider'] = 'nylas'

                # Send the pitch using the V2 service
                result = await sender_service_v2.send_pitch(pitch_gen_id=pitch_gen_id, current_user=user)

                if result.get("success"):
                    results["sent"].append({
                        "pitch_gen_id": pitch_gen_id,
                        "message": result.get("message"),
                        "nylas_message_id": result.get("nylas_message_id")
                    })
                else:
                    results["failed"].append({
                        "pitch_gen_id": pitch_gen_id,
                        "error": result.get("message")
                    })

        except Exception as e:
            logger.exception(f"Error processing pitch {pitch_gen_id} via Nylas: {e}")
            results["failed"].append({
                "pitch_gen_id": pitch_gen_id,
                "error": str(e)
            })

    return {
        "status": "completed",
        "message": f"Batch operation completed. Sent: {len(results['sent'])}, Scheduled: {len(results['scheduled'])}, Failed: {len(results['failed'])}",
        "provider": "nylas",
        "results": results
    }

@router.post("/send-sequence/{match_id}", response_model=Dict, summary="Send Initial Pitch and Schedule All Follow-ups")
async def send_pitch_sequence(
    match_id: int,
    user: dict = Depends(get_current_user)
):
    """
    Send the initial pitch and automatically schedule all follow-ups for a match.
    This provides a single-button solution for the frontend to send an entire pitch sequence.
    
    The endpoint will:
    1. Send the initial pitch (sequence_number = 1) immediately
    2. Schedule all follow-ups based on their follow_up_delay_days
    3. Return the status of what was sent and scheduled
    
    Returns:
    - Initial pitch send status
    - List of scheduled follow-ups with their scheduled times
    """
    
    try:
        # 1. Get all pitches for this match
        all_pitches = await pitch_gen_queries.get_pitch_generations_by_match(match_id)
        if not all_pitches:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, 
                detail=f"No pitches found for match {match_id}"
            )
        
        # 2. Sort by sequence_number to ensure proper order
        all_pitches_sorted = sorted(all_pitches, key=lambda x: x.get('sequence_number', 999))
        
        # 3. Find the initial pitch (sequence_number = 1)
        initial_pitch = next((p for p in all_pitches_sorted if p.get('sequence_number') == 1), None)
        if not initial_pitch:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, 
                detail=f"No initial pitch (sequence_number=1) found for match {match_id}"
            )
        
        # 4. Verify ownership for client users
        if user.get("role") == "client":
            campaign_id = initial_pitch.get('campaign_id')
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign or campaign.get('person_id') != user.get('person_id'):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You don't have permission to send pitches for this match"
                )
        
        # 5. Check if initial pitch is already sent
        initial_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(initial_pitch['pitch_gen_id'])
        if initial_pitch_record and initial_pitch_record.get('pitch_state') == 'sent':
            return {
                "success": False,
                "message": "Initial pitch already sent for this match",
                "initial_sent_at": initial_pitch_record.get('send_ts').isoformat() if initial_pitch_record.get('send_ts') else None,
                "pitch_state": initial_pitch_record.get('pitch_state')
            }
        
        # 6. Check if initial pitch is approved (send_ready_bool = True)
        if not initial_pitch.get('send_ready_bool'):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Initial pitch must be approved before sending. Please approve the pitch first."
            )
        
        # 7. Send the initial pitch
        sender_service = PitchSenderServiceV2()
        send_result = await sender_service.send_pitch(initial_pitch['pitch_gen_id'], current_user=user)
        
        if not send_result.get("success"):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
                detail=f"Failed to send initial pitch: {send_result.get('message')}"
            )
        
        # 8. Get the send time for scheduling follow-ups
        send_time = datetime.now(timezone.utc)

        # 9. Schedule ALL follow-ups at once using the helper function
        campaign_id = initial_pitch.get('campaign_id')
        media_id = initial_pitch.get('media_id')

        scheduled_pitches = await schedule_all_remaining_followups(
            match_id=match_id,
            current_sequence_number=initial_pitch.get('sequence_number', 1),
            last_send_time=send_time,
            campaign_id=campaign_id,
            media_id=media_id
        )

        logger.info(f"Successfully sent initial pitch and scheduled {len(scheduled_pitches)} follow-ups for match {match_id}")
        
        return {
            "success": True,
            "message": f"Initial pitch sent successfully, {len(scheduled_pitches)} follow-ups scheduled",
            "match_id": match_id,
            "initial_pitch": {
                "pitch_gen_id": initial_pitch['pitch_gen_id'],
                "sent_at": send_time.isoformat(),
                "sent_to": send_result.get('sent_to', [])
            },
            "scheduled_follow_ups": scheduled_pitches,
            "total_sequence_length": len(all_pitches_sorted)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in send_pitch_sequence for match {match_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An unexpected error occurred: {str(e)}"
        )

@router.get("/generations", response_model=List[PitchGenerationInDB], summary="List All Pitch Generations")
async def list_pitch_generations_api(skip: int = 0, limit: int = 100, user: dict = Depends(get_current_user)):
    """
    Lists all pitch generation records with pagination. Staff or Admin access required.
    """
    try:
        generations_from_db = await pitch_gen_queries.get_all_pitch_generations_from_db(skip=skip, limit=limit)
        return [PitchGenerationInDB(**pg) for pg in generations_from_db]
    except Exception as e:
        logger.exception(f"Error in list_pitch_generations_api: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/generations/{pitch_gen_id}", response_model=PitchGenerationInDB, summary="Get Specific Pitch Generation by ID")
async def get_pitch_generation_api(pitch_gen_id: int, user: dict = Depends(get_current_user)):
    logger.info(f"API: Attempting to fetch pitch generation with ID: {pitch_gen_id}")
    try:
        generation_from_db = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)

        if not generation_from_db:
            logger.warning(f"API: Pitch generation with ID {pitch_gen_id} not found in DB.")
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation with ID {pitch_gen_id} not found.")

        logger.debug(f"API: Raw data from DB for pitch_gen_id {pitch_gen_id}: {generation_from_db}") # Log raw data

        # Attempt Pydantic validation and catch potential errors
        try:
            validated_data = PitchGenerationInDB(**generation_from_db)
            logger.info(f"API: Successfully validated data for pitch_gen_id {pitch_gen_id}.")
            return validated_data
        except Exception as pydantic_exc: # Catch Pydantic validation errors specifically
            logger.error(f"API: Pydantic validation error for pitch_gen_id {pitch_gen_id}. Data: {generation_from_db}. Error: {pydantic_exc}", exc_info=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Data validation error for pitch generation: {pydantic_exc}")

    except HTTPException: # Re-raise known HTTPExceptions
        raise
    except Exception as e: # Catch other unexpected errors
        logger.exception(f"API: Unexpected error in get_pitch_generation_api for ID {pitch_gen_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {str(e)}")

@router.get("/", response_model=List[PitchInDB], summary="List All Pitches (Enriched)")
async def list_pitches_api(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    campaign_id: Optional[uuid.UUID] = Query(None),
    media_id: Optional[int] = Query(None),
    pitch_state__in: Optional[List[str]] = Query(None, alias="pitch_state__in", description="List of pitch states to filter by (e.g., ready_to_send,sent)"),
    client_approval_status: Optional[str] = Query(None),
    user: dict = Depends(get_current_user)
):
    """
    Lists all pitch records with pagination and optional filters, now enriched.
    Supports filtering by multiple pitch_states using `pitch_state__in=state1&pitch_state__in=state2`.
    """
    # Basic role check for non-admins trying to list all pitches without campaign filter
    if user.get("role") not in ["admin", "staff"] and not campaign_id:
         # Clients should generally view pitches via their specific campaign or context
         # This endpoint without a campaign_id filter might expose too much.
         # Consider adding a person_id filter for clients, similar to other endpoints.
         pass # For now, allow but enrichment will be limited if no campaign context

    try:
        pitches_from_db = await pitch_queries.get_all_pitches_enriched(
            skip=skip, limit=limit,
            campaign_id=campaign_id,
            media_id=media_id,
            pitch_states=pitch_state__in, # Pass the list of states
            client_approval_status=client_approval_status,
            person_id=user.get("person_id") if user.get("role") == "client" else None # Auto-filter for client role
        )
        return [PitchInDB(**p) for p in pitches_from_db]
    except Exception as e:
        logger.exception(f"Error in list_pitches_api: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{pitch_id}", response_model=PitchInDB, summary="Get Specific Pitch by ID (Enriched)")
async def get_pitch_api(pitch_id: int, user: dict = Depends(get_current_user)):
    """Retrieves a specific pitch record by ID, now enriched directly from the database."""
    try:
        enriched_pitch = await pitch_queries.get_pitch_by_id_enriched(pitch_id)

        if not enriched_pitch:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch with ID {pitch_id} not found.")
        
        # Authorization for clients (still needed)
        if user.get("role") == "client":
            # The enriched_pitch should contain campaign_id and its associated person_id (client_id)
            # We need to verify that this person_id matches the current_user's person_id
            campaign_id_of_pitch = enriched_pitch.get("campaign_id")
            if not campaign_id_of_pitch:
                 raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Pitch is missing campaign information.")

            # The enrichment should have fetched c.person_id, so we can check that.
            # If client_name was populated, person_id for the campaign owner was found.
            # We need to make sure the DB query for enrichment correctly aliases or includes c.person_id if it's not part of p.* from pitches
            # Let's assume the JOINs in get_pitch_by_id_enriched give us c.person_id implicitly or explicitly
            # and we compare it to user.get("person_id")
            
            # To be robust, fetch campaign and check its person_id if not directly in enriched_pitch
            # This is a fallback, ideally enriched_pitch contains campaign's person_id
            campaign_owner_person_id = None
            campaign_details = await campaign_queries.get_campaign_by_id(campaign_id_of_pitch)
            if campaign_details:
                campaign_owner_person_id = campaign_details.get("person_id")

            if campaign_owner_person_id != user.get("person_id"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this pitch.")

        return PitchInDB(**enriched_pitch)
    except HTTPException: # Re-raise FastAPI HTTPExceptions
        raise
    except Exception as e:
        logger.exception(f"Error in get_pitch_api for ID {pitch_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.post("/bulk-send", status_code=status.HTTP_202_ACCEPTED, summary="Send Multiple Pitches via Nylas")
async def send_pitches_bulk_api(
    pitch_ids: List[int],
    user: dict = Depends(get_current_user)
):
    """
    Sends multiple approved pitches via Nylas email service.
    Clients can send their own pitches, admin/staff can send any pitch.
    Returns a summary of successes and failures.

    Important: Pitches with sequence_number = 1 (initial) are sent immediately.
               Pitches with sequence_number > 1 (follow-ups) are scheduled instead.

    Note: This endpoint uses pitch_ids (not pitch_gen_ids). For batch sending
    with pitch_gen_ids, use /send-batch-nylas endpoint instead.
    """
    sender_service = PitchSenderServiceV2()
    results = {"sent": [], "scheduled": [], "failed": []}

    for pitch_id in pitch_ids:
        try:
            pitch_record = await pitch_queries.get_pitch_by_id(pitch_id)
            if not pitch_record:
                results["failed"].append({"pitch_id": pitch_id, "error": "Pitch not found"})
                continue

            pitch_gen_id = pitch_record.get('pitch_gen_id')
            if not pitch_gen_id:
                results["failed"].append({"pitch_id": pitch_id, "error": "No pitch generation linked"})
                continue

            pitch_gen_record = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)

            # Authorization check - clients can only send their own pitches
            if user.get("role") == "client":
                campaign_id = pitch_gen_record.get('campaign_id') if pitch_gen_record else None
                if campaign_id:
                    campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
                    if not campaign_data or campaign_data.get('person_id') != user.get('person_id'):
                        results["failed"].append({"pitch_id": pitch_id, "error": "Not authorized to send this pitch"})
                        continue
                else:
                    results["failed"].append({"pitch_id": pitch_id, "error": "Campaign not found for pitch"})
                    continue

            if not pitch_gen_record or not pitch_gen_record.get('send_ready_bool'):
                results["failed"].append({"pitch_id": pitch_id, "error": "Pitch not ready to send"})
                continue

            # CHECK SEQUENCE NUMBER - Schedule if follow-up (seq 2+)
            sequence_number = pitch_gen_record.get('sequence_number', 1)

            if sequence_number > 1:
                # This is a follow-up - schedule it instead of sending
                logger.info(f"Pitch {pitch_gen_id} is a follow-up (sequence {sequence_number}) - scheduling instead of sending")
                schedule_result = await schedule_single_followup_pitch(pitch_gen_id)

                if schedule_result.get("success"):
                    results["scheduled"].append({
                        "pitch_id": pitch_id,
                        "pitch_gen_id": pitch_gen_id,
                        "sequence_number": schedule_result.get("sequence_number"),
                        "pitch_type": schedule_result.get("pitch_type"),
                        "scheduled_for": schedule_result.get("scheduled_for"),
                        "message": schedule_result.get("message")
                    })
                else:
                    results["failed"].append({
                        "pitch_id": pitch_id,
                        "pitch_gen_id": pitch_gen_id,
                        "error": schedule_result.get("message")
                    })
            else:
                # Sequence 1 (initial pitch) - send immediately
                result = await sender_service.send_pitch(pitch_gen_id=pitch_gen_id)

                if result.get("success"):
                    results["sent"].append({
                        "pitch_id": pitch_id,
                        "pitch_gen_id": pitch_gen_id,
                        "message": result.get("message")
                    })
                else:
                    results["failed"].append({
                        "pitch_id": pitch_id,
                        "pitch_gen_id": pitch_gen_id,
                        "error": result.get("message")
                    })

        except Exception as e:
            logger.exception(f"Error processing pitch {pitch_id} in bulk operation: {e}")
            results["failed"].append({"pitch_id": pitch_id, "error": str(e)})

    return {
        "message": f"Bulk operation completed. Sent: {len(results['sent'])}, Scheduled: {len(results['scheduled'])}, Failed: {len(results['failed'])}",
        "results": results
    }

@router.patch("/generations/{pitch_gen_id}/content", response_model=PitchGenerationInDB, summary="Update Pitch Draft Content and Subject")
async def update_pitch_generation_content_api(
    pitch_gen_id: int,
    update_data: PitchGenerationContentUpdate, # New schema
    user: dict = Depends(get_current_user) # Staff or Admin access
):
    """
    Updates the draft_text of a pitch generation and/or the subject_line 
    of the associated pitch record.
    """
    # Check if user is admin/staff or owns the pitch
    if user.get("role") not in ["admin", "staff"]:
        try:
            # For clients, verify they own the pitch through the campaign
            pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
            if not pitch_gen:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation {pitch_gen_id} not found.")
            
            campaign = await campaign_queries.get_campaign_by_id(pitch_gen['campaign_id'])
            if not campaign:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")
            
            # Check if the client owns this campaign
            if campaign.get('person_id') != user.get('person_id'):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to edit this pitch content.")
        except HTTPException:
            raise
        except Exception as e:
            logger.exception(f"Error checking pitch ownership for pitch_gen_id {pitch_gen_id}: {e}")
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Error verifying pitch ownership.")

    updated_pitch_gen = None
    updated_pitch = None

    try:
        if update_data.draft_text is not None:
            updated_pitch_gen = await pitch_gen_queries.update_pitch_generation_in_db(
                pitch_gen_id,
                {"draft_text": update_data.draft_text}
            )
            if not updated_pitch_gen:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation {pitch_gen_id} not found or update failed.")

        # Update pitch record fields if needed (subject line and/or recipient email)
        # IMPORTANT: Update ALL pitches in the sequence (initial + follow-ups)
        if update_data.new_subject_line is not None or update_data.recipient_email is not None:
            # Get the pitch_gen record to find the match_id
            pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
            if not pitch_gen:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation {pitch_gen_id} not found.")

            match_id = pitch_gen.get('match_id')
            if not match_id:
                logger.warning(f"No match_id found for pitch_gen_id {pitch_gen_id}, cannot update sequence.")
            else:
                # Get ALL pitch_generations for this match (initial + follow-ups)
                all_pitch_gens = await pitch_gen_queries.get_pitch_generations_by_match(match_id)

                if not all_pitch_gens:
                    logger.warning(f"No pitch generations found for match_id {match_id}")
                else:
                    pitch_updates = {}
                    if update_data.new_subject_line is not None:
                        pitch_updates["subject_line"] = update_data.new_subject_line
                    if update_data.recipient_email is not None:
                        pitch_updates["recipient_email"] = update_data.recipient_email

                    # Update ALL pitches in the sequence
                    updated_count = 0
                    for pg in all_pitch_gens:
                        pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(pg['pitch_gen_id'])
                        if pitch_record and pitch_record.get("pitch_id"):
                            updated_pitch = await pitch_queries.update_pitch_in_db(
                                pitch_record["pitch_id"],
                                pitch_updates
                            )
                            if updated_pitch:
                                updated_count += 1
                                logger.info(f"Updated pitch {pitch_record['pitch_id']} (seq {pg.get('sequence_number')}) with {list(pitch_updates.keys())}")

                    logger.info(f"Updated {updated_count} pitches in sequence for match_id {match_id}")
        
        # Return the updated pitch generation record as the primary object of this endpoint
        # If only subject or recipient_email was updated, fetch the pitch_gen again to return its current state
        if updated_pitch_gen:
            return PitchGenerationInDB(**updated_pitch_gen)
        elif (update_data.new_subject_line or update_data.recipient_email) and not update_data.draft_text:
            # Only subject or recipient_email was updated, fetch current pitch_gen to return
            current_pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
            if not current_pitch_gen:
                 raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pitch generation {pitch_gen_id} not found after attempting update.")
            return PitchGenerationInDB(**current_pitch_gen)
        else:
            # This case should ideally not be reached if at least one update was attempted and failed to find pitch_gen
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No update performed or pitch generation not found.")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error updating pitch generation {pitch_gen_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error updating pitch: {str(e)}")

@router.get("/match/{match_id}/pitches", response_model=List[PitchGenerationInDB], summary="Get All Pitches for a Match")
async def get_pitches_for_match(
    match_id: int,
    user: dict = Depends(get_current_user)
):
    """
    Get all pitch generations for a specific match, ordered by sequence number.
    This allows viewing the full pitch sequence including initial and follow-ups.
    """
    # Verify user owns the match
    if not await validate_match_ownership(match_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to view pitches for this match"
        )
    
    try:
        pitches = await pitch_gen_queries.get_pitch_generations_by_match(match_id)
        return pitches
    except Exception as e:
        logger.exception(f"Error fetching pitches for match {match_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch pitches: {str(e)}"
        )

@router.post("/match/{match_id}/generate-followup", response_model=PitchGenerationResponse, summary="Generate Follow-up Pitch")
async def generate_followup_pitch(
    match_id: int,
    request: FollowUpPitchRequest,
    user: dict = Depends(get_current_user)
):
    """
    Generate a follow-up pitch for a match.
    Automatically determines the next pitch type (follow_up_1, follow_up_2, etc.)
    based on existing pitches for the match.
    """
    # Check if user has access to AI pitch generation
    has_ai_access = await check_pitch_generation_access(user)
    if not has_ai_access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="AI pitch generation is available for Premium users. Upgrade to access this feature."
        )

    # Verify user owns the match
    if not await validate_match_ownership(match_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to generate pitches for this match"
        )

    try:
        # Get existing pitches for the match
        existing_pitches = await pitch_gen_queries.get_pitch_generations_by_match(match_id)

        if not existing_pitches:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No initial pitch found for this match. Please generate an initial pitch first."
            )

        # Find the last pitch and determine next type
        last_pitch = max(existing_pitches, key=lambda x: x['sequence_number'])

        # Determine next pitch type
        if last_pitch['pitch_type'] == 'initial':
            next_type = 'follow_up_1'
        elif last_pitch['pitch_type'] == 'follow_up_1':
            next_type = 'follow_up_2'
        elif last_pitch['pitch_type'] == 'follow_up_2':
            next_type = 'follow_up_3'
        elif last_pitch['pitch_type'] == 'follow_up_3':
            next_type = 'follow_up_breakup'
        else:
            # All follow-ups have been generated (initial + 4 follow-ups = complete sequence)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"All follow-ups have been generated for this match. Last pitch type: {last_pitch['pitch_type']}"
            )

        # Check if this follow-up already exists (safeguard against duplicate calls)
        existing_followup = await pitch_gen_queries.get_pitch_generation_by_match_and_type(
            match_id=match_id,
            pitch_type=next_type
        )
        if existing_followup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{next_type} pitch already exists for this match (pitch_gen_id: {existing_followup['pitch_gen_id']})"
            )

        # Determine the appropriate template based on user role and pitch type
        selected_template_id = get_followup_template_id(
            pitch_type=next_type,
            user=user,
            requested_template_id=request.template_id
        )

        # Generate the follow-up
        generator_service = PitchGeneratorService()
        result = await generator_service.generate_pitch_for_match(
            match_id=match_id,
            pitch_template_id=selected_template_id,
            pitch_type=next_type,
            parent_pitch_gen_id=last_pitch['pitch_gen_id'],
            follow_up_delay_days=3  # Default delay (3 business days)
        )

        if result.get("status") == "failed":
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=result.get("message")
            )

        return PitchGenerationResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error generating follow-up for match {match_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate follow-up: {str(e)}"
        )

@router.post("/campaign/{campaign_id}/generate-followups-bulk", status_code=status.HTTP_202_ACCEPTED, summary="Bulk Generate Follow-ups for Campaign")
async def generate_followups_bulk_for_campaign(
    campaign_id: uuid.UUID,
    template_id: Optional[str] = Query(None, description="Template ID to use for all follow-ups. If not provided, uses default template."),
    pitch_type_filter: Optional[str] = Query("initial", description="Generate follow-ups for pitches of this type (e.g., 'initial' to generate follow_up_1)"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of follow-ups to generate"),
    user: dict = Depends(get_current_user)
):
    """
    Bulk generate follow-up pitches for all AI-generated pitches in a campaign.

    This endpoint:
    1. Finds all AI-generated pitches of the specified type (default: initial) in the campaign
    2. Checks which ones don't have follow-ups yet
    3. Generates the appropriate follow-up for each (e.g., follow_up_1 for initial pitches)
    4. Returns a summary of successful and failed generations

    Note: Paid users can generate follow-ups before sending initial pitches (no approval required).
    Available to paid users and admin/staff only.
    """
    # Check if user has access to AI pitch generation
    has_ai_access = await check_pitch_generation_access(user)
    if not has_ai_access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="AI pitch generation is available for Premium users. Upgrade to access this feature."
        )

    # Verify campaign ownership
    if not await validate_campaign_ownership(campaign_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to generate pitches for this campaign"
        )

    try:
        # Determine the next pitch type based on filter
        next_pitch_type = None
        if pitch_type_filter == 'initial':
            next_pitch_type = 'follow_up_1'
        elif pitch_type_filter == 'follow_up_1':
            next_pitch_type = 'follow_up_2'
        elif pitch_type_filter == 'follow_up_2':
            next_pitch_type = 'follow_up_3'
        elif pitch_type_filter == 'follow_up_3':
            next_pitch_type = 'follow_up_breakup'
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid pitch_type_filter: {pitch_type_filter}. Must be one of: initial, follow_up_1, follow_up_2, follow_up_3"
            )

        # Get all AI-generated pitches of the specified type that don't have follow-ups yet
        # Using only_without_children=True to pre-filter and avoid unnecessary processing
        pitches_of_type = await pitch_gen_queries.get_pitch_generations_by_campaign_and_type(
            campaign_id=campaign_id,
            pitch_type=pitch_type_filter,
            exclude_manual=True,  # Only AI-generated pitches
            only_without_children=True  # Only pitches without follow-ups (optimized query)
        )

        if not pitches_of_type:
            return {
                "status": "completed",
                "message": f"No AI-generated {pitch_type_filter} pitches found in this campaign",
                "results": {"successful": [], "failed": [], "skipped": []}
            }

        # Group pitches by match_id to check for existing follow-ups
        from collections import defaultdict
        pitches_by_match = defaultdict(list)
        for pitch in pitches_of_type:
            pitches_by_match[pitch['match_id']].append(pitch)

        # Limit to the requested number of matches
        matches_to_process = list(pitches_by_match.items())[:limit]

        # Import parallel generator config
        from podcast_outreach.services.pitches.config import PARALLEL_BATCH_THRESHOLD
        import time

        # Determine whether to use parallel or sequential based on batch size
        use_parallel = len(matches_to_process) >= PARALLEL_BATCH_THRESHOLD
        start_time = time.time()

        if use_parallel:
            # Use optimized parallel generator (15 concurrent with rate limiting)
            logger.info(f"Using PARALLEL generation for {len(matches_to_process)} follow-ups (threshold: {PARALLEL_BATCH_THRESHOLD})")

            # Prepare requests for parallel generation
            match_requests = []
            for match_id, match_pitches in matches_to_process:
                parent_pitch = match_pitches[0]

                # Determine the appropriate template based on user role and pitch type
                selected_template_id = get_followup_template_id(
                    pitch_type=next_pitch_type,
                    user=user,
                    requested_template_id=template_id
                )

                match_requests.append({
                    "match_id": match_id,
                    "pitch_template_id": selected_template_id,
                    "pitch_type": next_pitch_type,
                    "parent_pitch_gen_id": parent_pitch['pitch_gen_id'],
                    "follow_up_delay_days": 3  # Default delay (3 business days)
                })

            # Use parallel generator
            generator_service = PitchGeneratorService()
            batch_result = await generator_service.generate_pitches_for_matches_parallel(
                match_requests=match_requests
            )

            # Process results into expected format
            results = {"successful": [], "failed": [], "skipped": []}

            for pitch_result in batch_result.get("successful_pitches", []):
                # Find parent pitch_gen_id
                parent_pitch_gen_id = next(
                    (req["parent_pitch_gen_id"] for req in match_requests if req["match_id"] == pitch_result.get("match_id")),
                    None
                )
                results["successful"].append({
                    "match_id": pitch_result.get("match_id"),
                    "pitch_gen_id": pitch_result.get("pitch_gen_id"),
                    "pitch_type": next_pitch_type,
                    "parent_pitch_id": parent_pitch_gen_id
                })

            for pitch_result in batch_result.get("failed_pitches", []):
                results["failed"].append({
                    "match_id": pitch_result.get("match_id"),
                    "error": pitch_result.get("message") or pitch_result.get("error_details")
                })

            for pitch_result in batch_result.get("duplicate_pitches", []):
                results["skipped"].append({
                    "match_id": pitch_result.get("match_id"),
                    "reason": "Follow-up already exists",
                    "existing_pitch_gen_id": pitch_result.get("pitch_gen_id")
                })

            elapsed_time = time.time() - start_time

            logger.info(
                f"Parallel generation completed for campaign {campaign_id} in {elapsed_time:.2f}s: "
                f"{len(results['successful'])} successful, {len(results['failed'])} failed, "
                f"{len(results['skipped'])} skipped"
            )

        else:
            # Use sequential generation for small batches (< 5 follow-ups)
            logger.info(f"Using SEQUENTIAL generation for {len(matches_to_process)} follow-ups (threshold: {PARALLEL_BATCH_THRESHOLD})")

            # Helper function for generating a single follow-up
            async def generate_single_followup(match_id: int, parent_pitch: Dict[str, Any]):
                """Generate a single follow-up pitch."""
                try:
                    # Determine the appropriate template based on user role and pitch type
                    selected_template_id = get_followup_template_id(
                        pitch_type=next_pitch_type,
                        user=user,
                        requested_template_id=template_id
                    )

                    # Create a new generator service instance for this task
                    generator_service = PitchGeneratorService()

                    # Generate the follow-up
                    result = await generator_service.generate_pitch_for_match(
                        match_id=match_id,
                        pitch_template_id=selected_template_id,
                        pitch_type=next_pitch_type,
                        parent_pitch_gen_id=parent_pitch['pitch_gen_id'],
                        follow_up_delay_days=3  # Default delay (3 business days)
                    )

                    if result.get("status") == "success":
                        return {
                            "success": True,
                            "match_id": match_id,
                            "pitch_gen_id": result.get("pitch_gen_id"),
                            "pitch_type": next_pitch_type,
                            "parent_pitch_id": parent_pitch['pitch_gen_id']
                        }
                    else:
                        return {
                            "success": False,
                            "match_id": match_id,
                            "error": result.get("message", "Unknown error")
                        }

                except Exception as e:
                    logger.error(f"Error generating follow-up for match {match_id}: {e}")
                    return {
                        "success": False,
                        "match_id": match_id,
                        "error": str(e)
                    }

            # Generate sequentially
            results = {"successful": [], "failed": [], "skipped": []}
            for match_id, match_pitches in matches_to_process:
                gen_result = await generate_single_followup(match_id, match_pitches[0])

                if gen_result.get("success"):
                    results["successful"].append({
                        "match_id": gen_result["match_id"],
                        "pitch_gen_id": gen_result["pitch_gen_id"],
                        "pitch_type": gen_result["pitch_type"],
                        "parent_pitch_id": gen_result["parent_pitch_id"]
                    })
                else:
                    results["failed"].append({
                        "match_id": gen_result["match_id"],
                        "error": gen_result["error"]
                    })

            elapsed_time = time.time() - start_time

            logger.info(
                f"Sequential generation completed for campaign {campaign_id} in {elapsed_time:.2f}s: "
                f"{len(results['successful'])} successful, {len(results['failed'])} failed"
            )

        # Build response with performance metrics
        response = {
            "status": "completed",
            "message": (
                f"Bulk follow-up generation completed in {elapsed_time:.2f}s. "
                f"Generated: {len(results['successful'])}, Failed: {len(results['failed'])}, "
                f"Skipped: {len(results['skipped'])}"
            ),
            "campaign_id": str(campaign_id),
            "pitch_type_processed": pitch_type_filter,
            "next_pitch_type_generated": next_pitch_type if 'next_pitch_type' in locals() else None,
            "results": results,
            "performance": {
                "mode": "parallel" if use_parallel else "sequential",
                "total_time_seconds": round(elapsed_time, 2),
                "average_time_per_pitch": round(elapsed_time / len(matches_to_process), 2) if matches_to_process else 0
            }
        }

        # Add token usage if parallel mode was used
        if use_parallel and batch_result:
            response["performance"]["total_token_usage"] = batch_result.get("total_token_usage", {})

        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in bulk follow-up generation for campaign {campaign_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate follow-ups: {str(e)}"
        )
