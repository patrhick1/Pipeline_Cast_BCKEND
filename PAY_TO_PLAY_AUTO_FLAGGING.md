# Automatic Pay-to-Play Media Flagging

## Summary

Implemented automatic flagging of podcasts/media as "paid-to-play" when AI or admins classify email threads as "Pay-to-Play".

---

## What Was Implemented

### 1. Webhook Auto-Flagging
**File**: `podcast_outreach/api/routers/nylas_webhooks.py` (lines 868-898)

When AI classifies an inbound email as "Pay-to-Play":
1. Updates `email_threads.classification = "Pay-to-Play"`
2. **Automatically updates** `media.is_paid_to_play = TRUE` for the associated podcast
3. Logs the action with media ID and podcast name

**Example log**:
```
[DRAFT-BG] 💰 Automatically marked media 123 ('Tech Entrepreneurs Podcast') as paid-to-play based on AI classification
```

### 2. Admin Manual Override Flagging
**File**: `podcast_outreach/api/routers/admin_inbox.py` (lines 951-981)

When admin manually sets classification to "Pay-to-Play" via PATCH endpoint:
1. Updates `email_threads.classification = "Pay-to-Play"`
2. **Automatically updates** `media.is_paid_to_play = TRUE` for the associated podcast
3. Logs the admin action for audit trail

**Example log**:
```
Admin admin@podcastguestlaunch.com manually marked media 123 ('Tech Entrepreneurs Podcast') as paid-to-play
```

### 3. Documentation Updates
**File**: `EMAIL_CLASSIFICATION_API_DOCUMENTATION.md`

Added two new sections:
- **"Automatic Media Flagging (Pay-to-Play)"** under Classification Types (lines 64-83)
- **"Special Behavior: Pay-to-Play Classification"** under Admin PATCH endpoint (lines 361-368)

---

## How It Works

### Automatic Flagging Flow (AI Classification)

```
1. Podcast host replies: "We charge $500 per guest appearance"
   ↓
2. Nylas webhook receives inbound email
   ↓
3. AI booking assistant classifies: "Pay-to-Play"
   ↓
4. System updates email_threads.classification = "Pay-to-Play"
   ↓
5. System checks: if classification == "Pay-to-Play"
   ↓
6. System executes:
   UPDATE media
   SET is_paid_to_play = TRUE, updated_at = NOW()
   WHERE media_id = (SELECT media_id FROM email_threads WHERE ...)
   ↓
7. System logs: "Automatically marked media X as paid-to-play"
   ↓
8. Future discovery/matching workflows can filter out this podcast
```

### Manual Flagging Flow (Admin Override)

```
1. Admin views thread in admin inbox
   ↓
2. Admin manually sets classification to "Pay-to-Play"
   ↓
3. PATCH /api/admin/inbox/threads/{thread_id}/classification
   Body: {"classification": "Pay-to-Play"}
   ↓
4. System updates email_threads.classification = "Pay-to-Play"
   ↓
5. System checks: if classification == "Pay-to-Play"
   ↓
6. System executes:
   UPDATE media
   SET is_paid_to_play = TRUE, updated_at = NOW()
   WHERE media_id = (SELECT media_id FROM email_threads WHERE ...)
   ↓
7. System logs: "Admin X manually marked media Y as paid-to-play"
   ↓
8. Podcast permanently flagged as paid in database
```

---

## Database Schema

### Media Table Field
**File**: `podcast_outreach/database/schema.py` (lines 294-303)

```sql
-- Paid-to-play tracking
is_paid_to_play BOOLEAN DEFAULT FALSE,

-- Index for efficient filtering
CREATE INDEX IF NOT EXISTS idx_media_is_paid_to_play
ON media(is_paid_to_play)
WHERE is_paid_to_play = TRUE;

COMMENT ON COLUMN media.is_paid_to_play IS
    'Indicates whether this podcast requires payment for guest appearances (paid-to-play model).
    NOTE: This is NOT related to placement "paid" status which means we paid to appear.';
```

---

## Code Implementation

### Webhook Handler (nylas_webhooks.py:868-898)

