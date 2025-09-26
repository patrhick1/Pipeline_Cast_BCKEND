#!/usr/bin/env python3
"""
AI-Enhanced Podcast Episode Enrichment Script

This script:
1. Fetches records from the "Best Pitches" view in Campaign Manager
2. Uses RSS Feed URL to search for podcasts on Podscan (with ListenNotes fallback)
3. Fetches recent episodes (up to 50) that have guests
4. Uses AI to intelligently extract guest information from episodes
5. Stores results in an Excel file with two sheets:
   - Podcasts sheet: Basic podcast information
   - Episodes sheet: Episode details with guest information
"""

import os
import sys
import logging
import json
import asyncio
from datetime import datetime
from typing import Dict, List, Optional, Any, Literal
import pandas as pd
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, ConfigDict, HttpUrl, EmailStr
from typing_extensions import Annotated
from pydantic.types import StringConstraints
import requests
from bs4 import BeautifulSoup
from email.utils import parsedate_to_datetime
import hashlib
import urllib3

# Suppress SSL warnings when using verify=False
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Add project root to path
project_root = os.path.abspath(os.path.dirname(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from podcast_outreach.legacy.airtable_service import PodcastService
from podcast_outreach.integrations.podscan import PodscanAPIClient
from podcast_outreach.integrations.listen_notes import ListenNotesAPIClient
from podcast_outreach.services.ai.gemini_client import GeminiService

# Load environment variables
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# Custom type for Twitter handles (no @, 1-15 chars)
TwitterHandle = Annotated[
    str,
    StringConstraints(
        pattern=r'^[A-Za-z0-9_]{1,15}$',
        strip_whitespace=True
    )
]


class GuestInfoModel(BaseModel):
    """Pydantic v2 model for guest information validation with strong typing."""
    model_config = ConfigDict(
        extra='ignore',  # Ignore unexpected keys from AI
        validate_default=True  # Validate defaults on initialization
    )

    guest_names: List[str] = Field(default_factory=list)
    guest_titles: List[str] = Field(default_factory=list)
    guest_companies: List[str] = Field(default_factory=list)
    guest_linkedin_urls: List[HttpUrl] = Field(default_factory=list)
    guest_twitter_handles: List[TwitterHandle] = Field(default_factory=list)
    guest_websites: List[HttpUrl] = Field(default_factory=list)
    guest_emails: List[EmailStr] = Field(default_factory=list)
    has_guests: bool = False
    confidence: Literal['high', 'medium', 'low'] = 'low'

    @field_validator('guest_names', 'guest_titles', 'guest_companies', mode='before')
    @classmethod
    def clean_generic_lists(cls, v):
        """Clean and deduplicate generic text lists."""
        if v is None:
            return []
        if not isinstance(v, list):
            v = [v]

        cleaned = []
        for item in v:
            s = '' if item is None else str(item).strip()
            if s:
                cleaned.append(s)

        # Deduplicate while preserving order
        seen = set()
        deduped = []
        for x in cleaned:
            if x not in seen:
                seen.add(x)
                deduped.append(x)
        return deduped

    @field_validator('guest_linkedin_urls', 'guest_websites', mode='before')
    @classmethod
    def clean_url_lists(cls, v):
        """Clean URL lists - HttpUrl will validate structure."""
        if v is None:
            return []
        if not isinstance(v, list):
            v = [v]

        cleaned = []
        for item in v:
            if not item:
                continue
            url_str = str(item).strip()
            # Ensure LinkedIn URLs have proper format
            if 'linkedin' in url_str.lower() and not url_str.startswith('http'):
                url_str = 'https://' + url_str
            # Ensure websites have protocol
            elif url_str and not url_str.startswith(('http://', 'https://')):
                url_str = 'https://' + url_str
            if url_str:
                cleaned.append(url_str)

        # Deduplicate while preserving order
        seen = set()
        deduped = []
        for x in cleaned:
            if x not in seen:
                seen.add(x)
                deduped.append(x)
        return deduped

    @field_validator('guest_twitter_handles', mode='before')
    @classmethod
    def clean_handles(cls, v):
        """Clean Twitter/X handles - remove @ and validate."""
        if v is None:
            return []
        if not isinstance(v, list):
            v = [v]

        cleaned = []
        for h in v:
            if not h:
                continue
            s = str(h).strip()
            # Remove @ prefix if present
            if s.startswith('@'):
                s = s[1:]
            # Only add valid handles
            if s and len(s) <= 15 and s.replace('_', '').isalnum():
                cleaned.append(s)

        # Deduplicate while preserving order
        seen = set()
        deduped = []
        for x in cleaned:
            if x not in seen:
                seen.add(x)
                deduped.append(x)
        return deduped

    @field_validator('guest_emails', mode='before')
    @classmethod
    def clean_emails(cls, v):
        """Clean email list - EmailStr will validate format."""
        if v is None:
            return []
        if not isinstance(v, list):
            v = [v]

        # Remove whitespace and empty values, normalize to lowercase
        cleaned = [str(x).strip().lower() for x in v if x and '@' in str(x)]

        # Deduplicate while preserving order
        seen = set()
        deduped = []
        for email in cleaned:
            if email not in seen:
                seen.add(email)
                deduped.append(email)
        return deduped


class AIGuestExtractor:
    """Uses AI to extract guest information from episode data."""

    def __init__(self):
        """Initialize the AI client."""
        self.gemini_service = GeminiService()

    async def extract_guest_info_with_ai(self, episode_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Use AI to intelligently extract guest information from episode data.

        Args:
            episode_data: Episode dictionary with title, description, etc.

        Returns:
            Dictionary with guest information
        """
        # Prepare the prompt template
        prompt_template = """Analyze the following podcast episode information and extract guest details.

Please identify:
1. Guest name(s) - actual people who were interviewed or featured as guests
2. Their professional title(s)
3. Company/organization they work for
4. Any social media handles mentioned (LinkedIn, Twitter, etc.)
5. Websites or email addresses mentioned

IMPORTANT:
- Only extract actual guest names, not hosts or people merely mentioned in passing
- If no clear guest is identified (e.g., solo episodes, general discussion), return empty lists
- Be conservative - only include information you're confident about

{format_instructions}

Content to analyze:
{user_query}
"""

        # Prepare the content for AI analysis
        content = f"""
Episode Title: {episode_data.get('episode_title', '')}

Episode Description: {episode_data.get('episode_description', '') or episode_data.get('description', '')}

Episode Transcript (if available): {episode_data.get('episode_transcript', '')[:2000] if episode_data.get('episode_transcript') else 'Not available'}
"""

        try:
            # Use Gemini's structured output method
            guest_info_result = await self.gemini_service.get_structured_data(
                prompt_template_str=prompt_template,
                user_query=content,
                output_model=GuestInfoModel,
                temperature=0.1,
                workflow="guest_extraction"
            )

            if guest_info_result:
                return guest_info_result.model_dump()
            else:
                logger.warning(f"No structured data returned for episode: {episode_data.get('episode_title')}")
                return GuestInfoModel().model_dump()

        except Exception as e:
            logger.error(f"AI extraction error for episode {episode_data.get('episode_title')}: {e}")
            return self._empty_guest_info()

    def _empty_guest_info(self) -> Dict[str, Any]:
        """Return empty guest info structure using Pydantic model."""
        empty_model = GuestInfoModel()
        return empty_model.model_dump()


class PodcastEpisodeEnricher:
    """Main class for enriching podcast episodes with guest information."""

    def __init__(self, use_ai=True, excel_file='best_pitches_episodes_database.xlsx'):
        """Initialize API clients and services."""
        self.airtable_service = PodcastService()
        self.podscan_client = PodscanAPIClient()
        self.listennotes_client = ListenNotesAPIClient()

        # Initialize AI extractor if enabled
        self.use_ai = use_ai
        if use_ai:
            self.ai_extractor = AIGuestExtractor()

        # Excel file for persistent storage
        self.excel_file = excel_file

        # Storage for results
        self.podcasts_data = []
        self.episodes_data = []

        # Load existing data if file exists
        self.existing_podcasts_df = None
        self.existing_episodes_df = None
        self.load_existing_data()

        # Track AI usage for cost monitoring
        self.ai_calls = 0

    def load_existing_data(self):
        """Load existing data from Excel file if it exists."""
        if os.path.exists(self.excel_file):
            try:
                logger.info(f"Loading existing data from {self.excel_file}")
                self.existing_podcasts_df = pd.read_excel(self.excel_file, sheet_name='Podcasts')
                self.existing_episodes_df = pd.read_excel(self.excel_file, sheet_name='Episodes')
                print(f"[INFO] Loaded existing database with {len(self.existing_podcasts_df)} podcasts and {len(self.existing_episodes_df)} episodes")
            except Exception as e:
                logger.warning(f"Could not load existing Excel file: {e}")
                self.existing_podcasts_df = None
                self.existing_episodes_df = None
        else:
            print(f"[INFO] No existing database found. Will create new file: {self.excel_file}")

    def is_podcast_processed(self, airtable_id: str) -> bool:
        """Check if a podcast has already been fully processed."""
        if self.existing_podcasts_df is not None:
            processed = self.existing_podcasts_df[
                (self.existing_podcasts_df['airtable_id'] == airtable_id) &
                (self.existing_podcasts_df['status'] == 'completed')
            ]
            return not processed.empty
        return False

    def get_existing_episodes_count(self, podcast_name: str) -> int:
        """Get count of existing episodes for a podcast."""
        if self.existing_episodes_df is not None:
            return len(self.existing_episodes_df[self.existing_episodes_df['podcast_name'] == podcast_name])
        return 0

    def fetch_podcast_episodes_podscan(self, podcast_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Fetch episodes from Podscan for a given podcast with pagination.

        Args:
            podcast_id: Podscan podcast ID
            limit: Maximum number of episodes to fetch (default 100)

        Returns:
            List of episode dictionaries
        """
        try:
            episodes = []
            per_page = 50  # Podscan returns max 50 per page
            pages_needed = (limit + per_page - 1) // per_page  # Calculate pages needed

            for page in range(1, pages_needed + 1):
                if len(episodes) >= limit:
                    break

                logger.info(f"Fetching Podscan episodes page {page} for podcast {podcast_id}")

                try:
                    fetched_episodes = self.podscan_client.get_podcast_episodes(
                        podcast_id,
                        per_page=min(per_page, limit - len(episodes)),
                        order_by='posted_at',
                        order_dir='desc',  # Most recent first
                        page=page
                    )

                    if not fetched_episodes:
                        break  # No more episodes available

                    episodes.extend(fetched_episodes)

                    # If we got fewer episodes than requested, we've reached the end
                    if len(fetched_episodes) < per_page:
                        break

                except Exception as api_error:
                    logger.warning(f"Podscan API error on page {page}: {api_error}")
                    break

            logger.info(f"Fetched total of {len(episodes)} episodes from Podscan for podcast {podcast_id}")
            return episodes[:limit]

        except Exception as e:
            logger.error(f"Error fetching Podscan episodes for {podcast_id}: {e}")
            return []

    def fetch_podcast_episodes_listennotes(self, podcast_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Fetch episodes from ListenNotes for a given podcast with pagination support.

        Note: ListenNotes free tier returns only 10 latest episodes per request.
        For pagination, we use next_episode_pub_date parameter.

        Args:
            podcast_id: ListenNotes podcast ID
            limit: Maximum number of episodes to fetch (default 100)

        Returns:
            List of episode dictionaries
        """
        try:
            all_episodes = []
            next_episode_pub_date = None
            max_iterations = 10  # Safety limit (100 episodes max with 10 per request)

            for iteration in range(max_iterations):
                if len(all_episodes) >= limit:
                    break

                logger.info(f"Fetching ListenNotes episodes page {iteration + 1} for podcast {podcast_id}")

                # Fetch episodes with pagination
                try:
                    episodes_response = self.listennotes_client._request(
                        "GET",
                        f"podcasts/{podcast_id}",
                        params={
                            "sort": "recent_first",
                            "next_episode_pub_date": next_episode_pub_date
                        } if next_episode_pub_date else {"sort": "recent_first"}
                    )
                except Exception as api_error:
                    logger.warning(f"ListenNotes API error on iteration {iteration + 1}: {api_error}")
                    break

                episodes = episodes_response.get('episodes', [])

                if not episodes:
                    break  # No more episodes

                # Add episodes to our collection
                all_episodes.extend(episodes)

                # Check if there are more episodes to fetch
                # ListenNotes provides next_episode_pub_date for pagination
                next_episode_pub_date = episodes_response.get('next_episode_pub_date')

                if not next_episode_pub_date:
                    break  # No more pages available

                # If we got fewer than 10 episodes, we've reached the end
                if len(episodes) < 10:
                    break

            logger.info(f"Fetched total of {len(all_episodes)} episodes from ListenNotes for podcast {podcast_id}")

            # Convert to standardized format
            standardized_episodes = []
            for ep in all_episodes[:limit]:
                standardized_ep = {
                    'episode_id': ep.get('id'),
                    'episode_title': ep.get('title'),
                    'episode_description': ep.get('description'),
                    'description': ep.get('description'),  # Add duplicate for compatibility
                    'episode_url': ep.get('listennotes_url'),
                    'episode_audio_url': ep.get('audio'),
                    'posted_at': ep.get('pub_date_ms'),
                }
                standardized_episodes.append(standardized_ep)

            return standardized_episodes

        except Exception as e:
            logger.error(f"Error fetching ListenNotes episodes for {podcast_id}: {e}")
            return []

    def fetch_podcast_episodes_rss(self, rss_feed: str, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Fetch podcast episodes directly from RSS feed.

        Args:
            rss_feed: URL of the RSS feed
            limit: Maximum number of episodes to fetch

        Returns:
            List of episode dictionaries in standardized format
        """
        try:
            logger.info(f"Fetching episodes from RSS feed: {rss_feed}")

            # Fetch RSS feed with headers to avoid 403 errors
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'application/rss+xml, application/xml, text/xml, */*'
            }
            response = requests.get(rss_feed, timeout=30, headers=headers, verify=False)
            response.raise_for_status()

            # Parse XML with BeautifulSoup
            soup = BeautifulSoup(response.content, 'xml')

            # Find all episodes (items)
            items = soup.find_all('item')[:limit]

            if not items:
                logger.warning(f"No items found in RSS feed: {rss_feed}")
                return []

            standardized_episodes = []

            for item in items:
                # Extract episode data from RSS item
                title = item.find('title')
                description = item.find('description')
                link = item.find('link')
                pub_date = item.find('pubDate')
                enclosure = item.find('enclosure')

                # Some feeds use different tags
                if not description:
                    description = item.find('content:encoded') or item.find('summary')

                # Generate a unique ID using hash
                episode_id = None
                if title:
                    # Create a unique ID from title and pub_date
                    id_string = f"{title.text}_{pub_date.text if pub_date else ''}"
                    episode_id = hashlib.md5(id_string.encode()).hexdigest()

                # Parse publication date
                posted_at = None
                if pub_date:
                    try:
                        posted_at = parsedate_to_datetime(pub_date.text)
                        # Convert to milliseconds for consistency
                        posted_at = int(posted_at.timestamp() * 1000) if posted_at else None
                    except:
                        posted_at = pub_date.text

                # Get audio URL from enclosure
                audio_url = None
                if enclosure and enclosure.get('url'):
                    audio_url = enclosure.get('url')

                standardized_ep = {
                    'episode_id': episode_id,
                    'episode_title': title.text if title else '',
                    'episode_description': description.text if description else '',
                    'description': description.text if description else '',
                    'episode_url': link.text if link else '',
                    'episode_audio_url': audio_url,
                    'posted_at': posted_at,
                }

                standardized_episodes.append(standardized_ep)

            logger.info(f"Successfully fetched {len(standardized_episodes)} episodes from RSS feed")
            return standardized_episodes

        except requests.RequestException as e:
            logger.error(f"Error fetching RSS feed {rss_feed}: {e}")
            return []
        except Exception as e:
            logger.error(f"Error parsing RSS feed {rss_feed}: {e}")
            return []

    async def process_podcast(self, airtable_record: Dict[str, Any], episode_limit: int = 100, force_reprocess: bool = False) -> Dict[str, Any]:
        """
        Process a single podcast record from Airtable.

        Args:
            airtable_record: Record from Campaign Manager table
            episode_limit: Maximum episodes to process per podcast
            force_reprocess: Force reprocessing even if already completed

        Returns:
            Dictionary with podcast and episode information
        """
        record_id = airtable_record['id']
        fields = airtable_record.get('fields', {})

        # Get podcast information
        podcast_name = fields.get('Podcast', 'Unknown')
        rss_feed = fields.get('RSS Feed', '')

        # Handle case where RSS Feed might be a list
        if isinstance(rss_feed, list):
            rss_feed = rss_feed[0] if rss_feed else ''

        # Check if already processed
        if not force_reprocess and self.is_podcast_processed(record_id):
            existing_episodes = self.get_existing_episodes_count(podcast_name)
            print(f"\n[SKIPPED] {podcast_name} - already processed ({existing_episodes} episodes in database)")
            return None

        result = {
            'airtable_id': record_id,
            'podcast_name': podcast_name,
            'rss_feed': rss_feed,
            'source': None,
            'podcast_id': None,
            'episodes_found': 0,
            'episodes_with_guests': 0,
            'ai_calls_used': 0,
            'status': 'pending',
            'processed_date': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }

        if not rss_feed:
            logger.warning(f"No RSS feed for podcast: {podcast_name}")
            result['status'] = 'no_rss_feed'
            return result

        print(f"\nProcessing podcast: {podcast_name}")
        print(f"  RSS Feed: {rss_feed}")

        # Try Podscan first
        podcast_data = None
        episodes = []

        try:
            logger.info(f"Searching Podscan for RSS: {rss_feed}")
            podcast_data = self.podscan_client.search_podcast_by_rss(rss_feed)

            if podcast_data:
                result['source'] = 'Podscan'
                result['podcast_id'] = podcast_data.get('podcast_id')
                print(f"  [FOUND] Podcast on Podscan: ID={result['podcast_id']}")

                # Fetch episodes from Podscan
                episodes = self.fetch_podcast_episodes_podscan(result['podcast_id'], limit=episode_limit)

        except Exception as e:
            logger.error(f"Podscan error for {podcast_name}: {e}")

        # Fallback to ListenNotes if Podscan didn't work
        if not podcast_data or not episodes:
            try:
                logger.info(f"Searching ListenNotes for RSS: {rss_feed}")
                podcast_data = self.listennotes_client.lookup_podcast_by_rss(rss_feed)

                if podcast_data:
                    result['source'] = 'ListenNotes'
                    result['podcast_id'] = podcast_data.get('id')
                    print(f"  [FOUND] Podcast on ListenNotes: ID={result['podcast_id']}")

                    # Fetch episodes from ListenNotes
                    episodes = self.fetch_podcast_episodes_listennotes(result['podcast_id'], limit=episode_limit)

            except Exception as e:
                logger.error(f"ListenNotes error for {podcast_name}: {e}")

        # Final fallback to RSS parsing if both APIs failed
        if not episodes and rss_feed:
            try:
                logger.info(f"Both APIs failed, falling back to RSS parsing for: {rss_feed}")
                print(f"  [RSS FALLBACK] Fetching episodes directly from RSS feed")

                episodes = self.fetch_podcast_episodes_rss(rss_feed, limit=episode_limit)

                if episodes:
                    result['source'] = 'RSS'
                    result['podcast_id'] = f"rss_{hashlib.md5(rss_feed.encode()).hexdigest()[:12]}"
                    print(f"  [SUCCESS] Fetched {len(episodes)} episodes from RSS")

                    # Create minimal podcast_data for consistency
                    podcast_data = {
                        'name': podcast_name,
                        'rss': rss_feed,
                        'id': result['podcast_id']
                    }
                else:
                    print(f"  [FAILED] No episodes found in RSS feed")

            except Exception as e:
                logger.error(f"RSS parsing error for {podcast_name}: {e}")
                print(f"  [ERROR] RSS parsing failed: {e}")

        if not podcast_data and not episodes:
            print(f"  [NOT FOUND] Podcast not found on any platform and RSS parsing failed")
            result['status'] = 'not_found'
            return result

        # Process episodes
        result['episodes_found'] = len(episodes)
        print(f"  Found {len(episodes)} episodes")

        # Extract guest information from each episode
        episodes_with_guests = 0
        ai_calls_for_podcast = 0

        for idx, episode in enumerate(episodes):
            print(f"    Processing episode {idx+1}/{len(episodes)}: {episode.get('episode_title', '')[:50]}...")

            # Extract guest information using AI
            if self.use_ai:
                guest_info = await self.ai_extractor.extract_guest_info_with_ai(episode)
                self.ai_calls += 1
                ai_calls_for_podcast += 1
            else:
                # Fallback to empty info if AI is disabled
                guest_info = {
                    'guest_names': [],
                    'guest_titles': [],
                    'guest_companies': [],
                    'guest_linkedin_urls': [],
                    'guest_twitter_handles': [],
                    'guest_websites': [],
                    'guest_emails': [],
                    'has_guests': False,
                    'confidence': 'low'  # Keep consistent with Literal type
                }

            # Check if we found any guests
            has_guests = guest_info.get('has_guests', False)
            if has_guests:
                episodes_with_guests += 1

            # Store episode data with safe string joining
            def safe_join(items):
                """Safely join list items, filtering out None values and converting to strings."""
                if not items:
                    return ''
                # Filter None values and convert all to strings (handles HttpUrl, EmailStr types)
                return ', '.join(str(item) for item in items if item is not None)

            episode_record = {
                'podcast_name': podcast_name,
                'podcast_id': result['podcast_id'],
                'source': result['source'],
                'episode_id': episode.get('episode_id'),
                'episode_title': episode.get('episode_title', ''),
                'episode_url': episode.get('episode_url', ''),
                'posted_at': episode.get('posted_at', ''),
                'has_guests': has_guests,
                'guest_names': safe_join(guest_info.get('guest_names', [])),
                'guest_titles': safe_join(guest_info.get('guest_titles', [])),
                'guest_companies': safe_join(guest_info.get('guest_companies', [])),
                'guest_linkedin_urls': safe_join(guest_info.get('guest_linkedin_urls', [])),
                'guest_twitter_handles': safe_join(guest_info.get('guest_twitter_handles', [])),
                'guest_websites': safe_join(guest_info.get('guest_websites', [])),
                'guest_emails': safe_join(guest_info.get('guest_emails', [])),
                'extraction_confidence': guest_info.get('confidence', 'unknown')
            }
            self.episodes_data.append(episode_record)

        result['episodes_with_guests'] = episodes_with_guests
        result['ai_calls_used'] = ai_calls_for_podcast
        result['status'] = 'completed'

        print(f"  Episodes with guests: {episodes_with_guests}")
        if self.use_ai:
            print(f"  AI calls used: {ai_calls_for_podcast}")

        # Store podcast summary
        self.podcasts_data.append(result)

        return result

    async def run(self, view_name: str = "Best Pitches", podcast_limit: Optional[int] = None, episodes_per_podcast: int = 100, force_reprocess: bool = False):
        """
        Run the enrichment process.

        Args:
            view_name: Name of the Airtable view to process
            podcast_limit: Maximum number of podcasts to process (None for all)
            episodes_per_podcast: Maximum episodes to process per podcast
            force_reprocess: Force reprocessing even if already completed
        """
        print("\n" + "="*80)
        print("AI-ENHANCED PODCAST EPISODE ENRICHMENT")
        print("="*80)
        print(f"Database: {self.excel_file}")
        print(f"View: {view_name}")
        print(f"AI Extraction: {'Enabled' if self.use_ai else 'Disabled'}")
        print(f"Force Reprocess: {'Yes' if force_reprocess else 'No'}")
        if podcast_limit:
            print(f"Podcast Limit: {podcast_limit}")
        print(f"Episodes per podcast: {episodes_per_podcast}")
        print("="*80 + "\n")

        try:
            # Fetch records from Airtable
            print("Fetching records from Campaign Manager...")
            records = self.airtable_service.get_records_from_view('Campaign Manager', view_name)
            print(f"Found {len(records)} total records\n")

            # Filter records with RSS Feed
            records_with_rss = [r for r in records if r.get('fields', {}).get('RSS Feed')]
            print(f"Found {len(records_with_rss)} records with RSS Feed\n")

            if podcast_limit:
                records_with_rss = records_with_rss[:podcast_limit]
                print(f"Limited to {len(records_with_rss)} podcasts\n")

            # Process each podcast
            print("Processing podcasts...")
            print("-" * 60)

            skipped_count = 0
            processed_count = 0

            for idx, record in enumerate(records_with_rss, 1):
                print(f"\n[{idx}/{len(records_with_rss)}]", end="")
                result = await self.process_podcast(record, episode_limit=episodes_per_podcast, force_reprocess=force_reprocess)

                if result is None:
                    skipped_count += 1
                else:
                    processed_count += 1

            print("\n" + "-" * 60)
            print(f"\nProcessing Summary:")
            print(f"  Processed: {processed_count} podcasts")
            print(f"  Skipped (already complete): {skipped_count} podcasts")

            # Save results to Excel
            self.save_results()

            # Print summary
            self.print_summary()

        except Exception as e:
            logger.error(f"Fatal error during enrichment: {e}")
            print(f"\n[ERROR] Fatal error: {e}")
            raise

    def save_results(self):
        """Save/update results to the persistent Excel file."""
        print(f"\nUpdating database: {self.excel_file}...")

        try:
            # Prepare new data
            new_podcasts_df = pd.DataFrame(self.podcasts_data) if self.podcasts_data else pd.DataFrame()
            new_episodes_df = pd.DataFrame(self.episodes_data) if self.episodes_data else pd.DataFrame()

            # Combine with existing data
            if self.existing_podcasts_df is not None and not new_podcasts_df.empty:
                # Remove old entries for podcasts we're updating
                updated_ids = new_podcasts_df['airtable_id'].tolist()
                existing_filtered = self.existing_podcasts_df[~self.existing_podcasts_df['airtable_id'].isin(updated_ids)]
                combined_podcasts_df = pd.concat([existing_filtered, new_podcasts_df], ignore_index=True)
            elif self.existing_podcasts_df is not None:
                combined_podcasts_df = self.existing_podcasts_df
            elif not new_podcasts_df.empty:
                combined_podcasts_df = new_podcasts_df
            else:
                # Create empty dataframe with columns
                combined_podcasts_df = pd.DataFrame(columns=['airtable_id', 'podcast_name', 'rss_feed', 'source',
                                                            'podcast_id', 'episodes_found', 'episodes_with_guests',
                                                            'ai_calls_used', 'status', 'processed_date'])

            if self.existing_episodes_df is not None and not new_episodes_df.empty:
                # Remove old episodes for podcasts we're updating
                updated_podcasts = new_episodes_df['podcast_name'].unique().tolist()
                existing_filtered = self.existing_episodes_df[~self.existing_episodes_df['podcast_name'].isin(updated_podcasts)]
                combined_episodes_df = pd.concat([existing_filtered, new_episodes_df], ignore_index=True)
            elif self.existing_episodes_df is not None:
                combined_episodes_df = self.existing_episodes_df
            elif not new_episodes_df.empty:
                combined_episodes_df = new_episodes_df
            else:
                # Create empty dataframe with columns
                combined_episodes_df = pd.DataFrame(columns=['podcast_name', 'podcast_id', 'source', 'episode_id',
                                                            'episode_title', 'episode_url', 'posted_at', 'has_guests',
                                                            'guest_names', 'guest_titles', 'guest_companies',
                                                            'guest_linkedin_urls', 'guest_twitter_handles',
                                                            'guest_websites', 'guest_emails', 'extraction_confidence'])

            # Save to Excel
            with pd.ExcelWriter(self.excel_file, engine='openpyxl') as writer:
                combined_podcasts_df.to_excel(writer, sheet_name='Podcasts', index=False)
                combined_episodes_df.to_excel(writer, sheet_name='Episodes', index=False)

            print(f"[SUCCESS] Database updated:")
            print(f"  Total podcasts: {len(combined_podcasts_df)} ({len(new_podcasts_df)} new/updated)")
            print(f"  Total episodes: {len(combined_episodes_df)} ({len(new_episodes_df)} new)")

            # Update our existing dataframes for next run
            self.existing_podcasts_df = combined_podcasts_df
            self.existing_episodes_df = combined_episodes_df

            return self.excel_file

        except Exception as e:
            print(f"[ERROR] Failed to save results: {e}")
            return None

    def print_summary(self):
        """Print a summary of the enrichment results."""
        print("\n" + "="*80)
        print("ENRICHMENT SUMMARY")
        print("="*80)

        if self.podcasts_data:
            df_podcasts = pd.DataFrame(self.podcasts_data)

            print(f"Total podcasts processed: {len(df_podcasts)}")
            print(f"Podcasts found on Podscan: {len(df_podcasts[df_podcasts['source'] == 'Podscan'])}")
            print(f"Podcasts found on ListenNotes: {len(df_podcasts[df_podcasts['source'] == 'ListenNotes'])}")
            print(f"Podcasts not found: {len(df_podcasts[df_podcasts['status'] == 'not_found'])}")
            print(f"Podcasts without RSS: {len(df_podcasts[df_podcasts['status'] == 'no_rss_feed'])}")

            total_episodes = df_podcasts['episodes_found'].sum()
            total_with_guests = df_podcasts['episodes_with_guests'].sum()
            print(f"\nTotal episodes found: {total_episodes}")
            print(f"Episodes with guests: {total_with_guests}")

            if total_episodes > 0:
                guest_rate = (total_with_guests / total_episodes) * 100
                print(f"Guest identification rate: {guest_rate:.1f}%")

            if self.use_ai:
                print(f"\nTotal AI calls made: {self.ai_calls}")
                # Gemini 2.0 Flash pricing: $0.10 per 1M input tokens, $0.40 per 1M output tokens
                # Estimate ~1000 tokens per call (800 input, 200 output)
                # Cost = (800 * 0.0000001) + (200 * 0.0000004) = $0.00016 per call
                estimated_cost = self.ai_calls * 0.00016  # Gemini 2.0 Flash pricing estimate
                print(f"Estimated AI cost: ${estimated_cost:.4f} (Gemini 2.0 Flash)")

        print("="*80)


def main():
    """Main function to run the enrichment process."""
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(
        description='AI-Enhanced enrichment of podcast episodes with guest information'
    )
    parser.add_argument(
        '--view',
        type=str,
        default='Best Pitches',
        help='Name of the view in Campaign Manager table (default: Best Pitches)'
    )
    parser.add_argument(
        '--podcast-limit',
        type=int,
        default=None,
        help='Maximum number of podcasts to process (default: all)'
    )
    parser.add_argument(
        '--episodes-per-podcast',
        type=int,
        default=100,
        help='Maximum episodes to process per podcast (default: 100)'
    )
    parser.add_argument(
        '--no-ai',
        action='store_true',
        help='Disable AI extraction (for testing/comparison)'
    )
    parser.add_argument(
        '--excel-file',
        type=str,
        default='best_pitches_episodes_database.xlsx',
        help='Excel file for persistent storage (default: best_pitches_episodes_database.xlsx)'
    )
    parser.add_argument(
        '--force-reprocess',
        action='store_true',
        help='Force reprocessing of all podcasts even if already completed'
    )

    args = parser.parse_args()

    async def async_main():
        # Run the enrichment
        enricher = PodcastEpisodeEnricher(
            use_ai=not args.no_ai,
            excel_file=args.excel_file
        )
        await enricher.run(
            view_name=args.view,
            podcast_limit=args.podcast_limit,
            episodes_per_podcast=args.episodes_per_podcast,
            force_reprocess=args.force_reprocess
        )

    # Run the async function
    asyncio.run(async_main())


if __name__ == "__main__":
    main()