"""
Client API endpoints for viewing their own performance packages.

Clients can:
- View their current package progress
- View package history (archived packages)
"""

from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any, List, Optional
from pydantic import BaseModel
from datetime import datetime, timezone
import json
import logging

from podcast_outreach.api.dependencies import get_current_user
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/performance-packages",
    tags=["performance-packages"]
)


# Response Models
class PackageProgress(BaseModel):
    delivered: int
    guaranteed: int
    percentage: int


class CurrentPackage(BaseModel):
    active: bool
    progress: PackageProgress
    deadline: datetime
    days_remaining: int
    on_track: bool
    status: str
    amount_paid: int
    start_date: datetime
    refund_eligibility: str


class PlacementSummary(BaseModel):
    placement_id: int
    podcast_name: Optional[str]
    recorded_at: datetime


class PackageHistory(BaseModel):
    archived_at: datetime
    package_data: Dict[str, Any]


@router.get("/me", response_model=Optional[CurrentPackage])
async def get_my_performance_package(current_user: dict = Depends(get_current_user)):
    """
    Get current user's performance package progress.

    Returns null if user doesn't have a performance package.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            person_id = current_user['person_id']

            # Get client profile
            client = await conn.fetchrow("""
                SELECT
                    package_details,
                    performance_package_active,
                    payment_model
                FROM client_profiles
                WHERE person_id = $1
            """, person_id)

            if not client or not client['package_details']:
                return None

            package_details = client['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            # Check if package is active or recently completed
            if package_details.get('status') not in ['active', 'completed', 'expired']:
                return None

            delivered = package_details.get('placements_delivered', 0)
            guaranteed = package_details.get('placements_guaranteed', 5)
            deadline = datetime.fromisoformat(package_details.get('deadline'))
            start_date = datetime.fromisoformat(package_details.get('start_date'))

            # Calculate progress
            progress_pct = int((delivered / guaranteed) * 100) if guaranteed > 0 else 0
            days_remaining = max(0, (deadline - datetime.now(timezone.utc)).days)

            # Calculate if on track
            total_time = (deadline - start_date).total_seconds()
            elapsed_time = (datetime.now(timezone.utc) - start_date).total_seconds()
            time_progress = elapsed_time / total_time if total_time > 0 else 1.0
            delivery_progress = delivered / guaranteed if guaranteed > 0 else 0.0
            on_track = delivery_progress >= time_progress

            return CurrentPackage(
                active=client['performance_package_active'],
                progress=PackageProgress(
                    delivered=delivered,
                    guaranteed=guaranteed,
                    percentage=progress_pct
                ),
                deadline=deadline,
                days_remaining=days_remaining,
                on_track=on_track,
                status=package_details.get('status', 'active'),
                amount_paid=package_details.get('amount_paid', 0),
                start_date=start_date,
                refund_eligibility=package_details.get('refund_eligibility', 'none')
            )

        except Exception as e:
            logger.error(f"Error getting package for person_id {current_user['person_id']}: {e}")
            raise HTTPException(status_code=500, detail="Failed to retrieve package information")


@router.get("/me/placements", response_model=List[PlacementSummary])
async def get_my_recorded_placements(current_user: dict = Depends(get_current_user)):
    """
    Get list of recorded placements that count toward the performance package guarantee.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            person_id = current_user['person_id']

            # Get package details to find counted placement IDs
            client = await conn.fetchrow("""
                SELECT package_details FROM client_profiles WHERE person_id = $1
            """, person_id)

            if not client or not client['package_details']:
                return []

            package_details = client['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            counted_ids = package_details.get('counted_placement_ids', [])
            if not counted_ids:
                return []

            # Get placement details
            placements = await conn.fetch("""
                SELECT
                    p.placement_id,
                    m.name as podcast_name,
                    p.updated_at as recorded_at
                FROM placements p
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                LEFT JOIN media m ON p.media_id = m.media_id
                WHERE c.person_id = $1
                AND p.placement_id = ANY($2::int[])
                AND p.current_status = 'recorded'
                ORDER BY p.updated_at DESC
            """, person_id, counted_ids)

            return [
                PlacementSummary(
                    placement_id=p['placement_id'],
                    podcast_name=p['podcast_name'],
                    recorded_at=p['recorded_at']
                )
                for p in placements
            ]

        except Exception as e:
            logger.error(f"Error getting placements for person_id {current_user['person_id']}: {e}")
            raise HTTPException(status_code=500, detail="Failed to retrieve placements")


@router.get("/me/history", response_model=List[PackageHistory])
async def get_my_package_history(current_user: dict = Depends(get_current_user)):
    """
    Get history of archived performance packages (for repeat customers).
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            person_id = current_user['person_id']

            # Get current package to access history
            client = await conn.fetchrow("""
                SELECT package_details FROM client_profiles WHERE person_id = $1
            """, person_id)

            if not client or not client['package_details']:
                return []

            package_details = client['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            history = package_details.get('history', [])
            if not history:
                return []

            return [
                PackageHistory(
                    archived_at=datetime.fromisoformat(h['archived_at']),
                    package_data=h['package_data']
                )
                for h in history
            ]

        except Exception as e:
            logger.error(f"Error getting package history for person_id {current_user['person_id']}: {e}")
            raise HTTPException(status_code=500, detail="Failed to retrieve package history")
