"""
Database queries for contact form submissions
"""

import logging
import json
from typing import Dict, Any, Optional, List
from podcast_outreach.database.connection import get_db_pool
import asyncpg

logger = logging.getLogger(__name__)


async def create_contact_submission(submission_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Create a new contact form submission

    Args:
        submission_data: Dictionary containing name, email, category, subject, message

    Returns:
        Dictionary with created submission data including id, or None if failed
    """
    query = """
    INSERT INTO contact_submissions (name, email, category, subject, message, metadata)
    VALUES ($1, $2, $3, $4, $5, $6)
    RETURNING id, name, email, category, subject, message, created_at, status, metadata;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Convert metadata dict to JSON string for JSONB column
            metadata_json = json.dumps(submission_data.get('metadata', {}))

            row = await conn.fetchrow(
                query,
                submission_data['name'],
                submission_data['email'],
                submission_data['category'],
                submission_data['subject'],
                submission_data['message'],
                metadata_json
            )
            logger.info(f"Contact submission created: {submission_data['email']} - {submission_data['category']}")
            return dict(row)
        except Exception as e:
            logger.exception(f"Error creating contact submission: {e}")
            raise


async def get_contact_submission_by_id(submission_id: int) -> Optional[Dict[str, Any]]:
    """
    Get a contact submission by ID

    Args:
        submission_id: The submission ID

    Returns:
        Dictionary with submission data or None if not found
    """
    query = """
    SELECT id, name, email, category, subject, message, created_at, status, metadata, updated_at
    FROM contact_submissions
    WHERE id = $1;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, submission_id)
            if row:
                return dict(row)
            return None
        except Exception as e:
            logger.exception(f"Error fetching contact submission {submission_id}: {e}")
            raise


async def get_contact_submissions(
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0
) -> List[Dict[str, Any]]:
    """
    Get contact submissions with optional filtering

    Args:
        status: Filter by status (new, in_progress, resolved, closed)
        limit: Maximum number of results
        offset: Number of results to skip

    Returns:
        List of submission dictionaries
    """
    if status:
        query = """
        SELECT id, name, email, category, subject, message, created_at, status, metadata, updated_at
        FROM contact_submissions
        WHERE status = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3;
        """
        params = (status, limit, offset)
    else:
        query = """
        SELECT id, name, email, category, subject, message, created_at, status, metadata, updated_at
        FROM contact_submissions
        ORDER BY created_at DESC
        LIMIT $1 OFFSET $2;
        """
        params = (limit, offset)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching contact submissions: {e}")
            raise


async def update_contact_submission_status(
    submission_id: int,
    new_status: str
) -> Optional[Dict[str, Any]]:
    """
    Update the status of a contact submission

    Args:
        submission_id: The submission ID
        new_status: New status (new, in_progress, resolved, closed)

    Returns:
        Updated submission dictionary or None if not found
    """
    query = """
    UPDATE contact_submissions
    SET status = $1, updated_at = NOW()
    WHERE id = $2
    RETURNING id, name, email, category, subject, message, created_at, status, metadata, updated_at;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, new_status, submission_id)
            if row:
                logger.info(f"Contact submission {submission_id} status updated to {new_status}")
                return dict(row)
            return None
        except Exception as e:
            logger.exception(f"Error updating contact submission {submission_id}: {e}")
            raise


async def get_submissions_count_by_status() -> Dict[str, int]:
    """
    Get count of submissions grouped by status

    Returns:
        Dictionary mapping status to count
    """
    query = """
    SELECT status, COUNT(*) as count
    FROM contact_submissions
    GROUP BY status;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query)
            return {row['status']: row['count'] for row in rows}
        except Exception as e:
            logger.exception(f"Error getting submission counts: {e}")
            raise
