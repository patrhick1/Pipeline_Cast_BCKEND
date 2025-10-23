# podcast_outreach/database/queries/pitch_generations.py

import logging
from typing import Any, Dict, Optional, List
import uuid
from datetime import datetime

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import review_tasks

logger = get_logger(__name__)

async def create_pitch_generation_in_db(pitch_gen_data: Dict[str, Any], generated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Inserts a new pitch generation record into the database.

    Args:
        pitch_gen_data: Dictionary containing pitch generation data
        generated_by: person_id of the user who triggered this generation (for audit trail)
    """
    query = """
    INSERT INTO pitch_generations (
        campaign_id, media_id, match_id, pitch_type, sequence_number,
        parent_pitch_gen_id, template_id, draft_text, ai_model_used,
        pitch_topic, temperature, reviewer_id, reviewed_at,
        final_text, send_ready_bool, generation_status,
        follow_up_delay_days, generated_by
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18
    ) RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                pitch_gen_data['campaign_id'],
                pitch_gen_data['media_id'],
                pitch_gen_data.get('match_id'),
                pitch_gen_data.get('pitch_type', 'initial'),
                pitch_gen_data.get('sequence_number', 1),
                pitch_gen_data.get('parent_pitch_gen_id'),
                pitch_gen_data['template_id'],
                pitch_gen_data['draft_text'],
                pitch_gen_data.get('ai_model_used'),
                pitch_gen_data.get('pitch_topic'),
                pitch_gen_data.get('temperature'),
                pitch_gen_data.get('reviewer_id'),
                pitch_gen_data.get('reviewed_at'),
                pitch_gen_data.get('final_text'),
                pitch_gen_data.get('send_ready_bool', False),
                pitch_gen_data.get('generation_status', 'draft'),
                pitch_gen_data.get('follow_up_delay_days'),
                generated_by  # $18 - Audit trail
            )
            if row:
                logger.info(f"Pitch generation record created: {row['pitch_gen_id']}")
                return dict(row)
            return None
        except Exception as e:
            logger.exception(f"Error creating pitch generation record for campaign {pitch_gen_data.get('campaign_id')} and media {pitch_gen_data.get('media_id')}: {e}")
            raise

