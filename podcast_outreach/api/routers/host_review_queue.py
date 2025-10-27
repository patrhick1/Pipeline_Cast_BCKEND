"""
API Router for Host Name Review Queue.

Provides endpoints for staff to review and approve AI-suggested host names
for media records that are blocked from vetting due to low confidence scores.
"""

import logging
from typing import Dict, Any, List, Optional
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel, Field

from podcast_outreach.database.queries import host_review_queue
from podcast_outreach.api.dependencies import get_staff_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/host-review-queue", tags=["host_review_queue"])


# --- Pydantic Models ---

class ApproveHostRequest(BaseModel):
    """Request model for approving AI-suggested host names."""
    approved_by_user_id: int = Field(..., description="ID of staff member approving")


class UpdateHostRequest(BaseModel):
    """Request model for manually updating host names."""
    host_names: str = Field(..., description="Comma-separated host names")
    updated_by_user_id: int = Field(..., description="ID of staff member updating")


# --- Endpoints ---

@router.get("/stats")
async def get_queue_statistics(
    current_user: Dict = Depends(get_staff_user)
):
    """
    Get overall statistics for the host review queue.

    Returns counts by plan type and total affected campaigns.

    **Requires**: Staff or admin role
    """
    try:
        stats = await host_review_queue.get_queue_stats()
        return {
            "success": True,
            "stats": stats
        }
    except Exception as e:
        logger.error(f"Error fetching queue stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/campaigns")
async def get_prioritized_campaign_list(
    plan_type: Optional[str] = Query(None, pattern="^(paid_premium|paid_basic|free)$"),
    limit: int = Query(100, ge=1, le=500),
    current_user: Dict = Depends(get_staff_user)
):
    """
    Get list of campaigns with stuck records, prioritized by plan type.

    Priority order:
    1. paid_premium campaigns (highest priority)
    2. paid_basic campaigns
    3. free campaigns (lowest priority)

    Within each tier, campaigns are sorted by number of stuck records (descending).

    **Query Parameters**:
    - plan_type: Optional filter for specific plan type
    - limit: Maximum campaigns to return (default 100, max 500)

    **Requires**: Staff or admin role
    """
    try:
        campaigns = await host_review_queue.get_prioritized_campaigns(
            plan_type_filter=plan_type,
            limit=limit
        )

        return {
            "success": True,
            "campaigns": campaigns,
            "total_count": len(campaigns)
        }
    except Exception as e:
        logger.error(f"Error fetching prioritized campaigns: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/campaigns/{campaign_id}/records")
