"""
Migration to create episode_embeddings table for storing chunked episode embeddings.
This solves the truncation issue and allows for better semantic search across full episode content.
"""

import asyncio
import logging
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_db_connection():
    """Get database connection."""
    database_url = os.getenv('DATABASE_URL')
    if not database_url:
        raise ValueError("DATABASE_URL not found in environment variables")
    return psycopg2.connect(database_url)

def create_episode_embeddings_table(conn):
    """Create the episode_embeddings table."""

    with conn.cursor() as cur:
        # Create the new table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS episode_embeddings (
                embedding_id SERIAL PRIMARY KEY,
                episode_id INTEGER NOT NULL REFERENCES episodes(episode_id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL DEFAULT 0, -- 0-based index of chunk within episode
                chunk_text TEXT NOT NULL, -- The text that was embedded
                chunk_tokens INTEGER, -- Number of tokens in this chunk
                embedding VECTOR(1536) NOT NULL, -- The embedding vector
                embedding_model VARCHAR(100) DEFAULT 'text-embedding-ada-002', -- Model used
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

                -- Ensure unique chunks per episode
                UNIQUE(episode_id, chunk_index)
            );

            -- Create indexes for efficient querying
            CREATE INDEX IF NOT EXISTS idx_episode_embeddings_episode_id
                ON episode_embeddings(episode_id);

            CREATE INDEX IF NOT EXISTS idx_episode_embeddings_chunk_index
                ON episode_embeddings(episode_id, chunk_index);

            -- Create HNSW index for vector similarity search
            CREATE INDEX IF NOT EXISTS idx_episode_embeddings_vector_hnsw
                ON episode_embeddings USING hnsw (embedding vector_cosine_ops);

            -- Add comment explaining the table
            COMMENT ON TABLE episode_embeddings IS
                'Stores chunked embeddings for episodes to enable semantic search without truncation';

            COMMENT ON COLUMN episode_embeddings.chunk_index IS
                'Sequential index of chunk within episode, starting from 0';

            COMMENT ON COLUMN episode_embeddings.chunk_text IS
                'The actual text content that was embedded in this chunk';

            COMMENT ON COLUMN episode_embeddings.chunk_tokens IS
                'Token count for this chunk, useful for managing API limits';
        """)

        logger.info("Created episode_embeddings table successfully")

        # Create update trigger for updated_at
        cur.execute("""
            CREATE OR REPLACE FUNCTION update_episode_embeddings_updated_at()
            RETURNS TRIGGER AS $$
            BEGIN
                NEW.updated_at = CURRENT_TIMESTAMP;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trigger_update_episode_embeddings_updated_at
                ON episode_embeddings;

            CREATE TRIGGER trigger_update_episode_embeddings_updated_at
                BEFORE UPDATE ON episode_embeddings
                FOR EACH ROW
                EXECUTE FUNCTION update_episode_embeddings_updated_at();
        """)

        logger.info("Created updated_at trigger for episode_embeddings")

    conn.commit()

def migrate_existing_embeddings(conn, batch_size: int = 100):
    """
    Migrate existing embeddings from episodes table to episode_embeddings table.
    This preserves the existing single embeddings as chunk_index=0.
    """

    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        # Count episodes with embeddings
        cur.execute("""
            SELECT COUNT(*) as count
            FROM episodes
            WHERE embedding IS NOT NULL
        """)
        total = cur.fetchone()['count']

        if total == 0:
            logger.info("No existing embeddings to migrate")
            return

        logger.info(f"Found {total} episodes with embeddings to migrate")

        # Process in batches
        offset = 0
        migrated = 0

        while offset < total:
            # Get batch of episodes with embeddings
            cur.execute("""
                SELECT
                    episode_id,
                    title,
                    embedding,
                    ai_episode_summary
                FROM episodes
                WHERE embedding IS NOT NULL
                ORDER BY episode_id
                LIMIT %s OFFSET %s
            """, (batch_size, offset))

            episodes = cur.fetchall()

            for episode in episodes:
                try:
                    # Check if already migrated
                    cur.execute("""
                        SELECT COUNT(*) as count
                        FROM episode_embeddings
                        WHERE episode_id = %s
                    """, (episode['episode_id'],))

                    if cur.fetchone()['count'] > 0:
                        logger.debug(f"Episode {episode['episode_id']} already migrated, skipping")
                        continue

                    # Prepare chunk text (what was originally embedded)
                    chunk_text = f"Title: {episode['title']}"
                    if episode['ai_episode_summary']:
                        chunk_text += f"\nSummary: {episode['ai_episode_summary']}"

                    # Insert into episode_embeddings
                    cur.execute("""
                        INSERT INTO episode_embeddings (
                            episode_id,
                            chunk_index,
                            chunk_text,
                            embedding,
                            embedding_model,
                            created_at
                        ) VALUES (
                            %s, %s, %s, %s, %s, CURRENT_TIMESTAMP
                        )
                        ON CONFLICT (episode_id, chunk_index) DO NOTHING
                    """, (
                        episode['episode_id'],
                        0,  # Original embedding as first chunk
                        chunk_text[:5000],  # Limit stored text to 5000 chars
                        episode['embedding'],
                        'text-embedding-ada-002'  # Default model
                    ))

                    migrated += 1

                except Exception as e:
                    logger.error(f"Error migrating episode {episode['episode_id']}: {e}")
                    continue

            conn.commit()
            offset += batch_size
            logger.info(f"Migrated {migrated}/{total} embeddings...")

        logger.info(f"Successfully migrated {migrated} embeddings to episode_embeddings table")

def add_embedding_status_to_episodes(conn):
    """Add columns to track embedding status in episodes table."""

    with conn.cursor() as cur:
        # Add status columns
        cur.execute("""
            ALTER TABLE episodes
            ADD COLUMN IF NOT EXISTS has_chunked_embeddings BOOLEAN DEFAULT FALSE;

            ALTER TABLE episodes
            ADD COLUMN IF NOT EXISTS embedding_chunks_count INTEGER DEFAULT 0;

            ALTER TABLE episodes
            ADD COLUMN IF NOT EXISTS embedding_last_updated TIMESTAMPTZ;

            -- Create index for finding episodes needing embeddings
            CREATE INDEX IF NOT EXISTS idx_episodes_needs_embeddings
                ON episodes(has_chunked_embeddings)
                WHERE has_chunked_embeddings = FALSE
                AND (transcript IS NOT NULL OR ai_episode_summary IS NOT NULL);

            COMMENT ON COLUMN episodes.has_chunked_embeddings IS
                'Whether this episode has chunked embeddings in episode_embeddings table';

            COMMENT ON COLUMN episodes.embedding_chunks_count IS
                'Number of embedding chunks for this episode';

            COMMENT ON COLUMN episodes.embedding_last_updated IS
                'When embeddings were last generated or updated';
        """)

        # Update status for episodes that have been migrated
        cur.execute("""
            UPDATE episodes e
            SET
                has_chunked_embeddings = TRUE,
                embedding_chunks_count = (
                    SELECT COUNT(*)
                    FROM episode_embeddings ee
                    WHERE ee.episode_id = e.episode_id
                ),
                embedding_last_updated = (
                    SELECT MAX(created_at)
                    FROM episode_embeddings ee
                    WHERE ee.episode_id = e.episode_id
                )
            WHERE EXISTS (
                SELECT 1
                FROM episode_embeddings ee
                WHERE ee.episode_id = e.episode_id
            );
        """)

        logger.info("Added embedding status columns to episodes table")

    conn.commit()

def main():
    """Run the migration."""
    try:
        conn = get_db_connection()

        # Step 1: Create the new table
        logger.info("Step 1: Creating episode_embeddings table...")
        create_episode_embeddings_table(conn)

        # Step 2: Migrate existing embeddings
        logger.info("Step 2: Migrating existing embeddings...")
        migrate_existing_embeddings(conn)

        # Step 3: Add status tracking to episodes table
        logger.info("Step 3: Adding embedding status columns...")
        add_embedding_status_to_episodes(conn)

        logger.info("Migration completed successfully!")

    except Exception as e:
        logger.error(f"Migration failed: {e}")
        raise
    finally:
        if conn:
            conn.close()

if __name__ == "__main__":
    main()