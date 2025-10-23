# podcast_outreach/api/schemas/pitch_schemas.py

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
import uuid
from datetime import datetime

class PitchEmail(BaseModel):
    """Pitch email response model"""
    email_body: str = Field(
        ..., 
        description="The complete pitch email body text, ready to be sent to the podcast host"
    )

class SubjectLine(BaseModel):
    """Subject line response model"""
    subject: str = Field(
        ..., 
        description="A clear, concise, and engaging email subject line"
    )

class PitchGenerationRequest(BaseModel):
    match_id: int = Field(..., description="The ID of the approved match suggestion for which to generate a pitch.")
    pitch_template_id: str = Field(..., description="ID of the pitch template to use (e.g., 'friendly_intro_template').")
    pitch_type: str = Field("initial", description="Type of pitch: initial, follow_up_1, follow_up_2, follow_up_3, or custom")
    parent_pitch_gen_id: Optional[int] = Field(None, description="ID of parent pitch for follow-ups")
    follow_up_delay_days: Optional[int] = Field(None, description="Number of days to wait before sending this follow-up.")

class ManualPitchCreateRequest(BaseModel):
    """Request model for creating a manual pitch without AI generation"""
    match_id: int = Field(..., description="The ID of the approved match suggestion")
    subject_line: Optional[str] = Field(None, min_length=1, max_length=200, description="Email subject line (required if not using template)")
    body_text: Optional[str] = Field(None, min_length=10, description="Email body content (required if not using template)")
    template_id: Optional[str] = Field(None, description="Email template ID to use for mail merge (for free users)")
    recipient_email: Optional[str] = Field(None, description="Override recipient email (defaults to media contact_email)")
    pitch_type: str = Field("initial", description="Type of pitch: initial, follow_up_1, follow_up_2, follow_up_3, or custom")
    parent_pitch_gen_id: Optional[int] = Field(None, description="ID of parent pitch for follow-ups")
    follow_up_delay_days: Optional[int] = Field(None, description="Number of days to wait before sending this follow-up.")

class PitchGenerationResponse(BaseModel):
    pitch_gen_id: int
    campaign_id: uuid.UUID
    media_id: int
    generated_at: datetime
    status: str
    message: str
    pitch_text_preview: Optional[str] = None
    subject_line_preview: Optional[str] = None
    review_task_id: Optional[int] = None

class PitchInDB(BaseModel):
    pitch_id: int
    campaign_id: uuid.UUID
    media_id: int
    attempt_no: int
    match_score: Optional[float]
    matched_keywords: Optional[List[str]]
    score_evaluated_at: Optional[datetime]
    outreach_type: Optional[str]
    subject_line: Optional[str]
    body_snippet: Optional[str]
    send_ts: Optional[datetime]
    reply_bool: Optional[bool]
    reply_ts: Optional[datetime]
    instantly_lead_id: Optional[str] = None # Added for Instantly Lead ID
    pitch_gen_id: Optional[int]
    match_id: Optional[int] = None # Added to support send-sequence endpoint
    placement_id: Optional[int]
    pitch_state: Optional[str]
    client_approval_status: Optional[str]
    created_by: Optional[int]
    created_at: datetime
    recipient_email: Optional[str] = None  # Added for recipient email tracking

    # Enriched fields
    campaign_name: Optional[str] = None
    media_name: Optional[str] = None
    client_name: Optional[str] = None
    # Potentially full draft_text from pitch_generations if displaying sent content
    draft_text: Optional[str] = None 

    class Config:
        from_attributes = True

class PitchGenerationInDB(BaseModel):
    pitch_gen_id: int
    campaign_id: uuid.UUID
    media_id: int
    match_id: Optional[int] = None
    pitch_type: Optional[str] = "initial"
    sequence_number: Optional[int] = 1
    parent_pitch_gen_id: Optional[int] = None
    template_id: Optional[str] = None
    draft_text: Optional[str] = None
    ai_model_used: Optional[str]
    pitch_topic: Optional[str]
    temperature: Optional[float]
    generated_at: datetime
    reviewer_id: Optional[str]
    reviewed_at: Optional[datetime]
    final_text: Optional[str]
    send_ready_bool: Optional[bool]
    generation_status: Optional[str]
    # Audit trail fields
    generated_by: Optional[int] = None
    updated_by: Optional[int] = None

    class Config:
        from_attributes = True

class EmailTemplateInfo(BaseModel):
    """Information about an available email template"""
    template_id: str
    display_name: str
    description: str
    use_case: str
    tone: str
    preview: str
    sort_order: int

class TemplatePreviewRequest(BaseModel):
    """Request to preview a template with actual data"""
    match_id: int = Field(..., description="Match ID to use for data")
    template_id: str = Field(..., description="Template ID to preview")

class TemplatePreviewResponse(BaseModel):
    """Response with merged template preview"""
    subject: str
    body: str
    template_used: str

class FollowUpPitchRequest(BaseModel):
    """Request model for generating a follow-up pitch"""
    template_id: Optional[str] = Field(None, description="ID of the pitch template to use for the follow-up. If not provided, automatically selects appropriate template based on user role and pitch type")

class PitchGenerationContentUpdate(BaseModel):
    draft_text: Optional[str] = Field(None, description="The updated draft text of the pitch email body.")
    new_subject_line: Optional[str] = Field(None, description="The updated subject line for the pitch.")
    recipient_email: Optional[str] = Field(None, description="The updated recipient email address for the pitch.")

    class Config:
        from_attributes = True # Or orm_mode for Pydantic v1 compatibility

class BatchSendRequest(BaseModel):
    """Request model for batch sending pitches"""
    pitch_gen_ids: List[int] = Field(..., description="List of pitch generation IDs to send", min_items=1)

class BulkPitchApprovalRequest(BaseModel):
    """Request model for bulk approving pitch generations"""
    pitch_gen_ids: List[int] = Field(..., description="List of pitch generation IDs to approve", min_items=1)
    notes: Optional[str] = Field(None, description="Optional approval notes")
