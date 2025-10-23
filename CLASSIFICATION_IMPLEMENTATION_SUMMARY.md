# Email Thread Classification Implementation

## Summary

Successfully implemented AI-powered content-based classification for email threads in the inbox system. This replaces the previous database-state-based classification with intelligent conversation analysis from the booking assistant.

## What Changed

### 1. Database Schema (`add_classification_to_email_threads.py`)
- **Added column**: `email_threads.classification` (VARCHAR 100)
- **Added index**: `idx_email_threads_classification` for efficient filtering
- **Migration script**: Ready to run with `venv/Scripts/python.exe add_classification_to_email_threads.py`

### 2. Webhook Handler (`api/routers/nylas_webhooks.py`)
- **Updated**: `_generate_draft_background()` function (lines 845-869)
- **Behavior**: After AI draft generation succeeds, classification is automatically saved to `email_threads` table
- **Error handling**: Classification update failures don't block draft generation

### 3. Inbox API (`api/routers/inbox.py`)
- **Added parameter**: `classification` query parameter to `GET /inbox/threads`
- **Updated query**: Classification now uses AI-generated value with fallback to legacy logic
- **Filtering**: Users can filter threads by classification type

### 4. API Schemas (`api/schemas/inbox_schemas.py`)
- **Updated**: `EmailThread` model includes classification field with description
- **Documentation**: Field description lists all classification types

## Classification Types

The booking assistant AI classifies emails into these categories:

1. **Accepted** - Confirmed booking ("We'd love to have you!")
2. **Conditional** - Questions/requirements before booking
3. **No Guests** - Dead end, podcast doesn't accept guests
4. **Identity-based rejection** - Demographics mismatch (e.g., "we only accept women")
5. **Topic-based rejection** - Subject matter mismatch (e.g., "we only accept tech guests")
6. **Qualification-based rejection** - Soft rejection that can be challenged
7. **Pay-to-Play** - Paid placement only
8. **Others** - Miscellaneous responses

## How It Works

### Automatic Classification Flow

```
1. Podcast host replies to pitch
   ↓
2. Nylas webhook receives inbound email
   ↓
3. System stores email in database
   ↓
4. Background task generates AI draft reply
   ↓
5. Booking assistant classifies the email
   ↓
6. Classification saved to email_threads.classification
   ↓
7. Frontend can filter/display by classification
```

### API Usage Examples

#### Get all threads (includes classification)
```bash
curl "https://api.podcastguestlaunch.com/inbox/threads?folder=inbox" \
  -H "Cookie: pgl_session_id=..."
```

Response:
```json
{
  "threads": [
    {
      "thread_id": "abc123",
      "subject": "Re: Guest Inquiry",
      "classification": "Conditional",
      "from_name": "Jane Doe",
      ...
    }
  ]
}
```

#### Filter by classification type
```bash
curl "https://api.podcastguestlaunch.com/inbox/threads?classification=Accepted" \
  -H "Cookie: pgl_session_id=..."
```

#### Filter by rejection types
```bash
curl "https://api.podcastguestlaunch.com/inbox/threads?classification=Topic-based%20rejection" \
  -H "Cookie: pgl_session_id=..."
```

## Backward Compatibility

- **Existing threads**: Will have `NULL` classification until they receive a new reply
- **Legacy classification**: Still available as fallback in query logic
- **No breaking changes**: API continues to work for threads without classification

## Testing

### Run Migration
```bash
venv/Scripts/python.exe add_classification_to_email_threads.py
```

### Run AI Classification Test Suite

The test suite uses the **REAL booking_reply_assistant** service to classify actual email threads from your database.

```bash
# Basic test - classify 10 unclassified threads
venv/Scripts/python.exe test_classification_system.py

# Classify ALL threads (including already classified)
venv/Scripts/python.exe test_classification_system.py --all

# Process more threads
venv/Scripts/python.exe test_classification_system.py --limit 50

# Dry run - see what would be classified without saving
venv/Scripts/python.exe test_classification_system.py --dry-run

# Just show statistics
venv/Scripts/python.exe test_classification_system.py --stats-only
```

**What the test does:**
1. ✅ Fetches real email threads from your database
2. ✅ Gets the latest inbound message from each thread
3. ✅ Uses **classify_node** AI (same classifier as production, but classification ONLY)
4. ✅ AI classifies the email (Accepted, Conditional, Rejection types, etc.)
5. ✅ Updates `email_threads.classification` field in database
6. ✅ Shows before/after statistics
7. ✅ **Does NOT generate draft emails** (classification only, no database pollution)

**Example output:**
```
======================================================================
TEST: AI-POWERED EMAIL CLASSIFICATION
======================================================================
Mode: UNCLASSIFIED ONLY
Limit: 10 threads

📥 Fetching threads from database...
✅ Found 10 threads to classify

[1/10] Processing: Re: Guest opportunity for your client...
    ✅ (none) → Conditional
[2/10] Processing: Thanks for reaching out...
    ✅ (none) → Accepted
[3/10] Processing: We only accept tech founders...
    ✅ (none) → Topic-based rejection

======================================================================
CLASSIFICATION SUMMARY
======================================================================
Total processed: 10
Successful: 10
Failed: 0

📊 Classification Distribution:
   Conditional: 4
   Accepted: 3
   Topic-based rejection: 2
   Pay-to-Play: 1
```

### Manual Testing
1. Send a test pitch to a podcast
2. Wait for podcast host to reply
3. Check webhook logs for classification update
4. Query `/inbox/threads` to see classification
5. Try filtering: `/inbox/threads?classification=Accepted`

## Benefits

✅ **Content-aware**: Classification reflects actual conversation content
✅ **Automatic**: No manual tagging needed
✅ **Actionable**: Users can prioritize responses by type
✅ **Granular**: 8 classification types vs previous 3
✅ **Intelligent**: Uses AI analysis instead of database state
✅ **Filterable**: Backend filtering for efficient queries

## Files Modified

1. `add_classification_to_email_threads.py` - NEW migration script
2. `test_classification_system.py` - NEW test script
3. `podcast_outreach/api/routers/nylas_webhooks.py` - Updated webhook handler
4. `podcast_outreach/api/routers/inbox.py` - Updated inbox endpoint
5. `podcast_outreach/api/schemas/inbox_schemas.py` - Updated schemas

## Next Steps

### Frontend Integration
1. Add classification badges/chips in inbox UI
2. Add classification filter dropdown
3. Show classification in thread detail view
4. Color-code by classification type

### Optional Enhancements
1. Add manual classification override endpoint
2. Add classification analytics/reporting
3. Create classification changelog/audit trail
4. Add bulk reclassification tool for admins

## Monitoring

Watch for these log messages:
- `[DRAFT-BG] Updated thread {thread_id} with classification: {classification}` - Success
- `[DRAFT-BG] Failed to update classification for thread {thread_id}` - Error
- Check classification distribution: Run test script

## Support

For issues or questions:
- Check webhook logs: `/webhooks/nylas/events`
- Run test script: `venv/Scripts/python.exe test_classification_system.py`
- Verify migration: Check `email_threads` table schema
