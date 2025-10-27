import logging
from typing import Any, Dict, Optional, List
from datetime import datetime

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import match_suggestions # For process_match_suggestion_approval

logger = logging.getLogger(__name__)

async def create_review_task_in_db(task_data: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Creates a new review task in the database.

    Args:
        task_data: Dictionary containing review task data
        created_by: person_id of the user who created this task (for audit trail)
    """
    query = """
    INSERT INTO review_tasks (
        task_type, related_id, campaign_id, assigned_to, status, notes, reject_reason, created_by
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                task_data['task_type'],
                task_data['related_id'],
                task_data.get('campaign_id'), # campaign_id can be None for other task types potentially
                task_data.get('assigned_to'),
                task_data.get('status', 'pending'), # Default status if not provided
                task_data.get('notes'),
                task_data.get('reject_reason'),
                created_by  # $8 - Audit trail
            )
            if row:
                logger.info(f"ReviewTask created for type '{row['task_type']}' related_id {row['related_id']}")
                return dict(row)
            return None
        except Exception as e:
            logger.exception(f"Error creating ReviewTask in DB: {e}")
            raise

async def update_review_task_status_in_db(review_task_id: int, status: str, notes: Optional[str] = None, reject_reason: Optional[str] = None, completed_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Updates the status and completed_at timestamp of a review task. Optionally updates notes and reject_reason.

    Args:
        review_task_id: The ID of the review task to update
        status: New status for the task
        notes: Optional notes about the update
        reject_reason: Optional reason for rejection
        completed_by: person_id of the user who completed this task (for audit trail)
    """
    set_clauses = ["status = $1", "completed_at = NOW()"]
    values = [status]
    idx = 2 # Start parameter index from $2

    if notes is not None:
        set_clauses.append(f"notes = ${idx}")
        values.append(notes)
        idx += 1

    if reject_reason is not None:
        set_clauses.append(f"reject_reason = ${idx}")
        values.append(reject_reason)
        idx += 1

    if completed_by is not None:
        set_clauses.append(f"completed_by = ${idx}")
        values.append(completed_by)
        idx += 1

    query = f"""
    UPDATE review_tasks
    SET {', '.join(set_clauses)}
    WHERE review_task_id = ${idx}
    RETURNING *;
    """
    values.append(review_task_id)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            if row:
                logger.info(f"ReviewTask ID {review_task_id} updated to status '{status}'.")
                return dict(row)
            logger.warning(f"ReviewTask ID {review_task_id} not found for update.")
            return None
        except Exception as e:
            logger.exception(f"Error updating ReviewTask ID {review_task_id}: {e}")
            raise

async def get_review_task_by_id_from_db(review_task_id: int) -> Optional[Dict[str, Any]]:
    """Fetches a review task by its ID."""
    query = "SELECT * FROM review_tasks WHERE review_task_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, review_task_id)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching ReviewTask by ID {review_task_id}: {e}")
            raise

async def process_match_suggestion_approval(review_task_id: int, new_status: str, approver_notes: Optional[str] = None, reject_reason: Optional[str] = None, completed_by: Optional[int] = None) -> bool:
    """
    Processes the approval/rejection of a review task, specifically handling match_suggestion approvals.

    Args:
        review_task_id: The ID of the review task to process
        new_status: New status for the task
        approver_notes: Optional notes from the approver
        reject_reason: Optional reason for rejection
        completed_by: person_id of the user who completed this task (for audit trail)
    """

    # Step 1: Fetch the review task to get its details (like task_type and related_id)
    review_task = await get_review_task_by_id_from_db(review_task_id)
    if not review_task:
        logger.error(f"ReviewTask ID {review_task_id} not found. Cannot process approval.")
        return False

    # Step 2: Update the review task itself, including reject_reason if status is 'rejected'
    updated_review_task = await update_review_task_status_in_db(review_task_id, new_status, approver_notes, reject_reason, completed_by)
    if not updated_review_task:
        logger.error(f"Failed to update ReviewTask ID {review_task_id}. Aborting further processing.")
        return False

    logger.info(f"ReviewTask ID {review_task_id} status updated to '{new_status}'.")

    # Step 3: If the task was a 'match_suggestion' and it was 'approved', update the match_suggestion table
    if review_task.get('task_type') == 'match_suggestion' and new_status == 'approved':
        related_match_id = review_task.get('related_id')
        if related_match_id is None:
            logger.error(f"ReviewTask ID {review_task_id} is a match_suggestion but has no related_id. Cannot approve match.")
            return False # Or raise an error for data inconsistency
        
        # This calls a function in match_suggestions.py, which is correct.
        approved_match = await match_suggestions.approve_match_and_create_pitch_task(related_match_id)
        if not approved_match:
            logger.error(f"Failed to approve MatchSuggestion ID {related_match_id} linked to ReviewTask ID {review_task_id}.")
            # Potentially consider rolling back the review_task update or setting its status to an error state
            return False
        logger.info(f"Successfully approved MatchSuggestion ID {related_match_id} as part of ReviewTask ID {review_task_id} approval.")
    
    elif review_task.get('task_type') == 'match_suggestion' and new_status == 'rejected':
        related_match_id = review_task.get('related_id')
        if related_match_id:
             # Example: update match_suggestions.status to 'rejected'
             # await match_suggestions.update_match_suggestion_in_db(related_match_id, {'status': 'rejected', 'client_approved': False})
             logger.info(f"MatchSuggestion ID {related_match_id} (from ReviewTask {review_task_id}) was marked as '{new_status}'. Additional logic for match_suggestions update can be added here.")
        else:
            logger.warning(f"ReviewTask ID {review_task_id} (match_suggestion) was rejected but has no related_id.")

    return True

async def get_all_review_tasks_paginated(
    page: int = 1,
    size: int = 20,
    task_type: Optional[str] = None,
    status: Optional[str] = None,
    assigned_to_id: Optional[int] = None,
    campaign_id: Optional[str] = None,
    media_name: Optional[str] = None
) -> tuple[List[Dict[str, Any]], int]:
    """
    Fetches review tasks with filtering, pagination, and enrichment for pitch_review tasks.

    IMPORTANT: For pitch_review tasks, this ensures ALL pitch generations in a sequence are returned together.
    The 'size' parameter limits the number of unique MATCHES, not individual tasks.
    This prevents returning incomplete pitch sequences (e.g., sequence 2 and 3 without sequence 1).

    Args:
        media_name: Optional filter for podcast/media name (case-insensitive partial match)
    """
    offset = (page - 1) * size

    select_clauses = [
        "rt.*",
        "c.campaign_name",
        "p.full_name AS client_name",
        "COALESCE(m_pitch.name, m_match.name) AS media_name",
        # Pitch review fields
        "pg.draft_text",
        "pg.parent_pitch_gen_id AS parent_pitch_gen_id",
        "pg.sequence_number",
        "pch.subject_line",
        "pg.media_id AS pitch_media_id",
        # Match suggestion AI fields (for match_suggestion tasks)
        "ms.match_id",
        "ms.ai_reasoning",
        "ms.vetting_score",
        "ms.vetting_reasoning",
        "ms.vetting_checklist",
        "ms.match_score",
        "ms.media_id AS match_media_id",
        # Match ID for pitch_review tasks (find the related match through campaign and media)
        "ms_pitch.match_id AS pitch_match_id"
    ]

    joins = [
        "LEFT JOIN campaigns c ON rt.campaign_id = c.campaign_id",
        "LEFT JOIN people p ON c.person_id = p.person_id",
        "LEFT JOIN pitch_generations pg ON rt.task_type = 'pitch_review' AND rt.related_id = pg.pitch_gen_id",
        "LEFT JOIN pitches pch ON pg.pitch_gen_id = pch.pitch_gen_id",
        "LEFT JOIN media m_pitch ON pg.media_id = m_pitch.media_id",
        "LEFT JOIN match_suggestions ms_pitch ON rt.task_type = 'pitch_review' AND pg.campaign_id = ms_pitch.campaign_id AND pg.media_id = ms_pitch.media_id",
        "LEFT JOIN match_suggestions ms ON rt.task_type = 'match_suggestion' AND rt.related_id = ms.match_id",
        "LEFT JOIN media m_match ON ms.media_id = m_match.media_id"
    ]

    conditions = []
    params = []
    param_idx = 1

    if task_type:
        conditions.append(f"rt.task_type = ${param_idx}")
        params.append(task_type)
        param_idx += 1
    if status:
        conditions.append(f"rt.status = ${param_idx}")
        params.append(status)
        param_idx += 1
    if assigned_to_id is not None:
        conditions.append(f"rt.assigned_to = ${param_idx}")
        params.append(assigned_to_id)
        param_idx += 1
    if campaign_id:
        conditions.append(f"rt.campaign_id = ${param_idx}")
        params.append(campaign_id)
        param_idx += 1
    if media_name:
        # Case-insensitive partial match for media name (works for both match and pitch tasks)
        conditions.append(f"COALESCE(m_pitch.name, m_match.name) ILIKE ${param_idx}")
        params.append(f"%{media_name}%")
        param_idx += 1

    where_clause = " AND ".join(conditions) if conditions else "1=1"

    # NEW QUERY STRATEGY: Use CTE to get top N matches, then fetch ALL tasks for those matches
    # This ensures complete pitch sequences are returned (sequence 1, 2, 3 all together)
    query_string = f"""
    WITH top_matches AS (
        -- Get the top N unique matches by vetting score
        SELECT
            COALESCE(ms.match_id, ms_pitch.match_id) AS match_id,
            MAX(COALESCE(ms.vetting_score, ms.match_score, 0)) AS max_score,
            MIN(rt.created_at) AS first_created_at
        FROM review_tasks rt
        LEFT JOIN campaigns c ON rt.campaign_id = c.campaign_id
        LEFT JOIN people p ON c.person_id = p.person_id
        LEFT JOIN pitch_generations pg ON rt.task_type = 'pitch_review' AND rt.related_id = pg.pitch_gen_id
        LEFT JOIN match_suggestions ms_pitch ON rt.task_type = 'pitch_review' AND pg.campaign_id = ms_pitch.campaign_id AND pg.media_id = ms_pitch.media_id
        LEFT JOIN match_suggestions ms ON rt.task_type = 'match_suggestion' AND rt.related_id = ms.match_id
        WHERE {where_clause}
            AND COALESCE(ms.match_id, ms_pitch.match_id) IS NOT NULL
        GROUP BY COALESCE(ms.match_id, ms_pitch.match_id)
        ORDER BY max_score DESC, first_created_at DESC
        LIMIT ${param_idx} OFFSET ${param_idx + 1}
    )
    SELECT {', '.join(select_clauses)}
    FROM review_tasks rt
    {' '.join(joins)}
    INNER JOIN top_matches tm ON (
        (rt.task_type = 'match_suggestion' AND ms.match_id = tm.match_id)
        OR
        (rt.task_type = 'pitch_review' AND ms_pitch.match_id = tm.match_id)
    )
    WHERE {where_clause}
    ORDER BY tm.max_score DESC, COALESCE(ms.match_id, ms_pitch.match_id), pg.sequence_number NULLS LAST;
    """
    params_for_query = params + [size, offset]

    count_query_string = f"""
    SELECT COUNT(DISTINCT COALESCE(ms.match_id, ms_pitch.match_id)) AS total
    FROM review_tasks rt
    {' '.join(joins)}
    WHERE {where_clause}
        AND COALESCE(ms.match_id, ms_pitch.match_id) IS NOT NULL;
    """
    params_for_count = params

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query_string, *params_for_query)
            total_record = await conn.fetchrow(count_query_string, *params_for_count)
            total = total_record['total'] if total_record else 0

            results = []
            for row in rows:
                r = dict(row)
                if r.get('task_type') == 'pitch_review':
                    r['pitch_gen_id'] = r.get('related_id')
                    r['media_id'] = r.get('pitch_media_id')
                    r['match_id'] = r.get('pitch_match_id')
                    r['parent_pitch_gen_id'] = r.get('parent_pitch_gen_id')
                    r['sequence_number'] = r.get('sequence_number')
                elif r.get('task_type') == 'match_suggestion':
                    r['media_id'] = r.get('match_media_id')
                results.append(r)

            logger.info(f"Fetched {len(results)} review tasks for {total} unique matches (page {page}, size {size})")
            return results, total
        except Exception as e:
            logger.exception(f"Error fetching paginated and enriched review tasks: {e}")
            return [], 0

async def count_review_tasks_by_status(status: str, person_id: Optional[int] = None, plan_type: Optional[str] = None) -> int:
    """Counts review tasks by status, optionally filtered by person_id (via campaign) and plan_type."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            base_query = "SELECT COUNT(rt.*) FROM review_tasks rt"
            params = [status]
            conditions = [f"rt.status = $1"]
            campaigns_joined = False

            if person_id is not None:
                base_query += " JOIN campaigns c ON rt.campaign_id = c.campaign_id"
                campaigns_joined = True
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                if not campaigns_joined:
                    base_query += " JOIN campaigns c ON rt.campaign_id = c.campaign_id"
                    campaigns_joined = True
                base_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            where_clause = "WHERE " + " AND ".join(conditions)
            query = f"{base_query} {where_clause};"

            count = await conn.fetchval(query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting review tasks (person_id: {person_id}, status: {status}, plan_type: {plan_type}): {e}")
            return 0

async def get_pending_review_task_by_related_id_and_type(
    related_id: int,
    task_type: str
) -> Optional[Dict[str, Any]]:
    """Fetches a PENDING review task by its related_id and task_type."""
    query = """
    SELECT *
    FROM review_tasks
    WHERE related_id = $1 AND task_type = $2 AND status = 'pending'
    LIMIT 1;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, related_id, task_type)
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error fetching pending review task by related_id {related_id} and type {task_type}: {e}")
            return None

async def complete_review_tasks_for_match(match_id: int, completion_notes: str = None) -> bool:
    """Complete all pending review tasks for a specific match."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            query_string = """
            UPDATE review_tasks 
            SET status = 'completed', 
                notes = COALESCE($2, notes),
                completed_at = NOW()
            WHERE related_id = $1 
            AND task_type IN ('match_suggestion', 'match_suggestion_vetting')
            AND status = 'pending'
            RETURNING review_task_id;
            """
            results = await conn.fetch(query_string, match_id, completion_notes)
            completed_count = len(results)
            
            if completed_count > 0:
                logger.info(f"Completed {completed_count} review tasks for match {match_id}")
                return True
            else:
                logger.debug(f"No pending review tasks found for match {match_id}")
                return False
                
        except Exception as e:
            logger.error(f"Error completing review tasks for match {match_id}: {e}")
            return False

async def bulk_process_match_suggestion_approvals(
    review_task_ids: List[int],
    new_status: str,
    approver_notes: Optional[str] = None,
    reject_reason: Optional[str] = None,
    completed_by: Optional[int] = None
) -> Dict[str, Any]:
    """
    Process bulk approval/rejection of multiple review tasks.

    Args:
        review_task_ids: List of review task IDs to process
        new_status: 'approved' or 'rejected'
        approver_notes: Optional notes from the approver
        reject_reason: Optional reason for rejection
        completed_by: person_id of the user who completed these tasks (for audit trail)

    Returns:
        Dict with results including successful, failed, and details
    """
    pool = await get_db_pool()
    results = {
        "total": len(review_task_ids),
        "successful": [],
        "failed": [],
        "details": []
    }
    
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                for review_task_id in review_task_ids:
                    try:
                        # Fetch the review task details
                        review_task = await get_review_task_by_id_from_db(review_task_id)
                        if not review_task:
                            results["failed"].append(review_task_id)
                            results["details"].append({
                                "review_task_id": review_task_id,
                                "status": "failed",
                                "error": "Review task not found"
                            })
                            continue
                        
                        # Only process pending tasks
                        if review_task.get('status') != 'pending':
                            results["failed"].append(review_task_id)
                            results["details"].append({
                                "review_task_id": review_task_id,
                                "status": "failed",
                                "error": f"Task is not pending (current status: {review_task.get('status')})"
                            })
                            continue
                        
                        # Update the review task status
                        updated_task = await update_review_task_status_in_db(
                            review_task_id,
                            new_status,
                            approver_notes,
                            reject_reason,
                            completed_by  # Audit trail
                        )
                        
                        if not updated_task:
                            results["failed"].append(review_task_id)
                            results["details"].append({
                                "review_task_id": review_task_id,
                                "status": "failed",
                                "error": "Failed to update review task"
                            })
                            continue
                        
                        # Handle match_suggestion specific logic
                        if review_task.get('task_type') == 'match_suggestion' and new_status == 'approved':
                            related_match_id = review_task.get('related_id')
                            if related_match_id:
                                # Approve the match and create pitch task
                                approved_match = await match_suggestions.approve_match_and_create_pitch_task(related_match_id)
                                if approved_match:
                                    results["successful"].append(review_task_id)
                                    results["details"].append({
                                        "review_task_id": review_task_id,
                                        "status": "success",
                                        "match_id": related_match_id,
                                        "action": "approved_and_pitch_task_created"
                                    })
                                else:
                                    # Rollback this specific task if match approval failed
                                    await update_review_task_status_in_db(review_task_id, 'pending', None, None)
                                    results["failed"].append(review_task_id)
                                    results["details"].append({
                                        "review_task_id": review_task_id,
                                        "status": "failed",
                                        "error": "Failed to approve match suggestion"
                                    })
                            else:
                                results["failed"].append(review_task_id)
                                results["details"].append({
                                    "review_task_id": review_task_id,
                                    "status": "failed",
                                    "error": "No related match ID found"
                                })
                        else:
                            # For rejections or other task types
                            results["successful"].append(review_task_id)
                            results["details"].append({
                                "review_task_id": review_task_id,
                                "status": "success",
                                "action": new_status
                            })
                    
                    except Exception as e:
                        logger.error(f"Error processing review task {review_task_id}: {e}")
                        results["failed"].append(review_task_id)
                        results["details"].append({
                            "review_task_id": review_task_id,
                            "status": "failed",
                            "error": str(e)
                        })
                
                logger.info(f"Bulk approval completed: {len(results['successful'])} successful, {len(results['failed'])} failed")
                return results
                
            except Exception as e:
                logger.error(f"Transaction error in bulk approval: {e}")
                raise

async def get_review_task_stats(
    task_type: Optional[str] = None,
    campaign_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Get aggregated statistics for review tasks - lightweight query without fetching full records.

    This is MUCH more efficient than fetching all tasks and counting in Python.
    Uses SQL COUNT and GROUP BY for optimal performance.

    Args:
        task_type: Optional filter by task type (match_suggestion, pitch_review)
        campaign_id: Optional filter by campaign ID

    Returns:
        Dictionary with counts by status and task type
    """
    pool = await get_db_pool()

    # Build WHERE clause for filters
    conditions = []
    params = []
    param_idx = 1

    if task_type:
        conditions.append(f"task_type = ${param_idx}")
        params.append(task_type)
        param_idx += 1

    if campaign_id:
        conditions.append(f"campaign_id = ${param_idx}")
        params.append(campaign_id)
        param_idx += 1

    where_clause = " AND ".join(conditions) if conditions else "1=1"

    # Aggregation query - counts by status and task_type
    query = f"""
    SELECT
        COUNT(*) as total,
        COUNT(*) FILTER (WHERE status = 'pending') as pending,
        COUNT(*) FILTER (WHERE status = 'approved') as approved,
        COUNT(*) FILTER (WHERE status = 'rejected') as rejected,
        COUNT(*) FILTER (WHERE status IN ('approved', 'rejected', 'completed')) as completed,
        COUNT(*) FILTER (WHERE task_type = 'match_suggestion') as match_suggestion_total,
        COUNT(*) FILTER (WHERE task_type = 'pitch_review') as pitch_review_total
    FROM review_tasks
    WHERE {where_clause};
    """

    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *params)

            stats = {
                "total": row['total'] or 0,
                "pending": row['pending'] or 0,
                "approved": row['approved'] or 0,
                "rejected": row['rejected'] or 0,
                "completed": row['completed'] or 0,
                "match_suggestion_total": row['match_suggestion_total'] or 0,
                "pitch_review_total": row['pitch_review_total'] or 0,
                "campaign_id": campaign_id,
                "campaign_name": None
            }

            # If filtered by campaign, get campaign name
            if campaign_id:
                campaign_query = "SELECT campaign_name FROM campaigns WHERE campaign_id = $1"
                campaign_row = await conn.fetchrow(campaign_query, campaign_id)
                if campaign_row:
                    stats["campaign_name"] = campaign_row['campaign_name']

            logger.info(f"Review task stats: {stats['total']} total ({stats['pending']} pending, {stats['approved']} approved, {stats['rejected']} rejected)")
            return stats

        except Exception as e:
            logger.exception(f"Error fetching review task stats: {e}")
            # Return zeros on error rather than failing
            return {
                "total": 0,
                "pending": 0,
                "approved": 0,
                "rejected": 0,
                "completed": 0,
                "match_suggestion_total": 0,
                "pitch_review_total": 0,
                "campaign_id": campaign_id,
                "campaign_name": None
            }
