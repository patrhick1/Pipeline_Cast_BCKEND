# podcast_outreach/services/scheduler/scheduling_utils.py

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any

from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import media as media_queries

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


async def schedule_all_remaining_followups(
    match_id: int,
    current_sequence_number: int,
    last_send_time: datetime,
    campaign_id: str,
    media_id: int
) -> List[Dict[str, Any]]:
    """
    Schedule ALL remaining follow-ups in a sequence at once.
    This ensures the entire pitch sequence is scheduled upfront.

    Args:
        match_id: The match ID
        current_sequence_number: The sequence number of the pitch that was just sent
        last_send_time: When the current pitch was sent
        campaign_id: Campaign UUID for creating pitch records
        media_id: Media ID for creating pitch records

    Returns:
        List of scheduled pitch info dicts
    """
    logger.info(f"Scheduling all remaining follow-ups for match {match_id} after sequence {current_sequence_number}")

    # Get all pitches for this match
    all_pitches = await pitch_gen_queries.get_pitch_generations_by_match(match_id)
    if not all_pitches:
        logger.warning(f"No pitches found for match {match_id}")
        return []

    # Sort by sequence_number and filter for pitches after current
    all_pitches_sorted = sorted(all_pitches, key=lambda x: x.get('sequence_number', 999))
    remaining_pitches = [p for p in all_pitches_sorted if p.get('sequence_number', 0) > current_sequence_number]

    if not remaining_pitches:
        logger.info(f"No remaining follow-ups to schedule for match {match_id}")
        return []

    # Get media data for recipient email
    media_data = await media_queries.get_media_by_id_from_db(media_id)
    recipient_email = media_data.get('contact_email') if media_data else None

    scheduled_pitches = []
    cumulative_delay = 0

    # Default delays for pitch types
    default_delays = {
        'follow_up_1': 3,
        'follow_up_2': 3,
        'follow_up_3': 3,
        'follow_up_breakup': 7
    }

    for pitch in remaining_pitches:
        # Get or set default delay
        delay_days = pitch.get('follow_up_delay_days')
        if delay_days is None:
            pitch_type = pitch.get('pitch_type', '')
            delay_days = default_delays.get(pitch_type, 3)
            logger.info(f"Using default delay of {delay_days} business days for {pitch_type}")

        cumulative_delay += delay_days
        # Calculate scheduled time using business days (excluding weekends)
        scheduled_time = add_business_days(last_send_time, cumulative_delay)

        # Get or create pitch record for the follow-up
        pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(pitch['pitch_gen_id'])
        if not pitch_record:
            # Create pitch record for the follow-up
            pitch_data = {
                "campaign_id": campaign_id,
                "media_id": media_id,
                "pitch_gen_id": pitch['pitch_gen_id'],
                "pitch_state": "scheduled",
                "scheduled_send_at": scheduled_time,
                "sequence_status": "active",
                "recipient_email": recipient_email,
                "subject_line": pitch.get('subject_line', ''),
                "body_snippet": (pitch.get('final_text') or pitch.get('draft_text', ''))[:250]
            }
            # Scheduler-created pitches use created_by = -1 (system)
            pitch_record = await pitch_queries.create_pitch_in_db(pitch_data, created_by=-1)
            if not pitch_record:
                logger.warning(f"Failed to create pitch record for follow-up {pitch.get('pitch_gen_id')}")
                continue
        else:
            # Update existing pitch record to scheduled state
            update_result = await pitch_queries.update_pitch_in_db(
                pitch_record['pitch_id'],
                {
                    "pitch_state": "scheduled",
                    "scheduled_send_at": scheduled_time,
                    "sequence_status": "active"
                }
            )
            if not update_result:
                logger.warning(f"Failed to update pitch record {pitch_record['pitch_id']} to scheduled state")
                continue

        scheduled_pitches.append({
            "pitch_gen_id": pitch.get('pitch_gen_id'),
            "pitch_type": pitch.get('pitch_type'),
            "sequence_number": pitch.get('sequence_number'),
            "scheduled_for": scheduled_time.isoformat(),
            "days_from_now": cumulative_delay,
            "delay_days": delay_days
        })

    logger.info(f"Successfully scheduled {len(scheduled_pitches)} follow-ups for match {match_id}")
    return scheduled_pitches


