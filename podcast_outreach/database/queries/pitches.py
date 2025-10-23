import logging
from typing import Any, Dict, Optional, List
import uuid
from datetime import datetime

# Assuming db_service_pg.py is the central connection pool manager
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)

async def create_pitch_in_db(pitch_data: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Inserts a new pitch record into the database.

    Args:
        pitch_data: A dictionary containing data for the pitches table.
                    Expected keys: campaign_id (UUID), media_id (int), attempt_no (int),
                    match_score (float), matched_keywords (List[str]), outreach_type (str),
                    subject_line (str), body_snippet (str), pitch_gen_id (int),
                    pitch_state (str), client_approval_status (str),
                    instantly_lead_id (Optional[str]), recipient_email (Optional[str]).
        created_by: person_id of the user who created this pitch (for audit trail).
                    Use -1 for system, -2 for system_ai, or actual user person_id.

    Returns:
        The created pitch record as a dictionary, or None on failure.
    """
    query = """
    INSERT INTO pitches (
        campaign_id, media_id, attempt_no, match_score, matched_keywords,
        score_evaluated_at, outreach_type, subject_line, body_snippet,
        send_ts, reply_bool, reply_ts, pitch_gen_id, placement_id,
        pitch_state, client_approval_status, created_by,
        instantly_lead_id, recipient_email, email_provider
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20
    ) RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                pitch_data['campaign_id'],
                pitch_data['media_id'],
                pitch_data.get('attempt_no', 1),
                pitch_data.get('match_score'),
                pitch_data.get('matched_keywords'),
                pitch_data.get('score_evaluated_at', datetime.utcnow()),
                pitch_data.get('outreach_type'),
                pitch_data.get('subject_line'),
                pitch_data.get('body_snippet'),
                pitch_data.get('send_ts'),
                pitch_data.get('reply_bool', False),
                pitch_data.get('reply_ts'),
                pitch_data.get('pitch_gen_id'),
                pitch_data.get('placement_id'),
                pitch_data.get('pitch_state', 'generated'),
                pitch_data.get('client_approval_status', 'pending_review'),
                created_by,  # Use parameter instead of hardcoded 'system'
                pitch_data.get('instantly_lead_id'),
                pitch_data.get('recipient_email'),  # New field
                pitch_data.get('email_provider', 'nylas')  # Default to nylas since we only use Nylas
            )
            if row:
                logger.info(f"Pitch record created: {row['pitch_id']}")
                return dict(row)
            return None
        except Exception as e:
            logger.exception(f"Error creating pitch record for campaign {pitch_data.get('campaign_id')} and media {pitch_data.get('media_id')}: {e}")
            raise

