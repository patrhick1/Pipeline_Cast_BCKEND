# podcast_outreach/services/scheduler/smart_sender.py

import logging
from datetime import datetime, time, timezone
import asyncio

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.services.pitches.sender_v2 import PitchSenderServiceV2
from podcast_outreach.config import IS_PRODUCTION

logger = logging.getLogger(__name__)

DAILY_SEND_LIMIT = 25

async def run_smart_send_for_campaigns():
    """
    A background task to automatically send pitches for campaigns with Smart Send enabled.
    """
    # Only run in production
    if not IS_PRODUCTION:
        logger.info("Smart Send | Skipping - not in production mode")
        return

    logger.info("Smart Send | Running task...")
    pool = await get_db_pool()
    sender_service = PitchSenderServiceV2()

    async with pool.acquire() as conn:
        # 1. Get all active Smart Send campaigns
        active_campaigns = await conn.fetch("SELECT * FROM campaigns WHERE smart_send_enabled = TRUE")

        if not active_campaigns:
            logger.info("Smart Send | No active campaigns found.")
            return

        logger.info(f"Smart Send | Found {len(active_campaigns)} active campaigns.")

        for campaign in active_campaigns:
            campaign_id = campaign['campaign_id']
            try:
                # 2. Check if the campaign should run now (day and time)
                now_utc = datetime.now(timezone.utc)
                if not _is_within_schedule(campaign, now_utc):
                    logger.debug(f"Smart Send | Campaign {campaign_id} is outside its scheduled window. Skipping.")
                    continue

                # 3. Check the daily limit
                sent_today_query = "SELECT COUNT(*) FROM pitches WHERE campaign_id = $1 AND pitch_state = 'sent' AND send_ts >= current_date;"
                sent_count = await conn.fetchval(sent_today_query, campaign_id)
                
                remaining_quota = DAILY_SEND_LIMIT - (sent_count or 0)

                if remaining_quota <= 0:
                    logger.info(f"Smart Send | Campaign {campaign_id} has reached its daily limit of {DAILY_SEND_LIMIT}. Skipping.")
                    continue
                
                logger.info(f"Smart Send | Campaign {campaign_id} has a remaining quota of {remaining_quota} for today.")

                # 4. Atomically claim pitches to send (prevents race conditions)
                pitches_to_send = await conn.fetch(
                    """
                    UPDATE pitches
                    SET pitch_state = 'sending'
                    WHERE pitch_id IN (
                        SELECT pitch_id
                        FROM pitches
                        WHERE campaign_id = $1
                          AND pitch_state = 'ready_to_send'
                        ORDER BY created_at ASC
                        LIMIT $2
                        FOR UPDATE SKIP LOCKED
                    )
                    RETURNING *;
                    """,
                    campaign_id,
                    remaining_quota
                )

                if not pitches_to_send:
                    logger.info(f"Smart Send | No pitches in 'ready_to_send' state for campaign {campaign_id}.")
                    continue

                logger.info(f"Smart Send | Found {len(pitches_to_send)} pitches to send for campaign {campaign_id} (atomically claimed).")

                # 5. Send pitches
                for pitch in pitches_to_send:
                    pitch_gen_id = pitch.get('pitch_gen_id')
                    if not pitch_gen_id:
                        continue

                    try:
                        logger.info(f"Smart Send | Sending pitch {pitch['pitch_id']} (gen_id: {pitch_gen_id}) for campaign {campaign_id}.")
                        result = await sender_service.send_pitch(pitch_gen_id)

                        if not result.get("success"):
                            # Rollback from 'sending' to 'send_failed'
                            logger.error(f"Smart Send | Failed to send pitch {pitch['pitch_id']}: {result.get('message')}")
                            await pitch_queries.update_pitch_in_db(pitch['pitch_id'], {"pitch_state": "send_failed"})

                        # Add a small delay between sends to avoid rate limiting issues
                        await asyncio.sleep(2)

                    except Exception as e:
                        logger.exception(f"Smart Send | Error sending pitch {pitch['pitch_id']}: {e}")
                        # Rollback from 'sending' to 'send_failed'
                        await pitch_queries.update_pitch_in_db(pitch['pitch_id'], {"pitch_state": "send_failed"})

            except Exception as e:
                logger.exception(f"Smart Send | An error occurred while processing campaign {campaign_id}: {e}")

def _is_within_schedule(campaign: dict, now_utc: datetime) -> bool:
    """Checks if the current time is within the campaign's scheduled days and time window."""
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
