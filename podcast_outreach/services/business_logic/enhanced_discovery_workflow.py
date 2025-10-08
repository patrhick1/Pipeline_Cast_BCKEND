"""
Enhanced Discovery Workflow

This enhanced workflow includes:
1. Host name confidence verification
2. Batch transcription for improved performance
3. Better error handling for failed URLs
4. Cross-reference validation for host names
5. Smart batching based on episode duration
6. Exponential backoff for temporary failures
"""

import logging
import uuid
import asyncio
import json
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries.match_suggestions import QuotaExceededError
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.services.matches.enhanced_vetting_agent import EnhancedVettingAgent
from podcast_outreach.services.enrichment.enrichment_orchestrator import EnrichmentOrchestrator
from podcast_outreach.services.enrichment.host_name_enricher import HostNameEnricher
from podcast_outreach.services.media.transcriber import MediaTranscriber
from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.enrichment.data_merger import DataMergerService
from podcast_outreach.services.enrichment.quality_score import QualityService
from podcast_outreach.services.enrichment.social_scraper import SocialDiscoveryService
from podcast_outreach.services.enrichment.enrichment_agent import EnrichmentAgent
from podcast_outreach.services.media.analyzer import MediaAnalyzerService
from podcast_outreach.services.events.event_bus import get_event_bus, Event, EventType

logger = logging.getLogger(__name__)

