import asyncio
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def check():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Check if function exists
        exists = await conn.fetchval("""
            SELECT EXISTS(
                SELECT 1 FROM pg_proc
                WHERE proname = 'check_and_increment_weekly_matches'
            )
        """)
        print(f'Function check_and_increment_weekly_matches exists: {exists}')

        # If it doesn't exist, check what match-related functions do exist
        if not exists:
            functions = await conn.fetch("""
                SELECT proname
                FROM pg_proc
                WHERE proname LIKE '%match%'
                OR proname LIKE '%weekly%'
                ORDER BY proname
            """)
            print("\nRelated functions that exist:")
            for func in functions:
                print(f"  - {func['proname']}")

asyncio.run(check())