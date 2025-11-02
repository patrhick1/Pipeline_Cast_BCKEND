# podcast_outreach/services/enrichment/enrichment_agent.py
"""Podcast enrichment agent."""

import os
import logging
import asyncio
from typing import Dict, Any, Optional, List, Set
import re
import json
from pydantic import BaseModel

# Service imports
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.ai.openai_client import OpenAIService
from podcast_outreach.services.enrichment.social_scraper import SocialDiscoveryService
from podcast_outreach.services.enrichment.data_merger import DataMergerService

# Model imports
from podcast_outreach.database.models.media_models import EnrichedPodcastProfile
from podcast_outreach.database.models.llm_outputs import GeminiPodcastEnrichment

# DB Queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import media as media_queries

# Tavily search
from podcast_outreach.services.ai.tavily_client import async_tavily_search

# OpenAI Responses API for web search
from openai import OpenAI

# AI usage tracker
from podcast_outreach.services.ai.tracker import AIUsageTracker

from dotenv import load_dotenv

logger = logging.getLogger(__name__)
load_dotenv()  # Ensure .env is loaded for API keys

# Initialize OpenAI client for web search
_openai_client = OpenAI(api_key=os.getenv("OPENAI_API"))


# Pydantic schema for structured OpenAI outputs
class PodcastSocialURLs(BaseModel):
    """Structured schema for podcast social media URLs."""
    model_config = {"extra": "forbid"}  # Required for OpenAI: additionalProperties = false

    podcast_twitter_url: Optional[str] = None
    podcast_linkedin_url: Optional[str] = None
    podcast_instagram_url: Optional[str] = None
    podcast_facebook_url: Optional[str] = None
    podcast_youtube_url: Optional[str] = None
    podcast_tiktok_url: Optional[str] = None


def _responses_json_schema_from_pydantic(model_cls) -> dict:
    """
    Convert a Pydantic v2 JSON schema to an OpenAI Responses-compatible schema:
    - include every key in 'required'
    - allow nulls for all properties (string OR null)
    - forbid additionalProperties
    """
    schema = model_cls.model_json_schema()
    props = schema.get("properties", {}) or {}

    # Force required to include all keys
    schema["required"] = list(props.keys())

    # Allow null for each property
    for k, v in props.items():
        # If already has anyOf specifying null, leave it
        if "anyOf" in v:
            continue
        t = v.get("type")
        if isinstance(t, list):
            # ensure 'null' is present
            if "null" not in t:
                v["type"] = list(dict.fromkeys(t + ["null"]))
        elif isinstance(t, str):
            # string -> anyOf [string, null]
            v.pop("type", None)
            v["anyOf"] = [{"type": "string"}, {"type": "null"}]
        else:
            # Fallback: make it anyOf string|null
            v["anyOf"] = [{"type": "string"}, {"type": "null"}]

    schema["type"] = "object"
    schema["additionalProperties"] = False
    return schema


