"""Campaign email accounts database queries with rotation logic."""
from typing import Dict, Any, Optional
import uuid

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool

logger = get_logger(__name__)


async def get_available_campaign_account(campaign_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """
    Get an available campaign email account for sending using LRU rotation.
    Mirrors admin_sending_accounts rotation logic.

    Process:
    1. Reset daily counters if >24 hours since last_daily_reset
    2. Select least recently used account with remaining capacity
    3. Filter: is_active=true AND current_daily_sends < daily_send_limit

    Args:
        campaign_id: Campaign UUID

    Returns:
        Available account record (dict) or None if no account available
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # First, reset counters for accounts where last_daily_reset was more than 24 hours ago
            reset_query = """
                UPDATE campaign_email_accounts
                SET current_daily_sends = 0,
                    last_daily_reset = CURRENT_DATE
                WHERE campaign_id = $1
                    AND is_active = TRUE
                    AND (last_daily_reset IS NULL OR last_daily_reset < CURRENT_DATE)
            """
            await conn.execute(reset_query, campaign_id)

            # Get the least recently used account that has capacity
            select_query = """
                SELECT *
                FROM campaign_email_accounts
                WHERE campaign_id = $1
                    AND is_active = TRUE
                    AND current_daily_sends < daily_send_limit
                    AND nylas_grant_id IS NOT NULL
                ORDER BY last_used_at ASC NULLS FIRST, rotation_weight DESC
                LIMIT 1
            """
            row = await conn.fetchrow(select_query, campaign_id)

            if row:
                account = dict(row)
                logger.info(f"Selected campaign account: {account['email_address']} "
                           f"(sends today: {account['current_daily_sends']}/{account['daily_send_limit']})")
                return account
            else:
                logger.warning(f"No available campaign email accounts with remaining capacity for campaign {campaign_id}")
                return None

        except Exception as e:
            logger.exception(f"Error getting available campaign account for {campaign_id}: {e}")
            return None


async def get_campaign_account_by_grant_id(
    campaign_id: uuid.UUID,
    grant_id: str,
    include_inactive: bool = False
) -> Optional[Dict[str, Any]]:
    """
    Get campaign email account by its Nylas grant ID.

    Args:
        campaign_id: Campaign UUID
        grant_id: Nylas grant ID to lookup
        include_inactive: If True, returns account even if is_active=false
                          (needed for follow-up thread consistency)

    Returns:
        Account dict or None

    Note: When include_inactive=True, this allows follow-up emails to maintain
    thread consistency even if the account has been deactivated.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            if include_inactive:
                query = """
                    SELECT *
                    FROM campaign_email_accounts
                    WHERE campaign_id = $1
                        AND nylas_grant_id = $2
                    LIMIT 1
                """
            else:
                query = """
                    SELECT *
                    FROM campaign_email_accounts
                    WHERE campaign_id = $1
                        AND nylas_grant_id = $2
                        AND is_active = TRUE
                    LIMIT 1
                """

            row = await conn.fetchrow(query, campaign_id, grant_id)

            if row:
                return dict(row)
            return None

        except Exception as e:
            logger.exception(f"Error fetching campaign account by grant_id {grant_id}: {e}")
            return None


async def increment_campaign_account_usage(campaign_id: uuid.UUID, grant_id: str) -> bool:
    """
    Increment usage counters after a successful email send.

    Updates:
    - current_daily_sends += 1
    - last_used_at = NOW()
    - total_sent += 1

    Args:
        campaign_id: Campaign UUID
        grant_id: Nylas grant ID of the account that was used

    Returns:
        True if update successful, False otherwise
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            query = """
                UPDATE campaign_email_accounts
                SET current_daily_sends = current_daily_sends + 1,
                    last_used_at = CURRENT_TIMESTAMP,
                    total_sent = total_sent + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE campaign_id = $1
                    AND nylas_grant_id = $2
            """
            result = await conn.execute(query, campaign_id, grant_id)

            # Check if row was updated
            rows_affected = int(result.split()[-1]) if result else 0

            if rows_affected > 0:
                logger.debug(f"Incremented usage for campaign account {grant_id}")
                return True
            else:
                logger.warning(f"No campaign account found to increment usage for grant_id {grant_id}")
                return False

        except Exception as e:
            logger.exception(f"Error incrementing campaign account usage: {e}")
            return False


async def reset_campaign_account_daily_counters() -> int:
    """
    Reset daily send counters for all accounts where last_daily_reset is not today.

    This function should be called:
    - By a scheduled job (e.g., hourly or daily)
    - Before account selection (handled automatically by get_available_campaign_account)

    Returns:
        Number of accounts reset
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            query = """
                UPDATE campaign_email_accounts
                SET current_daily_sends = 0,
                    last_daily_reset = CURRENT_DATE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE is_active = TRUE
                    AND (last_daily_reset IS NULL OR last_daily_reset < CURRENT_DATE)
            """
            result = await conn.execute(query)

            # Extract number of rows affected
            rows_affected = int(result.split()[-1]) if result else 0

            if rows_affected > 0:
                logger.info(f"Reset daily counters for {rows_affected} campaign email accounts")

            return rows_affected

        except Exception as e:
            logger.exception(f"Error resetting campaign account daily counters: {e}")
            return 0


async def get_all_campaign_accounts(campaign_id: uuid.UUID, active_only: bool = True) -> list[Dict[str, Any]]:
    """
    Get all email accounts for a campaign.

    Args:
        campaign_id: Campaign UUID
        active_only: If True, only return active accounts

    Returns:
        List of account dicts
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            if active_only:
                query = """
                    SELECT *
                    FROM campaign_email_accounts
                    WHERE campaign_id = $1
                        AND is_active = TRUE
                    ORDER BY is_primary DESC, last_used_at ASC NULLS LAST
                """
            else:
                query = """
                    SELECT *
                    FROM campaign_email_accounts
                    WHERE campaign_id = $1
                    ORDER BY is_primary DESC, is_active DESC, last_used_at ASC NULLS LAST
                """

            rows = await conn.fetch(query, campaign_id)
            return [dict(row) for row in rows]

        except Exception as e:
            logger.exception(f"Error fetching campaign accounts for {campaign_id}: {e}")
            return []


async def update_campaign_account_metrics(
    campaign_id: uuid.UUID,
    grant_id: str,
    opened: bool = False,
    replied: bool = False,
    bounced: bool = False
) -> bool:
    """
    Update engagement metrics for a campaign email account.

    Args:
        campaign_id: Campaign UUID
        grant_id: Nylas grant ID
        opened: Increment total_opens if True
        replied: Increment total_replies if True
        bounced: Increment total_bounces if True

    Returns:
        True if update successful
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Build dynamic query based on which metrics to increment
            increments = []
            if opened:
                increments.append("total_opens = total_opens + 1")
            if replied:
                increments.append("total_replies = total_replies + 1")
            if bounced:
                increments.append("total_bounces = total_bounces + 1")

            if not increments:
                return True  # Nothing to update

            query = f"""
                UPDATE campaign_email_accounts
                SET {', '.join(increments)},
                    updated_at = CURRENT_TIMESTAMP
                WHERE campaign_id = $1
                    AND nylas_grant_id = $2
            """

            result = await conn.execute(query, campaign_id, grant_id)
            rows_affected = int(result.split()[-1]) if result else 0

            return rows_affected > 0

        except Exception as e:
            logger.exception(f"Error updating campaign account metrics: {e}")
            return False
