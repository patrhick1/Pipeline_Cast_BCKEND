"""
Database queries for managing admin sending accounts.
These accounts are used by admins/staff to send pitches on behalf of paid_premium clients.
"""

import logging
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone
import asyncio
from psycopg2.extras import RealDictCursor
from podcast_outreach.database.schema import get_db_connection

logger = logging.getLogger(__name__)

# ============= CREATE =============

async def create_admin_sending_account(account_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Create a new admin sending account.

    Args:
        account_data: Dictionary containing account details:
            - email_address: Email address of the account
            - sending_name: Display name for signatures
            - nylas_grant_id: Nylas API grant ID
            - daily_send_limit: (optional) Max sends per day, defaults to 25
            - notes: (optional) Any notes about the account

    Returns:
        The created account record or None if creation failed
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        insert_query = """
            INSERT INTO admin_sending_accounts
            (email_address, sending_name, nylas_grant_id, daily_send_limit, notes)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING *
        """

        cursor.execute(insert_query, (
            account_data.get('email_address'),
            account_data.get('sending_name'),
            account_data.get('nylas_grant_id'),
            account_data.get('daily_send_limit', 25),
            account_data.get('notes')
        ))

        result = cursor.fetchone()
        conn.commit()

        logger.info(f"Created admin sending account: {result['email_address']}")
        return dict(result) if result else None

    except Exception as e:
        logger.error(f"Error creating admin sending account: {e}")
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()

# ============= READ =============

async def get_all_admin_sending_accounts(include_inactive: bool = False) -> List[Dict[str, Any]]:
    """
    Get all admin sending accounts.

    Args:
        include_inactive: Whether to include inactive accounts

    Returns:
        List of account records
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        if include_inactive:
            query = """
                SELECT * FROM admin_sending_accounts
                ORDER BY email_address
            """
            cursor.execute(query)
        else:
            query = """
                SELECT * FROM admin_sending_accounts
                WHERE is_active = TRUE
                ORDER BY email_address
            """
            cursor.execute(query)

        results = cursor.fetchall()
        return [dict(row) for row in results]

    except Exception as e:
        logger.error(f"Error fetching admin sending accounts: {e}")
        return []
    finally:
        if conn:
            conn.close()

async def get_admin_sending_account_by_id(account_id: int) -> Optional[Dict[str, Any]]:
    """
    Get a specific admin sending account by ID.

    Args:
        account_id: The ID of the account

    Returns:
        Account record or None if not found
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        query = "SELECT * FROM admin_sending_accounts WHERE id = %s"
        cursor.execute(query, (account_id,))

        result = cursor.fetchone()
        return dict(result) if result else None

    except Exception as e:
        logger.error(f"Error fetching admin sending account {account_id}: {e}")
        return None
    finally:
        if conn:
            conn.close()

async def get_admin_sending_account_by_grant_id(grant_id: str) -> Optional[Dict[str, Any]]:
    """
    Get a specific admin sending account by Nylas grant ID.

    Args:
        grant_id: The Nylas grant ID of the account

    Returns:
        Account record or None if not found
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        query = "SELECT * FROM admin_sending_accounts WHERE nylas_grant_id = %s"
        cursor.execute(query, (grant_id,))

        result = cursor.fetchone()
        return dict(result) if result else None

    except Exception as e:
        logger.error(f"Error fetching admin sending account by grant_id {grant_id}: {e}")
        return None
    finally:
        if conn:
            conn.close()

async def get_available_admin_sending_account() -> Optional[Dict[str, Any]]:
    """
    Get an available admin sending account for sending.
    Implements rotation using least recently used strategy.
    Automatically resets daily counters if needed.

    Returns:
        Available account record or None if no account is available
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        # First, reset counters for accounts where last_reset was more than 24 hours ago
        reset_query = """
            UPDATE admin_sending_accounts
            SET sends_today = 0,
                last_reset_at = CURRENT_TIMESTAMP
            WHERE is_active = TRUE
                AND last_reset_at < CURRENT_TIMESTAMP - INTERVAL '24 hours'
        """
        cursor.execute(reset_query)
        conn.commit()  # Commit the reset

        # Get the least recently used account that has capacity
        select_query = """
            SELECT * FROM admin_sending_accounts
            WHERE is_active = TRUE
                AND sends_today < daily_send_limit
            ORDER BY last_used_at ASC NULLS FIRST
            LIMIT 1
        """
        cursor.execute(select_query)

        account = cursor.fetchone()

        if account:
            logger.info(f"Selected admin sending account: {account['email_address']} "
                       f"(sends today: {account['sends_today']}/{account['daily_send_limit']})")
            return dict(account)
        else:
            logger.warning("No available admin sending accounts with remaining capacity")
            return None

    except Exception as e:
        logger.error(f"Error getting available admin sending account: {e}")
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()


async def get_admin_account_by_grant_id(grant_id: str) -> Optional[Dict[str, Any]]:
    """
    Get admin sending account by its Nylas grant ID.

    NOTE: This function does NOT filter by is_active status because it's used
    for follow-up pitches that need to maintain thread consistency by using
    the same sender email as the parent pitch, even if that account is now inactive.

    Only get_available_admin_sending_account() should filter by is_active for
    selecting accounts for NEW initial pitches.

    Args:
        grant_id: The Nylas grant ID to look up

    Returns:
        Admin account record or None if not found (regardless of is_active status)
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        query = """
            SELECT * FROM admin_sending_accounts
            WHERE nylas_grant_id = %s
            LIMIT 1
        """
        cursor.execute(query, (grant_id,))

        account = cursor.fetchone()

        if account:
            return dict(account)
        else:
            return None

    except Exception as e:
        logger.error(f"Error getting admin account by grant_id {grant_id}: {e}")
        return None
    finally:
        if conn:
            conn.close()


async def get_all_admin_accounts() -> List[Dict[str, Any]]:
    """
    Get all admin sending accounts.

    Returns:
        List of all admin accounts
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        query = """
            SELECT * FROM admin_sending_accounts
            ORDER BY email_address
        """
        cursor.execute(query)

        results = cursor.fetchall()
        return [dict(r) for r in results] if results else []

    except Exception as e:
        logger.error(f"Error getting all admin accounts: {e}")
        return []
    finally:
        if conn:
            conn.close()


async def get_active_admin_accounts() -> List[Dict[str, Any]]:
    """
    Get only active admin sending accounts.

    Returns:
        List of active admin accounts
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        query = """
            SELECT * FROM admin_sending_accounts
            WHERE is_active = true
            ORDER BY email_address
        """
        cursor.execute(query)

        results = cursor.fetchall()
        return [dict(r) for r in results] if results else []

    except Exception as e:
        logger.error(f"Error getting active admin accounts: {e}")
        return []
    finally:
        if conn:
            conn.close()

# ============= UPDATE =============

async def increment_send_count(account_id: int) -> bool:
    """
    Increment the sends_today counter for an admin account.
    Also updates last_used_at timestamp.

    Args:
        account_id: The ID of the account

    Returns:
        True if successful, False otherwise
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        update_query = """
            UPDATE admin_sending_accounts
            SET
                sends_today = sends_today + 1,
                last_used_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            RETURNING id
        """

        cursor.execute(update_query, (account_id,))
        result = cursor.fetchone()
        conn.commit()

        return result is not None

    except Exception as e:
        logger.error(f"Error incrementing send count for account {account_id}: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


async def update_admin_sending_account(account_id: int, update_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Update an admin sending account.

    Args:
        account_id: The ID of the account to update
        update_data: Dictionary of fields to update

    Returns:
        Updated account record or None if update failed
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        # Build dynamic update query
        update_fields = []
        values = []

        allowed_fields = [
            'email_address', 'sending_name', 'nylas_grant_id',
            'is_active', 'daily_send_limit', 'notes'
        ]

        for field in allowed_fields:
            if field in update_data:
                update_fields.append(f"{field} = %s")
                values.append(update_data[field])

        if not update_fields:
            logger.warning(f"No valid fields to update for account {account_id}")
            return None

        values.append(account_id)
        update_query = f"""
            UPDATE admin_sending_accounts
            SET {', '.join(update_fields)}
            WHERE id = %s
            RETURNING *
        """

        cursor.execute(update_query, values)
        result = cursor.fetchone()
        conn.commit()

        if result:
            logger.info(f"Updated admin sending account {account_id}")
            return dict(result)
        else:
            logger.warning(f"Admin sending account {account_id} not found")
            return None

    except Exception as e:
        logger.error(f"Error updating admin sending account {account_id}: {e}")
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()

async def reset_daily_send_counts() -> int:
    """
    Reset daily send counts for all accounts where last reset was > 24 hours ago.
    This can be called manually or by a scheduled job.

    Returns:
        Number of accounts reset
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor()

        reset_query = """
            UPDATE admin_sending_accounts
            SET sends_today = 0,
                last_reset_at = CURRENT_TIMESTAMP
            WHERE last_reset_at < CURRENT_TIMESTAMP - INTERVAL '24 hours'
            RETURNING id
        """
        cursor.execute(reset_query)

        reset_count = cursor.rowcount
        conn.commit()

        logger.info(f"Reset daily send counts for {reset_count} accounts")
        return reset_count

    except Exception as e:
        logger.error(f"Error resetting daily send counts: {e}")
        if conn:
            conn.rollback()
        return 0
    finally:
        if conn:
            conn.close()

async def record_admin_account_send(account_id: int) -> bool:
    """
    Record that an email was sent using this account.
    Updates sends_today and last_used_at.

    Args:
        account_id: The ID of the account that sent the email

    Returns:
        True if successful, False otherwise
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor()

        update_query = """
            UPDATE admin_sending_accounts
            SET sends_today = sends_today + 1,
                last_used_at = CURRENT_TIMESTAMP
            WHERE id = %s
        """
        cursor.execute(update_query, (account_id,))

        conn.commit()
        return True

    except Exception as e:
        logger.error(f"Error recording send for account {account_id}: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()

# ============= DELETE =============

async def delete_admin_sending_account(account_id: int) -> bool:
    """
    Delete an admin sending account.

    Args:
        account_id: The ID of the account to delete

    Returns:
        True if deleted, False otherwise
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor()

        delete_query = "DELETE FROM admin_sending_accounts WHERE id = %s"
        cursor.execute(delete_query, (account_id,))

        deleted = cursor.rowcount > 0
        conn.commit()

        if deleted:
            logger.info(f"Deleted admin sending account {account_id}")
        else:
            logger.warning(f"Admin sending account {account_id} not found for deletion")

        return deleted

    except Exception as e:
        logger.error(f"Error deleting admin sending account {account_id}: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()

# ============= STATISTICS =============

async def get_admin_sending_statistics() -> Dict[str, Any]:
    """
    Get statistics about admin sending accounts.

    Returns:
        Dictionary with statistics about account usage
    """
    try:
        conn = await asyncio.to_thread(get_db_connection)
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        stats_query = """
            SELECT
                COUNT(*) as total_accounts,
                COUNT(*) FILTER (WHERE is_active = TRUE) as active_accounts,
                SUM(sends_today) FILTER (WHERE is_active = TRUE) as total_sends_today,
                SUM(daily_send_limit) FILTER (WHERE is_active = TRUE) as total_daily_capacity,
                AVG(sends_today) FILTER (WHERE is_active = TRUE) as avg_sends_today,
                MAX(last_used_at) as most_recent_send
            FROM admin_sending_accounts
        """
        cursor.execute(stats_query)

        stats = cursor.fetchone()

        # Get accounts at or near limit
        limit_query = """
            SELECT COUNT(*) as accounts_near_limit
            FROM admin_sending_accounts
            WHERE is_active = TRUE
                AND sends_today >= (daily_send_limit * 0.8)
        """
        cursor.execute(limit_query)
        near_limit = cursor.fetchone()

        result = dict(stats) if stats else {}
        result['accounts_near_limit'] = near_limit['accounts_near_limit'] if near_limit else 0

        return result

    except Exception as e:
        logger.error(f"Error getting admin sending statistics: {e}")
        return {}
    finally:
        if conn:
            conn.close()