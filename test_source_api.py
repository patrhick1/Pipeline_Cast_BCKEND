#!/usr/bin/env python3
"""
Test script to check source_api values in the media table.
This helps diagnose why podcasts are showing 'Airtable' instead of ListenNotes/Podscan.
"""

import asyncio
import os
from dotenv import load_dotenv
import asyncpg

# Load environment variables
load_dotenv()

async def check_source_api():
    """Check the distribution of source_api values in the media table."""

    # Get database URL from environment
    database_url = os.getenv('DATABASE_URL')

    if not database_url:
        print("ERROR: DATABASE_URL not found in .env file")
        return

    print("Connecting to database...")
    conn = await asyncpg.connect(database_url)

    try:
        # Check source_api distribution
        result = await conn.fetch("""
            SELECT COUNT(*) as count, source_api
            FROM media
            GROUP BY source_api
            ORDER BY count DESC
        """)

        print("\n" + "="*60)
        print("SOURCE API DISTRIBUTION:")
        print("="*60)
        total = 0
        for row in result:
            print(f"{row['source_api'] or 'NULL':<20} : {row['count']:>6} podcasts")
            total += row['count']
        print(f"{'TOTAL':<20} : {total:>6} podcasts")

        # Get examples of each source_api type
        print("\n" + "="*60)
        print("SAMPLE PODCASTS BY SOURCE:")
        print("="*60)

        for source in ['Airtable', 'ListenNotes', 'PodscanFM', None]:
            examples = await conn.fetch("""
                SELECT media_id, name, api_id, source_api, created_at
                FROM media
                WHERE source_api = $1 OR (source_api IS NULL AND $1 IS NULL)
                ORDER BY created_at DESC
                LIMIT 3
            """, source)

            if examples:
                print(f"\n{source or 'NULL'}:")
                for row in examples:
                    name = row['name'][:40] + '...' if len(row['name']) > 40 else row['name']
                    print(f"  ID: {row['media_id']:<6} | {name:<43} | api_id: {row['api_id'] or 'None'}")

        # Check recently synced podcasts
        print("\n" + "="*60)
        print("RECENTLY SYNCED PODCASTS (last 24 hours):")
        print("="*60)

        recent = await conn.fetch("""
            SELECT media_id, name, source_api, api_id, last_fetched_at
            FROM media
            WHERE last_fetched_at > NOW() - INTERVAL '24 hours'
            ORDER BY last_fetched_at DESC
            LIMIT 10
        """)

        if recent:
            for row in recent:
                name = row['name'][:30] + '...' if len(row['name']) > 30 else row['name']
                print(f"  {name:<33} | {row['source_api']:<12} | {row['last_fetched_at']}")
        else:
            print("  No podcasts synced in the last 24 hours")

        # Check if there are any podcasts that should be using ListenNotes or Podscan
        print("\n" + "="*60)
        print("CHECKING FOR MISMATCHED SOURCE APIs:")
        print("="*60)

        # Check podcasts with api_id but wrong source_api
        mismatched = await conn.fetch("""
            SELECT media_id, name, api_id, source_api
            FROM media
            WHERE api_id IS NOT NULL
            AND source_api = 'Airtable'
            LIMIT 10
        """)

        if mismatched:
            print("\nPodcasts with api_id but source_api='Airtable' (potential mismatch):")
            for row in mismatched:
                name = row['name'][:30] + '...' if len(row['name']) > 30 else row['name']
                print(f"  {name:<33} | api_id: {row['api_id'][:20] if row['api_id'] else 'None'}")
        else:
            print("\nNo obvious mismatches found")

    finally:
        await conn.close()
        print("\n" + "="*60)
        print("Database connection closed")

if __name__ == "__main__":
    print("\nTesting Source API Values in Media Table")
    print("=========================================\n")
    asyncio.run(check_source_api())