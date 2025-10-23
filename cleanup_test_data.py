"""Cleanup test data from audit trail tests"""
import asyncio
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from podcast_outreach.database.connection import get_db_pool

async def cleanup():
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Delete in correct order to avoid foreign key violations

        # 1. Delete review_tasks
        await conn.execute("""
            DELETE FROM review_tasks
            WHERE campaign_id IN (
                SELECT campaign_id FROM campaigns
                WHERE person_id IN (
                    SELECT person_id FROM people
                    WHERE email LIKE 'test_audit_user_%@test.com'
                )
            )
        """)
        print("Deleted review_tasks")

        # 2. Delete pitch_generations
        await conn.execute("""
            DELETE FROM pitch_generations
            WHERE campaign_id IN (
                SELECT campaign_id FROM campaigns
                WHERE person_id IN (
                    SELECT person_id FROM people
                    WHERE email LIKE 'test_audit_user_%@test.com'
                )
            )
        """)
        print("Deleted pitch_generations")

        # 3. Delete match_suggestions
        await conn.execute("""
            DELETE FROM match_suggestions
            WHERE campaign_id IN (
                SELECT campaign_id FROM campaigns
                WHERE person_id IN (
                    SELECT person_id FROM people
                    WHERE email LIKE 'test_audit_user_%@test.com'
                )
            )
        """)
        print("Deleted match_suggestions")

        # 4. Delete pitches
        await conn.execute("""
            DELETE FROM pitches
            WHERE campaign_id IN (
                SELECT campaign_id FROM campaigns
                WHERE person_id IN (
                    SELECT person_id FROM people
                    WHERE email LIKE 'test_audit_user_%@test.com'
                )
            )
        """)
        print("Deleted pitches")

        # 5. Delete placements
        await conn.execute("""
            DELETE FROM placements
            WHERE campaign_id IN (
                SELECT campaign_id FROM campaigns
                WHERE person_id IN (
                    SELECT person_id FROM people
                    WHERE email LIKE 'test_audit_user_%@test.com'
                )
            )
        """)
        print("Deleted placements")

        # 6. Delete campaigns
        await conn.execute("""
            DELETE FROM campaigns
            WHERE person_id IN (
                SELECT person_id FROM people
                WHERE email LIKE 'test_audit_user_%@test.com'
            )
        """)
        print("Deleted campaigns")

        # 7. Delete test media (both TIER 1 and TIER 2)
        await conn.execute("""
            DELETE FROM media
            WHERE name LIKE 'TEST_AUDIT_%' OR name LIKE 'TEST_TIER2_%'
        """)
        print("Deleted media")

        # 8. Delete test users
        await conn.execute("""
            DELETE FROM people
            WHERE email LIKE 'test_audit_user_%@test.com'
        """)
        print("Deleted people")

        print("\nCleanup complete!")

if __name__ == "__main__":
    asyncio.run(cleanup())
