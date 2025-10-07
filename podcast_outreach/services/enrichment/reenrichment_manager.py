# podcast_outreach/services/enrichment/reenrichment_manager.py
"""
Re-enrichment Manager for cleaned media records.

This service manages the batch re-enrichment of media records that had
contaminated social media data cleaned. It uses the improved enrichment
pipeline with validation to find correct social media handles.
"""

import asyncio
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
import json
from pathlib import Path

from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.enrichment.enrichment_agent import EnrichmentAgent
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.enrichment.social_scraper import SocialDiscoveryService
from podcast_outreach.services.enrichment.data_merger import DataMergerService

logger = logging.getLogger(__name__)

class ReenrichmentManager:
    """Manages batch re-enrichment of cleaned media records."""

    def __init__(self):
        """Initialize re-enrichment manager with enrichment services."""
        self.gemini_service = GeminiService()
        self.social_discovery_service = SocialDiscoveryService()
        self.data_merger_service = DataMergerService()

        self.enrichment_agent = EnrichmentAgent(
            gemini_service=self.gemini_service,
            social_discovery_service=self.social_discovery_service,
            data_merger_service=self.data_merger_service
        )

        # Tracking metrics
        self.stats = {
            'total_processed': 0,
            'successful': 0,
            'failed': 0,
            'urls_found': {
                'twitter': 0,
                'instagram': 0,
                'linkedin': 0,
                'facebook': 0,
                'youtube': 0,
                'tiktok': 0
            },
            'urls_rejected': 0,
            'api_calls': {
                'tavily': 0,
                'gemini': 0,
                'apify': 0
            }
        }

        self.checkpoint_file = Path('reenrichment_checkpoint.json')

    async def get_records_needing_reenrichment(
        self,
        limit: Optional[int] = None,
        priority_threshold: Optional[float] = None,
        missing_platforms: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Query media records that need re-enrichment.

        Args:
            limit: Maximum number of records to return
            priority_threshold: Minimum listen_score for prioritization
            missing_platforms: List of platforms to filter by (e.g., ['twitter', 'instagram'])

        Returns:
            List of media records needing enrichment
        """
        logger.info("Querying media records needing re-enrichment...")

        # Build query conditions
        conditions = []

        # Records with NULL social URLs (recently cleaned)
        if missing_platforms:
            platform_conditions = []
            for platform in missing_platforms:
                platform_conditions.append(f"podcast_{platform}_url IS NULL")
            conditions.append(f"({' OR '.join(platform_conditions)})")
        else:
            # Any record missing at least one major social platform
            conditions.append("""(
                podcast_twitter_url IS NULL OR
                podcast_instagram_url IS NULL OR
                podcast_linkedin_url IS NULL
            )""")

        # Priority filter
        if priority_threshold:
            conditions.append(f"listen_score >= {priority_threshold}")

        # Combine conditions
        where_clause = " AND ".join(conditions) if conditions else "1=1"

        query = f"""
            SELECT
                media_id,
                api_id,
                name,
                title,
                description,
                rss_url,
                website,
                listen_score,
                audience_size,
                podcast_twitter_url,
                podcast_instagram_url,
                podcast_linkedin_url,
                podcast_facebook_url,
                podcast_youtube_url,
                podcast_tiktok_url,
                host_names,
                last_enriched_timestamp,
                updated_at
            FROM media
            WHERE {where_clause}
            ORDER BY
                COALESCE(listen_score, 0) DESC,
                COALESCE(audience_size, 0) DESC
            {"LIMIT " + str(limit) if limit else ""}
        """

        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                rows = await conn.fetch(query)
                records = [dict(row) for row in rows]
            logger.info(f"Found {len(records)} media records needing re-enrichment")
            return records
        except Exception as e:
            logger.error(f"Error querying records for re-enrichment: {e}", exc_info=True)
            return []

    async def enrich_single_record(self, media_record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Re-enrich a single media record.

        Args:
            media_record: Media record from database

        Returns:
            Enrichment result with status and found URLs
        """
        media_id = media_record['media_id']
        podcast_name = media_record.get('name') or media_record.get('title') or 'Unknown'

        logger.info(f"Re-enriching media_id {media_id}: {podcast_name}")

        result = {
            'media_id': media_id,
            'podcast_name': podcast_name,
            'status': 'pending',
            'urls_found': {},
            'urls_rejected': [],
            'error': None
        }

        try:
            # Run enrichment agent
            enriched_profile = await self.enrichment_agent.enrich_podcast_profile(media_record)

            if enriched_profile:
                # Track what was found
                social_fields = [
                    'podcast_twitter_url', 'podcast_instagram_url',
                    'podcast_linkedin_url', 'podcast_facebook_url',
                    'podcast_youtube_url', 'podcast_tiktok_url'
                ]

                for field in social_fields:
                    url = getattr(enriched_profile, field, None)
                    if url:
                        platform = field.replace('podcast_', '').replace('_url', '')
                        result['urls_found'][platform] = str(url)
                        self.stats['urls_found'][platform] += 1

                # Save enriched data to database
                update_fields = {}

                # Extract fields from enriched profile
                social_fields = [
                    'podcast_twitter_url', 'podcast_instagram_url',
                    'podcast_linkedin_url', 'podcast_facebook_url',
                    'podcast_youtube_url', 'podcast_tiktok_url',
                    'twitter_followers', 'instagram_followers',
                    'linkedin_connections', 'facebook_likes',
                    'youtube_subscribers', 'tiktok_followers',
                    'is_twitter_verified', 'twitter_following',
                    'host_names', 'website', 'contact_email'
                ]

                for field in social_fields:
                    value = getattr(enriched_profile, field, None)
                    if value is not None:
                        # Convert Pydantic HttpUrl to string for database
                        if hasattr(value, '__str__') and 'HttpUrl' in str(type(value)):
                            update_fields[field] = str(value)
                        else:
                            update_fields[field] = value

                # Update with high confidence since it passed validation
                if update_fields:
                    await media_queries.update_media_enrichment_data(
                        media_id=media_id,
                        update_fields=update_fields
                    )

                result['status'] = 'success'
                self.stats['successful'] += 1

                logger.info(f"Successfully re-enriched {podcast_name}: Found {len(result['urls_found'])} URLs")
            else:
                result['status'] = 'failed'
                result['error'] = 'Enrichment returned None'
                self.stats['failed'] += 1
                logger.warning(f"Enrichment failed for {podcast_name}")

        except Exception as e:
            result['status'] = 'error'
            result['error'] = str(e)
            self.stats['failed'] += 1
            logger.error(f"Error enriching {podcast_name}: {e}", exc_info=True)

        self.stats['total_processed'] += 1

        return result

    async def process_batch(
        self,
        records: List[Dict[str, Any]],
        batch_delay: float = 2.0
    ) -> List[Dict[str, Any]]:
        """
        Process a batch of records with rate limiting.

        Args:
            records: List of media records to process
            batch_delay: Delay between each record (seconds)

        Returns:
            List of enrichment results
        """
        results = []

        for i, record in enumerate(records, 1):
            logger.info(f"Processing record {i}/{len(records)}")

            result = await self.enrich_single_record(record)
            results.append(result)

            # Rate limiting delay
            if i < len(records):
                logger.debug(f"Waiting {batch_delay}s before next record...")
                await asyncio.sleep(batch_delay)

        return results

    def save_checkpoint(self, processed_ids: List[int], results: List[Dict[str, Any]]):
        """Save progress checkpoint."""
        checkpoint_data = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'processed_ids': processed_ids,
            'stats': self.stats,
            'results': results
        }

        try:
            with open(self.checkpoint_file, 'w') as f:
                json.dump(checkpoint_data, f, indent=2)
            logger.info(f"Checkpoint saved: {len(processed_ids)} records processed")
        except Exception as e:
            logger.error(f"Error saving checkpoint: {e}", exc_info=True)

    def load_checkpoint(self) -> Optional[Dict[str, Any]]:
        """Load previous checkpoint if exists."""
        if not self.checkpoint_file.exists():
            return None

        try:
            with open(self.checkpoint_file, 'r') as f:
                checkpoint = json.load(f)
            logger.info(f"Loaded checkpoint from {checkpoint['timestamp']}: {len(checkpoint['processed_ids'])} records")
            return checkpoint
        except Exception as e:
            logger.error(f"Error loading checkpoint: {e}", exc_info=True)
            return None

    def generate_summary_report(self, results: List[Dict[str, Any]]) -> str:
        """Generate summary report of re-enrichment results."""
        report_lines = [
            "\n" + "="*80,
            "RE-ENRICHMENT SUMMARY REPORT",
            "="*80,
            f"Timestamp: {datetime.now(timezone.utc).isoformat()}",
            "",
            "PROCESSING STATISTICS:",
            f"  Total Processed: {self.stats['total_processed']}",
            f"  Successful: {self.stats['successful']} ({self.stats['successful']/max(self.stats['total_processed'],1)*100:.1f}%)",
            f"  Failed: {self.stats['failed']} ({self.stats['failed']/max(self.stats['total_processed'],1)*100:.1f}%)",
            "",
            "SOCIAL URLS DISCOVERED:",
        ]

        for platform, count in self.stats['urls_found'].items():
            if count > 0:
                report_lines.append(f"  {platform.capitalize()}: {count} URLs")

        report_lines.extend([
            f"  Total URLs Rejected: {self.stats['urls_rejected']}",
            "",
            "API USAGE:",
            f"  Tavily Searches: {self.stats['api_calls']['tavily']}",
            f"  Gemini Calls: {self.stats['api_calls']['gemini']}",
            f"  Apify Scrapes: {self.stats['api_calls']['apify']}",
            "",
            "SAMPLE SUCCESSFUL ENRICHMENTS:",
        ])

        # Show first 5 successful enrichments
        successful = [r for r in results if r['status'] == 'success'][:5]
        for result in successful:
            report_lines.append(f"  {result['podcast_name']}:")
            for platform, url in result['urls_found'].items():
                report_lines.append(f"    - {platform}: {url}")

        report_lines.extend([
            "",
            "FAILED ENRICHMENTS:",
        ])

        # Show failed enrichments
        failed = [r for r in results if r['status'] in ['failed', 'error']]
        if failed:
            for result in failed[:10]:  # First 10 failures
                report_lines.append(f"  {result['podcast_name']}: {result.get('error', 'Unknown error')}")
        else:
            report_lines.append("  None")

        report_lines.append("="*80 + "\n")

        return "\n".join(report_lines)

    async def run_reenrichment(
        self,
        batch_size: int = 10,
        limit: Optional[int] = None,
        priority_threshold: Optional[float] = None,
        missing_platforms: Optional[List[str]] = None,
        resume: bool = False,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Main re-enrichment orchestrator.

        Args:
            batch_size: Number of records to process in each batch
            limit: Maximum total records to process
            priority_threshold: Minimum listen_score to process
            missing_platforms: Target specific platforms only
            resume: Resume from checkpoint if available
            dry_run: Preview without making changes

        Returns:
            Summary of results
        """
        logger.info("Starting re-enrichment process...")
        logger.info(f"Settings: batch_size={batch_size}, limit={limit}, dry_run={dry_run}")

        # Load checkpoint if resuming
        processed_ids = []
        all_results = []

        if resume:
            checkpoint = self.load_checkpoint()
            if checkpoint:
                processed_ids = checkpoint['processed_ids']
                all_results = checkpoint.get('results', [])
                self.stats = checkpoint.get('stats', self.stats)
                logger.info(f"Resuming from checkpoint: {len(processed_ids)} already processed")

        # Get records to process
        records = await self.get_records_needing_reenrichment(
            limit=limit,
            priority_threshold=priority_threshold,
            missing_platforms=missing_platforms
        )

        if not records:
            logger.warning("No records found needing re-enrichment")
            return {'status': 'no_records', 'stats': self.stats}

        # Filter out already processed
        if processed_ids:
            records = [r for r in records if r['media_id'] not in processed_ids]
            logger.info(f"{len(records)} records remaining after filtering processed")

        if dry_run:
            logger.info("DRY RUN MODE - Preview of records to process:")
            for i, record in enumerate(records[:10], 1):
                logger.info(f"  {i}. {record['name']} (ID: {record['media_id']}, Score: {record.get('listen_score', 'N/A')})")
            if len(records) > 10:
                logger.info(f"  ... and {len(records)-10} more")
            return {'status': 'dry_run', 'total_records': len(records)}

        # Process in batches
        total_batches = (len(records) + batch_size - 1) // batch_size
        logger.info(f"Processing {len(records)} records in {total_batches} batches")

        for batch_num in range(0, len(records), batch_size):
            batch = records[batch_num:batch_num + batch_size]
            current_batch_num = (batch_num // batch_size) + 1

            logger.info(f"\n{'='*80}")
            logger.info(f"BATCH {current_batch_num}/{total_batches}: Processing {len(batch)} records")
            logger.info(f"{'='*80}\n")

            batch_results = await self.process_batch(batch)
            all_results.extend(batch_results)

            # Update processed IDs
            processed_ids.extend([r['media_id'] for r in batch_results])

            # Save checkpoint after each batch
            self.save_checkpoint(processed_ids, all_results)

            # Delay between batches
            if current_batch_num < total_batches:
                delay = 5.0
                logger.info(f"\nBatch complete. Waiting {delay}s before next batch...\n")
                await asyncio.sleep(delay)

        # Generate final report
        report = self.generate_summary_report(all_results)
        logger.info(report)

        # Save final report to file
        report_file = Path(f"reenrichment_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        with open(report_file, 'w') as f:
            f.write(report)
        logger.info(f"Full report saved to: {report_file}")

        return {
            'status': 'completed',
            'stats': self.stats,
            'results': all_results,
            'report_file': str(report_file)
        }
