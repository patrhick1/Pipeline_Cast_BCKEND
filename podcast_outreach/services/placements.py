# podcast_outreach/services/placements.py

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import placements as placement_queries

logger = logging.getLogger(__name__)

class PlacementService:
    """
    Service for managing placements.
    """

    async def create_placement(self, placement_data: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Creates a new placement and a corresponding status history record.

        Args:
            placement_data: Dictionary containing placement data
            created_by: person_id of the user who created this placement (for audit trail)
        """
        try:
            # Create the placement
            created_placement = await placement_queries.create_placement_in_db(placement_data, created_by=created_by)
            if not created_placement:
                return None

            # Create the initial status history record
            await self.create_status_history(
                placement_id=created_placement['placement_id'],
                old_status=None,
                new_status=created_placement['current_status'],
                changed_by="system"
            )

            return created_placement
        except Exception as e:
            logger.exception(f"Error creating placement: {e}")
            return None

    async def update_placement_status(self, placement_id: int, new_status: str, changed_by: Optional[str] = "system", updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Updates the status of a placement and creates a status history record.

        Args:
            placement_id: The placement ID to update
            new_status: The new status value
            changed_by: Username/identifier (legacy parameter)
            updated_by: person_id of the user who updated this placement (for audit trail)
        """
        try:
            # Get the current placement to find the old status
            current_placement = await placement_queries.get_placement_by_id(placement_id)
            if not current_placement:
                return None

            old_status = current_placement.get('current_status')

            # Update the placement status
            update_data = {
                "current_status": new_status,
                "status_ts": datetime.now(timezone.utc)
            }
            updated_placement = await placement_queries.update_placement_in_db(placement_id, update_data, updated_by=updated_by)

            # Create the status history record
            await self.create_status_history(
                placement_id=placement_id,
                old_status=old_status,
                new_status=new_status,
                changed_by=changed_by
            )

            return updated_placement
        except Exception as e:
            logger.exception(f"Error updating placement status for placement {placement_id}: {e}")
            return None

    async def create_status_history(
        self,
        placement_id: int,
        old_status: Optional[str],
        new_status: str,
        changed_by: Optional[str] = None,
        person_id: Optional[int] = None
    ):
        """
        Creates a new status history record.

        Args:
            placement_id: The placement being updated
            old_status: Previous status value
            new_status: New status value
            changed_by: Username/identifier of who made the change (fallback)
            person_id: Person ID to fetch dashboard_username from people table (preferred)

        If person_id is provided, fetches dashboard_username from people table.
        Falls back to changed_by parameter, then "system" if neither provided.
        """
        # Resolve who made the change
        user_identifier = changed_by or "system"

        # If person_id provided, fetch dashboard_username from people table
        if person_id:
            try:
                from podcast_outreach.database.queries import people as people_queries
                person = await people_queries.get_person_by_id_from_db(person_id)
                if person:
                    # Prefer dashboard_username, fall back to email, then person_id
                    user_identifier = (
                        person.get("dashboard_username") or
                        person.get("email") or
                        f"user_{person_id}"
                    )
                    logger.debug(f"Resolved person_id {person_id} to user: {user_identifier}")
                else:
                    logger.warning(f"Person {person_id} not found, using fallback: {user_identifier}")
            except Exception as e:
                logger.warning(f"Error fetching person {person_id} for status history, using fallback: {e}")

        query = """
        INSERT INTO status_history (
            placement_id, old_status, new_status, changed_by, changed_at
        ) VALUES (
            $1, $2, $3, $4, $5
        );
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            try:
                await conn.execute(
                    query,
                    placement_id,
                    old_status,
                    new_status,
                    user_identifier,
                    datetime.now(timezone.utc)
                )
                logger.info(f"Status history created for placement {placement_id}: {old_status} -> {new_status} by {user_identifier}")
            except Exception as e:
                logger.exception(f"Error creating status history for placement {placement_id}: {e}")
                raise

# Singleton instance
placement_service = PlacementService()
