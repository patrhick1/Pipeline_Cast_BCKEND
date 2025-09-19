#!/usr/bin/env python3
"""
Script to generate media kit, campaign keywords, and embeddings for a specific campaign.
This script can generate a media kit even without questionnaire responses,
using bio, angles, and social media links.
"""

import asyncio
import logging
import uuid
import sys
from typing import Optional

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, '/mnt/c/Users/ebube/Documents/PodcastGuestLaunch_BackEnd')

from podcast_outreach.database.connection import init_db_pool, get_db_pool, close_db_pool
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.services.campaigns.content_processor import ClientContentProcessor
from podcast_outreach.services.media_kits.generator import MediaKitService
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)

# Campaign ID to process
CAMPAIGN_ID = uuid.UUID("dbe2f2a9-bed7-4175-ad72-34f608bf7b4b")


async def verify_campaign_data(campaign_id: uuid.UUID):
    """Verify and display current campaign data."""
    logger.info(f"Verifying campaign data for ID: {campaign_id}")

    # Get campaign data
    campaign = await campaign_queries.get_campaign_by_id(campaign_id)
    if not campaign:
        logger.error(f"Campaign {campaign_id} not found!")
        return None, None

    logger.info(f"Campaign found: {campaign.get('campaign_name', 'Unnamed')}")

    # Get person data
    person_id = campaign.get('person_id')
    if not person_id:
        logger.error(f"No person_id found for campaign {campaign_id}")
        return campaign, None

    person = await people_queries.get_person_by_id_from_db(person_id)
    if not person:
        logger.error(f"Person {person_id} not found!")
        return campaign, None

    logger.info(f"Person found: {person.get('full_name', 'Unknown')}")

    # Display current data status
    logger.info("\n=== Current Campaign Data Status ===")
    logger.info(f"Person Bio: {'✓ Present' if person.get('bio') else '✗ Missing'}")
    logger.info(f"Campaign Bio: {'✓ Present' if campaign.get('campaign_bio') else '✗ Missing'}")
    logger.info(f"Campaign Angles: {'✓ Present' if campaign.get('campaign_angles') else '✗ Missing'}")
    logger.info(f"Mock Interview: {'✓ Present' if campaign.get('mock_interview_transcript') else '✗ Missing'}")
    logger.info(f"Questionnaire Responses: {'✓ Present' if campaign.get('questionnaire_responses') else '✗ Missing'}")
    logger.info(f"Current Keywords: {len(campaign.get('campaign_keywords', [])) if campaign.get('campaign_keywords') else 0} keywords")
    logger.info(f"Embedding: {'✓ Present' if campaign.get('embedding') else '✗ Missing'}")

    # Display social media links
    logger.info("\n=== Social Media Links ===")
    logger.info(f"LinkedIn: {'✓ ' + person.get('linkedin_profile_url') if person.get('linkedin_profile_url') else '✗ Missing'}")
    logger.info(f"Twitter: {'✓ ' + person.get('twitter_profile_url') if person.get('twitter_profile_url') else '✗ Missing'}")
    logger.info(f"Instagram: {'✓ ' + person.get('instagram_profile_url') if person.get('instagram_profile_url') else '✗ Missing'}")
    logger.info(f"TikTok: {'✓ ' + person.get('tiktok_profile_url') if person.get('tiktok_profile_url') else '✗ Missing'}")

    return campaign, person


