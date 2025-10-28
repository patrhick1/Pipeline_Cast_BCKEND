"""
Host Name Enricher Service

This service enriches missing host names for media that are blocking the vetting process.
It uses structured AI output for accurate host name extraction with confidence scoring.
"""

import asyncio
import logging
import json
from typing import Dict, Optional, List, Set
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from bs4 import BeautifulSoup

from podcast_outreach.services.ai.tavily_client import async_tavily_search
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)

# --- Pydantic Models for Structured Host Extraction ---

class HostInfo(BaseModel):
    """Information about a podcast host."""
    full_name: str = Field(description="Full name of the host (first and last name)")
    confidence: float = Field(description="Confidence level (0.0 to 1.0) that this is correct", ge=0.0, le=1.0)
    source_evidence: str = Field(description="Brief text showing where this host name was found")

class HostExtraction(BaseModel):
    """Extracted host information from podcast content."""
    hosts: List[HostInfo] = Field(
        description="List of identified hosts. Empty if no hosts found.",
        default_factory=list
    )
    is_guest_format: bool = Field(
        description="True if this podcast primarily features guests rather than fixed hosts",
        default=False
    )
    extraction_notes: str = Field(
        description="Any notes about the extraction (e.g., why hosts couldn't be found)",
        default=""
    )


