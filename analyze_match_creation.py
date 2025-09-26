import asyncio
import os
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables from .env file
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def analyze_match_creation():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Get detailed info about all matches for this user
        all_matches = await conn.fetch("""
            SELECT
                ms.match_id,
                ms.created_at,
                ms.vetting_score,
                c.campaign_name,
                c.campaign_id
            FROM match_suggestions ms
            JOIN campaigns c ON c.campaign_id = ms.campaign_id
            JOIN people p ON p.person_id = c.person_id
            WHERE p.email = 'brandoncwhite@gmail.com'
            AND ms.vetting_score >= 50
            ORDER BY ms.created_at DESC
        """)

        print(f"Total quality matches for brandoncwhite@gmail.com: {len(all_matches)}")

        # Group by creation time
        print("\nMatches grouped by creation time window:")

        # Check for bulk creation patterns
        creation_windows = {}
        for match in all_matches:
            # Group by 10-second windows
            window = match['created_at'].replace(second=(match['created_at'].second // 10) * 10, microsecond=0)
            if window not in creation_windows:
                creation_windows[window] = []
            creation_windows[window].append(match)

        # Show windows with multiple matches
        bulk_windows = {k: v for k, v in creation_windows.items() if len(v) > 1}

        if bulk_windows:
            print(f"\nFound {len(bulk_windows)} bulk creation windows:")
            for window, matches in sorted(bulk_windows.items(), key=lambda x: -len(x[1]))[:5]:
                print(f"\n  {window}: {len(matches)} matches")
                for match in matches[:3]:  # Show first 3
                    print(f"    - ID: {match['match_id']}, Score: {match['vetting_score']}, Campaign: {match['campaign_name'][:30]}")

        # Check when the counter was last reset
        profile_info = await conn.fetchrow("""
            SELECT
                cp.current_weekly_matches,
                cp.weekly_match_allowance,
                cp.last_weekly_match_reset,
                cp.created_at as profile_created,
                cp.updated_at as profile_updated
            FROM client_profiles cp
            JOIN people p ON p.person_id = cp.person_id
            WHERE p.email = 'brandoncwhite@gmail.com'
        """)

        print(f"\nProfile Info:")
        print(f"  Current weekly matches: {profile_info['current_weekly_matches']}")
        print(f"  Weekly allowance: {profile_info['weekly_match_allowance']}")
        print(f"  Last reset: {profile_info['last_weekly_match_reset']}")
        print(f"  Profile created: {profile_info['profile_created']}")

        # Check if matches were created before the trigger was installed
        trigger_creation = await conn.fetchval("""
            SELECT obj_description(oid)
            FROM pg_trigger
            WHERE tgname = 'quality_match_counter'
        """)

        # Check matches created in the past week
        this_week_matches = await conn.fetchval("""
            SELECT COUNT(*)
            FROM match_suggestions ms
            JOIN campaigns c ON c.campaign_id = ms.campaign_id
            JOIN people p ON p.person_id = c.person_id
            WHERE p.email = 'brandoncwhite@gmail.com'
            AND ms.vetting_score >= 50
            AND ms.created_at >= date_trunc('week', CURRENT_DATE)
        """)

        print(f"\nMatches created this week (since Monday): {this_week_matches}")

        # Check what pathway created these matches
        pathways = await conn.fetch("""
            SELECT
                cmd.discovery_id,
                cmd.vetting_status,
                cmd.match_created_at,
                ms.created_at as actual_creation
            FROM match_suggestions ms
            LEFT JOIN campaign_media_discoveries cmd ON cmd.match_suggestion_id = ms.match_id
            JOIN campaigns c ON c.campaign_id = ms.campaign_id
            JOIN people p ON p.person_id = c.person_id
            WHERE p.email = 'brandoncwhite@gmail.com'
            AND ms.vetting_score >= 50
            LIMIT 10
        """)

        discovery_count = sum(1 for p in pathways if p['discovery_id'])
        print(f"\nCreation pathways:")
        print(f"  Via discovery workflow: {discovery_count}/{len(pathways)} sampled")
        print(f"  Via other paths: {len(pathways) - discovery_count}/{len(pathways)} sampled")

asyncio.run(analyze_match_creation())