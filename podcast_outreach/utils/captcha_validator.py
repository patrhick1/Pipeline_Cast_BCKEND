"""
CAPTCHA Validation Utility - Cloudflare Turnstile

Validates CAPTCHA tokens from Cloudflare Turnstile to prevent bot registrations.
Turnstile is free, privacy-friendly, and invisible to users.

Setup:
1. Sign up at https://dash.cloudflare.com/sign-up
2. Go to "Turnstile" in Cloudflare dashboard
3. Create a new site and get:
   - Site Key (public, used in frontend)
   - Secret Key (private, used here for backend validation)
4. Add TURNSTILE_SECRET_KEY to your .env file

Frontend Integration:
Add this to your registration form:
```html
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>
<div class="cf-turnstile" data-sitekey="YOUR_SITE_KEY"></div>
```
"""

import httpx
import os
import logging
from typing import Optional, Dict, Any
from fastapi import HTTPException

logger = logging.getLogger(__name__)

# Load Turnstile secret key from environment
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY")
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

# Timeout for CAPTCHA verification requests (in seconds)
VERIFICATION_TIMEOUT = 5.0


async def verify_turnstile(
    token: str,
    remote_ip: Optional[str] = None,
    fail_open: bool = True
) -> bool:
    """
    Verify a Cloudflare Turnstile CAPTCHA token.

    Args:
        token: The CAPTCHA token from the frontend
        remote_ip: Optional client IP address for additional validation
        fail_open: If True, allow requests through if verification service is down (default: True)
                   If False, reject requests if verification service is down (more secure)

    Returns:
        True if CAPTCHA is valid, False otherwise

    Raises:
        HTTPException: If CAPTCHA validation fails or is missing
    """

    # Check if Turnstile is configured
    if not TURNSTILE_SECRET_KEY:
        logger.warning(
            "TURNSTILE_SECRET_KEY not configured. CAPTCHA validation is disabled. "
            "This is a security risk in production!"
        )
        if fail_open:
            # Allow through if CAPTCHA is not configured (development mode)
            return True
        else:
            raise HTTPException(
                status_code=500,
                detail="CAPTCHA validation is not configured on the server"
            )

    # Validate token format
    if not token or len(token) < 10:
        logger.warning(f"Invalid CAPTCHA token format: {token[:20]}...")
        raise HTTPException(
            status_code=400,
            detail="Invalid or missing CAPTCHA token"
        )

    try:
        # Prepare verification request
        payload = {
            "secret": TURNSTILE_SECRET_KEY,
            "response": token,
        }

        # Add remote IP if provided (helps Cloudflare detect patterns)
        if remote_ip:
            payload["remoteip"] = remote_ip

        # Make verification request to Cloudflare
        async with httpx.AsyncClient(timeout=VERIFICATION_TIMEOUT) as client:
            response = await client.post(
                TURNSTILE_VERIFY_URL,
                data=payload
            )

            # Check if request was successful
            if response.status_code != 200:
                logger.error(
                    f"Turnstile API returned status {response.status_code}: {response.text}"
                )
                if fail_open:
                    logger.warning("Allowing request through due to fail_open=True")
                    return True
                else:
                    raise HTTPException(
                        status_code=502,
                        detail="CAPTCHA verification service unavailable"
                    )

            # Parse response
            result: Dict[str, Any] = response.json()

            # Check verification result
            success = result.get("success", False)

            if success:
                logger.info(f"CAPTCHA verification successful from IP: {remote_ip or 'unknown'}")
                return True
            else:
                # Log failure details
                error_codes = result.get("error-codes", [])
                logger.warning(
                    f"CAPTCHA verification failed from IP: {remote_ip or 'unknown'}. "
                    f"Error codes: {error_codes}"
                )

                # Provide user-friendly error messages
                if "timeout-or-duplicate" in error_codes:
                    raise HTTPException(
                        status_code=400,
                        detail="CAPTCHA expired or already used. Please try again."
                    )
                elif "invalid-input-response" in error_codes:
                    raise HTTPException(
                        status_code=400,
                        detail="Invalid CAPTCHA token. Please refresh the page and try again."
                    )
                else:
                    raise HTTPException(
                        status_code=400,
                        detail="CAPTCHA verification failed. Please try again."
                    )

    except HTTPException:
        # Re-raise HTTP exceptions (these are user-facing errors)
        raise

    except httpx.TimeoutException:
        logger.error("CAPTCHA verification timed out")
        if fail_open:
            logger.warning("Allowing request through due to fail_open=True and timeout")
            return True
        else:
            raise HTTPException(
                status_code=502,
                detail="CAPTCHA verification service is too slow. Please try again."
            )

    except Exception as e:
        logger.error(f"Unexpected error during CAPTCHA verification: {e}", exc_info=True)
        if fail_open:
            logger.warning(f"Allowing request through due to fail_open=True and error: {e}")
            return True
        else:
            raise HTTPException(
                status_code=500,
                detail="An error occurred during CAPTCHA verification"
            )


def is_captcha_required() -> bool:
    """
    Check if CAPTCHA validation is enabled/configured.

    Returns:
        True if CAPTCHA is configured, False otherwise
    """
    return bool(TURNSTILE_SECRET_KEY)
