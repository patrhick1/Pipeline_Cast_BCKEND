"""
Guest Enricher Service

This service extracts guest information from podcast episodes and enriches them with
LinkedIn profiles and other social media contact information using Tavily search.
"""

import asyncio
import logging
import json
import re
import sys
import os
from typing import Dict, Optional, List, Set, Any
from datetime import datetime, timezone
from pydantic import BaseModel, Field
import psycopg2
from psycopg2.extras import RealDictCursor

# Add the project root to Python path if running as script
if __name__ == "__main__":
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from podcast_outreach.services.ai.tavily_client import async_tavily_search
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)

# --- Pydantic Models for Structured Guest Extraction ---

class GuestInfo(BaseModel):
    """Information about a podcast guest."""
    full_name: str = Field(description="Full name of the guest (first and last name)")
    company: Optional[str] = Field(description="Company or organization the guest represents", default=None)
    title: Optional[str] = Field(description="Professional title or role", default=None)
    linkedin_url: Optional[str] = Field(description="LinkedIn profile URL if found in text or search", default=None)
    twitter_url: Optional[str] = Field(description="Twitter/X profile URL if mentioned", default=None)
    website: Optional[str] = Field(description="Personal or company website", default=None)
    email: Optional[str] = Field(description="Email address if found", default=None)
    unique_identifier: Optional[str] = Field(description="Something unique about this person for search (company, achievement, book, etc.)", default=None)
    contact_found_in_text: bool = Field(description="Whether contact info was found in the episode text", default=False)
    confidence: float = Field(description="Confidence level (0.0 to 1.0) that this information is correct", ge=0.0, le=1.0)
    source: str = Field(description="Source of the information (episode_content, tavily_search, etc.)")

class GuestExtraction(BaseModel):
    """Extracted guest information from podcast episodes."""
    guests: List[GuestInfo] = Field(
        description="List of identified guests with their contact information",
        default_factory=list
    )
    has_guests: bool = Field(
        description="Whether this episode has guests",
        default=False
    )
    extraction_notes: str = Field(
        description="Any notes about the extraction process",
        default=""
    )


