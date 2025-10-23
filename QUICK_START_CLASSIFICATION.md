# Quick Start: AI Email Classification System

## 🚀 Deploy in 3 Steps

### Step 1: Run Migration
```bash
venv/Scripts/python.exe add_classification_to_email_threads.py
```

Expected output:
```
============================================================
EMAIL THREADS CLASSIFICATION MIGRATION
============================================================
✅ Successfully added classification column to email_threads
✅ Created index idx_email_threads_classification
✅ Migration completed successfully
```

---

### Step 2: Test with Real Data
```bash
venv/Scripts/python.exe test_classification_system.py
```

This will:
- Use **REAL booking_reply_assistant** AI service
- Classify 10 unclassified threads from your database
- Update `email_threads.classification` field
- Show classification distribution

---

### Step 3: Use in Production

Restart your API server - classification now happens automatically!

**When a podcast host replies:**
1. Nylas webhook receives email → `POST /webhooks/nylas/events`
2. Booking assistant generates draft → Classifies email
3. Classification saved → `UPDATE email_threads SET classification = 'Accepted'`
4. Frontend can filter → `GET /inbox/threads?classification=Accepted`

---

## 📊 Test Options

```bash
# Just show current stats (no classification)
venv/Scripts/python.exe test_classification_system.py --stats-only

# Dry run - see what would happen without saving
venv/Scripts/python.exe test_classification_system.py --dry-run

# Classify 50 threads
venv/Scripts/python.exe test_classification_system.py --limit 50

# Re-classify ALL threads (even already classified)
venv/Scripts/python.exe test_classification_system.py --all --limit 100
```

---

## 🎯 Frontend Integration

### Filter by classification
```javascript
// Get accepted responses
fetch('/inbox/threads?classification=Accepted')

// Get questions/conditional responses
fetch('/inbox/threads?classification=Conditional')

// Get rejections
fetch('/inbox/threads?classification=Topic-based rejection')
```

### Display classification
```javascript
{
  "threads": [
    {
      "thread_id": "abc123",
      "subject": "Re: Guest Inquiry",
      "classification": "Conditional",  // ← Use this
      "from_name": "Jane Doe",
      ...
    }
  ]
}
```

---

## 🔍 Monitoring

### Check classification distribution
```bash
venv/Scripts/python.exe test_classification_system.py --stats-only
```

### Watch webhook logs
```bash
# Look for these log messages:
[DRAFT-BG] Updated thread {thread_id} with classification: Conditional
```

### Query database directly
```sql
SELECT classification, COUNT(*)
FROM email_threads
WHERE classification IS NOT NULL
GROUP BY classification
ORDER BY COUNT(*) DESC;
```

---

## 🏷️ Classification Types

| Classification | Meaning |
|---|---|
| `Accepted` | Confirmed booking |
| `Conditional` | Questions/requirements before booking |
| `No Guests` | Podcast doesn't accept guests |
| `Identity-based rejection` | Demographics mismatch |
| `Topic-based rejection` | Subject matter mismatch |
| `Qualification-based rejection` | Soft rejection (can challenge) |
| `Pay-to-Play` | Paid placement only |
| `Others` | Miscellaneous |

---

## ✅ Verification Checklist

- [ ] Migration completed successfully
- [ ] Test script classifies threads
- [ ] Database has classification data
- [ ] API returns classification in response
- [ ] Filtering by classification works
- [ ] Webhook updates classification on new replies

---

## 🆘 Troubleshooting

**No threads found to classify**
- Make sure you have email threads in database
- Check that threads have inbound messages

**Classification shows 'unknown'**
- Check booking assistant logs
- Verify email content is valid
- Try with `--dry-run` first

**API doesn't show classification**
- Restart API server after migration
- Check that migration ran successfully
- Verify column exists: `\d email_threads` in psql

---

## 📚 Full Documentation

See `CLASSIFICATION_IMPLEMENTATION_SUMMARY.md` for complete details.
