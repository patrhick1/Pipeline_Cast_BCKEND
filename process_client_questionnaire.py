#!/usr/bin/env python3
"""
Dynamic script to process any client's questionnaire JSON and generate bio, angles, and media kit.

This script follows the existing system flow:
1. Loads the JSON questionnaire data
2. Processes it using QuestionnaireProcessor.process_campaign_questionnaire_submission()
   - This updates questionnaire_responses, generates keywords, and creates mock interview
   - It also triggers bio and angles generation automatically
3. Runs ClientContentProcessor.process_and_embed_campaign_data()
   - This generates embeddings and triggers media kit generation automatically
4. Verifies all components were created successfully

Usage:
    python process_client_questionnaire.py <json_file_path> <campaign_id>

Example:
    python process_client_questionnaire.py jared_leuschen_questionnaire.json 27705741-ace3-40fd-a410-8e473de9c4b8
"""

import asyncio
import json
import logging
import uuid
import sys
from pathlib import Path

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, '/mnt/c/Users/ebube/Documents/PodcastGuestLaunch_BackEnd')

from podcast_outreach.database.connection import init_db_pool, close_db_pool
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.services.campaigns.questionnaire_processor import QuestionnaireProcessor
from podcast_outreach.services.campaigns.content_processor import ClientContentProcessor
from podcast_outreach.services.media_kits.generator import MediaKitService
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)

# Configuration - will be set from command line arguments
JSON_FILE_PATH = None
CAMPAIGN_ID = None


async def load_questionnaire_json(file_path: str):
    """Load and parse the questionnaire JSON file."""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        logger.info(f"Successfully loaded questionnaire data from {file_path}")
        return data
    except FileNotFoundError:
        logger.error(f"File not found: {file_path}")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in file {file_path}: {e}")
        return None
    except Exception as e:
        logger.error(f"Error loading file {file_path}: {e}")
        return None


async def verify_campaign_exists(campaign_id: uuid.UUID):
    """Verify the campaign exists and display its current state."""
    logger.info(f"\nVerifying campaign {campaign_id}...")

    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        logger.error(f"Campaign {campaign_id} not found!")
        return None

    logger.info(f"Found campaign: {campaign.get('campaign_name', 'Unknown')}")

    # Display current state
    logger.info("\nCurrent Campaign State:")
    logger.info(f"  - Questionnaire Responses: {'[Present]' if campaign.get('questionnaire_responses') else '[Empty]'}")
    logger.info(f"  - Campaign Bio: {'[Present]' if campaign.get('campaign_bio') else '[Empty]'}")
    logger.info(f"  - Campaign Angles: {'[Present]' if campaign.get('campaign_angles') else '[Empty]'}")
    logger.info(f"  - Mock Interview: {'[Present]' if campaign.get('mock_interview_transcript') else '[Empty]'}")
    logger.info(f"  - Keywords: {len(campaign.get('campaign_keywords', [])) if campaign.get('campaign_keywords') else 0} keywords")
    logger.info(f"  - Embedding: {'[Present]' if campaign.get('embedding') else '[Empty]'}")

    return campaign


async def process_questionnaire(campaign_id: uuid.UUID, questionnaire_data: dict):
    """Process questionnaire using the existing system flow."""
    try:
        logger.info(f"\n=== Processing Questionnaire Data ===")
        logger.info(f"Campaign ID: {campaign_id}")

        # Use the existing QuestionnaireProcessor that handles everything
        processor = QuestionnaireProcessor()

        # This method:
        # 1. Generates keywords using LLM
        # 2. Generates mock interview transcript
        # 3. Updates campaign with questionnaire_responses
        # 4. Triggers bio and angles generation automatically
        result = await processor.process_campaign_questionnaire_submission(
            campaign_id=campaign_id,
            questionnaire_data=questionnaire_data
        )

        if result.get('success'):
            logger.info("[SUCCESS] Successfully processed questionnaire")
            logger.info(f"  - Generated {result.get('keywords_count', 0)} keywords")
            logger.info(f"  - Status: {result.get('status', 'unknown')}")

            # Verify the data was saved
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if campaign and campaign.get('questionnaire_responses'):
                logger.info("[VERIFIED] Questionnaire responses verified in database")

                # Check if bio and angles were generated
                if campaign.get('campaign_bio'):
                    logger.info("[GENERATED] Bio was generated automatically")
                if campaign.get('campaign_angles'):
                    logger.info("[GENERATED] Angles were generated automatically")

            return True
        else:
            logger.error(f"Failed to process questionnaire: {result.get('error', 'Unknown error')}")
            return False

    except Exception as e:
        logger.error(f"Error processing questionnaire: {e}", exc_info=True)
        return False


