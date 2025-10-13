"""
PII (Personally Identifiable Information) masking utilities for logging.

This module provides functions to mask sensitive user data before logging,
ensuring GDPR/CCPA compliance and protecting user privacy.
"""

import os
import re
from typing import Any, Dict, Optional, Union


def is_debug_environment() -> bool:
    """
    Check if we're in a debug environment where full PII logging is allowed.

    Returns:
        bool: True if PII logging is enabled (dev/debug), False in production
    """
    return os.getenv("ENABLE_PII_LOGGING", "false").lower() == "true"


def mask_email(email: Optional[str]) -> str:
    """
    Mask an email address for safe logging.

    Examples:
        "user@example.com" → "u***@e***.com"
        "john.doe@company.co.uk" → "j***@c***.co.uk"
        None → "None"

    Args:
        email: Email address to mask

    Returns:
        Masked email string safe for logging
    """
    if not email:
        return "None"

    # If debug environment, return full email
    if is_debug_environment():
        return email

    try:
        if "@" not in email:
            # Invalid email format, mask entire string
            return f"{email[0]}***" if len(email) > 0 else "***"

        local_part, domain = email.split("@", 1)

        # Mask local part (keep first char)
        masked_local = f"{local_part[0]}***" if len(local_part) > 0 else "***"

        # Mask domain (keep first char and TLD)
        if "." in domain:
            domain_parts = domain.split(".")
            masked_domain_name = f"{domain_parts[0][0]}***" if len(domain_parts[0]) > 0 else "***"
            # Keep TLD visible
            tld = ".".join(domain_parts[1:])
            masked_domain = f"{masked_domain_name}.{tld}"
        else:
            masked_domain = f"{domain[0]}***" if len(domain) > 0 else "***"

        return f"{masked_local}@{masked_domain}"

    except Exception:
        # If any error, return heavily masked version
        return "***@***.***"


def mask_user_id(user_id: Union[int, str, None]) -> str:
    """
    Mask a user ID or person ID for safe logging.

    Examples:
        321 → "user_***21"
        12345 → "user_***45"
        None → "None"

    Args:
        user_id: User or person ID to mask

    Returns:
        Masked ID string safe for logging
    """
    if user_id is None:
        return "None"

    # If debug environment, return full ID
    if is_debug_environment():
        return str(user_id)

    try:
        id_str = str(user_id)
        if len(id_str) <= 2:
            return f"user_***{id_str}"
        else:
            # Keep last 2 digits
            return f"user_***{id_str[-2:]}"
    except Exception:
        return "user_***"


def mask_ip(ip_address: Optional[str]) -> str:
    """
    Mask an IP address for safe logging.

    Examples:
        "198.248.132.122" → "198.248.***.***"
        "2001:0db8:85a3:0000:0000:8a2e:0370:7334" → "2001:0db8:***:***:***:***:***:***"
        None → "None"

    Args:
        ip_address: IP address to mask

    Returns:
        Masked IP string safe for logging
    """
    if not ip_address:
        return "None"

    # If debug environment, return full IP
    if is_debug_environment():
        return ip_address

    try:
        # IPv4
        if "." in ip_address and ":" not in ip_address:
            parts = ip_address.split(".")
            if len(parts) == 4:
                return f"{parts[0]}.{parts[1]}.***.***"

        # IPv6
        if ":" in ip_address:
            parts = ip_address.split(":")
            if len(parts) >= 4:
                return f"{parts[0]}:{parts[1]}:***:***:***:***:***:***"

        # Unknown format
        return "***.***.***"

    except Exception:
        return "***.***.***"


def safe_log_user(user_dict: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Create a sanitized version of user dict safe for logging.
    Masks email, IDs, and other sensitive fields.

    Args:
        user_dict: User dictionary from session or database

    Returns:
        Sanitized dictionary safe for logging
    """
    if not user_dict:
        return {}

    # If debug environment, return full dict (but still be careful with passwords)
    if is_debug_environment():
        # Even in debug, never log passwords or tokens
        return {k: v for k, v in user_dict.items()
                if k not in ['password', 'password_hash', 'token', 'api_key', 'secret']}

    # Create safe version with masked PII
    safe_dict = {}

    # Mask common sensitive fields
    pii_fields = {
        'email': mask_email,
        'username': mask_email,  # Username is often email in this system
        'person_id': mask_user_id,
        'user_id': mask_user_id,
        'client_id': mask_user_id,
        'dashboard_username': mask_email,
    }

    for key, value in user_dict.items():
        # Never log these fields
        if key in ['password', 'password_hash', 'token', 'api_key', 'secret', 'stripe_customer_id']:
            continue

        # Mask PII fields
        if key in pii_fields:
            safe_dict[key] = pii_fields[key](value)
        # Keep safe fields as-is
        elif key in ['role', 'plan_type', 'subscription_status', 'created_at', 'updated_at']:
            safe_dict[key] = value
        # For unknown fields, include but truncate if string
        else:
            if isinstance(value, str) and len(value) > 20:
                safe_dict[key] = f"{value[:10]}...{value[-5:]}"
            elif value is not None:
                safe_dict[key] = value

    return safe_dict


def mask_campaign_id(campaign_id: Optional[str]) -> str:
    """
    Mask a campaign ID (UUID) for safe logging.

    Examples:
        "550e8400-e29b-41d4-a716-446655440000" → "campaign_550e...0000"
        None → "None"

    Args:
        campaign_id: Campaign UUID to mask

    Returns:
        Masked campaign ID safe for logging
    """
    if not campaign_id:
        return "None"

    # If debug environment, return full ID
    if is_debug_environment():
        return str(campaign_id)

    try:
        id_str = str(campaign_id)
        if len(id_str) > 8:
            return f"campaign_{id_str[:4]}...{id_str[-4:]}"
        else:
            return f"campaign_{id_str}"
    except Exception:
        return "campaign_***"


# Convenience function for common logging pattern
def log_user_action(action: str, user_dict: Optional[Dict[str, Any]], **kwargs) -> str:
    """
    Create a safe log message for user actions.

    Args:
        action: Description of the action
        user_dict: User dictionary
        **kwargs: Additional context to include in log

    Returns:
        Safe log message string
    """
    if not user_dict:
        return f"{action}: No user"

    user_id = mask_user_id(user_dict.get('person_id') or user_dict.get('user_id'))
    email = mask_email(user_dict.get('username') or user_dict.get('email'))
    role = user_dict.get('role', 'unknown')

    message = f"{action}: user_id={user_id}, email={email}, role={role}"

    # Add any additional context
    for key, value in kwargs.items():
        if key in ['campaign_id']:
            value = mask_campaign_id(value)
        elif key in ['ip', 'ip_address', 'client_ip']:
            value = mask_ip(value)
        message += f", {key}={value}"

    return message
