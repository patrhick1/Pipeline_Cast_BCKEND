# podcast_outreach/services/discovery/external_discovery_service.py

import asyncio
import logging
import json
from typing import List, Dict, Any, Optional

from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.media.podcast_fetcher import MediaFetcher
from podcast_outreach.database.queries import media as media_queries

from podcast_outreach.database.queries import campaigns as campaign_queries

logger = logging.getLogger(__name__)

class ExternalDiscoveryService:
    """Orchestrates podcast discovery using natural language queries."""

    def __init__(self, media_fetcher: MediaFetcher, gemini_service: GeminiService):
        """Initializes the service with its dependencies."""
        self.media_fetcher = media_fetcher
        self.gemini_service = gemini_service
        logger.info("ExternalDiscoveryService initialized.")

    async def _analyze_query(self, natural_query: str) -> Dict[str, Any]:
        """Uses Gemini to parse a natural language query into structured search parameters."""
        prompt = f"""
        Analyze the following user query to extract structured search parameters for a podcast database.
        The user query is: '{natural_query}'

        1.  **Identify Enhanced Keywords**: Generate a list of 3-5 semantically related and expanded keywords that would improve search results.
        2.  **Identify Sorting Preference**: Determine if the user specified a sort order. If so, map it to one of the following standardized keys: 'alphabetical', 'by_host', 'by_source'. If no preference is mentioned, default to 'mixed'.

        Return the result as a JSON object with two keys: 'enhanced_keywords' (a list of strings) and 'sorting_preference' (a string).

        Example:
        Query: "Show me tech podcasts about javascript, sort them alphabetically"
        Output:
        {{
            "enhanced_keywords": ["technology", "javascript", "programming", "web development", "software engineering"],
            "sorting_preference": "alphabetical"
        }}
        """
        try:
            logger.info(f"Analyzing natural language query: '{natural_query}'")
            response_text = await self.gemini_service.create_message(prompt=prompt, workflow="external_discovery_query_analysis")
            
            # Clean the response to ensure it's valid JSON
            json_response = response_text.strip().replace("`", "")
            if json_response.startswith("json"):
                json_response = json_response[4:].strip()

            parsed_json = json.loads(json_response)
            
            # Validate the structure of the parsed JSON
            if 'enhanced_keywords' not in parsed_json or 'sorting_preference' not in parsed_json:
                raise ValueError("Missing required keys in Gemini response.")
                
            logger.info(f"Successfully parsed query. Keywords: {parsed_json['enhanced_keywords']}, Sort: {parsed_json['sorting_preference']}")
            return parsed_json

        except (json.JSONDecodeError, ValueError) as e:
            logger.error(f"Failed to parse Gemini response into JSON: {e}. Falling back to basic keywords.")
            # Fallback mechanism: use the original query as a single keyword
            return {
                "enhanced_keywords": [natural_query],
                "sorting_preference": "mixed"
            }
        except Exception as e:
            logger.error(f"An unexpected error occurred during query analysis: {e}")
            # Fallback mechanism
            return {
                "enhanced_keywords": [natural_query],
                "sorting_preference": "mixed"
            }

    async def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Main entry point to perform a search."""
        analysis_result = await self._analyze_query(query)
        enhanced_keywords = analysis_result.get("enhanced_keywords", [query])
        sorting_preference = analysis_result.get("sorting_preference", "mixed")

        # Step 2: Local Database Search (initial)
        local_results = await media_queries.search_media_by_keywords(enhanced_keywords)
        logger.info(f"Found {len(local_results)} results in local DB before external search.")

        # Step 3: Create a temporary campaign to run the MediaFetcher
        temp_campaign_id = await campaign_queries.create_temporary_discovery_campaign(enhanced_keywords)

        if temp_campaign_id:
            try:
                await self.media_fetcher.fetch_podcasts_for_campaign(str(temp_campaign_id), max_matches=20)
            finally:
                # Ensure the temporary campaign is deleted
                await campaign_queries.delete_campaign_from_db(temp_campaign_id)
        else:
            logger.error("Failed to create a temporary campaign for discovery.")

        # Step 4: Local Database Search (final)
        final_local_results = await media_queries.search_media_by_keywords(enhanced_keywords, limit=50)
        logger.info(f"Found {len(final_local_results)} results in local DB after external search.")

        # Step 5: Process and return the final list
        return self._process_results(final_local_results, sorting_preference, limit)

    def _process_results(self, podcasts: list, sorting_preference: str, limit: int) -> List[Dict[str, Any]]:
        """Deduplicates, sorts, and selects the top results."""
        # Deduplicate based on media_id
        unique_podcasts = {p['media_id']: p for p in podcasts}.values()

        # Sorting logic
        if sorting_preference == "alphabetical":
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: p.get('name', '').lower())
        elif sorting_preference == "by_host":
            # Sort by the first host name, if available
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: (p.get('host_names') or [''])[0].lower())
        elif sorting_preference == "by_source":
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: p.get('source_api', '').lower())
        else: # Default to 'mixed' or any other case
            sorted_podcasts = list(unique_podcasts) # No specific order, keep as is

        logger.info(f"Processed {len(sorted_podcasts)} unique podcasts, returning top {limit}.")
        return sorted_podcasts[:limit]
