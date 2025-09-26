"""
Check the actual columns in pitch_templates table
"""

import asyncio
import asyncpg
import os
from dotenv import load_dotenv

# Load the .env file
load_dotenv('.env')

async def check_columns():
    """Check columns in pitch_templates table."""

    # Get credentials from environment variables
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')
    PGPORT = os.getenv('PGPORT', 5432)

    # Connect using connection string
    connection_string = f"postgresql://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{PGDATABASE}?sslmode=require"
    conn = await asyncpg.connect(connection_string)

    try:
        # Get column information
        columns = await conn.fetch('''
            SELECT column_name, data_type, character_maximum_length
            FROM information_schema.columns
            WHERE table_name = 'pitch_templates'
            ORDER BY ordinal_position
        ''')

        print("Columns in pitch_templates table:")
        print("=" * 60)
        for col in columns:
            print(f"  - {col['column_name']}: {col['data_type']}")

        # Get a sample template
        sample = await conn.fetchrow('''
            SELECT * FROM pitch_templates
            WHERE template_id = 'ai_pitch_authority_v2'
            LIMIT 1
        ''')

        if sample:
            print("\nSample template columns:")
            print("=" * 60)
            for key in sample.keys():
                value = sample[key]
                if isinstance(value, str) and len(value) > 100:
                    value = value[:100] + "..."
                print(f"  {key}: {value}")

    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(check_columns())