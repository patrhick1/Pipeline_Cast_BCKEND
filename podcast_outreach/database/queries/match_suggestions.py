# podcast_outreach/database/queries/match_suggestions.py

import logging
import json
from typing import Any, Dict, Optional, List
import uuid # For UUID types

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import review_tasks # For process_match_suggestion_approval

logger = get_logger(__name__)

# Custom Exception for better error handling
class QuotaExceededError(Exception):
    """Raised when a client has exceeded their weekly match quota."""
    pass

async def create_match_suggestion_in_db(suggestion: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Insert a match suggestion, but only if the client has not exceeded their weekly quota.
    Returns the created suggestion or raises QuotaExceededError if the limit is reached.

    Args:
        suggestion: Dictionary containing match suggestion data
        created_by: person_id of the user who created this match (for audit trail)
    """

    # Parameters for the check and insert
    campaign_id = suggestion["campaign_id"]
    vetting_score = suggestion.get("vetting_score")

    # The combined query to check the limit and insert if allowed
    # This is an efficient way to handle the logic in a single database round-trip
    query = """
    WITH pre_check AS (
        SELECT check_match_limit_before_insert($1, $2) as can_create
    )
    INSERT INTO match_suggestions (
        campaign_id, media_id, match_score, matched_keywords, ai_reasoning, status,
        client_approved, approved_at, vetting_score, vetting_reasoning,
        vetting_checklist, last_vetted_at, best_matching_episode_id, created_by,
        verified_recipient_emails
    )
    SELECT $1, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::jsonb, $13, $14, $15, $16
    FROM pre_check
    WHERE pre_check.can_create = TRUE
    RETURNING *;
    """

    keywords = suggestion.get("matched_keywords") or []

    # Validate vetting_checklist is a dict, not a JSON string
    vetting_checklist = suggestion.get("vetting_checklist")
    if vetting_checklist and isinstance(vetting_checklist, str):
        logger.warning("Received JSON string instead of dict for vetting_checklist")
        try:
            vetting_checklist = json.loads(vetting_checklist)
        except json.JSONDecodeError:
            logger.error("Failed to parse vetting_checklist JSON string")
            vetting_checklist = None

    # Convert vetting_checklist dict to JSON string for asyncpg
    if vetting_checklist and isinstance(vetting_checklist, dict):
        vetting_checklist_json = json.dumps(vetting_checklist)
    else:
        vetting_checklist_json = vetting_checklist

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                campaign_id,                                  # $1
                vetting_score,                                 # $2
                suggestion["media_id"],                        # $3
                suggestion.get("match_score"),                 # $4
                keywords,                                      # $5
                suggestion.get("ai_reasoning"),                # $6
                suggestion.get("status", "pending"),           # $7
                suggestion.get("client_approved", False),      # $8
                suggestion.get("approved_at"),                 # $9
                vetting_score,                                 # $10
                suggestion.get("vetting_reasoning"),           # $11
                vetting_checklist_json,                        # $12
                suggestion.get("last_vetted_at"),              # $13
                suggestion.get("best_matching_episode_id"),    # $14
                created_by,                                    # $15 - Audit trail
                suggestion.get("verified_recipient_emails")    # $16 - NEW: Checkpoint #2
            )

            if row:
                logger.info(f"Match suggestion created: {row.get('match_id')}")
                return dict(row)
            else:
                # If no row is returned, it means the check failed (can_create was false)
                logger.warning(f"Match suggestion for campaign {campaign_id} blocked. Quota exceeded.")
                raise QuotaExceededError(f"Weekly match quota exceeded for campaign {campaign_id}.")

        except QuotaExceededError:
            # Re-raise the specific error so the calling service can handle it
            raise
        except Exception as e:
            logger.exception("Error creating match suggestion: %s", e)
            # Re-raise the original exception for other database errors
            raise

async def get_match_suggestions_by_ids(match_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Batch fetch match suggestions by multiple IDs for performance optimization."""
    if not match_ids:
        return {}
    
    query = """
    SELECT * FROM match_suggestions 
    WHERE match_id = ANY($1::int[])
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, match_ids)
            result = {}
            for row in rows:
                result[row['match_id']] = dict(row)
            return result
        except Exception as e:
            logger.error(f"Error batch fetching match suggestions: {e}")
            return {}

async def get_match_suggestion_by_id_from_db(match_id: int) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM match_suggestions WHERE match_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, match_id)
            if not row:
                logger.debug(f"Match suggestion not found: {match_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching match suggestion {match_id}: {e}")
            raise

async def get_match_suggestions_for_campaign_from_db(campaign_id: uuid.UUID, skip: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
    query = "SELECT * FROM match_suggestions WHERE campaign_id = $1 ORDER BY created_at DESC OFFSET $2 LIMIT $3;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, campaign_id, skip, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching match suggestions for campaign {campaign_id}: {e}")
            raise

async def update_match_suggestion_in_db(match_id: int, update_fields: Dict[str, Any], updated_by: Optional[int] = None, rejected_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates a match suggestion record.

    Args:
        match_id: The ID of the match suggestion to update
        update_fields: Dictionary of fields to update
        updated_by: person_id of the user who updated this match (for audit trail - general updates)
        rejected_by: person_id of the user who rejected this match (for audit trail - when status='rejected')

    Returns:
        The updated match suggestion record as a dictionary, or None on failure
    """
    if not update_fields:
        logger.warning(f"No update data for match suggestion {match_id}. Fetching current.")
        return await get_match_suggestion_by_id_from_db(match_id)

    # Add audit trail fields if provided
    if updated_by is not None:
        update_fields = {**update_fields, 'updated_by': updated_by}
    if rejected_by is not None:
        update_fields = {**update_fields, 'rejected_by': rejected_by}

    set_clauses = []
    values = []
    idx = 1
    for key, val in update_fields.items():
        if key == "match_id": continue # Don't update the ID
        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    if not set_clauses: # No valid fields to update
        return await get_match_suggestion_by_id_from_db(match_id)

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE match_suggestions SET {set_clause_str} WHERE match_id = ${idx} RETURNING *;"
    values.append(match_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            logger.info(f"Match suggestion updated: {match_id} with fields: {list(update_fields.keys())}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating match suggestion {match_id}: {e}")
            raise

async def delete_match_suggestion_from_db(match_id: int) -> bool:
    query = "DELETE FROM match_suggestions WHERE match_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.execute(query, match_id)
            deleted_count = int(result.split(" ")[1]) if result.startswith("DELETE ") else 0
            if deleted_count > 0:
                logger.info(f"Match suggestion deleted: {match_id}")
                return True
            logger.warning(f"Match suggestion not found for deletion or delete failed: {match_id}")
            return False
        except Exception as e:
            logger.exception(f"Error deleting match suggestion {match_id} from DB: {e}")
            raise

async def get_match_suggestion_by_campaign_and_media_ids(campaign_id: uuid.UUID, media_id: int) -> Optional[Dict[str, Any]]:
    query = "SELECT * FROM match_suggestions WHERE campaign_id = $1 AND media_id = $2;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, campaign_id, media_id)
            if not row:
                logger.debug(f"Match suggestion not found for campaign {campaign_id} and media {media_id}.")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching match suggestion for campaign {campaign_id} and media {media_id}: {e}")
            raise

async def approve_match_and_create_pitch_task(match_id: int, approved_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Mark a match suggestion as approved and create a pitch review task.

    Args:
        match_id: The ID of the match suggestion to approve
        approved_by: person_id of the user who approved this match (for audit trail)

    Returns:
        The approved match suggestion record as a dictionary, or None on failure
    """
    update_query = """
    UPDATE match_suggestions
    SET client_approved = TRUE,
        status = 'approved',
        approved_at = NOW(),
        approved_by = $2
    WHERE match_id = $1
    RETURNING *;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(update_query, match_id, approved_by)
            if not row:
                return None
            match = dict(row)
        except Exception as e:
            logger.exception("Error approving match suggestion: %s", e)
            raise

    # We no longer auto-generate pitches on approval
    # Instead, matches are marked as 'client_approved' and ready for manual pitch generation
    # This allows users to select templates for each pitch
    logger.info(f"Match {match_id} approved and ready for pitch generation")

    return match

async def get_all_match_suggestions_enriched(
    status: Optional[str] = None, 
    campaign_id: Optional[uuid.UUID] = None,
    skip: int = 0, 
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Fetches all match suggestions, optionally filtered by status or campaign_id, and enriches them."""
    conditions = []
    params = []
    param_idx = 1

    if status:
        conditions.append(f"ms.status = ${param_idx}")
        params.append(status)
        param_idx += 1
    
    if campaign_id:
        conditions.append(f"ms.campaign_id = ${param_idx}")
        params.append(campaign_id)
        param_idx += 1

    where_clause = " AND ".join(conditions) if conditions else "1=1"
    
    # Add skip and limit to params and get their positions
    params.append(skip)
    skip_param_idx = param_idx
    param_idx += 1
    
    params.append(limit)
    limit_param_idx = param_idx
    param_idx += 1

    query = f"""
    SELECT 
        ms.*,
        m.name AS media_name,
        m.website AS media_website,
        c.campaign_name AS campaign_name,
        p.full_name AS client_name,
        rt.review_task_id
    FROM match_suggestions ms
    JOIN media m ON ms.media_id = m.media_id
    JOIN campaigns c ON ms.campaign_id = c.campaign_id
    LEFT JOIN people p ON c.person_id = p.person_id -- LEFT JOIN in case person_id is nullable or person is deleted
    LEFT JOIN review_tasks rt ON ms.match_id = rt.related_id AND rt.task_type = 'match_suggestion'
    WHERE {where_clause}
    ORDER BY ms.created_at DESC
    OFFSET ${skip_param_idx} LIMIT ${limit_param_idx};
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching all enriched match_suggestions: {e}")
            return []

async def get_match_suggestion_by_id_enriched(match_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a single match suggestion by its ID and enriches it."""
    query = """
    SELECT 
        ms.*,
        m.name AS media_name,
        m.website AS media_website,
        c.campaign_name AS campaign_name,
        p.full_name AS client_name,
        rt.review_task_id
    FROM match_suggestions ms
    JOIN media m ON ms.media_id = m.media_id
    JOIN campaigns c ON ms.campaign_id = c.campaign_id
    LEFT JOIN people p ON c.person_id = p.person_id
    LEFT JOIN review_tasks rt ON ms.match_id = rt.related_id AND rt.task_type = 'match_suggestion'
    WHERE ms.match_id = $1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, match_id)
            if not row:
                logger.debug(f"Enriched match suggestion not found: {match_id}")
                return None
            return dict(row)
        except Exception as e:
            logger.exception(f"Error fetching enriched match suggestion {match_id}: {e}")
            return None # Or raise, depending on desired error handling

async def get_matches_needing_vetting(limit: int = 10) -> List[Dict[str, Any]]:
    """
    Fetches match suggestions that are in a state ready for vetting and haven't been vetted recently.
    """
    # Vet if status is 'pending_qualitative_assessment' and it hasn't been vetted yet.
    query = """
    SELECT * FROM match_suggestions
    WHERE status = 'pending_qualitative_assessment' AND last_vetted_at IS NULL
    ORDER BY created_at ASC
    LIMIT $1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching matches needing vetting: {e}", exc_info=True)
            return []
