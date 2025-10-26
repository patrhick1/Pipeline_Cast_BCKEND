"""
Admin Banned IPs Management Endpoints

Allows admins to:
- View all banned IPs
- Ban new IPs
- Unban IPs
- View ban statistics

Security: All endpoints require admin authentication.
"""

import logging
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field, validator
import ipaddress

from podcast_outreach.api.dependencies import get_admin_user
from podcast_outreach.database.queries import banned_ips_queries

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/banned-ips", tags=["Admin - IP Bans"])


# --- Request/Response Models ---

class BanIPRequest(BaseModel):
    """Request to ban an IP address"""
    ip_address: str = Field(..., description="IP address to ban (IPv4 or IPv6)")
    reason: str = Field(..., min_length=3, max_length=500, description="Reason for ban")
    ban_type: str = Field(default='permanent', description="permanent or temporary")
    duration_hours: Optional[int] = Field(None, description="For temporary bans, duration in hours")
    metadata: Optional[Dict[str, Any]] = Field(default={}, description="Additional context (attack type, request count, etc.)")

    @validator('ip_address')
    def validate_ip_address(cls, v):
        """Validate that IP address is valid IPv4 or IPv6"""
        try:
            ipaddress.ip_address(v)
            return v
        except ValueError:
            raise ValueError(f"Invalid IP address: {v}")

    @validator('ban_type')
    def validate_ban_type(cls, v):
        """Validate ban_type is valid"""
        if v not in ['permanent', 'temporary']:
            raise ValueError(f"ban_type must be 'permanent' or 'temporary', got: {v}")
        return v

    @validator('duration_hours')
    def validate_duration(cls, v, values):
        """Validate duration is provided for temporary bans"""
        if values.get('ban_type') == 'temporary' and not v:
            raise ValueError("duration_hours is required for temporary bans")
        if v and v <= 0:
            raise ValueError("duration_hours must be positive")
        return v


class UnbanIPRequest(BaseModel):
    """Request to unban an IP address"""
    ip_address: str = Field(..., description="IP address to unban")

    @validator('ip_address')
    def validate_ip_address(cls, v):
        """Validate that IP address is valid IPv4 or IPv6"""
        try:
            ipaddress.ip_address(v)
            return v
        except ValueError:
            raise ValueError(f"Invalid IP address: {v}")


class BannedIPResponse(BaseModel):
    """Response model for banned IP"""
    ip_address: str
    reason: str
    banned_at: str
    banned_by: Optional[int]
    banned_by_name: Optional[str]
    expires_at: Optional[str]
    ban_type: str
    is_active: bool
    metadata: Dict[str, Any]


# --- Endpoints ---

