# PII Logging Safety Guidelines

## Overview

This document outlines best practices for logging in the PodcastGuestLaunch application to ensure compliance with GDPR, CCPA, and other privacy regulations by preventing the logging of Personally Identifiable Information (PII).

## What is PII?

Personally Identifiable Information (PII) includes any data that can be used to identify a specific individual:

- **Email addresses**
- **Full names** (in combination with other data)
- **Phone numbers**
- **IP addresses**
- **User IDs / Person IDs** (when combined with other identifiable data)
- **Social media profiles**
- **Physical addresses**
- **Payment information**

## PII Masking Utility

We provide a comprehensive PII masking utility at `podcast_outreach/utils/pii_masking.py`.

### Available Functions

```python
from podcast_outreach.utils.pii_masking import (
    mask_email,          # Mask email addresses
    mask_user_id,        # Mask user/person IDs
    mask_ip,             # Mask IP addresses
    mask_campaign_id,    # Mask campaign UUIDs
    safe_log_user,       # Sanitize entire user dicts
    log_user_action      # Helper for user action logs
)
```

### Usage Examples

#### Basic Masking

```python
import logging
from podcast_outreach.utils.pii_masking import mask_email, mask_user_id

logger = logging.getLogger(__name__)

# ❌ WRONG - Exposes PII
logger.info(f"User logged in: {user_email}")
logger.info(f"Processing request for person_id: {person_id}")

# ✅ CORRECT - Masks PII
logger.info(f"User logged in: {mask_email(user_email)}")
logger.info(f"Processing request for person_id: {mask_user_id(person_id)}")
```

**Output:**
```
User logged in: u***@e***.com
Processing request for person_id: user_***21
```

#### Masking User Dictionaries

```python
from podcast_outreach.utils.pii_masking import safe_log_user

# ❌ WRONG - Exposes entire user dict
logger.debug(f"Current user data: {current_user}")

# ✅ CORRECT - Sanitizes user dict
logger.debug(f"Current user data: {safe_log_user(current_user)}")
```

#### User Action Logging

```python
from podcast_outreach.utils.pii_masking import log_user_action

# ✅ Convenient helper for common patterns
logger.info(log_user_action(
    "Creating campaign",
    user_dict=current_user,
    campaign_id=campaign_id,
    ip=request.client.host
))
```

**Output:**
```
Creating campaign: user_id=user_***21, email=u***@e***.com, role=client, campaign_id=campaign_550e...0000, ip=198.248.***.***
```

## Debug Environment Override

For development/debugging purposes, you can enable full PII logging by setting:

```bash
export ENABLE_PII_LOGGING=true
```

**⚠️ WARNING:** Never enable this in production! Only use in local development environments.

## Common Patterns to Avoid

### ❌ Registration/Authentication

```python
# WRONG
logger.info(f"Registration attempt for: {registration_data.email}")
logger.info(f"User {email} logged in successfully")
logger.warning(f"Failed login attempt for {user_email}")

# CORRECT
logger.info(f"Registration attempt for: {mask_email(registration_data.email)}")
logger.info(f"User {mask_email(email)} logged in successfully")
logger.warning(f"Failed login attempt for {mask_email(user_email)}")
```

### ❌ User Operations

```python
# WRONG
logger.info(f"Created account for {person['email']} (ID: {person['person_id']})")
logger.error(f"Failed to update person {person_id}")

# CORRECT
logger.info(f"Created account for {mask_email(person['email'])} (ID: {mask_user_id(person['person_id'])})")
logger.error(f"Failed to update person {mask_user_id(person_id)}")
```

### ❌ Request Logging

```python
# WRONG
logger.info(f"API request from IP: {request.client.host}")
logger.info(f"Processing request for {current_user.get('username')}")

# CORRECT
logger.info(f"API request from IP: {mask_ip(request.client.host)}")
logger.info(f"Processing request for {mask_email(current_user.get('username'))}")
```

## Files Already Updated

The following critical files have been updated with PII masking:

1. ✅ `api/routers/billing.py`
2. ✅ `api/routers/auth.py`
3. ✅ `api/session_middleware.py`
4. ✅ `main.py`

## Checklist for New Code

When adding new logging statements, always ask:

1. ☐ Does this log contain email addresses?
2. ☐ Does this log contain user IDs or person IDs?
3. ☐ Does this log contain IP addresses?
4. ☐ Does this log contain full user dictionaries?
5. ☐ Could this log be used to identify a specific user?

If you answered **YES** to any of these, use the PII masking utilities!

## Testing Your Logs

### Quick Test

```python
# Add this to your test file
from podcast_outreach.utils.pii_masking import mask_email, mask_user_id

def test_pii_masking():
    assert "@" in mask_email("test@example.com")
    assert "***" in mask_email("test@example.com")
    assert "test@example.com" not in mask_email("test@example.com")

    assert "***" in mask_user_id(12345)
    assert "12345" not in mask_user_id(12345)
```

### Manual Verification

1. Enable logging level to INFO/DEBUG
2. Trigger user actions (login, registration, etc.)
3. Check logs for exposed email addresses or IDs
4. Search for patterns like: `@gmail.com`, `@yahoo.com`, actual email addresses

```bash
# Search for potential PII in logs
grep -E "[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}" logs/*.log
grep -E "\b([0-9]{1,3}\.){3}[0-9]{1,3}\b" logs/*.log  # IP addresses
```

## Benefits

### Compliance
- **GDPR Article 32**: Technical measures to protect personal data
- **CCPA**: Reasonable security measures for personal information
- **SOC 2**: Access controls and data protection

### Security
- Reduces risk if logs are compromised
- Prevents accidental exposure in error reports
- Safe to share logs with third-party tools

### Audit Trail
- Still maintains enough information for debugging
- Masked IDs preserve uniqueness for tracking
- Can correlate logs without exposing PII

## Questions?

If you're unsure whether something counts as PII or how to properly mask it, ask yourself:

> "If this log entry were published publicly, could someone identify a specific user?"

If the answer is YES, use PII masking!

## Additional Resources

- [GDPR Guidelines](https://gdpr.eu/)
- [CCPA Requirements](https://oag.ca.gov/privacy/ccpa)
- [OWASP Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)