class HostNameEnricher:
    """
    Service for enriching host names for media that lack them.
    Focuses on media that are blocking the vetting pipeline.
    """

    def __init__(self):
        self.gemini_service = GeminiService()

        # Known hallucinated names from previous contamination incident
        # These names were hallucinated by AI and contaminated 424 records
        # NEVER accept these as valid host names
        self.hallucinated_names_blocklist = {
            'thom langford',
            'andrew agnes',
            'andrew agnès',
            'javvad malik',
        }

        # Source confidence map (now used as multipliers)
        # Adjusted to be less punitive - if AI is confident, trust it more
        # NOTE: ai_description has been REMOVED as a source due to hallucinations
        # UPDATED 2025-10-28: Increased multipliers to reduce false negatives
        # Previous: description=0.85 was blocking 96.7% of legitimate host names
        # Analysis showed AI confidence 0.78-0.85 × 0.85 = 0.66-0.72 (below 0.8 threshold)
        self.source_confidence_map = {
            'description': 0.95,      # Increased from 0.85 - trust AI extraction more
            'transcript': 0.98,      # Increased from 0.95 - very reliable source
            'tavily': 0.75,           # Increased from 0.7 - external search
        }

    async def enrich_hosts_for_vetting_queue(self, limit: int = 50) -> Dict[str, int]:
        """
        Find and enrich media without host names that are waiting to be vetted.

        Returns:
            Dict with counts of processed and enriched media
        """
        pool = await get_db_pool()

        logger.info("Starting host name enrichment for vetting queue")

        # Find media without host names that are blocking vetting
        # Also get ai_description field for better extraction
        query = """
        SELECT DISTINCT m.media_id, m.name, m.description, m.ai_description, m.rss_url,
               m.host_names, m.host_names_confidence, m.host_enrichment_attempts,
               MIN(cmd.enrichment_completed_at) as earliest_enrichment_completed
        FROM media m
        JOIN campaign_media_discoveries cmd ON m.media_id = cmd.media_id
        WHERE cmd.enrichment_status = 'completed'
        AND cmd.vetting_status = 'pending'
        AND m.ai_description IS NOT NULL
        AND (
            m.host_names IS NULL
            OR array_length(m.host_names, 1) = 0
            OR m.host_names_confidence IS NULL
            OR m.host_names_confidence < 0.8
        )
        AND COALESCE(m.host_enrichment_attempts, 0) < 2
        -- Has at least one episode (required for vetting)
        AND EXISTS (
            SELECT 1 FROM episodes e
            WHERE e.media_id = m.media_id
            LIMIT 1
        )
        GROUP BY m.media_id, m.name, m.description, m.ai_description, m.rss_url,
                 m.host_names, m.host_names_confidence, m.host_enrichment_attempts
        ORDER BY MIN(cmd.enrichment_completed_at) ASC
        LIMIT $1
        """

        async with pool.acquire() as conn:
            rows = await conn.fetch(query, limit)

            if not rows:
                logger.info("No media found needing host name enrichment")
                return {"total": 0, "enriched": 0, "failed": 0}

            logger.info(f"Found {len(rows)} media items needing host name enrichment")

            enriched_count = 0
            failed_count = 0

            for row in rows:
                media_id = row['media_id']
                media_data = dict(row)

                try:
                    # Attempt to discover host names
                    result = await self._discover_host_names(media_id, media_data)

                    if result and result.get('host_names'):
                        # Update the media record with host names
                        await self._update_media_host_names(conn, media_id, result)
                        enriched_count += 1
                        logger.info(
                            f"Enriched host names for {media_data['name']} (ID: {media_id}): "
                            f"Hosts: {result['host_names']}, Confidence: {result['host_names_confidence']:.2f}"
                        )
                    else:
                        # No hosts found, but still increment attempt counter to prevent infinite retries
                        await conn.execute("""
                            UPDATE media
                            SET host_enrichment_attempts = COALESCE(host_enrichment_attempts, 0) + 1,
                                updated_at = NOW()
                            WHERE media_id = $1
                        """, media_id)
                        failed_count += 1
                        logger.warning(f"No host names found for: {media_data['name']} (ID: {media_id})")

                except Exception as e:
                    # Even on error, increment attempts to prevent infinite retries
                    try:
                        await conn.execute("""
                            UPDATE media
                            SET host_enrichment_attempts = COALESCE(host_enrichment_attempts, 0) + 1,
                                updated_at = NOW()
                            WHERE media_id = $1
                        """, media_id)
                    except Exception as update_error:
                        logger.error(f"Failed to update attempt counter for media {media_id}: {update_error}")

                    failed_count += 1
                    logger.error(f"Error enriching host names for media {media_id}: {e}")

                # Small delay to avoid overwhelming APIs
                await asyncio.sleep(1)

            results = {
                "total": len(rows),
                "enriched": enriched_count,
                "failed": failed_count
            }

            logger.info(
                f"Host name enrichment complete: {enriched_count}/{len(rows)} enriched, "
                f"{failed_count} failed"
            )

            return results

    async def _discover_host_names(self, media_id: int, media_data: dict) -> Optional[Dict]:
        """
        Discover host names using structured AI extraction.

        Returns:
            Dict with host_names, confidence, and discovery metadata
        """
        logger.debug(f"Starting host discovery for: {media_data['name']} (ID: {media_id})")

        best_extraction = None
        best_source = None

        # ⚠️ IMPORTANT: DO NOT use ai_description as a source!
        # ai_description can contain AI hallucinations of host names.
        # Previous contamination incident: 424 records had hallucinated names
        # "Thom Langford", "Andrew Agnes", "Javvad Malik" extracted from ai_description

        # Start with regular description (most reliable factual source)
        description = media_data.get('description')
        if description:
            # Clean HTML from description
            clean_description = self._clean_html(description)
            extraction = await self._extract_hosts_with_ai(
                media_data['name'],
                clean_description,
                media_id,
                source_type='description'
            )
            if extraction and extraction.hosts:
                best_extraction = extraction
                best_source = 'description'
                logger.debug(f"Found hosts in description: {[h.full_name for h in extraction.hosts]}")

        # If still no hosts, check episode transcripts
        if not best_extraction or not best_extraction.hosts:
            try:
                extraction = await self._extract_hosts_from_transcripts_ai(media_id, media_data['name'])
                if extraction and extraction.hosts:
                    best_extraction = extraction
                    best_source = 'transcript'
                    logger.debug(f"Found hosts in transcripts: {[h.full_name for h in extraction.hosts]}")
            except Exception as e:
                logger.debug(f"Error checking transcripts for media {media_id}: {e}")

        # Last resort: Tavily search (but verify with AI)
        if not best_extraction or not best_extraction.hosts:
            try:
                extraction = await self._search_and_verify_with_tavily(
                    media_data['name'],
                    media_id
                )
                if extraction and extraction.hosts:
                    best_extraction = extraction
                    best_source = 'tavily'
                    logger.debug(f"Found hosts via Tavily: {[h.full_name for h in extraction.hosts]}")
            except Exception as e:
                logger.debug(f"Tavily search error for media {media_id}: {e}")

        # Build result if hosts were found
        if best_extraction and best_extraction.hosts:
            host_list = [host.full_name for host in best_extraction.hosts]

            # Calculate confidence scores
            source_multiplier = self.source_confidence_map.get(best_source, 0.5)
            confidence_scores = {}
            for host in best_extraction.hosts:
                # Combine AI confidence with source confidence
                final_confidence = host.confidence * source_multiplier
                confidence_scores[host.full_name] = final_confidence

            # Overall confidence is the max
            overall_confidence = max(confidence_scores.values()) if confidence_scores else 0.5

            return {
                'host_names': host_list,
                'host_names_confidence': overall_confidence,
                'host_names_discovery_confidence': confidence_scores,
                'host_names_discovery_sources': [best_source],
                'is_guest_format': best_extraction.is_guest_format,
                'extraction_notes': best_extraction.extraction_notes
            }

        return None

    def _clean_html(self, html_text: str) -> str:
        """Clean HTML tags and extract plain text."""
        if not html_text:
            return ""

        # Parse HTML
        soup = BeautifulSoup(html_text, 'html.parser')

        # Extract text
        text = soup.get_text(separator=' ', strip=True)

        # Clean up extra whitespace
        text = ' '.join(text.split())

        return text

    async def _extract_hosts_with_ai(self, podcast_name: str, content: str, media_id: int, source_type: str) -> Optional[HostExtraction]:
        """Extract hosts using structured AI output."""
        if not content:
            return None

        # Limit content length to avoid token limits
        content = content[:2000]

        prompt_template = """
        You are an expert at identifying podcast hosts from descriptions and content.

        Analyze the following podcast information and extract ONLY the regular hosts (not guests).

        {user_query}

        CRITICAL ANTI-MEMORIZATION INSTRUCTIONS:
        - ONLY extract host names that are EXPLICITLY MENTIONED in the Content provided below
        - DO NOT use any memorized knowledge about podcasts from your training data
        - DO NOT assume or infer host names based on podcast topic or similarity to other podcasts
        - If a host name is NOT clearly written in the Content, DO NOT include it
        - If you're uncertain, return an empty hosts list rather than guessing
        - NEVER return host names from other podcasts you know about, even if the topics seem similar

        Example of INCORRECT behavior:
        - Content mentions "risk management podcast"
        - You recall a cybersecurity podcast with similar topics
        - ❌ WRONG: Extracting those memorized host names
        - ✓ CORRECT: Only extracting hosts explicitly stated in THIS podcast's content

        Instructions:
        1. Extract ONLY regular/permanent hosts, NOT guests or interviewees
        2. Host names MUST be directly quoted from the Content field below (not from memory)
        3. For each host, provide their full name (first and last name if available)
        4. Assess your confidence in each identification (0.0 to 1.0)
        5. Include a brief quote showing EXACTLY where you found each host's name in the Content
        6. If this is primarily a guest-interview format show, set is_guest_format to true
        7. If no clear host names are found, return an empty hosts list
        8. Do NOT return generic terms like "The Host" or podcast names as host names
        9. Be very careful to distinguish between the podcast name and actual human host names
        10. When in doubt, return empty list - better to miss a host than hallucinate one

        {format_instructions}
        """

        user_query = f"""
        Podcast Name: {podcast_name}
        Content Type: {source_type}
        Content:
        {content}
        """

        try:
            result = await self.gemini_service.get_structured_data(
                prompt_template_str=prompt_template,
                user_query=user_query,
                output_model=HostExtraction,
                temperature=0.1,
                workflow="host_extraction",
                related_media_id=media_id
            )

            if result:
                # Filter out any obviously wrong host names
                filtered_hosts = []
                for host in result.hosts:
                    name_lower = host.full_name.lower().strip()

                    # CRITICAL: Check against hallucination blocklist first
                    if name_lower in self.hallucinated_names_blocklist:
                        logger.warning(
                            f"BLOCKED hallucinated name '{host.full_name}' for media {media_id}. "
                            f"This name was previously identified as an AI hallucination."
                        )
                        continue

                    # ANTI-MEMORIZATION CHECK: Verify name appears in source content
                    # BUT ONLY for Tavily source (where memorization is most likely)
                    #
                    # Reasoning:
                    # - Tavily explicitly searches "hosted by" - names SHOULD be in results
                    # - Description often doesn't mention hosts (63% miss rate in testing)
                    # - Transcript uses source material, less prone to memorization
                    #
                    # This prevents false positives while keeping strong protection for Tavily
                    if source_type == 'tavily':
                        name_parts_to_check = host.full_name.split()
                        content_lower = content.lower()

                        # Check if at least the last name appears in content
                        # (Some results might say "Langford" instead of "Thom Langford")
                        if len(name_parts_to_check) >= 2:
                            last_name = name_parts_to_check[-1].lower()
                            if last_name not in content_lower:
                                logger.warning(
                                    f"BLOCKED likely memorization from Tavily: '{host.full_name}' not found in "
                                    f"Tavily results for media {media_id}. "
                                    f"This prevents AI from using memorized knowledge instead of search results."
                                )
                                continue

                        # If single name (like "Ken"), verify it appears
                        elif len(name_parts_to_check) == 1:
                            if name_lower not in content_lower:
                                logger.warning(
                                    f"BLOCKED from Tavily: '{host.full_name}' not found in Tavily results for media {media_id}"
                                )
                                continue

                    # Check if the name is reasonable
                    name_parts = host.full_name.split()
                    if (
                        len(name_parts) <= 4 and
                        not any(word.lower() in ['podcast', 'show', 'the', 'between', 'with']
                               for word in name_parts) and
                        host.full_name.lower() not in [podcast_name.lower(), 'unknown', 'host'] and
                        len(host.full_name.strip()) > 0  # Just ensure it's not empty
                    ):
                        filtered_hosts.append(host)

                result.hosts = filtered_hosts
                return result

        except Exception as e:
            logger.error(f"Error in AI host extraction: {e}")

        return None

    async def _extract_hosts_from_transcripts_ai(self, media_id: int, podcast_name: str, max_episodes: int = 2) -> Optional[HostExtraction]:
        """Extract host names from episode transcripts using AI."""
        try:
            episodes = await episode_queries.get_episodes_for_media_paginated(
                media_id, offset=0, limit=max_episodes
            )

            if not episodes:
                return None

            # Combine transcript summaries
            combined_content = ""
            for episode in episodes:
                if episode.get('transcript_summary'):
                    # Take first part of each transcript
                    combined_content += episode['transcript_summary'][:500] + "\n\n"

            if combined_content:
                return await self._extract_hosts_with_ai(
                    podcast_name,
                    combined_content,
                    media_id,
                    source_type='transcript'
                )

        except Exception as e:
            logger.debug(f"Error extracting from transcripts: {e}")

        return None

    async def _search_and_verify_with_tavily(self, podcast_name: str, media_id: int) -> Optional[HostExtraction]:
        """Search for host names using Tavily and verify with AI."""
        search_query = f'"{podcast_name}" podcast "hosted by" OR "host" -guest'

        try:
            result = await async_tavily_search(
                query=search_query,
                max_results=3,
                search_depth="advanced",
                include_answer=True
            )

            if result and result.get('answer'):
                # Use AI to extract hosts from Tavily's answer
                # This ensures we don't get confused by other podcasts with similar names
                return await self._extract_hosts_with_ai(
                    podcast_name,
                    result['answer'],
                    media_id,
                    source_type='tavily'
                )

        except Exception as e:
            logger.debug(f"Tavily search error: {e}")

        return None

    async def _update_media_host_names(self, conn, media_id: int, result: Dict):
        """Update media record with discovered host names and increment attempt counter."""
        update_query = """
        UPDATE media
        SET host_names = $1,
            host_names_confidence = $2,
            host_names_discovery_confidence = $3::jsonb,
            host_names_discovery_sources = $4::jsonb,
            host_names_last_verified = NOW(),
            host_enrichment_attempts = COALESCE(host_enrichment_attempts, 0) + 1,
            updated_at = NOW()
        WHERE media_id = $5
        """

        await conn.execute(
            update_query,
            result['host_names'],
            result['host_names_confidence'],
            json.dumps(result['host_names_discovery_confidence']),
            json.dumps(result['host_names_discovery_sources']),
            media_id
        )

    async def fix_existing_confidence_scores(self, limit: int = 100) -> Dict[str, int]:
        """
        Fix confidence scores for media that have host names but missing/low confidence.

        Returns:
            Dict with count of fixed items
        """
        pool = await get_db_pool()

        logger.info("Fixing confidence scores for existing host names")

        query = """
        SELECT m.media_id, m.name, m.host_names,
               m.host_names_discovery_sources, m.host_names_discovery_confidence
        FROM media m
        WHERE m.host_names IS NOT NULL
        AND array_length(m.host_names, 1) > 0
        AND (m.host_names_confidence IS NULL OR m.host_names_confidence = 0)
        LIMIT $1
        """

        async with pool.acquire() as conn:
            rows = await conn.fetch(query, limit)

            if not rows:
                logger.info("No media found with missing confidence scores")
                return {"fixed": 0}

            logger.info(f"Found {len(rows)} media with host names but no confidence score")

            fixed_count = 0
            for row in rows:
                media_id = row['media_id']
                media_name = row['name']
                host_names = row['host_names']
                discovery_confidence = row['host_names_discovery_confidence']

                # Calculate overall confidence
                overall_confidence = 0.5  # Default confidence

                if discovery_confidence:
                    try:
                        if isinstance(discovery_confidence, str):
                            discovery_confidence = json.loads(discovery_confidence)

                        if isinstance(discovery_confidence, dict) and discovery_confidence:
                            overall_confidence = max(discovery_confidence.values())
                    except Exception as e:
                        logger.debug(f"Error parsing confidence for {media_name}: {e}")
                        overall_confidence = 0.5

                # Ensure reasonable default based on data quality
                if overall_confidence < 0.5:
                    if host_names and any(len(name.split()) >= 2 for name in host_names):
                        overall_confidence = 0.7  # Reasonable default for existing data
                    else:
                        overall_confidence = 0.5

                # Update the confidence score
                update_query = """
                UPDATE media
                SET host_names_confidence = $1,
                    updated_at = NOW()
                WHERE media_id = $2
                """

                try:
                    await conn.execute(update_query, overall_confidence, media_id)
                    fixed_count += 1
                    logger.debug(f"Fixed: {media_name} (ID: {media_id}) - Confidence: {overall_confidence:.2f}")
                except Exception as e:
                    logger.error(f"Error updating {media_name}: {e}")

            logger.info(f"Fixed confidence scores for {fixed_count} media items")
            return {"fixed": fixed_count}