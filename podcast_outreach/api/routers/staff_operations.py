# podcast_outreach/api/routers/staff_operations.py
"""
API endpoints for staff operations including client account management
and media kit generation.
"""

import logging
import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import JSONResponse

from podcast_outreach.api.dependencies import get_staff_user
from podcast_outreach.api.schemas.staff_operations_schemas import (
    ClientCreateRequest,
    ClientCreateResponse,
    MediaKitGenerateRequest,
    MediaKitGenerateResponse,
    QuestionnaireUploadRequest,
    QuestionnaireUploadResponse,
    CampaignListItem,
    ClientListItem
)
from podcast_outreach.services.staff.client_account_service import ClientAccountService
from podcast_outreach.services.staff.media_kit_service import MediaKitOperationsService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/staff",
    tags=["staff-operations"],
    dependencies=[Depends(get_staff_user)]  # Requires staff or admin role
)


# ============= Client Account Management Endpoints =============

@router.post("/clients/create", response_model=ClientCreateResponse)
async def create_client_account(request: ClientCreateRequest):
    """
    Create a new client account with specified plan and optional campaign.

    Requires staff or admin role.
    """
    try:
        logger.info(f"Creating client account for {request.email}")

        success, result = await ClientAccountService.create_client_account(
            email=request.email,
            full_name=request.full_name,
            plan_type=request.plan_type.value,
            company_name=request.company_name,
            password=request.password,
            create_campaign=request.create_campaign,
            campaign_name=request.campaign_name,
            campaign_bio=request.campaign_bio
        )

        if not success:
            error_msg = result.get('error', 'Unknown error')
            raise HTTPException(status_code=400, detail=error_msg)

        response = ClientCreateResponse(
            success=True,
            message=f"Client account created successfully for {request.email}",
            person_id=result.get('person_id'),
            email=result.get('email'),
            full_name=result.get('full_name'),
            plan_type=result.get('plan_type'),
            client_profile_id=result.get('client_profile_id'),
            campaign_id=result.get('campaign_id'),
            default_password_used=result.get('default_password_used', False)
        )

        logger.info(f"Successfully created client account: {request.email} (ID: {result.get('person_id')})")
        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating client account: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/clients", response_model=List[ClientListItem])
async def get_all_clients(include_inactive: bool = False):
    """
    Get list of all client accounts.

    Requires staff or admin role.
    """
    try:
        clients = await ClientAccountService.get_all_clients(include_inactive=include_inactive)
        return clients

    except Exception as e:
        logger.error(f"Error fetching clients: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ============= Media Kit Management Endpoints =============

@router.post("/media-kits/generate", response_model=MediaKitGenerateResponse)
async def generate_media_kit(request: MediaKitGenerateRequest):
    """
    Generate media kit, keywords, and embeddings for a campaign.

    Requires staff or admin role.
    """
    try:
        logger.info(f"Generating media kit for campaign {request.campaign_id}")

        # Convert string campaign_id to UUID
        try:
            campaign_uuid = uuid.UUID(request.campaign_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid campaign ID format")

        success, result = await MediaKitOperationsService.generate_media_kit(
            campaign_id=campaign_uuid,
            use_llm_keyword_refinement=request.use_llm_keyword_refinement,
            force_regenerate=request.force_regenerate
        )

        if not success:
            error_msg = result.get('error', 'Unknown error')
            warnings = result.get('warnings', [])
            raise HTTPException(
                status_code=400,
                detail={"error": error_msg, "warnings": warnings}
            )

        response = MediaKitGenerateResponse(
            success=True,
            message="Media kit generated successfully",
            campaign_id=request.campaign_id,
            media_kit_id=result.get('media_kit_id'),
            media_kit_slug=result.get('media_kit_slug'),
            keywords_count=result.get('keywords_count'),
            embedding_generated=result.get('embedding_generated', False),
            warnings=result.get('warnings', [])
        )

        logger.info(f"Successfully generated media kit for campaign {request.campaign_id}")
        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating media kit: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/media-kits/upload-questionnaire", response_model=QuestionnaireUploadResponse)
async def upload_questionnaire(request: QuestionnaireUploadRequest):
    """
    Upload questionnaire JSON data for a campaign and optionally generate media kit.

    Requires staff or admin role.
    """
    try:
        logger.info(f"Uploading questionnaire for campaign {request.campaign_id}")

        # Convert string campaign_id to UUID
        try:
            campaign_uuid = uuid.UUID(request.campaign_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid campaign ID format")

        success, result = await MediaKitOperationsService.upload_questionnaire(
            campaign_id=campaign_uuid,
            questionnaire_data=request.questionnaire_data,
            generate_media_kit=request.generate_media_kit
        )

        if not success:
            error_msg = result.get('error', 'Unknown error')
            raise HTTPException(status_code=400, detail=error_msg)

        response = QuestionnaireUploadResponse(
            success=True,
            message="Questionnaire uploaded and complete workflow executed successfully",
            campaign_id=request.campaign_id,
            questionnaire_saved=result.get('questionnaire_saved', False),
            workflow_completed=result.get('workflow_completed', False),
            keywords_generated=result.get('keywords_generated'),
            bio_generated=result.get('bio_generated'),
            angles_generated=result.get('angles_generated'),
            ideal_podcast_description_generated=result.get('ideal_podcast_description_generated'),
            embedding_generated=result.get('embedding_generated'),
            media_kit_generated=result.get('media_kit_generated', False),
            media_kit_slug=result.get('media_kit_slug'),
            media_kit_id=result.get('media_kit_id')
        )

        logger.info(f"Successfully uploaded questionnaire for campaign {request.campaign_id}")
        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading questionnaire: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/campaigns", response_model=List[CampaignListItem])
async def get_campaigns_for_operations(campaign_id: str = None):
    """
    Get list of campaigns for staff operations (media kit generation, etc.).
    Optionally filter by campaign_id.

    Args:
        campaign_id: Optional campaign UUID to filter by

    Requires staff or admin role.
    """
    try:
        campaigns = await MediaKitOperationsService.get_campaigns_for_selection()

        # Filter by campaign_id if provided
        if campaign_id:
            campaigns = [c for c in campaigns if str(c.campaign_id) == campaign_id]

        return campaigns

    except Exception as e:
        logger.error(f"Error fetching campaigns: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/media-kits/status/{campaign_id}")
async def get_media_kit_status(campaign_id: str):
    """
    Check media kit generation status for a campaign.

    Requires staff or admin role.
    """
    try:
        # Convert string campaign_id to UUID
        try:
            campaign_uuid = uuid.UUID(campaign_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid campaign ID format")

        campaign, person, warnings = await MediaKitOperationsService.verify_campaign_data(campaign_uuid)

        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        # Check if media kit exists
        from podcast_outreach.services.media_kits.generator import MediaKitService
        media_kit_service = MediaKitService()
        media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_uuid)

        return {
            "campaign_id": campaign_id,
            "campaign_name": campaign.get('campaign_name'),
            "has_media_kit": bool(media_kit),
            "media_kit_slug": media_kit.get('slug') if media_kit else None,
            "has_questionnaire": bool(campaign.get('questionnaire_responses')),
            "has_keywords": bool(campaign.get('campaign_keywords')),
            "has_embedding": bool(campaign.get('embedding')),
            "warnings": warnings
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error checking media kit status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