async def get_pitch_generation_by_id(pitch_gen_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a pitch generation record by its ID."""
    query = "SELECT * FROM pitch_generations WHERE pitch_gen_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, pitch_gen_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch generation {pitch_gen_id}: {e}")
            raise

async def update_pitch_generation_in_db(pitch_gen_id: int, update_data: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates a pitch generation record.

    Args:
        pitch_gen_id: The ID of the pitch generation to update
        update_data: Dictionary of fields to update
        updated_by: person_id of the user who updated this record (for audit trail)
    """
    if not update_data:
        logger.warning(f"No update data provided for pitch generation {pitch_gen_id}.")
        return await get_pitch_generation_by_id(pitch_gen_id)

    # Add audit trail field if provided
    if updated_by is not None:
        update_data = {**update_data, 'updated_by': updated_by}

    set_clauses = []
    values = []
    idx = 1
    for key, val in update_data.items():
        if key == 'pitch_gen_id': continue
        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    if not set_clauses:
        return await get_pitch_generation_by_id(pitch_gen_id)

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE pitch_generations SET {set_clause_str} WHERE pitch_gen_id = ${idx} RETURNING *;"
    values.append(pitch_gen_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            logger.info(f"Pitch generation {pitch_gen_id} updated with fields: {list(update_data.keys())}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error updating pitch generation {pitch_gen_id}: {e}")
            raise

async def bulk_approve_pitch_generations(
    pitch_gen_ids: List[int],
    reviewer_id: Optional[str] = None,
    approved_by: Optional[int] = None
) -> Dict[str, Any]:
    """
    Bulk approve multiple pitch generations at once.

    Args:
        pitch_gen_ids: List of pitch generation IDs to approve
        reviewer_id: Optional reviewer identifier (legacy text field)
        approved_by: person_id of the user who approved these (for audit trail)

    Returns:
        Dictionary with successful/failed results and details
    """
    results = {
        "successful": [],
        "failed": [],
        "total": len(pitch_gen_ids),
        "details": {}
    }

    for pitch_gen_id in pitch_gen_ids:
        try:
            approved = await approve_pitch_generation(pitch_gen_id, reviewer_id, approved_by)
            if approved:
                results["successful"].append(pitch_gen_id)
                results["details"][pitch_gen_id] = {
                    "status": "success",
                    "message": f"Pitch generation {pitch_gen_id} approved successfully"
                }
                logger.info(f"Bulk approval: pitch_gen_id {pitch_gen_id} approved")
            else:
                results["failed"].append(pitch_gen_id)
                results["details"][pitch_gen_id] = {
                    "status": "error",
                    "message": f"Pitch generation {pitch_gen_id} not found"
                }
                logger.warning(f"Bulk approval: pitch_gen_id {pitch_gen_id} not found")
        except Exception as e:
            results["failed"].append(pitch_gen_id)
            results["details"][pitch_gen_id] = {
                "status": "error",
                "message": str(e)
            }
            logger.error(f"Bulk approval: Error approving pitch_gen_id {pitch_gen_id}: {e}")

    logger.info(
        f"Bulk approval completed: {len(results['successful'])} successful, "
        f"{len(results['failed'])} failed out of {results['total']} total"
    )

    return results


async def approve_pitch_generation(pitch_gen_id: int, reviewer_id: Optional[str] = None, approved_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Approves a pitch generation, setting it as send-ready and updating its status.
    Also marks the associated review task as completed.

    Args:
        pitch_gen_id: The ID of the pitch generation to approve
        reviewer_id: Optional reviewer identifier (legacy text field)
        approved_by: person_id of the user who approved this (for audit trail)
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                # 1. Update pitch_generations record
                update_query = """
                UPDATE pitch_generations
                SET send_ready_bool = TRUE,
                    generation_status = 'approved',
                    reviewed_at = NOW(),
                    reviewer_id = COALESCE($1, reviewer_id)
                WHERE pitch_gen_id = $2
                RETURNING *;
                """
                updated_pitch_gen = await conn.fetchrow(update_query, reviewer_id, pitch_gen_id)
                if not updated_pitch_gen:
                    logger.warning(f"Pitch generation {pitch_gen_id} not found for approval.")
                    return None
                
                updated_pitch_gen_dict = dict(updated_pitch_gen)
                logger.info(f"Pitch generation {pitch_gen_id} approved and marked send-ready.")

                # 2. Find and update the associated review task
                review_task_query = """
                SELECT review_task_id FROM review_tasks
                WHERE task_type = 'pitch_review' AND related_id = $1 AND status = 'pending'
                LIMIT 1;
                """
                pending_review_task = await conn.fetchrow(review_task_query, pitch_gen_id)

                if pending_review_task:
                    review_task_id = pending_review_task['review_task_id']
                    await review_tasks.update_review_task_status_in_db(
                        review_task_id,
                        'completed',
                        notes=f"Pitch approved by {reviewer_id or 'system'}",
                        completed_by=approved_by  # Audit trail
                    )
                    logger.info(f"Associated review task {review_task_id} marked as completed.")
                else:
                    logger.warning(f"No pending pitch_review task found for pitch_gen_id {pitch_gen_id}.")

                # 3. Update the corresponding pitch record's approval status
                # This assumes a pitch record already exists linked to this pitch_gen_id
                # CRITICAL: Only set to 'ready_to_send' for initial pitches (sequence_number = 1)
                # Follow-ups should be set to 'approved' and will be scheduled when previous pitch sends
                pitch_record_query = """
                UPDATE pitches p
                SET client_approval_status = 'approved',
                    pitch_state = CASE
                        WHEN pg.sequence_number = 1 THEN 'ready_to_send'
                        ELSE 'approved'
                    END
                FROM pitch_generations pg
                WHERE p.pitch_gen_id = $1 AND pg.pitch_gen_id = $1
                RETURNING p.pitch_id, pg.sequence_number, p.pitch_state;
                """
                updated_pitch_record = await conn.fetchrow(pitch_record_query, pitch_gen_id)
                if updated_pitch_record:
                    pitch_state = updated_pitch_record['pitch_state']
                    sequence = updated_pitch_record['sequence_number']
                    if pitch_state == 'ready_to_send':
                        logger.info(f"Associated pitch record {updated_pitch_record['pitch_id']} (seq {sequence}) updated to 'approved' and 'ready_to_send' (initial pitch).")
                    else:
                        logger.info(f"Associated pitch record {updated_pitch_record['pitch_id']} (seq {sequence}) updated to 'approved' (follow-up will be scheduled).")
                else:
                    logger.warning(f"No associated pitch record found for pitch_gen_id {pitch_gen_id} to update approval status.")

                return updated_pitch_gen_dict

            except Exception as e:
                logger.exception(f"Error approving pitch generation {pitch_gen_id}: {e}")
                raise

async def get_all_pitch_generations_from_db(skip: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
    query = "SELECT * FROM pitch_generations ORDER BY generated_at DESC OFFSET $1 LIMIT $2;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, skip, limit)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching all pitch generations: {e}")
            raise

async def get_pitch_generations_by_match(match_id: int) -> List[Dict[str, Any]]:
    """Get all pitch generations for a specific match, ordered by sequence number."""
    query = """
    SELECT * FROM pitch_generations 
    WHERE match_id = $1 
    ORDER BY sequence_number ASC, generated_at ASC;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, match_id)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching pitch generations for match {match_id}: {e}")
            raise

async def get_pitch_generation_by_match_and_type(match_id: int, pitch_type: str) -> Optional[Dict[str, Any]]:
    """Get a specific pitch generation by match and type."""
    query = """
    SELECT * FROM pitch_generations 
    WHERE match_id = $1 AND pitch_type = $2
    LIMIT 1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, match_id, pitch_type)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch generation for match {match_id} and type {pitch_type}: {e}")
            raise

async def get_next_sequence_number(match_id: int) -> int:
    """Get the next sequence number for a match's pitches."""
    query = """
    SELECT COALESCE(MAX(sequence_number), 0) + 1 as next_seq
    FROM pitch_generations 
    WHERE match_id = $1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, match_id)
            return row['next_seq'] if row else 1
        except Exception as e:
            logger.exception(f"Error getting next sequence number for match {match_id}: {e}")
            raise

async def get_pitch_generation_by_match_and_sequence(match_id: int, sequence_number: int) -> Optional[Dict[str, Any]]:
    """Get a specific pitch generation by match and sequence number."""
    query = """
    SELECT * FROM pitch_generations
    WHERE match_id = $1 AND sequence_number = $2
    LIMIT 1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, match_id, sequence_number)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pitch generation for match {match_id} and sequence {sequence_number}: {e}")
            raise

async def get_pitch_generations_by_campaign_and_type(
    campaign_id: uuid.UUID,
    pitch_type: str,
    exclude_manual: bool = True,
    only_without_children: bool = False
) -> List[Dict[str, Any]]:
    """
    Get all pitch generations for a campaign filtered by pitch type.

    Args:
        campaign_id: The campaign UUID
        pitch_type: The pitch type to filter by (e.g., 'initial', 'follow_up_1')
        exclude_manual: If True, exclude manually created pitches (only AI-generated)
        only_without_children: If True, only return pitches that:
                               - Have no follow-ups yet (no other pitch_generations have them as parent_pitch_gen_id)
                               - Are NOT in a match where any pitch has been sent, scheduled, or replied to
                               This is useful for bulk follow-up generation to only process matches in pre-approval phase

    Returns:
        List of pitch generation records ordered by match_id and sequence_number
    """
    if only_without_children:
        # Optimized query that excludes pitches which already have follow-ups
        # Also excludes matches where ANY pitch has been sent, scheduled, or replied to
        # This ensures bulk generation only works on matches in pre-approval phase
        if exclude_manual:
            query = """
            SELECT pg.* FROM pitch_generations pg
            LEFT JOIN pitch_generations children
                ON pg.pitch_gen_id = children.parent_pitch_gen_id
            LEFT JOIN pitches p
                ON pg.pitch_gen_id = p.pitch_gen_id
            WHERE pg.campaign_id = $1
              AND pg.pitch_type = $2
              AND (pg.ai_model_used IS NOT NULL AND pg.ai_model_used != 'manual')
              AND children.pitch_gen_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM pitches p2
                  JOIN pitch_generations pg2 ON p2.pitch_gen_id = pg2.pitch_gen_id
                  WHERE pg2.match_id = pg.match_id
                    AND (
                        p2.pitch_state IN ('sent', 'scheduled', 'opened', 'clicked', 'replied')
                        OR p2.reply_bool = TRUE
                    )
              )
            ORDER BY pg.match_id, pg.sequence_number ASC;
            """
        else:
            query = """
            SELECT pg.* FROM pitch_generations pg
            LEFT JOIN pitch_generations children
                ON pg.pitch_gen_id = children.parent_pitch_gen_id
            LEFT JOIN pitches p
                ON pg.pitch_gen_id = p.pitch_gen_id
            WHERE pg.campaign_id = $1
              AND pg.pitch_type = $2
              AND children.pitch_gen_id IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM pitches p2
                  JOIN pitch_generations pg2 ON p2.pitch_gen_id = pg2.pitch_gen_id
                  WHERE pg2.match_id = pg.match_id
                    AND (
                        p2.pitch_state IN ('sent', 'scheduled', 'opened', 'clicked', 'replied')
                        OR p2.reply_bool = TRUE
                    )
              )
            ORDER BY pg.match_id, pg.sequence_number ASC;
            """
    else:
        # Original query - fetch all pitches of the specified type
        if exclude_manual:
            query = """
            SELECT * FROM pitch_generations
            WHERE campaign_id = $1
              AND pitch_type = $2
              AND (ai_model_used IS NOT NULL AND ai_model_used != 'manual')
            ORDER BY match_id, sequence_number ASC;
            """
        else:
            query = """
            SELECT * FROM pitch_generations
            WHERE campaign_id = $1
              AND pitch_type = $2
            ORDER BY match_id, sequence_number ASC;
            """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, campaign_id, pitch_type)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching pitch generations for campaign {campaign_id} and type {pitch_type}: {e}")
            raise