@router.get("/", response_model=List[BannedIPResponse], summary="List All Banned IPs")
async def list_banned_ips(
    include_inactive: bool = Query(False, description="Include inactive/expired bans"),
    limit: int = Query(100, ge=1, le=1000, description="Max results to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Get all banned IPs.

    **Permissions:** Admin only

    Returns list of banned IPs with metadata, sorted by most recent first.
    """
    try:
        bans = await banned_ips_queries.get_all_banned_ips(
            include_inactive=include_inactive,
            limit=limit,
            offset=offset
        )

        # Convert datetime objects to ISO strings
        for ban in bans:
            if ban.get('banned_at'):
                ban['banned_at'] = ban['banned_at'].isoformat()
            if ban.get('expires_at'):
                ban['expires_at'] = ban['expires_at'].isoformat()

        return bans

    except Exception as e:
        logger.error(f"Error fetching banned IPs: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch banned IPs"
        )


@router.post("/ban", status_code=status.HTTP_201_CREATED, summary="Ban an IP Address")
async def ban_ip(
    request: BanIPRequest,
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Ban an IP address.

    **Permissions:** Admin only

    **Ban Types:**
    - `permanent`: Ban never expires (expires_at = NULL)
    - `temporary`: Ban expires after specified duration

    **Metadata Examples:**
    ```json
    {
        "attack_type": "registration_spam",
        "request_count": 1000,
        "user_agent": "Mozilla/5.0...",
        "blocked_at_rate_limiter": false
    }
    ```

    **Note:** Hardcoded emergency bans in `IPBanMiddleware` take effect immediately.
    Database bans take effect within 60 seconds (cache refresh interval).
    """
    try:
        banned_by = current_user.get('person_id')

        # Create the ban
        ban_record = await banned_ips_queries.ban_ip(
            ip_address=request.ip_address,
            reason=request.reason,
            banned_by=banned_by,
            ban_type=request.ban_type,
            duration_hours=request.duration_hours,
            metadata=request.metadata
        )

        # Convert datetime to ISO string
        if ban_record.get('banned_at'):
            ban_record['banned_at'] = ban_record['banned_at'].isoformat()
        if ban_record.get('expires_at'):
            ban_record['expires_at'] = ban_record['expires_at'].isoformat()

        logger.info(
            f"Admin {current_user.get('username')} banned IP {request.ip_address} | "
            f"Type: {request.ban_type} | Reason: {request.reason}"
        )

        return {
            "message": f"IP {request.ip_address} has been banned",
            "ban": ban_record
        }

    except ValueError as e:
        # IP already banned
        logger.warning(f"Attempt to ban already-banned IP {request.ip_address}: {e}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"Error banning IP {request.ip_address}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to ban IP"
        )


@router.post("/unban", summary="Unban an IP Address")
async def unban_ip(
    request: UnbanIPRequest,
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Remove a ban from an IP address.

    **Permissions:** Admin only

    **Note:** This sets `is_active = FALSE` but preserves the ban record for audit trail.
    """
    try:
        unbanned_by = current_user.get('person_id')

        success = await banned_ips_queries.unban_ip(
            ip_address=request.ip_address,
            unbanned_by=unbanned_by
        )

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"IP {request.ip_address} is not currently banned"
            )

        logger.info(
            f"Admin {current_user.get('username')} unbanned IP {request.ip_address}"
        )

        return {
            "message": f"IP {request.ip_address} has been unbanned",
            "ip_address": request.ip_address
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error unbanning IP {request.ip_address}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to unban IP"
        )


@router.get("/stats", summary="Get IP Ban Statistics")
async def get_ban_stats(
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Get statistics about IP bans.

    **Permissions:** Admin only

    Returns counts of:
    - Total bans (all time)
    - Active bans (current)
    - Permanent vs temporary
    - Expired but not yet cleaned up
    """
    try:
        stats = await banned_ips_queries.get_ban_stats()

        return {
            "statistics": stats,
            "message": "Ban statistics retrieved successfully"
        }

    except Exception as e:
        logger.error(f"Error fetching ban statistics: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch ban statistics"
        )


@router.post("/cleanup-expired", summary="Clean Up Expired Bans")
async def cleanup_expired_bans(
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Manually trigger cleanup of expired temporary bans.

    **Permissions:** Admin only

    **Note:** This is also run automatically by scheduled task, but can be triggered manually.
    """
    try:
        cleaned_count = await banned_ips_queries.cleanup_expired_bans()

        logger.info(f"Admin {current_user.get('username')} triggered ban cleanup: {cleaned_count} expired bans cleaned")

        return {
            "message": f"Cleaned up {cleaned_count} expired bans",
            "count": cleaned_count
        }

    except Exception as e:
        logger.error(f"Error cleaning up expired bans: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to clean up expired bans"
        )


@router.get("/check/{ip_address}", summary="Check If IP Is Banned")
async def check_if_banned(
    ip_address: str,
    current_user: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Check if a specific IP address is currently banned.

    **Permissions:** Admin only

    Useful for debugging or checking before banning/unbanning.
    """
    try:
        # Validate IP format
        try:
            ipaddress.ip_address(ip_address)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid IP address: {ip_address}"
            )

        is_banned = await banned_ips_queries.is_ip_banned(ip_address)

        return {
            "ip_address": ip_address,
            "is_banned": is_banned,
            "message": f"IP {ip_address} is {'banned' if is_banned else 'not banned'}"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error checking if IP {ip_address} is banned: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to check ban status"
        )
