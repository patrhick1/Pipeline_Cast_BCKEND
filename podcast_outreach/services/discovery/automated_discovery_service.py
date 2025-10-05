"""
Automated Discovery Service
Automatically discovers podcasts for campaigns that are ready, respecting user limits.
"""

import logging
import asyncio
import gc  # For garbage collection to manage memory
from typing import Dict, Any, List, Optional, Tuple, Set
from datetime import datetime, timezone, timedelta
import uuid
from contextlib import asynccontextmanager

from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import client_profiles as profile_queries
from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.connection import get_db_pool, get_background_task_pool
from podcast_outreach.services.business_logic.enhanced_discovery_workflow import EnhancedDiscoveryWorkflow
from podcast_outreach.services.enrichment.discovery import DiscoveryService
from podcast_outreach.services.events.event_bus import get_event_bus, Event, EventType
from podcast_outreach.services.events.notification_service import get_notification_service
from podcast_outreach.services.discovery.keyword_expansion_service import KeywordExpansionService

logger = logging.getLogger(__name__)

# Constants for reliability
MAX_RUNTIME_SECONDS = 1500  # 25 minutes max runtime
HEARTBEAT_INTERVAL_SECONDS = 30  # Update heartbeat every 30 seconds
STUCK_THRESHOLD_MINUTES = 5  # Consider stuck if no heartbeat for 5 minutes
KEYWORD_BATCH_SIZE = 5  # Process keywords in batches of 5
CONCURRENT_CAMPAIGNS = 5  # Process up to 5 campaigns in parallel

