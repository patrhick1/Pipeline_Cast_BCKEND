#!/usr/bin/env python
"""
Migration 010: Add match_id and pitch sequencing fields to pitch_generations.
This allows multiple pitches per match with proper tracking of pitch types and sequences.
"""
import logging
import os
import sys
from pathlib import Path

# Add parent directory to path to ensure imports work
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

async def migrate_up(conn):
    """Add match_id and pitch sequencing fields to pitch_generations"""
    logger.info("Adding match_id and pitch sequencing fields to pitch_generations...")
    
    # Check if columns already exist
    check_columns = await conn.fetch("""
        SELECT column_name 
        FROM information_schema.columns 
        WHERE table_name = 'pitch_generations' 
        AND column_name IN ('match_id', 'pitch_type', 'sequence_number', 'parent_pitch_gen_id')
    """)
    
    existing_cols = [row['column_name'] for row in check_columns]
    
    # Add new columns only if they don't exist
    if 'match_id' not in existing_cols:
        await conn.execute("""
            ALTER TABLE pitch_generations 
            ADD COLUMN match_id INTEGER REFERENCES match_suggestions(match_id) ON DELETE RESTRICT
        """)
        logger.info("Added match_id column")
    
    if 'pitch_type' not in existing_cols:
        await conn.execute("""
            ALTER TABLE pitch_generations 
            ADD COLUMN pitch_type VARCHAR(50) DEFAULT 'initial'
        """)
        logger.info("Added pitch_type column")
    
    if 'sequence_number' not in existing_cols:
        await conn.execute("""
            ALTER TABLE pitch_generations 
            ADD COLUMN sequence_number INTEGER DEFAULT 1
        """)
        logger.info("Added sequence_number column")
    
    if 'parent_pitch_gen_id' not in existing_cols:
        await conn.execute("""
            ALTER TABLE pitch_generations 
            ADD COLUMN parent_pitch_gen_id INTEGER REFERENCES pitch_generations(pitch_gen_id) ON DELETE SET NULL
        """)
        logger.info("Added parent_pitch_gen_id column")
    
    # Add constraints if they don't exist
    check_constraint = await conn.fetchval("""
        SELECT COUNT(*) FROM information_schema.table_constraints 
        WHERE table_name = 'pitch_generations' 
        AND constraint_name = 'check_pitch_type'
    """)
    
    if check_constraint == 0:
        await conn.execute("""
            ALTER TABLE pitch_generations
            ADD CONSTRAINT check_pitch_type 
            CHECK (pitch_type IN ('initial', 'follow_up_1', 'follow_up_2', 'follow_up_3', 'custom'))
        """)
        logger.info("Added check_pitch_type constraint")
    
    # Create indexes
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_pitch_generations_match_id ON pitch_generations(match_id);
        CREATE INDEX IF NOT EXISTS idx_pitch_generations_parent ON pitch_generations(parent_pitch_gen_id);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_match_pitch_type 
        ON pitch_generations(match_id, pitch_type) 
        WHERE pitch_type != 'custom';
    """)
    
    # Migrate existing data - handle potential duplicates
    # First, update records that don't have a match_id yet
    await conn.execute("""
        WITH matched_data AS (
            SELECT DISTINCT ON (ms.match_id)
                pg.pitch_gen_id,
                ms.match_id,
                pg.generated_at
            FROM pitch_generations pg
            JOIN match_suggestions ms 
                ON pg.campaign_id = ms.campaign_id 
                AND pg.media_id = ms.media_id
            WHERE pg.match_id IS NULL
            ORDER BY ms.match_id, pg.generated_at ASC
        )
        UPDATE pitch_generations
        SET match_id = matched_data.match_id
        FROM matched_data
        WHERE pitch_generations.pitch_gen_id = matched_data.pitch_gen_id;
    """)
    
    logger.info("Migration 010 completed successfully")

async def migrate_down(conn):
    """Remove match_id and pitch sequencing fields from pitch_generations"""
    logger.info("Rolling back match_id and pitch sequencing fields from pitch_generations...")
    
    # Drop indexes first
    await conn.execute("""
        DROP INDEX IF EXISTS idx_unique_match_pitch_type;
        DROP INDEX IF EXISTS idx_pitch_generations_parent;
        DROP INDEX IF EXISTS idx_pitch_generations_match_id;
    """)
    
    # Drop the constraint
    await conn.execute("""
        ALTER TABLE pitch_generations
        DROP CONSTRAINT IF EXISTS check_pitch_type;
    """)
    
    # Drop columns
    await conn.execute("""
        ALTER TABLE pitch_generations
        DROP COLUMN IF EXISTS parent_pitch_gen_id,
        DROP COLUMN IF EXISTS sequence_number,
        DROP COLUMN IF EXISTS pitch_type,
        DROP COLUMN IF EXISTS match_id;
    """)
    
    logger.info("Migration 010 rollback completed successfully")


# Test function for standalone execution
if __name__ == "__main__":
    import asyncio
    import asyncpg
    
    async def test_migration():
        """Test the migration independently"""
        print("Testing Migration 010: Add match_id to pitch_generations")
        print("-" * 50)
        
        # Create database connection using environment variables
        try:
            conn = await asyncpg.connect(
                user=os.getenv("PGUSER"),
                password=os.getenv("PGPASSWORD"),
                host=os.getenv("PGHOST"),
                port=os.getenv("PGPORT"),
                database=os.getenv("PGDATABASE")
            )
            print("[OK] Database connection established")
            
            # Check current table structure
            check_query = """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns 
            WHERE table_name = 'pitch_generations'
            AND column_name IN ('match_id', 'pitch_type', 'sequence_number', 'parent_pitch_gen_id')
            ORDER BY column_name;
            """
            
            existing_columns = await conn.fetch(check_query)
            
            if existing_columns:
                print("\n[WARNING] Some migration columns already exist:")
                for col in existing_columns:
                    print(f"  - {col['column_name']}: {col['data_type']}")
                
                response = input("\nDo you want to rollback first? (y/n): ")
                if response.lower() == 'y':
                    print("\nRunning rollback (migrate_down)...")
                    await migrate_down(conn)
                    print("[OK] Rollback completed")
                    
                    response = input("\nDo you want to apply migration now? (y/n): ")
                    if response.lower() == 'y':
                        print("\nRunning migration (migrate_up)...")
                        await migrate_up(conn)
                        print("[OK] Migration completed")
            else:
                print("\n[OK] No migration columns exist yet")
                response = input("\nDo you want to apply the migration? (y/n): ")
                if response.lower() == 'y':
                    print("\nRunning migration (migrate_up)...")
                    await migrate_up(conn)
                    print("[OK] Migration completed")
            
            # Verify final state
            print("\nVerifying final table structure...")
            final_columns = await conn.fetch(check_query)
            
            if final_columns:
                print("\nFinal columns:")
                for col in final_columns:
                    print(f"  - {col['column_name']}: {col['data_type']} (nullable: {col['is_nullable']})")
            else:
                print("\nNo migration columns present")
            
            await conn.close()
            print("\n[OK] Test completed successfully")
            
        except Exception as e:
            print(f"\n[ERROR] Error: {e}")
            import traceback
            traceback.print_exc()
    
    # Run the test
    asyncio.run(test_migration())
