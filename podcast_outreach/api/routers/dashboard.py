# podcast_outreach/api/routers/dashboard.py

import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException, status, Query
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

# Import database connection
from podcast_outreach.database.connection import get_db_pool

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
            pitch_states=["sent", "replied", "clicked", "replied_interested", "live", "paid"],
            person_id=person_id_filter
        )

        # Placements Secured
        placements_secured = await placement_queries.count_placements_by_status(
            statuses=["published", "paid", "recorded", "scheduled", "scheduling"],
            person_id=person_id_filter
        )

        # Upcoming Recordings
        upcoming_recordings = await placement_queries.count_placements_by_status(
            statuses=["scheduled"],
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


@router.get("/summary/filtered", summary="Get Filtered Analytics Summary")
async def get_filtered_analytics_summary(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    days: Optional[int] = Query(None, ge=1, le=365, description="Number of days to look back"),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Get analytics summary with campaign-level and time-based filtering.

    Supports filtering by:
    - campaign_id: Filter to specific campaign
    - days: Filter to last N days (e.g., 7, 14, 30)

    For clients: Automatically filters to their campaigns only
    For admins/staff: Can view any campaign

    Returns the same metrics as /analytics/summary but with optional filters applied:
    - active_campaigns: Count of active campaigns (filtered by campaign_id if provided)
    - total_pitches_sent: Pitches sent in specified timeframe
    - placements_secured: Placements created in specified timeframe
    - upcoming_recordings: Scheduled recordings (filtered by campaign and/or timeframe)
    - pending_reviews: Review tasks pending approval (filtered by campaign and/or timeframe)
    """
    try:
        person_id = user.get("person_id")
        user_role = user.get("role")

        # Validate client access
        if user_role == "client" and not person_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client user not properly identified."
            )

        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Validate campaign ownership for clients
            if campaign_id and user_role == "client":
                campaign_check = await conn.fetchrow(
                    "SELECT campaign_id FROM campaigns WHERE campaign_id = $1 AND person_id = $2",
                    campaign_id, person_id
                )
                if not campaign_check:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You don't have access to this campaign."
                    )

            # 1. Active Campaigns Count
            # Active = no end_date OR end_date >= today
            # Filter by campaign_id if provided (no days filter for "active" concept)
            active_campaigns_query = """
                SELECT COUNT(*)
                FROM campaigns
                WHERE (end_date IS NULL OR end_date >= CURRENT_DATE)
            """
            active_params = []

            if user_role == "client":
                active_campaigns_query += f" AND person_id = ${len(active_params) + 1}"
                active_params.append(person_id)

            if campaign_id:
                active_campaigns_query += f" AND campaign_id = ${len(active_params) + 1}"
                active_params.append(campaign_id)

            active_campaigns = await conn.fetchval(active_campaigns_query, *active_params)

            # 2. Total Pitches Sent
            # Count pitches in "sent" states, optionally filtered by campaign and days
            pitches_query = """
                SELECT COUNT(p.*)
                FROM pitches p
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                WHERE p.pitch_state IN ('sent', 'replied', 'clicked', 'replied_interested', 'live', 'paid')
            """
            pitches_params = []

            if user_role == "client":
                pitches_query += f" AND c.person_id = ${len(pitches_params) + 1}"
                pitches_params.append(person_id)

            if campaign_id:
                pitches_query += f" AND p.campaign_id = ${len(pitches_params) + 1}"
                pitches_params.append(campaign_id)

            if days:
                # Filter by send_ts (when pitch was actually sent)
                pitches_query += f" AND p.send_ts >= NOW() - INTERVAL '{days} days'"

            total_pitches_sent = await conn.fetchval(pitches_query, *pitches_params)

            # 3. Placements Secured
            # Count placements in secured statuses, filtered by campaign and days
            placements_query = """
                SELECT COUNT(p.*)
                FROM placements p
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                WHERE p.current_status IN ('published', 'paid', 'recorded', 'scheduled', 'scheduling')
            """
            placements_params = []

            if user_role == "client":
                placements_query += f" AND c.person_id = ${len(placements_params) + 1}"
                placements_params.append(person_id)

            if campaign_id:
                placements_query += f" AND p.campaign_id = ${len(placements_params) + 1}"
                placements_params.append(campaign_id)

            if days:
                # Filter by created_at (when placement was created)
                placements_query += f" AND p.created_at >= NOW() - INTERVAL '{days} days'"

            placements_secured = await conn.fetchval(placements_query, *placements_params)

            # 4. Upcoming Recordings
            # Count scheduled placements with future recording dates
            upcoming_query = """
                SELECT COUNT(p.*)
                FROM placements p
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                WHERE p.current_status = 'scheduled'
                AND p.recording_date >= CURRENT_DATE
            """
            upcoming_params = []

            if user_role == "client":
                upcoming_query += f" AND c.person_id = ${len(upcoming_params) + 1}"
                upcoming_params.append(person_id)

            if campaign_id:
                upcoming_query += f" AND p.campaign_id = ${len(upcoming_params) + 1}"
                upcoming_params.append(campaign_id)

            if days:
                # Filter recordings scheduled within next N days
                upcoming_query += f" AND p.recording_date <= CURRENT_DATE + INTERVAL '{days} days'"

            upcoming_recordings = await conn.fetchval(upcoming_query, *upcoming_params)

            # 5. Pending Reviews
            # Count review tasks in pending state, filtered by campaign and days
            reviews_query = """
                SELECT COUNT(rt.*)
                FROM review_tasks rt
                JOIN campaigns c ON rt.campaign_id = c.campaign_id
                WHERE rt.status = 'pending'
            """
            reviews_params = []

            if user_role == "client":
                reviews_query += f" AND c.person_id = ${len(reviews_params) + 1}"
                reviews_params.append(person_id)

            if campaign_id:
                reviews_query += f" AND rt.campaign_id = ${len(reviews_params) + 1}"
                reviews_params.append(campaign_id)

            if days:
                # Filter by created_at (when review task was created)
                reviews_query += f" AND rt.created_at >= NOW() - INTERVAL '{days} days'"

            pending_reviews = await conn.fetchval(reviews_query, *reviews_params)

            return {
                "active_campaigns": active_campaigns or 0,
                "total_pitches_sent": total_pitches_sent or 0,
                "placements_secured": placements_secured or 0,
                "upcoming_recordings": upcoming_recordings or 0,
                "pending_reviews": pending_reviews or 0
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error fetching filtered analytics summary: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch filtered analytics summary."
        )