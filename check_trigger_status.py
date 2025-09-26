import asyncio
import os
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables from .env file
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def check_trigger_status():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Check if trigger exists and when it was created
        trigger_info = await conn.fetchrow("""
            SELECT
                t.tgname as trigger_name,
                t.tgenabled as enabled,
                n.nspname as schema,
                c.relname as table_name,
                p.proname as function_name,
                obj_description(t.oid) as description
            FROM pg_trigger t
            JOIN pg_class c ON t.tgrelid = c.oid
            JOIN pg_namespace n ON c.relnamespace = n.oid
            JOIN pg_proc p ON t.tgfoid = p.oid
            WHERE t.tgname = 'quality_match_counter'
        """)

        if trigger_info:
            print("Trigger Status:")
            print("=" * 60)
            print(f"Trigger Name: {trigger_info['trigger_name']}")
            print(f"Enabled: {'Yes' if trigger_info['enabled'] != 'D' else 'No'}")
            print(f"Table: {trigger_info['schema']}.{trigger_info['table_name']}")
            print(f"Function: {trigger_info['function_name']}")
        else:
            print("Trigger 'quality_match_counter' NOT FOUND!")

        # Check total matches created today
        today_matches = await conn.fetchrow("""
            SELECT
                COUNT(*) as total_matches,
                COUNT(CASE WHEN vetting_score >= 50 THEN 1 END) as quality_matches,
                COUNT(CASE WHEN vetting_score < 50 THEN 1 END) as low_score_matches
            FROM match_suggestions
            WHERE created_at >= CURRENT_DATE
        """)

        print(f"\nMatches Created Today:")
        print(f"  Total: {today_matches['total_matches']}")
        print(f"  Quality (>=50): {today_matches['quality_matches']}")
        print(f"  Low Score (<50): {today_matches['low_score_matches']}")

        # Check matches for the problematic user
        user_matches = await conn.fetch("""
            SELECT
                ms.match_id,
                ms.created_at,
                ms.vetting_score,
                ms.status,
                c.campaign_name
            FROM match_suggestions ms
            JOIN campaigns c ON c.campaign_id = ms.campaign_id
            JOIN people p ON p.person_id = c.person_id
            WHERE p.email = 'brandoncwhite@gmail.com'
            AND ms.created_at >= date_trunc('week', CURRENT_DATE)
            ORDER BY ms.created_at DESC
            LIMIT 5
        """)

        print(f"\nRecent matches for brandoncwhite@gmail.com:")
        for match in user_matches:
            print(f"  {match['created_at']}: Score={match['vetting_score']}, Status={match['status']}")

        # Check if there's a pattern in creation times (bulk creation?)
        bulk_check = await conn.fetchrow("""
            WITH match_times AS (
                SELECT
                    DATE_TRUNC('minute', ms.created_at) as minute,
                    COUNT(*) as matches_in_minute
                FROM match_suggestions ms
                JOIN campaigns c ON c.campaign_id = ms.campaign_id
                JOIN people p ON p.person_id = c.person_id
                WHERE p.email = 'brandoncwhite@gmail.com'
                AND ms.created_at >= date_trunc('week', CURRENT_DATE)
                GROUP BY DATE_TRUNC('minute', ms.created_at)
                HAVING COUNT(*) > 5
            )
            SELECT
                COUNT(*) as bulk_minutes,
                MAX(matches_in_minute) as max_per_minute
            FROM match_times
        """)

        if bulk_check and bulk_check['bulk_minutes'] > 0:
            print(f"\n⚠️ Bulk creation detected!")
            print(f"  Minutes with >5 matches: {bulk_check['bulk_minutes']}")
            print(f"  Max matches in one minute: {bulk_check['max_per_minute']}")

asyncio.run(check_trigger_status())