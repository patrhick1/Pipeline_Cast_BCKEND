# podcast_outreach/database/queries/placements.py
import logging
from typing import Any, Dict, Optional, List, Tuple
import uuid
from datetime import datetime, timezone

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool

logger = get_logger(__name__)

async def create_placement_in_db(placement_data: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Creates a new placement record in the database.

    Args:
        placement_data: Dictionary containing placement data
        created_by: person_id of the user who created this placement (for audit trail)

    Returns:
        The created placement record as a dictionary, or None on failure
    """
    query = """
    INSERT INTO placements (
        campaign_id, media_id, current_status, status_ts, meeting_date,
        call_date, outreach_topic, recording_date, go_live_date, follow_up_date,
        episode_link, notes, system_messages, pitch_id, email_thread, created_by
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16
    ) RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            import json
            row = await conn.fetchrow(
                query,
                placement_data['campaign_id'],
                placement_data['media_id'],
                placement_data.get('current_status', 'pending'),
                placement_data.get('status_ts', datetime.now(timezone.utc)),
                placement_data.get('meeting_date'),
                placement_data.get('call_date'),
                placement_data.get('outreach_topic'),
                placement_data.get('recording_date'),
                placement_data.get('go_live_date'),
                placement_data.get('follow_up_date'),
                placement_data.get('episode_link'),
                placement_data.get('notes'),
                json.dumps(placement_data.get('system_messages', [])) if placement_data.get('system_messages') else '[]',
                placement_data.get('pitch_id'),
                json.dumps(placement_data.get('email_thread', [])) if placement_data.get('email_thread') else '[]',
                created_by  # Audit trail: who created this placement
            )
            logger.info(f"Placement created: {row.get('placement_id')}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error creating placement for campaign {placement_data.get('campaign_id')} and media {placement_data.get('media_id')}: {e}")
            raise

async def get_placement_by_id(placement_id: int) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM placements WHERE placement_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, placement_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching placement {placement_id}: {e}")
            raise

async def update_placement_in_db(placement_id: int, update_data: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates a placement record in the database.

    Args:
        placement_id: The ID of the placement to update
        update_data: Dictionary of fields to update
        updated_by: person_id of the user who updated this placement (for audit trail)

    Returns:
        The updated placement record as a dictionary, or None on failure
    """
    if not update_data:
        logger.warning(f"No update data provided for placement {placement_id}.")
        return await get_placement_by_id(placement_id)

    # Add updated_by to update_data if provided
    if updated_by is not None:
        update_data = {**update_data, 'updated_by': updated_by}

    set_clauses = []
    values = []
    idx = 1
    for key, val in update_data.items():
        if key == 'placement_id': continue
        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    if not set_clauses:
        return await get_placement_by_id(placement_id)
    
    # Always update status_ts if current_status is being updated
    if 'current_status' in update_data and 'status_ts' not in update_data:
        set_clauses.append(f"status_ts = ${idx}")
        values.append(datetime.now(timezone.utc))
        idx +=1

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE placements SET {set_clause_str} WHERE placement_id = ${idx} RETURNING *;"
    values.append(placement_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            logger.info(f"Placement {placement_id} updated with fields: {list(update_data.keys())}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating placement {placement_id}: {e}")
            raise

async def delete_placement_from_db(placement_id: int) -> bool:
    query = "DELETE FROM placements WHERE placement_id = $1 RETURNING placement_id;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            deleted_row = await conn.fetchval(query, placement_id)
            if deleted_row is not None:
                logger.info(f"Placement deleted: {placement_id}")
                return True
            logger.warning(f"Placement not found for deletion or delete failed: {placement_id}")
            return False
        except Exception as e:
            logger.exception(f"Error deleting placement {placement_id} from DB: {e}")
            raise

async def get_placements_for_campaign(campaign_id: uuid.UUID) -> List[Dict[str, Any]]:
    """Fetches all placement records for a specific campaign_id."""
    query = "SELECT * FROM placements WHERE campaign_id = $1 ORDER BY created_at DESC;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, campaign_id)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching placements for campaign {campaign_id}: {e}")
            return []

async def get_placements_for_person_paginated(
    person_id: int,
    campaign_id: Optional[uuid.UUID] = None, # Optional: further filter by specific campaign of this person
    status: Optional[str] = None, # Optional: filter by placement status
    search: Optional[str] = None, # Optional: search by podcast name or campaign name
    page: int = 1,
    size: int = 20
) -> Tuple[List[Dict[str, Any]], int]:
    """Fetches placements for all campaigns belonging to a specific person, with pagination and filtering."""
    offset = (page - 1) * size

    base_query = """
        FROM placements p
        JOIN campaigns c ON p.campaign_id = c.campaign_id
    """

    # Add media join if search is needed
    if search:
        base_query += " LEFT JOIN media m ON p.media_id = m.media_id"

    base_query += " WHERE c.person_id = $1"

    params = [person_id]

    conditions = []
    if campaign_id:
        conditions.append(f"p.campaign_id = ${len(params) + 1}")
        params.append(campaign_id)

    if status:
        conditions.append(f"p.current_status = ${len(params) + 1}")
        params.append(status)

    if search:
        search_pattern = f"%{search}%"
        conditions.append(f"(m.name ILIKE ${len(params) + 1} OR c.campaign_name ILIKE ${len(params) + 1})")
        params.append(search_pattern)

    where_clause_additional = " AND " + " AND ".join(conditions) if conditions else ""

    query = f"""
        SELECT p.* {base_query} {where_clause_additional}
        ORDER BY p.created_at DESC
        LIMIT ${len(params) + 1} OFFSET ${len(params) + 2};
    """
    params.extend([size, offset])

    count_query = f"SELECT COUNT(p.*) AS total {base_query} {where_clause_additional};"
    count_params = params[:-2]

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            total_record = await conn.fetchrow(count_query, *count_params)
            total = total_record['total'] if total_record else 0
            return [dict(row) for row in rows], total
        except Exception as e:
            logger.exception(f"Error fetching paginated placements for person {person_id}: {e}")
            return [], 0
        
async def count_placements_by_status(statuses: List[str], person_id: Optional[int] = None) -> int:
    """Counts placements matching given statuses, optionally filtered by person_id (via campaign)."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            if not statuses:
                return 0

            status_placeholders = ', '.join([f'${i+1}' for i in range(len(statuses))])
            params = list(statuses)

            query_parts = [f"SELECT COUNT(p.*) FROM placements p"]

            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                query_parts.append(f"WHERE c.person_id = ${len(params) + 1} AND p.current_status IN ({status_placeholders})")
                params.append(person_id)
            else:
                query_parts.append(f"WHERE p.current_status IN ({status_placeholders})")

            query = " ".join(query_parts)
            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting placements by status (person_id: {person_id}, statuses: {statuses}): {e}")
            return 0

async def count_interested_responses(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None
) -> int:
    """
    Counts placements that EVER REACHED positive interest stages.
    Uses status_history to track placements that progressed to these stages,
    even if they've moved beyond them or dropped out.

    Includes all stages: form_submitted, interested, scheduling, scheduled, recorded, published, paid.
    This represents the top of the placement funnel.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            statuses = ['form_submitted','interested', 'scheduling', 'scheduled', 'recorded', 'published', 'paid']
            status_placeholders = ', '.join([f"'{status}'" for status in statuses])

            query_parts = [
                "SELECT COUNT(DISTINCT sh.placement_id)",
                "FROM status_history sh",
                "JOIN placements p ON sh.placement_id = p.placement_id"
            ]
            conditions = [f"sh.new_status IN ({status_placeholders})"]
            params = []
            campaigns_joined = False

            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                campaigns_joined = True
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                if not campaigns_joined:
                    query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                    campaigns_joined = True
                query_parts.append("JOIN client_profiles cp ON c.person_id = cp.person_id")
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            if campaign_id is not None:
                conditions.append(f"p.campaign_id = ${len(params) + 1}")
                params.append(campaign_id)

            if days is not None:
                conditions.append(f"sh.changed_at >= NOW() - INTERVAL '{days} days'")

            query_parts.append("WHERE " + " AND ".join(conditions))
            query = " ".join(query_parts)

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting interested responses: {e}")
            return 0

async def count_confirmed_bookings(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> int:
    """
    Counts placements that EVER REACHED confirmed booking stages.
    Uses status_history to track placements that progressed to these stages,
    even if they've moved beyond them or dropped out.

    Includes: scheduled, recorded, published, paid.
    This represents confirmed commitments from podcast hosts.

    Args:
        person_id: Optional filter by person_id
        campaign_id: Optional filter by campaign_id
        days: Optional look-back period in days (deprecated - use start_date/end_date for precise ranges)
        plan_type: Optional filter by subscription plan type
        start_date: Optional start date for date range filter (inclusive)
        end_date: Optional end date for date range filter (inclusive)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            statuses = ['scheduled', 'recorded', 'published', 'paid']
            status_placeholders = ', '.join([f"'{status}'" for status in statuses])

            query_parts = [
                "SELECT COUNT(DISTINCT sh.placement_id)",
                "FROM status_history sh",
                "JOIN placements p ON sh.placement_id = p.placement_id"
            ]
            conditions = [f"sh.new_status IN ({status_placeholders})"]
            params = []
            campaigns_joined = False

            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                campaigns_joined = True
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                if not campaigns_joined:
                    query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                    campaigns_joined = True
                query_parts.append("JOIN client_profiles cp ON c.person_id = cp.person_id")
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            if campaign_id is not None:
                conditions.append(f"p.campaign_id = ${len(params) + 1}")
                params.append(campaign_id)

            # Prefer start_date/end_date over days for precise date ranges
            if start_date is not None and end_date is not None:
                conditions.append(f"sh.changed_at >= ${len(params) + 1}")
                params.append(start_date)
                conditions.append(f"sh.changed_at <= ${len(params) + 1}")
                params.append(end_date)
            elif days is not None:
                conditions.append(f"sh.changed_at >= NOW() - INTERVAL '{days} days'")

            query_parts.append("WHERE " + " AND ".join(conditions))
            query = " ".join(query_parts)

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting confirmed bookings: {e}")
            return 0

async def count_completed_placements(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> int:
    """
    Counts placements that EVER REACHED completed recording stages.
    Uses status_history to track placements that progressed to these stages,
    even if they've moved beyond them or dropped out.

    Includes: recorded, published, paid.
    This represents recordings that have been done.

    Args:
        person_id: Optional filter by person_id
        campaign_id: Optional filter by campaign_id
        days: Optional look-back period in days (deprecated - use start_date/end_date for precise ranges)
        plan_type: Optional filter by subscription plan type
        start_date: Optional start date for date range filter (inclusive)
        end_date: Optional end date for date range filter (inclusive)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            statuses = ['recorded', 'published', 'paid']
            status_placeholders = ', '.join([f"'{status}'" for status in statuses])

            query_parts = [
                "SELECT COUNT(DISTINCT sh.placement_id)",
                "FROM status_history sh",
                "JOIN placements p ON sh.placement_id = p.placement_id"
            ]
            conditions = [f"sh.new_status IN ({status_placeholders})"]
            params = []
            campaigns_joined = False

            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                campaigns_joined = True
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                if not campaigns_joined:
                    query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                    campaigns_joined = True
                query_parts.append("JOIN client_profiles cp ON c.person_id = cp.person_id")
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            if campaign_id is not None:
                conditions.append(f"p.campaign_id = ${len(params) + 1}")
                params.append(campaign_id)

            # Prefer start_date/end_date over days for precise date ranges
            if start_date is not None and end_date is not None:
                conditions.append(f"sh.changed_at >= ${len(params) + 1}")
                params.append(start_date)
                conditions.append(f"sh.changed_at <= ${len(params) + 1}")
                params.append(end_date)
            elif days is not None:
                conditions.append(f"sh.changed_at >= NOW() - INTERVAL '{days} days'")

            query_parts.append("WHERE " + " AND ".join(conditions))
            query = " ".join(query_parts)

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting completed placements: {e}")
            return 0

async def count_live_episodes(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> int:
    """
    Counts placements that EVER REACHED published/live status.
    Uses status_history to track placements that progressed to these stages,
    even if they've moved beyond them (e.g., from published to paid).

    Includes: published, paid (both represent live episodes).
    This represents the final goal - live podcast episodes.

    Args:
        person_id: Optional filter by person_id
        campaign_id: Optional filter by campaign_id
        days: Optional look-back period in days (deprecated - use start_date/end_date for precise ranges)
        plan_type: Optional filter by subscription plan type
        start_date: Optional start date for date range filter (inclusive)
        end_date: Optional end date for date range filter (inclusive)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            statuses = ['published', 'paid']
            status_placeholders = ', '.join([f"'{status}'" for status in statuses])

            query_parts = [
                "SELECT COUNT(DISTINCT sh.placement_id)",
                "FROM status_history sh",
                "JOIN placements p ON sh.placement_id = p.placement_id"
            ]
            conditions = [f"sh.new_status IN ({status_placeholders})"]
            params = []
            campaigns_joined = False

            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                campaigns_joined = True
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                if not campaigns_joined:
                    query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                    campaigns_joined = True
                query_parts.append("JOIN client_profiles cp ON c.person_id = cp.person_id")
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            if campaign_id is not None:
                conditions.append(f"p.campaign_id = ${len(params) + 1}")
                params.append(campaign_id)

            # Prefer start_date/end_date over days for precise date ranges
            if start_date is not None and end_date is not None:
                conditions.append(f"sh.changed_at >= ${len(params) + 1}")
                params.append(start_date)
                conditions.append(f"sh.changed_at <= ${len(params) + 1}")
                params.append(end_date)
            elif days is not None:
                conditions.append(f"sh.changed_at >= NOW() - INTERVAL '{days} days'")

            query_parts.append("WHERE " + " AND ".join(conditions))
            query = " ".join(query_parts)

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting live episodes: {e}")
            return 0

async def get_placements_paginated( # Modified to accept person_id_for_campaign_filter
    campaign_id: Optional[uuid.UUID] = None,
    person_id_for_campaign_filter: Optional[int] = None, # New parameter
    status: Optional[str] = None, # Filter by placement status
    search: Optional[str] = None, # Search across podcast name, client name, campaign name
    page: int = 1,
    size: int = 20,
    sort_by: str = "created_at",
    sort_order: str = "DESC"
) -> Tuple[List[Dict[str, Any]], int]:
    offset = (page - 1) * size

    valid_sort_columns = ["created_at", "status_ts", "meeting_date", "recording_date", "go_live_date"]
    if sort_by not in valid_sort_columns:
        sort_by = "created_at"
    sort_order_sql = "DESC" if sort_order.upper() == "DESC" else "ASC"

    base_query_select = "SELECT p.*"
    base_query_from = "FROM placements p"
    conditions = []
    params = []

    # Track if tables are already joined to avoid duplicate joins
    campaigns_joined = False
    media_joined = False
    people_joined = False

    if person_id_for_campaign_filter is not None:
        base_query_from += " JOIN campaigns c ON p.campaign_id = c.campaign_id"
        campaigns_joined = True
        conditions.append(f"c.person_id = ${len(params) + 1}")
        params.append(person_id_for_campaign_filter)

    if campaign_id: # Can be used in conjunction with person_id_for_campaign_filter
        conditions.append(f"p.campaign_id = ${len(params) + 1}")
        params.append(campaign_id)

    # Status filter
    if status:
        conditions.append(f"p.current_status = ${len(params) + 1}")
        params.append(status)

    # Search filter - search across podcast name, client name, and campaign name
    if search:
        # Need to join campaigns, media, and people tables for search
        if not campaigns_joined:
            base_query_from += " JOIN campaigns c ON p.campaign_id = c.campaign_id"
            campaigns_joined = True

        base_query_from += " LEFT JOIN media m ON p.media_id = m.media_id"
        media_joined = True

        base_query_from += " LEFT JOIN people pe ON c.person_id = pe.person_id"
        people_joined = True

        search_pattern = f"%{search}%"
        conditions.append(f"(m.name ILIKE ${len(params) + 1} OR pe.full_name ILIKE ${len(params) + 1} OR c.campaign_name ILIKE ${len(params) + 1})")
        params.append(search_pattern)

    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""

    query = f"""
        {base_query_select} {base_query_from} {where_clause}
        ORDER BY p.{sort_by} {sort_order_sql} NULLS LAST
        LIMIT ${len(params) + 1} OFFSET ${len(params) + 2};
    """
    params.extend([size, offset])

    count_query = f"SELECT COUNT(p.*) AS total {base_query_from} {where_clause};"
    count_params = params[:-2]

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            total_record = await conn.fetchrow(count_query, *count_params)
            total = total_record['total'] if total_record else 0
            return [dict(row) for row in rows], total
        except Exception as e:
            logger.exception(f"Error fetching paginated placements: {e}")
            return [], 0
# Alias for backward compatibility
create_placement = create_placement_in_db
update_placement = update_placement_in_db
