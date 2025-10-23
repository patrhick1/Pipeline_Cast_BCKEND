# Notification Settings Implementation - Complete Guide

## Overview

This document describes the implementation of proper `notification_settings` initialization for all user accounts in the PGL system.

---

## Problem Statement

Previously, when creating new user accounts, the `notification_settings` field in the `people` table was left empty (`{}`), relying on defensive "fail-open" logic that treated empty settings as "allow all notifications". This prevented users from actually controlling their notification preferences and created an architectural inconsistency with the `client_profiles` notification fields.

---

## Solution

Implemented proper initialization of `notification_settings` with sensible defaults for all account creation pathways, and backfilled existing users with empty settings.

---

## Changes Made

### 1. **New Utility: Notification Defaults Helper**
**File:** `podcast_outreach/utils/notification_defaults.py`

**Purpose:** Centralized function to provide consistent notification defaults based on user type.

**Defaults:**
- **Client accounts** (standard registration, OAuth):
  - `emailNotifications`: `true`
  - `podcastMatches`: `true`
  - `applicationUpdates`: `true`
  - `weeklyReports`: `true`
  - `marketingEmails`: `false` (opt-in)

- **Prospect accounts** (lead magnet):
  - All client defaults PLUS
  - `marketingEmails`: `true` (they opted in via lead magnet)

- **Staff/Admin accounts**:
  - `emailNotifications`: `true`
  - `applicationUpdates`: `true`
  - `podcastMatches`: `false` (no match suggestions for staff)
  - `weeklyReports`: `false` (no client reports for staff)
  - `marketingEmails`: `false`

---

### 2. **Migration Script: Backfill Existing Users**
**File:** `backfill_notification_settings.py`

**Purpose:** Update all existing users who have empty or null `notification_settings`.

**Features:**
- Dry-run mode to preview changes
- Verification mode to check current state
- Role-based defaults
- Progress logging
- Safety confirmations

---

### 3. **Updated Account Creation Paths**

#### **Standard Registration**
**File:** `podcast_outreach/api/routers/auth.py`
- Added `notification_settings` to `new_person_data` dict (line 149)

#### **OAuth Registration**
**File:** `podcast_outreach/services/oauth_service.py`
- Added `notification_settings` to `person_data` dict (line 309)

#### **Staff Client Account Creation**
**File:** `podcast_outreach/services/staff/client_account_service.py`
- Added `notification_settings` to `person_data` dict (line 150)

#### **Public Lead Magnet (Prospect Creation)**
**File:** `podcast_outreach/api/routers/public_lead_magnet.py`
- Added `notification_settings` to `prospect_person_data` dict (line 58)
- Uses "prospect" defaults (includes marketing emails enabled)

---

## How to Run the Migration

### Step 1: Dry Run (Preview Changes)

```bash
cd C:\Users\ebube\Documents\PodcastGuestLaunch_BackEnd
venv\Scripts\python.exe backfill_notification_settings.py --dry-run
```

This will show you:
- How many users need backfilling
- Breakdown by user role
- Sample users that would be updated
- **No actual changes are made**

---

### Step 2: Verify Current State (Optional)

```bash
venv\Scripts\python.exe backfill_notification_settings.py --verify
```

This checks how many users currently have empty `notification_settings`.

---

### Step 3: Run the Actual Migration

```bash
venv\Scripts\python.exe backfill_notification_settings.py
```

The script will:
1. Show you how many users will be updated
2. Ask for confirmation (`yes` to proceed)
3. Update all users with appropriate defaults
4. Display success/failure counts
5. Automatically verify the migration succeeded

---

## Testing New Account Creation

After running the migration, test each account creation pathway:

### Test 1: Standard Registration
```bash
# Use your frontend or API client to register a new user
# POST /auth/register
# Verify the created user has notification_settings populated
```

### Test 2: OAuth Registration
```bash
# Complete Google OAuth flow
# Verify the created user has notification_settings populated
```

### Test 3: Staff Account Creation
```bash
# Use staff account creation endpoint or script
# Verify the created user has notification_settings populated
```

### Test 4: Lead Magnet Prospect
```bash
# Submit lead magnet form
# Verify the created prospect has notification_settings populated
# Verify marketingEmails is enabled for prospects
```

---

