"""
Migration to add inbox-specific fields to email_messages table
Part of the unified email system implementation
"""

import logging
from podcast_outreach.database.schema import get_db_connection, execute_sql

logger = logging.getLogger(__name__)

def upgrade():
    """Add inbox-specific fields to email_messages table for unified email system"""
    conn = get_db_connection()
    
    try:
        # Add folder field for email organization
        alter_folder = """
        ALTER TABLE email_messages 
        ADD COLUMN IF NOT EXISTS folder VARCHAR(50) DEFAULT 'inbox';
        """
        execute_sql(conn, alter_folder)
        logger.info("Added folder column to email_messages")
        
        # Add starred field for marking important emails
        alter_starred = """
        ALTER TABLE email_messages 
        ADD COLUMN IF NOT EXISTS starred BOOLEAN DEFAULT FALSE;
        """
        execute_sql(conn, alter_starred)
        logger.info("Added starred column to email_messages")
        
        # Add unread field for tracking read status
        alter_unread = """
        ALTER TABLE email_messages 
        ADD COLUMN IF NOT EXISTS unread BOOLEAN DEFAULT TRUE;
        """
        execute_sql(conn, alter_unread)
        logger.info("Added unread column to email_messages")
        
        # Add labels field for categorization
        alter_labels = """
        ALTER TABLE email_messages 
        ADD COLUMN IF NOT EXISTS labels TEXT[];
        """
        execute_sql(conn, alter_labels)
        logger.info("Added labels column to email_messages")
        
        # Add grant_id field for multi-account support
        alter_grant = """
        ALTER TABLE email_messages 
        ADD COLUMN IF NOT EXISTS grant_id VARCHAR(255);
        """
        execute_sql(conn, alter_grant)
        logger.info("Added grant_id column to email_messages")
        
        # Update existing messages to set folder based on direction
        update_folders = """
        UPDATE email_messages 
        SET folder = CASE 
            WHEN direction = 'outbound' THEN 'sent'
            WHEN direction = 'inbound' THEN 'inbox'
            ELSE 'inbox'
        END
        WHERE folder IS NULL OR folder = 'inbox';
        """
        execute_sql(conn, update_folders)
        logger.info("Updated folder values based on message direction")
        
        # Create indexes for better query performance
        create_indexes = """
        CREATE INDEX IF NOT EXISTS idx_email_messages_folder 
        ON email_messages(folder);
        
        CREATE INDEX IF NOT EXISTS idx_email_messages_unread 
        ON email_messages(unread) WHERE unread = true;
        
        CREATE INDEX IF NOT EXISTS idx_email_messages_starred 
        ON email_messages(starred) WHERE starred = true;
        
        CREATE INDEX IF NOT EXISTS idx_email_messages_grant_id 
        ON email_messages(grant_id);
        """
        execute_sql(conn, create_indexes)
        logger.info("Created indexes for inbox fields")
        
        conn.commit()
        logger.info("Inbox fields migration completed successfully")
        
    except Exception as e:
        conn.rollback()
        logger.error(f"Migration failed: {e}")
        raise
    finally:
        conn.close()


def downgrade():
    """Remove inbox-specific fields from email_messages table"""
    conn = get_db_connection()
    
    try:
        # Drop indexes first
        drop_indexes = """
        DROP INDEX IF EXISTS idx_email_messages_folder;
        DROP INDEX IF EXISTS idx_email_messages_unread;
        DROP INDEX IF EXISTS idx_email_messages_starred;
        DROP INDEX IF EXISTS idx_email_messages_grant_id;
        """
        execute_sql(conn, drop_indexes)
        
        # Remove columns
        remove_columns = """
        ALTER TABLE email_messages 
        DROP COLUMN IF EXISTS folder,
        DROP COLUMN IF EXISTS starred,
        DROP COLUMN IF EXISTS unread,
        DROP COLUMN IF EXISTS labels,
        DROP COLUMN IF EXISTS grant_id;
        """
        execute_sql(conn, remove_columns)
        
        conn.commit()
        logger.info("Inbox fields migration rolled back successfully")
        
    except Exception as e:
        conn.rollback()
        logger.error(f"Rollback failed: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "downgrade":
        downgrade()
    else:
        upgrade()