# podcast_outreach/api/schemas/inbox_schemas.py

from typing import List, Optional, Dict, Any
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


# Request Schemas
class SendEmailRequest(BaseModel):
    """Schema for sending a new email"""
    to: List[EmailStr] = Field(..., description="List of recipient email addresses")
    subject: str = Field(..., description="Email subject line")
    body: str = Field(..., description="Email body content (HTML or plain text)")
    cc: Optional[List[EmailStr]] = Field(None, description="CC recipients")
    bcc: Optional[List[EmailStr]] = Field(None, description="BCC recipients")
    grant_id: Optional[str] = Field(None, description="Nylas grant ID to use for sending")


class ReplyMessageRequest(BaseModel):
    """Schema for replying to an email message"""
    body: str = Field(..., description="Reply message body")
    reply_all: bool = Field(False, description="Whether to reply to all recipients")
    to: Optional[List[EmailStr]] = Field(None, description="Override recipient email addresses")
    cc: Optional[List[EmailStr]] = Field(None, description="CC email addresses")
    bcc: Optional[List[EmailStr]] = Field(None, description="BCC email addresses")
    subject: Optional[str] = Field(None, description="Override email subject")


class ArchiveThreadRequest(BaseModel):
    """Schema for archiving a thread"""
    thread_id: str = Field(..., description="Thread ID to archive")


class MarkThreadReadRequest(BaseModel):
    """Schema for marking a thread as read"""
    thread_id: str = Field(..., description="Thread ID to mark as read")


class ToggleStarRequest(BaseModel):
    """Schema for toggling star status on a thread"""
    thread_id: str = Field(..., description="Thread ID to star/unstar")
    starred: Optional[bool] = Field(None, description="Explicit star status (None to toggle)")


# Response Schemas
class EmailParticipant(BaseModel):
    """Schema for email participant"""
    email: str
    name: Optional[str] = None


class InboxMessage(BaseModel):
    """Schema for an inbox message"""
    message_id: str
    thread_id: str
    grant_id: Optional[str] = None
    subject: Optional[str] = None
    snippet: Optional[str] = None
    body_plain: Optional[str] = None
    body_html: Optional[str] = None
    from_email: Optional[str] = None
    from_name: Optional[str] = None
    to_emails: Optional[List[str]] = None
    cc_emails: Optional[List[str]] = None
    bcc_emails: Optional[List[str]] = None
    date: Optional[datetime] = None
    unread: bool = False
    starred: bool = False
    folders: Optional[List[str]] = None
    has_attachments: bool = False
    classification: Optional[str] = None
    confidence_score: Optional[float] = None
    pitch_id: Optional[int] = None
    campaign_id: Optional[str] = None


class EmailThread(BaseModel):
    """Schema for an email thread"""
    thread_id: str
    subject: Optional[str] = None
    participants: List[str] = []
    message_count: int = 0
    has_attachments: bool = False
    pitch_id: Optional[int] = None
    placement_id: Optional[int] = None
    snippet: Optional[str] = None
    from_email: Optional[str] = None
    from_name: Optional[str] = None
    date: Optional[datetime] = None
    unread: bool = False
    starred: bool = False
    folder: Optional[str] = None
    classification: Optional[str] = Field(
        None,
        description="AI-generated classification: Accepted, Conditional, No Guests, Identity-based rejection, Topic-based rejection, Qualification-based rejection, Pay-to-Play, Others"
    )


class ThreadDetailsResponse(BaseModel):
    """Response schema for thread details"""
    thread: Optional[EmailThread] = None
    messages: List[InboxMessage] = []
    pitch: Optional[Dict[str, Any]] = None


class InboxMessagesResponse(BaseModel):
    """Response schema for paginated inbox messages"""
    messages: List[InboxMessage]
    total: int
    page: int
    size: int
    pages: int


class ThreadsResponse(BaseModel):
    """Response schema for paginated threads"""
    threads: List[EmailThread]
    total: int
    page: int
    size: int
    pages: int


class EmailClassification(BaseModel):
    """Schema for email classification"""
    classification: str
    confidence_score: float
    count: Optional[int] = None
    avg_confidence: Optional[float] = None


class ClassificationSummaryResponse(BaseModel):
    """Response schema for classification summary"""
    period_days: int
    campaign_id: Optional[str] = None
    classifications: List[EmailClassification]
    total: int


class ReviewTask(BaseModel):
    """Schema for review task"""
    task_id: int
    task_type: str
    campaign_id: Optional[str] = None
    status: str = "pending"
    priority: str = "normal"
    data: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class ReviewTasksResponse(BaseModel):
    """Response schema for paginated review tasks"""
    tasks: List[ReviewTask]
    total: int
    page: int
    size: int
    pages: int


class SmartReply(BaseModel):
    """Schema for a smart reply suggestion"""
    type: str  # positive, neutral, decline
    text: str


class SmartRepliesResponse(BaseModel):
    """Response schema for smart replies"""
    thread_id: str
    replies: List[SmartReply]


class NylasStatusResponse(BaseModel):
    """Response schema for Nylas connection status"""
    connected: bool
    grants: List[Dict[str, str]]
    status: str
    error: Optional[str] = None


class NylasConnectResponse(BaseModel):
    """Response schema for Nylas OAuth connection initiation"""
    oauth_url: str
    state: str
    message: str


class NylasCallbackResponse(BaseModel):
    """Response schema for Nylas OAuth callback"""
    status: str
    grant_id: str
    email: str
    provider: str
    redirect_url: str
    message: str


class SendEmailResponse(BaseModel):
    """Response schema for sending an email"""
    status: str
    message_id: str
    thread_id: str
    stored: bool = True


class SyncInboxResponse(BaseModel):
    """Response schema for inbox sync operation"""
    status: str
    messages_synced: int
    grant_id: str


class GenericMessageResponse(BaseModel):
    """Generic response for simple operations"""
    status: str
    message: str
    thread_id: Optional[str] = None
    action: Optional[str] = None
    grant_id: Optional[str] = None
    messages_updated: Optional[int] = None
    starred: Optional[bool] = None