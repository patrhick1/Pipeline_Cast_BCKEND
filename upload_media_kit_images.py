#!/usr/bin/env python3
"""
Script to upload images (headshot and logo) for a campaign's media kit.

This script supports three methods:
1. API method: Uses HTTP endpoints (requires running API server)
2. Direct S3: Uses AWS SDK directly to upload to S3
3. Database only: Stores URLs directly (for testing)

Usage:
    python upload_media_kit_images.py --campaign-id <UUID> --headshot <path> --logo <path>
    python upload_media_kit_images.py --campaign-id <UUID> --headshot <path> --method direct-s3
"""

import asyncio
import aiohttp
import argparse
import json
import logging
import mimetypes
import os
import sys
import uuid
import boto3
from pathlib import Path
from typing import Optional, Dict, Any, Literal
from botocore.exceptions import ClientError
from botocore.config import Config

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, '/mnt/c/Users/ebube/Documents/PodcastGuestLaunch_BackEnd')

from podcast_outreach.database.connection import init_db_pool, close_db_pool
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media_kits as media_kit_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.services.storage_service import StorageService
from podcast_outreach.services.media_kits.generator import MediaKitService
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)

# Configuration
API_BASE_URL = os.getenv('API_BASE_URL', 'http://localhost:8000')
# If authentication is needed, you might need to add session cookies or auth headers
AUTH_HEADERS = {}

# AWS Configuration (loaded from environment)
AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')
AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-2')
AWS_S3_BUCKET_NAME = os.getenv('AWS_S3_BUCKET_NAME')


