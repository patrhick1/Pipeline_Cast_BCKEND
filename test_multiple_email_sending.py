#!/usr/bin/env python3
"""
Test script to verify multiple email sending functionality.
Tests the updated sender_v2.py with comma-separated emails.
"""

import asyncio
import os
import logging
from typing import Dict, Any
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables
load_dotenv()

# Set up database connection environment variables
os.environ['PGUSER'] = os.getenv('PGUSER')
os.environ['PGPASSWORD'] = os.getenv('PGPASSWORD')
os.environ['PGHOST'] = os.getenv('PGHOST')
os.environ['PGPORT'] = os.getenv('PGPORT')
os.environ['PGDATABASE'] = os.getenv('PGDATABASE')

from podcast_outreach.database.connection import get_db_pool, close_db_pool
from podcast_outreach.services.pitches.sender_v2 import PitchSenderServiceV2

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def create_test_pitch_with_multiple_emails():
    """Create a test pitch record with multiple emails for testing."""
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            # Find a media record with multiple emails
            query = """
            SELECT 
                m.media_id,
                m.name,
                m.contact_email,
                c.campaign_id,
                c.campaign_name,
                c.nylas_grant_id,
                c.instantly_campaign_id
            FROM media m
            JOIN campaigns c ON c.person_id IS NOT NULL
            WHERE m.contact_email LIKE '%,%'
            AND (c.nylas_grant_id IS NOT NULL OR c.instantly_campaign_id IS NOT NULL)
            LIMIT 1;
            """
            
            test_data = await conn.fetchrow(query)
            
            if not test_data:
                print("No suitable test data found (media with multiple emails and campaign with email config)")
                return None
            
            print("\n" + "="*80)
            print("TEST DATA FOUND")
            print("="*80)
            print(f"Media: {test_data['name']}")
            print(f"Media ID: {test_data['media_id']}")
            print(f"Emails: {test_data['contact_email']}")
            print(f"Campaign: {test_data['campaign_name']}")
            print(f"Campaign ID: {test_data['campaign_id']}")
            print(f"Nylas Grant: {test_data['nylas_grant_id'] or 'Not configured'}")
            print(f"Instantly Campaign: {test_data['instantly_campaign_id'] or 'Not configured'}")
            
            # Parse emails
            emails = [e.strip() for e in test_data['contact_email'].split(',')]
            print(f"\nParsed emails ({len(emails)} total):")
            for i, email in enumerate(emails, 1):
                print(f"  {i}. {email}")
            
            # Create a test pitch generation
            pitch_gen_query = """
            INSERT INTO pitch_generations (
                campaign_id,
                media_id,
                match_id,
                pitch_type,
                sequence_number,
                draft_text,
                final_text,
                ai_model_used,
                generation_status,
                send_ready_bool,
                created_at
            ) VALUES (
                $1, $2, NULL, 'initial', 1,
                'This is a test pitch to verify multiple email sending.',
                'This is a test pitch to verify multiple email sending.',
                'test',
                'completed',
                true,
                NOW()
            )
            RETURNING pitch_gen_id;
            """
            
            pitch_gen = await conn.fetchrow(
                pitch_gen_query,
                test_data['campaign_id'],
                test_data['media_id']
            )
            
            # Create a test pitch record
            pitch_query = """
            INSERT INTO pitches (
                campaign_id,
                media_id,
                pitch_gen_id,
                subject_line,
                body_snippet,
                pitch_state,
                recipient_email,
                created_at
            ) VALUES (
                $1, $2, $3,
                'Test: Multiple Email Sending',
                'This is a test pitch...',
                'ready_to_send',
                $4,
                NOW()
            )
            RETURNING pitch_id;
            """
            
            pitch = await conn.fetchrow(
                pitch_query,
                test_data['campaign_id'],
                test_data['media_id'],
                pitch_gen['pitch_gen_id'],
                test_data['contact_email']  # Store all emails
            )
            
            print(f"\nCreated test pitch generation ID: {pitch_gen['pitch_gen_id']}")
            print(f"Created test pitch ID: {pitch['pitch_id']}")
            
            return {
                'pitch_gen_id': pitch_gen['pitch_gen_id'],
                'pitch_id': pitch['pitch_id'],
                'emails': emails,
                'has_nylas': bool(test_data['nylas_grant_id']),
                'has_instantly': bool(test_data['instantly_campaign_id'])
            }
            
    except Exception as e:
        logger.error(f"Error creating test pitch: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return None
    finally:
        await close_db_pool()


async def test_send_multiple_emails(test_data: Dict[str, Any]):
    """Test sending to multiple emails."""
    print("\n" + "="*80)
    print("TESTING MULTIPLE EMAIL SEND")
    print("="*80)
    
    sender_service = PitchSenderServiceV2()
    
    try:
        # Test the send
        result = await sender_service.send_pitch(test_data['pitch_gen_id'])
        
        print("\n" + "="*80)
        print("SEND RESULTS")
        print("="*80)
        print(f"Success: {result.get('success')}")
        print(f"Provider: {result.get('provider')}")
        print(f"Message: {result.get('message')}")
        
        if result.get('sent_to'):
            print(f"\nSuccessfully sent to {len(result['sent_to'])} email(s):")
            for email in result['sent_to']:
                print(f"  - {email}")
        
        if result.get('failed'):
            print(f"\nFailed to send to {len(result['failed'])} email(s):")
            for fail in result['failed']:
                print(f"  - {fail['email']}: {fail['error']}")
        
        # Check the pitch record to verify it was updated
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            verify_query = """
            SELECT 
                pitch_id,
                pitch_state,
                recipient_email,
                send_ts,
                nylas_message_id,
                instantly_lead_id
            FROM pitches
            WHERE pitch_id = $1;
            """
            
            updated_pitch = await conn.fetchrow(verify_query, test_data['pitch_id'])
            
            if updated_pitch:
                print("\n" + "="*80)
                print("UPDATED PITCH RECORD")
                print("="*80)
                print(f"Pitch State: {updated_pitch['pitch_state']}")
                print(f"Recipient Emails: {updated_pitch['recipient_email']}")
                print(f"Send Timestamp: {updated_pitch['send_ts']}")
                print(f"Nylas Message ID: {updated_pitch['nylas_message_id']}")
                print(f"Instantly Lead ID: {updated_pitch['instantly_lead_id']}")
        
        await close_db_pool()
        
        return result.get('success', False)
        
    except Exception as e:
        logger.error(f"Error testing send: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return False


async def cleanup_test_data(test_data: Dict[str, Any]):
    """Clean up test data after testing."""
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            # Delete test pitch
            await conn.execute(
                "DELETE FROM pitches WHERE pitch_id = $1",
                test_data['pitch_id']
            )
            
            # Delete test pitch generation
            await conn.execute(
                "DELETE FROM pitch_generations WHERE pitch_gen_id = $1",
                test_data['pitch_gen_id']
            )
            
            print("\nTest data cleaned up successfully")
            
    except Exception as e:
        logger.error(f"Error cleaning up test data: {e}")
    finally:
        await close_db_pool()


async def main():
    """Main test function."""
    print("\n" + "="*80)
    print("MULTIPLE EMAIL SENDING TEST")
    print("="*80)
    print("\nThis test will:")
    print("1. Find a media record with multiple emails")
    print("2. Create a test pitch for that media")
    print("3. Send the pitch to ALL emails")
    print("4. Verify the results")
    print("5. Clean up test data")
    
    # Create test data
    test_data = await create_test_pitch_with_multiple_emails()
    
    if not test_data:
        print("\nCannot proceed without test data")
        return
    
    # Ask for confirmation
    print("\n" + "="*80)
    print("WARNING: This will send real emails!")
    print("="*80)
    response = input("\nDo you want to proceed with sending test emails? (yes/no): ")
    
    if response.lower() != 'yes':
        print("Test cancelled")
        await cleanup_test_data(test_data)
        return
    
    # Run the test
    success = await test_send_multiple_emails(test_data)
    
    # Cleanup
    await cleanup_test_data(test_data)
    
    print("\n" + "="*80)
    print("TEST COMPLETE")
    print("="*80)
    print(f"Result: {'SUCCESS' if success else 'FAILED'}")


if __name__ == "__main__":
    asyncio.run(main())