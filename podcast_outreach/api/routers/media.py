# podcast_outreach/api/routers/media.py

import uuid
from fastapi import APIRouter, HTTPException, Depends, status, BackgroundTasks, Query
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

# Import schemas
from ..schemas.media_schemas import MediaCreate, MediaUpdate, MediaInDB, AdminDiscoveryRequestSchema

# Import modular queries
from podcast_outreach.database.queries import media as media_queries

# Import dependencies for authentication
from ..dependencies import get_current_user, get_admin_user

# Import episode queries for the episodes endpoint
from podcast_outreach.database.queries import episodes as episode_queries

# Import the fetcher
from podcast_outreach.services.media.podcast_fetcher import MediaFetcher

import logging
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/media", tags=["Media"])

@router.post("/", response_model=MediaInDB, status_code=status.HTTP_201_CREATED, summary="Create New Media (Podcast)")
async def create_media_api(media: MediaCreate, user: dict = Depends(get_admin_user)):
    """
    Creates a new media (podcast) record. Admin access required.
    """
    media_dict = media.model_dump()
    try:
        # Check for existing media by RSS URL if provided
        if media.rss_url:
            existing_media = await media_queries.get_media_by_rss_url_from_db(media.rss_url)
            if existing_media:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Media with RSS URL {media.rss_url} already exists.")

        # Audit trail: Track who imported this media
        person_id = user.get('person_id')

        # Use upsert_media_in_db instead of non-existent create_media_in_db
        created_db_media = await media_queries.upsert_media_in_db(media_dict, imported_by=person_id)
        if not created_db_media:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create media in database.")
        return MediaInDB(**created_db_media)
    except HTTPException:
        raise # Re-raise FastAPI HTTPExceptions
    except Exception as e:
        logger.exception(f"Error in create_media_api for media name {media.name}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/", response_model=List[MediaInDB], summary="List All Media (Podcasts)")
async def list_media_api(
    skip: int = 0, 
    limit: int = None, 
    search: str = None,
    user: dict = Depends(get_current_user)
):
    """
    Lists all media (podcast) records with pagination and optional search.
    Staff or Admin access required.
    For admin users, default limit is 5000 to prevent performance issues.
    Use search parameter for filtering by name.
    """
    try:
        # Set reasonable defaults to prevent performance issues
        if limit is None:
            # Even for admins, set a reasonable default limit
            limit = 5000 if user.get("role") == "admin" else 100
        elif limit > 10000:
            # Cap the maximum to prevent abuse
            limit = 10000
            
        if search:
            # If search term provided, use search query
            media_from_db = await media_queries.search_media_by_name(search_term=search, skip=skip, limit=limit)
        else:
            media_from_db = await media_queries.get_all_media_from_db(skip=skip, limit=limit)
            
        return [MediaInDB(**m) for m in media_from_db]
    except Exception as e:
        logger.exception(f"Error in list_media_api: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{media_id}", response_model=MediaInDB, summary="Get Specific Media (Podcast) by ID")
