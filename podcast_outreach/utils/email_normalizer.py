"""
Email Normalization Utility

Normalizes email addresses to prevent duplicate accounts through case variations
and email alias abuse (e.g., Gmail +alias and dot tricks).

This helps prevent:
1. Case variation duplicates: John@gmail.com vs john@gmail.com
2. Gmail alias abuse: john+spam@gmail.com vs john@gmail.com
3. Gmail dot abuse: john.doe@gmail.com vs johndoe@gmail.com
"""

import re
from typing import Optional


def normalize_email(email: str) -> str:
    """
    Normalize an email address to a canonical form.

    Rules:
    1. Convert to lowercase
    2. Strip whitespace
    3. For Gmail addresses:
       - Remove dots (.) from local part (Gmail ignores dots)
       - Remove +aliases from local part (everything after +)
    4. For other providers, just lowercase and trim

    Args:
        email: The email address to normalize

    Returns:
        Normalized email address

    Examples:
        >>> normalize_email("John.Doe+spam@Gmail.com")
        'johndoe@gmail.com'

        >>> normalize_email("  User@Example.COM  ")
        'user@example.com'

        >>> normalize_email("jane+test@outlook.com")
        'jane@outlook.com'  # +alias removal works for all providers
    """
    if not email:
        return ""

    # Strip whitespace and convert to lowercase
    email = email.strip().lower()

    # Basic email validation
    if "@" not in email:
        return email  # Return as-is if invalid (let validation handle it)

    # Split into local and domain parts
    try:
        local, domain = email.rsplit("@", 1)
    except ValueError:
        return email  # Return as-is if malformed

    # Remove +aliases from all email addresses (common feature across providers)
    if "+" in local:
        local = local.split("+", 1)[0]

    # Gmail-specific normalization
    if domain in ["gmail.com", "googlemail.com"]:
        # Remove dots from local part (Gmail ignores them)
        local = local.replace(".", "")
        # Normalize googlemail.com to gmail.com
        domain = "gmail.com"

    return f"{local}@{domain}"


def is_disposable_email(email: str) -> bool:
    """
    Check if email is from a known disposable email provider.

    Note: This is a basic implementation with common disposable domains.
    For production, consider using a maintained disposable email blocklist
    or a service like Kickbox.

    Args:
        email: The email address to check

    Returns:
        True if email is from a disposable provider, False otherwise
    """
    disposable_domains = {
        "tempmail.com",
        "guerrillamail.com",
        "10minutemail.com",
        "throwaway.email",
        "mailinator.com",
        "maildrop.cc",
        "trashmail.com",
        "yopmail.com",
        "temp-mail.org",
        "getnada.com",
        "fakeinbox.com",
        "sharklasers.com",
        "spam4.me",
        "grr.la",
        "guerrillamailblock.com",
    }

    if not email or "@" not in email:
        return False

    domain = email.split("@")[-1].lower()
    return domain in disposable_domains


def validate_email_format(email: str) -> tuple[bool, Optional[str]]:
    """
    Validate email format using regex.

    Args:
        email: The email address to validate

    Returns:
        Tuple of (is_valid, error_message)

    Examples:
        >>> validate_email_format("valid@example.com")
        (True, None)

        >>> validate_email_format("invalid@")
        (False, "Invalid email format")
    """
    # Basic email regex pattern
    # More permissive than RFC 5322 but catches most invalid formats
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

    if not email:
        return False, "Email is required"

    if not re.match(pattern, email):
        return False, "Invalid email format"

    if len(email) > 254:  # RFC 5321
        return False, "Email is too long"

    local, domain = email.rsplit("@", 1)

    if len(local) > 64:  # RFC 5321
        return False, "Email local part is too long"

    if len(domain) > 253:  # RFC 5321
        return False, "Email domain is too long"

    return True, None


def emails_are_equivalent(email1: str, email2: str) -> bool:
    """
    Check if two email addresses are equivalent after normalization.

    Useful for detecting duplicate accounts.

    Args:
        email1: First email address
        email2: Second email address

    Returns:
        True if emails are equivalent, False otherwise

    Examples:
        >>> emails_are_equivalent("John+test@Gmail.com", "john@gmail.com")
        True

        >>> emails_are_equivalent("user@gmail.com", "user@yahoo.com")
        False
    """
    return normalize_email(email1) == normalize_email(email2)
