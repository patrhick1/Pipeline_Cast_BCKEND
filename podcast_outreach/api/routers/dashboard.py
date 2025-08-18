# podcast_outreach/api/routers/dashboard.py

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from typing import List, Dict, Any, Optional

# Import schemas
from ..schemas.dashboard_schemas import DashboardStatsOverview, RecentPlacementItem, RecommendedPodcastItem

# Import modular queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import placements as placement_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.queries import people as people_queries # For client name

# Import dependencies for authentication
from ..dependencies import get_current_user # Clients and internal team can see their dashboard

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analytics", tags=["Analytics"])

@router.get("/summary", summary="Get Analytics Summary")
async def get_analytics_summary(user: Dict[str, Any] = Depends(get_current_user)):
    """
    Aggregates key statistics for the analytics summary.
    Filters by user's person_id if the user is a 'client'.
    """
    person_id_filter = None
    if user.get("role") == "client":
        person_id_filter = user.get("person_id")
        if not person_id_filter:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client user not properly identified.")

    try:
        # Active Campaigns
        active_campaigns = await campaign_queries.count_active_campaigns(person_id=person_id_filter)

        # Total Pitches Sent
        total_pitches_sent = await pitch_queries.count_pitches_by_state(
            pitch_states=["sent", "opened", "replied", "clicked", "replied_interested", "live", "paid"],
            person_id=person_id_filter
        )

        # Placements Secured
        placements_secured = await placement_queries.count_placements_by_status(
            statuses=["live", "paid", "recorded", "recording_booked", "scheduled"],
            person_id=person_id_filter
        )

        # Upcoming Recordings
        upcoming_recordings = await placement_queries.count_placements_by_status(
            statuses=["recording_booked", "scheduled"],
            person_id=person_id_filter
        )

        # Pending Reviews
        pending_reviews = await review_task_queries.count_review_tasks_by_status(
            status="pending",
            person_id=person_id_filter
        )

        return {
            "active_campaigns": active_campaigns,
            "total_pitches_sent": total_pitches_sent,
            "placements_secured": placements_secured,
            "upcoming_recordings": upcoming_recordings,
            "pending_reviews": pending_reviews
        }
    except Exception as e:
        logger.exception(f"Error fetching analytics summary for user {user.get('person_id')}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not fetch analytics summary.")