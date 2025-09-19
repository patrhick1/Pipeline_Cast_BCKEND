"""
Add guest_contacts JSONB column to episodes table for storing guest contact information.
"""

import psycopg2
import os
from dotenv import load_dotenv

load_dotenv()


def get_db_connection():
    """Establishes a connection to the PostgreSQL database."""
    return psycopg2.connect(
        dbname=os.environ.get("PGDATABASE"),
        user=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST"),
        port=os.environ.get("PGPORT")
    )


def add_guest_contacts_column(conn):
    """Add guest_contacts JSONB column to episodes table."""

    cursor = conn.cursor()

    # Add the new column
    cursor.execute("""
        ALTER TABLE episodes
        ADD COLUMN IF NOT EXISTS guest_contacts JSONB DEFAULT '[]'::jsonb;
    """)

    # Add a GIN index for efficient JSON queries
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_episodes_guest_contacts
        ON episodes USING gin (guest_contacts);
    """)

    # Add functional index for searching by guest name
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_episodes_guest_names_extracted
        ON episodes ((guest_contacts->>'name'))
        WHERE guest_contacts IS NOT NULL;
    """)

    # Add comment for documentation
    cursor.execute("""
        COMMENT ON COLUMN episodes.guest_contacts IS
        'JSON array of guest contact information. Each element contains:
        {
            "name": "Guest Name",
            "linkedin_url": "https://linkedin.com/in/...",
            "twitter_url": "https://twitter.com/...",
            "website": "https://...",
            "email": "email@example.com",
            "company": "Company Name",
            "title": "Professional Title",
            "confidence": 0.9,
            "source": "tavily_search",
            "enriched_at": "2024-01-01T00:00:00Z"
        }';
    """)

    conn.commit()
    print("Added guest_contacts column to episodes table")
    print("Created JSON indexes for efficient querying")
    print("Migration completed successfully")


def rollback(conn):
    """Rollback the migration."""
    cursor = conn.cursor()

    cursor.execute("""
        DROP INDEX IF EXISTS idx_episodes_guest_contacts;
        DROP INDEX IF EXISTS idx_episodes_guest_names_extracted;
        ALTER TABLE episodes DROP COLUMN IF EXISTS guest_contacts;
    """)

    conn.commit()
    print("Rollback completed successfully")


def main():
    """Run the migration."""
    conn = get_db_connection()

    try:
        add_guest_contacts_column(conn)

        # Show sample query examples
        print("\n=== Sample Queries You Can Now Run ===")
        print("""
-- Find all episodes with LinkedIn profiles for guests:
SELECT episode_id, title, guest_contacts
FROM episodes
WHERE guest_contacts @> '[{"linkedin_url": ""}]'
AND guest_contacts::text != '[]';

-- Find guests from specific companies:
SELECT episode_id, title,
       jsonb_array_elements(guest_contacts)->>'name' as guest_name,
       jsonb_array_elements(guest_contacts)->>'company' as company
FROM episodes
WHERE guest_contacts @> '[{"company": ""}]';

-- Get high-confidence guest contacts:
SELECT episode_id, title, guest_contacts
FROM episodes
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(guest_contacts) AS guest
    WHERE (guest->>'confidence')::float >= 0.8
);
        """)

    except Exception as e:
        print(f"Error: {e}")
        print("Rolling back...")
        rollback(conn)
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()