class GuestEnricher:
    """
    Service for extracting and enriching guest information from podcast episodes.
    """

    def __init__(self):
        self.gemini_service = GeminiService()

    def _parse_guest_names(self, guest_names_str: str) -> List[str]:
        """
        Parse guest names string into individual names.
        Handles various formats like "John Doe, Jane Smith" or "John Doe & Jane Smith"
        """
        if not guest_names_str:
            return []

        # Split by common separators
        names = re.split(r'[,&;]|\sand\s|\s\&\s', guest_names_str)

        # Clean and filter names
        cleaned_names = []
        for name in names:
            name = name.strip()
            # Filter out common non-name phrases
            if name and not name.lower() in ['guest', 'host', 'various', 'multiple', 'tbd', 'n/a']:
                cleaned_names.append(name)

        return cleaned_names

    async def _search_guest_linkedin(self, guest: GuestInfo, episode_context: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Search for a guest's LinkedIn profile using Tavily with intelligent query.
        """
        # Build smart search query using unique identifiers
        search_parts = [f'"{guest.full_name}"']

        # Add unique identifier from AI extraction
        if guest.unique_identifier:
            search_parts.append(guest.unique_identifier)
        elif guest.company:
            search_parts.append(guest.company)

        # Always add LinkedIn profile to search
        search_parts.append("LinkedIn profile")

        search_query = " ".join(search_parts)

        logger.info(f"Searching for guest LinkedIn: {search_query}")

        try:
            # Use Tavily to search for LinkedIn profile
            results = await async_tavily_search(
                query=search_query,
                max_results=5,
                search_depth="advanced",
                include_answer=True
            )

            if not results or not results.get('results'):
                return None

            # Find LinkedIn URLs in results
            guest_info = {
                'name': guest.full_name,
                'linkedin_url': None,
                'company': guest.company,
                'title': None,
                'website': None,
                'confidence': 0.0
            }

            for result in results['results']:
                url = result.get('url', '')
                title = result.get('title', '')
                content = result.get('content', '')

                # Check if it's a LinkedIn URL
                if 'linkedin.com/in/' in url:
                    # Verify name match in title or content
                    name_parts = guest.full_name.lower().split()
                    if all(part in title.lower() or part in content.lower() for part in name_parts):
                        guest_info['linkedin_url'] = url
                        guest_info['confidence'] = 0.9

                        # Boost confidence if company matches
                        if guest.company and guest.company.lower() in content.lower():
                            guest_info['confidence'] = 0.95

                        # Try to extract title from content
                        title_match = re.search(r'(?:^|\n)([^-\n]*?(?:CEO|CTO|CFO|COO|CMO|Founder|President|Director|Manager|Head of|VP|Vice President)[^-\n]*)',
                                              content, re.IGNORECASE)
                        if title_match:
                            guest_info['title'] = title_match.group(1).strip()

                        break

                # Check for company website
                elif guest.company and guest.company.lower() in url.lower():
                    guest_info['website'] = url

            return guest_info if guest_info['linkedin_url'] else None

        except Exception as e:
            logger.error(f"Error searching for guest {guest.full_name}: {e}")
            return None

    def _extract_context_keywords(self, text: str, max_keywords: int = 3) -> str:
        """
        Extract relevant keywords from episode context for search enhancement.
        """
        if not text:
            return ""

        # Common titles and companies patterns
        patterns = [
            r'\b(?:CEO|CTO|CFO|COO|CMO|Founder|Co-founder|President|Director|Manager|Head of|VP|Vice President)\s+(?:at|of)\s+(\w+(?:\s+\w+)?)\b',
            r'\b(\w+(?:\s+\w+)?)\s+(?:Inc|LLC|Corp|Corporation|Company|Technologies|Software|Solutions)\b',
        ]

        keywords = set()
        for pattern in patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            keywords.update(matches[:max_keywords])

        return ' '.join(list(keywords)[:max_keywords])

    async def _extract_guest_info_from_episode(self, episode_data: Dict[str, Any]) -> List[GuestInfo]:
        """
        Extract structured guest information from episode data using Gemini AI.
        """
        # Prepare the data for the prompt
        user_query = f"""
        Episode Title: {episode_data.get('title', '')}
        Guest Names Field: {episode_data.get('guest_names', '')}
        Episode Summary: {episode_data.get('episode_summary', '')}
        AI Episode Summary: {episode_data.get('ai_episode_summary', '')}
        Podcast Name: {episode_data.get('podcast_name', '')}
        """

        prompt_template = """
        Analyze this podcast episode and extract guest information.

        {user_query}

        Instructions:
        1. Identify ALL guests mentioned in this episode (not the host)
        2. Extract any contact information mentioned (LinkedIn, Twitter, website, email)
        3. Extract their company, title, and any unique identifiers
        4. If LinkedIn URL is mentioned in the text, include it and set contact_found_in_text to true
        5. Include something unique about each guest for search purposes (company name, book title, achievement, etc.)

        Important:
        - Focus on GUESTS, not hosts
        - Look for phrases like "today's guest", "joining us", "welcome", "interviewed"
        - Extract actual URLs if mentioned like "connect on LinkedIn at..."
        - If multiple guests, list them all
        - If no guests (solo episode), set has_guests to false and return empty guests list

        {format_instructions}
        """

        try:
            # Use Gemini's structured output method
            result = await self.gemini_service.get_structured_data(
                prompt_template_str=prompt_template,
                user_query=user_query,
                output_model=GuestExtraction,
                temperature=0.1,
                workflow='guest_extraction'
            )

            if result:
                extraction = result

                if not extraction.has_guests:
                    logger.info("AI determined this episode has no guests")
                    return []

                # Process each extracted guest
                enriched_guests = []
                for guest_info in extraction.guests:
                    # If LinkedIn already found in text, keep it
                    if guest_info.contact_found_in_text and guest_info.linkedin_url:
                        logger.info(f"✅ {guest_info.full_name} - LinkedIn found in episode text")
                        enriched_guests.append(guest_info)
                        continue

                    # Otherwise search for LinkedIn profile
                    logger.info(f"🔍 Searching for {guest_info.full_name}...")
                    search_result = await self._search_guest_linkedin(
                        guest=guest_info,
                        episode_context=episode_data.get('episode_summary', '')
                    )

                    if search_result:
                        # Update guest info with search results
                        guest_info.linkedin_url = search_result.get('linkedin_url')
                        guest_info.confidence = search_result.get('confidence', 0.7)
                        guest_info.source = 'tavily_search'
                        if search_result.get('company') and not guest_info.company:
                            guest_info.company = search_result.get('company')
                        if search_result.get('title') and not guest_info.title:
                            guest_info.title = search_result.get('title')
                    else:
                        # No LinkedIn found, lower confidence
                        guest_info.confidence = 0.3
                        guest_info.source = 'episode_data_only'

                    enriched_guests.append(guest_info)

                    # Rate limiting
                    await asyncio.sleep(1.5)

                return enriched_guests
            else:
                logger.warning("No result from structured data extraction")
                return self._fallback_guest_parsing(episode_data)

        except Exception as e:
            logger.error(f"Error extracting guest info: {e}")
            # Fallback to basic parsing
            return self._fallback_guest_parsing(episode_data)

    def _fallback_guest_parsing(self, episode_data: Dict[str, Any]) -> List[GuestInfo]:
        """Fallback method if AI extraction fails."""
        guest_names = self._parse_guest_names(episode_data.get('guest_names', ''))

        if not guest_names:
            return []

        return [
            GuestInfo(
                full_name=name,
                confidence=0.2,
                source='guest_names_field'
            )
            for name in guest_names
        ]

    async def enrich_episodes_with_guests(self, limit: int = 100) -> Dict[str, int]:
        """
        Find episodes with guests and enrich them with contact information.

        Returns:
            Dict with statistics about the enrichment process
        """
        pool = await get_db_pool()

        logger.info(f"Starting guest enrichment for up to {limit} episodes")

        # Query to find episodes with guests that haven't been enriched
        # Skip episodes that have failed 2+ times
        query = """
        WITH matched_media AS (
            SELECT DISTINCT media_id
            FROM match_suggestions
            WHERE vetting_score >= 50
        )
        SELECT
            e.episode_id,
            e.media_id,
            m.name as podcast_name,
            e.title as episode_title,
            e.guest_names,
            e.episode_summary,
            e.ai_episode_summary,
            e.guest_contacts,
            e.guest_enrichment_attempts,
            e.guest_enrichment_status
        FROM episodes e
        INNER JOIN matched_media mm ON e.media_id = mm.media_id
        JOIN media m ON e.media_id = m.media_id
        WHERE e.guest_names IS NOT NULL
        AND e.guest_names <> ''
        AND (
            e.guest_enrichment_status IN ('pending', 'failed')
            OR e.guest_enrichment_status IS NULL
        )
        AND COALESCE(e.guest_enrichment_attempts, 0) < 2
        AND (
            e.guest_contacts IS NULL
            OR e.guest_contacts = '[]'::jsonb
            OR jsonb_array_length(e.guest_contacts) = 0
        )
        ORDER BY e.episode_id DESC
        LIMIT $1
        """

        async with pool.acquire() as conn:
            rows = await conn.fetch(query, limit)

            if not rows:
                logger.info("No episodes with guests found for enrichment")
                return {
                    "total": 0,
                    "episodes_processed": 0,
                    "enriched": 0,
                    "failed": 0,
                    "guests_found": 0,
                    "linkedin_profiles_found": 0
                }

            logger.info(f"Found {len(rows)} episodes with guests to enrich")

            stats = {
                "total": len(rows),
                "episodes_processed": 0,
                "enriched": 0,
                "failed": 0,
                "guests_found": 0,
                "linkedin_profiles_found": 0
            }

            for row in rows:
                episode_data = dict(row)
                episode_id = episode_data['episode_id']
                current_attempts = episode_data.get('guest_enrichment_attempts', 0)

                # First, mark as in_progress and increment attempts
                await conn.execute("""
                    UPDATE episodes
                    SET guest_enrichment_status = 'in_progress',
                        guest_enrichment_attempts = COALESCE(guest_enrichment_attempts, 0) + 1,
                        guest_enrichment_last_attempt = NOW()
                    WHERE episode_id = $1
                """, episode_id)

                try:
                    # Extract and enrich guest information
                    guests = await self._extract_guest_info_from_episode(episode_data)

                    if guests:
                        # Convert GuestInfo objects to dictionaries for JSON storage
                        guest_contacts = []
                        for guest in guests:
                            guest_dict = {
                                'name': guest.full_name,
                                'company': guest.company,
                                'title': guest.title,
                                'linkedin_url': guest.linkedin_url,
                                'twitter_url': guest.twitter_url,
                                'website': guest.website,
                                'email': guest.email,
                                'confidence': guest.confidence,
                                'source': guest.source,
                                'enriched_at': datetime.utcnow().isoformat()
                            }
                            guest_contacts.append(guest_dict)
                            stats['guests_found'] += 1
                            if guest.linkedin_url:
                                stats['linkedin_profiles_found'] += 1

                        # Update episode with guest_contacts JSON and mark as completed
                        update_query = """
                        UPDATE episodes
                        SET guest_contacts = $2::jsonb,
                            guest_enrichment_status = 'completed',
                            guest_enrichment_error = NULL,
                            updated_at = NOW()
                        WHERE episode_id = $1
                        """
                        await conn.execute(update_query, episode_id, json.dumps(guest_contacts))

                        stats['enriched'] += 1
                        logger.info(
                            f"Enriched {len(guests)} guests for episode '{episode_data['episode_title']}' "
                            f"(Episode ID: {episode_id})"
                        )
                    else:
                        # No guests found, but mark as completed with empty guest_contacts
                        await conn.execute("""
                            UPDATE episodes
                            SET guest_contacts = '[]'::jsonb,
                                guest_enrichment_status = 'completed',
                                guest_enrichment_error = 'No guests could be extracted from episode',
                                updated_at = NOW()
                            WHERE episode_id = $1
                        """, episode_id)
                        stats['failed'] += 1
                        logger.warning(f"No guests extracted for episode ID: {episode_id}")

                    stats['episodes_processed'] += 1

                    # Add delay to avoid rate limiting
                    await asyncio.sleep(2)

                except Exception as e:
                    stats['failed'] += 1
                    stats['episodes_processed'] += 1
                    error_msg = str(e)[:500]  # Truncate error message
                    logger.error(f"Error enriching episode {episode_id}: {e}")

                    # Check if this is the second failed attempt
                    final_status = 'failed' if current_attempts >= 1 else 'pending'

                    # Update episode with error status
                    await conn.execute("""
                        UPDATE episodes
                        SET guest_enrichment_status = $2,
                            guest_enrichment_error = $3,
                            updated_at = NOW()
                        WHERE episode_id = $1
                    """, episode_id, final_status, error_msg)

                    if final_status == 'failed':
                        logger.warning(f"Episode {episode_id} marked as permanently failed after {current_attempts + 1} attempts")

            return stats

    # Note: _store_guest_info method removed - using guest_contacts JSONB column instead


async def main():
    """Main function to run guest enrichment."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    enricher = GuestEnricher()

    # Run enrichment
    stats = await enricher.enrich_episodes_with_guests(limit=50)

    print("\n=== Guest Enrichment Results ===")
    print(f"Total episodes processed: {stats['total']}")
    print(f"Successfully enriched: {stats['enriched']}")
    print(f"Failed: {stats['failed']}")
    print(f"Total guests found: {stats['guests_found']}")
    print(f"LinkedIn profiles found: {stats['linkedin_profiles_found']}")

    if stats['guests_found'] > 0:
        linkedin_rate = (stats['linkedin_profiles_found'] / stats['guests_found']) * 100
        print(f"LinkedIn discovery rate: {linkedin_rate:.1f}%")


if __name__ == "__main__":
    # First ensure the guest_contacts column exists
    print("Ensuring guest_contacts column exists...")
    import subprocess
    subprocess.run([sys.executable, "podcast_outreach/database/migrations/add_guest_contacts_to_episodes.py"])

    # Then run enrichment
    asyncio.run(main())