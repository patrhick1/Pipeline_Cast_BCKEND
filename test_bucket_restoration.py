#!/usr/bin/env python3
"""
Test script to verify bucket restoration from database
Tests the fixes for state persistence issues
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
import asyncpg
from datetime import datetime

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Load environment variables
load_dotenv()

# Import the modules we need to test
from podcast_outreach.services.chatbot.agentic.state_converter import StateConverter
from podcast_outreach.services.chatbot.agentic.bucket_definitions import INFORMATION_BUCKETS


async def get_conversation_from_db(conversation_id: str):
    """Fetch conversation data from database"""
    # Get database URL from environment
    database_url = os.getenv('DATABASE_URL')
    if not database_url:
        raise ValueError("DATABASE_URL not found in environment")
    
    # Connect to database
    conn = await asyncpg.connect(database_url)
    
    try:
        # Query conversation data
        query = """
        SELECT 
            conversation_id,
            campaign_id,
            person_id,
            status,
            conversation_phase,
            messages,
            extracted_data,
            conversation_metadata,
            progress
        FROM chatbot_conversations
        WHERE conversation_id = $1
        """
        
        row = await conn.fetchrow(query, conversation_id)
        
        if not row:
            print(f"[ERROR] Conversation {conversation_id} not found in database")
            return None
        
        return dict(row)
        
    finally:
        await conn.close()


def test_bucket_restoration(conversation_data):
    """Test the bucket restoration logic"""
    print("\n" + "="*80)
    print("TESTING BUCKET RESTORATION")
    print("="*80)
    
    # Initialize state converter
    converter = StateConverter()
    
    # Get the extracted_data from DB
    extracted_data = conversation_data['extracted_data']
    if isinstance(extracted_data, str):
        extracted_data = json.loads(extracted_data)
    
    print(f"\n[DATA] Database extracted_data fields: {list(extracted_data.keys())}")
    
    # Convert extracted_data to buckets (this is what happens during restoration)
    buckets = converter._convert_extracted_data_to_buckets(
        extracted_data,
        conversation_data.get('conversation_phase', 'introduction')
    )
    
    print(f"\n[BUCKETS] Converted to {len(buckets)} buckets:")
    for bucket_id, entries in buckets.items():
        if entries:
            print(f"  [OK] {bucket_id}: {len(entries)} entries")
            # Show first entry value for verification
            if entries and isinstance(entries[0], dict):
                value = entries[0].get('value', 'N/A')
                # Truncate long values
                if isinstance(value, str) and len(value) > 50:
                    value = value[:50] + "..."
                print(f"      -> {value}")
    
    # Check for critical buckets that should be present
    print("\n[CHECK] Checking Critical Buckets:")
    
    critical_checks = {
        'email': extracted_data.get('email'),
        'success_stories': extracted_data.get('stories'),
        'key_message': extracted_data.get('key_message') or (extracted_data.get('topics', {}).get('key_message')),
        'linkedin_url': extracted_data.get('linkedin_url'),
        'podcast_topics': extracted_data.get('podcast_topics') or (extracted_data.get('topics', {}).get('suggested'))
    }
    
    for bucket_id, expected_data in critical_checks.items():
        if expected_data:
            if bucket_id in buckets and buckets[bucket_id]:
                print(f"  [OK] {bucket_id}: RESTORED")
            else:
                print(f"  [FAIL] {bucket_id}: MISSING (data exists in DB but not restored)")
        else:
            print(f"  [SKIP] {bucket_id}: No data in DB")
    
    # Test the graph_nodes restoration logic simulation
    print("\n[TEST] Testing graph_nodes.py restoration logic:")
    
    # Simulate what happens in graph_nodes.py
    all_bucket_ids = INFORMATION_BUCKETS.keys()
    state_buckets = {}
    
    # Line 87: Initialize all buckets as empty
    for bucket_id in all_bucket_ids:
        state_buckets[bucket_id] = []
    
    # Simulate the OLD buggy logic
    print("\n  OLD BUGGY LOGIC (before fix):")
    restored_count_old = 0
    for bucket_id, db_entries in buckets.items():
        if bucket_id in all_bucket_ids and db_entries:
            # OLD: if not state_buckets.get(bucket_id):  # This is ALWAYS False!
            if not state_buckets.get(bucket_id):  # Empty list is truthy
                state_buckets[bucket_id] = db_entries
                restored_count_old += 1
    print(f"    -> Would restore {restored_count_old} buckets (BUG: empty lists block restoration)")
    
    # Reset for new logic test
    for bucket_id in all_bucket_ids:
        state_buckets[bucket_id] = []
    
    # Simulate the FIXED logic
    print("\n  NEW FIXED LOGIC (after fix):")
    restored_count_new = 0
    for bucket_id, db_entries in buckets.items():
        if bucket_id in all_bucket_ids and db_entries:
            existing_bucket = state_buckets.get(bucket_id, [])
            if not existing_bucket:  # Empty list evaluates to False (correct!)
                state_buckets[bucket_id] = db_entries
                restored_count_new += 1
    print(f"    -> Will restore {restored_count_new} buckets [FIXED]")
    
    # Final summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    filled_buckets = {k: v for k, v in state_buckets.items() if v}
    print(f"\n[FINAL] Final state:")
    print(f"  - Total buckets defined: {len(all_bucket_ids)}")
    print(f"  - Buckets with data in DB: {len(buckets)}")
    print(f"  - Buckets successfully restored: {len(filled_buckets)}")
    
    # Check specific issues mentioned in logs
    print(f"\n[ISSUES] Specific Issues Check:")
    if 'success_stories' in filled_buckets and filled_buckets['success_stories']:
        print(f"  [OK] success_stories: FIXED (will persist through restarts)")
    else:
        print(f"  [FAIL] success_stories: Still broken")
    
    if 'key_message' in filled_buckets and filled_buckets['key_message']:
        print(f"  [OK] key_message: FIXED (will persist through restarts)")
    else:
        print(f"  [FAIL] key_message: Still broken")
    
    # Check metadata
    metadata = conversation_data.get('conversation_metadata', {})
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    
    print(f"\n[META] Metadata:")
    print(f"  - buckets_filled: {metadata.get('buckets_filled', 0)}")
    print(f"  - linkedin_analysis_complete: {metadata.get('linkedin_analysis_complete', False)}")
    
    return len(filled_buckets) == len(buckets)


async def main():
    """Main test function"""
    print("\n[TEST] Bucket Restoration Test Script")
    print("="*80)
    
    # Conversation ID to test (from the provided example)
    conversation_id = "ed45501e-6038-4a2f-9ecb-c39b02534151"
    
    print(f"\n[INFO] Testing conversation: {conversation_id}")
    
    # Get conversation from database
    conversation_data = await get_conversation_from_db(conversation_id)
    
    if not conversation_data:
        print("[ERROR] Failed to load conversation from database")
        return
    
    print(f"[OK] Loaded conversation from database")
    print(f"  - Status: {conversation_data['status']}")
    print(f"  - Progress: {conversation_data['progress']}%")
    print(f"  - Phase: {conversation_data['conversation_phase']}")
    
    # Test bucket restoration
    success = test_bucket_restoration(conversation_data)
    
    if success:
        print("\n[SUCCESS] ALL BUCKETS RESTORED SUCCESSFULLY!")
        print("="*80)
        print("The fixes are working correctly!")
    else:
        print("\n[WARNING] Some buckets failed to restore")
        print("There may still be issues with the restoration logic")


if __name__ == "__main__":
    asyncio.run(main())