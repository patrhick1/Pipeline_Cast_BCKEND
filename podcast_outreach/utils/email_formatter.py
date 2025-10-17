"""
Email Formatting Utilities

Provides functions to format email content for proper rendering in email clients.
"""

import re
from typing import Optional


def text_to_html(text: str) -> str:
    """
    Convert plain text to HTML format for email rendering.

    This function ensures that plain text emails with newlines are properly
    formatted as HTML so email clients render them correctly with line breaks.

    Rules:
    - If text already contains HTML tags, return as-is
    - Convert double newlines (\n\n) to paragraph breaks (<p> tags)
    - Convert single newlines (\n) to line breaks (<br> tags)
    - Escape special HTML characters if needed

    Args:
        text: Plain text or HTML text to format

    Returns:
        HTML-formatted text suitable for email rendering

    Example:
        >>> text = "Hello,\\n\\nThank you for your email.\\n\\nBest regards,\\nJohn"
        >>> html = text_to_html(text)
        >>> print(html)
        <p>Hello,</p><p>Thank you for your email.</p><p>Best regards,<br>John</p>
    """
    if not text:
        return ""

    # Check if text already contains HTML tags
    # Look for common HTML tags like <p>, <div>, <br>, <span>, etc.
    html_tag_pattern = re.compile(r'<(?:p|div|br|span|strong|em|a|ul|ol|li|h[1-6])[^>]*>', re.IGNORECASE)
    if html_tag_pattern.search(text):
        # Text already has HTML formatting, return as-is
        return text

    # Text is plain text, convert to HTML

    # Split text by double newlines to get paragraphs
    paragraphs = text.split('\n\n')

    # Process each paragraph
    html_paragraphs = []
    for paragraph in paragraphs:
        # Skip empty paragraphs
        if not paragraph.strip():
            continue

        # Convert single newlines within paragraph to <br> tags
        paragraph_html = paragraph.replace('\n', '<br>')

        # Wrap in <p> tag
        html_paragraphs.append(f'<p>{paragraph_html}</p>')

    # Join all paragraphs
    html = ''.join(html_paragraphs)

    return html


def ensure_html_formatting(text: str, preserve_formatting: bool = True) -> str:
    """
    Ensure text has proper HTML formatting for email clients.

    This is a wrapper around text_to_html that provides additional options
    and validation.

    Args:
        text: Text to format
        preserve_formatting: If True, preserve existing HTML. If False, force conversion.

    Returns:
        HTML-formatted text
    """
    if not text:
        return ""

    if preserve_formatting:
        return text_to_html(text)
    else:
        # Force conversion even if HTML tags exist
        # First strip any existing HTML tags, then convert
        clean_text = re.sub(r'<[^>]+>', '', text)
        return text_to_html(clean_text)


def format_email_signature(signature: str) -> str:
    """
    Format email signature with proper HTML line breaks.

    Args:
        signature: Plain text signature

    Returns:
        HTML-formatted signature

    Example:
        >>> sig = "Best regards,\\nAidrian\\nPodcast Guest Relations Manager"
        >>> html_sig = format_email_signature(sig)
        >>> print(html_sig)
        <p>Best regards,<br>Aidrian<br>Podcast Guest Relations Manager</p>
    """
    if not signature:
        return ""

    # Convert newlines to <br> tags and wrap in paragraph
    signature_html = signature.replace('\n', '<br>')
    return f'<p>{signature_html}</p>'