class MediaKitImageUploader:
    """Handles uploading images for media kit"""

    def __init__(self, api_base_url: str = API_BASE_URL):
        self.api_base_url = api_base_url
        self.session = None

    async def __aenter__(self):
        """Create aiohttp session"""
        self.session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Close aiohttp session"""
        if self.session:
            await self.session.close()

    async def generate_upload_url(
        self,
        file_name: str,
        upload_context: Literal["media_kit_headshot", "media_kit_logo"]
    ) -> Dict[str, str]:
        """
        Step 1: Generate pre-signed S3 upload URL from backend.

        Args:
            file_name: Name of the file to upload
            upload_context: Type of upload (media_kit_headshot or media_kit_logo)

        Returns:
            Dict containing uploadUrl, objectKey, and finalUrl
        """
        endpoint = f"{self.api_base_url}/storage/generate-upload-url"

        payload = {
            "fileName": file_name,
            "uploadContext": upload_context
        }

        logger.info(f"Requesting upload URL for {file_name} (context: {upload_context})")

        async with self.session.post(
            endpoint,
            json=payload,
            headers=AUTH_HEADERS
        ) as response:
            if response.status == 200:
                data = await response.json()
                logger.info(f"Received upload URL: {data.get('objectKey')}")
                return data
            else:
                error_text = await response.text()
                raise Exception(f"Failed to generate upload URL: {response.status} - {error_text}")

    async def upload_to_s3(self, upload_url: str, file_path: str) -> bool:
        """
        Step 2: Upload file directly to S3 using pre-signed URL.

        Args:
            upload_url: Pre-signed S3 URL from Step 1
            file_path: Local path to the file to upload

        Returns:
            True if upload successful
        """
        # Determine content type
        content_type, _ = mimetypes.guess_type(file_path)
        if not content_type:
            content_type = 'application/octet-stream'

        logger.info(f"Uploading {file_path} to S3 (content-type: {content_type})")

        # Read file
        with open(file_path, 'rb') as f:
            file_data = f.read()

        # Upload to S3
        headers = {
            'Content-Type': content_type
        }

        async with self.session.put(
            upload_url,
            data=file_data,
            headers=headers
        ) as response:
            if response.status in [200, 204]:
                logger.info("Successfully uploaded to S3")
                return True
            else:
                error_text = await response.text()
                raise Exception(f"Failed to upload to S3: {response.status} - {error_text}")

    async def notify_upload_complete(
        self,
        object_key: str,
        upload_context: str,
        campaign_id: uuid.UUID
    ) -> str:
        """
        Step 3: Notify backend that upload is complete.

        Args:
            object_key: S3 object key from Step 1
            upload_context: Type of upload
            campaign_id: Campaign UUID

        Returns:
            Final URL to access the image
        """
        endpoint = f"{self.api_base_url}/storage/upload-complete"

        payload = {
            "objectKey": object_key,
            "uploadContext": upload_context,
            "campaignId": str(campaign_id)
        }

        logger.info(f"Notifying backend of upload completion for {object_key}")

        async with self.session.post(
            endpoint,
            json=payload,
            headers=AUTH_HEADERS
        ) as response:
            if response.status == 200:
                data = await response.json()
                file_url = data.get('fileUrl')
                logger.info(f"Upload complete, file URL: {file_url}")
                return file_url
            else:
                error_text = await response.text()
                raise Exception(f"Failed to notify upload completion: {response.status} - {error_text}")

    async def save_image_to_media_kit(
        self,
        campaign_id: uuid.UUID,
        image_url: str,
        image_type: Literal["headshot", "logo"]
    ) -> bool:
        """
        Step 4: Save image URL to media kit.

        Args:
            campaign_id: Campaign UUID
            image_url: URL of the uploaded image
            image_type: Type of image (headshot or logo)

        Returns:
            True if saved successfully
        """
        endpoint = f"{self.api_base_url}/campaigns/{campaign_id}/media-kit/images"

        payload = {
            "image_url": image_url,
            "image_type": image_type  # Note: without "media_kit_" prefix
        }

        logger.info(f"Saving {image_type} URL to media kit for campaign {campaign_id}")

        async with self.session.post(
            endpoint,
            json=payload,
            headers=AUTH_HEADERS
        ) as response:
            if response.status in [200, 201]:
                logger.info(f"Successfully saved {image_type} URL to media kit")
                return True
            else:
                error_text = await response.text()
                raise Exception(f"Failed to save image URL: {response.status} - {error_text}")

    async def upload_media_kit_image(
        self,
        campaign_id: uuid.UUID,
        file_path: str,
        image_type: Literal["headshot", "logo"]
    ) -> str:
        """
        Complete upload flow for a media kit image.

        Args:
            campaign_id: Campaign UUID
            file_path: Local path to image file
            image_type: Type of image (headshot or logo)

        Returns:
            Final URL of the uploaded image
        """
        # Validate file exists
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        # Get file name
        file_name = os.path.basename(file_path)
        upload_context = f"media_kit_{image_type}"

        logger.info(f"\n{'='*60}")
        logger.info(f"Uploading {image_type} for campaign {campaign_id}")
        logger.info(f"File: {file_path}")
        logger.info(f"{'='*60}\n")

        try:
            # Step 1: Generate upload URL
            logger.info("Step 1: Generating upload URL...")
            upload_data = await self.generate_upload_url(file_name, upload_context)
            upload_url = upload_data['uploadUrl']
            object_key = upload_data['objectKey']
            final_url = upload_data.get('finalUrl', '')

            # Step 2: Upload to S3
            logger.info("Step 2: Uploading to S3...")
            await self.upload_to_s3(upload_url, file_path)

            # Step 3: Notify backend
            logger.info("Step 3: Notifying backend...")
            file_url = await self.notify_upload_complete(
                object_key,
                upload_context,
                campaign_id
            )

            # Step 4: Save to media kit
            logger.info("Step 4: Saving to media kit...")
            await self.save_image_to_media_kit(
                campaign_id,
                file_url or final_url,
                image_type
            )

            logger.info(f"\n✓ Successfully uploaded {image_type}")
            logger.info(f"  URL: {file_url or final_url}")

            return file_url or final_url

        except Exception as e:
            logger.error(f"Failed to upload {image_type}: {e}")
            raise


async def upload_direct_to_s3(
    campaign_id: uuid.UUID,
    file_path: str,
    image_type: Literal["headshot", "logo"]
) -> Optional[str]:
    """
    Upload image directly to S3 using boto3 and update database.
    This bypasses the API and uses the same logic as the StorageService.
    """
    try:
        logger.info(f"\n={'='*60}")
        logger.info(f"Direct S3 Upload for {image_type}")
        logger.info(f"={'='*60}")

        # Validate file exists
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        # Initialize database
        await init_db_pool()

        # Get campaign and person info
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign:
            logger.error(f"Campaign {campaign_id} not found!")
            return None

        person_id = campaign.get('person_id')
        if not person_id:
            logger.error("Campaign has no associated person_id")
            return None

        logger.info(f"Campaign: {campaign.get('campaign_name', 'Unknown')}")

        # Create S3 client
        if not all([AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_S3_BUCKET_NAME]):
            logger.error("AWS credentials not configured. Please set AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_S3_BUCKET_NAME environment variables.")
            return None

        s3_config = Config(signature_version='s3v4')
        s3_client = boto3.client(
            's3',
            aws_access_key_id=AWS_ACCESS_KEY_ID,
            aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
            region_name=AWS_REGION,
            config=s3_config
        )

        # Generate unique S3 key
        file_extension = os.path.splitext(file_path)[1]
        unique_id = uuid.uuid4()
        upload_context = f"media_kit_{image_type}"
        object_key = f"uploads/{upload_context}/user_{person_id}/{unique_id}{file_extension}"

        logger.info(f"Uploading to S3 key: {object_key}")

        # Determine content type
        content_type, _ = mimetypes.guess_type(file_path)
        if not content_type:
            content_type = 'application/octet-stream'

        # Upload file to S3
        with open(file_path, 'rb') as file_data:
            try:
                s3_client.put_object(
                    Bucket=AWS_S3_BUCKET_NAME,
                    Key=object_key,
                    Body=file_data,
                    ContentType=content_type,
                    # Make the object publicly readable (adjust based on your bucket policy)
                    ACL='public-read'  # Remove this if your bucket doesn't allow public access
                )
                logger.info("✓ Successfully uploaded to S3")
            except ClientError as e:
                error_code = e.response['Error']['Code']
                if error_code == 'AccessControlListNotSupported' or (error_code == 'AccessDenied' and 'ACL' in str(e)):
                    # Retry without ACL if bucket doesn't allow public-read
                    logger.warning("Bucket doesn't allow ACLs, retrying without public-read ACL")
                    file_data.seek(0)  # Reset file pointer
                    s3_client.put_object(
                        Bucket=AWS_S3_BUCKET_NAME,
                        Key=object_key,
                        Body=file_data,
                        ContentType=content_type
                    )
                    logger.info("✓ Successfully uploaded to S3 (private)")
                else:
                    raise

        # Construct the S3 URL
        file_url = f"https://{AWS_S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{object_key}"
        logger.info(f"File URL: {file_url}")

        # Update media kit in database
        media_kit = await media_kit_queries.get_media_kit_by_campaign_id_from_db(campaign_id)

        if not media_kit:
            logger.info("Creating new media kit...")
            # Create media kit first
            media_kit_service = MediaKitService()
            media_kit = await media_kit_service.create_or_update_media_kit(campaign_id)
            if not media_kit:
                logger.error("Failed to create media kit")
                return None

        # Update media kit with image URL
        # The columns are direct TEXT fields, not JSON
        update_data = {}
        if image_type == 'headshot':
            update_data['headshot_image_url'] = file_url
        elif image_type == 'logo':
            update_data['logo_image_url'] = file_url

        success = await media_kit_queries.update_media_kit_in_db(
            media_kit['media_kit_id'],
            update_data
        )

        if success:
            logger.info(f"✓ Successfully updated media kit with {image_type} URL")

            # Verify the update
            updated_kit = await media_kit_queries.get_media_kit_by_campaign_id_from_db(campaign_id)
            if updated_kit:
                if image_type == 'headshot':
                    stored_url = updated_kit.get('headshot_image_url')
                else:
                    stored_url = updated_kit.get('logo_image_url')

                if stored_url == file_url:
                    logger.info(f"✓ Verified {image_type} URL in database")
                    return file_url
        else:
            logger.error(f"Failed to update media kit with {image_type} URL")

        return file_url

    except Exception as e:
        logger.error(f"Error in direct S3 upload: {e}", exc_info=True)
        return None
    finally:
        await close_db_pool()


async def upload_with_database(
    campaign_id: uuid.UUID,
    headshot_path: Optional[str] = None,
    logo_path: Optional[str] = None
):
    """
    Upload images using direct database access (alternative method).

    This method bypasses the API and directly updates the database.
    Use this if the API endpoints are not available.
    """
    try:
        logger.info("\n" + "="*60)
        logger.info("Direct Database Upload Method")
        logger.info("="*60)

        # Initialize database
        await init_db_pool()

        # Verify campaign exists
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign:
            logger.error(f"Campaign {campaign_id} not found!")
            return False

        logger.info(f"Found campaign: {campaign.get('campaign_name', 'Unknown')}")

        # Get or create media kit
        media_kit = await media_kit_queries.get_media_kit_by_campaign_id(campaign_id)

        if not media_kit:
            logger.warning("Media kit not found. Creating one...")
            # You might need to trigger media kit generation first
            from podcast_outreach.services.media_kits.generator import MediaKitService
            media_kit_service = MediaKitService()
            media_kit = await media_kit_service.create_or_update_media_kit(campaign_id)

            if not media_kit:
                logger.error("Failed to create media kit")
                return False

        logger.info(f"Media kit found/created: {media_kit.get('slug', 'N/A')}")

        # Prepare image URLs update
        image_urls = media_kit.get('image_urls', {}) or {}
        updates_made = False

        if headshot_path:
            # In a real scenario, you'd upload to S3 first
            # For now, we'll just store the local path or a placeholder URL
            image_urls['headshot_url'] = f"file://{os.path.abspath(headshot_path)}"
            logger.info(f"Set headshot URL: {image_urls['headshot_url']}")
            updates_made = True

        if logo_path:
            image_urls['logo_url'] = f"file://{os.path.abspath(logo_path)}"
            logger.info(f"Set logo URL: {image_urls['logo_url']}")
            updates_made = True

        if updates_made:
            # Update media kit with image URLs
            update_data = {
                'image_urls': image_urls
            }

            success = await media_kit_queries.update_media_kit(
                media_kit['media_kit_id'],
                update_data
            )

            if success:
                logger.info("✓ Successfully updated media kit with image URLs")

                # Verify the update
                updated_kit = await media_kit_queries.get_media_kit_by_campaign_id(campaign_id)
                if updated_kit and updated_kit.get('image_urls'):
                    logger.info("\nVerified image URLs in database:")
                    for key, value in updated_kit['image_urls'].items():
                        if value:
                            logger.info(f"  - {key}: {value}")
            else:
                logger.error("Failed to update media kit")
                return False
        else:
            logger.warning("No images provided to upload")

        return True

    except Exception as e:
        logger.error(f"Error in direct database upload: {e}", exc_info=True)
        return False
    finally:
        await close_db_pool()


async def main():
    """Main function to handle command line arguments and run uploads."""
    parser = argparse.ArgumentParser(
        description='Upload images for a campaign media kit'
    )
    parser.add_argument(
        '--campaign-id',
        type=str,
        required=True,
        help='Campaign UUID'
    )
    parser.add_argument(
        '--headshot',
        type=str,
        help='Path to headshot image file'
    )
    parser.add_argument(
        '--logo',
        type=str,
        help='Path to logo image file'
    )
    parser.add_argument(
        '--method',
        type=str,
        choices=['api', 'direct-s3', 'database'],
        default='direct-s3',
        help='Upload method: api (via HTTP endpoints), direct-s3 (direct S3 upload), or database (local file URLs only)'
    )
    parser.add_argument(
        '--api-url',
        type=str,
        default=API_BASE_URL,
        help=f'API base URL (default: {API_BASE_URL})'
    )

    args = parser.parse_args()

    # Parse campaign ID
    try:
        campaign_id = uuid.UUID(args.campaign_id)
    except ValueError:
        logger.error(f"Invalid campaign ID format: {args.campaign_id}")
        return 1

    # Validate at least one image is provided
    if not args.headshot and not args.logo:
        logger.error("Please provide at least one image (--headshot or --logo)")
        return 1

    # Validate files exist
    if args.headshot and not os.path.exists(args.headshot):
        logger.error(f"Headshot file not found: {args.headshot}")
        return 1

    if args.logo and not os.path.exists(args.logo):
        logger.error(f"Logo file not found: {args.logo}")
        return 1

    logger.info("="*60)
    logger.info("Media Kit Image Upload Script")
    logger.info("="*60)
    logger.info(f"Campaign ID: {campaign_id}")
    logger.info(f"Method: {args.method}")

    if args.headshot:
        logger.info(f"Headshot: {args.headshot}")
    if args.logo:
        logger.info(f"Logo: {args.logo}")

    try:
        if args.method == 'api':
            # Use API upload method
            logger.info("\nNote: API method requires the backend server to be running on port 8000")
            async with MediaKitImageUploader(args.api_url) as uploader:
                if args.headshot:
                    headshot_url = await uploader.upload_media_kit_image(
                        campaign_id,
                        args.headshot,
                        'headshot'
                    )

                if args.logo:
                    logo_url = await uploader.upload_media_kit_image(
                        campaign_id,
                        args.logo,
                        'logo'
                    )

            logger.info("\n✅ All uploads completed successfully!")

        elif args.method == 'direct-s3':
            # Use direct S3 upload method
            logger.info("\nUsing direct S3 upload (no API server required)")

            if args.headshot:
                headshot_url = await upload_direct_to_s3(
                    campaign_id,
                    args.headshot,
                    'headshot'
                )
                if headshot_url:
                    logger.info(f"\n✅ Headshot uploaded: {headshot_url}")
                else:
                    logger.error("\n❌ Headshot upload failed")
                    return 1

            if args.logo:
                logo_url = await upload_direct_to_s3(
                    campaign_id,
                    args.logo,
                    'logo'
                )
                if logo_url:
                    logger.info(f"\n✅ Logo uploaded: {logo_url}")
                else:
                    logger.error("\n❌ Logo upload failed")
                    return 1

        else:
            # Use direct database method (local files only)
            logger.info("\nUsing database-only method (stores local file paths, no S3 upload)")
            success = await upload_with_database(
                campaign_id,
                args.headshot,
                args.logo
            )

            if success:
                logger.info("\n✅ Database update completed successfully!")
            else:
                logger.error("\n❌ Database update failed")
                return 1

        return 0

    except Exception as e:
        logger.error(f"Upload failed: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    # Example usage:
    # Direct S3 upload (recommended - no API server needed):
    # python upload_media_kit_images.py --campaign-id 8bc6cb64-5fdb-47f5-b48d-f08b1c23b0b7 --headshot Anna.jpg --method direct-s3
    #
    # API method (requires running backend server):
    # python upload_media_kit_images.py --campaign-id 8bc6cb64-5fdb-47f5-b48d-f08b1c23b0b7 --headshot photo.jpg --method api
    #
    # Database only (for testing - no S3 upload):
    # python upload_media_kit_images.py --campaign-id 8bc6cb64-5fdb-47f5-b48d-f08b1c23b0b7 --headshot photo.jpg --method database

    sys.exit(asyncio.run(main()))