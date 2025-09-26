"""
Template selector for pitch generation - determines appropriate templates based on user role and pitch type

Author: Claude
Date: 2025-09-25
"""

from typing import Optional, Dict, Any
import logging

logger = logging.getLogger(__name__)


def get_followup_template_id(
    pitch_type: str,
    user: Dict[str, Any],
    requested_template_id: Optional[str] = None
) -> str:
    """
    Determines the appropriate follow-up template ID based on pitch type and user role.

    Args:
        pitch_type: Type of pitch (follow_up_1, follow_up_2, etc.)
        user: User dict containing role information
        requested_template_id: Template ID explicitly requested by user (optional)

    Returns:
        Template ID to use for pitch generation
    """

    # If a specific template was requested, use it
    if requested_template_id:
        logger.info(f"Using requested template: {requested_template_id}")
        return requested_template_id

    # Determine if user is admin/staff
    is_admin = user.get("role") in ["admin", "staff"]

    # Map pitch types to appropriate templates
    if is_admin:
        # Admin templates (3rd person, signed as Aidrian)
        template_map = {
            'follow_up_1': 'admin_follow_up_gentle',
            'follow_up_2': 'admin_follow_up_value',
            'follow_up_3': 'admin_follow_up_urgent',
            'follow_up_4': 'admin_follow_up_breakup'  # follow_up_4 is the breakup
        }
    else:
        # Regular client templates (1st person)
        template_map = {
            'follow_up_1': 'follow_up_gentle',
            'follow_up_2': 'follow_up_value',
            'follow_up_3': 'follow_up_urgent',
            'follow_up_4': 'follow_up_breakup'  # follow_up_4 is the breakup
        }

    # Get the appropriate template
    template_id = template_map.get(pitch_type)

    if template_id:
        logger.info(f"Selected template {template_id} for {pitch_type} (admin={is_admin})")
        return template_id
    else:
        # Fallback for unknown pitch types
        logger.warning(f"No template mapping for pitch_type: {pitch_type}, using default")
        return 'follow_up_gentle' if not is_admin else 'admin_follow_up_gentle'


def get_initial_pitch_template_id(
    user: Dict[str, Any],
    requested_template_id: Optional[str] = None
) -> str:
    """
    Determines the appropriate initial pitch template ID based on user role.

    Args:
        user: User dict containing role information
        requested_template_id: Template ID explicitly requested by user (optional)

    Returns:
        Template ID to use for initial pitch generation
    """

    # If a specific template was requested, use it
    if requested_template_id:
        logger.info(f"Using requested template: {requested_template_id}")
        return requested_template_id

    # Determine if user is admin/staff
    is_admin = user.get("role") in ["admin", "staff"]

    if is_admin:
        # Admin initial pitch template (3rd person)
        template_id = 'admin_pitch_authority_v2'
    else:
        # Regular client templates - use the best performing one
        template_id = 'ai_pitch_authority_v2'

    logger.info(f"Selected initial template {template_id} (admin={is_admin})")
    return template_id