class AutomatedDiscoveryService:
    """
    Service to automatically discover podcasts for campaigns that are ready.
    Respects user limits and runs in the background.
    """
    
    def __init__(self):
        self.discovery_service = DiscoveryService()
        self.enhanced_workflow = EnhancedDiscoveryWorkflow()
        self.notification_service = get_notification_service()
        self.keyword_expansion_service = KeywordExpansionService()
        self._heartbeat_task = None
        self._should_stop = False
        
    async def startup_cleanup(self):
        """Clean up any stuck campaigns on startup"""
        try:
            pool = await get_background_task_pool()
            
            # Find and reset stuck or old error campaigns
            stuck_query = """
            UPDATE campaigns
            SET auto_discovery_status = 'pending',
                auto_discovery_error = NULL,
                auto_discovery_progress = '{}'::jsonb
            WHERE (
                -- Reset stuck running campaigns
                (auto_discovery_status = 'running'
                AND (
                    auto_discovery_last_heartbeat IS NULL 
                    OR auto_discovery_last_heartbeat < NOW() - make_interval(mins => $1)
                    OR auto_discovery_last_run < NOW() - make_interval(mins => $2)
                ))
                -- Also reset old error campaigns for retry
                OR (auto_discovery_status = 'error' 
                    AND auto_discovery_last_run < NOW() - INTERVAL '2 hours')
            )
            RETURNING campaign_id, campaign_name, auto_discovery_status as old_status;
            """
            
            async with pool.acquire() as conn:
                stuck_campaigns = await conn.fetch(
                    stuck_query, 
                    STUCK_THRESHOLD_MINUTES,
                    STUCK_THRESHOLD_MINUTES * 2
                )
                
            if stuck_campaigns:
                logger.warning(f"Reset {len(stuck_campaigns)} campaigns on startup")
                for campaign in stuck_campaigns:
                    old_status = campaign['old_status']
                    logger.info(f"Reset campaign from '{old_status}' to 'pending': {campaign['campaign_name']} ({campaign['campaign_id']})")
                    
        except Exception as e:
            logger.error(f"Error in startup cleanup: {e}")
    
    async def _update_heartbeat(self, campaign_id: uuid.UUID):
        """Update heartbeat timestamp periodically"""
        while not self._should_stop:
            try:
                bg_pool = await get_background_task_pool()
                await campaign_queries.update_campaign(campaign_id, {
                    'auto_discovery_last_heartbeat': datetime.now(timezone.utc)
                })
                await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
            except Exception as e:
                logger.error(f"Error updating heartbeat: {e}")
                break
    
    @asynccontextmanager
    async def _campaign_processing_context(self, campaign_id: uuid.UUID):
        """Context manager for safe campaign processing with heartbeat"""
        self._should_stop = False
        self._heartbeat_task = None
        
        try:
            # Start heartbeat task
            self._heartbeat_task = asyncio.create_task(self._update_heartbeat(campaign_id))
            
            # Update status to running
            bg_pool = await get_background_task_pool()
            await campaign_queries.update_campaign(campaign_id, {
                'auto_discovery_status': 'running',
                'auto_discovery_last_run': datetime.now(timezone.utc),
                'auto_discovery_last_heartbeat': datetime.now(timezone.utc),
                'auto_discovery_error': None,
                'auto_discovery_progress': {'stage': 'starting', 'keywords_processed': 0}
            })
            
            yield
            
        finally:
            # Stop heartbeat
            self._should_stop = True
            if self._heartbeat_task:
                self._heartbeat_task.cancel()
                try:
                    await self._heartbeat_task
                except asyncio.CancelledError:
                    pass

    async def check_and_run_discoveries(self) -> Dict[str, Any]:
        """
        Main method called by scheduler to check and run automated discoveries.
        """
        results = {
            "campaigns_processed": 0,
            "discoveries_initiated": 0,
            "matches_created": 0,
            "campaigns_paused": 0,
            "errors": []
        }
        
        try:
            # Clean up stuck campaigns first
            await self.startup_cleanup()
            
            # Get campaigns ready for auto-discovery
            ready_campaigns = await self.get_campaigns_ready_for_auto_discovery()
            logger.info(f"Found {len(ready_campaigns)} campaigns ready for auto-discovery")

            # Process campaigns in parallel batches to improve throughput
            semaphore = asyncio.Semaphore(CONCURRENT_CAMPAIGNS)

            async def process_campaign_with_semaphore(campaign):
                """Process a single campaign with concurrency control"""
                async with semaphore:
                    try:
                        # Process with timeout protection
                        campaign_results = await asyncio.wait_for(
                            self._process_campaign_discovery(campaign),
                            timeout=MAX_RUNTIME_SECONDS
                        )
                        return {
                            "success": True,
                            "campaign_id": campaign['campaign_id'],
                            "results": campaign_results
                        }
                    except asyncio.TimeoutError:
                        campaign_id = campaign['campaign_id']
                        logger.error(f"Campaign {campaign_id} discovery timed out after {MAX_RUNTIME_SECONDS}s")
                        bg_pool = await get_background_task_pool()
                        await campaign_queries.update_campaign(campaign_id, {
                            'auto_discovery_status': 'error',
                            'auto_discovery_error': f'Process timed out after {MAX_RUNTIME_SECONDS} seconds'
                        })
                        return {
                            "success": False,
                            "campaign_id": campaign_id,
                            "error": f"Timeout after {MAX_RUNTIME_SECONDS}s"
                        }
                    except Exception as e:
                        campaign_id = campaign['campaign_id']
                        logger.error(f"Error processing campaign {campaign_id}: {e}")
                        return {
                            "success": False,
                            "campaign_id": campaign_id,
                            "error": str(e)
                        }

            # Process all campaigns in parallel batches
            logger.info(f"Processing {len(ready_campaigns)} campaigns with max {CONCURRENT_CAMPAIGNS} concurrent")

            # Process in batches to avoid overwhelming the system
            for i in range(0, len(ready_campaigns), CONCURRENT_CAMPAIGNS * 2):
                batch = ready_campaigns[i:i + CONCURRENT_CAMPAIGNS * 2]
                batch_num = (i // (CONCURRENT_CAMPAIGNS * 2)) + 1
                total_batches = (len(ready_campaigns) + (CONCURRENT_CAMPAIGNS * 2) - 1) // (CONCURRENT_CAMPAIGNS * 2)

                logger.info(f"Processing campaign batch {batch_num}/{total_batches} ({len(batch)} campaigns)")

                tasks = [process_campaign_with_semaphore(campaign) for campaign in batch]
                batch_results = await asyncio.gather(*tasks, return_exceptions=True)

                # Process results
                for result in batch_results:
                    if isinstance(result, Exception):
                        logger.error(f"Unexpected exception in campaign processing: {result}")
                        results["errors"].append({"general_error": str(result)})
                    elif result.get("success"):
                        results["campaigns_processed"] += 1
                        campaign_results = result.get("results", {})
                        results["discoveries_initiated"] += campaign_results.get("discoveries_created", 0)
                        results["matches_created"] += campaign_results.get("matches", 0)
                        if campaign_results.get("paused"):
                            results["campaigns_paused"] += 1
                    else:
                        results["errors"].append({
                            "campaign_id": str(result.get("campaign_id")),
                            "error": result.get("error")
                        })

                # Small delay between batches
                if i + CONCURRENT_CAMPAIGNS * 2 < len(ready_campaigns):
                    await asyncio.sleep(5)
            
            logger.info(f"Auto-discovery check completed: {results}")
            return results
            
        except Exception as e:
            logger.error(f"Error in automated discovery check: {e}")
            results["errors"].append({"general_error": str(e)})
            return results
    
    async def get_campaigns_ready_for_auto_discovery(self) -> List[Dict[str, Any]]:
        """
        Get campaigns that are ready for automated discovery.
        Includes client profile info to check limits.
        """
        query = """
        SELECT 
            c.*,
            cp.person_id,
            cp.plan_type,
            cp.current_weekly_matches,
            cp.weekly_match_allowance,
            -- Calculate remaining matches based on unified limit
            COALESCE(cp.weekly_match_allowance, 
                CASE 
                    WHEN cp.plan_type = 'free' THEN 50
                    WHEN cp.plan_type = 'paid_basic' THEN 200
                    WHEN cp.plan_type = 'paid_premium' THEN 500
                    ELSE 50
                END
            ) - COALESCE(cp.current_weekly_matches, 0) as remaining_auto_matches
        FROM campaigns c
        JOIN people p ON c.person_id = p.person_id
        JOIN client_profiles cp ON p.person_id = cp.person_id
        WHERE c.ideal_podcast_description IS NOT NULL
        AND c.ideal_podcast_description != ''
        AND (c.campaign_keywords IS NOT NULL AND array_length(c.campaign_keywords, 1) > 0)
        AND c.auto_discovery_enabled = TRUE
        AND (
            -- Include campaigns that are not currently running
            c.auto_discovery_status != 'running' 
            OR c.auto_discovery_status IS NULL
            -- Also include error campaigns that haven't been tried in the last hour
            OR (c.auto_discovery_status = 'error' 
                AND (c.auto_discovery_last_run IS NULL 
                     OR c.auto_discovery_last_run < NOW() - INTERVAL '1 hour'))
        )
        AND (
            -- All users: still have weekly match allowance
            cp.current_weekly_matches < COALESCE(cp.weekly_match_allowance, 
                CASE 
                    WHEN cp.plan_type = 'free' THEN 50
                    WHEN cp.plan_type = 'paid_basic' THEN 200
                    WHEN cp.plan_type = 'paid_premium' THEN 500
                    ELSE 50
                END
            )
        )
        ORDER BY
            -- Prioritize paid users
            CASE WHEN cp.plan_type != 'free' THEN 0 ELSE 1 END,
            -- Then by least recent auto-discovery
            c.auto_discovery_last_run ASC NULLS FIRST,
            c.created_at DESC
        -- LIMIT removed to handle growing user base (50+ campaigns)
        -- Scheduler runs every 30 minutes, processes all eligible campaigns
        -- Parallel processing added to maintain performance
        """
        pool = await get_background_task_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(query)
            return [dict(row) for row in rows]
    
    async def _process_campaign_discovery(self, campaign: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process discovery for a single campaign with reliability improvements.
        """
        campaign_id = campaign['campaign_id']
        
        async with self._campaign_processing_context(campaign_id):
            try:
                return await self._process_campaign_discovery_inner(campaign)
            except Exception as e:
                logger.error(f"Error in campaign discovery: {e}")
                bg_pool = await get_background_task_pool()
                await campaign_queries.update_campaign(campaign_id, {
                    'auto_discovery_status': 'error',
                    'auto_discovery_error': str(e)
                })
                raise
    
    async def _process_campaign_discovery_inner(self, campaign: Dict[str, Any]) -> Dict[str, Any]:
        """
        Inner processing logic with progress tracking.
        Strategy:
        1. Fetch ALL podcasts for ALL keywords (maximize media table growth)
        2. Create campaign_media_discoveries records in batches (50 initially)
        3. Process through enrichment and vetting
        4. If matches < limit, add more discoveries and continue
        """
        campaign_id = campaign['campaign_id']
        person_id = campaign['person_id']
        plan_type = campaign['plan_type']
        remaining_matches = campaign['remaining_auto_matches']
        keywords = campaign.get('campaign_keywords', [])

        logger.info(f"Processing auto-discovery for campaign {campaign_id} "
                   f"(plan: {plan_type}, remaining matches: {remaining_matches})")
        
        results = {
            "total_podcasts_found": 0,
            "discoveries_created": 0,
            "matches": 0,
            "paused": False
        }
        
        try:
            # Process keywords in batches for better progress tracking
            all_discovered_media = []
            
            for i in range(0, len(keywords), KEYWORD_BATCH_SIZE):
                if self._should_stop:
                    logger.info(f"Stopping discovery for campaign {campaign_id} (interrupted)")
                    break
                    
                keyword_batch = keywords[i:i + KEYWORD_BATCH_SIZE]
                batch_num = i // KEYWORD_BATCH_SIZE + 1
                total_batches = (len(keywords) + KEYWORD_BATCH_SIZE - 1) // KEYWORD_BATCH_SIZE

                logger.info(f"Processing keyword batch {batch_num}/{total_batches} for campaign {campaign_id}")
                
                # Update progress
                bg_pool = await get_background_task_pool()
                await campaign_queries.update_campaign(campaign_id, {
                    'auto_discovery_progress': {
                        'stage': 'fetching_podcasts',
                        'keywords_processed': i,
                        'total_keywords': len(keywords),
                        'current_batch': batch_num,
                        'total_batches': total_batches
                    }
                })
                
                # Fetch podcasts for this batch
                batch_media = await self._fetch_podcasts_for_keywords(campaign, keyword_batch)
                
                if batch_media:
                    all_discovered_media.extend(batch_media)
                    logger.info(f"Batch {batch_num} found {len(batch_media)} podcasts")
                else:
                    logger.warning(f"Batch {batch_num} for campaign {campaign_id} returned no podcasts or an error occurred in fetching.")
            
            results["total_podcasts_found"] = len(all_discovered_media)
            
            logger.info(f"Found {len(all_discovered_media)} total podcasts for campaign {campaign_id}")

            # Check if we should expand keywords (no podcasts found and still have quota)
            if not all_discovered_media:
                should_expand_check = await self.keyword_expansion_service.should_expand_keywords(campaign_id)

                if should_expand_check.get('should_expand', False):
                    logger.info(f"No podcasts found but expanding keywords for campaign {campaign_id}")
                    # Continue to keyword expansion logic below
                else:
                    logger.warning(f"No podcasts found for campaign {campaign_id}, cannot expand: {should_expand_check.get('reason')}")
                    bg_pool = await get_background_task_pool()
                    await campaign_queries.update_campaign(campaign_id, {
                        'auto_discovery_status': 'completed'
                    })
                    return results
            
            # STEP 2: Process in batches with progressive discovery creation
            logger.info(f"=== STARTING PHASE 2: Creating campaign_media_discoveries records for {len(all_discovered_media)} discovered media ===")
            batch_size = 10  # Further reduced to minimize memory usage
            processed_media_ids = set()

            while results["matches"] < remaining_matches and len(processed_media_ids) < len(all_discovered_media):
                # Get next batch of media to process
                batch_to_process = []
                for media_id, keyword in all_discovered_media:
                    if media_id not in processed_media_ids:
                        batch_to_process.append((media_id, keyword))
                        if len(batch_to_process) >= batch_size:
                            break
                
                if not batch_to_process:
                    logger.info(f"No more media to process for campaign {campaign_id}")
                    break
                
                logger.info(f"Creating {len(batch_to_process)} discovery records for campaign {campaign_id}")

                # Create discovery records for this batch
                discovery_results = []
                # Get background pool for queries
                bg_pool = await get_background_task_pool()
                for media_id, keyword in batch_to_process:
                    # Check if discovery already exists
                    exists = await media_queries.check_campaign_media_discovery_exists(campaign_id, media_id, pool=bg_pool)
                    if not exists:
                        logger.debug(f"Creating discovery record for campaign {campaign_id}, media {media_id}, keyword '{keyword}'")
                        discovery_created = await media_queries.track_campaign_media_discovery(campaign_id, media_id, keyword, pool=bg_pool)
                        if discovery_created:
                            discovery_results.append((media_id, keyword))
                            results["discoveries_created"] += 1
                            logger.info(f"Successfully created discovery record for media {media_id}")
                        else:
                            logger.warning(f"Failed to create discovery record for media {media_id}")
                    else:
                        logger.debug(f"Discovery record already exists for campaign {campaign_id}, media {media_id}")
                    processed_media_ids.add(media_id)

                logger.info(f"Created {len(discovery_results)} new discovery records out of {len(batch_to_process)} attempted")
                
                # Update progress for discovery creation
                bg_pool = await get_background_task_pool()
                await campaign_queries.update_campaign(campaign_id, {
                    'auto_discovery_progress': {
                        'stage': 'creating_discoveries',
                        'processed': len(processed_media_ids),
                        'total': len(all_discovered_media),
                        'matches_created': results["matches"]
                    }
                })
                
                # Process this batch through enrichment and vetting
                for media_id, discovery_keyword in discovery_results:
                    # Check if we've reached match limit
                    if plan_type == 'free' and results["matches"] >= remaining_matches:
                        logger.info(f"Reached match limit for free campaign {campaign_id}")
                        results["paused"] = True
                        break
                    elif plan_type != 'free' and results["matches"] >= remaining_matches:
                        logger.info(f"Reached weekly auto-discovery limit for campaign {campaign_id}")
                        results["paused"] = True
                        break
                    
                    # Run the enhanced pipeline
                    pipeline_result = await self.enhanced_workflow.process_discovery(
                        campaign_id=campaign_id,
                        media_id=media_id,
                        discovery_keyword=discovery_keyword,
                        is_client=True,
                        person_id=person_id
                    )
                    
                    # Check if a match was created
                    if pipeline_result.get('match_id'):
                        results["matches"] += 1
                        
                        # Match count is now incremented by database trigger for all users
                        # No need to manually increment here
                
                if results["paused"]:
                    break
                
                # If we haven't reached match limit, continue with next batch
                logger.info(f"Processed batch. Matches so far: {results['matches']}/{remaining_matches}")

            # ============================================================
            # KEYWORD EXPANSION: Check if we should generate new keywords
            # ============================================================
            if results["matches"] < remaining_matches and len(processed_media_ids) >= len(all_discovered_media):
                # We've processed all available media but haven't reached match limit
                # Check if keyword expansion is appropriate
                logger.info(f"Campaign {campaign_id}: Processed all media ({len(processed_media_ids)}) but only got {results['matches']}/{remaining_matches} matches")

                should_expand_check = await self.keyword_expansion_service.should_expand_keywords(campaign_id)

                if should_expand_check.get('should_expand', False):
                    logger.info(
                        f"✨ EXPANDING KEYWORDS for campaign {campaign_id} - "
                        f"Round {should_expand_check['expansion_count'] + 1}/{self.keyword_expansion_service.MAX_EXPANSION_ROUNDS}"
                    )

                    # Generate new keywords
                    new_keywords = await self.keyword_expansion_service.generate_expansion_keywords(
                        campaign_id,
                        keywords,
                        campaign
                    )

                    if new_keywords:
                        expansion_round = should_expand_check['expansion_count'] + 1

                        # Update campaign with new keywords
                        update_success = await self.keyword_expansion_service.update_campaign_with_expanded_keywords(
                            campaign_id,
                            new_keywords,
                            expansion_round
                        )

                        if update_success:
                            logger.info(
                                f"✅ Successfully added {len(new_keywords)} new keywords for campaign {campaign_id}: {', '.join(new_keywords[:5])}..."
                            )

                            # Update progress to indicate keyword expansion
                            bg_pool = await get_background_task_pool()
                            await campaign_queries.update_campaign(campaign_id, {
                                'auto_discovery_progress': {
                                    'stage': 'keywords_expanded',
                                    'expansion_round': expansion_round,
                                    'new_keywords_added': len(new_keywords),
                                    'matches_so_far': results["matches"]
                                }
                            })

                            # RECURSIVE CALL: Continue discovery with new keywords
                            # Fetch the updated campaign data
                            updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)
                            if updated_campaign:
                                # Re-calculate remaining matches
                                pool = await get_db_pool()
                                async with pool.acquire() as conn:
                                    match_data = await conn.fetchrow("""
                                        SELECT
                                            cp.current_weekly_matches,
                                            cp.weekly_match_allowance,
                                            cp.weekly_match_allowance - cp.current_weekly_matches as remaining_matches
                                        FROM campaigns c
                                        JOIN client_profiles cp ON c.person_id = cp.person_id
                                        WHERE c.campaign_id = $1
                                    """, campaign_id)

                                if match_data and match_data['remaining_matches'] > 0:
                                    updated_campaign['remaining_auto_matches'] = match_data['remaining_matches']

                                    # Fetch podcasts for NEW keywords only
                                    logger.info(f"🔄 Fetching podcasts for {len(new_keywords)} new keywords for campaign {campaign_id}")
                                    new_media = await self._fetch_podcasts_for_keywords(updated_campaign, new_keywords)

                                    if new_media:
                                        logger.info(f"Found {len(new_media)} additional podcasts with expanded keywords")

                                        # Process new media through the same pipeline
                                        for media_id, keyword in new_media:
                                            # Check if we've reached match limit
                                            if results["matches"] >= match_data['remaining_matches']:
                                                logger.info(f"Reached match limit during expansion processing")
                                                results["paused"] = True
                                                break

                                            # Check if discovery already exists
                                            exists = await media_queries.check_campaign_media_discovery_exists(campaign_id, media_id, pool=bg_pool)
                                            if not exists:
                                                discovery_created = await media_queries.track_campaign_media_discovery(campaign_id, media_id, keyword, pool=bg_pool)
                                                if discovery_created:
                                                    results["discoveries_created"] += 1

                                                    # Run through vetting pipeline
                                                    pipeline_result = await self.enhanced_workflow.process_discovery(
                                                        campaign_id=campaign_id,
                                                        media_id=media_id,
                                                        discovery_keyword=keyword,
                                                        is_client=True,
                                                        person_id=person_id
                                                    )

                                                    if pipeline_result.get('match_id'):
                                                        results["matches"] += 1
                                                        logger.info(f"Created match from expanded keywords: {results['matches']}/{match_data['remaining_matches']}")

                                        results["total_podcasts_found"] += len(new_media)
                                        logger.info(f"Keyword expansion added {len(new_media)} podcasts, total matches: {results['matches']}")
                                    else:
                                        logger.warning(f"No new podcasts found with expanded keywords")
                                else:
                                    logger.info(f"Match limit reached or campaign not found after keyword expansion")
                        else:
                            logger.error(f"Failed to update campaign with expanded keywords")
                    else:
                        logger.warning(f"No new keywords generated for campaign {campaign_id}")
                else:
                    logger.info(
                        f"Keyword expansion not triggered for campaign {campaign_id}: {should_expand_check.get('reason')}"
                    )

            # Update final status with progress
            new_status = 'paused' if results["paused"] else 'completed'
            bg_pool = await get_background_task_pool()
            await campaign_queries.update_campaign(campaign_id, {
                'auto_discovery_status': new_status,
                'auto_discovery_progress': {
                    'stage': 'completed',
                    'total_podcasts': results["total_podcasts_found"],
                    'discoveries_created': results["discoveries_created"],
                    'matches_created': results["matches"]
                }
            })
            
            # Send notification with detailed results
            if results["matches"] > 0 or results["discoveries_created"] > 0:
                await self.notification_service.send_client_event(
                    person_id,
                    "client.auto_discovery.matches_found",
                    {
                        "campaign_id": str(campaign_id),
                        "campaign_name": campaign.get('campaign_name'),
                        "total_podcasts_found": results["total_podcasts_found"],
                        "discoveries_created": results["discoveries_created"],
                        "matches_created": results["matches"],
                        "status": new_status
                    }
                )
            
            logger.info(f"Auto-discovery completed for campaign {campaign_id}: "
                       f"{results['total_podcasts_found']} podcasts found, "
                       f"{results['discoveries_created']} discoveries created, "
                       f"{results['matches']} matches")
            
            return results
            
        except Exception as e:
            # Status will be updated by context manager
            logger.error(f"Error in campaign auto-discovery: {e}")
            raise
    
    async def _fetch_all_podcasts_for_campaign(self, campaign_id: uuid.UUID) -> List[Tuple[int, str]]:
        """
        Fetch ALL podcasts for ALL keywords without creating discovery records.
        This maximizes our media table collection.
        Returns list of (media_id, keyword) tuples.
        """
        bg_pool = await get_background_task_pool()
        campaign = await campaign_queries.get_campaign_by_id(campaign_id, pool=bg_pool)
        if not campaign:
            return []
        
        keywords = campaign.get('campaign_keywords', [])
        if not keywords:
            logger.warning(f"No keywords for campaign {campaign_id}")
            return []
        
        return await self._fetch_podcasts_for_keywords(campaign, keywords)
    
    async def _fetch_podcasts_for_keywords(self, campaign: Dict[str, Any], keywords: List[str]) -> List[Tuple[int, str]]:
        """
        Fetch ALL podcasts for ALL keywords without creating discovery records.
        This maximizes our media table collection.
        Returns list of (media_id, keyword) tuples.
        """
        # Use MediaFetcher directly to fetch and upsert all podcasts
        from podcast_outreach.services.media.podcast_fetcher import MediaFetcher

        if not keywords:
            return []

        campaign_id = campaign['campaign_id']
        discovered_keywords = campaign.get('discovered_keywords', [])

        # Check if discovered_keywords is None (happens for new campaigns)
        if discovered_keywords is None:
            discovered_keywords = []

        discovered_keywords = set(discovered_keywords)

        # Get background pool for MediaFetcher
        bg_pool = await get_background_task_pool()
        media_fetcher = MediaFetcher(db_pool=bg_pool)
        all_media = []
        processed_identifiers = set()
        
        try:
            for keyword in keywords:
                keyword = keyword.strip()
                if not keyword:
                    continue

                if keyword in discovered_keywords:
                    logger.info(f"Skipping already discovered keyword '{keyword}' for campaign {campaign_id}")
                    continue
                
                try:
                    logger.info(f"Fetching podcasts for keyword '{keyword}' for campaign {campaign_id}")

                    # Generate category IDs for better search results
                    listennotes_genre_ids = await media_fetcher._generate_genre_ids_async(keyword, str(campaign_id))
                    podscan_category_ids = await media_fetcher._generate_podscan_category_ids_async(keyword, str(campaign_id))

                    keyword_media_ids = []

                    # Track new media for immediate episode sync
                    newly_discovered_media_ids = []

                    # Search ListenNotes (no limits)
                    ln_media = await media_fetcher._search_and_track_discoveries(
                        'ListenNotes', keyword, campaign_id, processed_identifiers,
                        listennotes_genre_ids=listennotes_genre_ids
                    )
                    if ln_media:  # Check if ln_media is not None
                        for media_id, _, is_new in ln_media:
                            keyword_media_ids.append(media_id)
                            all_media.append((media_id, keyword))
                            if is_new:
                                newly_discovered_media_ids.append(media_id)
                    else:
                        logger.warning(f"ListenNotes search returned None for keyword '{keyword}'")

                    # Search Podscan (no limits)
                    ps_media = await media_fetcher._search_and_track_discoveries(
                        'PodscanFM', keyword, campaign_id, processed_identifiers,
                        podscan_category_ids=podscan_category_ids
                    )
                    if ps_media:  # Check if ps_media is not None
                        for media_id, _, is_new in ps_media:
                            keyword_media_ids.append(media_id)
                            all_media.append((media_id, keyword))
                            if is_new:
                                newly_discovered_media_ids.append(media_id)
                    else:
                        logger.warning(f"Podscan search returned None for keyword '{keyword}'")

                    ln_count = len(ln_media) if ln_media else 0
                    ps_count = len(ps_media) if ps_media else 0
                    logger.info(f"Found {ln_count + ps_count} podcasts for keyword '{keyword}'")

                    # IMMEDIATELY CREATE DISCOVERY RECORDS for this keyword
                    if keyword_media_ids:
                        logger.info(f"Creating discovery records for {len(keyword_media_ids)} podcasts from keyword '{keyword}'")
                        discoveries_created = 0
                        new_media_ids = []  # Track new media for immediate episode sync

                        for media_id in keyword_media_ids:
                            try:
                                # Check if discovery already exists
                                exists = await media_queries.check_campaign_media_discovery_exists(campaign_id, media_id, pool=bg_pool)
                                if not exists:
                                    discovery_created = await media_queries.track_campaign_media_discovery(campaign_id, media_id, keyword, pool=bg_pool)
                                    if discovery_created:
                                        discoveries_created += 1
                                        logger.debug(f"Created discovery record for media {media_id}, keyword '{keyword}'")
                                    else:
                                        logger.warning(f"Failed to create discovery record for media {media_id}")
                                else:
                                    logger.debug(f"Discovery already exists for media {media_id}, campaign {campaign_id}")
                            except Exception as e:
                                logger.error(f"Error creating discovery record for media {media_id}: {e}")

                        logger.info(f"Created {discoveries_created} new discovery records for keyword '{keyword}'")

                    # Immediate episode sync for NEW media only (cost-efficient)
                    if newly_discovered_media_ids:
                        logger.info(f"🆕 Triggering immediate episode sync for {len(newly_discovered_media_ids)} NEW podcasts")
                        await self._trigger_immediate_episode_sync(newly_discovered_media_ids, bg_pool)

                    # Mark keyword as discovered
                    discovered_keywords.add(keyword)
                    await campaign_queries.update_campaign(campaign_id, {'discovered_keywords': list(discovered_keywords)}, pool=bg_pool)
                    logger.info(f"Marked keyword '{keyword}' as discovered for campaign {campaign_id}")

                except Exception as e:
                    logger.error(f"Error processing keyword '{keyword}' for campaign {campaign_id}: {e}", exc_info=True)

                # Small delay between keywords and force garbage collection
                await asyncio.sleep(2)
                gc.collect()  # Force garbage collection to free memory
        
        finally:
            media_fetcher.cleanup()
        
        # Remove duplicates while preserving order
        seen = set()
        unique_media = []
        for media_id, keyword in all_media:
            if media_id not in seen:
                seen.add(media_id)
                unique_media.append((media_id, keyword))
        
        logger.info(f"Total unique podcasts found for campaign {campaign_id}: {len(unique_media)}")
        return unique_media
    
    async def _trigger_immediate_episode_sync(self, media_ids: List[int], pool) -> None:
        """
        Trigger immediate episode sync for newly discovered podcasts.
        This ensures new podcasts have episodes available immediately instead of waiting 90 days.
        Uses the same episode sync logic but only for new media.
        """
        if not media_ids:
            return

        try:
            from podcast_outreach.services.media.episode_sync import MediaFetcher
            import aiohttp

            logger.info(f"Starting immediate episode sync for {len(media_ids)} new podcasts")

            # Get media details for syncing
            query = """
            SELECT media_id, name, rss_url, api_id, source_api
            FROM media
            WHERE media_id = ANY($1)
            """
            async with pool.acquire() as conn:
                media_to_sync = await conn.fetch(query, media_ids)

            if not media_to_sync:
                logger.warning("No media found for immediate episode sync")
                return

            # Initialize MediaFetcher for episode syncing
            media_fetcher = MediaFetcher()
            sync_semaphore = asyncio.Semaphore(5)  # Limited concurrency for immediate sync

            async with aiohttp.ClientSession() as http_session:
                tasks = []
                for media_item in media_to_sync:
                    task = media_fetcher.sync_episodes_for_media(
                        dict(media_item),
                        http_session,
                        sync_semaphore
                    )
                    tasks.append(task)

                results = await asyncio.gather(*tasks, return_exceptions=True)

                success_count = 0
                for i, result in enumerate(results):
                    if isinstance(result, Exception):
                        media_name = media_to_sync[i].get('name', f"Media ID {media_to_sync[i]['media_id']}")
                        logger.error(f"Error syncing episodes for new media '{media_name}': {result}")
                    else:
                        success_count += 1

            logger.info(f"✅ Immediate episode sync completed: {success_count}/{len(media_ids)} successful")

        except Exception as e:
            logger.error(f"Error in immediate episode sync: {e}", exc_info=True)

    async def _increment_match_count(self, person_id: int, count: int):
        """
        DEPRECATED: Match counting is now handled by database trigger.
        Kept for backward compatibility but no longer needed.
        """
        # The database trigger automatically increments current_weekly_matches
        # when a quality match (vetting_score >= 50) is created.
        # This method is no longer needed but kept to avoid breaking existing code.
        logger.debug(f"_increment_match_count called but not needed (person_id: {person_id}, count: {count})")
        pass
    
    async def reset_weekly_auto_discovery_counts(self):
        """
        DEPRECATED: Use reset_all_weekly_counts() instead.
        Reset weekly auto-discovery counts for paid users.
        Called weekly by scheduler.
        """
        logger.warning("reset_weekly_auto_discovery_counts is deprecated. Use reset_all_weekly_counts instead.")
        query = """
        UPDATE client_profiles
        SET auto_discovery_matches_this_week = 0,
            last_auto_discovery_reset = NOW(),
            updated_at = NOW()
        WHERE plan_type != 'free'
        AND last_auto_discovery_reset < NOW() - INTERVAL '7 days'
        RETURNING person_id;
        """
        pool = await get_background_task_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(query)
            count = len(rows)
            logger.info(f"Reset auto-discovery counts for {count} paid users")
            return count
    
    async def reset_all_weekly_counts(self) -> Dict[str, Any]:
        """
        Reset weekly counts for ALL users (free and paid) whose last reset was 7+ days ago.
        This runs daily and resets any profile that has reached its 7-day cycle.
        Returns detailed information about what was reset.
        """
        query = "SELECT * FROM reset_all_weekly_counts();"
        
        pool = await get_background_task_pool()
        async with pool.acquire() as conn:
            try:
                rows = await conn.fetch(query)
                
                # Group by user type for logging
                free_users_reset = [r for r in rows if r['plan_type'] == 'free']
                paid_users_reset = [r for r in rows if r['plan_type'] != 'free']
                
                # Log details
                logger.info(f"Weekly reset completed: {len(free_users_reset)} free users, {len(paid_users_reset)} paid users")
                
                # Log any concerning values
                for row in rows:
                    if row['prev_weekly_matches'] > 100:
                        logger.warning(f"User {row['person_id']} had {row['prev_weekly_matches']} weekly matches before reset")
                
                # Send notification about reset
                if len(rows) > 0:
                    event_bus = get_event_bus()
                    await event_bus.publish(Event(
                        type=EventType.SYSTEM_EVENT,
                        data={
                            "event": "weekly_counts_reset",
                            "total_users_reset": len(rows),
                            "free_users_reset": len(free_users_reset),
                            "paid_users_reset": len(paid_users_reset),
                            "timestamp": datetime.now(timezone.utc).isoformat()
                        }
                    ))
                
                return {
                    'total_reset': len(rows),
                    'free_users': len(free_users_reset),
                    'paid_users': len(paid_users_reset),
                    'details': [dict(r) for r in rows]
                }
            except Exception as e:
                logger.error(f"Error in weekly count reset: {e}")
                raise
    
    async def check_weekly_reset_health(self) -> Dict[str, Any]:
        """Check if weekly resets are working properly"""
        query = """
        SELECT 
            COUNT(*) FILTER (WHERE current_weekly_matches > weekly_match_allowance) as over_limit_users,
            COUNT(*) FILTER (WHERE last_weekly_match_reset < NOW() - INTERVAL '8 days') as stale_reset_users,
            MIN(last_weekly_match_reset) as oldest_reset,
            MAX(current_weekly_matches) as highest_match_count,
            COUNT(*) as total_users
        FROM client_profiles;
        """
        
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            result = await conn.fetchrow(query)
            
            health_status = {
                'healthy': result['over_limit_users'] == 0 and result['stale_reset_users'] == 0,
                'over_limit_users': result['over_limit_users'],
                'stale_reset_users': result['stale_reset_users'],
                'oldest_reset': result['oldest_reset'].isoformat() if result['oldest_reset'] else None,
                'highest_match_count': result['highest_match_count'],
                'total_users': result['total_users'],
                'checked_at': datetime.now(timezone.utc).isoformat()
            }
            
            if not health_status['healthy']:
                logger.error(f"Weekly reset health check failed: {health_status}")
                
                # Send alert
                event_bus = get_event_bus()
                await event_bus.publish(Event(
                    type=EventType.SYSTEM_ALERT,
                    data={
                        "alert": "weekly_reset_health_check_failed",
                        "details": health_status
                    }
                ))
                
            return health_status
    
    async def process_single_campaign(self, campaign_id: uuid.UUID) -> Dict[str, Any]:
        """
        Process auto-discovery for a single campaign immediately.
        Used when campaign becomes ready (questionnaire completed).
        """
        # Get campaign with profile info
        query = """
        SELECT 
            c.*,
            cp.person_id,
            cp.plan_type,
            cp.current_weekly_matches,
            cp.weekly_match_allowance,
            -- Calculate remaining matches based on unified limit
            COALESCE(cp.weekly_match_allowance, 
                CASE 
                    WHEN cp.plan_type = 'free' THEN 50
                    WHEN cp.plan_type = 'paid_basic' THEN 200
                    WHEN cp.plan_type = 'paid_premium' THEN 500
                    ELSE 50
                END
            ) - COALESCE(cp.current_weekly_matches, 0) as remaining_auto_matches
        FROM campaigns c
        JOIN people p ON c.person_id = p.person_id
        JOIN client_profiles cp ON p.person_id = cp.person_id
        WHERE c.campaign_id = $1
        AND c.auto_discovery_enabled = TRUE;
        """
        pool = await get_background_task_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(query, campaign_id)
            if row:
                campaign = dict(row)
                try:
                    return await asyncio.wait_for(
                        self._process_campaign_discovery(campaign),
                        timeout=MAX_RUNTIME_SECONDS
                    )
                except asyncio.TimeoutError:
                    logger.error(f"Single campaign discovery timed out after {MAX_RUNTIME_SECONDS}s")
                    bg_pool = await get_background_task_pool()
                    await campaign_queries.update_campaign(campaign_id, {
                        'auto_discovery_status': 'error',
                        'auto_discovery_error': f'Process timed out after {MAX_RUNTIME_SECONDS} seconds'
                    })
                    return {"error": f"Process timed out after {MAX_RUNTIME_SECONDS} seconds"}
            else:
                logger.warning(f"Campaign {campaign_id} not found or auto-discovery disabled")
                return {"error": "Campaign not found or auto-discovery disabled"}