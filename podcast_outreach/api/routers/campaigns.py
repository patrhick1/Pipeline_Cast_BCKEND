# podcast_outreach/api/routers/campaigns.py

import uuid
from fastapi import APIRouter, HTTPException, Depends, status, Query, BackgroundTasks
from typing import List, Optional, Dict, Any
from datetime import datetime, date
import logging

# Import schemas
from ..schemas.campaign_schemas import (
    CampaignCreate, CampaignUpdate, CampaignInDB, AnglesBioTriggerResponse,
    QuestionnaireSubmitData, QuestionnaireDraftData, SmartSendSettings,
    CampaignWithSubscription  # <<< NEW IMPORT
)

# Import modular queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import people as people_queries # Needed for person_id validation if desired

# Import AnglesProcessorPG (assuming it's now at services/campaigns/bio_generator.py)
from podcast_outreach.services.campaigns.angles_generator import AnglesProcessorPG # Corrected import path

from podcast_outreach.services.campaigns.questionnaire_processor import (
    process_campaign_questionnaire_submission,
    QuestionnaireProcessor
) 

# Import dependencies for authentication
from ..dependencies import get_current_user, get_admin_user, get_staff_user
from ..dependencies_email_verification import get_verified_user

# Import additional services
from ...database.queries import onboarding_queries
from ...services.email_service import email_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/campaigns", tags=["Campaigns"])

# Add a simple test endpoint to debug database connectivity
@router.get("/test", summary="Test Database Connectivity")
async def test_campaigns_db():
    """
    Test endpoint to verify database connectivity without authentication.
    """
    try:
        # Try to fetch campaigns from database
        campaigns_from_db = await campaign_queries.get_all_campaigns_from_db(skip=0, limit=1)
        return {
            "status": "success", 
            "message": "Database connection working",
            "campaign_count": len(campaigns_from_db),
            "test_timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.exception(f"Error in test_campaigns_db: {e}")
        return {
            "status": "error",
            "message": f"Database error: {str(e)}",
            "test_timestamp": datetime.now().isoformat()
        }

@router.post("/", response_model=CampaignInDB, status_code=status.HTTP_201_CREATED, summary="Create New Campaign")
async def create_campaign_api(
    campaign: CampaignCreate, 
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_admin_user)
):
    """
    Creates a new campaign record. Admin access required.
    Campaigns can only be created for client users, not for admin or staff.
    Also sends onboarding invitation email to the client.
    """
    campaign_dict = campaign.model_dump()
    try:
        # Validate person_id exists and get user details
        person_exists = await people_queries.get_person_by_id_from_db(campaign.person_id)
        if not person_exists:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Person with ID {campaign.person_id} does not exist.")

        # Ensure campaigns can only be created for client users
        person_role = person_exists.get("role")
        if person_role in ["admin", "staff"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot create campaigns for {person_role} users. Campaigns can only be created for client users."
            )

        # Extract person_id from authenticated admin user for audit trail
        admin_person_id = user.get('person_id')

        created_db_campaign = await campaign_queries.create_campaign_in_db(campaign_dict, created_by=admin_person_id)
        if not created_db_campaign:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create campaign in database.")
        
        # Send onboarding invitation email if user hasn't completed onboarding
        onboarding_status = await onboarding_queries.get_onboarding_status(campaign.person_id)
        if not onboarding_status.get("onboarding_completed"):
            # Create onboarding token
            onboarding_token = await onboarding_queries.create_onboarding_token(
                person_id=campaign.person_id,
                campaign_id=created_db_campaign['campaign_id'],
                created_by='admin',
                client_ip=None,
                expiry_days=7
            )
            
            if onboarding_token:
                # Send onboarding email in background
                background_tasks.add_task(
                    email_service.send_onboarding_invitation_email,
                    to_email=person_exists['email'],
                    full_name=person_exists['full_name'],
                    token=onboarding_token,
                    campaign_name=created_db_campaign['campaign_name'],
                    created_by='admin'
                )
                logger.info(f"Admin-created campaign: Onboarding invitation email queued for {person_exists['email']}")
            else:
                logger.error(f"Failed to create onboarding token for admin-created campaign for {person_exists['email']}")
        
        return CampaignInDB(**created_db_campaign)
    except HTTPException:
        raise # Re-raise FastAPI HTTPExceptions
    except Exception as e:
        logger.exception(f"Error in create_campaign_api for campaign name {campaign.campaign_name}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/", response_model=List[CampaignInDB], summary="List Campaigns")
