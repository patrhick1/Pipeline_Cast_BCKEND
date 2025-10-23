# Email Thread Examples - Optional Future Feature

> **STATUS: OPTIONAL - NOT REQUIRED FOR SYSTEM TO WORK**
>
> The booking reply assistant currently works WITHOUT any examples in the `email_thread_examples` table. This feature will become useful in the future when you have many successful placements to learn from.

## Overview

The `email_thread_examples` table stores successful email responses for **few-shot learning**. The AI uses these examples to learn:
- **Tone**: Professional, warm, concise
- **Structure**: Short responses that address specific concerns
- **Style**: What converts (no fluff, direct answers)

**This is NOT a template system.** Examples are actual successful emails that worked, used to teach the AI how to write better drafts.

## Why This Is Currently Skipped

**Prerequisites for this to be useful:**
1. You need at least 20-30 successful placements with positive outcomes
2. You need diverse scenarios (accepted, conditional, soft rejections that converted)
3. You need consistent response patterns that led to bookings

**Current system works with:**
- ✅ AI prompts (stored in `prompt_templates` table)
- ✅ Campaign/client context (from `campaigns`, `media_kits`, `people` tables)
- ✅ Podcast context (from `media` table)
- ⏸️ Email examples (optional, for style tuning)

## How It Works (Technical Details)

### Current Implementation: Classification Matching

The system in `podcast_outreach/services/inbox/booking_reply_assistant.py:64` includes a node called `get_example_threads_node` that:

1. **Classifies the incoming email** (Accepted, Conditional, Rejection types, etc.)
2. **Queries for matching examples** from `email_thread_examples` table:
   ```sql
   SELECT thread_description, example_response, outcome
   FROM email_thread_examples
   WHERE classification = $1 OR classification = 'general'
   ORDER BY success_rating DESC, created_at DESC
   LIMIT 5
   ```
3. **Injects examples into the AI prompt** to provide context on tone/style
4. **If no examples found**: System continues without them (works fine)

### Workflow Position

```
Email received → Classify → Get DB context → Get examples → Generate draft
                                                    ↓
                                            (optional, can be empty)
```

The AI receives examples in this format:
```
--- Example Thread ---
Scenario: Host asked for availability and bio
Response: Hi Sarah,

Thank you for your interest! John is available Tuesday 2-4pm EST or Thursday 10am-12pm EST.

Here is his bio: [link]

Best,
Aidrian
Outcome: Host confirmed booking within 24 hours
```

## Future Enhancement: Semantic Search with Embeddings

**Why embeddings matter:**
When you have 100+ examples, classification matching becomes limiting. A "Conditional" email asking for availability is different from a "Conditional" email asking for bio.

**Future schema addition:**
```sql
-- Add embedding column for semantic search
ALTER TABLE email_thread_examples
ADD COLUMN embedding vector(1536);  -- OpenAI text-embedding-3-small

-- Create index for fast vector search
CREATE INDEX idx_email_examples_embedding
ON email_thread_examples
USING ivfflat (embedding vector_cosine_ops);
```

**Future query (with embeddings):**
```sql
-- Find semantically similar examples, not just exact classification
SELECT thread_description, example_response, outcome
FROM email_thread_examples
ORDER BY embedding <-> $1  -- Cosine similarity to incoming email
LIMIT 5
```

This would find examples that are semantically similar to the incoming email, regardless of classification label.

## How to Add Examples (When Ready)

### Step 1: Find Successful Emails

Query for outbound emails that led to successful placements:

```sql
-- Find successful responses from completed/scheduled placements
SELECT
    em.body_text as our_response,
    em.subject,
    em.message_date,
    p.current_status as placement_status
FROM email_messages em
JOIN email_threads et ON em.thread_id = et.thread_id
JOIN placements p ON et.placement_id = p.placement_id
WHERE em.direction = 'outbound'
  AND em.created_by IS NOT NULL  -- Sent by staff, not auto-generated
  AND em.body_text IS NOT NULL
  AND LENGTH(em.body_text) > 50
  AND p.current_status IN ('scheduling', 'scheduled', 'recorded', 'completed')
ORDER BY em.message_date DESC
LIMIT 50;
```

### Step 2: Classify and Add to Database

Review each successful email and determine its classification:

| Classification | When to Use |
|----------------|-------------|
| `Accepted` | Host agreed to booking |
| `Conditional` | Host asked for more info (availability, bio, etc.) |
| `Qualification-based rejection` | Host rejected but we turned it around |
| `general` | Generic good responses that work anywhere |