async def get_campaign_review_records(
    campaign_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: Dict = Depends(get_staff_user)
):
    """
    Get detailed records for a specific campaign that need host name review.

    Returns media records with:
    - AI-suggested host names
    - Confidence scores
    - Evidence/source of suggestions
    - Recent episodes for context
    - Podcast metadata

    **Path Parameters**:
    - campaign_id: UUID of the campaign

    **Query Parameters**:
    - skip: Number of records to skip for pagination (default 0)
    - limit: Maximum records to return (default 50, max 200)

    **Requires**: Staff or admin role
    """
    try:
        # Validate and convert campaign_id to UUID
        try:
            campaign_uuid = UUID(campaign_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid campaign_id format")

        # Get total count for pagination
        total_count = await host_review_queue.get_campaign_review_count(campaign_uuid)

        # Get records
        records = await host_review_queue.get_campaign_review_records(
            campaign_id=campaign_uuid,
            skip=skip,
            limit=limit
        )

        return {
            "success": True,
            "campaign_id": campaign_id,
            "records": records,
            "pagination": {
                "skip": skip,
                "limit": limit,
                "total_count": total_count,
                "has_more": (skip + len(records)) < total_count
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching campaign records: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/approve/{media_id}")
async def approve_ai_suggestion(
    media_id: int,
    request: ApproveHostRequest,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Approve the AI-suggested host names for a media record.

    This action:
    1. Keeps the existing AI-suggested host names
    2. Sets confidence to 1.0 (perfect)
    3. Marks as 'manual_verified'
    4. Immediately makes the record eligible for vetting

    **Path Parameters**:
    - media_id: ID of the media record

    **Request Body**:
    - approved_by_user_id: ID of the staff member approving

    **Requires**: Staff or admin role
    """
    try:
        user_id = current_user["person_id"]

        # Check lock ownership before allowing update
        has_lock = await host_review_queue.check_lock_ownership(media_id, user_id)
        if not has_lock:
            raise HTTPException(
                status_code=409,
                detail="You do not own the lock on this record. Please reload to get the latest version."
            )

        result = await host_review_queue.approve_ai_host_suggestion(
            media_id=media_id,
            approved_by_user_id=request.approved_by_user_id
        )

        # Release the lock after successful update
        await host_review_queue.release_review_lock(media_id, user_id)

        # Broadcast completion event via WebSocket
        from podcast_outreach.services.events.notification_service import get_notification_service, NotificationData
        from datetime import datetime
        import uuid as uuid_lib

        notification_service = get_notification_service()
        await notification_service.broadcast_to_all(
            notification=NotificationData(
                id=str(uuid_lib.uuid4()),
                type="review_completed",
                title="Review Completed",
                message=f"{current_user['username']} approved host names for {result['podcast_name']}",
                data={
                    "media_id": media_id,
                    "action": "approved",
                    "completed_by": current_user['username']
                },
                timestamp=datetime.utcnow()
            )
        )

        return {
            "success": True,
            "message": f"AI host suggestion approved for {result['podcast_name']}",
            "data": result
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error approving AI suggestion for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/update/{media_id}")
async def update_host_names(
    media_id: int,
    request: UpdateHostRequest,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Manually update host names for a media record.

    This action:
    1. Replaces AI-suggested names with manual input
    2. Sets confidence to 1.0 (perfect)
    3. Marks as 'manual' source
    4. Immediately makes the record eligible for vetting

    **Path Parameters**:
    - media_id: ID of the media record

    **Request Body**:
    - host_names: Comma-separated list of host names
    - updated_by_user_id: ID of the staff member updating

    **Requires**: Staff or admin role
    """
    try:
        user_id = current_user["person_id"]

        # Check lock ownership before allowing update
        has_lock = await host_review_queue.check_lock_ownership(media_id, user_id)
        if not has_lock:
            raise HTTPException(
                status_code=409,
                detail="You do not own the lock on this record. Please reload to get the latest version."
            )

        # Parse comma-separated host names
        host_names_list = [
            name.strip()
            for name in request.host_names.split(',')
            if name and name.strip()
        ]

        if not host_names_list:
            raise HTTPException(status_code=400, detail="At least one host name is required")

        result = await host_review_queue.update_host_names_manual(
            media_id=media_id,
            host_names=host_names_list,
            updated_by_user_id=request.updated_by_user_id
        )

        # Release the lock after successful update
        await host_review_queue.release_review_lock(media_id, user_id)

        # Broadcast completion event via WebSocket
        from podcast_outreach.services.events.notification_service import get_notification_service, NotificationData
        from datetime import datetime
        import uuid as uuid_lib

        notification_service = get_notification_service()
        await notification_service.broadcast_to_all(
            notification=NotificationData(
                id=str(uuid_lib.uuid4()),
                type="review_completed",
                title="Review Completed",
                message=f"{current_user['username']} manually updated host names for {result['podcast_name']}",
                data={
                    "media_id": media_id,
                    "action": "manual_update",
                    "completed_by": current_user['username']
                },
                timestamp=datetime.utcnow()
            )
        )

        return {
            "success": True,
            "message": f"Host names updated for {result['podcast_name']}",
            "data": result
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error updating host names for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/record/{media_id}")
async def get_single_record_details(
    media_id: int,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Get detailed information for a single media record.

    Useful for fetching updated data after approval/update.

    **Path Parameters**:
    - media_id: ID of the media record

    **Requires**: Staff or admin role
    """
    try:
        from podcast_outreach.database.queries import media as media_queries

        media = await media_queries.get_media_by_id_from_db(media_id)

        if not media:
            raise HTTPException(status_code=404, detail=f"Media {media_id} not found")

        return {
            "success": True,
            "media": {
                "media_id": media['media_id'],
                "name": media['name'],
                "host_names": media.get('host_names'),
                "host_names_confidence": media.get('host_names_confidence'),
                "host_names_source": media.get('host_names_source'),
                "description": media.get('description'),
                "website": media.get('website'),
                "contact_email": media.get('contact_email')
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching record details for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# Lock Management Endpoints for Concurrent Review
# ============================================================================

class ClaimLockRequest(BaseModel):
    """Request model for claiming a review lock."""
    campaign_id: str = Field(..., description="Campaign UUID")


@router.post("/claim/{media_id}")
async def claim_review_lock(
    media_id: int,
    request: ClaimLockRequest,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Claim a lock on a media record before reviewing.

    This prevents other staff members from editing the same record simultaneously.
    Locks auto-expire after 2 minutes without heartbeat.

    **Path Parameters**:
    - media_id: ID of the media record to lock

    **Request Body**:
    - campaign_id: Campaign UUID (for filtering locks)

    **Requires**: Staff or admin role
    """
    try:
        from uuid import UUID

        campaign_uuid = UUID(request.campaign_id)
        user_id = current_user["person_id"]
        username = current_user["username"]

        lock_info = await host_review_queue.acquire_review_lock(
            media_id=media_id,
            campaign_id=campaign_uuid,
            user_id=user_id,
            username=username
        )

        # Broadcast lock acquired event via WebSocket
        from podcast_outreach.services.events.notification_service import get_notification_service, NotificationData
        from datetime import datetime
        import uuid as uuid_lib

        notification_service = get_notification_service()
        await notification_service.broadcast_to_campaign(
            campaign_id=request.campaign_id,
            notification=NotificationData(
                id=str(uuid_lib.uuid4()),
                type="review_lock_acquired",
                title="Record Locked",
                message=f"{username} started reviewing a record",
                data={
                    "media_id": media_id,
                    "locked_by": username,
                    "locked_by_user_id": user_id
                },
                timestamp=datetime.utcnow(),
                campaign_id=request.campaign_id
            )
        )

        return {
            "success": True,
            **lock_info
        }

    except ValueError as e:
        # Record is locked by someone else
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Error claiming lock for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/heartbeat/{media_id}")
async def refresh_lock_heartbeat(
    media_id: int,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Refresh the heartbeat on an existing lock.

    Should be called every 30 seconds while a record is being reviewed.

    **Path Parameters**:
    - media_id: ID of the locked media record

    **Requires**: Staff or admin role
    """
    try:
        user_id = current_user["person_id"]

        success = await host_review_queue.refresh_review_lock(media_id, user_id)

        if not success:
            raise HTTPException(
                status_code=404,
                detail="Lock not found or expired. Please reload the record."
            )

        return {
            "success": True,
            "media_id": media_id,
            "heartbeat_refreshed": True
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error refreshing heartbeat for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/release/{media_id}")
async def release_lock(
    media_id: int,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Release a lock on a media record.

    Should be called when navigating away or closing the record.

    **Path Parameters**:
    - media_id: ID of the locked media record

    **Requires**: Staff or admin role
    """
    try:
        user_id = current_user["person_id"]
        username = current_user["username"]

        success = await host_review_queue.release_review_lock(media_id, user_id)

        # Broadcast lock released event via WebSocket
        if success:
            from podcast_outreach.services.events.notification_service import get_notification_service, NotificationData
            from datetime import datetime
            import uuid as uuid_lib

            # Get campaign_id from active locks (we need it for broadcasting)
            # For now, we'll broadcast without campaign_id filter
            notification_service = get_notification_service()
            await notification_service.broadcast_to_all(
                notification=NotificationData(
                    id=str(uuid_lib.uuid4()),
                    type="review_lock_released",
                    title="Record Unlocked",
                    message=f"{username} finished reviewing",
                    data={
                        "media_id": media_id,
                        "released_by": username
                    },
                    timestamp=datetime.utcnow()
                )
            )

        return {
            "success": True,
            "media_id": media_id,
            "lock_released": success
        }

    except Exception as e:
        logger.error(f"Error releasing lock for media {media_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/active-locks/{campaign_id}")
async def get_active_locks(
    campaign_id: str,
    current_user: Dict = Depends(get_staff_user)
):
    """
    Get all active locks for a campaign.

    Shows which records are currently being reviewed by other staff members.

    **Path Parameters**:
    - campaign_id: Campaign UUID

    **Requires**: Staff or admin role
    """
    try:
        from uuid import UUID

        campaign_uuid = UUID(campaign_id)

        locks = await host_review_queue.get_campaign_active_locks(campaign_uuid)

        return {
            "success": True,
            "campaign_id": campaign_id,
            "active_locks": locks,
            "total_locks": len(locks)
        }

    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid campaign_id format")
    except Exception as e:
        logger.error(f"Error fetching active locks for campaign {campaign_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
