# podcast_outreach/services/scheduler/smart_sender.py

import logging
from datetime import datetime, time, timezone, timedelta
import asyncio
import random

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import admin_global_settings as settings_queries
from podcast_outreach.database.queries import admin_sending_accounts as admin_account_queries
from podcast_outreach.database.queries import campaign_email_accounts as cea_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.services.pitches.sender_v2 import PitchSenderServiceV2
from podcast_outreach.config import IS_PRODUCTION

logger = logging.getLogger(__name__)

DAILY_SEND_LIMIT = 25
MAX_PITCHES_PER_CYCLE = 3  # Ensures fair distribution across campaigns
MAX_RETRY_ATTEMPTS = 3
# Retry delays in minutes: 1 min, 5 min, 15 min
RETRY_DELAYS = [1, 5, 15]

async def _get_admin_global_schedule():
    """
    Fetch the global admin schedule from the database.

    Returns a tuple of (days, start_time, end_time) where:
    - days: list of ints (0=Monday, 6=Sunday)
    - start_time: Python time object
    - end_time: Python time object

    Falls back to defaults if database query fails:
    - Monday-Friday (0-4)
    - 9 AM - 5 PM UTC
    """
    try:
        schedule = await settings_queries.get_smart_send_global_schedule()
        days = schedule.get('days', [0, 1, 2, 3, 4])
        start_time_str = schedule.get('start_time', '09:00')
        end_time_str = schedule.get('end_time', '17:00')

        # Parse time strings to time objects
        start_time = settings_queries.parse_time_string(start_time_str)
        end_time = settings_queries.parse_time_string(end_time_str)

        logger.debug(f"Loaded admin global schedule from database: days={days}, start={start_time}, end={end_time}")
        return (days, start_time, end_time)
    except Exception as e:
        # Fallback to defaults if database read fails
        logger.error(f"Error loading admin global schedule from database, using defaults: {e}")
        return ([0, 1, 2, 3, 4], time(9, 0), time(17, 0))