async def generate_embeddings_and_media_kit(campaign_id: uuid.UUID):
    """Generate embeddings and media kit using existing system flow."""
    try:
        logger.info(f"\n=== Generating Embeddings and Media Kit ===")

        # Use the existing ClientContentProcessor
        content_processor = ClientContentProcessor()

        # This method:
        # 1. Aggregates all campaign text (bio, angles, questionnaire)
        # 2. Generates/refines keywords using LLM
        # 3. Creates embeddings
        # 4. Triggers media kit generation automatically
        success = await content_processor.process_and_embed_campaign_data(
            campaign_id=campaign_id,
            use_llm_keyword_refinement=True
        )

        if success:
            logger.info("[SUCCESS] Successfully processed campaign content")
            logger.info("  - Generated/refined keywords")
            logger.info("  - Created embeddings")
            logger.info("  - Media kit generation triggered")

            # Verify media kit was created
            media_kit_service = MediaKitService()
            media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)

            if media_kit:
                logger.info("[VERIFIED] Media kit verified in database")
                logger.info(f"  - Title: {media_kit.get('title', 'N/A')}")
                logger.info(f"  - Slug: {media_kit.get('slug', 'N/A')}")
                if media_kit.get('slug'):
                    logger.info(f"\n[MEDIA KIT URL] View media kit at: /media-kit/{media_kit['slug']}")
            else:
                logger.warning("Media kit not found after generation")

            return True
        else:
            logger.error("Failed to process campaign content and generate embeddings")
            return False

    except Exception as e:
        logger.error(f"Error generating embeddings and media kit: {e}", exc_info=True)
        return False


async def verify_all_components(campaign_id: uuid.UUID):
    """Verify all components were generated successfully."""
    try:
        logger.info(f"\n=== Verifying Results ===")

        # Get updated campaign data
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)

        if not campaign:
            logger.error(f"Campaign {campaign_id} not found!")
            return False

        # Check what was generated
        results = {
            "Questionnaire Responses": bool(campaign.get('questionnaire_responses')),
            "Campaign Bio": bool(campaign.get('campaign_bio')),
            "Campaign Angles": bool(campaign.get('campaign_angles')),
            "Campaign Keywords": bool(campaign.get('campaign_keywords')),
            "Embedding": campaign.get('embedding') is not None
        }

        # Check media kit
        media_kit_service = MediaKitService()
        media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)
        results["Media Kit"] = bool(media_kit)

        # Display results
        logger.info("\nGeneration Results:")
        all_success = True
        for component, success in results.items():
            status = "[OK]" if success else "[MISSING]"
            logger.info(f"  {status} {component}")
            if not success:
                all_success = False

        return all_success

    except Exception as e:
        logger.error(f"Error verifying results: {e}", exc_info=True)
        return False


