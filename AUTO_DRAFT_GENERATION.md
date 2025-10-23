# Automatic AI Draft Generation

## Overview

The system now automatically generates AI-powered draft replies whenever a podcast host responds to an outreach email. This happens in real-time via Nylas webhooks, providing instant, context-aware draft responses for every reply.

## How It Works

### 1. Host Sends Reply

When a podcast host replies to your pitch email:
- Email arrives in your inbox
- Nylas detects the new message
- Webhook fires with `message.created` event

### 2. Webhook Processing

The Nylas webhook handler (`podcast_outreach/api/routers/nylas_webhooks.py:257-405`) processes the reply:

```python
# Detect REAL reply from podcast host (line 328)
logger.info(f"Detected REAL reply in thread {thread_id} for pitch {pitch_in_thread['pitch_id']}")

# Update pitch state to replied (line 337-346)
await pitch_queries.update_pitch_in_db(
    pitch_in_thread['pitch_id'],
    {"pitch_state": "replied", "reply_bool": True, "reply_ts": datetime.now(timezone.utc)}
)

# Store email content in database (line 360-375)
await store_email_message(
    nylas_message_id=message_id,
    nylas_thread_id=thread_id,
    sender_email=from_email,
    sender_name=from_name,
    subject=subject,
    body=body,
    direction="inbound"
)

# --- AUTOMATIC AI DRAFT GENERATION (line 377-405) ---
draft_result = await booking_reply_assistant.generate_reply_draft(
    nylas_thread_id=thread_id,
    email_text=body or snippet or "",
    subject=subject or "",
    sender_email=from_email,
    sender_name=from_name
)
```

### 3. AI Processing Pipeline

The booking reply assistant runs through a LangGraph workflow:

**Step 1: Spam Filter**
- Determines if email is spam/irrelevant
- Skips processing if not related to podcast booking

**Step 2: Classification**
- Categorizes reply into 8 types:
  - ✅ Accepted
  - ❓ Conditional (needs more info)
  - 🚫 Identity-based rejection
  - 🚫 Topic-based rejection
  - 🚫 Qualification-based rejection
  - 💰 Pay-to-Play
  - 🙅 No Guests
  - 🤷 Others

**Step 3: Context Extraction**
- Queries PostgreSQL for comprehensive context:
  - Campaign details (bio, angles, keywords)
  - Client profile (name, email, social media)
  - Media kit (full bio, talking points, achievements, previous appearances)
  - Podcast info (name, host, description, website)
  - Original pitch content

**Step 4: Example Retrieval**
- Fetches successful email thread examples from `email_thread_examples` table
- Uses similar classification types for few-shot learning

**Step 5: Rejection Routing** (for rejection emails only)
- Analyzes if rejection is "Hard" (dead end) or "Soft" (can be challenged)
- For soft rejections:
  - Identifies challenge angles based on client strengths
  - Crafts persuasive counter-offer

**Step 6: Draft Generation**
- Uses Claude 3.5 Sonnet to generate context-aware response
- Emulates tone from successful example threads
- Includes placeholder text for dates/times
- Written in first person as Podcast Guest Relations Manager

**Step 7: Draft Editing**
- Removes fluff and unnecessary information
- Ensures response is concise and focused
- Verifies it only addresses what the sender asked

**Step 8: Draft Storage**
- Saves to `email_messages` table via DraftManager
- Links to existing thread for continuity
- Status: `draft` (ready for review/editing)

### 4. Result

The draft is now available in:
- Client inbox (via `/inbox/threads/{thread_id}/drafts` endpoint)
- Admin inbox (for staff review)
- Database (`email_messages` table with `message_status = 'draft'`)

## API Endpoints

### Manual Trigger (Optional)

If you want to manually regenerate a draft:

**Client Endpoint:**
```
POST /inbox/threads/{thread_id}/generate-reply
Authorization: Bearer {user_token}
```

**Admin Endpoint:**
```
POST /api/admin/inbox/threads/{thread_id}/generate-reply
Authorization: Bearer {staff_token}
```

**Response:**
```json
{
  "status": "success",
  "classification": "Conditional",
  "draft": "Hi Dr. Pinkston,\n\nWould you be able to share...",
  "final_draft": "Hi Dr. Pinkston,\n\nWould you be able to share...",
  "draft_id": 12345,
  "draft_status": "draft",
  "context_used": true,
  "rejection_type": null,
  "challenge_angles": [],
  "campaign_id": "uuid-here",
  "sender_email": "host@podcast.com",
  "sender_name": "Host Name",
  "subject": "Re: Podcast Guest Inquiry"
}
```

## Configuration

### Required Environment Variables

```bash
ANTHROPIC_API=your_anthropic_api_key  # For Claude 3.5 Sonnet
NYLAS_WEBHOOK_SECRET=your_webhook_secret
```

### Database Tables

