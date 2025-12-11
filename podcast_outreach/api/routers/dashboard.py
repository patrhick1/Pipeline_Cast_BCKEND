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
async def get_analytics_summary(
    plan_type: Optional[str] = Query(None, description="Filter by plan type: 'free', 'paid_basic', 'paid_premium'"),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Aggregates key statistics for the analytics summary.
    Filters by user's person_id if the user is a 'client'.
    Admin/staff can optionally filter by plan_type.

    Returns:
    - active_campaigns: Count of active campaigns
    - unique_outreach: Count of unique podcasts contacted (regardless of follow-ups)
    - outreach_with_followups: Count of podcasts that received follow-ups
    - interested_responses: Placements showing interest (interested to paid)
    - confirmed_bookings: Placements with scheduled recordings (scheduled to paid)
    - completed_placements: Placements that have been recorded (recorded to paid)
    - live_episodes: Published podcast episodes (published, paid)
    - upcoming_recordings: Scheduled recordings with future dates
    - pending_reviews: Review tasks awaiting approval
    """
    # Validation
    if plan_type and plan_type not in ['free', 'paid_basic', 'paid_premium']:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid plan_type. Must be 'free', 'paid_basic', or 'paid_premium'.")

    person_id_filter = None
    plan_type_filter = None
    user_role = user.get("role")

    if user_role == "client":
        person_id_filter = user.get("person_id")
        if not person_id_filter:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client user not properly identified.")
        # Clients cannot use plan_type filter
        if plan_type:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clients cannot filter by plan type.")
    else:
        # Admin/staff can use plan_type filter
        plan_type_filter = plan_type

    try:
        # Active Campaigns
        active_campaigns = await campaign_queries.count_active_campaigns(person_id=person_id_filter, plan_type=plan_type_filter)

        # Unique Outreach (counts distinct podcasts contacted, only sent pitches)
        unique_outreach = await pitch_queries.count_unique_media_outreach(person_id=person_id_filter, plan_type=plan_type_filter)

        # Outreach with Follow-ups
        outreach_with_followups = await pitch_queries.count_outreach_with_followups(person_id=person_id_filter, plan_type=plan_type_filter)

        # Placement Funnel Metrics
        interested_responses = await placement_queries.count_interested_responses(person_id=person_id_filter, plan_type=plan_type_filter)
        confirmed_bookings = await placement_queries.count_confirmed_bookings(person_id=person_id_filter, plan_type=plan_type_filter)
        completed_placements = await placement_queries.count_completed_placements(person_id=person_id_filter, plan_type=plan_type_filter)
        live_episodes = await placement_queries.count_live_episodes(person_id=person_id_filter, plan_type=plan_type_filter)

        # Upcoming Recordings (scheduled with future recording date)
        upcoming_recordings = await placement_queries.count_placements_by_status(
            statuses=["scheduled"],
            person_id=person_id_filter
        )

        # Pending Reviews
        pending_reviews = await review_task_queries.count_review_tasks_by_status(
            status="pending",
            person_id=person_id_filter,
            plan_type=plan_type_filter
        )

        return {
            "active_campaigns": active_campaigns,
            "unique_outreach": unique_outreach,
            "outreach_with_followups": outreach_with_followups,
            "interested_responses": interested_responses,
            "confirmed_bookings": confirmed_bookings,
            "completed_placements": completed_placements,
            "live_episodes": live_episodes,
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
    plan_type: Optional[str] = Query(None, description="Filter by plan type: 'free', 'paid_basic', 'paid_premium'"),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Get analytics summary with campaign-level and time-based filtering.

    Supports filtering by:
    - campaign_id: Filter to specific campaign
    - days: Filter to last N days (e.g., 7, 14, 30)
    - plan_type: Filter by subscription plan (admin/staff only)

    For clients: Automatically filters to their campaigns only
    For admins/staff: Can view any campaign and filter by plan_type

    Returns:
    - active_campaigns: Count of active campaigns (filtered by campaign_id if provided)
    - unique_outreach: Count of unique podcasts contacted (regardless of follow-ups)
    - outreach_with_followups: Count of podcasts that received follow-ups
    - interested_responses: Placements showing interest (interested to paid)
    - confirmed_bookings: Placements with scheduled recordings (scheduled to paid)
    - completed_placements: Placements that have been recorded (recorded to paid)
    - live_episodes: Published podcast episodes (published, paid)
    - upcoming_recordings: Scheduled recordings with future dates
    - pending_reviews: Review tasks awaiting approval
    """
    try:
        # Validation
        if plan_type and plan_type not in ['free', 'paid_basic', 'paid_premium']:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid plan_type. Must be 'free', 'paid_basic', or 'paid_premium'.")

        person_id = user.get("person_id")
        user_role = user.get("role")

        # Validate client access
        if user_role == "client" and not person_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client user not properly identified."
            )

        # Clients cannot use plan_type filter
        if user_role == "client" and plan_type:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clients cannot filter by plan type.")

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
            active_campaigns_query = "SELECT COUNT(*) FROM campaigns c"
            active_params = []
            active_conditions = ["(c.end_date IS NULL OR c.end_date >= CURRENT_DATE)"]

            if user_role == "client":
                active_conditions.append(f"c.person_id = ${len(active_params) + 1}")
                active_params.append(person_id)

            if plan_type:
                active_campaigns_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                active_conditions.append(f"cp.plan_type = ${len(active_params) + 1}")
                active_params.append(plan_type)

            if campaign_id:
                active_conditions.append(f"c.campaign_id = ${len(active_params) + 1}")
                active_params.append(campaign_id)

            active_campaigns_query += " WHERE " + " AND ".join(active_conditions)
            active_campaigns = await conn.fetchval(active_campaigns_query, *active_params)

        # 2. Unique Outreach (using new counting function)
        unique_outreach = await pitch_queries.count_unique_media_outreach(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 3. Outreach with Follow-ups
        outreach_with_followups = await pitch_queries.count_outreach_with_followups(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 4. Placement Funnel Metrics
        interested_responses = await placement_queries.count_interested_responses(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        confirmed_bookings = await placement_queries.count_confirmed_bookings(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        completed_placements = await placement_queries.count_completed_placements(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        live_episodes = await placement_queries.count_live_episodes(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 5. Upcoming Recordings
        async with pool.acquire() as conn:
            upcoming_query = "SELECT COUNT(p.*) FROM placements p JOIN campaigns c ON p.campaign_id = c.campaign_id"
            upcoming_params = []
            upcoming_conditions = ["p.current_status = 'scheduled'", "p.recording_date >= CURRENT_DATE"]

            if user_role == "client":
                upcoming_conditions.append(f"c.person_id = ${len(upcoming_params) + 1}")
                upcoming_params.append(person_id)

            if plan_type:
                upcoming_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                upcoming_conditions.append(f"cp.plan_type = ${len(upcoming_params) + 1}")
                upcoming_params.append(plan_type)

            if campaign_id:
                upcoming_conditions.append(f"p.campaign_id = ${len(upcoming_params) + 1}")
                upcoming_params.append(campaign_id)

            if days:
                upcoming_conditions.append(f"p.recording_date <= CURRENT_DATE + INTERVAL '{days} days'")

            upcoming_query += " WHERE " + " AND ".join(upcoming_conditions)
            upcoming_recordings = await conn.fetchval(upcoming_query, *upcoming_params)

            # 6. Pending Reviews
            reviews_query = "SELECT COUNT(rt.*) FROM review_tasks rt JOIN campaigns c ON rt.campaign_id = c.campaign_id"
            reviews_params = []
            reviews_conditions = ["rt.status = 'pending'"]

            if user_role == "client":
                reviews_conditions.append(f"c.person_id = ${len(reviews_params) + 1}")
                reviews_params.append(person_id)

            if plan_type:
                reviews_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                reviews_conditions.append(f"cp.plan_type = ${len(reviews_params) + 1}")
                reviews_params.append(plan_type)

            if campaign_id:
                reviews_conditions.append(f"rt.campaign_id = ${len(reviews_params) + 1}")
                reviews_params.append(campaign_id)

            if days:
                reviews_conditions.append(f"rt.created_at >= NOW() - INTERVAL '{days} days'")

            reviews_query += " WHERE " + " AND ".join(reviews_conditions)
            pending_reviews = await conn.fetchval(reviews_query, *reviews_params)

        return {
            "active_campaigns": active_campaigns or 0,
            "unique_outreach": unique_outreach or 0,
            "outreach_with_followups": outreach_with_followups or 0,
            "interested_responses": interested_responses or 0,
            "confirmed_bookings": confirmed_bookings or 0,
            "completed_placements": completed_placements or 0,
            "live_episodes": live_episodes or 0,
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


@router.get("/detailed/filtered", summary="Get Detailed Analytics with Outcome Metrics")
async def get_detailed_analytics(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    days: Optional[int] = Query(None, ge=1, le=365, description="Number of days to look back"),
    plan_type: Optional[str] = Query(None, description="Filter by plan type: 'free', 'paid_basic', 'paid_premium'"),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Get detailed analytics with outcome-focused metrics.

    Supports filtering by:
    - campaign_id: Filter to specific campaign
    - days: Filter to last N days (e.g., 7, 14, 30)
    - plan_type: Filter by subscription plan (admin/staff only)

    Adds outcome distribution, success timeline, monthly trends, and campaign comparison
    while maintaining backward compatibility with existing summary metrics.

    Returns:
    - All existing summary fields (for backward compatibility)
    - outcome_metrics: Success rates and average time to publish
    - outcome_distribution: Final outcomes grouped into 5 categories
    - success_timeline: Average days between status milestones
    - monthly_trends: Monthly performance over last 6 months
    - campaign_performance: Top 10 campaigns by booking rate (only when no campaign_id filter)
    """
    try:
        # Validation
        if plan_type and plan_type not in ['free', 'paid_basic', 'paid_premium']:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid plan_type. Must be 'free', 'paid_basic', or 'paid_premium'.")

        person_id = user.get("person_id")
        user_role = user.get("role")

        # Validate client access
        if user_role == "client" and not person_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client user not properly identified."
            )

        # Clients cannot use plan_type filter
        if user_role == "client" and plan_type:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clients cannot filter by plan type.")

        pool = await get_db_pool()

        # =============================================================================
        # SECTION 1: EXISTING METRICS (for backward compatibility)
        # =============================================================================

        async with pool.acquire() as conn:
            # 1. Active Campaigns Count
            active_campaigns_query = "SELECT COUNT(*) FROM campaigns c"
            active_params = []
            active_conditions = ["(c.end_date IS NULL OR c.end_date >= CURRENT_DATE)"]

            if user_role == "client":
                active_conditions.append(f"c.person_id = ${len(active_params) + 1}")
                active_params.append(person_id)

            if plan_type:
                active_campaigns_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                active_conditions.append(f"cp.plan_type = ${len(active_params) + 1}")
                active_params.append(plan_type)

            if campaign_id:
                active_conditions.append(f"c.campaign_id = ${len(active_params) + 1}")
                active_params.append(campaign_id)

            active_campaigns_query += " WHERE " + " AND ".join(active_conditions)
            active_campaigns = await conn.fetchval(active_campaigns_query, *active_params)

        # 2. Unique Outreach (using existing function)
        unique_outreach = await pitch_queries.count_unique_media_outreach(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 3. Outreach with Follow-ups
        outreach_with_followups = await pitch_queries.count_outreach_with_followups(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 4. Placement Funnel Metrics (existing)
        interested_responses = await placement_queries.count_interested_responses(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        confirmed_bookings = await placement_queries.count_confirmed_bookings(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        completed_placements = await placement_queries.count_completed_placements(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        live_episodes = await placement_queries.count_live_episodes(
            person_id=person_id if user_role == "client" else None,
            campaign_id=campaign_id,
            days=days,
            plan_type=plan_type if user_role != "client" else None
        )

        # 5. Upcoming Recordings and Pending Reviews (existing logic)
        async with pool.acquire() as conn:
            upcoming_query = "SELECT COUNT(p.*) FROM placements p JOIN campaigns c ON p.campaign_id = c.campaign_id"
            upcoming_params = []
            upcoming_conditions = ["p.current_status = 'scheduled'", "p.recording_date >= CURRENT_DATE"]

            if user_role == "client":
                upcoming_conditions.append(f"c.person_id = ${len(upcoming_params) + 1}")
                upcoming_params.append(person_id)

            if plan_type:
                upcoming_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                upcoming_conditions.append(f"cp.plan_type = ${len(upcoming_params) + 1}")
                upcoming_params.append(plan_type)

            if campaign_id:
                upcoming_conditions.append(f"p.campaign_id = ${len(upcoming_params) + 1}")
                upcoming_params.append(campaign_id)

            if days:
                upcoming_conditions.append(f"p.recording_date <= CURRENT_DATE + INTERVAL '{days} days'")

            upcoming_query += " WHERE " + " AND ".join(upcoming_conditions)
            upcoming_recordings = await conn.fetchval(upcoming_query, *upcoming_params)

            # Pending Reviews
            reviews_query = "SELECT COUNT(rt.*) FROM review_tasks rt JOIN campaigns c ON rt.campaign_id = c.campaign_id"
            reviews_params = []
            reviews_conditions = ["rt.status = 'pending'"]

            if user_role == "client":
                reviews_conditions.append(f"c.person_id = ${len(reviews_params) + 1}")
                reviews_params.append(person_id)

            if plan_type:
                reviews_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                reviews_conditions.append(f"cp.plan_type = ${len(reviews_params) + 1}")
                reviews_params.append(plan_type)

            if campaign_id:
                reviews_conditions.append(f"rt.campaign_id = ${len(reviews_params) + 1}")
                reviews_params.append(campaign_id)

            if days:
                reviews_conditions.append(f"rt.created_at >= NOW() - INTERVAL '{days} days'")

            reviews_query += " WHERE " + " AND ".join(reviews_conditions)
            pending_reviews = await conn.fetchval(reviews_query, *reviews_params)

        # =============================================================================
        # SECTION 2: OUTCOME-FOCUSED METRICS (NEW)
        # =============================================================================

        async with pool.acquire() as conn:
            # Build base conditions for filtering
            base_conditions = []
            base_params = []
            campaigns_joined = True  # campaigns 'c' is already in the query via JOIN

            if user_role == "client":
                base_conditions.append(f"c.person_id = ${len(base_params) + 1}")
                base_params.append(person_id)

            if plan_type:
                # Need to track if we already joined client_profiles
                base_conditions.append(f"cp.plan_type = ${len(base_params) + 1}")
                base_params.append(plan_type)

            if campaign_id:
                base_conditions.append(f"p.campaign_id = ${len(base_params) + 1}")
                base_params.append(campaign_id)

            where_clause = " AND ".join(base_conditions) if base_conditions else "TRUE"

            # A. Outcome Distribution (5 categories)
            # Using status_history to count placements that EVER REACHED each status
            client_profiles_join = " JOIN client_profiles cp ON c.person_id = cp.person_id" if plan_type else ""
            outcome_distribution_query = f"""
                WITH placement_outcomes AS (
                    SELECT DISTINCT
                        p.placement_id,
                        CASE
                            WHEN EXISTS (
                                SELECT 1 FROM status_history sh2
                                WHERE sh2.placement_id = p.placement_id
                                AND sh2.new_status IN ('published', 'paid')
                                {f"AND sh2.changed_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                            ) THEN 'published'
                            WHEN EXISTS (
                                SELECT 1 FROM status_history sh2
                                WHERE sh2.placement_id = p.placement_id
                                AND sh2.new_status IN ('scheduled', 'recorded')
                                {f"AND sh2.changed_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                            ) THEN 'scheduled'
                            WHEN EXISTS (
                                SELECT 1 FROM status_history sh2
                                WHERE sh2.placement_id = p.placement_id
                                AND sh2.new_status IN ('interested', 'follow_up', 'responded', 'form_submitted')
                                {f"AND sh2.changed_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                            ) THEN 'in_discussion'
                            WHEN EXISTS (
                                SELECT 1 FROM status_history sh2
                                WHERE sh2.placement_id = p.placement_id
                                AND sh2.new_status IN ('rejected', 'client_rejected', 'cancelled')
                                {f"AND sh2.changed_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                            ) THEN 'declined'
                            ELSE 'pending'
                        END as outcome
                    FROM placements p
                    JOIN campaigns c ON p.campaign_id = c.campaign_id
                    {client_profiles_join}
                    WHERE {where_clause}
                    {f"AND p.created_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                )
                SELECT
                    outcome,
                    COUNT(*) as count
                FROM placement_outcomes
                GROUP BY outcome
            """

            outcome_dist_result = await conn.fetch(outcome_distribution_query, *base_params)

            # Calculate no_response from pitches table (sent pitches with no placement after 14+ days)
            no_response_query_conditions = ["pt.send_ts IS NOT NULL", "pt.placement_id IS NULL", "pt.send_ts < NOW() - INTERVAL '14 days'"]
            no_response_params = []

            if user_role == "client":
                no_response_query_conditions.append(f"c.person_id = ${len(no_response_params) + 1}")
                no_response_params.append(person_id)

            if plan_type:
                no_response_query_conditions.append(f"cp.plan_type = ${len(no_response_params) + 1}")
                no_response_params.append(plan_type)

            if campaign_id:
                no_response_query_conditions.append(f"pt.campaign_id = ${len(no_response_params) + 1}")
                no_response_params.append(campaign_id)

            if days:
                no_response_query_conditions.append(f"pt.send_ts >= NOW() - INTERVAL '{days} days'")

            no_response_where = " AND ".join(no_response_query_conditions)

            no_response_query_join = " JOIN client_profiles cp ON c.person_id = cp.person_id" if plan_type else ""
            no_response_query = f"""
                SELECT COUNT(DISTINCT pt.pitch_id)
                FROM pitches pt
                JOIN campaigns c ON pt.campaign_id = c.campaign_id
                {no_response_query_join}
                WHERE {no_response_where}
            """

            no_response_count = await conn.fetchval(no_response_query, *no_response_params) or 0

            # Build outcome distribution response
            outcome_labels = {
                'published': ('Published/Live', ['published', 'paid']),
                'scheduled': ('Scheduled/In Progress', ['scheduled', 'recorded']),
                'in_discussion': ('In Discussion', ['interested', 'follow_up', 'responded', 'form_submitted']),
                'declined': ('Declined/Rejected', ['rejected', 'client_rejected', 'cancelled']),
                'no_response': ('No Response', [])
            }

            outcome_distribution = []
            outcome_counts = {row['outcome']: row['count'] for row in outcome_dist_result}

            # Add no_response count (from pitches without placements)
            outcome_counts['no_response'] = no_response_count

            # Calculate total across all outcomes (placements + no_response pitches)
            total_with_no_response = sum(outcome_counts.values())

            for outcome, (label, statuses) in outcome_labels.items():
                count = outcome_counts.get(outcome, 0)
                outcome_distribution.append({
                    "outcome": outcome,
                    "label": label,
                    "count": count,
                    "percentage": round((count / total_with_no_response * 100) if total_with_no_response > 0 else 0, 2),
                    "statuses": statuses
                })

            # B. Success Timeline (avg days between milestones)
            # Only for placements that reached published/paid
            success_timeline_query = f"""
                WITH published_placements AS (
                    SELECT DISTINCT p.placement_id
                    FROM placements p
                    JOIN campaigns c ON p.campaign_id = c.campaign_id
                    {client_profiles_join}
                    JOIN status_history sh ON p.placement_id = sh.placement_id
                    WHERE {where_clause}
                    AND sh.new_status IN ('published', 'paid')
                    {f"AND sh.changed_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                ),
                milestone_times AS (
                    SELECT
                        sh.placement_id,
                        MIN(CASE WHEN sh.new_status IN ('responded', 'interested', 'form_submitted') THEN sh.changed_at END) as initial_time,
                        MIN(CASE WHEN sh.new_status = 'interested' THEN sh.changed_at END) as confirmed_time,
                        MIN(CASE WHEN sh.new_status = 'scheduled' THEN sh.changed_at END) as scheduled_time,
                        MIN(CASE WHEN sh.new_status = 'recorded' THEN sh.changed_at END) as recorded_time,
                        MIN(CASE WHEN sh.new_status IN ('published', 'paid') THEN sh.changed_at END) as published_time
                    FROM status_history sh
                    WHERE sh.placement_id IN (SELECT placement_id FROM published_placements)
                    GROUP BY sh.placement_id
                )
                SELECT
                    AVG(EXTRACT(EPOCH FROM (confirmed_time - initial_time))/86400)::NUMERIC(10,2) as avg_days_to_confirmed,
                    AVG(EXTRACT(EPOCH FROM (scheduled_time - confirmed_time))/86400)::NUMERIC(10,2) as avg_days_confirmed_to_scheduled,
                    AVG(EXTRACT(EPOCH FROM (recorded_time - scheduled_time))/86400)::NUMERIC(10,2) as avg_days_scheduled_to_recorded,
                    AVG(EXTRACT(EPOCH FROM (published_time - recorded_time))/86400)::NUMERIC(10,2) as avg_days_recorded_to_published,
                    AVG(EXTRACT(EPOCH FROM (published_time - initial_time))/86400)::NUMERIC(10,2) as total_avg_days
                FROM milestone_times
                WHERE initial_time IS NOT NULL AND published_time IS NOT NULL
            """

            timeline_result = await conn.fetchrow(success_timeline_query, *base_params)

            success_timeline = {
                "avg_days_to_confirmed": float(timeline_result['avg_days_to_confirmed']) if timeline_result and timeline_result['avg_days_to_confirmed'] else 0,
                "avg_days_confirmed_to_scheduled": float(timeline_result['avg_days_confirmed_to_scheduled']) if timeline_result and timeline_result['avg_days_confirmed_to_scheduled'] else 0,
                "avg_days_scheduled_to_recorded": float(timeline_result['avg_days_scheduled_to_recorded']) if timeline_result and timeline_result['avg_days_scheduled_to_recorded'] else 0,
                "avg_days_recorded_to_published": float(timeline_result['avg_days_recorded_to_published']) if timeline_result and timeline_result['avg_days_recorded_to_published'] else 0,
                "total_avg_days": float(timeline_result['total_avg_days']) if timeline_result and timeline_result['total_avg_days'] else 0
            }

            # C. Monthly Trends (last 6 months)
            monthly_trends_query = f"""
                WITH monthly_data AS (
                    SELECT
                        DATE_TRUNC('month', p.created_at) as month,
                        COUNT(DISTINCT CASE WHEN pt.send_ts IS NOT NULL THEN pg.match_id END) as total_outreach,
                        COUNT(DISTINCT CASE WHEN sh.new_status IN ('scheduled', 'recorded', 'published', 'paid') THEN sh.placement_id END) as total_bookings,
                        COUNT(DISTINCT CASE WHEN sh.new_status IN ('published', 'paid') THEN sh.placement_id END) as total_published
                    FROM placements p
                    JOIN campaigns c ON p.campaign_id = c.campaign_id
                    {client_profiles_join}
                    LEFT JOIN status_history sh ON p.placement_id = sh.placement_id
                    LEFT JOIN pitches pt ON p.placement_id = pt.placement_id
                    LEFT JOIN pitch_generations pg ON pt.pitch_gen_id = pg.pitch_gen_id
                    WHERE {where_clause}
                    AND p.created_at >= NOW() - INTERVAL '6 months'
                    GROUP BY DATE_TRUNC('month', p.created_at)
                )
                SELECT
                    month,
                    total_outreach,
                    total_bookings,
                    total_published,
                    CASE WHEN total_outreach > 0 THEN (total_bookings::FLOAT / total_outreach * 100) ELSE 0 END as booking_rate,
                    CASE WHEN total_outreach > 0 THEN (total_published::FLOAT / total_outreach * 100) ELSE 0 END as publish_rate
                FROM monthly_data
                ORDER BY month DESC
                LIMIT 6
            """

            monthly_result = await conn.fetch(monthly_trends_query, *base_params)

            monthly_trends = [
                {
                    "month": row['month'].strftime('%Y-%m'),
                    "month_label": row['month'].strftime('%b %Y'),
                    "total_outreach": row['total_outreach'] or 0,
                    "total_bookings": row['total_bookings'] or 0,
                    "total_published": row['total_published'] or 0,
                    "booking_rate": round(float(row['booking_rate']), 2),
                    "publish_rate": round(float(row['publish_rate']), 2)
                }
                for row in monthly_result
            ]

            # D. Campaign Performance Comparison (only when campaign_id is NOT provided)
            campaign_performance = []

            if not campaign_id:
                # Build WHERE conditions for campaign performance query
                campaign_perf_conditions = []
                campaign_perf_params = []

                if user_role == "client":
                    campaign_perf_conditions.append(f"c.person_id = ${len(campaign_perf_params) + 1}")
                    campaign_perf_params.append(person_id)

                if plan_type:
                    campaign_perf_conditions.append(f"cp.plan_type = ${len(campaign_perf_params) + 1}")
                    campaign_perf_params.append(plan_type)

                campaign_perf_where = " AND ".join(campaign_perf_conditions) if campaign_perf_conditions else "TRUE"
                campaign_perf_cp_join = " JOIN client_profiles cp ON c.person_id = cp.person_id" if plan_type else ""

                campaign_perf_query = f"""
                    WITH campaign_stats AS (
                        SELECT
                            c.campaign_id,
                            c.campaign_name,
                            COUNT(DISTINCT CASE WHEN pt.send_ts IS NOT NULL THEN pg.match_id END) as total_outreach,
                            COUNT(DISTINCT CASE WHEN sh.new_status IN ('scheduled', 'recorded', 'published', 'paid') THEN sh.placement_id END) as bookings,
                            COUNT(DISTINCT CASE WHEN sh.new_status IN ('published', 'paid') THEN sh.placement_id END) as published
                        FROM campaigns c
                        {campaign_perf_cp_join}
                        LEFT JOIN placements p ON c.campaign_id = p.campaign_id
                        LEFT JOIN status_history sh ON p.placement_id = sh.placement_id
                        LEFT JOIN pitches pt ON p.placement_id = pt.placement_id
                        LEFT JOIN pitch_generations pg ON pt.pitch_gen_id = pg.pitch_gen_id
                        WHERE {campaign_perf_where}
                        {f"AND p.created_at >= NOW() - INTERVAL '{days} days'" if days else ""}
                        GROUP BY c.campaign_id, c.campaign_name
                        HAVING COUNT(DISTINCT CASE WHEN pt.send_ts IS NOT NULL THEN pg.match_id END) > 0
                    )
                    SELECT
                        campaign_id,
                        campaign_name,
                        total_outreach,
                        bookings,
                        published,
                        CASE WHEN total_outreach > 0 THEN (bookings::FLOAT / total_outreach * 100) ELSE 0 END as booking_rate,
                        CASE WHEN total_outreach > 0 THEN (published::FLOAT / total_outreach * 100) ELSE 0 END as publish_rate
                    FROM campaign_stats
                    ORDER BY booking_rate DESC
                    LIMIT 10
                """

                campaign_perf_result = await conn.fetch(campaign_perf_query, *campaign_perf_params)

                campaign_performance = [
                    {
                        "campaign_id": str(row['campaign_id']),
                        "campaign_name": row['campaign_name'],
                        "total_outreach": row['total_outreach'] or 0,
                        "bookings": row['bookings'] or 0,
                        "published": row['published'] or 0,
                        "booking_rate": round(float(row['booking_rate']), 2),
                        "publish_rate": round(float(row['publish_rate']), 2)
                    }
                    for row in campaign_perf_result
                ]

        # Calculate outcome metrics
        booking_success_rate = round((confirmed_bookings / unique_outreach * 100) if unique_outreach > 0 else 0, 2)
        publish_success_rate = round((live_episodes / unique_outreach * 100) if unique_outreach > 0 else 0, 2)

        # Build response with all metrics
        return {
            # Existing fields (backward compatible)
            "active_campaigns": active_campaigns or 0,
            "unique_outreach": unique_outreach or 0,
            "outreach_with_followups": outreach_with_followups or 0,
            "interested_responses": interested_responses or 0,
            "confirmed_bookings": confirmed_bookings or 0,
            "completed_placements": completed_placements or 0,
            "live_episodes": live_episodes or 0,
            "upcoming_recordings": upcoming_recordings or 0,
            "pending_reviews": pending_reviews or 0,

            # NEW: Outcome-focused metrics
            "outcome_metrics": {
                "total_outreach": unique_outreach or 0,
                "booking_success_rate": booking_success_rate,
                "publish_success_rate": publish_success_rate,
                "avg_days_to_publish": success_timeline["total_avg_days"]
            },
            "outcome_distribution": outcome_distribution,
            "success_timeline": success_timeline,
            "monthly_trends": monthly_trends,
            "campaign_performance": campaign_performance
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error fetching detailed analytics: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not fetch detailed analytics: {str(e)}"
        )