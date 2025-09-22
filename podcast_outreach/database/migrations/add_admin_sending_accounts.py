"""
Migration to add admin_sending_accounts table for shared email sending.
This table manages a pool of Nylas email accounts used by admins/staff
to send pitches on behalf of paid_premium clients.
"""

import psycopg2
from psycopg2 import sql
import logging
from podcast_outreach.database.schema import get_db_connection

logger = logging.getLogger(__name__)

def run_migration():
    """Create admin_sending_accounts table and related indexes."""
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Create the admin_sending_accounts table
        create_table_sql = """
        CREATE TABLE IF NOT EXISTS admin_sending_accounts (
            id SERIAL PRIMARY KEY,
            email_address VARCHAR(255) UNIQUE NOT NULL,
            sending_name VARCHAR(255) NOT NULL,
            nylas_grant_id VARCHAR(255) UNIQUE NOT NULL,
            is_active BOOLEAN DEFAULT TRUE,
            daily_send_limit INTEGER DEFAULT 25,
            sends_today INTEGER DEFAULT 0,
            last_used_at TIMESTAMPTZ,
            last_reset_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

            -- Additional metadata fields
            notes TEXT,
            provider_info JSONB DEFAULT '{}'::jsonb
        );
        """
        cursor.execute(create_table_sql)
        logger.info("Created admin_sending_accounts table")

        # Create indexes for efficient querying
        indexes = [
            """CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_active
               ON admin_sending_accounts(is_active)
               WHERE is_active = TRUE""",

            """CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_usage
               ON admin_sending_accounts(sends_today, daily_send_limit, is_active)
               WHERE is_active = TRUE""",

            """CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_last_used
               ON admin_sending_accounts(last_used_at)
               WHERE is_active = TRUE""",

            """CREATE INDEX IF NOT EXISTS idx_admin_sending_accounts_reset
               ON admin_sending_accounts(last_reset_at)"""
        ]

        for index_sql in indexes:
            cursor.execute(index_sql)
            logger.info(f"Created index: {index_sql.split('idx_')[1].split(' ')[0]}")

        # Create trigger to update the updated_at timestamp
        trigger_func_sql = """
        CREATE OR REPLACE FUNCTION update_admin_sending_accounts_updated_at()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = CURRENT_TIMESTAMP;
            RETURN NEW;
        END;
        $$ language 'plpgsql';
        """
        cursor.execute(trigger_func_sql)

        trigger_sql = """
        DROP TRIGGER IF EXISTS trigger_update_admin_sending_accounts_updated_at
            ON admin_sending_accounts;
        CREATE TRIGGER trigger_update_admin_sending_accounts_updated_at
            BEFORE UPDATE ON admin_sending_accounts
            FOR EACH ROW
            EXECUTE FUNCTION update_admin_sending_accounts_updated_at();
        """
        cursor.execute(trigger_sql)
        logger.info("Created updated_at trigger for admin_sending_accounts")

        # Add comments for documentation
        comments = [
            ("TABLE", "admin_sending_accounts",
             "Manages shared Nylas email accounts for admin/staff pitch sending"),
            ("COLUMN", "admin_sending_accounts.email_address",
             "Email address of the shared sending account"),
            ("COLUMN", "admin_sending_accounts.sending_name",
             "Display name for email signature (e.g., 'PGL Outreach Team')"),
            ("COLUMN", "admin_sending_accounts.nylas_grant_id",
             "Nylas API grant ID for authentication"),
            ("COLUMN", "admin_sending_accounts.is_active",
             "Whether this account is available for sending"),
            ("COLUMN", "admin_sending_accounts.daily_send_limit",
             "Maximum emails this account can send per day"),
            ("COLUMN", "admin_sending_accounts.sends_today",
             "Number of emails sent today (reset daily)"),
            ("COLUMN", "admin_sending_accounts.last_used_at",
             "Last time this account was used for sending"),
            ("COLUMN", "admin_sending_accounts.last_reset_at",
             "Last time sends_today was reset to 0"),
            ("COLUMN", "admin_sending_accounts.provider_info",
             "JSON metadata about the email provider configuration")
        ]

        for obj_type, obj_name, comment in comments:
            if obj_type == "TABLE":
                comment_sql = sql.SQL("COMMENT ON TABLE {obj} IS %s").format(
                    obj=sql.Identifier(obj_name)
                )
            else:  # COLUMN
                parts = obj_name.split('.')
                comment_sql = sql.SQL("COMMENT ON COLUMN {table}.{column} IS %s").format(
                    table=sql.Identifier(parts[0]),
                    column=sql.Identifier(parts[1])
                )
            cursor.execute(comment_sql, (comment,))

        logger.info("Added documentation comments to admin_sending_accounts table")

        conn.commit()
        logger.info("Migration completed successfully: admin_sending_accounts table created")

    except psycopg2.Error as e:
        if conn:
            conn.rollback()
        logger.error(f"Database error during migration: {e}")
        raise
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Unexpected error during migration: {e}")
        raise
    finally:
        if conn:
            conn.close()

def rollback_migration():
    """Rollback the migration by dropping the admin_sending_accounts table."""
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Drop the table and all dependent objects
        cursor.execute("DROP TABLE IF EXISTS admin_sending_accounts CASCADE")

        # Drop the trigger function
        cursor.execute("DROP FUNCTION IF EXISTS update_admin_sending_accounts_updated_at() CASCADE")

        conn.commit()
        logger.info("Migration rolled back: admin_sending_accounts table dropped")

    except psycopg2.Error as e:
        if conn:
            conn.rollback()
        logger.error(f"Database error during rollback: {e}")
        raise
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Unexpected error during rollback: {e}")
        raise
    finally:
        if conn:
            conn.close()

if __name__ == "__main__":
    run_migration()