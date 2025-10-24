"""Async Tavily search client."""

import os
import asyncio
import logging
import time
import uuid
from typing import Dict, Any, Optional

from tavily import TavilyClient
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
_client: Optional[TavilyClient] = None
if _TAVILY_API_KEY:
    try:
        _client = TavilyClient(api_key=_TAVILY_API_KEY)
        logger.info("TavilyClient initialized")
    except Exception as e:  # pragma: no cover - initialization errors
        logger.error("Failed to initialize TavilyClient: %s", e)
else:
    logger.warning("TAVILY_API_KEY not set; Tavily search disabled")

async def async_tavily_search(
    query: str,
    max_results: int = 3,
    search_depth: str = "advanced",
    include_answer: bool = False,
    include_raw_content: bool = False,
    include_images: bool = False,
    # NEW: tracking parameters
    workflow: str = "tavily_search",
    related_media_id: Optional[int] = None,
    related_campaign_id: Optional[uuid.UUID] = None,
    related_pitch_gen_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Perform an asynchronous Tavily search using TavilyClient with usage tracking.

    Args:
        query: Search query string
        max_results: Maximum number of results to return
        search_depth: "basic" (1 credit) or "advanced" (2 credits)
        include_answer: Include AI-generated answer
        include_raw_content: Include raw page content
        include_images: Include images in results
        workflow: Workflow name for tracking (e.g., "podcast_info_discovery")
        related_media_id: Optional media_id for tracking
        related_campaign_id: Optional campaign_id for tracking
        related_pitch_gen_id: Optional pitch_gen_id for tracking

    Returns:
        Tavily search results or None if failed
    """
    if not _client:
        logger.error("TavilyClient not initialized")
        return None

    # Track start time
    start_time = time.time()

    # Calculate credits based on search depth
    credits_per_search = 2 if search_depth == "advanced" else 1

    kwargs = {
        "query": query,
        "max_results": max_results,
        "search_depth": search_depth,
        "include_answer": include_answer,
        "include_raw_content": include_raw_content,
        "include_images": include_images,
    }
    max_retries = 3
    base_delay = 2  # Start with 2 seconds

    for attempt in range(max_retries + 1):
        try:
            response = await asyncio.to_thread(_client.search, **kwargs)
            execution_time = time.time() - start_time

            # Log successful search to tracker
            try:
                from podcast_outreach.services.ai.tracker import tracker
                await tracker.log_tavily_usage(
                    workflow=workflow,
                    query=query,
                    credits=credits_per_search,
                    search_depth=search_depth,
                    max_results=max_results,
                    execution_time=execution_time,
                    related_media_id=related_media_id,
                    related_campaign_id=related_campaign_id,
                    related_pitch_gen_id=related_pitch_gen_id
                )
            except Exception as tracking_error:
                logger.warning(f"Failed to log Tavily usage: {tracking_error}")

            return response

        except Exception as e:  # pragma: no cover - runtime errors
            error_str = str(e).lower()

            # Check if it's a rate limiting error
            if "rate" in error_str or "blocked" in error_str or "excessive" in error_str:
                if attempt < max_retries:
                    delay = base_delay * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"Tavily rate limited. Waiting {delay}s before retry {attempt + 1}/{max_retries}")
                    await asyncio.sleep(delay)
                    continue
                else:
                    logger.error(f"Tavily search failed after {max_retries} retries due to rate limiting: {e}")
            else:
                logger.error(f"Tavily search failed: {e}")

            # Log failed search (no credits charged for failed requests)
            execution_time = time.time() - start_time
            try:
                from podcast_outreach.services.ai.tracker import tracker
                await tracker.log_tavily_usage(
                    workflow=f"{workflow}_failed",
                    query=query,
                    credits=0,  # Don't charge for failed requests
                    search_depth=search_depth,
                    max_results=max_results,
                    execution_time=execution_time,
                    error=str(e),
                    related_media_id=related_media_id,
                    related_campaign_id=related_campaign_id,
                    related_pitch_gen_id=related_pitch_gen_id
                )
            except Exception as tracking_error:
                logger.warning(f"Failed to log Tavily error: {tracking_error}")

            return None
