# podcast_outreach/api/schemas/staff_operations_schemas.py

from pydantic import BaseModel, Field, EmailStr
from typing import Optional, Dict, Any, List
from enum import Enum

class PlanType(str, Enum):
    """Client plan types"""
    FREE = "free"
    PAID_BASIC = "paid_basic"
    PAID_PREMIUM = "paid_premium"

class ClientCreateRequest(BaseModel):
    """Request schema for creating a client account"""
    email: EmailStr = Field(..., description="Client email address")
    full_name: str = Field(..., min_length=1, description="Client full name")
    company_name: Optional[str] = Field(None, description="Company name (optional)")
    plan_type: PlanType = Field(PlanType.FREE, description="Subscription plan type")
    password: Optional[str] = Field(None, min_length=8, description="Custom password (optional, default: Welcome123!)")
    create_campaign: bool = Field(False, description="Whether to create an initial campaign")
    campaign_name: Optional[str] = Field(None, description="Campaign name if creating campaign")
    campaign_bio: Optional[str] = Field(None, description="Campaign bio/description if creating campaign")

    class Config:
        json_schema_extra = {
            "example": {
                "email": "client@example.com",
                "full_name": "John Doe",
                "company_name": "Acme Corp",
                "plan_type": "paid_basic",
                "create_campaign": True,
                "campaign_name": "John's Podcast Tour"
            }
        }

class ClientCreateResponse(BaseModel):
    """Response schema for client creation"""
    success: bool = Field(..., description="Whether the operation succeeded")
    message: str = Field(..., description="Success or error message")
    person_id: Optional[int] = Field(None, description="Created person ID")
    email: Optional[str] = Field(None, description="Client email")
    full_name: Optional[str] = Field(None, description="Client full name")
    plan_type: Optional[str] = Field(None, description="Assigned plan type")
    client_profile_id: Optional[int] = Field(None, description="Created client profile ID")
    campaign_id: Optional[str] = Field(None, description="Created campaign ID if applicable")
    default_password_used: bool = Field(False, description="Whether default password was used")

class MediaKitGenerateRequest(BaseModel):
    """Request schema for generating a media kit"""
    campaign_id: str = Field(..., description="Campaign ID (UUID)")
    use_llm_keyword_refinement: bool = Field(True, description="Use LLM to refine keywords")
    force_regenerate: bool = Field(False, description="Force regeneration even if media kit exists")

    class Config:
        json_schema_extra = {
            "example": {
                "campaign_id": "dbe2f2a9-bed7-4175-ad72-34f608bf7b4b",
                "use_llm_keyword_refinement": True,
                "force_regenerate": False
            }
        }

class MediaKitGenerateResponse(BaseModel):
    """Response schema for media kit generation"""
    success: bool = Field(..., description="Whether the operation succeeded")
    message: str = Field(..., description="Success or error message")
    campaign_id: Optional[str] = Field(None, description="Campaign ID")
    media_kit_id: Optional[int] = Field(None, description="Generated media kit ID")
    media_kit_slug: Optional[str] = Field(None, description="Media kit URL slug")
    keywords_count: Optional[int] = Field(None, description="Number of keywords generated")
    embedding_generated: bool = Field(False, description="Whether embedding was generated")
    warnings: List[str] = Field(default_factory=list, description="Any warnings during generation")

class QuestionnaireUploadRequest(BaseModel):
    """Request schema for uploading questionnaire data"""
    campaign_id: str = Field(..., description="Campaign ID (UUID)")
    questionnaire_data: Dict[str, Any] = Field(..., description="Questionnaire JSON data")
    generate_media_kit: bool = Field(True, description="Automatically generate media kit after upload")

    class Config:
        json_schema_extra = {
            "example": {
                "campaign_id": "dbe2f2a9-bed7-4175-ad72-34f608bf7b4b",
                "questionnaire_data": {
                    "personal_info": {
                        "name": "John Doe",
                        "title": "CEO"
                    },
                    "topics": ["Technology", "Leadership"],
                    "expertise": ["AI", "Startups"]
                },
                "generate_media_kit": True
            }
        }

class QuestionnaireUploadResponse(BaseModel):
    """Response schema for questionnaire upload - includes complete workflow results"""
    success: bool = Field(..., description="Whether the operation succeeded")
    message: str = Field(..., description="Success or error message")
    campaign_id: Optional[str] = Field(None, description="Campaign ID")
    questionnaire_saved: bool = Field(False, description="Whether questionnaire was saved")
    workflow_completed: Optional[bool] = Field(None, description="Whether the complete automated workflow finished")
    keywords_generated: Optional[int] = Field(None, description="Number of keywords generated from questionnaire")
    bio_generated: Optional[bool] = Field(None, description="Whether bio was generated")
    angles_generated: Optional[bool] = Field(None, description="Whether angles were generated")
    ideal_podcast_description_generated: Optional[bool] = Field(None, description="Whether ideal podcast description was generated")
    embedding_generated: Optional[bool] = Field(None, description="Whether campaign embedding was generated")
    media_kit_generated: bool = Field(False, description="Whether media kit was generated")
    media_kit_slug: Optional[str] = Field(None, description="Media kit URL slug if generated")
    media_kit_id: Optional[str] = Field(None, description="Media kit ID if generated")

class CampaignListItem(BaseModel):
    """Schema for campaign list items"""
    campaign_id: str = Field(..., description="Campaign ID")
    campaign_name: str = Field(..., description="Campaign name")
    person_id: int = Field(..., description="Owner person ID")
    client_name: Optional[str] = Field(None, description="Client name")
    has_questionnaire: bool = Field(False, description="Whether questionnaire exists")
    has_media_kit: bool = Field(False, description="Whether media kit exists")
    created_at: Optional[str] = Field(None, description="Creation timestamp")

class ClientListItem(BaseModel):
    """Schema for client list items"""
    person_id: int = Field(..., description="Person ID")
    email: str = Field(..., description="Client email")
    full_name: Optional[str] = Field(None, description="Full name")
    plan_type: Optional[str] = Field(None, description="Current plan type")
    campaign_count: int = Field(0, description="Number of campaigns")
    created_at: Optional[str] = Field(None, description="Account creation date")
    is_active: bool = Field(True, description="Account active status")
