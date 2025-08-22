# podcast_outreach/services/discovery/standalone_discovery_service.py

import asyncio
import logging
import json
from typing import List, Dict, Any, Optional

from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.integrations.listen_notes import ListenNotesAPIClient
from podcast_outreach.integrations.podscan import PodscanAPIClient
from podcast_outreach.services.ai.utils import generate_genre_ids, generate_podscan_category_ids
from podcast_outreach.services.ai.openai_client import OpenAIService
from podcast_outreach.database.queries.media_upsert_fix import upsert_media_with_rss_fallback
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.media.episode_handler import EpisodeHandlerService
from podcast_outreach.utils.exceptions import APIClientError, RateLimitError

logger = logging.getLogger(__name__)

# Constants from MediaFetcher
LISTENNOTES_PAGE_SIZE = 10
PODSCAN_PAGE_SIZE = 20
API_CALL_DELAY = 1.2

class StandaloneDiscoveryService:
    """
    A streamlined discovery service that doesn't require campaigns.
    This is specifically for the public discovery endpoint.
    """

    def __init__(self, gemini_service: GeminiService):
        """Initializes the service with its dependencies."""
        self.gemini_service = gemini_service
        self.openai_service = OpenAIService()
        self.listennotes_client = ListenNotesAPIClient()
        self.podscan_client = PodscanAPIClient()
        self.episode_handler_service = EpisodeHandlerService()
        logger.info("StandaloneDiscoveryService initialized.")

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
            response_text = await self.gemini_service.create_message(
                prompt=prompt, 
                workflow="external_discovery_query_analysis"
            )
            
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
            logger.error(f"Failed to parse Gemini response: {e}. Falling back to basic keywords.")
            return {
                "enhanced_keywords": [natural_query],
                "sorting_preference": "mixed"
            }

    async def _search_external_apis(self, keywords: List[str], max_per_source: int = 10) -> List[int]:
        """
        Search external APIs for podcasts matching the keywords.
        Returns list of media_ids that were found/created.
        """
        discovered_media_ids = []
        processed_api_identifiers = set()
        
        for keyword in keywords[:3]:  # Limit to first 3 keywords to avoid rate limits
            keyword = keyword.strip()
            if not keyword:
                continue
                
            logger.info(f"Searching external APIs for keyword: '{keyword}'")
            
            # Generate API-specific search parameters
            context_id = f"discovery_{keyword}"
            genre_ids = await generate_genre_ids(self.openai_service, keyword, context_id)
            category_ids = await generate_podscan_category_ids(self.openai_service, keyword, context_id)
            
            # Search ListenNotes
            if genre_ids:
                media_ids = await self._search_listennotes(
                    keyword, genre_ids, processed_api_identifiers, max_per_source
                )
                discovered_media_ids.extend(media_ids)
                
            # Search Podscan
            if category_ids:
                media_ids = await self._search_podscan(
                    keyword, category_ids, processed_api_identifiers, max_per_source
                )
                discovered_media_ids.extend(media_ids)
                
            # Small delay between keywords
            await asyncio.sleep(API_CALL_DELAY)
            
        return list(set(discovered_media_ids))  # Remove duplicates

    async def _search_listennotes(
        self, 
        keyword: str, 
        genre_ids: str, 
        processed_ids: set,
        max_results: int
    ) -> List[int]:
        """Search ListenNotes API and return media_ids."""
        media_ids = []
        offset = 0
        
        try:
            response = await self.listennotes_client.search_podcasts(
                query=keyword,
                genre_ids=genre_ids,
                offset=offset,
                limit=min(LISTENNOTES_PAGE_SIZE, max_results)
            )
            
            results = response.get('results', [])
            logger.info(f"ListenNotes returned {len(results)} results for '{keyword}'")
            
            for item in results[:max_results]:
                api_id = f"listennotes_{item.get('id')}"
                if api_id in processed_ids:
                    continue
                    
                # Prepare podcast data
                podcast_data = {
                    'api_id': api_id,
                    'source_api': 'ListenNotes',
                    'name': item.get('title_original') or item.get('title'),
                    'description': item.get('description_original') or item.get('description'),
                    'rss_url': item.get('rss'),
                    'website': item.get('website'),
                    'image_url': item.get('image') or item.get('thumbnail'),
                    'language': item.get('language'),
                    'total_episodes': item.get('total_episodes'),
                    'listen_score': item.get('listen_score'),
                    'itunes_id': str(item.get('itunes_id')) if item.get('itunes_id') else None,
                }
                
                # Upsert to database (upsert_media_with_rss_fallback already handles duplicates by RSS URL)
                pool = await get_db_pool()
                media = await upsert_media_with_rss_fallback(podcast_data, pool=pool)
                
                if media and media.get('media_id'):
                    media_ids.append(media['media_id'])
                    processed_ids.add(api_id)
                    
                    # Fetch episodes for new podcasts
                    if not await media_queries.check_media_exists_by_api_id(api_id):
                        await self.episode_handler_service.fetch_and_store_latest_episodes(
                            media_id=media['media_id'], 
                            num_latest=10
                        )
                        
        except (RateLimitError, APIClientError) as e:
            logger.warning(f"ListenNotes API error for '{keyword}': {e}")
        except Exception as e:
            logger.error(f"ListenNotes error for '{keyword}': {e}", exc_info=True)
            
        return media_ids

    async def _search_podscan(
        self, 
        keyword: str, 
        category_ids: str,
        processed_ids: set,
        max_results: int
    ) -> List[int]:
        """Search Podscan API and return media_ids."""
        media_ids = []
        page = 1
        
        try:
            response = await self.podscan_client.search_podcasts(
                query=keyword,
                category_ids=category_ids,
                page=page,
                limit=min(PODSCAN_PAGE_SIZE, max_results)
            )
            
            results = response.get('data', [])
            logger.info(f"Podscan returned {len(results)} results for '{keyword}'")
            
            for item in results[:max_results]:
                api_id = f"podscan_{item.get('id')}"
                if api_id in processed_ids:
                    continue
                    
                # Prepare podcast data
                podcast_data = {
                    'api_id': api_id,
                    'source_api': 'PodscanFM',
                    'name': item.get('title'),
                    'description': item.get('description'),
                    'rss_url': item.get('feed_url'),
                    'website': item.get('website'),
                    'image_url': item.get('artwork_url'),
                    'language': item.get('language'),
                    'total_episodes': item.get('episodes_count'),
                    'itunes_id': item.get('itunes_id'),
                }
                
                # Extract host names if available
                if item.get('hosts'):
                    podcast_data['host_names'] = [h.get('name') for h in item['hosts'] if h.get('name')]
                
                # Upsert to database (upsert_media_with_rss_fallback already handles duplicates by RSS URL)
                pool = await get_db_pool()
                media = await upsert_media_with_rss_fallback(podcast_data, pool=pool)
                
                if media and media.get('media_id'):
                    media_ids.append(media['media_id'])
                    processed_ids.add(api_id)
                    
                    # Fetch episodes for new podcasts
                    if not await media_queries.check_media_exists_by_api_id(api_id):
                        await self.episode_handler_service.fetch_and_store_latest_episodes(
                            media_id=media['media_id'], 
                            num_latest=10
                        )
                        
        except (RateLimitError, APIClientError) as e:
            logger.warning(f"Podscan API error for '{keyword}': {e}")
        except Exception as e:
            logger.error(f"Podscan error for '{keyword}': {e}", exc_info=True)
            
        return media_ids

    async def search(self, query: str, limit: int = 10, enable_external: bool = True) -> List[Dict[str, Any]]:
        """
        Main entry point to perform a search.
        
        Args:
            query: Natural language search query
            limit: Maximum number of results to return
            enable_external: Whether to search external APIs (can be disabled for testing)
        """
        # Analyze query with AI
        analysis_result = await self._analyze_query(query)
        enhanced_keywords = analysis_result.get("enhanced_keywords", [query])
        sorting_preference = analysis_result.get("sorting_preference", "mixed")

        # Step 1: Local Database Search (initial)
        local_results = await media_queries.search_media_by_keywords(enhanced_keywords, limit=50)
        logger.info(f"Found {len(local_results)} results in local DB before external search.")

        # Step 2: External API Search (if enabled and needed)
        if enable_external and len(local_results) < limit * 2:
            # Only search external if we don't have enough local results
            await self._search_external_apis(enhanced_keywords, max_per_source=10)
            
            # Step 3: Local Database Search (final)
            final_results = await media_queries.search_media_by_keywords(enhanced_keywords, limit=50)
            logger.info(f"Found {len(final_results)} results in local DB after external search.")
        else:
            final_results = local_results

        # Step 4: Process and return the final list
        return self._process_results(final_results, sorting_preference, limit)

    def _process_results(self, podcasts: list, sorting_preference: str, limit: int) -> List[Dict[str, Any]]:
        """Deduplicates, sorts, and selects the top results."""
        # Deduplicate based on media_id
        unique_podcasts = {p['media_id']: p for p in podcasts}.values()

        # Sorting logic
        if sorting_preference == "alphabetical":
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: p.get('name', '').lower())
        elif sorting_preference == "by_host":
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: (p.get('host_names') or [''])[0].lower())
        elif sorting_preference == "by_source":
            sorted_podcasts = sorted(unique_podcasts, key=lambda p: p.get('source_api', '').lower())
        else:  # Default to 'mixed' or any other case
            sorted_podcasts = list(unique_podcasts)

        logger.info(f"Processed {len(sorted_podcasts)} unique podcasts, returning top {limit}.")
        return sorted_podcasts[:limit]