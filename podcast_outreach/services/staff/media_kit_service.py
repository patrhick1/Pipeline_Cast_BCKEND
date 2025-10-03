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
        Upload questionnaire data for a campaign and optionally generate media kit.

        Args:
            campaign_id: Campaign UUID
            questionnaire_data: Questionnaire JSON data
            generate_media_kit: Whether to automatically generate media kit after upload

        Returns:
            Tuple of (success: bool, result: dict with details or error)
        """
        try:
            logger.info(f"Uploading questionnaire for campaign: {campaign_id}")

            # Verify campaign exists
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign:
                return False, {"error": f"Campaign {campaign_id} not found"}

            # Update campaign with questionnaire data
            update_data = {
                "questionnaire_responses": questionnaire_data
            }

            updated_campaign = await campaign_queries.update_campaign_in_db(
                campaign_id,
                update_data
            )

            if not updated_campaign:
                return False, {"error": "Failed to save questionnaire data"}

            logger.info(f"Questionnaire saved for campaign {campaign_id}")

            result = {
                "questionnaire_saved": True,
                "campaign_id": str(campaign_id)
            }

            # Generate media kit if requested
            if generate_media_kit:
                logger.info("Generating media kit after questionnaire upload...")
                success, media_kit_result = await MediaKitOperationsService.generate_media_kit(
                    campaign_id,
                    use_llm_keyword_refinement=True,
                    force_regenerate=True  # Force regeneration after new questionnaire
                )

                result["media_kit_generated"] = success
                if success:
                    result["media_kit_slug"] = media_kit_result.get('media_kit_slug')
                    result["media_kit_id"] = media_kit_result.get('media_kit_id')
                else:
                    result["media_kit_error"] = media_kit_result.get('error', 'Unknown error')

            return True, result

        except Exception as e:
            logger.error(f"Error uploading questionnaire: {e}", exc_info=True)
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
