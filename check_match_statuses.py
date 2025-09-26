#!/usr/bin/env python3
"""
Check what match statuses exist for a campaign
"""

import os
import asyncio
import asyncpg
import uuid
from dotenv import load_dotenv

# Load environment variables
load_dotenv('.env')

async def get_db_connection():
    """Create a database connection using credentials from .env"""
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')

    print(f"Connecting to DB: {PGUSER}@{PGHOST}/{PGDATABASE}")
    print(f"Password present: {bool(PGPASSWORD)}")

    return await asyncpg.connect(
        host=PGHOST,
        database=PGDATABASE,
        user=PGUSER,
        password=PGPASSWORD
    )

async def check_match_statuses():
    campaign_id = uuid.UUID("dbe2f2a9-bed7-4175-ad72-34f608bf7b4b")

    conn = await get_db_connection()
    try:
        # Check all match statuses for this campaign
        query = """
        SELECT DISTINCT status, COUNT(*) as count
        FROM match_suggestions
        WHERE campaign_id = $1
        GROUP BY status
        ORDER BY count DESC
        """

        results = await conn.fetch(query, campaign_id)

        print(f"Match statuses for campaign {campaign_id}:")
        print("-" * 50)
        for row in results:
            print(f"Status: {row['status']:<30} Count: {row['count']}")

        # Also check if there are any matches at all
        total_query = """
        SELECT COUNT(*) as total
        FROM match_suggestions
        WHERE campaign_id = $1
        """

        total = await conn.fetchval(total_query, campaign_id)
        print(f"\nTotal matches: {total}")

        # Check a few actual matches to see their details
        sample_query = """
        SELECT match_id, media_id, status, vetting_score, created_at
        FROM match_suggestions
        WHERE campaign_id = $1
        LIMIT 5
        """

        samples = await conn.fetch(sample_query, campaign_id)
        print("\nSample matches:")
        print("-" * 50)
        for match in samples:
            print(f"Match ID: {match['match_id']}, Media ID: {match['media_id']}, Status: {match['status']}, Score: {match['vetting_score']}")
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(check_match_statuses())