#!/usr/bin/env python3
"""
Script to check for media records with multiple emails in contact_email field
and analyze how pitch sending handles this.
"""

import asyncio
import os
import logging
from typing import List, Dict, Any
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Set up database connection environment variables
os.environ['PGUSER'] = os.getenv('PGUSER')
os.environ['PGPASSWORD'] = os.getenv('PGPASSWORD')
os.environ['PGHOST'] = os.getenv('PGHOST')
os.environ['PGPORT'] = os.getenv('PGPORT')
os.environ['PGDATABASE'] = os.getenv('PGDATABASE')

from podcast_outreach.database.connection import get_db_pool, close_db_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def check_multiple_emails():
    """Check for media records with multiple emails (comma-separated)."""
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            # First, get a sample of all contact emails
            query = """
            SELECT 
                media_id,
                name,
                contact_email,
                LENGTH(contact_email) - LENGTH(REPLACE(contact_email, ',', '')) as comma_count
            FROM media
            WHERE contact_email IS NOT NULL 
                AND contact_email != ''
            ORDER BY comma_count DESC
            LIMIT 50;
            """
            
            records = await conn.fetch(query)
            
            print("\n" + "="*80)
            print("MEDIA RECORDS WITH CONTACT EMAILS")
            print("="*80)
            
            single_email_count = 0
            multiple_email_count = 0
            multiple_email_examples = []
            
            for record in records:
                comma_count = record['comma_count']
                if comma_count > 0:
                    multiple_email_count += 1
                    multiple_email_examples.append(record)
                    print(f"\n>> MULTIPLE EMAILS FOUND:")
                    print(f"   Media ID: {record['media_id']}")
                    print(f"   Name: {record['name']}")
                    print(f"   Emails: {record['contact_email']}")
                    print(f"   Number of commas: {comma_count}")
                    
                    # Parse the emails
                    emails = [email.strip() for email in record['contact_email'].split(',')]
                    print(f"   Parsed emails ({len(emails)} total):")
                    for i, email in enumerate(emails, 1):
                        print(f"      {i}. {email}")
                else:
                    single_email_count += 1
            
            # Get total statistics
            total_query = """
            SELECT 
                COUNT(*) as total,
                COUNT(CASE WHEN contact_email LIKE '%,%' THEN 1 END) as with_multiple,
                COUNT(CASE WHEN contact_email NOT LIKE '%,%' AND contact_email IS NOT NULL THEN 1 END) as with_single
            FROM media
            WHERE contact_email IS NOT NULL AND contact_email != '';
            """
            
            stats = await conn.fetchrow(total_query)
            
            print("\n" + "="*80)
            print("STATISTICS")
            print("="*80)
            print(f"Total media with emails: {stats['total']}")
            print(f"Media with SINGLE email: {stats['with_single']}")
            print(f"Media with MULTIPLE emails: {stats['with_multiple']}")
            print(f"Percentage with multiple: {(stats['with_multiple']/stats['total']*100):.2f}%")
            
            # Check how pitches store recipient emails
            print("\n" + "="*80)
            print("CHECKING PITCH RECORDS")
            print("="*80)
            
            pitch_query = """
            SELECT 
                p.pitch_id,
                p.recipient_email,
                m.contact_email as media_contact_email,
                p.pitch_state,
                p.created_at
            FROM pitches p
            JOIN media m ON p.media_id = m.media_id
            WHERE m.contact_email LIKE '%,%'
            LIMIT 10;
            """
            
            pitch_records = await conn.fetch(pitch_query)
            
            if pitch_records:
                print("\nPitches for media with multiple emails:")
                for pitch in pitch_records:
                    print(f"\nPitch ID: {pitch['pitch_id']}")
                    print(f"  Pitch recipient: {pitch['recipient_email']}")
                    print(f"  Media emails: {pitch['media_contact_email']}")
                    print(f"  State: {pitch['pitch_state']}")
                    print(f"  Created: {pitch['created_at']}")
            else:
                print("\nNo pitches found for media with multiple emails")
            
            return multiple_email_examples
            
    except Exception as e:
        logger.error(f"Error checking emails: {e}")
        import traceback
        logger.error(traceback.format_exc())
    finally:
        await close_db_pool()


async def analyze_pitch_sending():
    """Analyze how pitch sending handles emails."""
    print("\n" + "="*80)
    print("PITCH SENDING ANALYSIS")
    print("="*80)
    
    # Check a recent pitch with email
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            query = """
            SELECT 
                pg.pitch_gen_id,
                pg.draft_text,
                p.recipient_email,
                p.subject_line,
                m.contact_email,
                m.name as media_name
            FROM pitch_generations pg
            JOIN pitches p ON pg.pitch_gen_id = p.pitch_gen_id
            JOIN media m ON pg.media_id = m.media_id
            WHERE p.recipient_email IS NOT NULL
            ORDER BY p.created_at DESC
            LIMIT 5;
            """
            
            recent_pitches = await conn.fetch(query)
            
            print("\nRecent pitches with recipient emails:")
            for pitch in recent_pitches:
                print(f"\n- Pitch Gen ID: {pitch['pitch_gen_id']}")
                print(f"  Media: {pitch['media_name']}")
                print(f"  Pitch recipient field: {pitch['recipient_email']}")
                print(f"  Media contact_email field: {pitch['contact_email']}")
                
                # Check if they match
                if pitch['recipient_email'] == pitch['contact_email']:
                    print(f"  WARNING: EXACT MATCH - May include commas!")
                elif pitch['contact_email'] and ',' in pitch['contact_email']:
                    emails = [e.strip() for e in pitch['contact_email'].split(',')]
                    if pitch['recipient_email'] in emails:
                        print(f"  OK: Using first email from list")
                    else:
                        print(f"  QUESTION: Using different email")
                        
    except Exception as e:
        logger.error(f"Error analyzing pitch sending: {e}")
    finally:
        await close_db_pool()


async def main():
    """Main entry point."""
    print("\n" + "="*80)
    print("CHECKING FOR MULTIPLE EMAILS IN MEDIA CONTACT_EMAIL FIELD")
    print("="*80)
    
    # Check for multiple emails
    multiple_email_examples = await check_multiple_emails()
    
    # Analyze pitch sending
    await analyze_pitch_sending()
    
    print("\n" + "="*80)
    print("FINDINGS SUMMARY")
    print("="*80)
    
    if multiple_email_examples:
        print("\nWARNING: Multiple emails found in contact_email field!")
        print("\nThis will cause issues because:")
        print("1. Pitch sending likely uses the entire string (with commas)")
        print("2. Email validation may fail")
        print("3. Only first email will receive the pitch")
        print("\nRECOMMENDATION: Update pitch sending to:")
        print("- Parse comma-separated emails")
        print("- Send to all emails or let user choose")
        print("- Store individual recipient in pitch record")
    else:
        print("\nOK: No multiple emails found in the sample")
    
    print("\n" + "="*80)


if __name__ == "__main__":
    asyncio.run(main())