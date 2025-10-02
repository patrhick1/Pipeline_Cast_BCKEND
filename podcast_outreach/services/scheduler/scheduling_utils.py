# podcast_outreach/services/scheduler/scheduling_utils.py

import logging
from datetime import datetime, timedelta

from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries

logger = logging.getLogger(__name__)

def add_business_days(start_date: datetime, business_days: int) -> datetime:
    """
    Add business days to a date, skipping weekends (Saturday and Sunday).

    Args:
        start_date: The starting datetime
        business_days: Number of business days to add

    Returns:
        datetime: The resulting datetime after adding business days

    Example:
        If start_date is Friday and business_days is 3:
        - Day 1: Monday
        - Day 2: Tuesday
        - Day 3: Wednesday
    """
    current = start_date
    days_added = 0

    while days_added < business_days:
        current += timedelta(days=1)
        # Skip weekends (5=Saturday, 6=Sunday in Python's weekday())
        if current.weekday() < 5:  # Monday=0, Friday=4
            days_added += 1

    return current

async def schedule_next_pitch_in_sequence(match_id: int, current_sequence_number: int, last_send_time: datetime):
    """
    Finds the next pitch in a sequence and schedules it based on its delay.
    """
    next_sequence_number = current_sequence_number + 1
    logger.info(f"Looking for next pitch in sequence for match_id {match_id} with sequence_number {next_sequence_number}")

    # Find the pitch_generation for the next pitch in the sequence
    # This assumes pitch_generations are created for the whole sequence upfront
    next_pitch_gen = await pitch_gen_queries.get_pitch_generation_by_match_and_sequence(match_id, next_sequence_number)

    if not next_pitch_gen:
        logger.info(f"No further follow-up found for match {match_id} after sequence {current_sequence_number}. Sequence complete.")
        # Optionally, update the sequence_status for the whole chain to 'completed'
        await pitch_queries.update_sequence_status_by_match_id(match_id, 'completed')
        return

    delay_days = next_pitch_gen.get('follow_up_delay_days')
    if delay_days is None or delay_days < 0:
        logger.warning(f"Next pitch (gen_id: {next_pitch_gen['pitch_gen_id']}) has no valid delay_days. Cannot schedule.")
        return

    # Find the corresponding pitch record to schedule
    next_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(next_pitch_gen['pitch_gen_id'])
    if not next_pitch_record:
        logger.error(f"Could not find pitch record for pitch_gen_id {next_pitch_gen['pitch_gen_id']}. Cannot schedule.")
        return

    # Calculate the scheduled time using business days (excluding weekends)
    scheduled_time = add_business_days(last_send_time, delay_days)

    # Update the pitch record to be scheduled
    update_data = {
        "pitch_state": "scheduled",
        "scheduled_send_at": scheduled_time
    }
    await pitch_queries.update_pitch_in_db(next_pitch_record['pitch_id'], update_data)
    logger.info(f"Successfully scheduled pitch {next_pitch_record['pitch_id']} (match: {match_id}, seq: {next_sequence_number}) for {scheduled_time.isoformat()}")