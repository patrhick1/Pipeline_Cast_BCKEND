# podcast_outreach/services/staff/media_kit_service.py
"""
Service for managing media kit generation and questionnaire uploads.
Extracted from generate_media_kit_for_campaign.py for reuse in API endpoints.
"""

import logging
import uuid
from typing import Dict, Any, Optional, Tuple, List

from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.services.campaigns.content_processor import ClientContentProcessor
from podcast_outreach.services.media_kits.generator import MediaKitService as MediaKitGenerator
from podcast_outreach.services.campaigns.questionnaire_processor import QuestionnaireProcessor

logger = logging.getLogger(__name__)


class MediaKitOperationsService:
    """Service for media kit operations (generation and questionnaire management)."""

    @staticmethod
    async def verify_campaign_data(campaign_id: uuid.UUID) -> Tuple[Optional[Dict], Optional[Dict], List[str]]:
        """
        Verify and analyze campaign data for media kit generation.

        Returns:
            Tuple of (campaign, person, warnings)
        """
        warnings = []

        try:
            # Get campaign data
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign:
                warnings.append(f"Campaign {campaign_id} not found")
                return None, None, warnings

            # Get person data
            person_id = campaign.get('person_id')
            if not person_id:
                warnings.append("No person_id found for campaign")
                return campaign, None, warnings

            person = await people_queries.get_person_by_id_from_db(person_id)
            if not person:
                warnings.append(f"Person {person_id} not found")
                return campaign, None, warnings

            # Analyze data availability
            has_bio = bool(person.get('bio') or campaign.get('campaign_bio'))
            has_angles = bool(campaign.get('campaign_angles'))
            has_questionnaire = bool(campaign.get('questionnaire_responses'))

            if not has_bio and not has_angles and not has_questionnaire:
                warnings.append("No bio, angles, or questionnaire data found - media kit will be basic")

            if not has_bio:
                warnings.append("No bio data available")
            if not has_angles:
                warnings.append("No campaign angles available")
            if not has_questionnaire:
                warnings.append("No questionnaire responses available")

            return campaign, person, warnings

        except Exception as e:
            logger.error(f"Error verifying campaign data: {e}", exc_info=True)
            warnings.append(f"Error verifying data: {str(e)}")
            return None, None, warnings

    @staticmethod
    async def generate_media_kit(
        campaign_id: uuid.UUID,
        use_llm_keyword_refinement: bool = True,
        force_regenerate: bool = False
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Generate media kit, campaign keywords, and embeddings for a campaign.

        Args:
            campaign_id: Campaign UUID
            use_llm_keyword_refinement: Whether to use LLM for keyword refinement
            force_regenerate: Force regeneration even if media kit exists

        Returns:
            Tuple of (success: bool, result: dict with details or error)
        """
        try:
            logger.info(f"Starting media kit generation for campaign: {campaign_id}")

            # Verify campaign exists and has necessary data
            campaign, person, warnings = await MediaKitOperationsService.verify_campaign_data(campaign_id)

            if not campaign or not person:
                return False, {
                    "error": "Cannot proceed without valid campaign and person data",
                    "warnings": warnings
                }

            # Check if media kit already exists and force_regenerate is False
            if not force_regenerate:
                media_kit_service = MediaKitGenerator()
                existing_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)
                if existing_kit:
                    logger.info(f"Media kit already exists for campaign {campaign_id}")
                    return True, {
                        "media_kit_id": existing_kit.get('media_kit_id'),
                        "media_kit_slug": existing_kit.get('slug'),
                        "already_exists": True,
                        "warnings": warnings
                    }

            # Process and embed campaign data
            logger.info("Processing campaign content and generating embeddings...")
            content_processor = ClientContentProcessor()

            success = await content_processor.process_and_embed_campaign_data(
                campaign_id=campaign_id,
                use_llm_keyword_refinement=use_llm_keyword_refinement
            )

            if not success:
                return False, {
                    "error": "Failed to process campaign content and generate embeddings",
                    "warnings": warnings
                }

            logger.info("Successfully processed campaign content")

            # Fetch updated campaign to get results
            updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            keywords = updated_campaign.get('campaign_keywords', []) if updated_campaign else []
            has_embedding = updated_campaign.get('embedding') is not None if updated_campaign else False

            # Check if media kit was created
            media_kit_service = MediaKitGenerator()
            media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)

            if not media_kit:
                logger.warning("Media kit was not found, attempting manual generation...")
                media_kit = await media_kit_service.create_or_update_media_kit(campaign_id)

            if media_kit:
                logger.info(f"Media kit generated successfully for campaign {campaign_id}")
                return True, {
                    "media_kit_id": media_kit.get('media_kit_id'),
                    "media_kit_slug": media_kit.get('slug'),
                    "media_kit_title": media_kit.get('title'),
                    "keywords_count": len(keywords),
                    "embedding_generated": has_embedding,
                    "talking_points_count": len(media_kit.get('talking_points', [])),
                    "sample_questions_count": len(media_kit.get('sample_questions', [])),
                    "warnings": warnings
                }
            else:
                return False, {
                    "error": "Failed to generate media kit",
                    "keywords_count": len(keywords),
                    "embedding_generated": has_embedding,
                    "warnings": warnings
                }

        except Exception as e:
            logger.error(f"Error during media kit generation: {e}", exc_info=True)
            return False, {"error": str(e)}

    @staticmethod
    async def upload_questionnaire(
        campaign_id: uuid.UUID,
        questionnaire_data: Dict[str, Any],
        generate_media_kit: bool = True
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Upload questionnaire data for a campaign and trigger the complete automated workflow.

        This method replicates the exact workflow that happens when users submit questionnaires:
        1. Process questionnaire (keywords, mock interview)
        2. Generate bio & angles (via AnglesProcessorPG)
        3. Generate ideal podcast description
        4. Process content & generate embeddings
        5. Generate media kit

        Args:
            campaign_id: Campaign UUID
            questionnaire_data: Questionnaire JSON data
            generate_media_kit: Whether to automatically generate media kit after upload (recommended)

        Returns:
            Tuple of (success: bool, result: dict with details or error)
        """
        try:
            logger.info(f"="*60)
            logger.info(f"Starting complete questionnaire processing workflow for campaign: {campaign_id}")
            logger.info(f"="*60)

            # Verify campaign exists
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign:
                return False, {"error": f"Campaign {campaign_id} not found"}

            # ============================================================
            # STEP 1: Process Questionnaire
            # This triggers the complete automated workflow:
            # - Generates keywords from questionnaire (20 keywords via LLM)
            # - Generates mock interview transcript
            # - Automatically triggers AnglesProcessorPG for bio/angles generation
            # - Which triggers ClientContentProcessor for embeddings
            # - Which triggers MediaKitService for media kit generation
            # ============================================================
            logger.info(f"STEP 1: Processing questionnaire with QuestionnaireProcessor...")
            processor = QuestionnaireProcessor()

            processing_result = await processor.process_campaign_questionnaire_submission(
                campaign_id=campaign_id,
                questionnaire_data=questionnaire_data
            )

            if not processing_result.get('success'):
                error_msg = processing_result.get('error', 'Unknown error during questionnaire processing')
                logger.error(f"Questionnaire processing failed: {error_msg}")
                return False, {"error": error_msg}

            logger.info(f"✅ STEP 1 Complete: Questionnaire processed successfully")
            logger.info(f"   - Keywords generated: {processing_result.get('keywords_count', 0)}")
            logger.info(f"   - Status: {processing_result.get('status', 'unknown')}")

            # ============================================================
            # STEP 2-5: Automatic Workflow (handled by QuestionnaireProcessor)
            # - Bio & Angles generation (AnglesProcessorPG)
            # - Ideal podcast description generation
            # - Content processing & embeddings (ClientContentProcessor)
            # - Media kit generation (MediaKitService)
            # ============================================================
            logger.info(f"STEP 2-5: Automated workflow triggered (bio, angles, embeddings, media kit)...")
            logger.info(f"   This happens automatically via the questionnaire processor pipeline")

            # Fetch updated campaign to verify what was generated
            updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)

            if not updated_campaign:
                logger.warning(f"Could not fetch updated campaign {campaign_id} after processing")
            else:
                logger.info(f"✅ Verifying generated artifacts:")
                logger.info(f"   - Questionnaire responses: {'✓' if updated_campaign.get('questionnaire_responses') else '✗'}")
                logger.info(f"   - Questionnaire keywords: {len(updated_campaign.get('questionnaire_keywords', []))} keywords")
                logger.info(f"   - Mock interview: {'✓' if updated_campaign.get('mock_interview_transcript') else '✗'}")
                logger.info(f"   - Campaign bio: {'✓' if updated_campaign.get('campaign_bio') else '✗'}")
                logger.info(f"   - Campaign angles: {'✓' if updated_campaign.get('campaign_angles') else '✗'}")
                logger.info(f"   - GDoc keywords: {len(updated_campaign.get('gdoc_keywords', []))} keywords")
                logger.info(f"   - Final keywords: {len(updated_campaign.get('campaign_keywords', []))} keywords")
                logger.info(f"   - Ideal podcast description: {'✓' if updated_campaign.get('ideal_podcast_description') else '✗'}")
                logger.info(f"   - Embedding: {'✓' if updated_campaign.get('embedding') is not None else '✗'}")

            # Check if media kit was created
            media_kit_service = MediaKitGenerator()
            media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)

            # Build comprehensive result
            result = {
                "questionnaire_saved": True,
                "campaign_id": str(campaign_id),
                "workflow_completed": True,
                "keywords_generated": processing_result.get('keywords_count', 0),
                "bio_generated": bool(updated_campaign.get('campaign_bio')) if updated_campaign else False,
                "angles_generated": bool(updated_campaign.get('campaign_angles')) if updated_campaign else False,
                "ideal_podcast_description_generated": bool(updated_campaign.get('ideal_podcast_description')) if updated_campaign else False,
                "embedding_generated": (updated_campaign.get('embedding') is not None) if updated_campaign else False,
                "media_kit_generated": bool(media_kit),
                "media_kit_slug": media_kit.get('slug') if media_kit else None,
                "media_kit_id": str(media_kit.get('media_kit_id')) if media_kit else None
            }

            logger.info(f"="*60)
            logger.info(f"✅ Complete workflow finished for campaign {campaign_id}")
            logger.info(f"="*60)
            logger.info(f"Final Results:")
            for key, value in result.items():
                if key not in ['campaign_id']:
                    logger.info(f"   - {key}: {value}")

            return True, result

        except Exception as e:
            logger.error(f"Error in complete questionnaire processing workflow: {e}", exc_info=True)
            return False, {"error": str(e)}

    @staticmethod
    async def get_campaigns_for_selection() -> List[Dict[str, Any]]:
        """Get list of campaigns suitable for media kit operations."""
        try:
            # Get all campaigns
            # Note: This is a simplified version. In production, you'd want pagination
            # and filtering based on the staff/admin's access rights
            campaigns = await campaign_queries.get_all_campaigns_from_db(skip=0, limit=1000)

            campaign_list = []
            for campaign in campaigns:
                # Get person details
                person = await people_queries.get_person_by_id_from_db(campaign['person_id'])

                # Check if media kit exists
                media_kit_service = MediaKitGenerator()
                campaign_id = campaign['campaign_id']
                # Handle both UUID objects and strings
                if isinstance(campaign_id, str):
                    campaign_id = uuid.UUID(campaign_id)
                media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)

                campaign_list.append({
                    "campaign_id": str(campaign['campaign_id']),
                    "campaign_name": campaign.get('campaign_name', 'Unnamed Campaign'),
                    "person_id": campaign['person_id'],
                    "client_name": person.get('full_name') if person else None,
                    "has_questionnaire": bool(campaign.get('questionnaire_responses')),
                    "has_media_kit": bool(media_kit),
                    "created_at": campaign.get('created_at').isoformat() if campaign.get('created_at') else None
                })

            return campaign_list

        except Exception as e:
            logger.error(f"Error getting campaigns for selection: {e}", exc_info=True)
            return []