class EnrichmentAgent:
    """Agent responsible for enriching a single podcast profile using various services."""

    def __init__(self,
                 gemini_service: GeminiService,
                 social_discovery_service: SocialDiscoveryService,
                 data_merger_service: DataMergerService,
                 use_gpt4: bool = False):  # Default to Gemini (cheaper, with AI validation layer)
        self.gemini_service = gemini_service
        self.openai_service = OpenAIService() if use_gpt4 else None
        self.use_gpt4 = use_gpt4
        self.social_discovery_service = social_discovery_service
        self.data_merger_service = data_merger_service
        if use_gpt4:
            logger.info("EnrichmentAgent initialized with GPT-4, SocialDiscovery, and DataMerger services.")
        else:
            logger.info("EnrichmentAgent initialized with Gemini, SocialDiscovery, and DataMerger services.")
        
        self.llm_model_name = "gemini-1.5-flash-latest" # Explicitly define LLM model for consistency
        self._url_pattern = re.compile(r'https?://[\w\-./?=&%#:]+')
        self._twitter_pattern = re.compile(r'https?://(?:mobile\.|m\.)?(?:twitter\.com|x\.com)/', re.IGNORECASE)
        self._linkedin_pattern = re.compile(r'https?://(?:[a-z]{2,3}\.)?linkedin\.com/', re.IGNORECASE)
        self._instagram_pattern = re.compile(r'https?://(?:www\.)?instagram\.com/', re.IGNORECASE)
        self._facebook_pattern = re.compile(r'https?://(?:www\.)?facebook\.com/', re.IGNORECASE)
        self._youtube_pattern = re.compile(r'https?://(?:www\.)?(?:youtube\.com|youtu\.be)/', re.IGNORECASE)
        self._tiktok_pattern = re.compile(r'https?://(?:www\.)?tiktok\.com/', re.IGNORECASE)

    def _normalize_social_url(self, url: str) -> str:
        if not url: return url
        url = url.strip()
        if url.startswith("http://"): url = "https://" + url[len("http://"):]
        if not url.startswith("https://") and not url.startswith("http://"): url = "https://" + url # Ensure schema
        
        url = self._twitter_pattern.sub("https://twitter.com/", url)
        url = self._linkedin_pattern.sub("https://www.linkedin.com/", url) # LinkedIn often uses www
        url = self._instagram_pattern.sub("https://www.instagram.com/", url)
        url = self._facebook_pattern.sub("https://www.facebook.com/", url)
        url = self._youtube_pattern.sub("https://www.youtube.com/", url)
        url = self._tiktok_pattern.sub("https://www.tiktok.com/", url)

        url = url.split("?")[0].split("#")[0]
        if url.endswith("/") and url.count("/") > 2: url = url.rstrip("/")
        return url.lower()

    def _extract_url(self, text: Optional[str]) -> Optional[str]:
        if not text: return None
        match = self._url_pattern.search(text)
        if match:
            url = match.group(0).strip('.,;)\'')
            return self._normalize_social_url(url) # Normalize after extraction
        return None

    async def _validate_url_with_ai(self, url: str, podcast_name: str, platform: str, host_names: Optional[List[str]] = None) -> bool:
        """
        Use Gemini AI to validate if a social media URL actually belongs to the podcast.
        Returns True if valid, False if suspicious/contaminated.
        """
        host_names_str = ", ".join(host_names) if host_names else "Unknown"

        prompt = f"""You are a social media URL validator for podcast discovery.

PODCAST NAME: "{podcast_name}"
HOST NAMES: {host_names_str}
PLATFORM: {platform}
URL TO VALIDATE: {url}

TASK: Determine if this {platform} URL belongs to the podcast "{podcast_name}".

Instructions:
1. Extract the username/handle from the URL
2. Check if the username matches:
   - The podcast name "{podcast_name}", OR
   - Any of the host names: {host_names_str}
3. Reject if username contains suspicious patterns:
   - "unknown" + "pod/podcast/cast" (e.g., "theunknownpod", "football_unknown_podcast")
   - "generic", "test", "sample", "placeholder"
4. If uncertain for ANY reason, mark as INVALID

Be VERY strict. When in doubt, return INVALID.

Return ONLY one word:
- "VALID" if you are CONFIDENT this URL belongs to "{podcast_name}"
- "INVALID" if the URL seems wrong, suspicious, or you are uncertain"""

        try:
            response = await self.gemini_service.create_message(
                prompt=prompt,
                model='gemini-2.0-flash'
            )

            response_clean = response.strip().upper()
            is_valid = "VALID" in response_clean

            if is_valid:
                logger.info(f"AI validation PASSED for {platform} URL: {url}")
            else:
                logger.warning(f"AI validation REJECTED {platform} URL: {url} (Response: {response_clean})")

            return is_valid

        except Exception as e:
            logger.error(f"AI validation error for {url}: {e}. Defaulting to REJECT.")
            return False  # If validation fails, reject the URL (safe default)

    def _extract_social_urls_from_description(self, description: str) -> Dict[str, str]:
        """
        Extract social media URLs from podcast description.
        Returns dict with platform names as keys and URLs as values.
        """
        if not description:
            return {}

        social_urls = {}

        # Platform-specific URL patterns
        patterns = {
            'twitter': r'https?://(?:www\.|mobile\.|m\.)?(?:twitter\.com|x\.com)/[a-zA-Z0-9_]+',
            'instagram': r'https?://(?:www\.|m\.)?instagram\.com/[a-zA-Z0-9_.]+',
            'facebook': r'https?://(?:www\.|m\.|mobile\.)?facebook\.com/[a-zA-Z0-9.]+',
            'linkedin': r'https?://(?:www\.)?linkedin\.com/(?:company|in)/[a-zA-Z0-9-]+',
            'youtube': r'https?://(?:www\.)?youtube\.com/(?:@|c/|channel/|user/)?[a-zA-Z0-9_-]+',
            'tiktok': r'https?://(?:www\.)?tiktok\.com/@[a-zA-Z0-9_.]+',
        }

        for platform, pattern in patterns.items():
            matches = re.findall(pattern, description, re.IGNORECASE)
            if matches:
                # Take the first match for each platform
                url = matches[0].strip()
                # Remove trailing slashes and query parameters for cleaner URLs
                url = re.sub(r'[?&#].*$', '', url).rstrip('/')
                social_urls[f'podcast_{platform}_url'] = url
                logger.info(f"Found {platform} URL in description: {url}")

        return social_urls

    def _extract_host_names(self, text: Optional[str]) -> Optional[List[str]]:
        if not text: return None
        text = re.sub(r'^(?:The host(?:s)? (?:is|are)|Hosted by)\s*:?\s*', '', text, flags=re.IGNORECASE).strip()
        text = text.split('.')[0].strip('.,;)\'')
        names = []
        if ' and '.lower() in text.lower(): names = [name.strip() for name in re.split(r'\s+and\s+', text, flags=re.IGNORECASE)]
        elif ',' in text: names = [name.strip() for name in text.split(',')]
        else: names = [text]
        cleaned_names = [name for name in names if name and len(name) > 1] # Basic filter for very short/empty names
        return cleaned_names if cleaned_names else None
    
    async def _discover_podcast_name_from_rss(self, rss_url: str) -> Optional[str]:
        """Attempt to discover podcast name from RSS feed"""
        try:
            import aiohttp
            from bs4 import BeautifulSoup
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.get(rss_url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    if response.status != 200:
                        return None
                    
                    content = await response.text()
                    soup = BeautifulSoup(content, 'xml')
                    
                    # Try various title fields in RSS
                    title_fields = ['title', 'itunes:title']
                    for field in title_fields:
                        title_elem = soup.find(field)
                        if title_elem and title_elem.get_text():
                            title = title_elem.get_text().strip()
                            if title and title.lower() not in ['', 'none', 'null']:
                                return title
                    
                    return None
                    
        except Exception as e:
            logger.debug(f"Error discovering podcast name from RSS {rss_url}: {e}")
            return None

    async def _discover_initial_info_with_gemini_and_tavily(
        self, 
        initial_data: Dict[str, Any] 
    ) -> Optional[GeminiPodcastEnrichment]:
        podcast_name = initial_data.get('name') or initial_data.get('title') or 'Unknown Podcast'
        podcast_description = initial_data.get('description', '')
        podcast_api_id = initial_data.get('api_id', initial_data.get('media_id', 'Unknown ID'))
        
        # If podcast name is unknown, try to discover it
        if podcast_name == 'Unknown Podcast' and initial_data.get('rss_url'):
            logger.info(f"Podcast name is unknown, attempting to discover from RSS URL: {initial_data.get('rss_url')}")
            discovered_name = await self._discover_podcast_name_from_rss(initial_data.get('rss_url'))
            if discovered_name:
                podcast_name = discovered_name
                logger.info(f"Discovered podcast name: {podcast_name}")
        
        logger.info(f"Starting Gemini+Tavily discovery for {podcast_api_id} ({podcast_name})")

        # STEP 1: Check if social URLs exist in description FIRST
        description_urls = self._extract_social_urls_from_description(podcast_description)

        if description_urls:
            logger.info(f"Found {len(description_urls)} social URLs in podcast description - will skip OpenAI/Tavily for those platforms")
            logger.info(f"Description URLs: {list(description_urls.keys())}")

        # STEP 2: Use OpenAI web search to find ALL podcast social URLs in ONE call (HYBRID APPROACH)
        openai_social_urls = {}

        # Check if ANY social URLs already exist - if so, SKIP OpenAI to save costs
        existing_social_urls = [
            initial_data.get('podcast_twitter_url'),
            initial_data.get('podcast_linkedin_url'),
            initial_data.get('podcast_instagram_url'),
            initial_data.get('podcast_facebook_url'),
            initial_data.get('podcast_youtube_url'),
            initial_data.get('podcast_tiktok_url')
        ]
        existing_count = sum(1 for url in existing_social_urls if url)

        if existing_count > 0:
            logger.info(f"Skipping OpenAI web search - {existing_count}/6 social URLs already exist for '{podcast_name}' (cost savings: ~$0.047)")
            # Populate openai_social_urls with existing URLs so they get added to found_info_texts
            url_fields = [
                'podcast_twitter_url', 'podcast_linkedin_url', 'podcast_instagram_url',
                'podcast_facebook_url', 'podcast_youtube_url', 'podcast_tiktok_url'
            ]
            for field in url_fields:
                if initial_data.get(field):
                    openai_social_urls[field] = initial_data[field]
        else:
            # Only run OpenAI if NO social URLs exist
            try:
                logger.info(f"Using OpenAI web search to discover social media URLs for '{podcast_name}' (0/6 URLs exist)")
                social_prompt = f"""Find the official social media URLs for the podcast "{podcast_name}".

Search for and provide the following URLs if they exist:
- Twitter/X account (podcast_twitter_url)
- LinkedIn page (podcast_linkedin_url)
- Instagram account (podcast_instagram_url)
- Facebook page (podcast_facebook_url)
- YouTube channel (podcast_youtube_url)
- TikTok account (podcast_tiktok_url)

Only include URLs you are confident are official accounts for this specific podcast. Use null for platforms where you cannot find an official account."""

                import time
                start_time = time.time()

                # Get Responses API compatible schema (includes 'required' array and nullable fields)
                schema = _responses_json_schema_from_pydantic(PodcastSocialURLs)

                response = _openai_client.responses.create(
                    model="gpt-5-mini-2025-08-07",
                    input=[
                        {"role": "system", "content": "You are a research assistant that finds social media URLs for podcasts."},
                        {"role": "user", "content": social_prompt}
                    ],
                    tools=[{"type": "web_search"}],
                    tool_choice={"type": "web_search"},  # Force web search to be used
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "podcast_social_urls",
                            "schema": schema
                        }
                    }
                )

                execution_time = time.time() - start_time

                # Track OpenAI usage
                tracker = AIUsageTracker()
                if hasattr(response, 'usage'):
                    await tracker.log_usage(
                        workflow="podcast_social_discovery",
                        model="gpt-5-mini-2025-08-07",
                        tokens_in=response.usage.input_tokens,
                        tokens_out=response.usage.output_tokens,
                        execution_time=execution_time,
                        endpoint="responses_web_search",
                        related_media_id=initial_data.get('media_id')
                    )

                # Parse structured output response (guaranteed to match schema)
                output_text = response.output_text
                social_data = json.loads(output_text)

                # Convert to PodcastSocialURLs model for validation
                validated_urls = PodcastSocialURLs(**social_data)

                # Filter out null values and convert to dict
                openai_social_urls = {
                    k: v for k, v in validated_urls.model_dump().items()
                    if v is not None
                }

                logger.info(f"OpenAI web search found {len(openai_social_urls)} social URLs for '{podcast_name}'")
                logger.info(f"OpenAI URLs: {list(openai_social_urls.keys())}")

            except Exception as e:
                logger.error(f"OpenAI web search failed for '{podcast_name}': {str(e)}")
                # Continue with Tavily fallback if OpenAI fails

        # STEP 3: Updated discovery targets - REMOVED host social URLs, focus on host names only
        discovery_targets = [
            ("Host Names", 'host_names', 'host_names', False),
            ("Podcast Twitter URL", 'podcast_twitter_url', 'podcast_twitter_url', False),
            ("Podcast LinkedIn URL", 'podcast_linkedin_url', 'podcast_linkedin_url', False),
            ("Podcast Instagram URL", 'podcast_instagram_url', 'podcast_instagram_url', False),
            ("Podcast Facebook URL", 'podcast_facebook_url', 'podcast_facebook_url', False),
            ("Podcast YouTube URL", 'podcast_youtube_url', 'podcast_youtube_url', False),
            ("Podcast TikTok URL", 'podcast_tiktok_url', 'podcast_tiktok_url', False)
            # REMOVED: Primary Host LinkedIn URL and Primary Host Twitter URL (low value, often inaccurate)
        ]

        found_info_texts = [f"Original Podcast Name: {podcast_name}"]
        if podcast_description: found_info_texts.append(f"Original Podcast Description: {podcast_description[:500]}...")

        current_host_names_str = None
        if initial_data.get('host_names'):
            host_data = initial_data['host_names']
            if isinstance(host_data, list): current_host_names_str = ", ".join(host_data)
            elif isinstance(host_data, str): current_host_names_str = host_data
            if current_host_names_str: found_info_texts.append(f"Host Names (from initial data): {current_host_names_str}")

        for target_name, initial_key, gemini_key, needs_host_context in discovery_targets:
            # *** SKIP IF ALREADY IN INITIAL DATA ***
            if initial_key and initial_data.get(initial_key):
                logger.debug(f"Skipping search for '{target_name}'; already present in initial data.")
                found_info_texts.append(f"{target_name} (from initial data): {initial_data[initial_key]}")
                if gemini_key == 'host_names' and not current_host_names_str:
                    current_host_names_str = initial_data[initial_key]
                continue

            # *** SKIP IF FOUND IN DESCRIPTION ***
            if gemini_key in description_urls:
                logger.info(f"Skipping Tavily search for '{target_name}'; found in podcast description.")
                found_info_texts.append(f"{target_name} (from description): {description_urls[gemini_key]}")
                continue

            # *** SKIP IF FOUND BY OPENAI WEB SEARCH (HYBRID APPROACH) ***
            if gemini_key in openai_social_urls:
                logger.info(f"Skipping Tavily search for '{target_name}'; found by OpenAI web search.")
                found_info_texts.append(f"{target_name} (from OpenAI): {openai_social_urls[gemini_key]}")
                continue
            
            query_subject_name = current_host_names_str if needs_host_context and current_host_names_str else podcast_name
            query_for_target = f"the host of '{query_subject_name}'" if needs_host_context and current_host_names_str else f"the podcast '{query_subject_name}'"
            if target_name == "Host Names" and not current_host_names_str: query_for_target = f"the podcast '{podcast_name}'"

            # Make search query more specific to reduce cross-contamination
            # Use exact quote matching and platform-specific site searches
            if "Twitter" in target_name:
                search_query = f'"{podcast_name}" official twitter account site:twitter.com'
            elif "LinkedIn" in target_name:
                search_query = f'"{podcast_name}" official linkedin site:linkedin.com'
            elif "Instagram" in target_name:
                search_query = f'"{podcast_name}" official instagram account site:instagram.com'
            elif "Facebook" in target_name:
                search_query = f'"{podcast_name}" official facebook page site:facebook.com'
            elif "YouTube" in target_name:
                search_query = f'"{podcast_name}" official youtube channel site:youtube.com'
            elif "TikTok" in target_name:
                search_query = f'"{podcast_name}" official tiktok account site:tiktok.com'
            else:
                # For host names and other queries
                search_query = f"{target_name} for {query_for_target}"

            logger.debug(f"Tavily search for '{target_name}' for {podcast_api_id}. Query: '{search_query}'")

            tavily_response = await async_tavily_search(
                search_query,
                max_results=2,
                search_depth="advanced",
                include_answer=True,
                workflow="podcast_info_discovery",
                related_media_id=initial_data.get('media_id')
            )
            await asyncio.sleep(0.25)

            search_output_for_gemini = f"Search Query for {target_name}: {search_query}\n"
            if tavily_response and not tavily_response.get("error"):
                if tavily_response.get("answer"): search_output_for_gemini += f"Tavily Answer: {tavily_response['answer']}\n"
                elif tavily_response.get("results"): 
                    snippets = "\n".join([f"- {res.get('title', '')}: {res.get('content', '')[:200]}... (URL: {res.get('url')})" for res in tavily_response["results"]])
                    search_output_for_gemini += f"Tavily Snippets:\n{snippets}\n"
                else: search_output_for_gemini += "Tavily: No specific answer or results found.\n"
            else: 
                error_msg = tavily_response.get('error', 'Unknown error') if tavily_response else 'No response (rate limited or failed)'
                search_output_for_gemini += f"Tavily: Search failed or error: {error_msg}\n"
            found_info_texts.append(search_output_for_gemini)

            if gemini_key == 'host_names' and not current_host_names_str and tavily_response and not tavily_response.get("error"):
                text_to_parse_hosts = tavily_response.get("answer") or ""
                if not text_to_parse_hosts and tavily_response.get("results"): 
                    text_to_parse_hosts = " ".join([res.get("content","") for res in tavily_response["results"]])
                parsed_hosts_from_search = self._extract_host_names(text_to_parse_hosts)
                if parsed_hosts_from_search:
                    current_host_names_str = ", ".join(parsed_hosts_from_search)
                    logger.info(f"Tentatively identified hosts for '{podcast_name}' via Tavily: {current_host_names_str}")

        combined_text_for_parsing = "\n\n---\n\n".join(found_info_texts)
        logger.debug(f"Combined text for Gemini structured parsing for {podcast_api_id} (length {len(combined_text_for_parsing)}):\n{combined_text_for_parsing[:1000]}...")

        if not self.gemini_service: return None

        # Get the schema dictionary from Pydantic V2
        schema_dict = GeminiPodcastEnrichment.model_json_schema()
        # Convert the dictionary to a pretty-printed JSON string
        schema_json_string = json.dumps(schema_dict, indent=2)

        # Escape ONLY the JSON schema's curly braces for LangChain's template parser
        # The {user_query} placeholder should remain unescaped
        escaped_schema_json_string = schema_json_string.replace("{", "{{").replace("}", "}}")

        # Build prompt template with {user_query} placeholder for LangChain
        # LangChain will inject the actual text when chain.invoke({"user_query": ...}) is called
        final_parser_prompt = f"""You are an expert data extraction assistant.
    Based *only* on the information within the 'Provided Text' section below, extract the required information and structure it according to the 'JSON Schema'.

    PODCAST NAME YOU ARE RESEARCHING: "{podcast_name}"

    Key Instructions:
    1. If specific information for a field is not explicitly found in the 'Provided Text', use null for that field. Do not guess or infer. If multiple distinct URLs are found for the *same* field, pick the one that seems most official or appears most frequently. If unsure, pick the first one encountered.
    2. Prioritize information that is clearly labeled or directly answers a search query.
    3. For social media URLs, look for full, valid HTTP/HTTPS links. Ensure the extracted URL corresponds to the type requested (e.g., a LinkedIn Company Page URL for 'podcast_linkedin_url', not a personal profile).
    4. If the text for a specific URL search explicitly states "unable to find", "no official page", or similar, then the value for that URL field in the JSON output should be null.
    5. Host names should ONLY be actual human names (e.g., "John Smith", "Sarah Johnson"). Extract only specific person names, not descriptions, instructions, or generic terms. If multiple hosts are mentioned (e.g., "John Smith and Sarah Johnson"), list them as ["John Smith", "Sarah Johnson"]. If no specific person names are found, use null for the host_names field. Do NOT include any instructional text, descriptions, or generic phrases.
    6. CRITICAL - Social Media URL Validation: For social media URLs, the username/handle in the URL MUST match or clearly relate to the podcast name "{podcast_name}".
       - If a URL is found but the username doesn't match the podcast name, set that field to null
       - Example: For podcast "CyberBytes", accept "@CyberBytes" or "@CyberBytesPod", REJECT "@UPodcasters" or "@TheUnknown" or "@SomeOtherPodcast"
       - If you cannot find a URL that clearly belongs to "{podcast_name}", return null rather than guessing
       - Better to return null than to return a URL for the wrong podcast
    7. REJECT any URLs containing these suspicious patterns UNLESS the podcast name "{podcast_name}" itself contains these exact words:
       - "unknown" (e.g., reject "UPodcasters", "Unknownpod", "the.unknown.podcast", "locationsunknown")
       - "generic", "example", "sample", "test", "placeholder"
       - If "{podcast_name}" contains "unknown", then "unknown" URLs are acceptable, otherwise reject them

    Provided Text:
    ---
    {{user_query}}
    ---

    JSON Schema:
    ```json
    {escaped_schema_json_string}
    ```
    """
        # Use GPT-4 or Gemini based on configuration
        if self.use_gpt4 and self.openai_service:
            logger.info(f"Using GPT-4 for structured parsing of '{podcast_name}'")
            # OpenAI requires different call format - use their structured output API
            from openai import AsyncOpenAI
            import os

            openai_client = AsyncOpenAI(api_key=os.getenv('OPENAI_API'))

            try:
                # Enhanced prompt for GPT-4 emphasizing null over guessing
                gpt4_system_prompt = f"""You are an expert data extraction assistant. CRITICAL: When uncertain, ALWAYS return null. Better to have null than wrong data.

PODCAST: "{podcast_name}"

STRICT RULES:
1. URL username MUST match podcast name "{podcast_name}" or host name
2. REJECT URLs with "unknown"+"pod/cast" patterns (e.g., "theunknownpod", "football_unknown_podcast")
3. When uncertain for ANY reason, return null
4. Return null if search says "unable to find" or "no official page"

Extract from search results below:"""

                completion = await openai_client.beta.chat.completions.parse(
                    model="gpt-4o-2024-08-06",
                    messages=[
                        {"role": "system", "content": gpt4_system_prompt},
                        {"role": "user", "content": combined_text_for_parsing}
                    ],
                    response_format=GeminiPodcastEnrichment,
                )

                structured_output = completion.choices[0].message.parsed
                logger.info(f"GPT-4 structured parsing for '{podcast_name}' successful")

            except Exception as e:
                logger.error(f"GPT-4 parsing failed for '{podcast_name}': {e}. Falling back to Gemini.")
                # Fallback to Gemini
                structured_output = await self.gemini_service.get_structured_data(
                    prompt_template_str=final_parser_prompt,
                    user_query=combined_text_for_parsing,
                    output_model=GeminiPodcastEnrichment,
                    temperature=0.1,
                    workflow="podcast_info_discovery",
                    related_media_id=initial_data.get('media_id')
                )
        else:
            # Use Gemini
            logger.info(f"Using Gemini for structured parsing of '{podcast_name}'")
            structured_output = await self.gemini_service.get_structured_data(
                prompt_template_str=final_parser_prompt,
                user_query=combined_text_for_parsing,
                output_model=GeminiPodcastEnrichment,
                temperature=0.1,
                workflow="podcast_info_discovery",
                related_media_id=initial_data.get('media_id')
            )

        # --- MERGE DESCRIPTION URLs INTO STRUCTURED OUTPUT ---
        # Override LLM results with description URLs (higher confidence)
        if structured_output and description_urls:
            for field_name, url in description_urls.items():
                setattr(structured_output, field_name, url)
                logger.info(f"Using description URL for {field_name}: {url}")

        # --- NEW FIX: Clean and normalize the structured output ---
        if structured_output:
            logger.info(f"Gemini structured parsing for '{podcast_name}' successful. Cleaning data...")

            # Helper function to convert handle to full URL
            def handle_to_url(handle: Optional[str], platform_base_url: str) -> Optional[str]:
                if not handle or not isinstance(handle, str) or 'http' in handle:
                    return handle # Return if it's already a URL or None
                handle = handle.lstrip('@')
                return f"{platform_base_url}{handle}"

            # Helper function to extract username from URL
            def extract_username_from_url(url: Optional[str]) -> Optional[str]:
                if not url or not isinstance(url, str):
                    return None
                url_lower = url.lower()
                # Twitter/X
                if 'twitter.com/' in url_lower or 'x.com/' in url_lower:
                    match = re.search(r'(?:twitter\.com|x\.com)/([^/?]+)', url_lower)
                    return match.group(1) if match else None
                # Instagram
                elif 'instagram.com/' in url_lower:
                    match = re.search(r'instagram\.com/([^/?]+)', url_lower)
                    return match.group(1) if match else None
                # LinkedIn
                elif 'linkedin.com/' in url_lower:
                    match = re.search(r'linkedin\.com/(?:company|in)/([^/?]+)', url_lower)
                    return match.group(1) if match else None
                # Facebook
                elif 'facebook.com/' in url_lower:
                    match = re.search(r'facebook\.com/([^/?]+)', url_lower)
                    return match.group(1) if match else None
                # YouTube
                elif 'youtube.com/' in url_lower:
                    match = re.search(r'youtube\.com/(?:@|c/|channel/|user/)?([^/?]+)', url_lower)
                    return match.group(1) if match else None
                # TikTok
                elif 'tiktok.com/' in url_lower:
                    match = re.search(r'tiktok\.com/@([^/?]+)', url_lower)
                    return match.group(1) if match else None
                return None

            # Helper function to check if username matches podcast name or host names using fuzzy matching
            def is_username_valid_for_podcast(username: Optional[str], podcast_name: str, host_names: Optional[List[str]] = None) -> bool:
                if not username or not podcast_name:
                    return False

                # Normalize both strings: lowercase, remove spaces, special chars
                def normalize(s: str) -> str:
                    s = s.lower()
                    # Remove common words that don't help matching
                    s = re.sub(r'\b(podcast|the|show|official|pod|with)\b', '', s)
                    # Remove special characters but keep alphanumeric
                    s = re.sub(r'[^a-z0-9]', '', s)
                    return s.strip()

                norm_username = normalize(username)
                norm_podcast = normalize(podcast_name)

                # Known contaminated patterns - ALWAYS reject (check BEFORE normalization)
                # Check the original username in lowercase to catch patterns before word removal
                username_lower = username.lower()
                contaminated_raw_patterns = [
                    'upodcasters', 'unknownpod', 'locationsunknown',
                    'unseenunknown', 'podintotheunknown', 'theunknownpodcast',
                    'theunknownpod', 'football_unknown_podcast', 'unknown_podcast'
                ]
                for pattern in contaminated_raw_patterns:
                    if pattern in username_lower.replace('_', '').replace('-', ''):
                        logger.warning(f"Rejecting contaminated username '{username}' (contains pattern '{pattern}') for podcast '{podcast_name}'")
                        return False

                # Enhanced "unknown" pattern detection
                # Reject if username contains "unknown" AND ("pod" OR "cast") patterns
                # Check in the ORIGINAL username before normalization removes words
                if 'unknown' in username_lower:
                    if ('pod' in username_lower or 'cast' in username_lower):
                        # Unless the podcast name itself contains "unknown"
                        if 'unknown' not in norm_podcast:
                            logger.warning(f"Rejecting username '{username}' with 'unknown+pod/cast' pattern for podcast '{podcast_name}'")
                            return False

                # Check if username is contained in podcast name or vice versa
                if norm_username in norm_podcast or norm_podcast in norm_username:
                    return True

                # NEW: Check against host names (allows @AndyFrisella for "REAL AF with Andy Frisella")
                if host_names:
                    for host_name in host_names:
                        if not host_name:
                            continue
                        norm_host = normalize(host_name)
                        # Check exact substring match
                        if norm_username in norm_host or norm_host in norm_username:
                            logger.debug(f"Username '{username}' matches host name '{host_name}' for podcast '{podcast_name}'")
                            return True
                        # Check if username contains significant part of host name (e.g., "frisella" from "Andy Frisella")
                        host_parts = norm_host.split()
                        for part in host_parts:
                            if len(part) >= 4 and part in norm_username:
                                logger.debug(f"Username '{username}' contains host name part '{part}' from '{host_name}'")
                                return True

                # Check for partial matches (at least 60% of username should match podcast name)
                # Use simple character overlap check
                if len(norm_username) >= 4 and len(norm_podcast) >= 4:
                    # Count common characters
                    common_chars = sum(1 for c in norm_username if c in norm_podcast)
                    overlap_ratio = common_chars / len(norm_username)
                    if overlap_ratio >= 0.6:
                        return True

                logger.warning(f"Username '{username}' does not match podcast '{podcast_name}' or host names - rejecting URL")
                return False

            # Validate and clean social media URLs
            # Note: Facebook and YouTube validation added to prevent contamination
            social_url_fields = [
                ('podcast_twitter_url', 'Twitter'),
                ('podcast_instagram_url', 'Instagram'),
                ('podcast_linkedin_url', 'LinkedIn'),
                ('podcast_facebook_url', 'Facebook'),  # Now validated
                ('podcast_youtube_url', 'YouTube'),    # Now validated
                ('podcast_tiktok_url', 'TikTok'),
                ('host_twitter_url', 'Host Twitter'),
            ]

            # Get host_names from structured_output for validation
            host_names_for_validation = structured_output.host_names if structured_output else None

            for field_name, platform_name in social_url_fields:
                field_value = getattr(structured_output, field_name, None)

                if field_value:
                    # Convert handle to URL if needed
                    if field_name in ['host_twitter_url', 'podcast_twitter_url']:
                        field_value = handle_to_url(str(field_value), "https://twitter.com/")
                        setattr(structured_output, field_name, field_value)

                    # Extract username and validate
                    username = extract_username_from_url(field_value)
                    if username:
                        # Pass host_names to allow validation against host names
                        if not is_username_valid_for_podcast(username, podcast_name, host_names_for_validation):
                            logger.info(f"Rejecting {platform_name} URL for '{podcast_name}' (manual validation failed): {field_value}")
                            setattr(structured_output, field_name, None)
                        else:
                            # Manual validation passed - now do AI validation
                            logger.debug(f"Manual validation passed for {platform_name} URL: {field_value}")

                            # AI VALIDATION (Second layer of defense)
                            ai_valid = await self._validate_url_with_ai(
                                url=field_value,
                                podcast_name=podcast_name,
                                platform=platform_name,
                                host_names=host_names_for_validation
                            )

                            if not ai_valid:
                                logger.warning(f"Rejecting {platform_name} URL for '{podcast_name}' (AI validation failed): {field_value}")
                                setattr(structured_output, field_name, None)
                            else:
                                logger.info(f"✓ Accepted {platform_name} URL for '{podcast_name}' (both validations passed): {field_value}")

        else:
            logger.warning(f"Gemini structured parsing did not return data for '{podcast_name}'.")
        
        return structured_output

    async def _create_or_link_hosts(self, media_id: int, host_names: List[str]):
        """Creates or links hosts in the people and media_people tables."""
        if not host_names:
            return

        for host_name in host_names:
            if not host_name or not isinstance(host_name, str):
                continue
            
            # Check if a person with this name already exists
            existing_person = await people_queries.get_person_by_full_name(host_name)
            
            person_id = None
            if existing_person:
                person_id = existing_person['person_id']
                logger.info(f"Found existing person record for host '{host_name}' (ID: {person_id}).")
            else:
                # Create a new person record for the host
                logger.info(f"Host '{host_name}' not found. Creating a new person record without an email.")
                new_person_data = {
                    "full_name": host_name,
                    "role": "host",
                    "email": None # Explicitly set to None
                }
                created_person = await people_queries.create_person_in_db(new_person_data)
                if created_person:
                    person_id = created_person['person_id']
                    logger.info(f"Created new person record for host '{host_name}' (ID: {person_id}).")
            
            if person_id:
                # Create the link in the media_people table
                await media_queries.link_person_to_media(media_id, person_id, 'host')

    async def enrich_podcast_profile(
        self, 
        initial_media_data: Dict[str, Any]
    ) -> Optional[EnrichedPodcastProfile]:
        if not initial_media_data or not initial_media_data.get('media_id'):
            logger.error("EnrichmentAgent: Missing initial_media_data or media_id.")
            return None
        
        media_id = initial_media_data.get('media_id')
        podcast_name = initial_media_data.get('name') or initial_media_data.get('title') or 'Unknown Podcast'
        logger.info(f"Starting enrichment for media_id: {media_id}, Name: {podcast_name}")

        gemini_output = await self._discover_initial_info_with_gemini_and_tavily(initial_media_data)

        # *** NEW: Process hosts immediately after discovery ***
        if gemini_output and gemini_output.host_names:
            await self._create_or_link_hosts(media_id, gemini_output.host_names)
        
        # Update podcast name if discovered
        if gemini_output and gemini_output.podcast_name and podcast_name == 'Unknown Podcast':
            podcast_name = gemini_output.podcast_name
            # Update the initial_data so it gets saved later
            initial_media_data['name'] = podcast_name
            initial_media_data['title'] = podcast_name
            logger.info(f"Updated podcast name from 'Unknown Podcast' to '{podcast_name}' for media_id: {media_id}")
        
        urls_to_scrape: Dict[str, Set[str]] = {
            'twitter': set(), 'linkedin_company': set(), 'instagram': set(),
            'tiktok': set(), 'facebook': set(), 'youtube': set()
        }

        def add_url_if_valid(platform_key: str, url_value: Any):
            if url_value:
                url_str = str(url_value).strip()
                if url_str and url_str.lower() != 'null' and url_str.startswith('http'):
                    urls_to_scrape[platform_key].add(self._normalize_social_url(url_str))

        if gemini_output:
            add_url_if_valid('twitter', gemini_output.podcast_twitter_url)
            add_url_if_valid('linkedin_company', gemini_output.podcast_linkedin_url)
            add_url_if_valid('instagram', gemini_output.podcast_instagram_url)
            add_url_if_valid('tiktok', gemini_output.podcast_tiktok_url)
            add_url_if_valid('facebook', gemini_output.podcast_facebook_url)
            add_url_if_valid('youtube', gemini_output.podcast_youtube_url)
        
        social_scraping_results: Dict[str, Optional[Dict[str, Any]]] = {}
        if not self.social_discovery_service:
            logger.warning("SocialDiscoveryService not available. Skipping social media scraping.")
        else:
            # --- NEW FIX: Add the actual scraping logic here ---
            logger.info(f"Scraping social media URLs for media_id: {media_id}")
            
            # Create tasks for each platform that has URLs to scrape
            scraping_tasks = []
            if urls_to_scrape['twitter']:
                scraping_tasks.append(self.social_discovery_service.get_twitter_data_for_urls(list(urls_to_scrape['twitter'])))
            if urls_to_scrape['instagram']:
                scraping_tasks.append(self.social_discovery_service.get_instagram_data_for_urls(list(urls_to_scrape['instagram'])))
            if urls_to_scrape['tiktok']:
                scraping_tasks.append(self.social_discovery_service.get_tiktok_data_for_urls(list(urls_to_scrape['tiktok'])))
            # Add other platforms like linkedin_company if implemented

            # Run all scraping tasks concurrently
            if scraping_tasks:
                results_list = await asyncio.gather(*scraping_tasks, return_exceptions=True)
                
                # Process results and merge them into social_scraping_results
                for result in results_list:
                    if isinstance(result, dict):
                        social_scraping_results.update(result)
                    elif isinstance(result, Exception):
                        logger.error(f"A social scraping task failed: {result}")
            
            logger.info(f"Social scraping finished. Found data for {len(social_scraping_results)} profiles.")
            
            # Transform URL-keyed results to platform-keyed results for data merger
            transformed_social_results = {}
            for url, social_data in social_scraping_results.items():
                if not social_data:
                    continue
                    
                url_lower = url.lower()
                if 'twitter.com' in url_lower or 'x.com' in url_lower:
                    transformed_social_results['podcast_twitter'] = social_data
                elif 'instagram.com' in url_lower:
                    transformed_social_results['podcast_instagram'] = social_data
                elif 'tiktok.com' in url_lower:
                    transformed_social_results['podcast_tiktok'] = social_data
                elif 'linkedin.com/company' in url_lower:
                    transformed_social_results['podcast_linkedin_company'] = social_data
                elif 'facebook.com' in url_lower:
                    transformed_social_results['podcast_facebook'] = social_data
                elif 'youtube.com' in url_lower:
                    transformed_social_results['podcast_youtube'] = social_data
            
            logger.info(f"Transformed social results: {list(transformed_social_results.keys())}")
            # --- END OF NEW FIX ---
        
        if not self.data_merger_service:
            logger.error("DataMergerService not available. Cannot produce final EnrichedPodcastProfile.")
            return None

        final_enriched_profile = self.data_merger_service.merge_podcast_data(
            initial_db_data=initial_media_data,
            gemini_enrichment=gemini_output, 
            social_media_results=transformed_social_results
        )

        if final_enriched_profile:
            profile_name = getattr(final_enriched_profile, 'name', None) or getattr(final_enriched_profile, 'title', None) or 'Unknown'
            logger.info(f"Successfully enriched profile for media_id: {media_id}, Name: {profile_name}")
        else:
            logger.error(f"Data merging failed for media_id: {media_id}")

        return final_enriched_profile