async def list_campaigns_api(
    person_id_query: Optional[int] = Query(None, alias="person_id", description="Filter campaigns by person ID (client ID). Admin/Staff can use this. Clients are auto-filtered."),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=10, le=500),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Lists campaign records with pagination.
    - Clients will only see their own campaigns.
    - Staff/Admins can see all or filter by person_id.
    """
    target_person_id: Optional[int] = None

    if user.get("role") == "client":
        user_person_id = user.get("person_id")
        if not user_person_id:
            logger.error(f"Client user {user.get('username')} missing person_id in token/session.")
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User profile incomplete.")

        if person_id_query is not None and person_id_query != user_person_id:
            logger.warning(f"Client {user_person_id} attempted to access campaigns for person_id {person_id_query}.")
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clients can only access their own campaigns.")
        target_person_id = user_person_id
    elif user.get("role") in ["staff", "admin"]:
        if person_id_query is not None:
            target_person_id = person_id_query
        # If person_id_query is None, target_person_id remains None, fetching all campaigns (respecting pagination)
    else: # Should not happen if roles are well-defined and get_current_user enforces valid roles
        logger.error(f'User with unrecognized role \'{user.get("role")}\' attempted to list campaigns.')
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    try:
        campaigns_from_db = await campaign_queries.get_all_campaigns_from_db(
            skip=skip,
            limit=limit,
            person_id=target_person_id
        )
        return [CampaignInDB(**c) for c in campaigns_from_db]
    except Exception as e:
        logger.exception(f"Error in list_campaigns_api (target_person_id: {target_person_id}): {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/with-subscriptions", response_model=List[CampaignWithSubscription], summary="Get Campaigns with Subscription Info")
async def get_campaigns_with_subscriptions_api(user: dict = Depends(get_current_user)):
    """
    Retrieves campaigns with enriched subscription information.
    - Clients will only see their own campaigns.
    - Staff/Admin can see all campaigns.

    Returns:
        List of campaigns with client details and subscription plan information.
        Each campaign includes: campaign_id, campaign_name, person_id, client_email,
        client_name, and subscription_plan (free, paid_basic, or paid_premium).
    """
    try:
        campaigns_data = await campaign_queries.get_campaigns_with_subscriptions()

        # Filter campaigns for clients - only show their own campaigns
        if user.get("role") == "client":
            user_person_id = user.get("person_id")
            if not user_person_id:
                logger.error(f"Client user {user.get('username')} missing person_id in token/session.")
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User profile incomplete.")

            # Filter to only campaigns belonging to this client
            campaigns_data = [
                campaign for campaign in campaigns_data
                if campaign.get("person_id") == user_person_id
            ]
        # Staff/Admin see all campaigns (no filtering needed)

        return [CampaignWithSubscription(**campaign) for campaign in campaigns_data]
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in get_campaigns_with_subscriptions_api: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{campaign_id}", response_model=CampaignInDB, summary="Get Specific Campaign")
async def get_campaign_api(campaign_id: uuid.UUID, user: dict = Depends(get_current_user)):
    """
    Retrieves a specific campaign record by ID. 
    Clients can view their own campaigns. Staff/Admin can view any campaign.
    """
    try:
        campaign_from_db = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign_from_db:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign with ID {campaign_id} not found.")
        
        # Authorization: Ensure user can access this campaign
        if user.get("role") == "client":
            if campaign_from_db.get("person_id") != user.get("person_id"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only view your own campaigns.")
        # Admin/staff can view any campaign
        
        return CampaignInDB(**campaign_from_db)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in get_campaign_api for ID {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.put("/{campaign_id}", response_model=CampaignInDB, summary="Update Campaign")
async def update_campaign_api(campaign_id: uuid.UUID, campaign_update: CampaignUpdate, user: dict = Depends(get_admin_user)):
    """
    Updates an existing campaign record. Admin access required.
    """
    update_data = campaign_update.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No update data provided.")
    try:
        # Optional: Validate person_id if it's being updated
        if 'person_id' in update_data and update_data['person_id'] is not None:
            person_exists = await people_queries.get_person_by_id_from_db(update_data['person_id'])
            if not person_exists:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Person with ID {update_data['person_id']} does not exist.")

        # Extract person_id from authenticated admin user for audit trail
        admin_person_id = user.get('person_id')

        updated_db_campaign = await campaign_queries.update_campaign(campaign_id, update_data, updated_by=admin_person_id)
        if not updated_db_campaign:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign with ID {campaign_id} not found or update failed.")
        return CampaignInDB(**updated_db_campaign)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in update_campaign_api for ID {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.patch("/me/{campaign_id}", response_model=CampaignInDB, summary="Update My Campaign")
async def update_my_campaign_api(
    campaign_id: uuid.UUID, 
    campaign_update: CampaignUpdate, 
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Updates a campaign owned by the current user. Clients can only edit their own campaigns.
    Restricted fields like person_id cannot be changed by clients.
    """
    # First check if campaign exists and user owns it
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")
    
    # Authorization: Ensure user owns this campaign (unless admin/staff)
    if user.get("role") == "client":
        if campaign.get("person_id") != user.get("person_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only edit your own campaigns.")
    # Admin/staff can edit any campaign via this endpoint too
    
    update_data = campaign_update.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No update data provided.")
    
    # Prevent clients from changing restricted fields
    if user.get("role") == "client":
        restricted_fields = ["person_id", "attio_client_id"]
        for field in restricted_fields:
            if field in update_data:
                del update_data[field]
                logger.warning(f"Client {user.get('person_id')} attempted to update restricted field '{field}' on campaign {campaign_id}")
    
    try:
        # Extract person_id from authenticated user for audit trail
        user_person_id = user.get('person_id')

        updated_db_campaign = await campaign_queries.update_campaign(campaign_id, update_data, updated_by=user_person_id)
        if not updated_db_campaign:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign update failed.")
        return CampaignInDB(**updated_db_campaign)
    except Exception as e:
        logger.exception(f"Error in update_my_campaign_api for ID {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.patch("/{campaign_id}/smart-send", response_model=CampaignInDB, summary="Configure Smart Send Settings")
async def configure_smart_send_api(
    campaign_id: uuid.UUID,
    settings: SmartSendSettings,
    user: dict = Depends(get_current_user)
):
    """
    Configures the Smart Send settings for a campaign.
    This feature is only available to paid users.
    """
    # 1. Validate ownership
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    if user.get("role") == "client" and campaign.get("person_id") != user.get("person_id"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only configure your own campaigns.")

    # 2. Validate plan type (paid users only)
    if user.get("role") == "client":
        from podcast_outreach.database.queries import client_profiles as client_profile_queries
        client_profile = await client_profile_queries.get_client_profile_by_person_id(user.get("person_id"))

        if not client_profile:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client profile not found.")

        plan_type = client_profile.get("plan_type")

        # Check if user has a paid plan
        if plan_type not in ["paid_basic", "paid_premium"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Smart Send is a paid feature. Please upgrade your plan.")

        # Paid_premium clients cannot configure smart send (auto-managed by admin)
        if plan_type == "paid_premium":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Smart Send is automatically managed for Premium (DFY) clients. Your pitches are sent automatically during business hours. Contact support if you need to adjust the sending schedule."
            )

    # 3. Update database
    try:
        from datetime import time

        # Parse time strings to time objects
        start_hour, start_minute = map(int, settings.start_time.split(':'))
        end_hour, end_minute = map(int, settings.end_time.split(':'))

        update_data = {
            "smart_send_enabled": settings.enabled,
            "smart_send_days": settings.days,
            "smart_send_start_time": time(start_hour, start_minute),
            "smart_send_end_time": time(end_hour, end_minute)
        }

        # Extract person_id from authenticated user for audit trail
        user_person_id = user.get('person_id')

        updated_campaign = await campaign_queries.update_campaign(campaign_id, update_data, updated_by=user_person_id)
        if not updated_campaign:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update Smart Send settings.")

        return CampaignInDB(**updated_campaign)
    except Exception as e:
        logger.exception(f"Error configuring Smart Send for campaign {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to save settings.")

@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Campaign")
async def delete_campaign_api(campaign_id: uuid.UUID, user: dict = Depends(get_admin_user)):
    """
    Deletes a campaign record. Admin access required.
    """
    try:
        success = await campaign_queries.delete_campaign_from_db(campaign_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign with ID {campaign_id} not found or delete failed.")
        return # Returns 204 No Content on success
    except Exception as e:
        logger.exception(f"Error in delete_campaign_api for ID {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.post("/{campaign_id}/submit-questionnaire", 
            summary="Submit Questionnaire Data with Social Media Enrichment")
async def submit_campaign_questionnaire_api(
    campaign_id: uuid.UUID, 
    submission_data: QuestionnaireSubmitData,
    user: dict = Depends(get_verified_user),
    enable_social_enrichment: bool = Query(default=True, description="Enable social media enrichment processing")
):
    """
    Enhanced questionnaire submission with automatic social media processing.
    
    Features:
    - Processes questionnaire responses
    - Extracts and validates social media handles
    - Generates AI-powered profile insights
    - Creates ideal podcast description for vetting
    - Generates mock interview transcript
    
    Set enable_social_enrichment=false to use legacy processing only.
    """
    try:
        logger.info(f"Received questionnaire submission for campaign {campaign_id} (social_enrichment={enable_social_enrichment})")
        
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

        # Authorization: Ensure the current user is the owner or an admin/staff
        if user.get("role") not in ["admin", "staff"] and campaign.get("person_id") != user.get("person_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to submit questionnaire for this campaign")

        if enable_social_enrichment:
            # Use enhanced processing with social media enrichment
            processor = QuestionnaireProcessor()
            result = await processor.process_questionnaire_with_social_enrichment(
                str(campaign_id), 
                submission_data.questionnaire_data
            )
            
            if result.get("success"):
                updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)
                if not updated_campaign:
                    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to retrieve campaign after update.")
                
                return {
                    "status": "success",
                    "message": "Questionnaire processed successfully with social media enrichment",
                    "campaign": CampaignInDB(**updated_campaign),
                    "social_insights": {
                        "social_handles_found": len(result.get("social_profile", {}).get("handles", [])),
                        "expertise_topics": result.get("social_profile", {}).get("expertise_topics", []),
                        "ideal_podcast_description": result.get("ideal_podcast_description", "")
                    }
                }
            else:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Enhanced questionnaire processing failed: {result.get('error', 'Unknown error')}"
                )
        else:
            # Use legacy processing (backward compatibility)
            success = await process_campaign_questionnaire_submission(str(campaign_id), submission_data.questionnaire_responses)
            
            if success:
                updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)
                if not updated_campaign:
                    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to retrieve campaign after update.")
                
                return {
                    "status": "success", 
                    "message": "Questionnaire processed successfully (legacy mode)",
                    "campaign": CampaignInDB(**updated_campaign)
                }
            else:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to process questionnaire data.")
                
    except HTTPException:
        raise  # Re-raise HTTP exceptions
    except Exception as e:
        logger.exception(f"Unhandled exception during questionnaire submission for campaign {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {str(e)}")
    