async def run_smart_send_for_campaigns():
    """
    A background task to automatically send pitches for campaigns with Smart Send enabled.

    Database connection is acquired and released for each campaign to prevent
    connection pool exhaustion when processing multiple campaigns.
    """
    # Only run in production
    if not IS_PRODUCTION:
        logger.info("Smart Send | Skipping - not in production mode")
        return

    logger.info("Smart Send | Running task...")
    pool = await get_db_pool()
    sender_service = PitchSenderServiceV2()

    # Get list of active campaigns first (quick query)
    # Includes:
    # 1. Paid_basic clients with smart_send_enabled = TRUE
    # 2. ALL paid_premium clients (DFY - automatically managed by admin)
    async with pool.acquire() as conn:
        active_campaigns = await conn.fetch("""
            SELECT c.*, cp.plan_type
            FROM campaigns c
            JOIN people p ON c.person_id = p.person_id
            JOIN client_profiles cp ON p.person_id = cp.person_id
            WHERE (
                -- Paid_basic clients with smart send enabled (self-service)
                (cp.plan_type = 'paid_basic' AND c.smart_send_enabled = TRUE)
                OR
                -- All paid_premium clients (DFY - auto-managed by admin)
                cp.plan_type = 'paid_premium'
            )
        """)

    if not active_campaigns:
        logger.info("Smart Send | No active campaigns found.")
        return

    logger.info(f"Smart Send | Found {len(active_campaigns)} active campaigns.")

    # Fetch admin global schedule once for all paid_premium campaigns
    admin_schedule_days, admin_start_time, admin_end_time = await _get_admin_global_schedule()

    # Process each campaign with its own database connection
    # This prevents connection pool exhaustion for long-running operations
    for campaign in active_campaigns:
        # Acquire a fresh connection for each campaign
        async with pool.acquire() as conn:
            campaign_id = campaign['campaign_id']
            plan_type = campaign.get('plan_type', 'paid_basic')  # Default to paid_basic if not set
            try:
                # 2. Check if the campaign should run now (day and time)
                now_utc = datetime.now(timezone.utc)
                if not await _is_within_schedule(campaign, now_utc, plan_type, admin_schedule_days, admin_start_time, admin_end_time):
                    logger.debug(f"Smart Send | Campaign {campaign_id} ({plan_type}) is outside its scheduled window. Skipping.")
                    continue

                # 3. Check the daily limit
                sent_today_query = "SELECT COUNT(*) FROM pitches WHERE campaign_id = $1 AND pitch_state = 'sent' AND send_ts >= current_date;"
                sent_count = await conn.fetchval(sent_today_query, campaign_id)

                remaining_quota = DAILY_SEND_LIMIT - (sent_count or 0)

                if remaining_quota <= 0:
                    logger.info(f"Smart Send | Campaign {campaign_id} has reached its daily limit of {DAILY_SEND_LIMIT}. Skipping.")
                    continue

                logger.info(f"Smart Send | Campaign {campaign_id} has a remaining quota of {remaining_quota} for today.")

                # ===== PRE-FLIGHT: CHECK ACCOUNT AVAILABILITY BEFORE CLAIMING PITCHES =====
                # This prevents destructive state changes when no sending accounts are available.
                # Without this check, pitches get marked as 'sending', fail due to no accounts,
                # and are permanently marked as 'send_failed', causing data loss.
                has_available_accounts = False
                account_check_details = []

                # Determine if this is a premium campaign
                person_id = campaign.get('person_id')
                is_premium = False

                if person_id:
                    client_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
                    is_premium = (client_profile and client_profile.get('plan_type') == 'paid_premium')

                if is_premium:
                    # Premium: ONLY use admin accounts (no fallback to campaign accounts)
                    admin_account = await admin_account_queries.get_available_admin_sending_account()
                    if admin_account:
                        has_available_accounts = True
                        account_check_details.append(f"admin account {admin_account['email_address']}")
                    # If no admin account available, has_available_accounts remains False
                    # Campaign will be skipped and retried next cycle
                else:
                    # Basic/Free: Check campaign accounts only
                    campaign_account = await cea_queries.get_available_campaign_account(campaign_id)
                    if campaign_account:
                        has_available_accounts = True
                        account_check_details.append(f"campaign account {campaign_account['email_address']}")

                if not has_available_accounts:
                    logger.warning(
                        f"Smart Send | Campaign {campaign_id} SKIPPED - no sending accounts available "
                        f"(all at daily capacity). Pitches remain in 'ready_to_send' state for next cycle. "
                        f"This prevents permanent failures due to temporary capacity limits."
                    )
                    continue  # Skip to next campaign without touching pitches

                logger.info(
                    f"Smart Send | Pre-flight check PASSED for campaign {campaign_id} - "
                    f"available: {', '.join(account_check_details)}"
                )
                # ===== END PRE-FLIGHT CHECK =====

                # 4. Atomically claim pitches to send (prevents race conditions)
                # This includes both new pitches (ready_to_send) and retry pitches (retry_pending)
                # Limit to max 3 pitches per cycle to ensure fair distribution across campaigns
                pitches_to_send = await conn.fetch(
                    """
                    UPDATE pitches
                    SET pitch_state = 'sending'
                    WHERE pitch_id IN (
                        SELECT pitch_id
                        FROM pitches
                        WHERE campaign_id = $1
                          AND (
                            pitch_state = 'ready_to_send'
                            OR (pitch_state = 'retry_pending' AND scheduled_send_at <= NOW())
                          )
                        ORDER BY created_at ASC
                        LIMIT $2
                        FOR UPDATE SKIP LOCKED
                    )
                    RETURNING *;
                    """,
                    campaign_id,
                    min(remaining_quota, MAX_PITCHES_PER_CYCLE)
                )

                if not pitches_to_send:
                    logger.info(f"Smart Send | No pitches in 'ready_to_send' or 'retry_pending' state for campaign {campaign_id}.")
                    continue

                logger.info(f"Smart Send | Found {len(pitches_to_send)} pitches to send for campaign {campaign_id} (atomically claimed, includes retries).")

                # 5. Send pitches
                for pitch in pitches_to_send:
                    pitch_gen_id = pitch.get('pitch_gen_id')
                    if not pitch_gen_id:
                        continue

                    try:
                        logger.info(f"Smart Send | Sending pitch {pitch['pitch_id']} (gen_id: {pitch_gen_id}) for campaign {campaign_id}.")
                        result = await sender_service.send_pitch(pitch_gen_id)

                        if not result.get("success"):
                            # Handle retry logic with exponential backoff
                            await _handle_send_failure(pitch, result.get('message'))

                        # Dynamic delay between sends for ESP best practice
                        # Base: 8 mins + Random: 3-5 mins = Total: 11-13 mins
                        # This prevents predictable timing patterns and improves deliverability
                        base_delay = 480  # 8 minutes
                        random_delay = random.randint(180, 300)  # 3-5 minutes
                        total_delay = base_delay + random_delay  # 11-13 minutes
                        logger.info(f"Smart Send | Waiting {total_delay // 60} minutes {total_delay % 60} seconds before next send")
                        await asyncio.sleep(total_delay)

                    except Exception as e:
                        logger.exception(f"Smart Send | Error sending pitch {pitch['pitch_id']}: {e}")
                        # Handle retry logic with exponential backoff
                        await _handle_send_failure(pitch, str(e))

            except Exception as e:
                logger.exception(f"Smart Send | An error occurred while processing campaign {campaign_id}: {e}")
            # Connection is automatically released here when exiting the async with block

