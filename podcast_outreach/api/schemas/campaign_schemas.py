# podcast_outreach/api/schemas/campaign_schemas.py

import uuid
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict, Any
from datetime import datetime, date, time

class CampaignBase(BaseModel):
    person_id: int # Foreign key to PEOPLE table
    attio_client_id: Optional[uuid.UUID] = None
    campaign_name: str
    campaign_type: Optional[str] = None
    campaign_bio: Optional[str] = None # Link to GDoc or text
    campaign_angles: Optional[str] = None # Link to GDoc or text
    campaign_keywords: Optional[List[str]] = None # Stored as TEXT[] in DB
    questionnaire_keywords: Optional[List[str]] = None # LLM generated keywords from questionnaire
    gdoc_keywords: Optional[List[str]] = None # Keywords from Google Docs analysis
    compiled_social_posts: Optional[str] = None # Link to GDoc or text
    podcast_transcript_content: Optional[str] = None # Full content (previously GDoc link)
    compiled_articles_content: Optional[str] = None # Full content (previously GDoc link)
    mock_interview_transcript: Optional[str] = None # Link to GDoc or text
    # embedding: Optional[List[float]] = None # VECTOR(1536) - Handled separately if needed
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    goal_note: Optional[str] = None
    media_kit_content: Optional[str] = None  # Full content (previously GDoc URL)
    instantly_campaign_id: Optional[str] = None # Instantly.ai campaign ID for integration
    ideal_podcast_description: Optional[str] = None  # Description of ideal podcast for vetting
    questionnaire_responses: Optional[Dict[str, Any]] = None
    # Auto-discovery fields
    auto_discovery_enabled: Optional[bool] = True
    auto_discovery_status: Optional[str] = 'pending'
    auto_discovery_last_run: Optional[datetime] = None
    auto_discovery_last_heartbeat: Optional[datetime] = None
    auto_discovery_progress: Optional[Dict[str, Any]] = None
    auto_discovery_error: Optional[str] = None
    # Smart send fields
    smart_send_enabled: Optional[bool] = False
    smart_send_days: Optional[List[int]] = None
    smart_send_start_time: Optional[time] = None
    smart_send_end_time: Optional[time] = None

class CampaignCreate(CampaignBase):
    campaign_id: uuid.UUID = Field(default_factory=uuid.uuid4) # Client can provide or defaults to new UUID

class CampaignUpdate(BaseModel):
    person_id: Optional[int] = None
    attio_client_id: Optional[uuid.UUID] = None
    campaign_name: Optional[str] = None
    campaign_type: Optional[str] = None
    campaign_bio: Optional[str] = None
    campaign_angles: Optional[str] = None
    campaign_keywords: Optional[List[str]] = None
    questionnaire_keywords: Optional[List[str]] = None # Allow updating this field too
    gdoc_keywords: Optional[List[str]] = None # Keywords from Google Docs analysis
    compiled_social_posts: Optional[str] = None
    podcast_transcript_content: Optional[str] = None
    compiled_articles_content: Optional[str] = None
    mock_interview_transcript: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    goal_note: Optional[str] = None
    media_kit_content: Optional[str] = None  # Full content (previously GDoc URL)
    instantly_campaign_id: Optional[str] = None # Instantly.ai campaign ID for integration
    ideal_podcast_description: Optional[str] = None  # Description of ideal podcast for vetting
    questionnaire_responses: Optional[Dict[str, Any]] = None
    # Auto-discovery fields
    auto_discovery_enabled: Optional[bool] = None
    auto_discovery_status: Optional[str] = None  # 'pending', 'running', 'completed', 'disabled', 'error'
    # Smart send fields
    smart_send_enabled: Optional[bool] = None
    smart_send_days: Optional[List[int]] = None
    smart_send_start_time: Optional[time] = None
    smart_send_end_time: Optional[time] = None

class CampaignInDB(CampaignBase):
    campaign_id: uuid.UUID
    created_at: datetime
    # Auto-discovery fields are inherited from CampaignBase
    # Audit trail fields
    created_by: Optional[int] = None
    updated_by: Optional[int] = None

    class Config:
        from_attributes = True # For SQLAlchemy or other ORMs; helps map to DB objects

class QuestionnaireDraftData(BaseModel):
    questionnaire_data: Dict[str, Any] = Field(..., description="Partial or complete questionnaire data to be saved as a draft.")

class AnglesBioTriggerResponse(BaseModel):
    campaign_id: uuid.UUID
    status: str # e.g., "processing_started", "success", "error", "skipped"
    message: str
    details: Optional[Dict[str, Any]] = None

class QuestionnaireSubmitData(BaseModel):
    questionnaire_data: Dict[str, Any] # This will hold the structured JSON from the frontend

class SmartSendSettings(BaseModel):
    enabled: bool
    days: List[int]
    start_time: str  # e.g., "09:00"
    end_time: str    # e.g., "17:00"

    @field_validator('days')
    @classmethod
    def validate_days(cls, v):
        if not isinstance(v, list):
            raise ValueError("days must be a list")
        for day in v:
            if not isinstance(day, int) or day < 0 or day > 6:
                raise ValueError(f"Each day must be an integer between 0 and 6, got {day}")
        return v

class CampaignWithSubscription(BaseModel):
    """Schema for campaign data enriched with subscription information."""
    campaign_id: uuid.UUID
    campaign_name: str
    person_id: int
    client_email: str
    client_name: str
    subscription_plan: str  # 'free', 'paid_basic', or 'paid_premium'

    class Config:
        from_attributes = True
