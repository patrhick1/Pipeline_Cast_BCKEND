"""
Admin API endpoints for managing performance packages.

Admin and staff can:
- View all performance packages
- Create packages manually
- Update package details
- Process refunds
- Extend deadlines
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timedelta, timezone
import json
import logging

from podcast_outreach.api.dependencies import get_staff_user
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries.performance_packages import (
    create_performance_package_from_payment
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/admin/performance-packages",
    tags=["admin-performance-packages"],
    dependencies=[Depends(get_staff_user)]
)


# Request/Response Models
class PackageSummary(BaseModel):
    person_id: int
    email: str
    full_name: Optional[str]
    placements_delivered: int
    placements_guaranteed: int
    progress_percentage: int
    deadline: datetime
    days_remaining: int
    status: str  # active, completed, expired
    on_track: bool
    amount_paid: int
    refund_eligibility: str
    refund_amount_cents: int


class PackageDetail(BaseModel):
    person_id: int
    email: str
    full_name: Optional[str]
    package_details: Dict[str, Any]
    placements: List[Dict[str, Any]]
    plan_type: str
    weekly_match_allowance: int
    created_at: datetime


class CreatePackageRequest(BaseModel):
    email: str = Field(..., description="Client email address")
    amount_paid: int = Field(100000, description="Amount in cents (default: $1000)")
    placements_guaranteed: int = Field(5, description="Number of placements guaranteed")
    deadline_months: int = Field(6, description="Months until deadline")
    notes: Optional[str] = Field(None, description="Optional notes")


class UpdatePackageRequest(BaseModel):
    placements_delivered: Optional[int] = None
    deadline: Optional[datetime] = None
    notes: Optional[str] = None


class RefundRequest(BaseModel):
    refund_amount_cents: int = Field(..., description="Amount to refund in cents")
    reason: str = Field(..., description="Reason for refund")
    stripe_refund_id: Optional[str] = Field(None, description="Stripe refund ID if already processed")


@router.get("/", response_model=List[PackageSummary])
async def list_performance_packages(
    status: Optional[str] = Query(None, regex="^(active|completed|expired|all)$"),
    at_risk: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000)
):
    """
    List all performance packages with filtering and search.

    Query Parameters:
    - status: Filter by status (active, completed, expired, all)
    - at_risk: Filter packages that are at risk (not on track)
    - search: Search by email or name
    - skip: Pagination offset
    - limit: Max results
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Build query
            conditions = ["cp.performance_package_active = TRUE OR (cp.package_details->>'status') IN ('completed', 'expired')"]

            if status and status != 'all':
                if status == 'active':
                    conditions.append("cp.performance_package_active = TRUE")
                    conditions.append("(cp.package_details->>'status') = 'active'")
                else:
                    conditions.append(f"(cp.package_details->>'status') = '{status}'")

            if search:
                conditions.append(f"(LOWER(p.email) LIKE LOWER('%{search}%') OR LOWER(p.full_name) LIKE LOWER('%{search}%'))")

            where_clause = " AND ".join(conditions)

            query = f"""
                SELECT
                    cp.person_id,
                    p.email,
                    p.full_name,
                    cp.package_details,
                    cp.plan_type,
                    cp.performance_package_active
                FROM client_profiles cp
                JOIN people p ON cp.person_id = p.person_id
                WHERE {where_clause}
                ORDER BY (cp.package_details->>'deadline')::timestamptz ASC
                OFFSET $1 LIMIT $2
            """

            rows = await conn.fetch(query, skip, limit)

            packages = []
            for row in rows:
                package_details = row['package_details']
                if isinstance(package_details, str):
                    package_details = json.loads(package_details)

                delivered = package_details.get('placements_delivered', 0)
                guaranteed = package_details.get('placements_guaranteed', 5)
                deadline = datetime.fromisoformat(package_details.get('deadline'))
                start_date = datetime.fromisoformat(package_details.get('start_date'))

                # Calculate progress
                progress_pct = int((delivered / guaranteed) * 100) if guaranteed > 0 else 0
                days_remaining = (deadline - datetime.now(timezone.utc)).days

                # Calculate if on track
                total_time = (deadline - start_date).total_seconds()
                elapsed_time = (datetime.now(timezone.utc) - start_date).total_seconds()
                time_progress = elapsed_time / total_time if total_time > 0 else 1.0
                delivery_progress = delivered / guaranteed if guaranteed > 0 else 0.0
                on_track = delivery_progress >= time_progress

                # Filter by at_risk if requested
                if at_risk is not None:
                    if at_risk and on_track:
                        continue
                    if not at_risk and not on_track:
                        continue

                packages.append(PackageSummary(
                    person_id=row['person_id'],
                    email=row['email'],
                    full_name=row['full_name'],
                    placements_delivered=delivered,
                    placements_guaranteed=guaranteed,
                    progress_percentage=progress_pct,
                    deadline=deadline,
                    days_remaining=max(0, days_remaining),
                    status=package_details.get('status', 'active'),
                    on_track=on_track,
                    amount_paid=package_details.get('amount_paid', 0),
                    refund_eligibility=package_details.get('refund_eligibility', 'none'),
                    refund_amount_cents=package_details.get('refund_amount_cents', 0)
                ))

            return packages

        except Exception as e:
            logger.error(f"Error listing performance packages: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@router.get("/{person_id}", response_model=PackageDetail)
async def get_performance_package(person_id: int):
    """Get detailed information about a specific performance package."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Get client and package info
            client = await conn.fetchrow("""
                SELECT
                    cp.person_id,
                    p.email,
                    p.full_name,
                    cp.package_details,
                    cp.plan_type,
                    cp.weekly_match_allowance,
                    cp.created_at
                FROM client_profiles cp
                JOIN people p ON cp.person_id = p.person_id
                WHERE cp.person_id = $1
            """, person_id)

            if not client:
                raise HTTPException(status_code=404, detail="Client not found")

            package_details = client['package_details']
            if not package_details:
                raise HTTPException(status_code=404, detail="No performance package found for this client")

            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            # Get recorded placements for this client
            placements = await conn.fetch("""
                SELECT
                    p.placement_id,
                    p.current_status,
                    p.created_at,
                    p.updated_at,
                    m.name as podcast_name
                FROM placements p
                JOIN campaigns c ON p.campaign_id = c.campaign_id
                LEFT JOIN media m ON p.media_id = m.media_id
                WHERE c.person_id = $1
                AND p.current_status = 'recorded'
                AND p.placement_id = ANY($2::int[])
                ORDER BY p.updated_at DESC
            """, person_id, package_details.get('counted_placement_ids', []))

            placement_list = [dict(p) for p in placements]

            return PackageDetail(
                person_id=client['person_id'],
                email=client['email'],
                full_name=client['full_name'],
                package_details=package_details,
                placements=placement_list,
                plan_type=client['plan_type'],
                weekly_match_allowance=client['weekly_match_allowance'],
                created_at=client['created_at']
            )

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error getting performance package {person_id}: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@router.post("/", response_model=Dict[str, Any])
async def create_performance_package(
    request: CreatePackageRequest,
    admin_user: dict = Depends(get_staff_user)
):
    """
    Manually create a performance package for a client.
    Admin use only - typically when client pays outside Stripe webhook.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Find client by email
            person = await conn.fetchrow("""
                SELECT person_id, email, full_name FROM people WHERE LOWER(email) = LOWER($1)
            """, request.email)

            if not person:
                raise HTTPException(status_code=404, detail=f"Client not found: {request.email}")

            # Create package
            package_details = await create_performance_package_from_payment(
                conn=conn,
                person_id=person['person_id'],
                amount_paid=request.amount_paid,
                currency='usd',
                placements_guaranteed=request.placements_guaranteed,
                deadline_months=request.deadline_months,
                notes=request.notes or f"Manually created by admin {admin_user.get('person_id')}",
                created_by_admin=admin_user.get('person_id')
            )

            # Send Slack notification
            from podcast_outreach.services.slack_notification_service import get_slack_service
            slack_service = get_slack_service()
            if slack_service:
                await slack_service.send_message(
                    f"🎯 Performance Package Manually Created\n\n"
                    f"**Client:** {request.email}\n"
                    f"**Amount:** ${request.amount_paid/100:.2f}\n"
                    f"**Guarantee:** {request.placements_guaranteed} placements in {request.deadline_months} months\n"
                    f"**Created By:** Admin (person_id: {admin_user.get('person_id')})\n"
                    f"**Notes:** {request.notes or 'None'}"
                )

            logger.info(f"Manually created performance package for {request.email} by admin {admin_user.get('person_id')}")

            return {
                "success": True,
                "person_id": person['person_id'],
                "package_details": package_details
            }

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error creating performance package: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@router.patch("/{person_id}", response_model=Dict[str, str])
async def update_performance_package(
    person_id: int,
    request: UpdatePackageRequest,
    admin_user: dict = Depends(get_staff_user)
):
    """
    Update a performance package (adjust delivered count, extend deadline, add notes).
    Admin use only.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Get current package
            client = await conn.fetchrow("""
                SELECT package_details FROM client_profiles WHERE person_id = $1
            """, person_id)

            if not client or not client['package_details']:
                raise HTTPException(status_code=404, detail="Performance package not found")

            package_details = client['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            # Update fields
            if request.placements_delivered is not None:
                package_details['placements_delivered'] = request.placements_delivered

            if request.deadline:
                package_details['deadline'] = request.deadline.isoformat()

            if request.notes:
                existing_notes = package_details.get('notes', '')
                package_details['notes'] = f"{existing_notes}\n[Admin Update]: {request.notes}"

            # Save changes
            await conn.execute("""
                UPDATE client_profiles
                SET package_details = $1::jsonb, updated_at = NOW()
                WHERE person_id = $2
            """, json.dumps(package_details), person_id)

            logger.info(f"Admin {admin_user.get('person_id')} updated package for person_id {person_id}")

            return {"message": "Package updated successfully"}

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error updating performance package: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@router.post("/{person_id}/refund", response_model=Dict[str, str])
async def process_refund(
    person_id: int,
    request: RefundRequest,
    admin_user: dict = Depends(get_staff_user)
):
    """
    Record refund processing for a performance package.
    Note: This does NOT process the actual Stripe refund - that must be done separately.
    This only records that a refund was processed.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Get current package
            client = await conn.fetchrow("""
                SELECT package_details, email FROM client_profiles cp
                JOIN people p ON cp.person_id = p.person_id
                WHERE cp.person_id = $1
            """, person_id)

            if not client or not client['package_details']:
                raise HTTPException(status_code=404, detail="Performance package not found")

            package_details = client['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            # Record refund
            package_details['refund_processed_at'] = datetime.now(timezone.utc).isoformat()
            package_details['refund_stripe_id'] = request.stripe_refund_id
            package_details['refund_amount_cents'] = request.refund_amount_cents
            package_details['refund_reason'] = request.reason
            package_details['refund_processed_by_admin'] = admin_user.get('person_id')

            # Save changes
            await conn.execute("""
                UPDATE client_profiles
                SET package_details = $1::jsonb, updated_at = NOW()
                WHERE person_id = $2
            """, json.dumps(package_details), person_id)

            # Send Slack notification
            from podcast_outreach.services.slack_notification_service import get_slack_service
            slack_service = get_slack_service()
            if slack_service:
                await slack_service.send_message(
                    f"💰 Refund Processed\n\n"
                    f"**Client:** {client['email']}\n"
                    f"**Amount:** ${request.refund_amount_cents/100:.2f}\n"
                    f"**Reason:** {request.reason}\n"
                    f"**Stripe Refund ID:** {request.stripe_refund_id or 'Not provided'}\n"
                    f"**Processed By:** Admin (person_id: {admin_user.get('person_id')})"
                )

            logger.info(f"Recorded refund for person_id {person_id}: ${request.refund_amount_cents/100:.2f}")

            return {"message": "Refund recorded successfully"}

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error recording refund: {e}")
            raise HTTPException(status_code=500, detail=str(e))
