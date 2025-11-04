# podcast_outreach/api/routers/discovery.py

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from podcast_outreach.services.discovery.standalone_discovery_service import StandaloneDiscoveryService
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.api.dependencies import get_api_key
from podcast_outreach.utils.reach_calculator import calculate_reach_range

router = APIRouter(
    prefix="/v1/discovery",
    tags=["Discovery"],
    dependencies=[Depends(get_api_key)]
)

# Pydantic Models for Request and Response
class DiscoveryRequest(BaseModel):
    query: str
    limit: Optional[int] = 10
    enable_external: Optional[bool] = True

class PodcastResult(BaseModel):
    media_id: int
    name: str
    description: str | None = None
    ai_description: str | None = None
    image_url: str | None = None
    website: str | None = None
    host_names: List[str] | None = []
    source_api: str | None = None
    audience_size: int | None = None
    total_reach: int | None = None
    reach_estimate_min: int | None = None
    reach_estimate_max: int | None = None
    reach_category: str | None = None

class DiscoveryResponse(BaseModel):
    results: List[PodcastResult]
    total_found: int

@router.post("/search", response_model=DiscoveryResponse)
async def search_podcasts(request: DiscoveryRequest):
    """
    Accepts a natural language query to discover podcasts from local DB and external APIs.
    No longer creates temporary campaigns - uses standalone discovery service.
    
    Args:
        query: Natural language search query
        limit: Maximum number of results (1-50, default: 10)
        enable_external: Whether to search external APIs (default: true)
    """
    # Validate limit
    if request.limit < 1 or request.limit > 50:
        raise HTTPException(status_code=400, detail="Limit must be between 1 and 50")
    
    try:
        # Initialize services - NO MediaFetcher needed anymore!
        gemini_service = GeminiService()
        discovery_service = StandaloneDiscoveryService(gemini_service)

        # Perform the search without creating temporary campaigns
        search_results = await discovery_service.search(
            query=request.query,
            limit=request.limit,
            enable_external=request.enable_external
        )

        # Format results into the Pydantic response model with reach calculations
        formatted_results = []
        for podcast in search_results:
            # Calculate reach estimates if total_reach is available
            reach_min, reach_max, reach_cat = None, None, None
            if podcast.get("total_reach"):
                reach_min, reach_max, reach_cat = calculate_reach_range(podcast["total_reach"])

            formatted_results.append(PodcastResult(
                media_id=podcast["media_id"],
                name=podcast["name"],
                description=podcast.get("description"),
                ai_description=podcast.get("ai_description"),
                image_url=podcast.get("image_url"),
                website=podcast.get("website"),
                host_names=podcast.get("host_names", []),
                source_api=podcast.get("source_api"),
                audience_size=podcast.get("audience_size"),
                total_reach=podcast.get("total_reach"),
                reach_estimate_min=reach_min,
                reach_estimate_max=reach_max,
                reach_category=reach_cat
            ))

        return DiscoveryResponse(
            results=formatted_results,
            total_found=len(formatted_results)
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/search", response_model=DiscoveryResponse)
async def search_podcasts_get(
    query: str = Query(..., description="Natural language search query"),
    limit: int = Query(10, ge=1, le=50, description="Maximum results to return"),
    enable_external: bool = Query(True, description="Search external APIs")
):
    """
    GET version of the search endpoint for easier testing.
    Same functionality as POST /search but with query parameters.
    """
    request = DiscoveryRequest(query=query, limit=limit, enable_external=enable_external)
    return await search_podcasts(request)