**SQL Template:**
```sql
INSERT INTO email_thread_examples (
    classification,
    thread_description,
    example_response,
    outcome,
    success_rating
) VALUES (
    'Conditional',  -- Match AI classification labels exactly
    'Host asked for client availability and recording format',  -- Brief scenario
    'Hi Sarah,

Thank you for your interest! John is available Tuesday 2-4pm EST or Thursday 10am-12pm EST.

For format, he is flexible and can discuss leadership strategies for 45-60 minutes.

Best,
Aidrian',  -- ACTUAL email that worked (no placeholders!)
    'Host confirmed recording for Thursday within 24 hours',  -- What happened
    5  -- Rating 1-5 (5 = excellent, use this as priority example)
);
```

### Example 1: Conditional Response (Availability)

```sql
INSERT INTO email_thread_examples (
    classification, thread_description, example_response, outcome, success_rating
) VALUES (
    'Conditional',
    'Host confirmed interest and asked for scheduling',
    'Hi Dr. Pinkston,

Wonderful! Sarah is excited to join your show.

She is available next Tuesday 3-5pm EST or Thursday 10am-12pm EST. Do any of these work for you?

Best,
Aidrian',
    'Scheduled recording for Tuesday within 48 hours',
    5
);
```

### Example 2: Accepted Response (Confirmation)

```sql
INSERT INTO email_thread_examples (
    classification, thread_description, example_response, outcome, success_rating
) VALUES (
    'Accepted',
    'Host agreed to feature client, asked for calendar invite',
    'Hi Michael,

Thank you! I will send you a calendar invite for Thursday, March 15th at 2pm EST.

Looking forward to it.

Best,
Aidrian',
    'Recording completed successfully',
    5
);
```

## Success Rating Guide

| Rating | When to Use |
|--------|-------------|
| **5** | Perfect example - concise, effective, led to immediate booking |
| **4** | Very good - worked well but could be slightly better |
| **3** | Good - got the job done, average success |
| **2** | Okay - successful but too wordy or could be improved |
| **1** | Acceptable - worked but not ideal |

**Tip:** Only add examples with rating 4-5. The AI prioritizes higher-rated examples.

## Quality Checklist

Before adding an example, verify:

✅ **Led to successful outcome** (booking/scheduling/positive response)
✅ **Concise and professional tone** (3-5 sentences ideal)
✅ **No placeholders** - This is an ACTUAL email that worked
✅ **Addresses specific concern** - Not generic fluff
✅ **Proper classification** - Matches AI classification labels exactly

❌ **Avoid:**
- Template-style responses with `[Client Name]` placeholders
- Overly long responses (>200 words)
- Generic responses that don't address specific concerns
- Responses that worked but weren't great

## Monitoring Examples

Check which examples are stored:

```sql
-- View all examples ordered by rating
SELECT
    classification,
    success_rating,
    LEFT(thread_description, 60) as scenario,
    LEFT(example_response, 100) as response_preview,
    created_at
FROM email_thread_examples
ORDER BY success_rating DESC, created_at DESC;
```

## How Many Examples Do You Need?

### Minimum (to start testing)
- 3-5 examples per category
- Focus on: `Conditional`, `Accepted`, `general`

### Ideal (for production)
- 10-15 examples per category
- Variety of scenarios within each classification
- Mix of ratings (mostly 4-5)

### Long-term (with embeddings)
- 50-100+ examples total
- Semantic search replaces classification matching
- Continuous improvement from new successful emails

## Next Steps (When Ready)

1. **Wait for successful placements** - You need real data to learn from
2. **Run the SQL query** to find 20-30 successful email responses
3. **Review and classify** each response
4. **Add 3-5 best examples** to the database using the SQL template
5. **Test the system** - Generate drafts and see if quality improves
6. **Iterate** - Continuously add new successful examples

## When to Revisit This Feature

**Trigger points to implement:**
- ✅ You have 30+ completed placements
- ✅ You notice recurring email patterns that work well
- ✅ You want more consistent AI draft quality
- ✅ You have staff time to curate successful examples

**Until then:** The system works fine without examples using AI prompts + database context.

## Summary

- **Purpose**: Few-shot learning to improve AI draft tone/style
- **Status**: Optional, system works without it
- **Current**: Simple classification matching (no embeddings yet)
- **Future**: Semantic search with embeddings when you have 100+ examples
- **Prerequisites**: Need many successful placements to learn from
- **Action**: Skip for now, revisit when you have 30+ successful placements

Remember: **Quality over quantity**. 5 excellent examples beat 50 mediocre ones.