async def _handle_send_failure(pitch: dict, error_message: str):
    """
    Handle pitch send failure with exponential backoff retry logic.

    Retry strategy:
    - Permanent failures (no accounts available): Mark as send_failed immediately
    - Transient failures: Exponential backoff retry
        - Attempt 1: Wait 1 minute
        - Attempt 2: Wait 5 minutes
        - Attempt 3: Wait 15 minutes
    - After 3 failed attempts: Mark as send_failed

    Args:
        pitch: The pitch record that failed to send
        error_message: The error message from the send attempt
    """
    pitch_id = pitch['pitch_id']
    current_retry_count = pitch.get('retry_count', 0)

    # Check for permanent failure conditions that should not be retried
    # NOTE: "No accounts available" is NOT a permanent failure - it's a temporary capacity issue.
    # With pre-flight checks (lines 126-172), this should never happen. If it does (race condition),
    # we should retry rather than permanently fail the pitch.
    permanent_failure_indicators = [
        "invalid email address",
        "domain blocked",
        "recipient rejected",
        "authentication failed permanently"
    ]

    is_permanent_failure = any(
        indicator.lower() in error_message.lower()
        for indicator in permanent_failure_indicators
    )

    if is_permanent_failure:
        # This is a true permanent failure (bad email, blocked domain, etc.) - don't retry
        logger.error(
            f"Smart Send | Pitch {pitch_id} has permanent failure. "
            f"Marking as send_failed immediately (no retry). Error: {error_message}"
        )
        await pitch_queries.update_pitch_in_db(pitch_id, {
            "pitch_state": "send_failed",
            "send_status": "failed_permanent",
            "last_retry_at": datetime.now(timezone.utc)
        })
        return

    if current_retry_count >= MAX_RETRY_ATTEMPTS:
        # Max retries reached, mark as permanently failed
        logger.error(
            f"Smart Send | Pitch {pitch_id} has reached max retry attempts ({MAX_RETRY_ATTEMPTS}). "
            f"Marking as send_failed. Last error: {error_message}"
        )
        await pitch_queries.update_pitch_in_db(pitch_id, {
            "pitch_state": "send_failed",
            "last_retry_at": datetime.now(timezone.utc)
        })
    else:
        # Schedule retry with exponential backoff
        next_retry_count = current_retry_count + 1
        retry_delay_minutes = RETRY_DELAYS[current_retry_count]  # 1, 5, or 15 minutes
        next_retry_time = datetime.now(timezone.utc) + timedelta(minutes=retry_delay_minutes)

        logger.warning(
            f"Smart Send | Pitch {pitch_id} failed (attempt {next_retry_count}/{MAX_RETRY_ATTEMPTS}). "
            f"Scheduling retry in {retry_delay_minutes} minutes. Error: {error_message}"
        )

        await pitch_queries.update_pitch_in_db(pitch_id, {
            "pitch_state": "retry_pending",
            "retry_count": next_retry_count,
            "last_retry_at": datetime.now(timezone.utc),
            "scheduled_send_at": next_retry_time
        })


async def _is_within_schedule(
    campaign: dict,
    now_utc: datetime,
    plan_type: str,
    admin_schedule_days: list,
    admin_start_time: time,
    admin_end_time: time
) -> bool:
    """
    Checks if the current time is within the appropriate scheduled window.

    For paid_premium (DFY) clients: Uses global admin schedule from database
    For paid_basic clients: Uses campaign-specific schedule from smart_send_days/times

    Args:
        campaign: Campaign record with schedule settings
        now_utc: Current UTC datetime
        plan_type: Client plan type ('paid_premium' or 'paid_basic')
        admin_schedule_days: List of weekdays for admin schedule (0=Mon, 6=Sun)
        admin_start_time: Start time for admin schedule
        admin_end_time: End time for admin schedule

    Returns:
        bool: True if within schedule, False otherwise
    """

    # For paid_premium (DFY), use global admin schedule from database
    if plan_type == 'paid_premium':
        # Check day of week
        if now_utc.weekday() not in admin_schedule_days:
            return False

        # Check time window
        now_time = now_utc.time()
        return admin_start_time <= now_time <= admin_end_time

    # For paid_basic, use campaign-specific schedule
    # Check day of the week (0=Monday, 6=Sunday)
    if now_utc.weekday() not in campaign.get('smart_send_days', []):
        return False

    # Check time window
    start_time = campaign.get('smart_send_start_time')
    end_time = campaign.get('smart_send_end_time')
    now_time = now_utc.time()

    if start_time and end_time:
        return start_time <= now_time <= end_time

    return False
