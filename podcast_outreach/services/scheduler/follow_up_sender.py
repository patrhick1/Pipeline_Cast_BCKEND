# podcast_outreach/services/scheduler/follow_up_sender.py

import logging
from datetime import datetime, timedelta, timezone

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.services.pitches.sender_v2 import PitchSenderServiceV2
from podcast_outreach.services.scheduler.scheduling_utils import schedule_next_pitch_in_sequence
from podcast_outreach.config import IS_PRODUCTION

logger = logging.getLogger(__name__)

async def send_scheduled_follow_ups():
    """
    A background task that finds and sends scheduled pitches that are due.
    """
    # Only run in production
    if not IS_PRODUCTION:
        logger.info("Follow-up sender | Skipping - not in production mode")
        return

    logger.info("Scheduler task: Running send_scheduled_follow_ups...")
    
    query = """
    SELECT p.*, pg.sequence_number, pg.match_id
    FROM pitches p
    JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id
    WHERE p.pitch_state = 'scheduled'
      AND p.sequence_status = 'active'
      AND p.scheduled_send_at <= NOW()
    ORDER BY p.scheduled_send_at ASC;
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        due_pitches = await conn.fetch(query)

    if not due_pitches:
        logger.info("Scheduler task: No due follow-ups found.")
        return

    logger.info(f"Scheduler task: Found {len(due_pitches)} due follow-up(s) to send.")
    sender_service = PitchSenderServiceV2()

    for pitch in due_pitches:
        pitch_id = pitch['pitch_id']
        pitch_gen_id = pitch['pitch_gen_id']
        match_id = pitch['match_id']
        sequence_number = pitch['sequence_number']

        logger.info(f"Processing pitch_id: {pitch_id} (match: {match_id}, seq: {sequence_number})")

        try:
            # Send the pitch
            send_result = await sender_service.send_pitch(pitch_gen_id=pitch_gen_id)

            if send_result.get("success"):
                sent_at = datetime.now(timezone.utc)
                logger.info(f"Successfully sent pitch {pitch_id}. Result: {send_result}")
                # Update the pitch that was just sent
                await pitch_queries.update_pitch_in_db(pitch_id, {
                    "pitch_state": "sent",
                    "send_ts": sent_at
                })

                # Schedule the next one in the sequence
                await schedule_next_pitch_in_sequence(
                    match_id=match_id,
                    current_sequence_number=sequence_number,
                    last_send_time=sent_at
                )
            else:
                logger.error(f"Failed to send pitch {pitch_id}. Reason: {send_result.get('message')}")
                # Update pitch to a failed state to prevent retries
                await pitch_queries.update_pitch_in_db(pitch_id, {"pitch_state": "send_failed"})

        except Exception as e:
            logger.exception(f"An unexpected error occurred while sending pitch {pitch_id}.")
            # Update pitch to a failed state
            await pitch_queries.update_pitch_in_db(pitch_id, {"pitch_state": "send_failed"})