@router.post("/{campaign_id}/save-questionnaire-draft", 
            response_model=CampaignInDB, 
            summary="Save Questionnaire Draft")
async def save_campaign_questionnaire_draft_api(
    campaign_id: uuid.UUID,
    draft_data: QuestionnaireDraftData,
    user: dict = Depends(get_current_user)
):
    """
    Saves a draft of the questionnaire data for a specific campaign.
    Accessible by the client who owns the campaign or staff/admin.
    """
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    if user.get("role") not in ["admin", "staff"] and campaign.get("person_id") != user.get("person_id"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to save draft for this campaign")

    update_payload = {"questionnaire_responses": draft_data.questionnaire_data}

    # Extract person_id from authenticated user for audit trail
    user_person_id = user.get('person_id')

    try:
        updated_campaign = await campaign_queries.update_campaign(campaign_id, update_payload, updated_by=user_person_id)
        if not updated_campaign:
            # This case might indicate an issue with update_campaign or data itself,
            # though get_campaign_by_id right before should have caught non-existence.
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to save questionnaire draft.")
        return CampaignInDB(**updated_campaign)
    except Exception as e:
        logger.error(f"Error saving questionnaire draft for campaign {campaign_id}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Error saving draft: {str(e)}")


@router.post("/{campaign_id}/generate-angles-bio", response_model=AnglesBioTriggerResponse, summary="Trigger Bio & Angles Generation")
async def trigger_angles_bio_generation_api(campaign_id: uuid.UUID, user: dict = Depends(get_current_user)):
    """
    Triggers the AI-powered generation of client bio and talking angles for a campaign.
    Requires the campaign to have questionnaire_responses populated.
    Clients can generate bio/angles for their own campaigns. Staff/Admin can generate for any campaign.

    NOTE: This endpoint now checks for questionnaire_responses instead of mock_interview_transcript,
    as the system has moved to using questionnaire data directly for bio/angles generation.
    """
    campaign_exists = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign_exists:
         raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign {campaign_id} not found.")

    # Authorization: Ensure user can access this campaign
    if user.get("role") == "client":
        if campaign_exists.get("person_id") != user.get("person_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only generate bio/angles for your own campaigns.")
    # Admin/staff can generate for any campaign

    # Updated validation: Check for questionnaire_responses instead of deprecated mock_interview_transcript
    questionnaire_responses = campaign_exists.get("questionnaire_responses")
    if not questionnaire_responses or not isinstance(questionnaire_responses, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Campaign {campaign_id} does not have questionnaire responses. Please submit the questionnaire first."
        )

    processor = AnglesProcessorPG()
    try:
        # The process_campaign method in AnglesProcessorPG uses questionnaire_responses
        # directly to generate bios and angles (no longer uses mock_interview_transcript)
        result = await processor.process_campaign(str(campaign_id))
        
        response_status = result.get("status", "error")
        response_message = result.get("reason") or result.get("bio_doc_link") or "Processing completed."
        if response_status == "success":
            response_message = f"Successfully generated Bio & Angles for campaign {campaign_id}."

        return AnglesBioTriggerResponse(
            campaign_id=campaign_id,
            status=response_status,
            message=response_message,
            details=result
        )
    except Exception as e:
        logger.exception(f"Unhandled exception during angles/bio generation trigger for campaign {campaign_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {str(e)}")
    finally:
        processor.cleanup()


@router.patch("/{campaign_id}/admin/auto-discovery", summary="Admin: Manage Auto-Discovery Settings")
async def admin_update_auto_discovery(
    campaign_id: uuid.UUID,
    enabled: bool = Query(..., description="Enable or disable auto-discovery"),
    reset_status: bool = Query(False, description="Reset status to pending if enabling"),
    user: dict = Depends(get_admin_user)
):
    """
    Admin-only endpoint to manage auto-discovery settings for any campaign.
    
    Parameters:
    - campaign_id: The campaign to update
    - enabled: Enable (true) or disable (false) auto-discovery
    - reset_status: If true and enabling, sets status to 'pending' to trigger new discovery
    
    Returns updated campaign with auto-discovery fields.
    """
    # Verify campaign exists
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f"Campaign {campaign_id} not found."
        )
    
    # Prepare update data
    update_data = {
        'auto_discovery_enabled': enabled
    }
    
    # Set appropriate status based on enabled state
    if enabled:
        # When enabling, optionally reset to pending to trigger discovery
        if reset_status or campaign.get('auto_discovery_status') == 'disabled':
            update_data['auto_discovery_status'] = 'pending'
        # Clear any previous errors when re-enabling
        update_data['auto_discovery_error'] = None
    else:
        # When disabling, set status to disabled
        update_data['auto_discovery_status'] = 'disabled'
    
    try:
        # Extract person_id from authenticated admin user for audit trail
        admin_person_id = user.get('person_id')

        # Update the campaign
        updated_campaign = await campaign_queries.update_campaign(campaign_id, update_data, updated_by=admin_person_id)
        if not updated_campaign:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update campaign auto-discovery settings."
            )
        
        # Log the admin action
        logger.info(
            f"Admin {user.get('username')} {'enabled' if enabled else 'disabled'} "
            f"auto-discovery for campaign {campaign_id}"
        )
        
        # If enabling and campaign has ideal_podcast_description, optionally trigger discovery
        if enabled and updated_campaign.get('ideal_podcast_description') and reset_status:
            try:
                from podcast_outreach.services.tasks.manager import task_manager
                import time
                
                task_id = f"admin_auto_discovery_{campaign_id}_{int(time.time())}"
                task_manager.start_task(task_id, "admin_triggered_auto_discovery")
                task_manager.run_single_campaign_auto_discovery(task_id, str(campaign_id))
                
                message = "Auto-discovery enabled and discovery process initiated"
            except Exception as e:
                logger.warning(f"Could not trigger immediate discovery: {e}")
                message = "Auto-discovery enabled (will run on next scheduled cycle)"
        else:
            message = f"Auto-discovery {'enabled' if enabled else 'disabled'} for campaign"
        
        return {
            "campaign_id": campaign_id,
            "auto_discovery_enabled": updated_campaign.get('auto_discovery_enabled'),
            "auto_discovery_status": updated_campaign.get('auto_discovery_status'),
            "auto_discovery_last_run": updated_campaign.get('auto_discovery_last_run'),
            "auto_discovery_error": updated_campaign.get('auto_discovery_error'),
            "message": message,
            "updated_by": user.get('username'),
            "updated_at": datetime.now()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error updating auto-discovery for campaign {campaign_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update auto-discovery settings: {str(e)}"
        )

@router.get("/{campaign_id}/admin/auto-discovery-details", summary="Admin: Get Detailed Auto-Discovery Info")
async def admin_get_auto_discovery_details(
    campaign_id: uuid.UUID,
    user: dict = Depends(get_admin_user)
):
    """
    Admin-only endpoint to get detailed auto-discovery information for a campaign.
    Includes discovery history, progress details, and diagnostic information.
    """
    # Verify campaign exists
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campaign {campaign_id} not found."
        )
    
    # Get additional discovery statistics
    from podcast_outreach.database.connection import get_db_pool, close_db_pool
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            # Get discovery statistics
            stats = await conn.fetchrow("""
                SELECT 
                    COUNT(DISTINCT ms.media_id) as total_discoveries,
                    COUNT(DISTINCT CASE WHEN ms.vetting_score >= 70 THEN ms.media_id END) as qualified_discoveries,
                    COUNT(DISTINCT CASE WHEN ms.match_status = 'approved' THEN ms.media_id END) as approved_matches,
                    MAX(ms.created_at) as last_discovery_date
                FROM match_suggestions ms
                WHERE ms.campaign_id = $1
            """, campaign_id)
            
            # Get recent discovery activity
            recent_activity = await conn.fetch("""
                SELECT 
                    created_at,
                    media_name,
                    vetting_score,
                    match_status
                FROM match_suggestions
                WHERE campaign_id = $1
                ORDER BY created_at DESC
                LIMIT 5
            """, campaign_id)
            
    except Exception as e:
        logger.error(f"Error fetching discovery stats: {e}")
        stats = None
        recent_activity = []
    
    return {
        "campaign_id": campaign_id,
        "campaign_name": campaign.get('campaign_name'),
        "auto_discovery": {
            "enabled": campaign.get('auto_discovery_enabled'),
            "status": campaign.get('auto_discovery_status'),
            "last_run": campaign.get('auto_discovery_last_run'),
            "last_heartbeat": campaign.get('auto_discovery_last_heartbeat'),
            "progress": campaign.get('auto_discovery_progress', {}),
            "error": campaign.get('auto_discovery_error'),
            "ideal_podcast_description": bool(campaign.get('ideal_podcast_description'))
        },
        "statistics": {
            "total_discoveries": stats['total_discoveries'] if stats else 0,
            "qualified_discoveries": stats['qualified_discoveries'] if stats else 0,
            "approved_matches": stats['approved_matches'] if stats else 0,
            "last_discovery_date": stats['last_discovery_date'] if stats else None
        },
        "recent_discoveries": [
            {
                "date": act['created_at'],
                "media_name": act['media_name'],
                "vetting_score": act['vetting_score'],
                "status": act['match_status']
            }
            for act in recent_activity
        ] if recent_activity else []
    }

