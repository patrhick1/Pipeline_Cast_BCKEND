# podcast_outreach/utils/notification_defaults.py
"""
Default notification settings for user accounts.
Centralizes notification preferences to ensure consistency across all account creation pathways.
"""

from typing import Dict, Any


def get_default_notification_settings(user_type: str = "client") -> Dict[str, Any]:
    """
    Get default notification settings based on user type.

    Args:
        user_type: Type of user account
            - "client": Regular client account (registered or OAuth)
            - "prospect": Lead magnet prospect
            - "staff": Staff/admin account
            - "admin": Admin account

    Returns:
        Dictionary with default notification preferences
    """
    # Base defaults for all user types
    base_defaults = {
        "emailNotifications": True,      # Master switch for all email notifications
        "podcastMatches": True,          # Podcast match notifications
        "applicationUpdates": True,      # App updates and important notices
        "weeklyReports": True,           # Weekly analytics and reports
        "marketingEmails": False         # Marketing and promotional emails (opt-in)
    }

    # Customize based on user type
    if user_type == "prospect":
        # Prospects opted in via lead magnet, enable marketing
        return {
            **base_defaults,
            "marketingEmails": True  # They showed interest via lead magnet
        }

    elif user_type == "staff" or user_type == "admin":
        # Staff/admin might want different defaults
        return {
            **base_defaults,
            "weeklyReports": False,      # Staff don't need weekly client reports
            "podcastMatches": False      # Staff don't have match suggestions
        }

    # Default for regular clients (standard registration, OAuth)
    return base_defaults


def get_default_privacy_settings(user_type: str = "client") -> Dict[str, Any]:
    """
    Get default privacy settings based on user type.

    Args:
        user_type: Type of user account

    Returns:
        Dictionary with default privacy preferences
    """
    return {
        "profileVisibility": "private",   # Default to private profile
        "dataSharing": False,             # Opt-in for data sharing
        "analyticsTracking": True         # Allow internal analytics for service improvement
    }
