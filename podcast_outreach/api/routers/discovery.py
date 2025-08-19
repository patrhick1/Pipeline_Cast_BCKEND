# podcast_outreach/api/routers/discovery.py

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any

from podcast_outreach.services.discovery.external_discovery_service import ExternalDiscoveryService
from podcast_outreach.services.media.podcast_fetcher import MediaFetcher
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.api.dependencies import api_key_dependency # Assuming this dependency exists

router = APIRouter(
    prefix="/v1/discovery",
    tags=["Discovery"],
    dependencies=[Depends(api_key_dependency)]
)

# Pydantic Models for Request and Response
class DiscoveryRequest(BaseModel):
    query: str

class PodcastResult(BaseModel):
    media_id: int
    name: str
    description: str | None = None
    ai_description: str | None = None
    image_url: str | None = None
    website: str | None = None
    host_names: List[str] | None = []
    source_api: str | None = None

class DiscoveryResponse(BaseModel):
    results: List[PodcastResult]

@router.post("/search", response_model=DiscoveryResponse)
async def search_podcasts(request: DiscoveryRequest):
    """
    Accepts a natural language query to discover podcasts from local DB and external APIs.
    """
    try:
        # Initialize services
        gemini_service = GeminiService()
        media_fetcher = MediaFetcher()
        discovery_service = ExternalDiscoveryService(media_fetcher, gemini_service)

        # Perform the search
        search_results = await discovery_service.search(request.query)

        # Format results into the Pydantic response model
        formatted_results = [PodcastResult(**podcast) for podcast in search_results]
        
        return DiscoveryResponse(results=formatted_results)
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
