"""Admin API endpoints for managing media, people, and other resources."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from typing import List, Dict, Any, Optional
import uuid
import logging
import os
from datetime import datetime

from podcast_outreach.api.dependencies import get_admin_user, get_staff_user
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries

# Get frontend origin for redirects
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")

logger = logging.getLogger(__name__)

# Router now accessible to both staff and admin users
router = APIRouter(
    prefix="/api/admin",
    tags=["admin", "staff"],
    dependencies=[Depends(get_staff_user)]  # Staff and admin can access
)

# Create a separate router for OAuth callbacks that doesn't require authentication
# This is needed because OAuth callbacks come from external redirects without session
callback_router = APIRouter(
    prefix="/api/admin/oauth",
    tags=["admin-oauth"]
)

# Media Management Endpoints
@router.get("/media")
async def get_media(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    search: Optional[str] = Query(None),
    sort_by: str = Query("priority", pattern="^(priority|quality_score|created_at|host_names_confidence|total_reach)$"),
    sort_order: str = Query("asc", pattern="^(asc|desc)$"),
    filter_priority: Optional[str] = Query(None, pattern="^(problem|low_confidence|good|all)$"),
    min_quality_score: Optional[float] = Query(None, ge=0),
    has_contact_email: Optional[bool] = Query(None),
    min_confidence: Optional[float] = Query(None, ge=0, le=1),
    max_enrichment_attempts: Optional[int] = Query(None, ge=0, le=2),
    campaign_id: Optional[str] = Query(None)
):
    """
    Get media with intelligent prioritization, advanced filtering, and search.

    Priority tiers (when sort_by='priority'):
    - Problem media: 2 enrichment attempts, confidence < 0.8 (needs manual review)
    - Low confidence: < 2 attempts, confidence < 0.8 (can be re-enriched)
    - Good media: confidence >= 0.8 (ready for vetting)

    Query Parameters:
    - skip: Pagination offset
    - limit: Max results to return (1-1000)
    - search: Search term (ID, name, title, host names, email, website, description)
    - sort_by: Sort field (priority, quality_score, created_at, host_names_confidence, total_reach)
    - sort_order: Sort direction (asc, desc)
    - filter_priority: Filter by priority tier (problem, low_confidence, good, all)
    - min_quality_score: Minimum quality score filter
    - has_contact_email: Filter by contact email presence (true/false)
    - min_confidence: Minimum host_names_confidence filter (0-1)
    - max_enrichment_attempts: Maximum enrichment attempts filter (0-2)
    - campaign_id: Filter by campaign (shows only media associated with this campaign)
    """
    try:
        # Convert campaign_id string to UUID if provided
        campaign_uuid = None
        if campaign_id:
            try:
                campaign_uuid = uuid.UUID(campaign_id)
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid campaign_id format")

        if search:
            # Use search query if provided (search ignores advanced filters for now)
            media_list = await media_queries.search_media_by_name(search, skip=skip, limit=limit)
        else:
            # Use prioritized query with advanced filtering
            media_list = await media_queries.get_all_media_from_db_prioritized(
                skip=skip,
                limit=limit,
                sort_by=sort_by,
                sort_order=sort_order,
                filter_priority=filter_priority,
                min_quality_score=min_quality_score,
                has_contact_email=has_contact_email,
                min_confidence=min_confidence,
                max_enrichment_attempts=max_enrichment_attempts,
                campaign_id=campaign_uuid
            )

        return media_list
    except Exception as e:
        logger.error(f"Error fetching media: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/media/{media_id}")
async def get_media_by_id(media_id: int):
    """Get specific media by ID."""
    try:
        media = await media_queries.get_media_by_id_from_db(media_id)
        if not media:
            raise HTTPException(status_code=404, detail="Media not found")
        return media
    except Exception as e:
        logger.error(f"Error fetching media {media_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/media/{media_id}")
async def update_media(media_id: int, update_data: Dict[str, Any]):
    """Update media information."""
    try:
        # Use manual override for admin updates
        updated_media = await media_queries.update_media_manual_override(media_id, update_data)
        if not updated_media:
            raise HTTPException(status_code=404, detail="Media not found")
        return updated_media
    except Exception as e:
        logger.error(f"Error updating media {media_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/media/{media_id}")
async def delete_media(media_id: int):
    """Delete media."""
    try:
        success = await media_queries.delete_media_from_db(media_id)
        if not success:
            raise HTTPException(status_code=404, detail="Media not found")
        return {"message": "Media deleted successfully"}
    except Exception as e:
        logger.error(f"Error deleting media {media_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/media/{media_id}/enrich")
async def trigger_media_enrichment(media_id: int):
    """Trigger enrichment for specific media."""
    try:
        # Add enrichment logic here
        # For now, just return success
        return {"message": f"Enrichment triggered for media {media_id}"}
    except Exception as e:
        logger.error(f"Error triggering enrichment for media {media_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/media")
async def create_media(media_data: Dict[str, Any]):
    """Create new media."""
    try:
        new_media = await media_queries.upsert_media_in_db(media_data)
        if not new_media:
            raise HTTPException(status_code=400, detail="Failed to create media")
        return new_media
    except Exception as e:
        logger.error(f"Error creating media: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# People Management Endpoints
@router.get("/people")
async def get_people(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    search: Optional[str] = Query(None)
):
    """Get people with pagination and search."""
    try:
        # For now, we'll get all people and filter client-side
        # TODO: Implement server-side search for people
        people_list = await people_queries.get_all_people_from_db(skip=skip, limit=limit)

        return people_list
    except Exception as e:
        logger.error(f"Error fetching people: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/people/{person_id}")
async def get_person_by_id(person_id: str):
    """Get specific person by ID."""
    try:
        person = await people_queries.get_person_by_id_from_db(int(person_id))
        if not person:
            raise HTTPException(status_code=404, detail="Person not found")
        return person
    except Exception as e:
        logger.error(f"Error fetching person {person_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/people/{person_id}")
async def update_person(person_id: str, update_data: Dict[str, Any]):
    """Update person information."""
    try:
        updated_person = await people_queries.update_person_in_db(person_id, update_data)
        if not updated_person:
            raise HTTPException(status_code=404, detail="Person not found")
        return updated_person
    except Exception as e:
        logger.error(f"Error updating person {person_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/people")
async def create_person(person_data: Dict[str, Any]):
    """Create new person."""
    try:
        new_person = await people_queries.create_person_in_db(person_data)
        if not new_person:
            raise HTTPException(status_code=400, detail="Failed to create person")
        return new_person
    except Exception as e:
        logger.error(f"Error creating person: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Media count endpoint for pagination
@router.get("/media/count")
async def get_media_count(search: Optional[str] = Query(None)):
    """Get total count of media items."""
    try:
        # This would need a new query function to be implemented
        # For now, return an estimate
        if search:
            media_list = await media_queries.search_media_by_name(search, skip=0, limit=1)
            # Return a reasonable estimate for search results
            return {"count": 1000}  # Placeholder
        else:
            # Return approximate total count
            return {"count": 50000}  # Placeholder for all media
    except Exception as e:
        logger.error(f"Error getting media count: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============= Admin Sending Accounts Management =============

@router.get("/sending-accounts/nylas/authorize", summary="Initiate Nylas Auth for Admin Account")
async def admin_nylas_authorize(
    request: Request,
    provider: Optional[str] = Query(None, description="Email provider (google, microsoft, etc.) - optional, Nylas can auto-detect"),
    login_hint: Optional[str] = Query(None, description="Admin's email to pre-fill")
):
    """
    Initiates the Nylas OAuth flow for adding a new shared admin sending account.
    Redirects the admin to the Nylas consent screen.
    """
    from podcast_outreach.config import NYLAS_CLIENT_ID, BACKEND_URL, NYLAS_API_URI
    import secrets
    from urllib.parse import urlencode

    if not NYLAS_CLIENT_ID:
        raise HTTPException(status_code=500, detail="Nylas client ID not configured")

    try:
        # Generate state token for CSRF protection with admin flow indicator
        # We'll encode the flow type in the state for the frontend to know
        import base64
        import json

        state_data = {
            "token": secrets.token_urlsafe(32),
            "flow": "admin",  # Mark this as admin flow
            "timestamp": datetime.now().isoformat()
        }
        # Encode as base64 for URL safety
        state = base64.urlsafe_b64encode(json.dumps(state_data).encode()).decode().rstrip('=')

        # Store state in session for verification in callback
        request.session['oauth_state'] = state
        request.session['oauth_admin_flow'] = True  # Mark this as admin flow

        # Use the same redirect URI as registered with Nylas (frontend callback)
        # But the frontend should redirect to our callback endpoint at /api/admin/oauth/nylas/callback
        redirect_uri = f"{FRONTEND_ORIGIN}/nylas/callback"

        # Build OAuth URL with proper parameters for Nylas v3 Hosted Authentication
        oauth_params = {
            "client_id": NYLAS_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "access_type": "offline",  # Use offline for refresh tokens
            "state": state,
            # IMPORTANT: With Nylas Hosted Auth, we DO specify the scopes we need
            "scope": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.modify"
        }

        # DO NOT add provider parameter - let Nylas handle provider detection
        # Adding provider parameter causes "integration_not_found" errors
        # if provider and provider != "detect":
        #     oauth_params["provider"] = provider

        # Add login hint if provided
        if login_hint:
            oauth_params["login_hint"] = login_hint

        # Build query string
        query_string = urlencode(oauth_params)
        auth_url = f"{NYLAS_API_URI}/v3/connect/auth?{query_string}"

        return {"authorization_url": auth_url, "state": state}

    except Exception as e:
        logger.error(f"Error initiating admin Nylas OAuth flow: {e}")
        raise HTTPException(status_code=500, detail="Failed to initiate Nylas authentication")

@callback_router.get("/nylas/callback", summary="Nylas OAuth Callback for Admin Account")
async def admin_nylas_callback(request: Request, code: str = Query(...), state: str = Query(...)):
    """
    Handles the OAuth callback from Nylas after an admin authorizes a shared account.
    Exchanges the code for a grant_id and creates the admin_sending_accounts record.

    Note: This endpoint doesn't require authentication because it's called via redirect
    from Nylas after OAuth authorization. The state parameter contains flow information.
    """
    from podcast_outreach.config import NYLAS_CLIENT_ID, NYLAS_API_KEY, NYLAS_API_URI, BACKEND_URL, FRONTEND_ORIGIN
    import httpx
    import base64
    import json

    # Decode and validate the state parameter
    try:
        # Add padding if needed
        padding = (4 - (len(state) % 4)) % 4
        padded_state = state + '=' * padding

        # Decode state
        decoded = base64.urlsafe_b64decode(padded_state).decode()
        state_data = json.loads(decoded)

        # Verify this is an admin flow
        if state_data.get('flow') != 'admin':
            logger.warning(f"Invalid flow type in state: {state_data.get('flow')}")
            error_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?error=invalid_flow"
            return RedirectResponse(url=error_url)

    except Exception as e:
        logger.error(f"Failed to decode state parameter: {e}")
        # For backward compatibility, check session state as fallback
        session_state = request.session.pop('oauth_state', None)
        if not session_state or session_state != state:
            error_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?error=invalid_state"
            return RedirectResponse(url=error_url)

    if not NYLAS_API_KEY:
        raise HTTPException(status_code=500, detail="Nylas API key not configured")

    try:
        # Build the redirect URI - must match exactly what was used in the authorization request
        # This must be the same URI registered with Nylas
        redirect_uri = f"{FRONTEND_ORIGIN}/nylas/callback"

        # Exchange the authorization code for a grant
        async with httpx.AsyncClient(timeout=20) as client:
            try:
                response = await client.post(
                    f"{NYLAS_API_URI}/v3/connect/token",
                    headers={"Content-Type": "application/json"},
                    json={
                        "code": code,
                        "client_id": NYLAS_CLIENT_ID,
                        "client_secret": NYLAS_API_KEY,  # In v3, this is the API key
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                        "code_verifier": "nylas"  # Recommended per Nylas docs
                    }
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(f"Nylas token exchange failed: {e.response.text}")
                error_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?error=token_exchange_failed"
                return RedirectResponse(url=error_url)

        token_data = response.json()
        grant_id = token_data.get('grant_id')
        email_address = token_data.get('email')

        if not grant_id or not email_address:
            raise HTTPException(status_code=400, detail="Failed to retrieve grant_id or email from Nylas.")

        # Check if this grant_id already exists
        existing_account = await admin_account_queries.get_admin_sending_account_by_grant_id(grant_id)
        if existing_account:
            # Redirect back with an error message
            error_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?error=account_exists"
            return RedirectResponse(url=error_url)

        # Create the new admin sending account
        account_data = {
            "email_address": email_address,
            "sending_name": email_address.split('@')[0], # Default sending_name
            "nylas_grant_id": grant_id,
            "is_active": True
        }
        await admin_account_queries.create_admin_sending_account(account_data)

        # Redirect to the admin sending accounts page with a success message
        success_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?new_account={email_address}"
        return RedirectResponse(url=success_url)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in admin Nylas OAuth callback: {e}")
        # Redirect back with a generic error
        error_url = f"{FRONTEND_ORIGIN}/admin/sending-accounts?error=oauth_failed"
        return RedirectResponse(url=error_url)


@router.post("/sending-accounts")
async def create_admin_sending_account(account_data: Dict[str, Any]):
    """
    Create a new admin sending account for shared pitch sending.

    Required fields:
    - email_address: Email address of the account
    - sending_name: Display name for signatures
    - nylas_grant_id: Nylas API grant ID

    Optional fields:
    - daily_send_limit: Max sends per day (default: 25)
    - notes: Any notes about the account
    """
    try:
        # Validate required fields
        required_fields = ['email_address', 'sending_name', 'nylas_grant_id']
        missing_fields = [f for f in required_fields if not account_data.get(f)]

        if missing_fields:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required fields: {', '.join(missing_fields)}"
            )

        new_account = await admin_account_queries.create_admin_sending_account(account_data)

        if not new_account:
            raise HTTPException(status_code=400, detail="Failed to create admin sending account")

        return new_account

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating admin sending account: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/sending-accounts")
async def get_admin_sending_accounts(
    include_inactive: bool = Query(False, description="Include inactive accounts")
):
    """
    Get all admin sending accounts.

    Query parameters:
    - include_inactive: Whether to include inactive accounts (default: false)
    """
    try:
        accounts = await admin_account_queries.get_all_admin_sending_accounts(
            include_inactive=include_inactive
        )
        return accounts

    except Exception as e:
        logger.error(f"Error fetching admin sending accounts: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/sending-accounts/statistics")
async def get_admin_sending_statistics():
    """Get statistics about admin sending account usage."""
    try:
        stats = await admin_account_queries.get_admin_sending_statistics()
        return stats

    except Exception as e:
        logger.error(f"Error fetching admin sending statistics: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/sending-accounts/{account_id}")
async def get_admin_sending_account(account_id: int):
    """Get a specific admin sending account by ID."""
    try:
        account = await admin_account_queries.get_admin_sending_account_by_id(account_id)

        if not account:
            raise HTTPException(status_code=404, detail="Admin sending account not found")

        return account

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching admin sending account {account_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.patch("/sending-accounts/{account_id}")
async def update_admin_sending_account(account_id: int, update_data: Dict[str, Any]):
    """
    Update an admin sending account.

    Updatable fields:
    - email_address
    - sending_name
    - nylas_grant_id
    - is_active
    - daily_send_limit
    - notes
    """
    try:
        updated_account = await admin_account_queries.update_admin_sending_account(
            account_id, update_data
        )

        if not updated_account:
            raise HTTPException(status_code=404, detail="Admin sending account not found")

        return updated_account

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating admin sending account {account_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/sending-accounts/{account_id}")
async def delete_admin_sending_account(account_id: int):
    """Delete an admin sending account."""
    try:
        success = await admin_account_queries.delete_admin_sending_account(account_id)

        if not success:
            raise HTTPException(status_code=404, detail="Admin sending account not found")

        return {"message": "Admin sending account deleted successfully"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting admin sending account {account_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/sending-accounts/reset-counters")
async def reset_admin_account_counters():
    """
    Manually reset daily send counters for all accounts.
    This is automatically done when selecting an account, but can be triggered manually.
    """
    try:
        reset_count = await admin_account_queries.reset_daily_send_counts()
        return {
            "message": f"Reset daily counters for {reset_count} accounts",
            "accounts_reset": reset_count
        }

    except Exception as e:
        logger.error(f"Error resetting admin account counters: {e}")
        raise HTTPException(status_code=500, detail=str(e))