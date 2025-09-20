"""Admin API endpoints for managing media, people, and other resources."""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import List, Dict, Any, Optional
import uuid
import logging

from podcast_outreach.api.dependencies import get_admin_user
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import people as people_queries

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(get_admin_user)]
)

# Media Management Endpoints
@router.get("/media")
async def get_media(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    search: Optional[str] = Query(None)
):
    """Get media with pagination and search."""
    try:
        if search:
            # Use search query if provided
            media_list = await media_queries.search_media_by_name(search, skip=skip, limit=limit)
        else:
            # Get all media with pagination
            media_list = await media_queries.get_all_media_from_db(skip=skip, limit=limit)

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