async def main(json_file_path: str, campaign_id: uuid.UUID):
    """Main function to process the questionnaire and generate all components.

    Args:
        json_file_path: Path to the questionnaire JSON file
        campaign_id: UUID of the campaign to process
    """
    try:
        logger.info("="*60)
        logger.info("Dynamic Questionnaire Processing Script")
        logger.info("="*60)
        logger.info(f"JSON File: {json_file_path}")
        logger.info(f"Campaign ID: {campaign_id}")

        # Load the questionnaire JSON
        questionnaire_data = await load_questionnaire_json(json_file_path)
        if not questionnaire_data:
            logger.error(f"Failed to load questionnaire data from {json_file_path}")
            return False

        # Extract person name from questionnaire
        person_name = questionnaire_data.get('contactInfo', {}).get('fullName', 'Unknown')
        logger.info(f"Processing questionnaire for: {person_name}")

        # Initialize database connection
        logger.info("\nInitializing database connection...")
        await init_db_pool()

        # Use the provided campaign ID
        logger.info(f"Using campaign ID: {campaign_id}")

        # Verify campaign exists and show current state
        campaign = await verify_campaign_exists(campaign_id)
        if not campaign:
            logger.error("Campaign not found, exiting")
            return False

        # Step 1: Process questionnaire (updates DB, generates keywords, mock interview, bio, and angles)
        logger.info("\n" + "="*60)
        logger.info("STEP 1: Process Questionnaire Data")
        logger.info("="*60)
        if not await process_questionnaire(campaign_id, questionnaire_data):
            logger.error("Failed to process questionnaire")
            return False

        # Step 2: Generate embeddings and media kit
        logger.info("\n" + "="*60)
        logger.info("STEP 2: Generate Embeddings and Media Kit")
        logger.info("="*60)
        if not await generate_embeddings_and_media_kit(campaign_id):
            logger.warning("Media kit generation had issues")

        # Step 3: Verify all components
        logger.info("\n" + "="*60)
        logger.info("STEP 3: Final Verification")
        logger.info("="*60)
        all_success = await verify_all_components(campaign_id)

        if all_success:
            logger.info("\n[SUCCESS] All operations completed successfully!")
        else:
            logger.info("\n[WARNING] Some operations completed with warnings. Check the results above.")

        return all_success

    except KeyboardInterrupt:
        logger.info("\n\nProcess interrupted by user")
        return False
    except Exception as e:
        logger.error(f"Unexpected error in main: {e}", exc_info=True)
        return False
    finally:
        # Clean up database connection
        logger.info("\nClosing database connection...")
        await close_db_pool()


def print_usage():
    """Print usage instructions."""
    print("\nUsage: python process_client_questionnaire.py <json_file_path> <campaign_id>")
    print("\nArguments:")
    print("  json_file_path    Path to the questionnaire JSON file")
    print("  campaign_id       UUID of the campaign to process")
    print("\nExamples:")
    print("  python process_client_questionnaire.py questionnaire.json 8bc6cb64-5fdb-47f5-b48d-f08b1c23b0b7")
    print("  python process_client_questionnaire.py ./data/client_form.json abc123ef-4567-89ab-cdef-0123456789ab")
    print("  python process_client_questionnaire.py /absolute/path/to/questionnaire.json def456ab-7890-12cd-ef34-567890abcdef\n")


if __name__ == "__main__":
    # Parse command line arguments
    if len(sys.argv) != 3:
        print(f"\nError: Expected 2 arguments, got {len(sys.argv) - 1}")
        print_usage()
        sys.exit(1)

    # Parse JSON file path
    json_file_path = sys.argv[1]

    # Validate file exists
    if not Path(json_file_path).exists():
        print(f"\nError: File not found: {json_file_path}")
        print_usage()
        sys.exit(1)

    # Parse campaign ID
    try:
        campaign_id = uuid.UUID(sys.argv[2])
    except ValueError:
        print(f"\nError: Invalid UUID provided: {sys.argv[2]}")
        print("UUID must be in format: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")
        print_usage()
        sys.exit(1)

    print(f"\nProcessing questionnaire:")
    print(f"  File: {json_file_path}")
    print(f"  Campaign: {campaign_id}\n")

    # Run the async main function with the provided arguments
    success = asyncio.run(main(json_file_path, campaign_id))
    sys.exit(0 if success else 1)