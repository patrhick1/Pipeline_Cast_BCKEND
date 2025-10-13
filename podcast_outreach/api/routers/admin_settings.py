# podcast_outreach/api/routers/admin_settings.py

import logging
from typing import List
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, Field, validator

from podcast_outreach.api.dependencies import get_staff_user
from podcast_outreach.database.queries import admin_global_settings as settings_queries

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/settings",
    tags=["Admin Settings"]
)


class SmartSendGlobalSchedule(BaseModel):
    """Schema for smart send global schedule configuration"""
    days: List[int] = Field(
        ...,
        description="List of weekdays when smart send is active (0=Monday, 6=Sunday)",
        example=[0, 1, 2, 3, 4]
    )
    start_time: str = Field(
        ...,
        description="Start time in HH:MM format (24-hour)",
        example="09:00",
        pattern=r"^([01]\d|2[0-3]):([0-5]\d)$"
    )
    end_time: str = Field(
        ...,
        description="End time in HH:MM format (24-hour)",
        example="17:00",
        pattern=r"^([01]\d|2[0-3]):([0-5]\d)$"
    )
    timezone: str = Field(
        default="UTC",
        description="Timezone for the schedule",
        example="UTC"
    )

    @validator('days')
    def validate_days(cls, v):
        """Validate that days are in range 0-6 and no duplicates"""
        if not v:
            raise ValueError("At least one day must be specified")

        # Check range
        for day in v:
            if not isinstance(day, int) or day < 0 or day > 6:
                raise ValueError("Days must be integers between 0 (Monday) and 6 (Sunday)")

        # Check for duplicates
        if len(v) != len(set(v)):
            raise ValueError("Duplicate days are not allowed")

        return sorted(v)  # Return sorted for consistency

    @validator('end_time')
    def validate_end_after_start(cls, v, values):
        """Validate that end_time is after start_time"""
        if 'start_time' in values:
            start = values['start_time']
            # Simple string comparison works for HH:MM format
            if v <= start:
                raise ValueError("end_time must be after start_time")
        return v


@router.get("/smart-send-global-schedule", response_model=SmartSendGlobalSchedule)
async def get_smart_send_global_schedule(
    user: dict = Depends(get_staff_user)
):
    """
    Get the current global schedule for DFY (paid_premium) smart send campaigns.

    Requires: Admin or staff role
    """

    try:
        schedule = await settings_queries.get_smart_send_global_schedule()
        logger.info(f"Admin {user.get('person_id')} retrieved smart send global schedule")
        return schedule
    except Exception as e:
        logger.error(f"Error retrieving smart send global schedule: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve global schedule"
        )


@router.patch("/smart-send-global-schedule", response_model=SmartSendGlobalSchedule)
async def update_smart_send_global_schedule(
    schedule: SmartSendGlobalSchedule,
    user: dict = Depends(get_staff_user)
):
    """
    Update the global schedule for DFY (paid_premium) smart send campaigns.

    This schedule applies to ALL paid_premium clients and overrides any per-campaign settings.

    Requires: Admin or staff role

    Validation:
    - Days must be 0-6 (Monday-Sunday)
    - No duplicate days
    - At least one day must be specified
    - Times must be in HH:MM format (24-hour)
    - End time must be after start time
    """

    try:
        # Update the schedule in database
        updated_schedule = await settings_queries.update_smart_send_global_schedule(
            days=schedule.days,
            start_time=schedule.start_time,
            end_time=schedule.end_time,
            timezone=schedule.timezone,
            updated_by=user.get("person_id")
        )

        logger.info(
            f"Admin {user.get('person_id')} updated smart send global schedule: "
            f"days={schedule.days}, start={schedule.start_time}, end={schedule.end_time}"
        )

        # Return the updated schedule
        return {
            "days": updated_schedule['setting_value']['days'],
            "start_time": updated_schedule['setting_value']['start_time'],
            "end_time": updated_schedule['setting_value']['end_time'],
            "timezone": updated_schedule['setting_value']['timezone']
        }
    except Exception as e:
        logger.error(f"Error updating smart send global schedule: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update global schedule: {str(e)}"
        )