async def schedule_single_followup_pitch(pitch_gen_id: int) -> Dict[str, Any]:
    """
    Schedule a single follow-up pitch based on its parent's send time.
    Used when user tries to "send" a follow-up - we schedule it instead.

    Args:
        pitch_gen_id: The pitch generation ID to schedule

    Returns:
        Dict with scheduling details: {
            "success": bool,
            "message": str,
            "scheduled_for": str (ISO timestamp),
            "pitch_gen_id": int,
            "sequence_number": int
        }
    """
    logger.info(f"Scheduling single follow-up pitch {pitch_gen_id}")

    # Get pitch generation details
    pitch_gen = await pitch_gen_queries.get_pitch_generation_by_id(pitch_gen_id)
    if not pitch_gen:
        return {
            "success": False,
            "message": f"Pitch generation {pitch_gen_id} not found"
        }

    sequence_number = pitch_gen.get('sequence_number', 1)
    if sequence_number == 1:
        return {
            "success": False,
            "message": "Cannot schedule initial pitch (sequence 1) - it should be sent immediately"
        }

    # Get parent pitch to find when it was sent
    parent_pitch_gen_id = pitch_gen.get('parent_pitch_gen_id')
    if not parent_pitch_gen_id:
        return {
            "success": False,
            "message": f"Follow-up pitch {pitch_gen_id} has no parent pitch"
        }

    # Get parent pitch record to find send time
    parent_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(parent_pitch_gen_id)
    if not parent_pitch_record:
        return {
            "success": False,
            "message": f"Parent pitch record not found for pitch_gen_id {parent_pitch_gen_id}"
        }

    # Get parent send time (or scheduled time if parent is also scheduled)
    parent_send_time = parent_pitch_record.get('send_ts') or parent_pitch_record.get('scheduled_send_at')
    if not parent_send_time:
        return {
            "success": False,
            "message": "Parent pitch has not been sent or scheduled yet"
        }

    # Get delay days for this follow-up
    delay_days = pitch_gen.get('follow_up_delay_days')
    if delay_days is None:
        # Use default delays based on pitch type
        default_delays = {
            'follow_up_1': 3,
            'follow_up_2': 3,
            'follow_up_3': 3,
            'follow_up_breakup': 7
        }
        pitch_type = pitch_gen.get('pitch_type', '')
        delay_days = default_delays.get(pitch_type, 3)
        logger.info(f"Using default delay of {delay_days} business days for {pitch_type}")

    # Calculate scheduled time using business days
    scheduled_time = add_business_days(parent_send_time, delay_days)

    # Get media data for recipient email
    media_id = pitch_gen.get('media_id')
    media_data = await media_queries.get_media_by_id_from_db(media_id)
    recipient_email = media_data.get('contact_email') if media_data else None

    # Get or create pitch record for this follow-up
    pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(pitch_gen_id)
    if not pitch_record:
        # Create pitch record
        pitch_data = {
            "campaign_id": pitch_gen.get('campaign_id'),
            "media_id": media_id,
            "pitch_gen_id": pitch_gen_id,
            "pitch_state": "scheduled",
            "scheduled_send_at": scheduled_time,
            "sequence_status": "active",
            "recipient_email": recipient_email,
            "subject_line": pitch_gen.get('subject_line', ''),
            "body_snippet": (pitch_gen.get('final_text') or pitch_gen.get('draft_text', ''))[:250]
        }
        # Scheduler-created pitches use created_by = -1 (system)
        pitch_record = await pitch_queries.create_pitch_in_db(pitch_data, created_by=-1)
        if not pitch_record:
            return {
                "success": False,
                "message": f"Failed to create pitch record for {pitch_gen_id}"
            }
    else:
        # Update existing pitch record to scheduled state
        update_result = await pitch_queries.update_pitch_in_db(
            pitch_record['pitch_id'],
            {
                "pitch_state": "scheduled",
                "scheduled_send_at": scheduled_time,
                "sequence_status": "active"
            }
        )
        if not update_result:
            return {
                "success": False,
                "message": f"Failed to update pitch record {pitch_record['pitch_id']} to scheduled state"
            }

    logger.info(f"Successfully scheduled follow-up pitch {pitch_gen_id} for {scheduled_time.isoformat()}")

    return {
        "success": True,
        "message": f"Follow-up pitch (sequence {sequence_number}) scheduled successfully",
        "scheduled_for": scheduled_time.isoformat(),
        "pitch_gen_id": pitch_gen_id,
        "sequence_number": sequence_number,
        "pitch_type": pitch_gen.get('pitch_type'),
        "delay_days": delay_days
    }