## Verification Queries

### Check a specific user's notification settings:
```sql
SELECT
    person_id,
    email,
    role,
    notification_settings
FROM people
WHERE person_id = <USER_ID>;
```

### Check all users missing notification settings:
```sql
SELECT COUNT(*) as missing_count
FROM people
WHERE
    notification_settings IS NULL
    OR notification_settings = '{}'::jsonb
    OR notification_settings = 'null'::jsonb;
```

### Check notification settings by role:
```sql
SELECT
    role,
    COUNT(*) as user_count,
    COUNT(CASE WHEN notification_settings = '{}'::jsonb THEN 1 END) as empty_settings_count
FROM people
GROUP BY role
ORDER BY role;
```

---

## User Interface Integration

The notification settings update endpoint already exists and is ready to use:

**Endpoint:** `PATCH /users/me/notification-settings`

**Request Body:**
```json
{
  "emailNotifications": true,
  "podcastMatches": false,
  "applicationUpdates": true,
  "weeklyReports": false,
  "marketingEmails": false
}
```

**Schema:** `NotificationSettingsUpdate` in `podcast_outreach/api/schemas/settings_schemas.py`

Users can now update their preferences via the UI, and the changes will be properly saved and respected.

---

## Notification System Architecture

The system now has **TWO complementary notification systems**:

### System A: `people.notification_settings` (JSONB)
- **Purpose:** User-controllable email preferences
- **Master switch:** `emailNotifications`
- **Types:** `podcastMatches`, `applicationUpdates`, `weeklyReports`, `marketingEmails`
- **User can modify:** ✅ Yes via `PATCH /users/me/notification-settings`

### System B: `client_profiles` fields
- **Purpose:** Business logic for match notifications
- **Fields:**
  - `match_notification_enabled` (boolean)
  - `match_notification_threshold` (integer, default 30)
  - `last_match_notification_sent` (timestamp)
- **User can modify:** ⚠️ Potentially via client profile updates

### How They Work Together

When sending match notifications, the system checks **BOTH**:
1. `client_profiles.match_notification_enabled` = `true`
2. `notification_settings.emailNotifications` = `true`
3. `notification_settings.podcastMatches` = `true`

This dual-check ensures:
- Business logic controls (System B) still work
- Users have final control over their inbox (System A)

---

## Expected Outcomes

✅ **All existing users** have proper `notification_settings` defaults
✅ **All new users** (any creation path) start with proper `notification_settings`
✅ **Users can modify** settings via UI (`PATCH /users/me/notification-settings`)
✅ **Empty `{}`** no longer treated as "allow all" - we have explicit preferences
✅ **System remains backward compatible** - both notification systems work together
✅ **No breaking changes** - existing notification logic continues to work

---

## Rollback Plan

If you need to rollback the migration:

1. **Revert code changes:**
   ```bash
   git checkout HEAD~1 -- podcast_outreach/api/routers/auth.py
   git checkout HEAD~1 -- podcast_outreach/services/oauth_service.py
   git checkout HEAD~1 -- podcast_outreach/services/staff/client_account_service.py
   git checkout HEAD~1 -- podcast_outreach/api/routers/public_lead_magnet.py
   ```

2. **Clear notification_settings** (optional):
   ```sql
   UPDATE people
   SET notification_settings = '{}'::jsonb
   WHERE notification_settings IS NOT NULL;
   ```

**Note:** Clearing `notification_settings` will revert to "fail-open" behavior (empty = allow all).

---

## Future Improvements

Consider these enhancements in the future:

1. **Consolidate to single source of truth:** Choose either System A or System B for match notifications
2. **Add more granular controls:** Allow users to set notification threshold, frequency, etc.
3. **Email preference center:** Dedicated UI page for managing all notification preferences
4. **Notification history:** Track what notifications were sent to users
5. **Unsubscribe links:** One-click unsubscribe in email footers

---

## Support

If you encounter issues:

1. **Check the logs:** Look for errors during migration or account creation
2. **Verify database state:** Use the SQL queries above to check current state
3. **Re-run verification:** `python backfill_notification_settings.py --verify`
4. **Contact:** Check with the development team for assistance

---

**Migration completed:** [Date]
**Implemented by:** Claude Code Assistant
**Reviewed by:** [Your Name]
