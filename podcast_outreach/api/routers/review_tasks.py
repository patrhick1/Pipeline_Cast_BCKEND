# podcast_outreach/api/routers/review_tasks.py

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from podcast_outreach.api.schemas import review_task_schemas
from podcast_outreach.api.schemas.discovery_schemas import EnhancedReviewTaskResponse, ReviewTaskApprovalRequest, ReviewTaskFilters, PaginatedEnhancedReviewTaskResponse, ReviewTaskStats
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.api.dependencies import get_current_user # Assuming you have this dependency
from podcast_outreach.utils.reach_calculator import calculate_reach_range

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/review-tasks",
    tags=["Review Tasks"],
    # dependencies=[Depends(get_current_user)] # Add authentication if needed for all routes
)

@router.post("/", response_model=review_task_schemas.ReviewTaskResponse, status_code=status.HTTP_201_CREATED)
async def create_review_task(
    task_data: review_task_schemas.ReviewTaskCreate,
    current_user: dict = Depends(get_current_user) # Or a more specific admin/staff check
):
    """Create a new review task. 
    Primarily for system internal use when a reviewable event occurs (e.g., match suggestion, pitch generation).
    Humans might not create these directly often but could via admin interfaces."""
    try:
        # The schema uses assigned_to_id, but db query expects assigned_to
        db_task_data = task_data.dict(exclude_unset=True)
        if 'assigned_to_id' in db_task_data:
            db_task_data['assigned_to'] = db_task_data.pop('assigned_to_id')

        # Audit trail: Track who created this task
        person_id = current_user.get('person_id')
        created_task = await review_task_queries.create_review_task_in_db(db_task_data, created_by=person_id)
        if not created_task:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create review task in database.")
        return created_task
    except Exception as e:
        logger.exception(f"Error creating review task: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/", response_model=review_task_schemas.PaginatedReviewTaskList)
