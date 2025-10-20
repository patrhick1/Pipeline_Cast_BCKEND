# podcast_outreach/utils/url_utils.py

from typing import Optional
from urllib.parse import urlparse
import logging

logger = logging.getLogger(__name__)


def normalize_url(url: Optional[str]) -> Optional[str]:
    """
    Normalizes a URL by:
    - Adding https:// if no protocol is present
    - Converting http:// to https://
    - Removing trailing slashes (except for domain-only URLs)
    - Removing query parameters and fragments
    - Converting to lowercase

    Args:
        url: The URL string to normalize

    Returns:
        Normalized URL string or None if input is empty/invalid

    Examples:
        normalize_url("podcastguestlaunch.com") -> "https://podcastguestlaunch.com"
        normalize_url("www.example.com") -> "https://www.example.com"
        normalize_url("http://example.com") -> "https://example.com"
        normalize_url("https://example.com/") -> "https://example.com"
    """
    if not url or not isinstance(url, str):
        return None

    url = url.strip()
    if not url:
        return None

    # Add https:// if no protocol is present
    if '://' not in url:
        url = "https://" + url
    # Convert http:// to https://
    elif url.startswith("http://"):
        url = "https://" + url[len("http://"):]

    try:
        parsed = urlparse(url)

        # Remove www. from hostname (except for LinkedIn where it's significant)
        hostname = parsed.hostname
        if hostname and hostname.startswith("www."):
            if "linkedin.com" not in hostname.lower():
                new_hostname = hostname[4:]
                url = url.replace(hostname, new_hostname, 1)

        # Remove query parameters and fragments
        parsed = urlparse(url)
        url = parsed._replace(query='', fragment='').geturl()

        # Remove trailing slash (but not for domain-only URLs)
        if url.endswith("/") and url.count("/") > 2:
            url = url.rstrip("/")

        return url.lower()
    except Exception as e:
        logger.warning(f"Could not fully parse URL '{url}' during normalization: {e}. Applying basic normalization.")
        # Fallback: basic cleanup
        url = url.split("?")[0].split("#")[0]
        if url.endswith("/") and url.count("/") > 2:
            url = url.rstrip("/")
        return url.lower()


def is_linkedin_url(url: str) -> bool:
    """Check if URL is a LinkedIn URL"""
    if not url or not isinstance(url, str):
        return False
    return "linkedin.com" in url.lower()


def is_twitter_url(url: str) -> bool:
    """Check if URL is a Twitter/X URL"""
    if not url or not isinstance(url, str):
        return False
    url_lower = url.lower()
    return "twitter.com" in url_lower or "x.com" in url_lower


def is_instagram_url(url: str) -> bool:
    """Check if URL is an Instagram URL"""
    if not url or not isinstance(url, str):
        return False
    return "instagram.com" in url.lower()


def is_tiktok_url(url: str) -> bool:
    """Check if URL is a TikTok URL"""
    if not url or not isinstance(url, str):
        return False
    return "tiktok.com" in url.lower()


def validate_and_normalize_profile_url(
    url: Optional[str],
    expected_platform: Optional[str] = None
) -> Optional[str]:
    """
    Validates and normalizes a profile URL.

    Args:
        url: The URL to validate and normalize
        expected_platform: Expected platform name ('linkedin', 'twitter', 'instagram', 'tiktok')
                          If provided, will log warning if URL doesn't match platform

    Returns:
        Normalized URL or None
    """
    if not url or not isinstance(url, str):
        return None

    # Normalize the URL
    normalized = normalize_url(url)
    if not normalized:
        return None

    # Validate platform match if specified
    if expected_platform:
        platform_validators = {
            'linkedin': is_linkedin_url,
            'twitter': is_twitter_url,
            'instagram': is_instagram_url,
            'tiktok': is_tiktok_url,
        }

        validator = platform_validators.get(expected_platform.lower())
        if validator and not validator(normalized):
            logger.warning(
                f"URL '{url}' normalized to '{normalized}' does not appear to be a valid "
                f"{expected_platform} URL. Storing anyway, but this may be incorrect."
            )

    return normalized