async def get_media_api(media_id: int, user: dict = Depends(get_current_user)):
    """
    Retrieves a specific media (podcast) record by ID. Staff or Admin access required.
    """
    try:
        media_from_db = await media_queries.get_media_by_id_from_db(media_id)
        if not media_from_db:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Media with ID {media_id} not found.")
        return MediaInDB(**media_from_db)
    except Exception as e:
        logger.exception(f"Error in get_media_api for ID {media_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.put("/{media_id}", response_model=MediaInDB, summary="Update Media (Podcast)")
async def update_media_api(media_id: int, media_update_data: MediaUpdate, user: dict = Depends(get_admin_user)):
    """
    Manually updates an existing media record. This action flags the updated fields
    as 'manual' with the highest confidence, protecting them from being overwritten by automation.
    """
    update_data = media_update_data.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No update data provided.")

    # Simply pass through the update data - the database query function will handle
    # adding the proper confidence tracking fields based on the source being "manual"
    update_data_with_provenance = update_data.copy()

    # Audit trail: Track who updated this media
    person_id = user.get('person_id')

    try:
        # Use the modified payload with provenance data
        updated_db_media = await media_queries.update_media_manual_override(
            media_id,
            update_data_with_provenance,
            updated_by=person_id
        )
        if not updated_db_media:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Media with ID {media_id} not found or update failed.")
        return MediaInDB(**updated_db_media)
    except Exception as e:
        logger.exception(f"Error in update_media_api for ID {media_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Media (Podcast)")
async def delete_media_api(media_id: int, user: dict = Depends(get_admin_user)):
    """
    Deletes a media (podcast) record. Admin access required.
    """
    try:
        success = await media_queries.delete_media_from_db(media_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Media with ID {media_id} not found or delete failed.")
        return # Returns 204 No Content on success
    except Exception as e:
        logger.exception(f"Error in delete_media_api for ID {media_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

# NEW endpoint to trigger enrichment for a single podcast
@router.post("/{media_id}/enrich", status_code=status.HTTP_202_ACCEPTED, summary="Trigger Full Enrichment for a Single Podcast")
async def trigger_single_enrichment(media_id: int, background_tasks: BackgroundTasks, user: dict = Depends(get_admin_user)):
    """
    Triggers a full, non-blocking background task to re-enrich a single media record.
    This is useful for manually refreshing a specific podcast's data.
    """
    media_record = await media_queries.get_media_by_id_from_db(media_id)
    if not media_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found.")

    # Use the new TaskManager for enrichment
    from podcast_outreach.services.tasks.manager import task_manager
    import time

    logger.info(f"Admin user {user['username']} triggered manual enrichment for media_id: {media_id}")
    task_id = f"enrichment_{media_id}_{int(time.time())}"
    task_manager.start_task(task_id, f"enrichment_media_{media_id}")
    task_manager.run_enrichment_pipeline(task_id, media_id=media_id)
    
    return {"message": "Enrichment task started in the background.", "media_id": media_id}

@router.post("/discover-admin", response_model=List[MediaInDB], summary="Admin Discover Podcasts")
async def admin_discover_podcasts_api(
    payload: AdminDiscoveryRequestSchema, 
    current_user: dict = Depends(get_admin_user) # Or a more general staff/admin check
):
    """
    Allows Admin/Staff to discover podcasts by keyword.
    This endpoint directly uses the MediaFetcher to search, enrich, and upsert media,
    bypassing client-specific limitations. Results are full media records.
    """
    media_fetcher = MediaFetcher()
    try:
        # The new method in MediaFetcher is admin_discover_and_process_podcasts
        # It expects: keyword: str, campaign_id_for_association: Optional[uuid.UUID], max_results_per_source: int
        # The payload AdminDiscoveryRequestSchema provides query (keyword) and campaign_id.
        # We can use a default for max_results_per_source or make it part of AdminDiscoveryRequestSchema if needed.
        # For now, using the default from the method (e.g., 10).
        
        results_from_fetcher = await media_fetcher.admin_discover_and_process_podcasts(
            keyword=payload.query,
            campaign_id_for_association=payload.campaign_id, # This is Optional[uuid.UUID]
            max_results_per_source=10 # Staff/admin can get a decent number; can be parameterized if needed
        )
        
        # The fetcher method is designed to return a list of dicts that are compatible with MediaInDB
        return [MediaInDB.model_validate(r) for r in results_from_fetcher]
    
    except HTTPException: # Re-raise HTTPExceptions directly if they occur in the fetcher
        raise
    except Exception as e:
        logger.exception(f"Error in admin_discover_podcasts_api for query '{payload.query}': {e}")
        # Consider if more specific error handling from fetcher is needed
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Admin discovery failed: {str(e)}")
    finally:
        # Ensure ThreadPoolExecutor in MediaFetcher is cleaned up
        media_fetcher.cleanup()

@router.get("/{media_id}/comprehensive", summary="Get Comprehensive Media Details")
async def get_comprehensive_media_api(media_id: int, user: dict = Depends(get_current_user)):
    """
    Retrieves comprehensive media details including all metrics, social stats, episode statistics,
    and recent episodes. This provides everything needed for decision-making about a podcast.
    """
    try:
        media_details = await media_queries.get_comprehensive_media_details(media_id)
        if not media_details:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Media with ID {media_id} not found.")
        
        return media_details
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error in get_comprehensive_media_api for ID {media_id}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

@router.get("/{media_id}/episodes", summary="Get Episodes for Media")
async def get_media_episodes_api(
    media_id: int,
    skip: int = Query(0, ge=0, description="Number of records to skip for pagination."),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of records to return."),
    include_summaries: bool = Query(True, description="Include episode summaries in response."),
    user: dict = Depends(get_current_user)
):
    """
    Retrieves detailed episodes for a specific media/podcast.
    This is separate from the comprehensive media endpoint to allow for pagination and filtering.
    Use this when you need to display all episodes with their details.
    """
    try:
        episodes = await episode_queries.get_episodes_detailed_for_media(
            media_id=media_id,
            offset=skip,
            limit=limit,
            include_summaries=include_summaries
        )
        
        return {
            "media_id": media_id,
            "episodes": episodes,
            "count": len(episodes),
            "has_more": len(episodes) == limit
        }
    except Exception as e:
        logger.error(f"Error fetching episodes for media_id {media_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch episodes for media ID {media_id}"
        )
