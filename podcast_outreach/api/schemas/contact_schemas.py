"""
Pydantic schemas for contact form submissions
"""

from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional, Dict, Any
from datetime import datetime


class ContactSubmission(BaseModel):
    """Schema for incoming contact form submissions"""
    name: str = Field(
        ...,
        min_length=2,
        max_length=255,
        description="Full name of the person submitting the form"
    )
    email: EmailStr = Field(
        ...,
        description="Email address for follow-up"
    )
    category: str = Field(
        ...,
        description="Category of inquiry: General Inquiry, Technical Support, Billing, Partnership, Other"
    )
    subject: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="Brief subject line for the inquiry"
    )
    message: str = Field(
        ...,
        min_length=10,
        description="Detailed message from the user"
    )
    metadata: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="Optional metadata like IP address, referrer, etc."
    )

    @field_validator('category')
    @classmethod
    def validate_category(cls, v: str) -> str:
        """Validate category is one of the allowed values"""
        allowed_categories = [
            "General Inquiry",
            "Technical Support",
            "Billing",
            "Partnership",
            "Feature Request",
            "Bug Report",
            "Other"
        ]
        if v not in allowed_categories:
            # If not in list, default to "Other"
            return "Other"
        return v

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        """Validate and clean name"""
        return v.strip()

    @field_validator('subject')
    @classmethod
    def validate_subject(cls, v: str) -> str:
        """Validate and clean subject"""
        return v.strip()

    @field_validator('message')
    @classmethod
    def validate_message(cls, v: str) -> str:
        """Validate and clean message"""
        return v.strip()


class ContactResponse(BaseModel):
    """Schema for contact form submission response"""
    message: str = Field(
        ...,
        description="Success or error message"
    )
    submission_id: Optional[int] = Field(
        None,
        description="ID of the created submission"
    )


class ContactSubmissionDetail(BaseModel):
    """Schema for detailed contact submission (admin view)"""
    id: int
    name: str
    email: str
    category: str
    subject: str
    message: str
    created_at: datetime
    status: str
    metadata: Dict[str, Any]
    updated_at: datetime

    class Config:
        from_attributes = True


class ContactSubmissionList(BaseModel):
    """Schema for paginated list of contact submissions"""
    submissions: list[ContactSubmissionDetail]
    total: int
    offset: int
    limit: int


class UpdateContactStatus(BaseModel):
    """Schema for updating contact submission status"""
    status: str = Field(
        ...,
        description="New status: new, in_progress, resolved, closed"
    )

    @field_validator('status')
    @classmethod
    def validate_status(cls, v: str) -> str:
        """Validate status is one of the allowed values"""
        allowed_statuses = ["new", "in_progress", "resolved", "closed"]
        if v not in allowed_statuses:
            raise ValueError(f"Status must be one of: {', '.join(allowed_statuses)}")
        return v
