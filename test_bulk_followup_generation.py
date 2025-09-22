"""
Test script to verify the bulk follow-up generation endpoint
for AI-generated pitches in a campaign.
"""

import asyncio
import logging
import os
from typing import List, Dict, Any
from uuid import UUID
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import pitch_generations as pitch_generation_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.connection import get_db_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def test_bulk_followup_generation():
    """Test the bulk follow-up generation functionality."""

    print("=" * 70)
    print("Testing Bulk Follow-up Generation Endpoint")
    print("=" * 70)

    # Step 1: Find a campaign with approved matches
    print("\n[1] Finding campaigns with approved matches...")

    query = """
    SELECT DISTINCT c.campaign_id, c.campaign_name, c.person_id,
           COUNT(DISTINCT cmd.match_suggestion_id) as match_count
    FROM campaigns c
    JOIN campaign_media_discoveries cmd ON c.campaign_id = cmd.campaign_id
    WHERE cmd.match_created = true
      AND cmd.match_suggestion_id IS NOT NULL
    GROUP BY c.campaign_id, c.campaign_name, c.person_id
    HAVING COUNT(DISTINCT cmd.match_suggestion_id) > 0
    ORDER BY COUNT(DISTINCT cmd.match_suggestion_id) DESC
    LIMIT 5
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        campaign_rows = await conn.fetch(query)

    if not campaign_rows:
        print("   No campaigns with approved matches found!")
        return

    print(f"   Found {len(campaign_rows)} campaigns with approved matches:")
    for row in campaign_rows:
        print(f"   - Campaign: {row['campaign_name']} (ID: {row['campaign_id']})")
        print(f"     Approved matches: {row['match_count']}")

    # Use the first campaign for testing
    test_campaign_id = str(campaign_rows[0]['campaign_id'])
    test_campaign_name = campaign_rows[0]['campaign_name']

    print(f"\n[2] Testing with campaign: {test_campaign_name}")
    print(f"    Campaign ID: {test_campaign_id}")

    # Step 2: Check existing pitches for this campaign
    print("\n[3] Checking existing AI-generated pitches...")

    pitch_query = """
    SELECT pg.pitch_gen_id, pg.match_id, pg.pitch_type, pg.generation_status,
           pg.template_id, pg.parent_pitch_gen_id, pg.sequence_number
    FROM pitch_generations pg
    JOIN campaign_media_discoveries cmd ON pg.match_id = cmd.match_suggestion_id
    WHERE cmd.campaign_id = $1
    AND pg.ai_model_used IS NOT NULL
    ORDER BY pg.pitch_type, pg.generated_at DESC
    """

    async with pool.acquire() as conn:
        pitch_rows = await conn.fetch(pitch_query, UUID(test_campaign_id))

    # Count pitches by type
    pitch_types_count = {}
    for row in pitch_rows:
        pitch_type = row['pitch_type']
        pitch_types_count[pitch_type] = pitch_types_count.get(pitch_type, 0) + 1

    print(f"   Found {len(pitch_rows)} AI-generated pitches:")
    for pitch_type, count in pitch_types_count.items():
        print(f"   - {pitch_type}: {count} pitches")

    # Step 3: Check which pitches need follow-ups
    print("\n[4] Analyzing pitches that need follow-ups...")

    needs_followup_query = """
    SELECT DISTINCT pg.match_id, pg.pitch_type, pg.generation_status
    FROM pitch_generations pg
    JOIN campaign_media_discoveries cmd ON pg.match_id = cmd.match_suggestion_id
    WHERE cmd.campaign_id = $1
    AND pg.ai_model_used IS NOT NULL
    AND pg.pitch_type = 'initial'
    AND pg.generation_status = 'approved'
    AND NOT EXISTS (
        SELECT 1 FROM pitch_generations pg2
        WHERE pg2.match_id = pg.match_id
        AND pg2.pitch_type = 'follow_up_1'
        AND pg2.ai_model_used IS NOT NULL
    )
    """

    async with pool.acquire() as conn:
        needs_followup = await conn.fetch(needs_followup_query, UUID(test_campaign_id))

    print(f"   Found {len(needs_followup)} approved initial pitches without follow-ups")

    if needs_followup:
        for i, row in enumerate(needs_followup[:3], 1):
            print(f"   {i}. Match ID: {row['match_id']}")

    # Step 4: Simulate what the bulk endpoint would do
    print("\n[5] Simulating bulk follow-up generation...")

    # Get the follow-up sequence
    follow_up_sequence = {
        'initial': 'follow_up_1',
        'follow_up_1': 'follow_up_2',
        'follow_up_2': 'follow_up_3',
        'follow_up_3': 'follow_up_breakup'
    }

    results = {
        'successful': [],
        'failed': [],
        'skipped': []
    }

    # Check each approved match
    approved_matches_query = """
    SELECT match_suggestion_id as match_id, media_id
    FROM campaign_media_discoveries
    WHERE campaign_id = $1 AND match_created = true
    LIMIT 10
    """

    async with pool.acquire() as conn:
        approved_matches = await conn.fetch(approved_matches_query, UUID(test_campaign_id))

    for match in approved_matches:
        match_id = match['match_id']  # Keep as integer

        # Check if initial pitch exists and is approved
        initial_pitch = await pitch_generation_queries.get_pitch_generation_by_match_and_type(
            match_id, 'initial'
        )

        if not initial_pitch:
            results['skipped'].append({
                'match_id': match_id,
                'reason': 'No initial pitch found'
            })
            continue

        if initial_pitch.get('generation_status') != 'approved':
            results['skipped'].append({
                'match_id': match_id,
                'reason': 'Initial pitch not approved'
            })
            continue

        # Check if follow-up already exists
        followup_pitch = await pitch_generation_queries.get_pitch_generation_by_match_and_type(
            match_id, 'follow_up_1'
        )

        if followup_pitch:
            results['skipped'].append({
                'match_id': match_id,
                'reason': 'Follow-up already exists'
            })
            continue

        # This would be generated
        results['successful'].append({
            'match_id': match_id,
            'pitch_type': 'follow_up_1',
            'status': 'Would be generated'
        })

    # Step 5: Display results
    print("\n[6] Bulk Generation Results:")
    print(f"   Successful: {len(results['successful'])} pitches would be generated")
    print(f"   Failed: {len(results['failed'])} pitches failed")
    print(f"   Skipped: {len(results['skipped'])} matches skipped")

    if results['successful']:
        print("\n   Sample successful generations:")
        for item in results['successful'][:3]:
            print(f"   - Match {item['match_id'][:8]}...: {item['pitch_type']}")

    if results['skipped']:
        print("\n   Skip reasons breakdown:")
        skip_reasons = {}
        for item in results['skipped']:
            reason = item['reason']
            skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

        for reason, count in skip_reasons.items():
            print(f"   - {reason}: {count} matches")

    print("\n" + "=" * 70)
    print("Test Complete!")
    print("=" * 70)
    print("\nEndpoint: POST /api/pitches/campaign/{campaign_id}/generate-followups-bulk")
    print(f"Test Campaign ID: {test_campaign_id}")
    print(f"\nThe endpoint will generate follow-ups for all approved AI-generated pitches")
    print("that don't already have the next follow-up in the sequence.")


if __name__ == "__main__":
    asyncio.run(test_bulk_followup_generation())