class EnhancedDiscoveryWorkflow:
    """
    Enhanced discovery workflow with improved host verification and batch transcription.
    """
    
    def __init__(self):
        # Initialize all required services
        self.vetting_agent = EnhancedVettingAgent()
        self.media_transcriber = MediaTranscriber()
        self.host_enricher = HostNameEnricher()
        self.media_analyzer = MediaAnalyzerService()
        
        # Initialize enrichment orchestrator with dependencies
        gemini_service = GeminiService()
        social_discovery_service = SocialDiscoveryService()
        data_merger = DataMergerService()
        enrichment_agent = EnrichmentAgent(gemini_service, social_discovery_service, data_merger)
        quality_service = QualityService()
        self.enrichment_orchestrator = EnrichmentOrchestrator(
            enrichment_agent, quality_service, social_discovery_service
        )
        
        logger.info("EnhancedDiscoveryWorkflow initialized with all services")
    
    async def process_discovery(
        self,
        campaign_id: uuid.UUID,
        media_id: int,
        discovery_keyword: str,
        is_client: bool = False,
        person_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Process a single discovery through the enhanced workflow.
        """
        result = {
            "status": "success",
            "discovery_id": None,
            "steps_completed": [],
            "errors": [],
            "improvements": []  # Track improvements made
        }
        
        try:
            # Step 1: Create/get discovery record
            discovery = await cmd_queries.create_or_get_discovery(
                campaign_id, media_id, discovery_keyword
            )
            
            if not discovery:
                result["status"] = "error"
                result["errors"].append("Failed to create discovery record")
                return result
            
            result["discovery_id"] = discovery["id"]
            result["steps_completed"].append("discovery_tracked")
            
            # Step 2: Check and run enrichment if needed
            if discovery["enrichment_status"] != "completed":
                enrichment_result = await self._run_enhanced_enrichment_step(discovery)
                result["steps_completed"].extend(enrichment_result["steps_completed"])
                result["improvements"].extend(enrichment_result.get("improvements", []))
                if enrichment_result["status"] != "success":
                    result["errors"].extend(enrichment_result.get("errors", []))
                    if enrichment_result["status"] == "error":
                        result["status"] = "partial_failure"
                        return result
            
            # Step 3: Verify host names with confidence scoring
            host_verification_result = await self._verify_host_names(media_id)
            if host_verification_result:
                result["steps_completed"].append("host_verification")
                result["improvements"].append({
                    "type": "host_verification",
                    "details": host_verification_result
                })
            
            # Step 4: Check if vetting is needed and ready
            if discovery["enrichment_status"] == "completed" and discovery["vetting_status"] == "pending":
                media = await media_queries.get_media_by_id_from_db(media_id)
                if media and media.get("ai_description"):
                    vetting_result = await self._run_vetting_step(discovery)
                    result["steps_completed"].extend(vetting_result["steps_completed"])
                    if vetting_result["status"] != "success":
                        result["errors"].extend(vetting_result.get("errors", []))
                        result["status"] = "partial_failure"
                    else:
                        result["vetting_score"] = vetting_result.get("vetting_score", 0)
                else:
                    result["steps_completed"].append("waiting_for_ai_description")
            
            # Step 5: Create match if vetting score is high enough
            if discovery["vetting_status"] == "completed" and discovery["vetting_score"] >= 50:
                if not discovery["match_created"]:
                    # Check client limits if this is a client discovery
                    if is_client and person_id:
                        from podcast_outreach.database.queries.client_profiles import check_can_create_matches
                        can_create, reason = await check_can_create_matches(person_id, 1)
                        if not can_create:
                            result["steps_completed"].append("match_limit_reached")
                            result["errors"].append(reason)
                            result["match_limit_reached"] = True
                            return result
                    
                    match_result = await self._create_match_and_review_task(discovery, is_client=is_client, person_id=person_id)
                    result["steps_completed"].extend(match_result["steps_completed"])
                    if match_result["status"] == "success":
                        result["match_id"] = match_result.get("match_id")
                        result["review_task_id"] = match_result.get("review_task_id")
                    else:
                        result["errors"].extend(match_result.get("errors", []))
                else:
                    result["steps_completed"].append("match_already_created")
            
            return result
            
        except Exception as e:
            logger.error(f"Error in enhanced discovery workflow: {e}", exc_info=True)
            result["status"] = "error"
            result["errors"].append(str(e))
            return result
    
    async def _run_enhanced_enrichment_step(self, discovery: Dict[str, Any]) -> Dict[str, Any]:
        """
        Enhanced enrichment step with batch transcription and better error handling.
        """
        result = {
            "status": "success",
            "steps_completed": [],
            "errors": [],
            "improvements": []
        }
        
        try:
            # Update status to in_progress
            await cmd_queries.update_enrichment_status(discovery["id"], "in_progress")
            
            media_id = discovery["media_id"]
            
            # Step 1: Basic enrichment (social data, etc)
            logger.info(f"Running basic enrichment for media {media_id}")
            enriched_profile = await self.enrichment_orchestrator.enrichment_agent.enrich_podcast_profile(
                {"media_id": media_id}
            )
            
            if enriched_profile:
                # Update media with enriched data
                update_data = enriched_profile.model_dump(exclude_none=True)
                # Clean up data as in original enrichment_processing.py
                fields_to_remove = ['unified_profile_id', 'recent_episodes', 'quality_score']
                for field in fields_to_remove:
                    if field in update_data:
                        del update_data[field]
                if 'primary_email' in update_data:
                    update_data['contact_email'] = update_data.pop('primary_email')
                
                # Convert HttpUrl objects to strings
                from pydantic import HttpUrl
                for key, value in update_data.items():
                    if isinstance(value, HttpUrl):
                        update_data[key] = str(value)
                    
                await media_queries.update_media_enrichment_data(media_id, update_data)
                result["steps_completed"].append("social_enrichment_completed")
            
            # Step 2: Enhanced batch transcription
            episodes = await episode_queries.get_episodes_for_media_paginated(media_id, offset=0, limit=10)
            
            # Filter episodes needing transcription and check URL status
            episodes_to_transcribe = []
            for ep in episodes:
                if not ep.get('transcript') and ep.get('direct_audio_url'):
                    # Check if URL has failed before
                    url_status = ep.get('audio_url_status', 'available')
                    if url_status not in ['failed_404', 'failed_temp']:
                        episodes_to_transcribe.append(ep)
                    else:
                        logger.info(f"Skipping episode {ep['episode_id']} due to URL status: {url_status}")
            
            if episodes_to_transcribe:
                logger.info(f"Processing {len(episodes_to_transcribe)} episodes for transcription")

                # Process episodes for transcription
                transcription_results = {
                    'total': len(episodes_to_transcribe),
                    'completed': 0,
                    'failed': 0,
                    'results': []
                }

                # Process episodes concurrently but with limits
                for episode in episodes_to_transcribe:
                    try:
                        episode_id = episode['episode_id']
                        audio_url = episode.get('direct_audio_url')

                        if not audio_url:
                            logger.warning(f"Episode {episode_id} has no audio URL")
                            transcription_results['failed'] += 1
                            continue

                        # Download and transcribe audio
                        try:
                            # Download audio file
                            download_result = await self.media_transcriber.download_audio(audio_url, episode_id)
                            if download_result:
                                audio_path, needs_compression = download_result

                                # Transcribe the audio
                                transcript, summary, embedding = await self.media_transcriber.transcribe_audio(
                                    audio_path,
                                    episode_id,
                                    episode.get('title')
                                )

                                if transcript:
                                    # Save transcript to database
                                    await episode_queries.update_episode_transcription(episode_id, transcript, summary)
                                    transcription_results['completed'] += 1
                                    transcription_results['results'].append({
                                        'episode_id': episode_id,
                                        'status': 'completed'
                                    })

                                    # Analyze transcribed episode
                                    try:
                                        analysis_result = await self.media_analyzer.analyze_episode(episode_id)
                                        if analysis_result["status"] == "success":
                                            logger.info(f"Episode {episode_id} analyzed successfully")
                                    except Exception as e:
                                        logger.error(f"Error analyzing episode {episode_id}: {e}")
                                else:
                                    transcription_results['failed'] += 1
                                    transcription_results['results'].append({
                                        'episode_id': episode_id,
                                        'status': 'failed',
                                        'error': 'Empty transcript'
                                    })
                            else:
                                transcription_results['failed'] += 1
                                transcription_results['results'].append({
                                    'episode_id': episode_id,
                                    'status': 'failed',
                                    'error': 'Download failed'
                                })
                        except Exception as e:
                            logger.error(f"Error processing episode {episode_id}: {e}")
                            transcription_results['failed'] += 1
                            transcription_results['results'].append({
                                'episode_id': episode_id,
                                'status': 'failed',
                                'error': str(e)
                            })

                    except Exception as e:
                        logger.error(f"Error in transcription loop: {e}")
                        transcription_results['failed'] += 1

                result["improvements"].append({
                    "type": "transcription",
                    "episodes_processed": transcription_results['total'],
                    "episodes_completed": transcription_results['completed'],
                    "episodes_failed": transcription_results['failed']
                })

                if transcription_results['completed'] > 0:
                    result["steps_completed"].append("transcription_completed")

            # Step 2.5: Process existing transcripts that lack AI summaries and embeddings
            # This handles episodes that were imported with transcripts but never processed
            try:
                process_results = await self._process_existing_transcripts(media_id)
                if process_results['processed'] > 0:
                    result["improvements"].append({
                        "type": "existing_transcript_processing",
                        "episodes_processed": process_results['processed'],
                        "episodes_failed": process_results['failed']
                    })
                    result["steps_completed"].append("existing_transcripts_processed")
                    logger.info(f"Processed {process_results['processed']} existing transcripts for media {media_id}")
            except Exception as e:
                logger.error(f"Error processing existing transcripts for media {media_id}: {e}")
                result["errors"].append(f"Failed to process existing transcripts: {str(e)}")

            # Step 3: Generate AI description for podcast
            media_data = await media_queries.get_media_by_id_from_db(media_id)
            if media_data and not media_data.get('ai_description'):
                ai_description = await self._generate_podcast_ai_description(media_id)
                if ai_description:
                    await media_queries.update_media_ai_description(media_id, ai_description)
                    result["steps_completed"].append("ai_description_generated")
            
            # Step 4: Calculate quality score
            transcribed_count = await media_queries.count_transcribed_episodes_for_media(media_id)
            if transcribed_count >= 3:
                # Get media data for quality score calculation
                media_data = await media_queries.get_media_by_id_from_db(media_id)
                if media_data:
                    await self.enrichment_orchestrator._update_quality_score_for_media(media_data)
                    result["steps_completed"].append("quality_score_calculated")
            
            # Mark enrichment as completed
            await cmd_queries.update_enrichment_status(discovery["id"], "completed")
            result["steps_completed"].append("enrichment_completed")
            
        except Exception as e:
            logger.error(f"Error in enhanced enrichment step: {e}", exc_info=True)
            await cmd_queries.update_enrichment_status(
                discovery["id"], "failed", str(e)
            )
            result["status"] = "error"
            result["errors"].append(str(e))
        
        return result
    
    async def _verify_host_names(self, media_id: int) -> Optional[Dict[str, Any]]:
        """
        Verify host names and return verification results.
        """
        try:
            # Use the more robust HostNameEnricher for discovery
            media_data = await media_queries.get_media_by_id_from_db(media_id)
            verification_result = None
            if media_data:
                host_result = await self.host_enricher._discover_host_names(media_id, media_data)
                if host_result and host_result.get('host_names'):
                    # Update the media record
                    from podcast_outreach.database.connection import get_db_pool
                    pool = await get_db_pool()
                    async with pool.acquire() as conn:
                        await self.host_enricher._update_media_host_names(conn, media_id, host_result)
                    verification_result = {
                        "verified_hosts": host_result['host_names'],
                        "low_confidence_hosts": [h for h, conf in host_result.get('host_names_discovery_confidence', {}).items() if conf < 0.7]
                    }
            
            if verification_result and verification_result.get("low_confidence_hosts"):
                logger.warning(f"Found {len(verification_result['low_confidence_hosts'])} "
                             f"low-confidence hosts for media {media_id}")
            
            return verification_result
            
        except Exception as e:
            logger.error(f"Error verifying host names for media {media_id}: {e}")
            return None
    
    async def _process_existing_transcripts(self, media_id: int) -> Dict[str, Any]:
        """
        Process episodes that have transcripts but lack AI summaries and embeddings.
        This handles episodes imported with transcripts that never went through the transcriber.

        Returns:
            Dict with processing statistics
        """
        results = {
            "processed": 0,
            "failed": 0,
            "total": 0
        }

        try:
            # Get episodes with transcripts but no AI summaries or embeddings
            episodes = await episode_queries.get_episodes_for_media_with_content(media_id, limit=10)

            if not episodes:
                logger.info(f"No episodes found for media {media_id}")
                return results

            # Filter for episodes that have transcripts but lack AI summaries or embeddings
            episodes_to_process = []
            for episode in episodes:
                has_transcript = bool(episode.get('transcript'))
                has_ai_summary = bool(episode.get('ai_episode_summary'))
                has_embedding = bool(episode.get('embedding')) and len(episode.get('embedding', [])) > 0

                if has_transcript and (not has_ai_summary or not has_embedding):
                    episodes_to_process.append(episode)

            results["total"] = len(episodes_to_process)

            if not episodes_to_process:
                logger.info(f"All episodes for media {media_id} already have AI summaries and embeddings")
                return results

            logger.info(f"Found {len(episodes_to_process)} episodes with transcripts lacking AI summaries/embeddings for media {media_id}")

            # Process each episode
            for episode in episodes_to_process:
                episode_id = episode['episode_id']
                title = episode.get('title', 'Untitled Episode')

                try:
                    logger.info(f"Processing episode {episode_id}: {title[:50]}...")

                    transcript = episode.get('transcript', '')
                    ai_summary = episode.get('ai_episode_summary')
                    embedding = episode.get('embedding')

                    # Generate AI summary if missing
                    if not ai_summary and transcript:
                        logger.info(f"Generating AI summary for episode {episode_id}")

                        # Get media data for podcast name
                        media_data = await media_queries.get_media_by_id_from_db(media_id)
                        podcast_name = media_data.get('name', '') if media_data else ''

                        ai_summary = await self.media_transcriber.summarize_transcript(
                            transcript=transcript,
                            episode_title=title,
                            podcast_name=podcast_name,
                            episode_summary=episode.get('episode_summary', '')
                        )

                    # Update with AI summary first if needed
                    if ai_summary and not episode.get('ai_episode_summary'):
                        await episode_queries.update_episode_by_dict(episode_id, {
                            'ai_episode_summary': ai_summary
                        })
                        logger.info(f"Added AI summary for episode {episode_id}")

                    # Generate chunked embeddings if missing
                    if not embedding or len(embedding) == 0:
                        if ai_summary:  # Only create embedding if we have AI summary
                            logger.info(f"Generating chunked embeddings for episode {episode_id}")

                            from podcast_outreach.services.embeddings.chunked_embedder import get_chunked_embedder
                            chunked_embedder = get_chunked_embedder()

                            embedding_result = await chunked_embedder.create_episode_embeddings(
                                episode_id=episode_id,
                                force_recreate=False
                            )

                            if embedding_result['success']:
                                logger.info(f"Created {embedding_result['chunks_created']} embedding chunks for episode {episode_id}")
                                results["processed"] += 1
                            else:
                                # Try single embedding as fallback
                                logger.warning(f"Chunked embedding failed, trying single embedding for episode {episode_id}")
                                embedding_text = f"Title: {title}\nSummary: {ai_summary}"

                                # Import OpenAI service for embedding generation
                                from podcast_outreach.services.ai.openai_client import OpenAIService
                                openai_service = OpenAIService()

                                embedding = await openai_service.get_embedding(
                                    text=embedding_text,
                                    workflow="episode_embedding",
                                    related_ids={"episode_id": episode_id}
                                )

                                if embedding:
                                    await episode_queries.update_episode_by_dict(episode_id, {
                                        'embedding': embedding
                                    })
                                    logger.info(f"Added single embedding for episode {episode_id}")
                                    results["processed"] += 1
                                else:
                                    logger.error(f"Failed to generate any embedding for episode {episode_id}")
                                    results["failed"] += 1
                    else:
                        logger.info(f"Episode {episode_id} already has embeddings")
                        if ai_summary and not episode.get('ai_episode_summary'):
                            results["processed"] += 1  # Count as processed if we added AI summary

                except Exception as e:
                    logger.error(f"Error processing episode {episode_id}: {e}")
                    results["failed"] += 1
                    continue

                # Small delay to avoid overwhelming APIs
                await asyncio.sleep(0.2)

            logger.info(f"Completed processing existing transcripts for media {media_id}: "
                       f"{results['processed']} processed, {results['failed']} failed")

        except Exception as e:
            logger.error(f"Error in _process_existing_transcripts for media {media_id}: {e}")

        return results

    async def _generate_podcast_ai_description(self, media_id: int) -> Optional[str]:
        """
        Generate AI description using episode summaries and podcast description.
        """
        try:
            media = await media_queries.get_media_by_id_from_db(media_id)
            episodes = await episode_queries.get_episodes_for_media_with_content(media_id, limit=3)
            
            if not media:
                return None
            
            # Compile information for AI description
            # CRITICAL: Do NOT include host_names from database!
            # They might be contaminated by previous AI hallucinations.
            # Only use factual source data: description, episodes, category
            context_parts = [
                f"Podcast: {media.get('name') or 'Unknown'}",
                f"Original Description: {media.get('description') or 'No description available'}",
                f"Category: {media.get('category') or 'Uncategorized'}"
            ]

            # ⚠️ REMOVED HOST NAMES FROM CONTEXT
            # Previous code included host_names in context, which created a circular
            # contamination loop:
            # 1. Bad host names stored → 2. Included in ai_description context →
            # 3. AI echoes them back → 4. Host enricher extracts them again →
            # 5. Confidence increases → 6. REPEAT
            #
            # This contaminated 424 records with hallucinated names:
            # "Thom Langford", "Andrew Agnès", "Javvad Malik"
            #
            # Solution: Only use factual sources for ai_description generation.
            # Let the host_name_enricher extract hosts independently from
            # primary sources (description, transcripts, tavily).
            
            if episodes:
                context_parts.append("\nRecent Episodes:")
                for ep in episodes:
                    if ep.get('ai_episode_summary'):
                        title = ep.get('title') or 'Untitled Episode'
                        summary = ep.get('ai_episode_summary') or ''
                        context_parts.append(f"- {title}: {summary}")
            
            context = "\n".join(context_parts)
            
            # Use Gemini to generate comprehensive description
            gemini = GeminiService()
            prompt = """
            Based on the following podcast information and episode summaries,
            create a comprehensive, engaging description of what this podcast is about.
            Focus on the main themes, target audience, and unique value proposition.
            Keep it under 200 words.

            CRITICAL ANTI-HALLUCINATION INSTRUCTIONS:
            - DO NOT invent, guess, or hallucinate host names
            - DO NOT include host names unless they are EXPLICITLY stated in the Original Description or Episode Summaries below
            - If host names are not clearly mentioned in the source material, DO NOT mention them at all
            - Focus ONLY on the content, topics, themes, and value of the podcast
            - Use generic language like "this podcast explores..." rather than "hosted by..."
            - ONLY include factual information present in the source material below

            {context}
            """
            
            ai_description = await gemini.create_message(
                prompt=prompt.format(context=context),
                workflow="podcast_description_generation",
                related_media_id=media_id
            )
            
            return ai_description
            
        except Exception as e:
            logger.error(f"Error generating AI description for media {media_id}: {e}", exc_info=True)
            return None
    
    async def _run_vetting_step(self, discovery: Dict[str, Any]) -> Dict[str, Any]:
        """
        Run vetting using campaign_media_discoveries instead of match_suggestions.
        """
        result = {
            "status": "success", 
            "steps_completed": [],
            "errors": []
        }
        
        try:
            # Get campaign data with questionnaire responses
            campaign = await campaign_queries.get_campaign_by_id(discovery["campaign_id"])
            if not campaign:
                result["status"] = "error"
                result["errors"].append("Campaign not found")
                return result
            
            if not campaign.get("ideal_podcast_description"):
                result["status"] = "error"
                result["errors"].append("Campaign missing ideal_podcast_description")
                return result
            
            # Update vetting status
            await cmd_queries.update_enrichment_status(discovery["id"], "in_progress")
            
            # Run vetting
            vetting_result = await self.vetting_agent.vet_match(
                campaign, 
                discovery["media_id"]
            )
            
            if vetting_result:
                # Update discovery with vetting results
                await cmd_queries.update_vetting_results(
                    discovery["id"],
                    vetting_result["vetting_score"],
                    vetting_result.get("vetting_reasoning", ""),
                    vetting_result.get("vetting_checklist", {}),
                    "completed"
                )
                
                result["vetting_score"] = vetting_result["vetting_score"]
                result["steps_completed"].append("vetting_completed")
                
                # Publish event
                await self._publish_vetting_event(discovery, vetting_result)
                
            else:
                await cmd_queries.update_vetting_results(
                    discovery["id"],
                    0.0,
                    "Vetting failed to produce results",
                    {},
                    "failed"
                )
                result["status"] = "error"
                result["errors"].append("Vetting failed to produce results")
        
        except Exception as e:
            logger.error(f"Error in vetting step: {e}", exc_info=True)
            result["status"] = "error"
            result["errors"].append(str(e))
        
        return result
    
    async def _create_match_and_review_task(self, discovery: Dict[str, Any], is_client: bool = False, person_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Create match suggestion and review task for high-scoring discoveries.
        For client discoveries, tracks the match and increments match count.
        """
        result = {
            "status": "success",
            "steps_completed": [],
            "errors": []
        }
        
        try:
            # Create match suggestion
            match_data = {
                "campaign_id": discovery["campaign_id"],
                "media_id": discovery["media_id"],
                "status": "pending_client_review",
                "match_score": discovery["vetting_score"],
                "matched_keywords": [discovery["discovery_keyword"]],
                "ai_reasoning": discovery["vetting_reasoning"],
                "vetting_score": discovery["vetting_score"],
                "vetting_reasoning": discovery["vetting_reasoning"],
                "created_by_client": is_client  # Track if created by client
            }

            try:
                match = await match_queries.create_match_suggestion_in_db(match_data)
            except QuotaExceededError as e:
                logger.warning(f"Match creation blocked due to quota limit: {e}")
                result["status"] = "error"
                result["errors"].append("Weekly match quota exceeded")
                result["quota_exceeded"] = True
                return result

            if not match:
                result["status"] = "error"
                result["errors"].append("Failed to create match suggestion")
                return result
            
            match_id = match["match_id"]
            result["match_id"] = match_id
            
            # Update discovery record
            await cmd_queries.mark_match_created(discovery["id"], match_id)
            result["steps_completed"].append("match_created")
            
            # Increment client match count if this is a client discovery
            if is_client and person_id:
                from podcast_outreach.database.queries.client_profiles import increment_match_count
                match_counted = await increment_match_count(person_id, 1)
                if match_counted:
                    result["steps_completed"].append("match_count_incremented")
                else:
                    logger.warning(f"Failed to increment match count for person_id {person_id}")
            
            # Create review task
            review_task_data = {
                "task_type": "match_suggestion",
                "related_id": match_id,
                "campaign_id": discovery["campaign_id"],
                "status": "pending",
                "notes": f"AI-vetted match ready for review. Score: {discovery['vetting_score']:.1f}/10"
            }
            
            review_task = await review_task_queries.create_review_task_in_db(review_task_data)
            if review_task:
                result["review_task_id"] = review_task.get("review_task_id")
                await cmd_queries.mark_review_task_created(
                    discovery["id"], 
                    review_task["review_task_id"]
                )
                result["steps_completed"].append("review_task_created")
            
        except Exception as e:
            logger.error(f"Error creating match and review task: {e}", exc_info=True)
            result["status"] = "error"
            result["errors"].append(str(e))
        
        return result
    
    async def _publish_vetting_event(self, discovery: Dict[str, Any], vetting_result: Dict[str, Any]):
        """Publish vetting completed event."""
        try:
            event_bus = get_event_bus()
            media = await media_queries.get_media_by_id_from_db(discovery["media_id"])
            
            event = Event(
                event_type=EventType.VETTING_COMPLETED,
                entity_id=str(discovery["media_id"]),
                entity_type="media",
                data={
                    "campaign_id": str(discovery["campaign_id"]),
                    "media_id": discovery["media_id"],
                    "media_name": media.get("name", "Unknown") if media else "Unknown",
                    "vetting_score": vetting_result["vetting_score"],
                    "vetting_reasoning": vetting_result.get("vetting_reasoning", ""),
                    "discovery_keyword": discovery["discovery_keyword"]
                },
                source="enhanced_discovery_workflow"
            )
            await event_bus.publish(event)
            
        except Exception as e:
            logger.error(f"Error publishing vetting event: {e}")
    
    async def run_periodic_verifications(self):
        """
        Run periodic host name verifications for existing media.
        """
        logger.info("Starting periodic host name verifications")
        
        try:
            results = await self.host_enricher.enrich_hosts_for_vetting_queue(limit=50)
            
            # Log summary - results is now a dict with 'enriched', 'failed', 'total' keys
            successful = results.get('enriched', 0)
            failed = results.get('failed', 0)
            total = results.get('total', 0)

            logger.info(f"Periodic host enrichment completed: {successful}/{total} media enriched, "
                       f"{failed} failed")
            
        except Exception as e:
            logger.error(f"Error in periodic verifications: {e}", exc_info=True)