@router.get("/{campaign_id}/placement-metrics", summary="Get Placement Metrics for Campaign")
async def get_placement_metrics(
    campaign_id: uuid.UUID,
    user: dict = Depends(get_current_user)
):
    """
    Get placement analytics metrics for a specific campaign.
    Returns placement statistics including total placements, placement rate,
    status breakdown, and upcoming placement events.
    """
    try:
        # Verify campaign exists and user has access
        campaign = await campaign_queries.get_campaign_by_id_from_db(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")
        
        # Check if user has access to this campaign
        if user.get("role") == "client":
            if campaign.get("person_id") != user.get("person_id"):
                raise HTTPException(status_code=403, detail="Access denied to this campaign")
        
        # Import placement queries
        from podcast_outreach.database.queries import placements as placement_queries
        from podcast_outreach.database.queries import pitches as pitch_queries
        
        # Get all placements for the campaign
        placements = await placement_queries.get_placements_for_campaign(campaign_id)
        
        # Get total pitches sent for this campaign to calculate placement rate
        # Count pitches in sent state or beyond
        sent_states = ["sent", "replied", "clicked", "replied_interested", "live", "paid"]
        total_pitches = await pitch_queries.count_pitches_by_campaign(
            campaign_id=campaign_id,
            pitch_states=sent_states
        )
        
        # Calculate metrics
        total_placements = len(placements) if placements else 0
        placement_rate = (total_placements / total_pitches * 100) if total_pitches > 0 else 0.0
        
        # Count by status
        status_counts = {
            "scheduled": 0,
            "completed": 0,
            "cancelled": 0,
            "published": 0,
            "recorded": 0,
            "scheduling": 0
        }
        
        upcoming_placements = []
        
        for placement in (placements or []):
            status = placement.get("current_status", "").lower()
            
            # Map various statuses to simplified categories
            if status == "scheduling":
                status_counts["scheduling"] += 1
            elif status == "scheduled":
                status_counts["scheduled"] += 1
            elif status in ["published", "paid"]:
                status_counts["completed"] += 1
            elif status == "recorded":
                status_counts["recorded"] += 1
            elif status in ["cancelled", "rejected"]:
                status_counts["cancelled"] += 1
            
            # Add to upcoming placements if scheduled
            if status in ["scheduled", "scheduling"]:
                # Get media info for the placement
                from podcast_outreach.database.queries import media as media_queries
                media = await media_queries.get_media_by_id_from_db(placement.get("media_id"))
                
                upcoming_event = {
                    "placement_id": placement.get("placement_id"),
                    "media_id": placement.get("media_id"),
                    "podcast_name": media.get("name") if media else "Unknown Podcast",
                    "host_names": media.get("host_names", []) if media else [],
                    "recording_date": placement.get("recording_date"),
                    "go_live_date": placement.get("go_live_date"),
                    "status": placement.get("current_status"),
                    "topic": placement.get("outreach_topic"),
                    "notes": placement.get("notes")
                }
                
                # Only add if there's a future date
                from datetime import datetime, date
                today = date.today()
                
                recording_date = placement.get("recording_date")
                go_live_date = placement.get("go_live_date")
                
                # Check if dates are in the future
                if recording_date and isinstance(recording_date, (date, datetime)):
                    if recording_date >= today:
                        upcoming_event["scheduled_date"] = recording_date.isoformat()
                        upcoming_event["date_type"] = "recording"
                        upcoming_placements.append(upcoming_event)
                elif go_live_date and isinstance(go_live_date, (date, datetime)):
                    if go_live_date >= today:
                        upcoming_event["scheduled_date"] = go_live_date.isoformat()
                        upcoming_event["date_type"] = "go_live"
                        upcoming_placements.append(upcoming_event)
                elif status in ["scheduled", "scheduling"]:
                    # Include even without date if status indicates it's upcoming
                    upcoming_event["scheduled_date"] = None
                    upcoming_event["date_type"] = "pending"
                    upcoming_placements.append(upcoming_event)
        
        # Sort upcoming placements by date
        upcoming_placements.sort(
            key=lambda x: x.get("scheduled_date") or "9999-12-31"
        )
        
        return {
            "campaign_id": str(campaign_id),
            "campaign_name": campaign.get("campaign_name"),
            "total_placements": total_placements,
            "total_pitches_sent": total_pitches,
            "placement_rate": round(placement_rate, 2),
            "by_status": {
                "scheduled": status_counts["scheduled"],
                "completed": status_counts["completed"],
                "cancelled": status_counts["cancelled"]
            },
            "detailed_status": status_counts,  # Include more detailed breakdown
            "upcoming_placements": upcoming_placements[:10]  # Limit to 10 most recent
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching placement metrics for campaign {campaign_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch placement metrics: {str(e)}"
        )




