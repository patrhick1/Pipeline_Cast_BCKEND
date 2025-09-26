import asyncio
import os
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables from .env file
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def check_excess_matches():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Find users who exceed their limits
        excess_users = await conn.fetch("""
            SELECT
                cp.person_id,
                p.email,
                cp.plan_type,
                cp.current_weekly_matches,
                cp.weekly_match_allowance,
                cp.last_weekly_match_reset,
                cp.created_at as profile_created,
                cp.updated_at as profile_updated
            FROM client_profiles cp
            JOIN people p ON p.person_id = cp.person_id
            WHERE cp.current_weekly_matches > cp.weekly_match_allowance
            ORDER BY (cp.current_weekly_matches - cp.weekly_match_allowance) DESC
            LIMIT 10
        """)

        print(f"Found {len(excess_users)} users exceeding their weekly match allowance:")
        print("=" * 80)

        for user in excess_users:
            print(f"\nEmail: {user['email']}")
            print(f"Plan: {user['plan_type']}")
            print(f"Current matches: {user['current_weekly_matches']} / Limit: {user['weekly_match_allowance']}")
            print(f"Excess: +{user['current_weekly_matches'] - user['weekly_match_allowance']}")
            print(f"Last reset: {user['last_weekly_match_reset']}")
            print(f"Profile created: {user['profile_created']}")

            # Check how matches were created for this user
            recent_matches = await conn.fetch("""
                SELECT
                    ms.match_id,
                    ms.created_at,
                    ms.vetting_score,
                    ms.status,
                    c.campaign_name,
                    cmd.match_created_at
                FROM match_suggestions ms
                JOIN campaigns c ON c.campaign_id = ms.campaign_id
                LEFT JOIN campaign_media_discoveries cmd ON cmd.match_suggestion_id = ms.match_id
                WHERE c.person_id = $1
                AND ms.created_at >= date_trunc('week', CURRENT_DATE)
                ORDER BY ms.created_at DESC
                LIMIT 5
            """, user['person_id'])

            print(f"  Recent matches this week ({len(recent_matches)} shown):")
            for match in recent_matches:
                print(f"    - Created: {match['created_at']} | Score: {match['vetting_score']} | Status: {match['status']}")

asyncio.run(check_excess_matches())