```python
# If classified as Pay-to-Play, flag the media as paid-to-play
if classification == "Pay-to-Play":
    media_update_result = await db.execute("""
        UPDATE media
        SET is_paid_to_play = TRUE,
            updated_at = NOW()
        WHERE media_id = (
            SELECT media_id
            FROM email_threads
            WHERE nylas_thread_id = $1
            AND media_id IS NOT NULL
        )
    """, thread_id)

    # Get the media_id for logging
    media_info = await db.fetch_one("""
        SELECT media_id, m.name as media_name
        FROM email_threads et
        LEFT JOIN media m ON et.media_id = m.media_id
        WHERE et.nylas_thread_id = $1
    """, thread_id)

    if media_info and media_info['media_id']:
        logger.info(
            f"[DRAFT-BG] 💰 Automatically marked media {media_info['media_id']} "
            f"('{media_info['media_name']}') as paid-to-play based on AI classification"
        )
    else:
        logger.warning(
            f"[DRAFT-BG] Pay-to-Play classification detected but no media_id found for thread {thread_id}"
        )
```

### Admin Override (admin_inbox.py:951-981)

```python
# If manually classified as Pay-to-Play, flag the media as paid-to-play
if classification == "Pay-to-Play":
    media_update_result = await db.execute("""
        UPDATE media
        SET is_paid_to_play = TRUE,
            updated_at = NOW()
        WHERE media_id = (
            SELECT media_id
            FROM email_threads
            WHERE nylas_thread_id = $1
            AND media_id IS NOT NULL
        )
    """, thread_id)

    # Get the media_id for logging
    media_info = await db.fetch_one("""
        SELECT media_id, m.name as media_name
        FROM email_threads et
        LEFT JOIN media m ON et.media_id = m.media_id
        WHERE et.nylas_thread_id = $1
    """, thread_id)

    if media_info and media_info['media_id']:
        logger.info(
            f"Admin {current_user.get('email')} manually marked media {media_info['media_id']} "
            f"('{media_info['media_name']}') as paid-to-play"
        )
    else:
        logger.warning(
            f"Pay-to-Play classification set by admin but no media_id found for thread {thread_id}"
        )
```

---

## Key Features

### ✅ Automatic Detection
- AI automatically classifies "Pay-to-Play" responses
- No manual intervention required for most cases

### ✅ Manual Override Support
- Admins can manually classify as "Pay-to-Play"
- Same automatic flagging behavior applies

### ✅ Persistent Flagging
- Once flagged, podcast remains marked as paid-to-play
- Not automatically unflagged if classification changes later
- Prevents accidental re-matching with free-only clients

### ✅ Comprehensive Logging
- Every auto-flagging action logged with:
  - Media ID and podcast name
  - Who triggered it (AI or admin email)
  - Timestamp via `updated_at`

### ✅ Safe Handling
- Checks for NULL media_id before updating
- Warnings logged if thread has no associated media
- Errors don't block classification update

---

## Use Cases

### 1. Automatic Filtering in Discovery
When generating new podcast matches, the system can:
```sql
SELECT * FROM media
WHERE is_paid_to_play = FALSE  -- Exclude paid podcasts
AND quality_score >= 50
LIMIT 100
```

### 2. Client Preference Filtering
```python
# For clients who don't want paid placements
if client.exclude_paid_podcasts:
    query += " AND m.is_paid_to_play = FALSE"
```

### 3. Analytics & Reporting
```sql
-- Count paid vs free podcasts in database
SELECT
    is_paid_to_play,
    COUNT(*) as count
FROM media
GROUP BY is_paid_to_play;

-- Find recently flagged paid podcasts
SELECT media_id, name, updated_at
FROM media
WHERE is_paid_to_play = TRUE
ORDER BY updated_at DESC
LIMIT 20;
```

### 4. Admin Dashboard Insights
Show admins which podcasts were recently identified as paid-to-play to understand market trends.

---

## Testing

### Test Automatic Flagging (AI Classification)

1. Send a pitch to a test podcast
2. Reply from podcast: "We charge $300 per episode for guest appearances"
3. Webhook receives reply
4. Check logs for:
   ```
   [DRAFT-BG] Updated thread abc123 with classification: Pay-to-Play
   [DRAFT-BG] 💰 Automatically marked media 456 ('Test Podcast') as paid-to-play based on AI classification
   ```
5. Verify database:
   ```sql
   SELECT is_paid_to_play, updated_at
   FROM media
   WHERE media_id = 456;
   -- Should return: is_paid_to_play = TRUE
   ```