async def list_review_tasks(
    current_user: dict = Depends(get_current_user),
    task_type: Optional[str] = Query(None, description="Filter by task type (e.g., 'match_suggestion', 'pitch_review')"),
    status: Optional[str] = Query(None, description="Filter by task status (e.g., 'pending', 'approved', 'completed')"),
    assigned_to_id: Optional[int] = Query(None, description="Filter by ID of the person assigned"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign UUID"), # Keep as str for Query
    client_only: bool = Query(False, description="If true, filter to only show tasks for campaigns owned by the current user (client role only)"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Number of items per page")
):
    """List review tasks with filtering and pagination."""
    try:
        # If client_only is true and user is a client, filter to their campaigns
        if client_only and current_user.get("role") == "client":
            # Get all campaigns owned by this client
            client_campaigns = await campaign_queries.get_campaigns_by_person_id(current_user.get("person_id"))
            client_campaign_ids = [str(c["campaign_id"]) for c in client_campaigns]
            
            # If they specified a campaign_id, verify they own it
            if campaign_id:
                if campaign_id not in client_campaign_ids:
                    # Return empty result if they're trying to access a campaign they don't own
                    return {"items": [], "total": 0, "page": page, "size": size}
            else:
                # If no specific campaign_id, fetch tasks for all client's campaigns
                all_tasks = []
                total = 0
                for camp_id in client_campaign_ids:
                    camp_tasks, camp_total = await review_task_queries.get_all_review_tasks_paginated(
                        page=1,  # Get all tasks first, then paginate
                        size=999999,  # Large size to get all
                        task_type=task_type,
                        status=status,
                        assigned_to_id=assigned_to_id,
                        campaign_id=camp_id
                    )
                    all_tasks.extend(camp_tasks)
                    total += camp_total
                
                # Sort by vetting_score/match_score and apply pagination
                all_tasks.sort(
                    key=lambda x: (
                        x.get('vetting_score', 0) or 0,
                        x.get('match_score', 0) or 0,
                        x.get('created_at', '')
                    ), 
                    reverse=True
                )
                
                # Apply pagination
                start_idx = (page - 1) * size
                end_idx = start_idx + size
                paginated_tasks = all_tasks[start_idx:end_idx]
                
                return {"items": paginated_tasks, "total": total, "page": page, "size": size}
        
        # Standard query for non-clients or when client_only is false
        tasks, total_count = await review_task_queries.get_all_review_tasks_paginated(
            page=page,
            size=size,
            task_type=task_type,
            status=status,
            assigned_to_id=assigned_to_id,
            campaign_id=campaign_id
        )
        return {"items": tasks, "total": total_count, "page": page, "size": size}
    except Exception as e:
        logger.exception(f"Error listing review tasks: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to list review tasks.")

# 🚀 NEW ENHANCED ENDPOINTS FOR FRONTEND INTEGRATION

@router.get("/enhanced",
           response_model=PaginatedEnhancedReviewTaskResponse,
           summary="Get enhanced review tasks with full context (paginated)")
async def get_enhanced_review_tasks(
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID"),
    task_type: Optional[str] = Query(None, description="Filter by task type (match_suggestion, pitch_review)"),
    status: Optional[str] = Query(None, description="Filter by status (pending, approved, rejected)"),
    min_vetting_score: Optional[int] = Query(None, ge=0, le=100, description="Minimum AI vetting score (0-100)"),
    media_name: Optional[str] = Query(None, description="Filter by podcast/media name (partial match, case-insensitive)"),
    page: int = Query(1, ge=1, description="Page number (starts at 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Number of items per page (max 100)"),
    current_user: dict = Depends(get_current_user)
):
    """
    🎯 FRONTEND INTEGRATION: Get enhanced review tasks with full context for the approval interface.

    **NEW**: Backend handles filtering, pagination, and sorting for optimal performance.

    Query Parameters:
    - campaign_id: Filter by specific campaign
    - task_type: Filter by task type (match_suggestion, pitch_review)
    - status: Filter by status (pending, approved, rejected)
    - min_vetting_score: Filter by minimum vetting score (0-100)
    - media_name: Filter by podcast name (partial match, case-insensitive)
    - page: Page number (default 1)
    - page_size: Items per page (default 20, max 100)

    Returns:
    - Paginated list of enhanced review tasks
    - Full AI vetting analysis and reasoning
    - Podcast details and metadata
    - Campaign context
    - User-friendly recommendations
    - Discovery information
    - Total count and pagination metadata
    """
    try:
        import math

        # OWNERSHIP FILTER: For clients, validate campaign access
        if current_user.get("role") == "client":
            # Get all campaigns owned by this client
            client_campaigns = await campaign_queries.get_campaigns_by_person_id(current_user.get("person_id"))
            client_campaign_ids = [str(c["campaign_id"]) for c in client_campaigns]

            # If they specified a campaign_id, verify they own it
            if campaign_id:
                if campaign_id not in client_campaign_ids:
                    # Return empty result if they're trying to access a campaign they don't own
                    return PaginatedEnhancedReviewTaskResponse(
                        items=[],
                        total=0,
                        page=page,
                        page_size=page_size,
                        total_pages=0
                    )
            else:
                # If no specific campaign, we'll need to handle multiple campaigns
                # For now, clients must specify a campaign_id when using pagination
                # TODO: Future enhancement - aggregate across campaigns with proper pagination
                if len(client_campaign_ids) == 0:
                    return PaginatedEnhancedReviewTaskResponse(
                        items=[],
                        total=0,
                        page=page,
                        page_size=page_size,
                        total_pages=0
                    )
                # Use first campaign as default (or you could require campaign_id)
                campaign_id = client_campaign_ids[0]

        # For admin/staff users, filter to only show tasks from paid_premium client profiles
        # Note: This logic is complex and may need refinement for pagination
        # For now, if multiple premium campaigns exist, consider requiring campaign_id filter
        if current_user.get("role") in ["admin", "staff"] and task_type == "match_suggestion" and not campaign_id:
            # Get all paid_premium client profiles
            from podcast_outreach.database.queries import client_profiles as client_profile_queries

            paid_premium_profiles = await client_profile_queries.get_client_profiles_by_subscription_level("paid_premium")
            paid_premium_person_ids = [profile["person_id"] for profile in paid_premium_profiles if profile.get("person_id")]

            # Get campaigns for these paid_premium clients
            paid_premium_campaign_ids = []
            for person_id in paid_premium_person_ids:
                person_campaigns = await campaign_queries.get_campaigns_by_person_id(person_id)
                paid_premium_campaign_ids.extend([str(c["campaign_id"]) for c in person_campaigns])

            # For now, if there are too many campaigns, this needs better handling
            # TODO: Add campaign_id requirement or implement multi-campaign pagination
            logger.warning(f"Admin viewing {len(paid_premium_campaign_ids)} premium campaigns without campaign_id filter")

        # Fetch tasks with proper pagination from database
        tasks, total_count = await review_task_queries.get_all_review_tasks_paginated(
            task_type=task_type,
            status=status,
            page=page,
            size=page_size,
            campaign_id=campaign_id,
            media_name=media_name  # New filter!
        )
        
        # BATCH LOADING OPTIMIZATION - Collect all IDs
        campaign_ids = list(set(task['campaign_id'] for task in tasks if task.get('campaign_id')))
        match_ids = list(set(task['related_id'] for task in tasks 
                           if task.get('task_type') == 'match_suggestion' and task.get('related_id')))
        pitch_gen_ids = list(set(task['related_id'] for task in tasks 
                               if task.get('task_type') == 'pitch_review' and task.get('related_id')))
        
        # Batch fetch all campaigns
        campaigns_by_id = {}
        if campaign_ids:
            import uuid
            campaigns_by_id = await campaign_queries.get_campaigns_by_ids(
                [uuid.UUID(str(cid)) if not isinstance(cid, uuid.UUID) else cid for cid in campaign_ids]
            )
        
        # Batch fetch all match suggestions
        matches_by_id = {}
        if match_ids:
            matches_by_id = await match_queries.get_match_suggestions_by_ids(match_ids)
        
        # Collect media IDs from matches
        media_ids = list(set(
            match.get('media_id') for match in matches_by_id.values() 
            if match.get('media_id')
        ))
        
        # TODO: Add pitch generations batch loading if needed
        # For now, we'll still fetch them individually in _build_enhanced_review_task
        
        # Batch fetch all media
        media_by_id = {}
        if media_ids:
            media_by_id = await media_queries.get_media_by_ids(media_ids)
        
        # Batch fetch discoveries
        campaign_media_pairs = []
        for task in tasks:
            if task.get('task_type') == 'match_suggestion' and task.get('related_id'):
                match = matches_by_id.get(task['related_id'])
                if match and match.get('media_id') and task.get('campaign_id'):
                    campaign_media_pairs.append((task['campaign_id'], match['media_id']))
        
        discoveries_by_pair = {}
        if campaign_media_pairs:
            discoveries_by_pair = await cmd_queries.get_discoveries_by_campaign_media_pairs(
                campaign_media_pairs
            )
        
        # Build enhanced tasks using cached data
        enhanced_tasks = []
        for task in tasks:
            try:
                enhanced_task = await _build_enhanced_review_task_optimized(
                    task,
                    campaigns_by_id,
                    matches_by_id,
                    media_by_id,
                    discoveries_by_pair
                )

                # Apply vetting score filter if specified (post-query filter)
                if min_vetting_score and enhanced_task.vetting_score:
                    if enhanced_task.vetting_score < min_vetting_score:
                        continue

                enhanced_tasks.append(enhanced_task)

            except Exception as task_error:
                logger.warning(f"Error enhancing task {task.get('review_task_id')}: {task_error}")
                continue

        # Calculate total pages
        total_pages = math.ceil(total_count / page_size) if page_size > 0 else 0

        return PaginatedEnhancedReviewTaskResponse(
            items=enhanced_tasks,
            total=total_count,
            page=page,
            page_size=page_size,
            total_pages=total_pages
        )
        
    except Exception as e:
        logger.exception(f"Error getting enhanced review tasks: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get enhanced review tasks: {str(e)}"
        )

@router.get("/enhanced/stats",
           response_model=ReviewTaskStats,
           summary="Get review task statistics (lightweight aggregation)")
async def get_review_task_statistics(
    task_type: Optional[str] = Query(None, description="Filter by task type (match_suggestion, pitch_review)"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID"),
    current_user: dict = Depends(get_current_user)
):
    """
    🎯 FRONTEND INTEGRATION: Get aggregated statistics for review tasks.

    **EFFICIENT**: Returns only counts, NOT full task records. Perfect for dashboard stat cards.

    This endpoint uses SQL aggregation (COUNT with FILTER) for maximum performance.
    Much faster than fetching all tasks and counting on the frontend!

    Query Parameters:
    - task_type: Optional filter by task type (match_suggestion, pitch_review)
    - campaign_id: Optional filter by specific campaign

    Returns:
    - total: Total number of review tasks
    - pending: Number of pending tasks
    - approved: Number of approved tasks
    - rejected: Number of rejected tasks
    - completed: Number of completed tasks (approved + rejected)
    - match_suggestion_total: Total match suggestion tasks (if applicable)
    - pitch_review_total: Total pitch review tasks (if applicable)
    - campaign_id: Campaign ID if filtered
    - campaign_name: Campaign name if filtered

    Example Response:
    {
      "total": 3465,
      "pending": 1234,
      "approved": 1500,
      "rejected": 731,
      "completed": 2231,
      "match_suggestion_total": 2500,
      "pitch_review_total": 965,
      "campaign_id": null,
      "campaign_name": null
    }
    """
    try:
        # OWNERSHIP CHECK: For clients, validate campaign access
        if current_user.get("role") == "client":
            # Get all campaigns owned by this client
            client_campaigns = await campaign_queries.get_campaigns_by_person_id(current_user.get("person_id"))
            client_campaign_ids = [str(c["campaign_id"]) for c in client_campaigns]

            # If they specified a campaign_id, verify they own it
            if campaign_id:
                if campaign_id not in client_campaign_ids:
                    # Return zeros if trying to access a campaign they don't own
                    return ReviewTaskStats(
                        total=0,
                        pending=0,
                        approved=0,
                        rejected=0,
                        completed=0,
                        match_suggestion_total=0,
                        pitch_review_total=0,
                        campaign_id=None,
                        campaign_name=None
                    )
            else:
                # If no specific campaign, require campaign_id for clients
                # Or aggregate across all their campaigns (TODO: implement multi-campaign stats)
                if len(client_campaign_ids) > 0:
                    campaign_id = client_campaign_ids[0]  # Use first campaign as default

        # Get stats from database
        stats = await review_task_queries.get_review_task_stats(
            task_type=task_type,
            campaign_id=campaign_id
        )

        return ReviewTaskStats(**stats)

    except Exception as e:
        logger.exception(f"Error getting review task stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get review task statistics: {str(e)}"
        )

@router.get("/{review_task_id}", response_model=review_task_schemas.ReviewTaskResponse)
async def get_review_task(
    review_task_id: int,
    current_user: dict = Depends(get_current_user)
):
    """Get a specific review task by its ID."""
    task = await review_task_queries.get_review_task_by_id_from_db(review_task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review task not found")
    return task

@router.patch("/{review_task_id}", response_model=review_task_schemas.ReviewTaskResponse)
async def update_review_task(
    review_task_id: int,
    update_data: review_task_schemas.ReviewTaskUpdate,
    current_user: dict = Depends(get_current_user) # User who performs the update
):
    """Update a review task. This is the primary endpoint for users to approve, reject, or reassign tasks."""
    existing_task = await review_task_queries.get_review_task_by_id_from_db(review_task_id)
    if not existing_task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review task not found")
    
    # OWNERSHIP CHECK: Ensure clients can only update tasks for their own campaigns
    if current_user.get("role") == "client":
        campaign = await campaign_queries.get_campaign_by_id(existing_task.get("campaign_id"))
        if not campaign or campaign.get("person_id") != current_user.get("person_id"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to update tasks for this campaign"
            )

    # For status updates, we might trigger specific processing logic
    if update_data.status:
        if existing_task.get('task_type') == 'match_suggestion' and update_data.status in ['approved', 'rejected']:
            # Audit trail: Track who completed this task
            person_id = current_user.get('person_id')
            success = await review_task_queries.process_match_suggestion_approval(
                review_task_id=review_task_id,
                new_status=update_data.status,
                approver_notes=update_data.notes,
                reject_reason=update_data.reject_reason if update_data.status == 'rejected' else None,
                completed_by=person_id
            )
            if not success:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
                                    detail=f"Failed to process match suggestion {update_data.status}.")
            # Fetch the updated task to return the final state including completed_at
            updated_task_after_processing = await review_task_queries.get_review_task_by_id_from_db(review_task_id)
            return updated_task_after_processing
        
        elif existing_task.get('task_type') == 'pitch_review' and update_data.status == 'completed': # or 'approved'
            # Assuming pitch approval updates the pitch_generation and then the review task
            # This logic might be in pitch_generations.approve_pitch_generation which calls update_review_task_status_in_db
            # So, if we call that from here, ensure it doesn't create a loop.
            # For now, a simple status update. The specific approval logic for pitches is in the pitch_generations router.
            # If direct pitch approval from here is needed, wire it similarly to match_suggestion_approval.
            # Audit trail: Track who completed this task
            person_id = current_user.get('person_id')
            updated_task = await review_task_queries.update_review_task_status_in_db(
                review_task_id=review_task_id,
                status=update_data.status,
                notes=update_data.notes,
                completed_by=person_id
            )
            if not updated_task:
                 raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to update review task status to {update_data.status}")
            return updated_task
        else:
            # Generic status update if no special processing is defined for this task_type/status combination
            updated_task = await review_task_queries.update_review_task_status_in_db(
                review_task_id=review_task_id,
                status=update_data.status,
                notes=update_data.notes # Pass notes for generic updates too
            )
            if not updated_task:
                 raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to update review task status to {update_data.status}")
            return updated_task
    else:
        # If only notes or assignment is being changed, without a status change that triggers a workflow.
        # Note: update_review_task_status_in_db is designed for status changes. Need a more generic update for other fields.
        # For simplicity, let's assume updates always involve a status or use notes with a status.
        # If only notes/assignment change is needed without status change, a different DB query might be better.
        # This current structure implies status is key for updates via this endpoint.
        # Or, we can call update_review_task_status_in_db by passing the *existing* status if only notes/assignee changes.
        current_status = existing_task['status']
        updated_task = await review_task_queries.update_review_task_status_in_db(
                review_task_id=review_task_id,
                status=current_status, # Keep current status if not provided in update_data
                notes=update_data.notes
            )
        # Add assignment logic if update_data.assigned_to_id is present - this needs a separate DB query or an extended one.
        # For now, focusing on status and notes. Assignment changes would require extending update_review_task_status_in_db or a new function.
        if not updated_task:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update review task.")
        return updated_task

@router.post("/{review_task_id}/approve",
            response_model=EnhancedReviewTaskResponse,
            summary="Approve/reject review task")
async def approve_review_task(
    review_task_id: int,
    approval_data: ReviewTaskApprovalRequest,
    current_user: dict = Depends(get_current_user)
):
    """
    🎯 FRONTEND INTEGRATION: Approve or reject a review task.
    
    For match_suggestion tasks:
    - approved: Creates outreach eligibility
    - rejected: Archives the match
    """
    try:
        # Get existing task
        existing_task = await review_task_queries.get_review_task_by_id_from_db(review_task_id)
        if not existing_task:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review task not found")
        
        # OWNERSHIP CHECK: Ensure clients can only approve their own campaigns
        if current_user.get("role") == "client":
            # Get the campaign associated with this review task
            campaign = await campaign_queries.get_campaign_by_id(existing_task.get("campaign_id"))
            if not campaign:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, 
                    detail="Campaign not found for this review task"
                )
            
            # Check if the client owns this campaign
            if campaign.get("person_id") != current_user.get("person_id"):
                logger.warning(
                    f"Client {current_user.get('username')} attempted to approve task "
                    f"{review_task_id} for campaign they don't own"
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You don't have permission to approve tasks for this campaign"
                )
        # Staff and admin users can approve any task (no additional check needed)
        
        # Process the approval (this handles match suggestion updates, etc.)
        if existing_task.get('task_type') == 'match_suggestion' and approval_data.status in ['approved', 'rejected']:
            # Audit trail: Track who completed this task
            person_id = current_user.get('person_id')
            success = await review_task_queries.process_match_suggestion_approval(
                review_task_id=review_task_id,
                new_status=approval_data.status,
                approver_notes=approval_data.notes,
                reject_reason=approval_data.reject_reason if approval_data.status == 'rejected' else None,
                completed_by=person_id
            )
            if not success:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to process match suggestion {approval_data.status}"
                )
        
        # Handle pitch review approvals (frontend sends 'approved', we mark as 'completed')
        elif existing_task.get('task_type') == 'pitch_review' and approval_data.status == 'approved':
            # Import pitch_generations queries
            from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries

            # Get the pitch generation ID from metadata
            pitch_gen_id = existing_task.get('metadata', {}).get('pitch_generation_id')
            if not pitch_gen_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No pitch generation ID found in review task metadata"
                )

            # Audit trail: Track who approved this pitch
            person_id = current_user.get('person_id')

            # Approve the pitch generation
            success = await pitch_gen_queries.approve_pitch_generation(
                pitch_gen_id=pitch_gen_id,
                reviewer_id=current_user.get('person_id'),
                approved_by=person_id
            )
            if not success:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to approve pitch generation"
                )
        
        # Get the updated task with enhanced data
        updated_task = await review_task_queries.get_review_task_by_id_from_db(review_task_id)
        enhanced_task = await _build_enhanced_review_task(updated_task)
        
        return enhanced_task
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error approving review task {review_task_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to approve review task: {str(e)}"
        )