async def generate_media_kit_and_keywords(campaign_id: uuid.UUID):
    """
    Generate media kit, campaign keywords, and embeddings for a campaign.
    Works with or without questionnaire data.
    """
    try:
        logger.info(f"\n{'='*60}")
        logger.info(f"Starting media kit generation for campaign: {campaign_id}")
        logger.info(f"{'='*60}\n")

        # Verify campaign exists and has necessary data
        campaign, person = await verify_campaign_data(campaign_id)
        if not campaign or not person:
            logger.error("Cannot proceed without valid campaign and person data")
            return False

        # Check if we have minimum required data
        has_bio = bool(person.get('bio') or campaign.get('campaign_bio'))
        has_angles = bool(campaign.get('campaign_angles'))
        has_questionnaire = bool(campaign.get('questionnaire_responses'))

        if not has_bio and not has_angles and not has_questionnaire:
            logger.warning("\n⚠️  WARNING: No bio, angles, or questionnaire data found!")
            logger.warning("The media kit will be very basic. Consider adding:")
            logger.warning("  - Person bio (people.bio)")
            logger.warning("  - Campaign bio (campaigns.campaign_bio)")
            logger.warning("  - Campaign angles (campaigns.campaign_angles)")
            logger.warning("  - Questionnaire responses")

            proceed = input("\nDo you want to proceed anyway? (y/n): ")
            if proceed.lower() != 'y':
                logger.info("Aborted by user")
                return False

        logger.info("\n=== Step 1: Processing campaign content and generating embeddings ===")

        # Initialize content processor
        content_processor = ClientContentProcessor()

        # Process and embed campaign data
        # This will:
        # 1. Aggregate all available text (bio, angles, questionnaire, etc.)
        # 2. Generate/refine campaign_keywords using LLM
        # 3. Generate embedding for the aggregated text
        # 4. Update the campaign with keywords and embedding
        # 5. Trigger media kit generation automatically

        success = await content_processor.process_and_embed_campaign_data(
            campaign_id=campaign_id,
            use_llm_keyword_refinement=True  # Use LLM to refine keywords
        )

        if not success:
            logger.error("Failed to process campaign content and generate embeddings")
            return False

        logger.info("✓ Successfully processed campaign content")
        logger.info("✓ Generated/refined campaign keywords")
        logger.info("✓ Generated embeddings")
        logger.info("✓ Media kit generation triggered automatically")

        # Fetch updated campaign to show results
        logger.info("\n=== Step 2: Verifying results ===")

        updated_campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if updated_campaign:
            keywords = updated_campaign.get('campaign_keywords', [])
            logger.info(f"\n✓ Generated {len(keywords)} campaign keywords:")
            if keywords:
                # Display first 10 keywords as sample
                sample_keywords = keywords[:10]
                for kw in sample_keywords:
                    logger.info(f"  - {kw}")
                if len(keywords) > 10:
                    logger.info(f"  ... and {len(keywords) - 10} more keywords")

            # Check if embedding exists (it's a numpy array, so we check if it's not None)
            has_embedding = updated_campaign.get('embedding') is not None
            logger.info(f"\n✓ Embedding: {'Generated successfully' if has_embedding else 'Failed to generate'}")

        # Check if media kit was created
        logger.info("\n=== Step 3: Checking media kit generation ===")

        media_kit_service = MediaKitService()
        media_kit = await media_kit_service.get_media_kit_by_campaign_id(campaign_id)

        if media_kit:
            logger.info("✓ Media kit generated successfully!")
            logger.info(f"  - Title: {media_kit.get('title', 'N/A')}")
            logger.info(f"  - Slug: {media_kit.get('slug', 'N/A')}")
            logger.info(f"  - Tagline: {media_kit.get('tagline', 'N/A')}")
            logger.info(f"  - Has full bio: {'Yes' if media_kit.get('full_bio_content') else 'No'}")
            logger.info(f"  - Has short bio: {'Yes' if media_kit.get('short_bio_content') else 'No'}")
            logger.info(f"  - Talking points: {len(media_kit.get('talking_points', [])) if media_kit.get('talking_points') else 0}")
            logger.info(f"  - Sample questions: {len(media_kit.get('sample_questions', [])) if media_kit.get('sample_questions') else 0}")
            logger.info(f"  - Social stats fetched: {'Yes' if media_kit.get('social_media_stats') else 'No'}")

            if media_kit.get('slug'):
                logger.info(f"\n📄 View media kit at: /media-kit/{media_kit['slug']}")
        else:
            logger.warning("Media kit was not found. It may have failed to generate.")
            logger.info("\nTrying to manually trigger media kit generation...")

            # Manually trigger media kit generation
            media_kit_result = await media_kit_service.create_or_update_media_kit(campaign_id)
            if media_kit_result:
                logger.info("✓ Media kit generated successfully on manual trigger!")
                logger.info(f"  - Title: {media_kit_result.get('title', 'N/A')}")
                logger.info(f"  - Slug: {media_kit_result.get('slug', 'N/A')}")
            else:
                logger.error("Failed to generate media kit even with manual trigger")

        logger.info(f"\n{'='*60}")
        logger.info("Process completed successfully!")
        logger.info(f"{'='*60}\n")

        return True

    except Exception as e:
        logger.error(f"Error during media kit generation: {e}", exc_info=True)
        return False


async def main():
    """Main function to run the script."""
    try:
        # Initialize database connection pool
        logger.info("Initializing database connection pool...")
        await init_db_pool()

        # Generate media kit and keywords
        success = await generate_media_kit_and_keywords(CAMPAIGN_ID)

        if success:
            logger.info("\n✅ All operations completed successfully!")
        else:
            logger.error("\n❌ Some operations failed. Check the logs above for details.")

    except KeyboardInterrupt:
        logger.info("\n\nProcess interrupted by user")
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
    finally:
        # Clean up database connection
        logger.info("Closing database connection pool...")
        await close_db_pool()

        # Exit with appropriate code
        if 'success' in locals() and not success:
            sys.exit(1)
        elif 'e' in locals():
            sys.exit(1)
        else:
            sys.exit(0)


if __name__ == "__main__":
    # Run the async main function
    asyncio.run(main())