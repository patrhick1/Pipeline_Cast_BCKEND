# podcast_outreach/database/queries/admin_global_settings.py

import logging
from typing import Optional, Dict, Any
from datetime import time

from podcast_outreach.database.connection import get_db_pool

logger = logging.getLogger(__name__)


async def get_setting(setting_key: str) -> Optional[Dict[str, Any]]:
    """
    Get a setting from the admin_global_settings table by key.

    Args:
        setting_key: The unique key for the setting

    Returns:
        Dict containing setting_key, setting_value (as dict), description, updated_at, updated_by
        or None if not found
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        result = await conn.fetchrow(
            """
            SELECT setting_key, setting_value, description, updated_at, updated_by
            FROM admin_global_settings
            WHERE setting_key = $1
            """,
            setting_key
        )
        if result:
            return dict(result)
        return None


async def get_smart_send_global_schedule() -> Dict[str, Any]:
    """
    Get the smart send global schedule configuration.

    Returns fallback defaults if not found in database:
    - days: [0, 1, 2, 3, 4] (Mon-Fri)
    - start_time: "09:00"
    - end_time: "17:00"
    - timezone: "UTC"

    Returns:
        Dict with keys: days (list of ints), start_time (str), end_time (str), timezone (str)
    """
    try:
        setting = await get_setting('smart_send_global_schedule')
        if setting and setting.get('setting_value'):
            schedule_data = setting['setting_value']
            logger.info(f"Loaded smart send global schedule from database: {schedule_data}")
            return schedule_data
        else:
            # Fallback defaults
            logger.warning("Smart send global schedule not found in database, using fallback defaults")
            return {
                "days": [0, 1, 2, 3, 4],
                "start_time": "09:00",
                "end_time": "17:00",
                "timezone": "UTC"
            }
    except Exception as e:
        logger.error(f"Error fetching smart send global schedule: {e}")
        # Return fallback defaults on error
        return {
            "days": [0, 1, 2, 3, 4],
            "start_time": "09:00",
            "end_time": "17:00",
            "timezone": "UTC"
        }


async def update_setting(
    setting_key: str,
    setting_value: Dict[str, Any],
    description: Optional[str] = None,
    updated_by: Optional[int] = None
) -> Dict[str, Any]:
    """
    Insert or update a setting in the admin_global_settings table.
    Uses UPSERT (ON CONFLICT DO UPDATE) to handle both insert and update cases.

    Args:
        setting_key: The unique key for the setting
        setting_value: The value as a dictionary (will be stored as JSONB)
        description: Optional description of the setting
        updated_by: Optional person_id of the admin who updated the setting

    Returns:
        Dict containing the updated setting record
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Convert dict to JSON string for JSONB column
        import json
        value_json = json.dumps(setting_value)

        result = await conn.fetchrow(
            """
            INSERT INTO admin_global_settings (setting_key, setting_value, description, updated_by)
            VALUES ($1, $2::jsonb, $3, $4)
            ON CONFLICT (setting_key) DO UPDATE
            SET
                setting_value = EXCLUDED.setting_value,
                description = COALESCE(EXCLUDED.description, admin_global_settings.description),
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING setting_key, setting_value, description, updated_at, updated_by
            """,
            setting_key,
            value_json,
            description,
            updated_by
        )

        if result:
            logger.info(f"Successfully updated setting '{setting_key}'")
            return dict(result)
        else:
            logger.error(f"Failed to update setting '{setting_key}'")
            raise Exception(f"Failed to update setting '{setting_key}'")


async def update_smart_send_global_schedule(
    days: list,
    start_time: str,
    end_time: str,
    timezone: str = "UTC",
    updated_by: Optional[int] = None
) -> Dict[str, Any]:
    """
    Update the smart send global schedule configuration.

    Args:
        days: List of integers representing days of week (0=Mon, 6=Sun)
        start_time: Start time in HH:MM format
        end_time: End time in HH:MM format
        timezone: Timezone identifier (default: "UTC")
        updated_by: Optional person_id of the admin who updated the setting

    Returns:
        Dict containing the updated setting record
    """
    schedule_value = {
        "days": days,
        "start_time": start_time,
        "end_time": end_time,
        "timezone": timezone
    }

    description = "Global schedule for DFY (paid_premium) smart send campaigns. Days: 0=Mon, 6=Sun. Times in HH:MM format."

    return await update_setting(
        setting_key='smart_send_global_schedule',
        setting_value=schedule_value,
        description=description,
        updated_by=updated_by
    )


def parse_time_string(time_str: str) -> time:
    """
    Parse a time string in HH:MM format to a Python time object.

    Args:
        time_str: Time string in "HH:MM" format (e.g., "09:00", "17:30")

    Returns:
        Python time object

    Raises:
        ValueError: If time_str is not in valid HH:MM format
    """
    try:
        hour, minute = map(int, time_str.split(':'))
        return time(hour, minute)
    except (ValueError, AttributeError) as e:
        raise ValueError(f"Invalid time format '{time_str}'. Expected HH:MM format.") from e
