# podcast_outreach/services/enrichment/appearance_enricher.py

import logging
import re
import requests
from typing import Dict, Any, List, Optional
from difflib import SequenceMatcher

from podcast_outreach.integrations.listen_notes import ListenNotesAPIClient

logger = logging.getLogger(__name__)


class AppearanceEnricher:
    """
    Service to enrich previous podcast appearances with rich metadata from Listen Notes API.

    Takes sparse appearance data (title + URL) and enriches it with:
    - Audio file URL
    - Podcast cover image
    - Episode description
    - Publication date
    - Duration
    - Listen Notes episode/podcast IDs
    """

    def __init__(self):
        """Initialize the enrichment service with Listen Notes client."""
        try:
            self.listen_notes_client = ListenNotesAPIClient()
            logger.info("AppearanceEnricher initialized with Listen Notes client")
        except Exception as e:
            logger.error(f"Failed to initialize Listen Notes client: {e}")
            self.listen_notes_client = None

    def _resolve_audio_url(self, listennotes_audio_url: str) -> str:
        """
        Resolve ListenNotes proxy URL to actual .mp3/.m4a audio file URL.

        Args:
            listennotes_audio_url: ListenNotes proxy URL (e.g., https://audio.listennotes.com/e/p/...)

        Returns:
            Actual audio file URL after following redirects, or original URL if resolution fails
        """
        try:
            logger.info(f"Resolving audio URL: {listennotes_audio_url[:80]}...")
            response = requests.head(listennotes_audio_url, allow_redirects=True, timeout=10)

            if response.status_code == 200 and response.url != listennotes_audio_url:
                logger.info(f"✓ Resolved to actual audio file: {response.url[:100]}...")
                return response.url
            else:
                logger.info(f"Using ListenNotes proxy URL (no redirect found)")
                return listennotes_audio_url

        except Exception as e:
            logger.warning(f"Failed to resolve audio URL: {e}. Using original URL.")
            return listennotes_audio_url

    def _calculate_similarity(self, str1: str, str2: str) -> float:
        """
        Calculate similarity ratio between two strings.

        Args:
            str1: First string
            str2: Second string

        Returns:
            Similarity score between 0.0 and 1.0
        """
        # Normalize strings for comparison
        s1 = re.sub(r'[^\w\s]', '', str1.lower()).strip()
        s2 = re.sub(r'[^\w\s]', '', str2.lower()).strip()

        return SequenceMatcher(None, s1, s2).ratio()

    def _find_best_episode_match(
        self,
        search_results: List[Dict[str, Any]],
        target_title: str,
        min_similarity: float = 0.6
    ) -> Optional[Dict[str, Any]]:
        """
        Find the best matching episode from search results using fuzzy matching.

        Args:
            search_results: List of episode results from Listen Notes
            target_title: The title we're searching for
            min_similarity: Minimum similarity threshold (0.0-1.0)

        Returns:
            Best matching episode dict or None if no good match found
        """
        best_match = None
        best_score = 0.0

        for episode in search_results:
            episode_title = episode.get('title_original') or episode.get('title_highlighted') or episode.get('title', '')
            podcast_data = episode.get('podcast', {})
            podcast_title = podcast_data.get('title_original') or podcast_data.get('title_highlighted') or podcast_data.get('title', '')

            # Calculate similarity for episode title
            title_similarity = self._calculate_similarity(target_title, episode_title)

            # Also check similarity with combined podcast + episode title
            combined_title = f"{podcast_title} {episode_title}"
            combined_similarity = self._calculate_similarity(target_title, combined_title)

            # Use the better of the two scores
            similarity = max(title_similarity, combined_similarity)

            if similarity > best_score and similarity >= min_similarity:
                best_score = similarity
                best_match = episode
                logger.debug(f"Found match with similarity {similarity:.2f}: {episode_title}")

        if best_match:
            logger.info(f"Best match for '{target_title}' has similarity score {best_score:.2f}")
        else:
            logger.info(f"No match found for '{target_title}' above threshold {min_similarity}")

        return best_match

    async def enrich_single_appearance(
        self,
        appearance: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Enrich a single podcast appearance with Listen Notes metadata.

        Args:
            appearance: Dict with keys: link, showName (and optionally other fields)

        Returns:
            Enriched appearance dict with additional fields
        """
        if not self.listen_notes_client:
            logger.warning("Listen Notes client not available, skipping enrichment")
            return {**appearance, "enrichment_status": "client_unavailable"}

        show_name = appearance.get('showName') or appearance.get('title', '')
        url = appearance.get('link') or appearance.get('url', '')

        if not show_name:
            logger.warning(f"No show name provided for appearance: {url}")
            return {**appearance, "enrichment_status": "missing_title"}

        logger.info(f"Enriching appearance: {show_name}")

        try:
            # Try multiple search strategies to find the episode
            search_strategies = []

            # Strategy 1: Extract key terms (remove episode numbers, common words)
            # e.g., "Business Brain – You Need a 3rd Brain (Ep. 650)" -> "Business Brain 3rd Brain"
            clean_title = re.sub(r'\(Ep\.\s*\d+\)', '', show_name)  # Remove (Ep. 650)
            clean_title = re.sub(r'[–—-]', ' ', clean_title)  # Replace dashes with spaces
            clean_title = re.sub(r'\s+', ' ', clean_title).strip()  # Normalize spaces

            # Strategy 2: Extract potential guest name from multiple patterns
            # Pattern 1: "with [Name]" - e.g., "Episode with John Smith"
            # Pattern 2: From URL - e.g., "michael-greenberg-shares" -> "Michael Greenberg"
            guest_match = re.search(r'with\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)', show_name, re.IGNORECASE)

            # Also try to extract name from URL (common pattern: firstname-lastname)
            guest_name_from_url = None
            if url:
                # Look for patterns like "michael-greenberg" in URL
                name_pattern = re.search(r'/([a-z]+-[a-z]+(?:-[a-z]+)?)', url.lower())
                if name_pattern:
                    # Convert "michael-greenberg" to "Michael Greenberg"
                    potential_name = name_pattern.group(1).replace('-', ' ').title()
                    # Only use if it looks like a name (2-3 words, each capitalized)
                    if 2 <= len(potential_name.split()) <= 3:
                        guest_name_from_url = potential_name

            # Strategy 3: Extract episode title from URL slug (FALLBACK if showName search fails)
            # The slug is the last path segment before trailing slash or query params
            # e.g., "https://example.com/episode/michael-greenberg-shares-123/" -> "michael-greenberg-shares-123"
            title_from_url_slug = None
            if url:
                # Remove query parameters and trailing slash
                clean_url = url.split('?')[0].rstrip('/')
                # Get the last path segment
                last_segment = clean_url.split('/')[-1]

                # Only use if it looks like a slug (contains hyphens, not just numbers)
                if '-' in last_segment and not last_segment.replace('-', '').isdigit():
                    # Remove trailing numbers (common pattern: title-12345)
                    slug = re.sub(r'-\d+$', '', last_segment)
                    # Convert to title: "michael-greenberg-shares" -> "Michael Greenberg Shares"
                    title_from_url_slug = slug.replace('-', ' ').title()
                    # Only use if substantial (at least 3 words)
                    if len(title_from_url_slug.split()) >= 3:
                        logger.info(f"Extracted title from URL slug: {title_from_url_slug}")
                    else:
                        title_from_url_slug = None

            # Strategy 4: Extract podcast name from URL domain
            podcast_name_from_url = None
            if url:
                # Try to extract podcast name from URL patterns like "businessbrain.show"
                domain_match = re.search(r'//([a-zA-Z0-9-]+)\.(?:show|com|fm|podcast)', url)
                if domain_match:
                    podcast_name_from_url = domain_match.group(1).replace('-', ' ')

            # Build search query list to try in order
            # Priority 1: User-provided showName (what they think it's called)
            search_strategies.append(clean_title)

            # Priority 2: URL slug (actual title from the episode URL - FALLBACK)
            if title_from_url_slug:
                search_strategies.append(title_from_url_slug)

            # Priority 3: Guest name from URL
            if guest_name_from_url:
                topic_keywords = ' '.join([w for w in clean_title.split() if len(w) > 3])[:50]
                search_strategies.append(f"{guest_name_from_url} {topic_keywords}")

            # Priority 4: Guest name from title pattern
            if guest_match:
                guest_name = guest_match.group(1)
                if podcast_name_from_url:
                    search_strategies.append(f"{podcast_name_from_url} {guest_name}")
                search_strategies.append(guest_name)

            # Priority 5: Podcast name + topic keywords
            if podcast_name_from_url:
                topic_words = re.sub(r'\(Ep\.\s*\d+\)', '', show_name)
                topic_words = re.sub(r'[–—-]', ' ', topic_words)
                topic_words = ' '.join([w for w in topic_words.split() if len(w) > 3])[:50]
                search_strategies.append(f"{podcast_name_from_url} {topic_words}")

            # Try each search strategy until we find a good match
            best_match = None
            for strategy_query in search_strategies:
                logger.info(f"Trying search strategy: {strategy_query}")

                # Remove quotes that could interfere with search
                clean_query = strategy_query.replace('"', '').replace("'", '')

                # Try WITHOUT quotes first (broader, relevance-based search)
                search_results = self.listen_notes_client.search_episodes(
                    query=clean_query,
                    page_size=10,
                    language="English",
                    sort_by_date=0,  # Sort by relevance (important!)
                    len_min=10,
                    interviews_only=1  # Only interview podcasts
                )

                if search_results and search_results.get('results'):
                    logger.info(f"Found {len(search_results['results'])} results with broad query: {clean_query}")
                    # Try to find a good match in these results
                    best_match = self._find_best_episode_match(
                        search_results['results'],
                        show_name,
                        min_similarity=0.4
                    )
                    if best_match:
                        logger.info(f"✓ Found good match with strategy: {clean_query}")
                        break  # Found a good match, stop trying other strategies

                # If broad search didn't find a match, try exact match with quotes
                search_results = self.listen_notes_client.search_episodes(
                    query=f'"{clean_query}"',
                    page_size=10,
                    language="English",
                    sort_by_date=0,
                    len_min=10,
                    interviews_only=1
                )

                if search_results and search_results.get('results'):
                    logger.info(f"Found {len(search_results['results'])} results with exact match query: {clean_query}")
                    best_match = self._find_best_episode_match(
                        search_results['results'],
                        show_name,
                        min_similarity=0.4
                    )
                    if best_match:
                        logger.info(f"✓ Found good match with exact strategy: {clean_query}")
                        break  # Found a good match, stop trying other strategies

            # If no strategies found a good match
            if not best_match:
                logger.info(f"No good match found for: {show_name} after trying {len(search_strategies)} strategies")
                return {**appearance, "enrichment_status": "no_match"}

            # Step 3: Get detailed episode information
            episode_id = best_match.get('id')
            if not episode_id:
                logger.warning(f"Episode ID missing from match for: {show_name}")
                return {**appearance, "enrichment_status": "invalid_match"}

            episode_details = self.listen_notes_client.get_episode_details(episode_id)

            if not episode_details:
                logger.warning(f"Failed to fetch episode details for ID: {episode_id}")
                return {**appearance, "enrichment_status": "details_failed"}

            # Step 4: Extract enriched metadata
            # Resolve the actual audio file URL (follow ListenNotes redirect to .mp3)
            listennotes_proxy_url = episode_details.get('audio')
            actual_audio_url = self._resolve_audio_url(listennotes_proxy_url) if listennotes_proxy_url else None

            enriched = {
                **appearance,  # Keep original fields
                "enrichment_status": "success",
                "audio_url": actual_audio_url,  # Actual .mp3 URL after following redirect
                "listennotes_audio_url": listennotes_proxy_url,  # Keep proxy URL as backup
                "podcast_image": episode_details.get('podcast', {}).get('image') or episode_details.get('thumbnail'),
                "description": episode_details.get('description'),
                "pub_date_ms": episode_details.get('pub_date_ms'),
                "duration_sec": episode_details.get('audio_length_sec'),
                "listennotes_episode_id": episode_id,
                "listennotes_podcast_id": episode_details.get('podcast', {}).get('id'),
                "podcast_title": episode_details.get('podcast', {}).get('title'),
            }

            # Convert pub_date_ms to human-readable format if available
            if enriched.get('pub_date_ms'):
                from datetime import datetime
                pub_date = datetime.fromtimestamp(enriched['pub_date_ms'] / 1000)
                enriched['pub_date'] = pub_date.strftime('%Y-%m-%d')

            logger.info(f"Successfully enriched appearance: {show_name}")
            return enriched

        except Exception as e:
            logger.error(f"Error enriching appearance '{show_name}': {e}", exc_info=True)
            return {**appearance, "enrichment_status": "error", "enrichment_error": str(e)}

    async def enrich_appearances(
        self,
        questionnaire_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Enrich all previous appearances in questionnaire data.

        This function modifies the questionnaire_data in-place to add enriched
        metadata to previousAppearances.

        Args:
            questionnaire_data: Full questionnaire responses dict

        Returns:
            Modified questionnaire_data with enriched appearances
        """
        # Navigate to mediaExperience.previousAppearances
        media_experience = questionnaire_data.get("mediaExperience")
        if not isinstance(media_experience, dict):
            logger.info("No mediaExperience section found in questionnaire")
            return questionnaire_data

        previous_appearances = media_experience.get("previousAppearances")
        if not isinstance(previous_appearances, list) or not previous_appearances:
            logger.info("No previousAppearances found in mediaExperience")
            return questionnaire_data

        logger.info(f"Enriching {len(previous_appearances)} previous appearances")

        enriched_appearances = []
        success_count = 0

        for appearance in previous_appearances:
            if not isinstance(appearance, dict):
                logger.warning(f"Skipping invalid appearance: {appearance}")
                enriched_appearances.append(appearance)
                continue

            enriched = await self.enrich_single_appearance(appearance)
            enriched_appearances.append(enriched)

            if enriched.get("enrichment_status") == "success":
                success_count += 1

        # Update the questionnaire data with enriched appearances
        questionnaire_data["mediaExperience"]["previousAppearances"] = enriched_appearances

        logger.info(f"Enrichment complete: {success_count}/{len(previous_appearances)} appearances enriched successfully")

        return questionnaire_data

    def cleanup(self):
        """Clean up resources."""
        if self.listen_notes_client and hasattr(self.listen_notes_client, 'session'):
            try:
                # Close the requests session if it exists
                if self.listen_notes_client.session:
                    self.listen_notes_client.session.close()
                    logger.debug("Listen Notes client session closed")
            except Exception as e:
                logger.warning(f"Error closing Listen Notes session: {e}")
