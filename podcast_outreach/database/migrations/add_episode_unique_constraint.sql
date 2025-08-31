-- Migration: Add unique constraint to prevent duplicate episodes
-- This ensures that for each media (podcast), we cannot have duplicate episodes
-- with the same title and publish_date, regardless of source_api changes

-- First, let's identify and clean up any existing duplicates
-- We'll keep the episode with the most data (transcript, analysis, etc.)

-- Create a temporary table to track duplicates
CREATE TEMP TABLE duplicate_episodes AS
WITH duplicates AS (
    SELECT 
        media_id,
        title,
        publish_date,
        COUNT(*) as duplicate_count,
        array_agg(episode_id ORDER BY 
            CASE WHEN transcript IS NOT NULL THEN 1 ELSE 0 END DESC,
            CASE WHEN ai_episode_summary IS NOT NULL THEN 1 ELSE 0 END DESC,
            CASE WHEN embedding IS NOT NULL THEN 1 ELSE 0 END DESC,
            created_at ASC
        ) as episode_ids
    FROM episodes
    WHERE title IS NOT NULL 
      AND publish_date IS NOT NULL
    GROUP BY media_id, title, publish_date
    HAVING COUNT(*) > 1
)
SELECT * FROM duplicates;

-- Log the duplicates we found
DO $$
DECLARE
    dup_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO dup_count FROM duplicate_episodes;
    IF dup_count > 0 THEN
        RAISE NOTICE 'Found % sets of duplicate episodes that will be cleaned up', dup_count;
    ELSE
        RAISE NOTICE 'No duplicate episodes found';
    END IF;
END $$;

-- Delete duplicate episodes, keeping only the first one (with most data)
DELETE FROM episodes
WHERE episode_id IN (
    SELECT unnest(episode_ids[2:])  -- Keep first, delete rest
    FROM duplicate_episodes
);

-- Now add the unique constraint
-- Using NULLS NOT DISTINCT to handle NULL values properly (PostgreSQL 15+)
-- For older versions, we'll use a unique index instead
DO $$
BEGIN
    -- Try to create constraint for PostgreSQL 15+
    BEGIN
        ALTER TABLE episodes
        ADD CONSTRAINT unique_episode_per_media_title_date 
        UNIQUE NULLS NOT DISTINCT (media_id, title, publish_date);
        RAISE NOTICE 'Added unique constraint with NULLS NOT DISTINCT';
    EXCEPTION
        WHEN syntax_error THEN
            -- Fallback for older PostgreSQL versions
            -- Create a unique index that treats NULLs as distinct
            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_episode_per_media_title_date
            ON episodes (media_id, title, publish_date)
            WHERE title IS NOT NULL AND publish_date IS NOT NULL;
            RAISE NOTICE 'Added unique index for non-null values (PostgreSQL < 15)';
    END;
END $$;

-- Add an index to speed up lookups by title and date
CREATE INDEX IF NOT EXISTS idx_episodes_title_date 
ON episodes (media_id, title, publish_date);

-- Log completion
DO $$
BEGIN
    RAISE NOTICE 'Migration completed successfully. Episodes are now unique by (media_id, title, publish_date)';
END $$;