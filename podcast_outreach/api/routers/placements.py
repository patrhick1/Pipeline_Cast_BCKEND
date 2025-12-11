# podcast_outreach/api/routers/placements.py
import uuid
from fastapi import APIRouter, HTTPException, Depends, status, Query
from typing import List, Optional, Dict, Any
import logging

# Import schemas
from ..schemas.placement_schemas import PlacementCreate, PlacementUpdate, PlacementInDB, PaginatedPlacementList, PlacementWithDetails
from ..schemas.campaign_schemas import CampaignInDB # For campaign details if needed

# Import modular queries
from podcast_outreach.database.queries import placements as placement_queries
from podcast_outreach.database.queries import campaigns as campaign_queries # For validation/auth
from podcast_outreach.database.queries import media as media_queries # For validation
from podcast_outreach.database.queries import people as people_queries # For client name
from podcast_outreach.services.placements import placement_service

# Import dependencies for authentication
from ..dependencies import get_current_user, get_admin_user, get_staff_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/placements", tags=["Placements"])

async def _enrich_placement_details(placement_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to fetch and add related campaign, client, and media names."""
    if placement_dict.get("campaign_id"):
        campaign = await campaign_queries.get_campaign_by_id(placement_dict["campaign_id"])
        if campaign:
            placement_dict["campaign_name"] = campaign.get("campaign_name")
            if campaign.get("person_id"):
                person = await people_queries.get_person_by_id_from_db(campaign["person_id"])
                if person:
                    placement_dict["client_name"] = person.get("full_name")
    if placement_dict.get("media_id"):
        media = await media_queries.get_media_by_id_from_db(placement_dict["media_id"])
        if media:
            placement_dict["media_name"] = media.get("name")
            placement_dict["media_website"] = media.get("website")
    return placement_dict


@router.post("/", response_model=PlacementInDB, status_code=status.HTTP_201_CREATED, summary="Create New Placement")
async def create_placement_api(placement_data: PlacementCreate, user: dict = Depends(get_staff_user)): # Staff/Admin can create
    """
    Creates a new placement record.
    """
    # Validate foreign keys exist
    campaign_exists = await campaign_queries.get_campaign_by_id(placement_data.campaign_id)
    if not campaign_exists:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Campaign {placement_data.campaign_id} does not exist.")
    media_exists = await media_queries.get_media_by_id_from_db(placement_data.media_id)
    if not media_exists:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Media {placement_data.media_id} does not exist.")

    placement_dict = placement_data.model_dump()
    try:
        created_db_placement = await placement_service.create_placement(placement_dict)
        if not created_db_placement:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create placement in database.")
        
        enriched_placement = await _enrich_placement_details(dict(created_db_placement))
        return PlacementInDB(**enriched_placement)
    except Exception as e:
        logger.exception(f"Error in create_placement_api: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/metrics", summary="Get Placement Metrics")
async def get_placement_metrics(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    days: int = Query(30, ge=1, le=365, description="Number of days to look back"),
    user: dict = Depends(get_current_user)
):
    """
    Get placement performance metrics for the current user.
    Returns statistics on placement statuses, conversion rates, upcoming placements, etc.
    Can be filtered by campaign and time period.
    """
    from datetime import date, timedelta
    from podcast_outreach.database.connection import get_db_pool

    try:
        person_id = user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        pool = await get_db_pool()

        # Build the base query with user filtering
        base_conditions = ["c.person_id = $1"]
        params = [person_id]

        # Add campaign filter if provided
        if campaign_id:
            base_conditions.append(f"pl.campaign_id = ${len(params) + 1}")
            params.append(campaign_id)

        # Add date filter
        if days:
            base_conditions.append(f"pl.created_at >= NOW() - INTERVAL '{days} days'")

        where_clause = " AND ".join(base_conditions)

        async with pool.acquire() as conn:
            # Get overall placement metrics
            metrics_query = f"""
            SELECT
                COUNT(*) as total_placements,
                COUNT(CASE WHEN pl.current_status IN ('scheduling', 'scheduled') THEN 1 END) as scheduled,
                COUNT(CASE WHEN pl.current_status = 'recorded' THEN 1 END) as recorded,
                COUNT(CASE WHEN pl.current_status = 'published' THEN 1 END) as published,
                COUNT(CASE WHEN pl.current_status = 'paid' THEN 1 END) as paid,
                COUNT(CASE WHEN pl.current_status IN ('cancelled', 'rejected') THEN 1 END) as cancelled
            FROM placements pl
            JOIN campaigns c ON pl.campaign_id = c.campaign_id
            WHERE {where_clause}
            """

            metrics = await conn.fetchrow(metrics_query, *params)

            # Get upcoming placements
            upcoming_query = f"""
            SELECT
                pl.placement_id as id,
                m.name as podcast_name,
                pl.recording_date as date,
                pl.current_status as status,
                pl.notes,
                pl.episode_link as recording_link
            FROM placements pl
            JOIN campaigns c ON pl.campaign_id = c.campaign_id
            LEFT JOIN media m ON pl.media_id = m.media_id
            WHERE {where_clause}
            AND (pl.recording_date >= CURRENT_DATE OR pl.go_live_date >= CURRENT_DATE)
            ORDER BY COALESCE(pl.recording_date, pl.go_live_date) ASC
            LIMIT 10
            """

            upcoming = await conn.fetch(upcoming_query, *params)

            # Calculate pitch to placement conversion rate
            pitch_count_query = f"""
            SELECT COUNT(DISTINCT p.pitch_id) as total_pitches
            FROM pitches p
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            WHERE c.person_id = $1
            AND p.pitch_state IN ('sent', 'replied', 'clicked', 'replied_interested', 'live', 'paid')
            """
            pitch_count_params = [person_id]
            if campaign_id:
                pitch_count_query += " AND p.campaign_id = $2"
                pitch_count_params.append(campaign_id)
            if days:
                pitch_count_query += f" AND p.created_at >= NOW() - INTERVAL '{days} days'"

            pitch_result = await conn.fetchrow(pitch_count_query, *pitch_count_params)
            total_pitches = pitch_result['total_pitches'] if pitch_result else 0

        # Calculate rates and prepare response
        total_placements = metrics['total_placements'] or 0
        completed = (metrics['published'] or 0) + (metrics['paid'] or 0) + (metrics['recorded'] or 0)
        scheduled = metrics['scheduled'] or 0
        cancelled = metrics['cancelled'] or 0

        return {
            "total_placements": total_placements,
            "placement_rate": round((total_placements / total_pitches * 100) if total_pitches > 0 else 0, 2),
            "by_status": {
              "scheduled": scheduled,
              "completed": completed,
              "cancelled": cancelled
            },
            "upcoming_placements": [dict(row) for row in upcoming]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching placement metrics: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch placement metrics: {str(e)}"
        )

@router.get("/monthly-chart", summary="Get Monthly Placements Chart Data")
async def get_monthly_placements_chart_data(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    days: Optional[int] = Query(None, ge=1, le=365, description="Number of days to look back"),
    user: dict = Depends(get_current_user)
):
    """
    Provides data for the monthly placements chart.
    Can be filtered by campaign and time period.
    """
    from podcast_outreach.database.connection import get_db_pool

    try:
        person_id = user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        pool = await get_db_pool()

        # Build the base query with user filtering
        base_conditions = ["c.person_id = $1"]
        params = [person_id]

        # Add campaign filter if provided
        if campaign_id:
            base_conditions.append(f"pl.campaign_id = ${len(params) + 1}")
            params.append(campaign_id)

        # Add date filter if provided
        if days:
            base_conditions.append(f"pl.created_at >= NOW() - INTERVAL '{days} days'")

        where_clause = " AND ".join(base_conditions)

        async with pool.acquire() as conn:
            # Get monthly placement data
            query = f"""
            SELECT
                to_char(pl.created_at, 'YYYY-MM') as month,
                COUNT(pl.placement_id) as placements
            FROM placements pl
            JOIN campaigns c ON pl.campaign_id = c.campaign_id
            WHERE {where_clause}
            GROUP BY to_char(pl.created_at, 'YYYY-MM')
            ORDER BY to_char(pl.created_at, 'YYYY-MM')
            """

            monthly_data = await conn.fetch(query, *params)

        return [dict(row) for row in monthly_data]

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching monthly placements chart data: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch monthly placements chart data: {str(e)}"
        )

#my-placement
@router.get("/my-placements", response_model=PaginatedPlacementList, summary="Get My Placements")
async def get_my_placements(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user)
):
    """
    Get placements for the current user's campaigns.
    This endpoint is optimized for clients to see all their placements.
    """
    user_person_id = user.get("person_id")
    if not user_person_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User person_id not found")
    
    # If a specific campaign is requested, verify ownership
    if campaign_id:
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign or (user.get("role") == "client" and campaign.get("person_id") != user_person_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this campaign's placements"
            )
    
    try:
        # Get placements for this person's campaigns
        placements, total = await placement_queries.get_placements_for_person_paginated(
            person_id=user_person_id,
            campaign_id=campaign_id,
            status=status,
            page=page,
            size=size
        )
        
        # Enrich placement details
        enriched_placements = []
        for placement in placements:
            enriched = await _enrich_placement_details(dict(placement))
            enriched_placements.append(PlacementInDB(**enriched))
        
        return PaginatedPlacementList(
            items=enriched_placements,
            total=total,
            page=page,
            size=size
        )
    except Exception as e:
        logger.exception(f"Error in get_my_placements: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/", response_model=PaginatedPlacementList, summary="List Placements")
async def list_placements_api(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by campaign ID"),
    person_id: Optional[int] = Query(None, description="Filter by client's person ID (for client view)"),
    status: Optional[str] = Query(None, description="Filter by placement status"),
    search: Optional[str] = Query(None, description="Search by podcast name, client name, or campaign name"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user)
):
    """
    Lists placement records with pagination and optional filtering.
    - If `person_id` is provided, it filters placements for campaigns belonging to that person (client view).
    - If `campaign_id` is provided, it filters for that specific campaign.
    - Admins/Staff can see all if no filters are applied or can use campaign_id.
    """
    placements_from_db: List[Dict[str, Any]] = []
    total_count = 0

    if user.get("role") == "client":
        # Clients can only see their own placements.
        # Override person_id with the authenticated client's person_id.
        client_person_id = user.get("person_id")
        if not client_person_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client ID not found in session.")

        # If a campaign_id is also provided by client, ensure it belongs to them
        if campaign_id:
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign or campaign.get("person_id") != client_person_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this campaign's placements.")
            # Fetch for specific campaign of the client
            placements_from_db, total_count = await placement_queries.get_placements_paginated(
                campaign_id=campaign_id, status=status, search=search, page=page, size=size
            )
        else:
            # Fetch all placements for all campaigns of this client
            placements_from_db, total_count = await placement_queries.get_placements_for_person_paginated(
                person_id=client_person_id, status=status, search=search, page=page, size=size
            )
    elif user.get("role") in ["admin", "staff"]:
        # Admin/Staff can filter by campaign_id or person_id, or get all
        if person_id: # Admin wants to see placements for a specific client
             placements_from_db, total_count = await placement_queries.get_placements_for_person_paginated(
                person_id=person_id, campaign_id=campaign_id, status=status, search=search, page=page, size=size
            )
        else: # Admin wants to see for a specific campaign or all campaigns
            placements_from_db, total_count = await placement_queries.get_placements_paginated(
                campaign_id=campaign_id, status=status, search=search, page=page, size=size
            )
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    enriched_items = []
    for placement_dict in placements_from_db:
        enriched_items.append(PlacementInDB(**await _enrich_placement_details(dict(placement_dict))))
        
    return PaginatedPlacementList(items=enriched_items, total=total_count, page=page, size=size)


@router.get("/{placement_id}", response_model=PlacementInDB, summary="Get Specific Placement")
async def get_placement_api(placement_id: int, user: dict = Depends(get_current_user)):
    """
    Retrieves a specific placement record by ID.
    Clients can only access placements belonging to their campaigns.
    """
    try:
        placement_from_db = await placement_queries.get_placement_by_id(placement_id)
        if not placement_from_db:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Placement with ID {placement_id} not found.")

        if user.get("role") == "client":
            campaign = await campaign_queries.get_campaign_by_id(placement_from_db['campaign_id'])
            if not campaign or campaign.get("person_id") != user.get("person_id"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this placement.")
        
        enriched_placement = await _enrich_placement_details(dict(placement_from_db))
        return PlacementInDB(**enriched_placement)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in get_placement_api for ID {placement_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.put("/{placement_id}", response_model=PlacementInDB, summary="Update Placement")
async def update_placement_api(placement_id: int, placement_update_data: PlacementUpdate, user: dict = Depends(get_current_user)): # Now allows authenticated users (including clients)
    """
    Updates an existing placement record.
    Clients can only update their own campaign placements.
    Staff/Admin can update any placement.
    """
    # First, fetch the placement to check ownership
    current_placement = await placement_queries.get_placement_by_id(placement_id)
    if not current_placement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Placement with ID {placement_id} not found.")
    
    # Check permissions
    user_role = user.get("role", "client")
    user_person_id = user.get("person_id")
    
    if user_role == "client":
        # For clients, verify they own the campaign associated with this placement
        campaign = await campaign_queries.get_campaign_by_id(current_placement["campaign_id"])
        if not campaign or campaign.get("person_id") != user_person_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to update this placement. You can only update placements for your own campaigns."
            )
    # Staff and admin users can update any placement (no additional check needed)
    
    update_data = placement_update_data.model_dump(exclude_unset=True)
    if not update_data:
        # Fetch and return current if no update data provided
        enriched_current = await _enrich_placement_details(dict(current_placement))
        return PlacementInDB(**enriched_current)

    # Convert empty strings to None for optional text fields
    text_fields = ['outreach_topic', 'episode_link', 'notes']
    for field in text_fields:
        if field in update_data and update_data[field] == '':
            update_data[field] = None

    try:
        # Check if status is being updated to create history
        status_changed = "current_status" in update_data and update_data["current_status"] != current_placement.get("current_status")

        # Extract person_id from authenticated user for audit trail
        user_person_id = user.get('person_id')

        # Update all fields (including status if provided)
        updated_db_placement = await placement_queries.update_placement_in_db(placement_id, update_data, updated_by=user_person_id)

        # If status changed, create status history
        if status_changed:
            await placement_service.create_status_history(
                placement_id=placement_id,
                old_status=current_placement.get("current_status"),
                new_status=update_data["current_status"],
                person_id=user.get("person_id")
            )

            # PERFORMANCE PACKAGE HOOK: Check if placement reached 'scheduled' status
            if update_data["current_status"] == 'scheduled':
                try:
                    from podcast_outreach.database.queries.performance_packages import (
                        check_and_increment_package_placement
                    )
                    from podcast_outreach.database.connection import get_db_pool

                    pool = await get_db_pool()
                    async with pool.acquire() as conn:
                        await check_and_increment_package_placement(
                            conn=conn,
                            placement_id=placement_id,
                            new_status=update_data["current_status"],
                            old_status=current_placement.get("current_status")
                        )
                except Exception as e:
                    # Log but don't block placement update
                    logger.error(f"Error in performance package hook for placement {placement_id}: {e}")

        if not updated_db_placement:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Placement with ID {placement_id} not found or update failed.")

        enriched_placement = await _enrich_placement_details(dict(updated_db_placement))
        return PlacementInDB(**enriched_placement)
    except Exception as e:
        logger.exception(f"Error in update_placement_api for ID {placement_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.patch("/{placement_id}", response_model=PlacementInDB, summary="Partially Update Placement")
async def patch_placement_api(placement_id: int, placement_update_data: PlacementUpdate, user: dict = Depends(get_current_user)):
    """
    Partially updates a placement record (same as PUT but more explicit about partial updates).
    Clients can only update their own campaign placements.
    Staff/Admin can update any placement.
    
    Clients can update:
    - current_status (to track booking progress)
    - meeting_date (pre-interview date and time with timezone)
    - call_date (separate call date and time if needed)
    - recording_date (actual podcast recording date and time)
    - go_live_date (when episode will be published - date and time)
    - follow_up_date (scheduled follow-up date and time for check-ins)
    - episode_link (once published)
    - notes (any additional notes)
    - outreach_topic (topic being discussed)
    """
    # Use the same logic as PUT endpoint
    return await update_placement_api(placement_id, placement_update_data, user)

@router.get("/analytics/status-history", summary="Get Placement Status History Analytics")
async def get_placement_status_analytics(
    campaign_id: Optional[uuid.UUID] = Query(None, description="Filter by specific campaign"),
    period: str = Query("week", enum=["day", "week", "month", "quarter", "year"], description="Time period for grouping"),
    days: Optional[int] = Query(None, ge=1, le=365, description="Number of days to look back (alternative to start_date/end_date)"),
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    user: dict = Depends(get_current_user)
):
    """
    Get placement status history analytics for campaigns.

    Time filtering options (in order of precedence):
    1. If `days` is provided, it will be used (e.g., days=7 for last 7 days)
    2. If `start_date` and/or `end_date` are provided, they will be used
    3. Default: Last 90 days

    Returns:
    - Status distribution over time periods
    - Transition patterns (how placements move between statuses)
    - Average time in each status
    - Current status summary
    """
    from datetime import datetime, date, timedelta
    from podcast_outreach.database.connection import get_db_pool

    try:
        person_id = user.get("person_id")
        if not person_id:
            raise HTTPException(status_code=400, detail="User not properly authenticated")

        pool = await get_db_pool()

        # Calculate date range with precedence: days > start_date/end_date > default
        if days:
            # Use days parameter to calculate date range
            end_dt = date.today()
            start_dt = end_dt - timedelta(days=days)
        else:
            # Fall back to start_date/end_date or defaults
            if end_date:
                end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
            else:
                end_dt = date.today()

            if start_date:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
            else:
                # Default to last 3 months
                start_dt = end_dt - timedelta(days=90)
        
        # Map period to PostgreSQL date_trunc parameter
        period_map = {
            "day": "day",
            "week": "week", 
            "month": "month",
            "quarter": "quarter",
            "year": "year"
        }
        pg_period = period_map[period]
        
        async with pool.acquire() as conn:
            # Build base conditions
            # For admin/staff: allow viewing any campaign's analytics
            # For clients: restrict to their own campaigns only
            base_conditions = []
            params = []

            user_role = user.get("role", "client")
            if user_role not in ["admin", "staff"]:
                # Clients can only view their own campaigns
                base_conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if campaign_id:
                base_conditions.append(f"p.campaign_id = ${len(params) + 1}")
                params.append(campaign_id)

            # Build WHERE clause (use TRUE if no conditions to avoid SQL syntax error)
            where_clause = " AND ".join(base_conditions) if base_conditions else "TRUE"

            # 1. Get current status distribution
            current_status_query = f"""
            SELECT
                p.current_status as status,
                COUNT(*) as count,
                COUNT(*) * 100.0 / SUM(COUNT(*)) OVER() as percentage
            FROM placements p
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            WHERE {where_clause}
            GROUP BY p.current_status
            ORDER BY count DESC
            """
            
            current_status_result = await conn.fetch(current_status_query, *params)
            
            # 2. Get status changes over time periods
            status_history_query = f"""
            WITH period_data AS (
                SELECT
                    date_trunc('{pg_period}', sh.changed_at) as period,
                    sh.new_status as status,
                    COUNT(*) as count
                FROM status_history sh
                JOIN placements p ON sh.placement_id = p.placement_id
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                WHERE {where_clause}
                AND sh.changed_at BETWEEN ${len(params) + 1} AND ${len(params) + 2}
                GROUP BY period, sh.new_status
            )
            SELECT
                period,
                status,
                count,
                SUM(count) OVER (PARTITION BY period) as period_total
            FROM period_data
            ORDER BY period DESC, count DESC
            """
            
            history_params = params + [start_dt, end_dt + timedelta(days=1)]
            status_history_result = await conn.fetch(status_history_query, *history_params)
            
            # 3. Get status transition patterns
            transitions_query = f"""
            SELECT
                sh.old_status,
                sh.new_status,
                COUNT(*) as transition_count,
                AVG(EXTRACT(EPOCH FROM (next_change.changed_at - sh.changed_at))/86400)::numeric(10,2) as avg_days_in_status
            FROM status_history sh
            JOIN placements p ON sh.placement_id = p.placement_id
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            LEFT JOIN LATERAL (
                SELECT changed_at
                FROM status_history sh2
                WHERE sh2.placement_id = sh.placement_id
                AND sh2.changed_at > sh.changed_at
                ORDER BY sh2.changed_at
                LIMIT 1
            ) next_change ON true
            WHERE {where_clause}
            AND sh.changed_at BETWEEN ${len(params) + 1} AND ${len(params) + 2}
            GROUP BY sh.old_status, sh.new_status
            ORDER BY transition_count DESC
            """
            
            transitions_result = await conn.fetch(transitions_query, *history_params)
            
            # 4. Get average time in each status
            time_in_status_query = f"""
            WITH status_durations AS (
                SELECT
                    sh.new_status as status,
                    EXTRACT(EPOCH FROM (
                        COALESCE(
                            LEAD(sh.changed_at) OVER (PARTITION BY sh.placement_id ORDER BY sh.changed_at),
                            NOW()
                        ) - sh.changed_at
                    ))/86400 as days_in_status
                FROM status_history sh
                JOIN placements p ON sh.placement_id = p.placement_id
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                WHERE {where_clause}
                AND sh.changed_at BETWEEN ${len(params) + 1} AND ${len(params) + 2}
            )
            SELECT
                status,
                COUNT(*) as occurrences,
                AVG(days_in_status)::numeric(10,2) as avg_days,
                MIN(days_in_status)::numeric(10,2) as min_days,
                MAX(days_in_status)::numeric(10,2) as max_days,
                PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days_in_status)::numeric(10,2) as median_days
            FROM status_durations
            WHERE days_in_status IS NOT NULL
            GROUP BY status
            ORDER BY avg_days DESC
            """
            
            time_in_status_result = await conn.fetch(time_in_status_query, *history_params)
            
            # 5. Get conversion funnel (typical status progression)
            funnel_query = f"""
            SELECT
                COUNT(DISTINCT CASE WHEN sh.new_status = 'responded' THEN p.placement_id END) as responded,
                COUNT(DISTINCT CASE WHEN sh.new_status IN ('interested', 'form_submitted') THEN p.placement_id END) as interested,
                COUNT(DISTINCT CASE WHEN sh.new_status = 'scheduled' THEN p.placement_id END) as confirmed,
                COUNT(DISTINCT CASE WHEN sh.new_status = 'recorded' THEN p.placement_id END) as recorded,
                COUNT(DISTINCT CASE WHEN sh.new_status = 'published' THEN p.placement_id END) as published,
                COUNT(DISTINCT CASE WHEN sh.new_status = 'paid' THEN p.placement_id END) as paid
            FROM status_history sh
            JOIN placements p ON sh.placement_id = p.placement_id
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            WHERE {where_clause}
            AND sh.changed_at BETWEEN ${len(params) + 1} AND ${len(params) + 2}
            """
            
            funnel_result = await conn.fetchrow(funnel_query, *history_params)
            
        # Format results for response
        # Group status history by period
        status_by_period = {}
        for row in status_history_result:
            period_str = row['period'].strftime('%Y-%m-%d')
            if period_str not in status_by_period:
                status_by_period[period_str] = {
                    'period': period_str,
                    'total': row['period_total'],
                    'statuses': {}
                }
            status_by_period[period_str]['statuses'][row['status']] = {
                'count': row['count'],
                'percentage': round((row['count'] / row['period_total'] * 100) if row['period_total'] > 0 else 0, 2)
            }
        
        # Format transitions
        transitions = []
        for row in transitions_result:
            transitions.append({
                'from_status': row['old_status'] or 'new',
                'to_status': row['new_status'],
                'count': row['transition_count'],
                'avg_days_in_from_status': float(row['avg_days_in_status']) if row['avg_days_in_status'] else None
            })
        
        # Format time in status
        status_durations = []
        for row in time_in_status_result:
            status_durations.append({
                'status': row['status'],
                'metrics': {
                    'occurrences': row['occurrences'],
                    'avg_days': float(row['avg_days']),
                    'min_days': float(row['min_days']),
                    'max_days': float(row['max_days']),
                    'median_days': float(row['median_days'])
                }
            })
        
        # Format funnel
        funnel = {
            'responded': funnel_result['responded'] if funnel_result else 0,
            'interested': funnel_result['interested'] if funnel_result else 0,
            'confirmed': funnel_result['confirmed'] if funnel_result else 0,
            'recorded': funnel_result['recorded'] if funnel_result else 0,
            'published': funnel_result['published'] if funnel_result else 0,
            'paid': funnel_result['paid'] if funnel_result else 0
        }

        # Calculate conversion rates (all based on 'responded' as baseline)
        if funnel['responded'] > 0:
            funnel['interest_rate'] = round((funnel['interested'] / funnel['responded']) * 100, 2)
            funnel['confirmation_rate'] = round((funnel['confirmed'] / funnel['responded']) * 100, 2)
            funnel['recording_rate'] = round((funnel['recorded'] / funnel['responded']) * 100, 2)
            funnel['publish_rate'] = round((funnel['published'] / funnel['responded']) * 100, 2)
        
        return {
            'period': period,
            'date_range': {
                'start': start_dt.isoformat(),
                'end': end_dt.isoformat()
            },
            'current_status_distribution': [
                {
                    'status': row['status'],
                    'count': row['count'],
                    'percentage': float(row['percentage'])
                }
                for row in current_status_result
            ],
            'status_history_by_period': list(status_by_period.values()),
            'status_transitions': transitions,
            'time_in_status': status_durations,
            'conversion_funnel': funnel
        }
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid date format: {str(e)}")
    except Exception as e:
        logger.exception(f"Error in get_placement_status_analytics: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{placement_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Placement")
async def delete_placement_api(placement_id: int, user: dict = Depends(get_admin_user)): # Only Admin can delete
    """
    Deletes a placement record.
    """
    try:
        success = await placement_queries.delete_placement_from_db(placement_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Placement with ID {placement_id} not found or delete failed.")
        return 
    except Exception as e:
        logger.exception(f"Error in delete_placement_api for ID {placement_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))