**email_thread_examples** - Stores successful email examples for AI training
```sql
CREATE TABLE email_thread_examples (
    example_id SERIAL PRIMARY KEY,
    classification VARCHAR(50),
    thread_description TEXT NOT NULL,
    example_response TEXT NOT NULL,
    outcome TEXT,
    success_rating INTEGER CHECK (success_rating >= 1 AND success_rating <= 5),
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

**prompt_templates** - Stores AI prompt templates with version control
```sql
CREATE TABLE prompt_templates (
    template_id SERIAL PRIMARY KEY,
    template_name VARCHAR(100) UNIQUE NOT NULL,
    template_content TEXT NOT NULL,
    version INTEGER DEFAULT 1,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

## Smart Filtering

The system automatically filters out:
- Admin/staff messages (won't generate drafts for your own follow-ups)
- System emails (noreply@, @podcastguestlaunch.com)
- Spam and irrelevant emails

This ensures drafts are only generated for genuine host responses.

## Error Handling

If draft generation fails (e.g., API timeout, missing context):
- Webhook processing continues normally
- Error is logged but doesn't block other operations
- Status returned: `"status": "error", "error": "error message"`
- You can manually retry via the API endpoint

## Example Workflow

### Scenario: Host Asks for Availability

**Host Reply:**
```
Hi! Thanks for reaching out. I'd love to have your client on the show.
Could you provide some available dates next week? Our recording slots are
Tuesdays and Thursdays between 2-5pm EST.
```

**AI-Generated Draft:**
```
Hi [Host Name],

Thank you for your interest! I'd be happy to check [Client Name]'s
availability for next week.

Could you confirm if the following times work:
[PLACEHOLDER: Insert 2-3 specific Tuesday/Thursday time slots between 2-5pm EST]

Once you confirm your preferred slot, I can send over a calendar invite.

Best regards,
Aidrian
Podcast Guest Relations Manager
```

### Scenario: Soft Rejection

**Host Reply:**
```
Thanks for reaching out, but we typically only feature guests who have
published books. Does your client have any published works?
```

**AI Classification:** Qualification-based rejection (Soft Rejection)

**Challenge Angles Identified:**
1. Client has extensive published articles in major publications
2. Client is working on a book (due Q3 2025)
3. Client has been featured on 15+ podcasts as an expert

**AI-Generated Draft:**
```
Hi [Host Name],

Thank you for clarifying. While [Client Name] hasn't published a traditional
book yet, they have:

- Published 25+ articles in [Major Publications]
- Been featured as an expert on 15+ podcasts including [Notable Shows]
- Currently working on a book scheduled for release in Q3 2025

Would any of these credentials qualify them for your show?

Best regards,
Aidrian
```

## Monitoring & Analytics

Track AI draft generation via logs:

```
INFO: Detected REAL reply in thread {thread_id} for pitch {pitch_id}
INFO: Automatically generating AI draft for thread {thread_id}
INFO: Email classified as: Conditional
INFO: AI draft generated successfully for thread {thread_id}.
      Classification: Conditional, Draft ID: 12345
```

## Training the AI

To improve draft quality, populate `email_thread_examples` with successful threads:

```sql
INSERT INTO email_thread_examples (
    classification, thread_description, example_response,
    outcome, success_rating
) VALUES (
    'Conditional',
    'Host asked for availability and episode format preferences',
    'Hi [Name],\n\nThank you for your interest! [Client] is available...',
    'Successfully scheduled recording',
    5
);
```

Higher `success_rating` (1-5) = Higher priority for AI learning.

## Next Steps

1. **Populate Example Threads** - Add 5-10 successful examples per classification type
2. **Configure Nylas Grant IDs** - Ensure campaigns have `nylas_grant_id` set in database
3. **Frontend Integration** - Add UI to display/edit generated drafts in inbox
4. **Monitor Performance** - Track classification accuracy and draft quality
5. **Adjust Prompts** - Update prompts in `reply_prompts.py` based on performance

## Troubleshooting

**Draft not generated automatically?**
- Check logs for webhook processing errors
- Verify email was detected as inbound from host (not admin)
- Confirm thread is linked to a pitch in database

**Draft saved but not showing in inbox?**
- Check `email_messages` table for `message_status = 'draft'`
- Verify `thread_id` matches the nylas_thread_id
- Ensure frontend is querying drafts endpoint

**Poor draft quality?**
- Add more example threads to `email_thread_examples`
- Review and refine prompts in `reply_prompts.py`
- Check context extraction (ensure all DB fields are populated)

## Files Modified

1. `podcast_outreach/api/routers/nylas_webhooks.py` (line 15, 377-405)
   - Added import for booking_reply_assistant
   - Added automatic draft generation after storing inbound message

2. `podcast_outreach/services/inbox/booking_reply_assistant.py` (new file)
   - Main orchestrator for AI draft generation

3. `podcast_outreach/services/inbox/reply_nodes.py` (new file)
   - LangGraph node implementations

4. `podcast_outreach/services/inbox/reply_prompts.py` (new file)
   - AI prompts for classification and generation

5. `podcast_outreach/database/schema.py`
   - Added `email_thread_examples` table
   - Added `prompt_templates` table

## Benefits

✅ **Instant Response** - Drafts generated within seconds of host reply
✅ **Context-Aware** - Uses full campaign, client, and podcast context
✅ **Consistent Quality** - Learns from successful example threads
✅ **Time Savings** - Eliminates manual draft writing for common responses
✅ **Smart Filtering** - Only processes genuine host replies
✅ **Rejection Handling** - Intelligently challenges soft rejections
✅ **Always Available** - Works 24/7 via webhooks