@router.post("/bulk-approve",
            response_model=dict,
            summary="Bulk approve/reject multiple review tasks")
async def bulk_approve_review_tasks(
    bulk_approval_data: review_task_schemas.BulkReviewTaskApproval,
    current_user: dict = Depends(get_current_user)
):
    """
    🎯 FRONTEND INTEGRATION: Bulk approve or reject multiple review tasks at once.
    
    This endpoint processes multiple review tasks in a single transaction.
    For match_suggestion tasks:
    - approved: Creates outreach eligibility for each match
    - rejected: Archives each match
    
    Returns:
    - Summary of successful and failed operations
    - Detailed results for each task ID
    """
    try:
        # Validate that at least one task ID is provided
        if not bulk_approval_data.review_task_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No review task IDs provided"
            )
        
        # For client users, verify ownership of all tasks first
        if current_user.get("role") == "client":
            # Fetch all tasks to verify ownership
            for task_id in bulk_approval_data.review_task_ids:
                task = await review_task_queries.get_review_task_by_id_from_db(task_id)
                if not task:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Review task {task_id} not found"
                    )
                
                # Get campaign and verify ownership
                campaign = await campaign_queries.get_campaign_by_id(task.get("campaign_id"))
                if not campaign or campaign.get("person_id") != current_user.get("person_id"):
                    logger.warning(
                        f"Client {current_user.get('username')} attempted to bulk approve task "
                        f"{task_id} for campaign they don't own"
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"You don't have permission to approve task {task_id}"
                    )
        
        # Audit trail: Track who approved these tasks
        person_id = current_user.get('person_id')

        # Process bulk approval
        results = await review_task_queries.bulk_process_match_suggestion_approvals(
            review_task_ids=bulk_approval_data.review_task_ids,
            new_status=bulk_approval_data.status,
            approver_notes=bulk_approval_data.notes,
            reject_reason=bulk_approval_data.reject_reason if bulk_approval_data.status == 'rejected' else None,
            completed_by=person_id
        )
        
        # Log the operation
        logger.info(
            f"User {current_user.get('username')} bulk {bulk_approval_data.status} "
            f"{len(bulk_approval_data.review_task_ids)} tasks: "
            f"{len(results['successful'])} successful, {len(results['failed'])} failed"
        )
        
        return {
            "message": f"Bulk {bulk_approval_data.status} completed",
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
        logger.exception(f"Error in bulk approval: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process bulk approval: {str(e)}"
        )

# Optimized helper function using cached lookups
async def _build_enhanced_review_task_optimized(
    task: dict,
    campaigns_by_id: dict,
    matches_by_id: dict,
    media_by_id: dict,
    discoveries_by_pair: dict
) -> EnhancedReviewTaskResponse:
    """Build enhanced review task with full context using cached data."""
    
    # Get campaign data from cache
    campaign_data = None
    if task.get("campaign_id"):
        import uuid
        campaign_id = task["campaign_id"]
        if isinstance(campaign_id, str):
            campaign_id = uuid.UUID(campaign_id)
        campaign_data = campaigns_by_id.get(campaign_id)
    
    # Get media data and discovery context from cache
    media_data = None
    discovery_data = None
    match_data = None
    pitch_gen_data = None
    pitch_data = None
    
    if task.get("task_type") == "match_suggestion" and task.get("related_id"):
        # Get match suggestion from cache
        match_data = matches_by_id.get(task["related_id"])
        
        if match_data and match_data.get("media_id"):
            # Get media from cache
            media_data = media_by_id.get(match_data["media_id"])
            
            # Get discovery data from cache
            if task.get("campaign_id"):
                discovery_key = (task["campaign_id"], match_data["media_id"])
                discovery_data = discoveries_by_pair.get(discovery_key)
    
    elif task.get("task_type") == "pitch_review" and task.get("related_id"):
        # For pitch review, we still need to fetch individually (for now)
        from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
        from podcast_outreach.database.queries import pitches as pitch_queries
        
        pitch_gen_data = await pitch_gen_queries.get_pitch_generation_by_id(task["related_id"])
        
        if pitch_gen_data:
            # Get the associated pitch record
            pitch_data = await pitch_queries.get_pitch_by_pitch_gen_id(task["related_id"])
            
            # Get media data from cache if available
            if pitch_gen_data.get("media_id"):
                media_data = media_by_id.get(pitch_gen_data["media_id"])
                # If not in cache, fetch it
                if not media_data:
                    media_data = await media_queries.get_media_by_id_from_db(pitch_gen_data["media_id"])
            
            # Try to find the original match suggestion
            if pitch_data and pitch_data.get("matched_keywords"):
                if task.get("campaign_id") and pitch_gen_data.get("media_id"):
                    match_data = await match_queries.get_match_suggestion_by_campaign_and_media_ids(
                        task["campaign_id"], pitch_gen_data["media_id"]
                    )
    
    # Generate user-friendly recommendation
    recommendation = "Review Required"
    key_highlights = []
    potential_concerns = []
    
    vetting_score = task.get("vetting_score") or (match_data.get("vetting_score") if match_data else None)
    if vetting_score:
        score = vetting_score
        if score >= 80:
            recommendation = "Highly Recommended"
            key_highlights.append(f"Excellent vetting score ({score}/100)")
        elif score >= 65:
            recommendation = "Good Match"
            key_highlights.append(f"Good vetting score ({score}/100)")
        elif score >= 50:
            recommendation = "Acceptable Match"
            key_highlights.append(f"Meets minimum criteria ({score}/100)")
        else:
            recommendation = "Below Threshold"
            potential_concerns.append(f"Low vetting score ({score}/100)")
    
    # Add highlights from vetting criteria
    vetting_criteria = task.get("vetting_criteria_met") or (match_data.get("vetting_criteria_met") if match_data else None)
    if vetting_criteria:
        if isinstance(vetting_criteria, dict):
            for criterion, met in vetting_criteria.items():
                if met:
                    key_highlights.append(f"✓ {criterion}")
                else:
                    potential_concerns.append(f"✗ {criterion}")
    
    # Calculate reach range if media data is available
    total_reach = None
    reach_estimate_min = None
    reach_estimate_max = None
    reach_category = None
    
    if media_data and media_data.get("total_reach"):
        total_reach = media_data["total_reach"]
        reach_estimate_min, reach_estimate_max, reach_category = calculate_reach_range(total_reach)
    
    return EnhancedReviewTaskResponse(
        review_task_id=task["review_task_id"],
        task_type=task["task_type"],
        related_id=task["related_id"],
        campaign_id=task["campaign_id"],
        status=task["status"],
        created_at=task["created_at"],
        completed_at=task.get("completed_at"),
        reject_reason=task.get("reject_reason"),
        
        # Campaign context
        campaign_name=campaign_data.get("campaign_name") if campaign_data else None,
        client_name=campaign_data.get("client_name") if campaign_data else None,
        ideal_podcast_description=campaign_data.get("ideal_podcast_description") if campaign_data else None,

        # Media information
        media_id=media_data.get("media_id") if media_data else None,
        media_name=media_data.get("name") if media_data else None,
        media_website=media_data.get("website") if media_data else None,
        media_image_url=media_data.get("image_url") if media_data else None,
        media_description=media_data.get("ai_description") or media_data.get("description") if media_data else None,
        host_names=media_data.get("host_names") if media_data else None,
        
        # Social media handles
        podcast_twitter_url=media_data.get("podcast_twitter_url") if media_data else None,
        podcast_linkedin_url=media_data.get("podcast_linkedin_url") if media_data else None,
        podcast_instagram_url=media_data.get("podcast_instagram_url") if media_data else None,
        podcast_facebook_url=media_data.get("podcast_facebook_url") if media_data else None,
        podcast_youtube_url=media_data.get("podcast_youtube_url") if media_data else None,
        podcast_tiktok_url=media_data.get("podcast_tiktok_url") if media_data else None,
        
        # Discovery context
        discovery_keyword=discovery_data.get("discovery_keyword") if discovery_data else None,
        discovered_at=discovery_data.get("discovered_at") if discovery_data else None,
        
        # Reach metrics
        total_reach=total_reach,
        reach_estimate_min=reach_estimate_min,
        reach_estimate_max=reach_estimate_max,
        reach_category=reach_category,
        
        # AI Vetting Results
        vetting_score=vetting_score,
        vetting_reasoning=task.get("vetting_reasoning") or (match_data.get("vetting_reasoning") if match_data else None),
        vetting_criteria_met=vetting_criteria,
        
        # Match information
        match_id=(match_data.get("match_id") if match_data else None),
        match_score=task.get("match_score") or (match_data.get("match_score") if match_data else None),
        matched_keywords=(match_data.get("matched_keywords") if match_data else None),
        best_matching_episode_id=(match_data.get("best_matching_episode_id") if match_data else None),
        
        # User-friendly summary
        recommendation=recommendation,
        key_highlights=key_highlights[:5],  # Limit to top 5
        potential_concerns=potential_concerns[:3],  # Limit to top 3 concerns
        
        # Pitch-related fields (when task_type is pitch_review)
        pitch_gen_id=pitch_gen_data.get("pitch_gen_id") if pitch_gen_data else None,
        pitch_subject_line=pitch_data.get("subject_line") if pitch_data else None,
        pitch_body_full=pitch_gen_data.get("draft_text") if pitch_gen_data else None,
        pitch_template_used=pitch_gen_data.get("template_id") if pitch_gen_data else None,
        pitch_generation_status=pitch_gen_data.get("generation_status") if pitch_gen_data else None
    )

# Helper function to build enhanced review task responses (original - kept for backward compatibility)
async def _build_enhanced_review_task(task: dict) -> EnhancedReviewTaskResponse:
    """Build enhanced review task with full context"""
    
    # Get campaign data
    campaign_data = None
    if task.get("campaign_id"):
        campaign_data = await campaign_queries.get_campaign_by_id(task["campaign_id"])
    
    # Get media data and discovery context
    media_data = None
    discovery_data = None
    match_data = None
    pitch_gen_data = None
    pitch_data = None
    
    if task.get("task_type") == "match_suggestion" and task.get("related_id"):
        # Get match suggestion to find media_id
        from podcast_outreach.database.queries import match_suggestions as match_queries
        match_data = await match_queries.get_match_suggestion_by_id_from_db(task["related_id"])
        
        if match_data and match_data.get("media_id"):
            media_data = await media_queries.get_media_by_id_from_db(match_data["media_id"])
            
            # Get discovery data for this campaign-media combo
            if task.get("campaign_id"):
                discovery_data = await cmd_queries.get_discovery_by_campaign_and_media(
                    task["campaign_id"], match_data["media_id"]
                )
    
    elif task.get("task_type") == "pitch_review" and task.get("related_id"):
        # For pitch review, related_id is the pitch_gen_id
        from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
        from podcast_outreach.database.queries import pitches as pitch_queries
        
        pitch_gen_data = await pitch_gen_queries.get_pitch_generation_by_id(task["related_id"])
        
        if pitch_gen_data:
            # Get the associated pitch record
            pitch_data = await pitch_queries.get_pitch_by_pitch_gen_id(task["related_id"])
            
            # Get media data
            if pitch_gen_data.get("media_id"):
                media_data = await media_queries.get_media_by_id_from_db(pitch_gen_data["media_id"])
            
            # Get match data to inherit vetting information
            if pitch_data and pitch_data.get("matched_keywords"):
                # Try to find the original match suggestion
                from podcast_outreach.database.queries import match_suggestions as match_queries
                if task.get("campaign_id") and pitch_gen_data.get("media_id"):
                    match_data = await match_queries.get_match_suggestion_by_campaign_and_media_ids(
                        task["campaign_id"], pitch_gen_data["media_id"]
                    )
    
    # Generate user-friendly recommendation
    recommendation = "Review Required"
    key_highlights = []
    potential_concerns = []
    
    if task.get("vetting_score"):
        score = task["vetting_score"]
        if score >= 80:
            recommendation = "Highly Recommended"
            key_highlights.append(f"Excellent vetting score ({score}/100)")
        elif score >= 65:
            recommendation = "Good Match"
            key_highlights.append(f"Good vetting score ({score}/100)")
        elif score >= 50:
            recommendation = "Acceptable Match"
            key_highlights.append(f"Meets minimum criteria ({score}/100)")
        else:
            recommendation = "Below Threshold"
            potential_concerns.append(f"Low vetting score ({score}/100)")
    
    # Add highlights from vetting criteria
    if task.get("vetting_criteria_met"):
        criteria = task["vetting_criteria_met"]
        if isinstance(criteria, dict):
            for criterion, met in criteria.items():
                if met:
                    key_highlights.append(f"✓ {criterion}")
                else:
                    potential_concerns.append(f"✗ {criterion}")
    
    # Calculate reach range if media data is available
    total_reach = None
    reach_estimate_min = None
    reach_estimate_max = None
    reach_category = None
    
    if media_data and media_data.get("total_reach"):
        total_reach = media_data["total_reach"]
        reach_estimate_min, reach_estimate_max, reach_category = calculate_reach_range(total_reach)
    
    return EnhancedReviewTaskResponse(
        review_task_id=task["review_task_id"],
        task_type=task["task_type"],
        related_id=task["related_id"],
        campaign_id=task["campaign_id"],
        status=task["status"],
        created_at=task["created_at"],
        completed_at=task.get("completed_at"),
        reject_reason=task.get("reject_reason"),
        
        # Campaign context
        campaign_name=campaign_data.get("campaign_name") if campaign_data else None,
        client_name=campaign_data.get("client_name") if campaign_data else None,
        ideal_podcast_description=campaign_data.get("ideal_podcast_description") if campaign_data else None,

        # Media information
        media_id=media_data.get("media_id") if media_data else None,
        media_name=media_data.get("name") if media_data else None,
        media_website=media_data.get("website") if media_data else None,
        media_image_url=media_data.get("image_url") if media_data else None,
        media_description=media_data.get("ai_description") or media_data.get("description") if media_data else None,
        host_names=media_data.get("host_names") if media_data else None,
        
        # Social media handles
        podcast_twitter_url=media_data.get("podcast_twitter_url") if media_data else None,
        podcast_linkedin_url=media_data.get("podcast_linkedin_url") if media_data else None,
        podcast_instagram_url=media_data.get("podcast_instagram_url") if media_data else None,
        podcast_facebook_url=media_data.get("podcast_facebook_url") if media_data else None,
        podcast_youtube_url=media_data.get("podcast_youtube_url") if media_data else None,
        podcast_tiktok_url=media_data.get("podcast_tiktok_url") if media_data else None,
        
        # Discovery context
        discovery_keyword=discovery_data.get("discovery_keyword") if discovery_data else None,
        discovered_at=discovery_data.get("discovered_at") if discovery_data else None,
        
        # Reach metrics
        total_reach=total_reach,
        reach_estimate_min=reach_estimate_min,
        reach_estimate_max=reach_estimate_max,
        reach_category=reach_category,
        
        # AI Vetting Results (from task or match_data)
        vetting_score=task.get("vetting_score") or (match_data.get("vetting_score") if match_data else None),
        vetting_reasoning=task.get("vetting_reasoning") or (match_data.get("vetting_reasoning") if match_data else None),
        vetting_criteria_met=task.get("vetting_criteria_met") or (match_data.get("vetting_criteria_met") if match_data else None),
        
        # Match information (from match_data)
        match_id=(match_data.get("match_id") if match_data else None),
        match_score=task.get("match_score") or (match_data.get("match_score") if match_data else None),
        matched_keywords=(match_data.get("matched_keywords") if match_data else None),
        best_matching_episode_id=(match_data.get("best_matching_episode_id") if match_data else None),
        
        # User-friendly summary
        recommendation=recommendation,
        key_highlights=key_highlights[:5],  # Limit to top 5
        potential_concerns=potential_concerns[:3],  # Limit to top 3 concerns
        
        # Pitch-related fields (when task_type is pitch_review)
        pitch_gen_id=pitch_gen_data.get("pitch_gen_id") if pitch_gen_data else None,
        pitch_subject_line=pitch_data.get("subject_line") if pitch_data else None,
        pitch_body_full=pitch_gen_data.get("draft_text") if pitch_gen_data else None,  # Return FULL body for editing
        pitch_template_used=pitch_gen_data.get("template_id") if pitch_gen_data else None,
        pitch_generation_status=pitch_gen_data.get("generation_status") if pitch_gen_data else None
    )