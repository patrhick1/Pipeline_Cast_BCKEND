"""Check database schema column types for audit trail fields"""
import asyncio
import asyncpg
import os
from dotenv import load_dotenv

load_dotenv()

async def check_column_types():
    conn = await asyncpg.connect(
        host=os.getenv('PGHOST'),
        port=os.getenv('PGPORT'),
        database=os.getenv('PGDATABASE'),
        user=os.getenv('PGUSER'),
        password=os.getenv('PGPASSWORD')
    )

    # Check all audit trail columns in key tables
    tables_to_check = [
        'pitch_templates',
        'pitches',
        'pitch_generations',
        'review_tasks',
        'campaigns',
        'match_suggestions',
        'placements',
        'media'
    ]

    for table in tables_to_check:
        print(f"\n{table}:")
        result = await conn.fetch("""
            SELECT column_name, data_type, udt_name
            FROM information_schema.columns
            WHERE table_name = $1
            AND column_name IN ('created_by', 'updated_by', 'approved_by', 'rejected_by', 'completed_by', 'generated_by', 'edited_by', 'imported_by')
            ORDER BY column_name
        """, table)

        if result:
            for row in result:
                print(f"  {row['column_name']}: {row['data_type']} ({row['udt_name']})")
        else:
            print(f"  No audit columns found")

    await conn.close()

if __name__ == "__main__":
    asyncio.run(check_column_types())
