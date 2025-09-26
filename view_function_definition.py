import asyncio
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def view_function():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Get the function definition
        result = await conn.fetchrow("""
            SELECT
                pg_get_functiondef(p.oid) as definition
            FROM pg_proc p
            WHERE p.proname = 'check_and_increment_weekly_matches'
        """)

        if result:
            print("Function definition for check_and_increment_weekly_matches:")
            print("=" * 60)
            print(result['definition'])
        else:
            print("Function not found")

asyncio.run(view_function())