### Test Manual Flagging (Admin Override)

```bash
# 1. Get a thread_id from admin inbox
curl "https://api.podcastguestlaunch.com/api/admin/inbox/threads?account_id=1" \
  -H "Cookie: pgl_session_id=..."

# 2. Manually classify as Pay-to-Play
curl -X PATCH "https://api.podcastguestlaunch.com/api/admin/inbox/threads/xyz789/classification" \
  -H "Cookie: pgl_session_id=..." \
  -H "Content-Type: application/json" \
  -d '{"classification": "Pay-to-Play"}'

# 3. Check response
{
  "status": "success",
  "thread_id": "xyz789",
  "classification": "Pay-to-Play",
  "updated_by": "admin@podcastguestlaunch.com"
}

# 4. Check logs for:
# Admin admin@podcastguestlaunch.com manually marked media 123 ('Business Podcast') as paid-to-play

# 5. Verify database
SELECT is_paid_to_play FROM media WHERE media_id = 123;
-- Should return: TRUE
```

---

## Edge Cases Handled

### 1. Thread Without Media ID
**Scenario**: Email thread exists but `media_id` is NULL

**Behavior**:
- Classification still updates to "Pay-to-Play"
- Media flagging skipped (no media to flag)
- Warning logged: "Pay-to-Play classification detected but no media_id found for thread X"

### 2. Classification Update Failure
**Scenario**: Database error during classification update

**Behavior**:
- Error logged but doesn't crash webhook
- Draft generation continues
- Error message: "Failed to update classification for thread X: {error}"

### 3. Media Already Flagged
**Scenario**: Podcast already marked as `is_paid_to_play = TRUE`

**Behavior**:
- UPDATE statement executes (idempotent)
- `updated_at` timestamp refreshed
- No duplicate logging issues

---

## Monitoring & Debugging

### Check Recent Pay-to-Play Flagging
```sql
SELECT
    m.media_id,
    m.name,
    m.is_paid_to_play,
    m.updated_at,
    COUNT(et.thread_id) as pay_to_play_threads
FROM media m
LEFT JOIN email_threads et ON et.media_id = m.media_id AND et.classification = 'Pay-to-Play'
WHERE m.is_paid_to_play = TRUE
GROUP BY m.media_id, m.name, m.is_paid_to_play, m.updated_at
ORDER BY m.updated_at DESC
LIMIT 20;
```

### Find Threads That Triggered Flagging
```sql
SELECT
    et.nylas_thread_id,
    et.subject,
    et.classification,
    et.created_at,
    m.media_id,
    m.name as podcast_name,
    m.is_paid_to_play
FROM email_threads et
JOIN media m ON et.media_id = m.media_id
WHERE et.classification = 'Pay-to-Play'
ORDER BY et.created_at DESC;
```

### Check Logs
Search application logs for:
- `"Automatically marked media"` - AI auto-flagging
- `"manually marked media"` - Admin manual flagging
- `"Pay-to-Play classification detected but no media_id"` - Edge case warnings

---

## Future Enhancements (Optional)

1. **Unflagging Support**: Add admin endpoint to manually unflag if incorrectly classified
2. **Bulk Operations**: Add endpoint to bulk flag/unflag multiple podcasts
3. **Pricing Extraction**: Parse email to extract actual price mentioned
4. **Historical Tracking**: Store pay-to-play detection history in separate table
5. **Client Notifications**: Alert clients when they receive pay-to-play responses

---

## Files Modified

1. `podcast_outreach/api/routers/nylas_webhooks.py` - Webhook auto-flagging (lines 868-898)
2. `podcast_outreach/api/routers/admin_inbox.py` - Admin override flagging (lines 951-981)
3. `EMAIL_CLASSIFICATION_API_DOCUMENTATION.md` - Documentation updates

---

## Related Documentation

- `EMAIL_CLASSIFICATION_API_DOCUMENTATION.md` - Full API documentation
- `CLASSIFICATION_IMPLEMENTATION_COMPLETE.md` - Classification system overview
- `podcast_outreach/database/schema.py` - Database schema reference

---

**Status**: ✅ **COMPLETE**

The system now automatically flags podcasts as paid-to-play when AI or admins classify responses accordingly, enabling better filtering and matching in future workflows.