async def get_pitch_by_id(pitch_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a pitch record by its ID."""
    query = "SELECT * FROM pitches WHERE pitch_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, pitch_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch {pitch_id}: {e}")
            raise

async def update_pitch_in_db(pitch_id: int, update_data: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates a pitch record.

    Args:
        pitch_id: The ID of the pitch to update
        update_data: Dictionary of fields to update
        updated_by: person_id of the user who updated this pitch (for audit trail)
    """
    if not update_data:
        logger.warning(f"No update data provided for pitch {pitch_id}.")
        return await get_pitch_by_id(pitch_id)

    # Add updated_by to update_data if provided
    if updated_by is not None:
        update_data = {**update_data, 'updated_by': updated_by}

    set_clauses = []
    values = []
    idx = 1
    for key, val in update_data.items():
        if key == 'pitch_id': continue
        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    if not set_clauses:
        return await get_pitch_by_id(pitch_id)

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE pitches SET {set_clause_str} WHERE pitch_id = ${idx} RETURNING *;"
    values.append(pitch_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            logger.info(f"Pitch {pitch_id} updated with fields: {list(update_data.keys())}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating pitch {pitch_id}: {e}")
            raise

async def get_pitches_by_state(pitch_state: str, limit: int = 50) -> List[Dict[str, Any]]:
    """
    Get pitches by their state.
    
    Args:
        pitch_state: The state to filter by (e.g., 'ready_to_send')
        limit: Maximum number of pitches to return
        
    Returns:
        List of pitch records
    """
    query = """
    SELECT p.*, pg.final_text, pg.draft_text
    FROM pitches p
    LEFT JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id
    WHERE p.pitch_state = $1
    ORDER BY p.created_at ASC
    LIMIT $2
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, pitch_state, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching pitches by state {pitch_state}: {e}")
            return []

async def get_pitch_by_instantly_lead_id(instantly_lead_id: str) -> Optional[Dict[str, Any]]:
    """Fetches a pitch record by its Instantly Lead ID."""
    query = "SELECT * FROM pitches WHERE instantly_lead_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, instantly_lead_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch by Instantly Lead ID {instantly_lead_id}: {e}")
            raise

async def get_pitch_by_id(pitch_id: int) -> Optional[Dict[str, Any]]:
    """Get a pitch by its ID."""
    query = "SELECT * FROM pitches WHERE pitch_id = $1"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, pitch_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch {pitch_id}: {e}")
            return None

async def get_pitch_by_pitch_gen_id(pitch_gen_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a pitch record by its associated pitch_gen_id."""
    query = "SELECT * FROM pitches WHERE pitch_gen_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, pitch_gen_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch by pitch_gen_id {pitch_gen_id}: {e}")
            raise

async def count_pitches_by_state(pitch_states: List[str], person_id: Optional[int] = None) -> int:
    """Counts pitches matching given states, optionally filtered by person_id (via campaign)."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            if not pitch_states:
                return 0
            
            state_placeholders = ', '.join([f'${i+1}' for i in range(len(pitch_states))])
            params = list(pitch_states)
            
            query_parts = ["SELECT COUNT(p.*) FROM pitches p"]
            
            if person_id is not None:
                query_parts.append("JOIN campaigns c ON p.campaign_id = c.campaign_id")
                query_parts.append(f"WHERE c.person_id = ${len(params) + 1} AND p.pitch_state IN ({state_placeholders})")
                params.append(person_id)
            else:
                query_parts.append(f"WHERE p.pitch_state IN ({state_placeholders})")

            query = " ".join(query_parts)
            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting pitches by state (person_id: {person_id}, states: {pitch_states}): {e}")
            return 0

async def count_pitches_by_campaign(
    campaign_id: uuid.UUID,
    pitch_states: Optional[List[str]] = None
) -> int:
    """Count pitches for a specific campaign, optionally filtered by states."""
    pool = await get_db_pool()

    query = "SELECT COUNT(*) FROM pitches WHERE campaign_id = $1"
    params = [campaign_id]

    if pitch_states:
        query += f" AND pitch_state = ANY(${len(params) + 1})"
        params.append(pitch_states)

    async with pool.acquire() as conn:
        try:
            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting pitches for campaign {campaign_id}: {e}")
            return 0

async def count_unique_media_outreach(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> int:
    """
    Counts unique media outreach (distinct match_id) where pitches were actually sent.
    This provides an accurate count of how many podcasts were contacted, regardless of follow-ups.

    Args:
        person_id: Optional filter by person_id (for client-specific counts)
        campaign_id: Optional filter by campaign_id
        days: Optional look-back period in days (deprecated - use start_date/end_date for precise ranges)
        plan_type: Optional filter by subscription plan type ('free', 'paid_basic', 'paid_premium')
        start_date: Optional start date for date range filter (inclusive)
        end_date: Optional end date for date range filter (inclusive)

    Returns:
        Count of unique media contacted (by match_id)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Count distinct match_id where send_ts is not null (pitch was actually sent)
            query_parts = [
                "SELECT COUNT(DISTINCT pg.match_id)",
                "FROM pitches p",
                "JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id"
            ]

            conditions = ["p.send_ts IS NOT NULL"]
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
                conditions.append(f"p.send_ts >= ${len(params) + 1}")
                params.append(start_date)
                conditions.append(f"p.send_ts <= ${len(params) + 1}")
                params.append(end_date)
            elif days is not None:
                conditions.append(f"p.send_ts >= NOW() - INTERVAL '{days} days'")

            query_parts.append("WHERE " + " AND ".join(conditions))
            query = " ".join(query_parts)

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting unique media outreach (person_id: {person_id}, campaign_id: {campaign_id}, plan_type: {plan_type}): {e}")
            return 0

async def count_outreach_with_followups(
    person_id: Optional[int] = None,
    campaign_id: Optional[uuid.UUID] = None,
    days: Optional[int] = None,
    plan_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> int:
    """
    Counts unique media outreach that had follow-up pitches sent.
    This helps track how many outreach efforts included follow-up sequences.

    Args:
        person_id: Optional filter by person_id (for client-specific counts)
        campaign_id: Optional filter by campaign_id
        days: Optional look-back period in days (deprecated - use start_date/end_date for precise ranges)
        plan_type: Optional filter by subscription plan type ('free', 'paid_basic', 'paid_premium')
        start_date: Optional start date for date range filter (inclusive)
        end_date: Optional end date for date range filter (inclusive)

    Returns:
        Count of unique media contacted with follow-ups
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Count match_id where more than one pitch was sent (has follow-ups)
            query_parts = [
                "SELECT COUNT(DISTINCT pg.match_id)",
                "FROM pitches p",
                "JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id"
            ]

            conditions = ["p.send_ts IS NOT NULL"]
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
                conditions.append(f"p.send_ts >= ${len(params) + 1}")
                params.append(start_date)
                conditions.append(f"p.send_ts <= ${len(params) + 1}")
                params.append(end_date)
            elif days is not None:
                conditions.append(f"p.send_ts >= NOW() - INTERVAL '{days} days'")

            # Add condition to only count matches with multiple sent pitches
            query_parts.append("WHERE " + " AND ".join(conditions))
            query_parts.append("GROUP BY pg.match_id")
            query_parts.append("HAVING COUNT(p.pitch_id) > 1")

            # Wrap in outer query to count the results
            query = f"SELECT COUNT(*) FROM ({' '.join(query_parts)}) AS outreach_with_followups"

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting outreach with followups (person_id: {person_id}, campaign_id: {campaign_id}, plan_type: {plan_type}): {e}")
            return 0

async def get_all_pitches_enriched(
    skip: int = 0, 
    limit: int = 100,
    campaign_id: Optional[uuid.UUID] = None,
    media_id: Optional[int] = None,
    pitch_states: Optional[List[str]] = None, # For IN clause
    client_approval_status: Optional[str] = None,
    person_id: Optional[int] = None # For filtering by client
) -> List[Dict[str, Any]]:
    """Fetches all pitches with optional filters and enrichment."""
    conditions = []
    params = []
    param_idx = 1

    select_clauses = [
        "p.*",
        "c.campaign_name",
        "m.name AS media_name",
        "cl.full_name AS client_name",
        "pg.draft_text", # Get draft_text from pitch_generations
        "pg.match_id" # Get match_id from pitch_generations
    ]

    joins = [
        "LEFT JOIN campaigns c ON p.campaign_id = c.campaign_id",
        "LEFT JOIN media m ON p.media_id = m.media_id",
        "LEFT JOIN people cl ON c.person_id = cl.person_id",
        "LEFT JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id"
    ]

    if campaign_id:
        conditions.append(f"p.campaign_id = ${param_idx}")
        params.append(campaign_id)
        param_idx += 1
    if media_id:
        conditions.append(f"p.media_id = ${param_idx}")
        params.append(media_id)
        param_idx += 1
    if pitch_states:
        # Create placeholders like ($2, $3, $4) for the IN clause
        state_placeholders = ", ".join([f"${param_idx + i}" for i in range(len(pitch_states))])
        conditions.append(f"p.pitch_state IN ({state_placeholders})")
        params.extend(pitch_states)
        param_idx += len(pitch_states)
    if client_approval_status:
        conditions.append(f"p.client_approval_status = ${param_idx}")
        params.append(client_approval_status)
        param_idx += 1
    if person_id: # Filter by client (person_id associated with the campaign)
        conditions.append(f"c.person_id = ${param_idx}")
        params.append(person_id)
        param_idx += 1

    where_clause = " AND ".join(conditions) if conditions else "1=1"

    query_str = f"""
    SELECT {', '.join(select_clauses)}
    FROM pitches p
    {' '.join(joins)}
    WHERE {where_clause}
    ORDER BY p.created_at DESC
    OFFSET ${param_idx} LIMIT ${param_idx + 1};
    """
    params.extend([skip, limit])

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query_str, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching all enriched pitches: {e}")
            return []

# Ensure this function is removed or updated if get_all_pitches_enriched replaces its use cases
async def get_all_pitches_from_db(
    skip: int = 0, limit: int = 100,
    campaign_id: Optional[uuid.UUID] = None,
    media_id: Optional[int] = None,
    pitch_state: Optional[str] = None,
    client_approval_status: Optional[str] = None
) -> List[Dict[str, Any]]:
    logger.warning("get_all_pitches_from_db is being called. Consider using get_all_pitches_enriched for richer data.")
    # ... (keep existing implementation of get_all_pitches_from_db for now or deprecate)
    # For this exercise, I'll assume it's kept for any part of the code still using it without enrichment.
    conditions = []
    params = []
    param_idx = 1
    if campaign_id:
        conditions.append(f"campaign_id = ${param_idx}"); params.append(campaign_id); param_idx +=1
    if media_id:
        conditions.append(f"media_id = ${param_idx}"); params.append(media_id); param_idx +=1
    if pitch_state:
        conditions.append(f"pitch_state = ${param_idx}"); params.append(pitch_state); param_idx +=1
    if client_approval_status:
        conditions.append(f"client_approval_status = ${param_idx}"); params.append(client_approval_status); param_idx +=1

    where_clause = " AND ".join(conditions) if conditions else "1=1"
    query = f"SELECT * FROM pitches WHERE {where_clause} ORDER BY created_at DESC OFFSET ${param_idx} LIMIT ${param_idx+1};"
    params.extend([skip, limit])
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching all pitches (un-enriched): {e}")
            return []

async def get_pitch_by_id_enriched(pitch_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a single pitch by its ID and enriches it with related data."""
    query = """
    SELECT 
        p.*,
        c.campaign_name,
        m.name AS media_name,
        m.contact_email AS media_contact_email,
        cl.full_name AS client_name,
        pg.draft_text,
        pg.match_id
    FROM pitches p
    LEFT JOIN campaigns c ON p.campaign_id = c.campaign_id
    LEFT JOIN media m ON p.media_id = m.media_id
    LEFT JOIN people cl ON c.person_id = cl.person_id
    LEFT JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id
    WHERE p.pitch_id = $1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, pitch_id)
            if not row:
                logger.debug(f"Enriched pitch not found: {pitch_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching enriched pitch {pitch_id}: {e}")
            return None # Or raise

async def update_sequence_status_by_match_id(match_id: int, new_status: str) -> None:
    """
    Updates the sequence_status for all pitches related to a specific match_id.
    """
    query = """
    UPDATE pitches p
    SET sequence_status = $1
    FROM pitch_generations pg
    WHERE p.pitch_gen_id = pg.pitch_gen_id
      AND pg.match_id = $2;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.execute(query, new_status, match_id)
            logger.info(f"Updated sequence_status to '{new_status}' for pitches related to match_id {match_id}. Result: {result}")
        except Exception as e:
            logger.exception(f"Error updating sequence_status for match_id {match_id}: {e}")
            raise
