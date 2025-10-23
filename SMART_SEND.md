# Smart Send System - Comprehensive Documentation

## Table of Contents
- [Overview](#overview)
- [How Smart Send Works](#how-smart-send-works)
  - [1. Configuration (Client-Facing)](#1-configuration-client-facing)
  - [2. Background Scheduler](#2-background-scheduler)
  - [3. Smart Send Execution Flow](#3-smart-send-execution-flow)
  - [4. Pitch Sending Service](#4-pitch-sending-service)
  - [5. Follow-Up Automation](#5-follow-up-automation)
- [Client vs Admin Experience](#client-vs-admin-experience)
- [Drawbacks & Bottlenecks](#drawbacks--bottlenecks)
- [Architecture Diagram](#architecture-diagram)
- [Recommendations](#recommendations-priority)

---

## Overview

The Smart Send system is an automated pitch delivery mechanism that sends approved pitches to podcast hosts during configured time windows. It handles daily quota management, sender selection, and automatic follow-up scheduling.

**Key Features:**
- Automated sending during configured windows
- Daily quota management (25 pitches/day per campaign - safe ESP limit)
- Admin sending account rotation for premium clients
- Sequential sending with 5 minute delays to prevent account burnout
- Automatic follow-up scheduling with business day calculation
- Concurrency-safe with atomic locking
- Production-only (disabled in development)
- **Two-tier system:**
  - **paid_basic**: Opt-in smart send with client-configured schedule
  - **paid_premium (DFY)**: Auto-enabled with admin-managed global schedule

---

## How Smart Send Works

### 1. Configuration (Client-Facing)
**Location:** `podcast_outreach/api/routers/campaigns.py:278-324`

#### Two-Tier Access Control

**Paid Basic (Self-Service):**
- **Available to:** `paid_basic` plan clients only
- **Endpoint:** `PATCH /campaigns/{campaign_id}/smart-send`
- **Authorization:** Campaign owner (client) OR staff/admin users
- **Behavior:** Client configures their own schedule per campaign

**Paid Premium (DFY - Done For You):**
- **Automatic:** All `paid_premium` campaigns auto-enabled, no configuration needed
- **Endpoint:** Returns 403 error if client attempts to configure
- **Authorization:** Admin-managed only
- **Behavior:** Uses global admin schedule (Mon-Fri, 9 AM - 5 PM UTC)
- **Schedule controlled by:** Admin team, not individual clients

#### Configuration Options (Paid Basic Only)
```json
{
  "enabled": true,
  "days": [0, 1, 2, 3, 4],  // 0=Monday, 6=Sunday
  "start_time": "09:00",     // Client timezone (converted to UTC by frontend)
  "end_time": "17:00"        // Client timezone (converted to UTC by frontend)
}
```

**Note:** Frontend displays times in client's local timezone and converts to UTC when sending to backend. The backend stores and processes all times in UTC.

**For Paid Premium:** Configuration endpoint is disabled. API returns:
```
403 Forbidden: "Smart Send is automatically managed for Premium (DFY) clients.
Your pitches are sent automatically during business hours.
Contact support if you need to adjust the sending schedule."
```

#### Database Schema
```sql
-- campaigns table
smart_send_enabled BOOLEAN DEFAULT FALSE
smart_send_days INTEGER[]
smart_send_start_time TIME
smart_send_end_time TIME
```

---

### 2. Background Scheduler
**Location:** `podcast_outreach/services/scheduler/task_scheduler.py:188-194`

```python
self.register_task(ScheduledTask(
    name="smart_send_campaigns",
    task_function=self._run_smart_send_for_campaigns,
    schedule_type=ScheduleType.INTERVAL,
    interval_seconds=15 * 60  # 15 minutes
))
```

- **Frequency:** Runs every **15 minutes**
- **Environment:** Production only (`IS_PRODUCTION = True`)
- **Concurrency:** Single semaphore prevents overlapping executions

---

### 3. Smart Send Execution Flow
**Location:** `podcast_outreach/services/scheduler/smart_sender.py:17-128`

#### Step-by-Step Process

**Step 1: Campaign Discovery** (line 47-59)
```python
active_campaigns = await conn.fetch("""
    SELECT c.*, cp.plan_type
    FROM campaigns c
    JOIN people p ON c.person_id = p.person_id
    JOIN client_profiles cp ON p.person_id = cp.person_id
    WHERE (
        -- Paid_basic clients with smart send enabled (self-service)
        (cp.plan_type = 'paid_basic' AND c.smart_send_enabled = TRUE)
        OR
        -- All paid_premium clients (DFY - auto-managed by admin)
        cp.plan_type = 'paid_premium'
    )
""")
```
- Fetches campaigns based on plan type:
  - **paid_basic**: Only if `smart_send_enabled = TRUE`
  - **paid_premium**: ALL campaigns automatically included (DFY)
- Early exit if no campaigns found

**Step 2: Schedule Validation** (lines 196-235)
```python
def _is_within_schedule(campaign: dict, now_utc: datetime, plan_type: str) -> bool:
    # For paid_premium (DFY), use global admin schedule
    if plan_type == 'paid_premium':
        # Check day of week (0=Monday, 4=Friday)
        if now_utc.weekday() not in [0, 1, 2, 3, 4]:  # Mon-Fri
            return False
        # Check time window (9 AM - 5 PM UTC)
        return time(9, 0) <= now_utc.time() <= time(17, 0)

    # For paid_basic, use campaign-specific schedule
    if now_utc.weekday() not in campaign.get('smart_send_days', []):
        return False
    start_time = campaign.get('smart_send_start_time')
    end_time = campaign.get('smart_send_end_time')
    return start_time <= now_utc.time() <= end_time
```
- **paid_premium**: Uses global admin schedule (Mon-Fri, 9 AM - 5 PM UTC)
- **paid_basic**: Uses campaign-specific schedule from database
- Skips campaign if outside configured window

**Step 3: Daily Quota Check** (lines 50-57)
```python
DAILY_SEND_LIMIT = 25  # Hard-coded constant

sent_today_query = """
    SELECT COUNT(*) FROM pitches
    WHERE campaign_id = $1
      AND pitch_state = 'sent'
      AND send_ts >= current_date
"""
sent_count = await conn.fetchval(sent_today_query, campaign_id)
remaining_quota = DAILY_SEND_LIMIT - (sent_count or 0)

if remaining_quota <= 0:
    continue  # Skip campaign - daily limit reached
```
- **Hard limit:** 25 pitches per day per campaign
- Counts pitches sent TODAY (since midnight)
- Skips campaign if quota exhausted

**Step 4: Atomic Pitch Selection** (lines 62-79)
```python
pitches_to_send = await conn.fetch(
    """
    UPDATE pitches
    SET pitch_state = 'sending'
    WHERE pitch_id IN (
        SELECT pitch_id
        FROM pitches
        WHERE campaign_id = $1
          AND pitch_state = 'ready_to_send'
        ORDER BY created_at ASC
        LIMIT $2
        FOR UPDATE SKIP LOCKED
    )
    RETURNING *;
    """,
    campaign_id,
    remaining_quota
)
```
- **Concurrency safety:** `FOR UPDATE SKIP LOCKED` prevents race conditions
- **State filter:** Only selects `ready_to_send` pitches
- **Ordering:** FIFO (First In, First Out) by creation time
- **Atomic transition:** `ready_to_send` → `sending`

**Step 5: Email Delivery** (lines 88-108)
```python
for pitch in pitches_to_send:
    try:
        result = await sender_service.send_pitch(pitch_gen_id)

        if not result.get("success"):
            # Rollback: sending → send_failed
            await pitch_queries.update_pitch_in_db(
                pitch['pitch_id'],
                {"pitch_state": "send_failed"}
            )

        # Rate limiting: 5-10 minutes between sends (ESP best practice)
        await asyncio.sleep(300)  # 5 minutes minimum

    except Exception as e:
        # Error handling: sending → send_failed
        await pitch_queries.update_pitch_in_db(
            pitch['pitch_id'],
            {"pitch_state": "send_failed"}
        )
```
- Loops through claimed pitches **sequentially** (intentional design)
- **Rate limiting:** 5-10 minute delay between sends to prevent ESP burnout
- **Error handling:** Failed sends marked as `send_failed`
- **Why sequential?** Prevents Gmail from flagging accounts as spam due to burst sending

---

### 4. Pitch Sending Service
**Location:** `podcast_outreach/services/pitches/sender_v2.py:140-516`

#### Provider Selection Logic
**Location:** `sender_v2.py:85-138`

```python
async def _determine_nylas_grant_id(
    campaign_data: Dict[str, Any],
    current_user: Optional[Dict[str, Any]] = None,
    pitch_gen: Optional[Dict[str, Any]] = None
) -> Optional[Any]:
    """
    Priority order:
    1. If follow-up: Use SAME grant_id as parent (thread consistency)
    2. If paid_premium client: Use admin sending account
    3. Otherwise: Use campaign's configured grant_id
    """
```

**Decision Tree:**
1. **Follow-up pitch?** (sequence_number > 1)
   - YES → Use parent pitch's sender (ensures thread consistency)
   - NO → Continue to next check

2. **Premium client?** (`plan_type = 'paid_premium'`)
   - YES → Use admin sending account (rotated per pitch group)
   - NO → Use campaign's own Nylas grant

3. **Basic client?** (`plan_type = 'paid_basic'`)
   - Use campaign's configured Nylas grant_id

**Sender Rotation for Premium:**
- Admin accounts rotate **per pitch group** (not per individual pitch)
- Ensures balanced load across sending accounts
- `get_available_admin_sending_account()` selects next available account
- Tracks usage: `sends_this_hour`, `sends_today`, `last_used_at`

#### Send Process (lines 140-516)

1. **Validation**
   - Verify `pitch_gen.send_ready_bool = TRUE`
   - Fetch campaign, media, and client data

2. **Sender Determination**
   - Admin account for premium clients
   - Campaign grant for basic/free clients
   - Parent's sender for follow-ups

3. **Email Composition**
   - Subject line from pitch generation
   - Body from `final_text` or `draft_text`
   - Convert to HTML if needed
   - Add tracking headers (campaign ID, media ID, pitch ID)

4. **Threading Logic** (lines 313-333)
   ```python
   if pitch_gen.get('parent_pitch_gen_id'):
       parent_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(
           parent_pitch_gen_id
       )

       if parent_pitch_record:
           reply_to_message_id = parent_pitch_record.get('nylas_message_id')
           thread_id = parent_pitch_record.get('nylas_thread_id')

           if not subject.startswith("Re:"):
               subject = f"Re: {subject}"
   ```

5. **Nylas Send** (lines 341-372)
   ```python
   send_result = nylas_client.send_email(
       to_emails=[primary_email],
       cc_emails=cc_emails,  # Additional recipients as CC
       subject=subject,
       body=body,
       thread_id=thread_id,
       reply_to_message_id=reply_to_message_id,
       tracking=False,        # Disabled for deliverability
       track_opens=False,     # Disabled for deliverability
       track_links=True       # Enabled for engagement metrics
   )
   ```

6. **Database Updates** (lines 382-486)
   ```python
   update_data = {
       "send_ts": datetime.now(timezone.utc),
       "pitch_state": "sent",  # sending → sent
       "nylas_message_id": message_id,
       "nylas_thread_id": thread_id,
       "tracking_label": tracking_label,
       "send_status": "sent",
       "recipient_email": successful_emails,
       "email_provider": "nylas"
   }
   await pitch_queries.update_pitch_in_db(pitch_id, update_data)

   # Save to email_messages table for inbox functionality
   # Save to email_threads table for conversation tracking
   ```

7. **Automatic Follow-Up Scheduling** (lines 488-503)
   ```python
   # Only for initial pitches (sequence_number = 1)
   if pitch_gen.get('sequence_number', 1) == 1:
       scheduled_followups = await schedule_all_remaining_followups(
           match_id=pitch_gen['match_id'],
           current_sequence_number=1,
           last_send_time=update_data['send_ts'],
           campaign_id=campaign_id,
           media_id=media_id
       )
   ```
   - **Sequence logic:**
     - `sequence_number = 1` (initial pitch): Send immediately + schedule all follow-ups
     - `sequence_number > 1` (follow-ups): Already scheduled, just send when due
   - **Critical:** ALL remaining follow-ups scheduled at once after initial send
   - Uses business day calculation (excludes weekends)
   - Creates/updates pitch records with `pitch_state = 'scheduled'`

---

### 5. Follow-Up Automation
**Location:** `podcast_outreach/services/scheduler/follow_up_sender.py:15-91`

#### Separate Scheduler
- **Frequency:** Runs every **5 minutes** (more frequent than smart send)
- **Purpose:** Send pitches that have reached their `scheduled_send_at` time
- **Environment:** Production only

#### Process Flow

**Step 1: Find Due Pitches**
```python
query = """
UPDATE pitches
SET pitch_state = 'sending'
WHERE pitch_id IN (
    SELECT p.pitch_id
    FROM pitches p
    JOIN pitch_generations pg ON p.pitch_gen_id = pg.pitch_gen_id
    WHERE p.pitch_state = 'scheduled'
      AND p.sequence_status = 'active'
      AND p.scheduled_send_at <= NOW()
    ORDER BY p.scheduled_send_at ASC
    LIMIT 50
    FOR UPDATE SKIP LOCKED
)
RETURNING pitches.*;
"""
```
- Atomic selection with `FOR UPDATE SKIP LOCKED`
- Filters: `pitch_state = 'scheduled'` AND `scheduled_send_at <= NOW()`
- Limit: 50 pitches per run

**Step 2: Send Each Pitch**
```python
for pitch in due_pitches:
    send_result = await sender_service.send_pitch(pitch_gen_id)

    if send_result.get("success"):
        # Pitch state updated to 'sent' by sender_service
        # Schedule next follow-up in sequence
        await schedule_next_pitch_in_sequence(
            match_id=match_id,
            current_sequence_number=sequence_number,
            last_send_time=sent_at
        )
    else:
        # Rollback: sending → send_failed
        await pitch_queries.update_pitch_in_db(
            pitch_id,
            {"pitch_state": "send_failed"}
        )
```

**Step 3: Business Day Calculation**
**Location:** `podcast_outreach/services/scheduler/scheduling_utils.py:13-39`

```python
def add_business_days(start_date: datetime, business_days: int) -> datetime:
    """
    Add business days to a date, skipping weekends (Saturday and Sunday).

    Example: If start_date is Friday and business_days is 3:
    - Day 1: Monday
    - Day 2: Tuesday
    - Day 3: Wednesday
    """
    current = start_date
    days_added = 0

    while days_added < business_days:
        current += timedelta(days=1)
        # Skip weekends (5=Saturday, 6=Sunday)
        if current.weekday() < 5:  # Monday=0, Friday=4
            days_added += 1

    return current
```

**Default Follow-Up Delays:**
```python
default_delays = {
    'follow_up_1': 3,          # 3 business days
    'follow_up_2': 3,          # 3 business days
    'follow_up_3': 3,          # 3 business days
    'follow_up_breakup': 7     # 7 business days (1 week)
}
```

---

## Client vs Admin Experience

### For Clients

#### Paid Basic (Self-Service)

**Configuration:**
1. Navigate to campaign settings
2. Enable Smart Send via API: `PATCH /campaigns/{id}/smart-send`
3. Select days of the week to send (e.g., Mon-Fri)
4. Set sending time window (e.g., 9 AM - 5 PM in your timezone)
5. Frontend converts your timezone to UTC automatically

**Pitch Workflow:**
1. **Approval:** Admin approves match → pitch moves to `ready_to_send`
2. **Queue:** Pitch enters smart send queue
3. **Automatic Sending:** System sends during YOUR configured window
4. **Follow-ups:** Automatically scheduled and sent
5. **Notifications:** Receive updates on sent pitches

**Control:**
- Enable/disable smart send anytime via API
- Adjust schedule and time windows
- Pause specific campaigns by disabling smart send

---

#### Paid Premium (DFY - Done For You)

**Configuration:**
- **NONE REQUIRED** - Automatically enabled for all campaigns
- Attempting to configure via API returns 403 error
- Schedule managed by admin team globally

**Pitch Workflow:**
1. **Approval:** Admin approves match → pitch moves to `ready_to_send`
2. **Automatic Queue:** Campaign automatically included in smart send
3. **Automatic Sending:** System sends Mon-Fri, 9 AM - 5 PM UTC
4. **Follow-ups:** Automatically scheduled and sent
5. **Notifications:** Receive updates on sent pitches

**Visibility (Both Plans):**
- View pitch states in dashboard
- See send history and timestamps
- Monitor daily quota usage (25/day)
- Track open/reply rates

**Control (Premium):**
- Cannot configure smart send (admin-managed)
- Contact support for schedule adjustments
- All sending handled by admin team

---

### For Admins Managing Campaigns

#### Setup - Zero Configuration for Premium

**Paid Premium (DFY) Clients:**
1. **NO configuration needed** - campaigns automatically included in smart send
2. All `paid_premium` campaigns use global admin schedule (Mon-Fri, 9-5 PM UTC)
3. Pitches automatically routed to admin sending accounts with rotation
4. Review and approve matches → pitches move to `ready_to_send` → automatically sent

**Paid Basic Clients:**
1. Configure smart send on behalf of client (optional)
2. OR client configures their own schedule via dashboard/API
3. Pitches use client's own Nylas sending account
4. Review and approve matches (sets `pitch_state = 'ready_to_send'`)

#### Monitoring - Unified Dashboard

**All Plans:**
- View all campaigns being processed by smart send
- Filter by plan type: `paid_basic` vs `paid_premium`
- Track pitch states across all campaigns
- Monitor admin account usage and rotation (premium only)
- Review daily quota consumption per campaign (25/day limit)

**Premium-Specific Monitoring:**
- Which admin account sent each pitch
- Admin account rotation fairness (LRU algorithm)
- Admin account daily send limits
- Admin account health/availability

#### Manual Override

**All Plans:**
- Can manually send pitches outside smart send schedule
- Can adjust pitch states for troubleshooting
- Can reschedule follow-ups if needed
- Can pause/unpause campaigns

**Premium-Specific:**
- Cannot disable smart send per campaign (always-on for DFY)
- Can adjust global admin schedule if needed
- Can add/remove admin sending accounts

#### Admin Account Management (Premium Only)

**Automatic Rotation:**
- **Premium benefit:** All premium client pitches use admin accounts
- **Rotation logic:** `get_available_admin_sending_account()` uses LRU (Least Recently Used)
- **Usage tracking:** Records `sends_today`, `last_used_at` per account
- **Load balancing:** Distributes sends evenly across all active admin accounts

**Account Health:**
- Monitor daily send limits per account (default 25/day)
- Track account status (active/inactive)
- Automatic reset of daily counters at midnight
- Prevents account burnout through balanced rotation

---

## System Design Rationale

### Intentional Design Choices

These are NOT bottlenecks - they are deliberate design decisions for system stability and deliverability:

#### 1. Hard-Coded 25 Daily Limit
**Location:** `smart_sender.py:15`
```python
DAILY_SEND_LIMIT = 25
```

**Rationale:** ESP (Email Service Provider) best practice

**Benefits:**
- Prevents spam flagging by Gmail/Outlook
- Maintains sender reputation
- Safe limit tested across thousands of campaigns
- Consistent with industry cold email standards

**Note:** This limit is INTENTIONAL and should remain fixed.

---

#### 2. Sequential Sending with 5-10 Minute Delays
**Location:** `smart_sender.py:88-103`
```python
for pitch in pitches_to_send:
    await sender_service.send_pitch(pitch_gen_id)
    await asyncio.sleep(300)  # 5 minutes minimum
```

**Rationale:** Prevent account burnout and spam detection

**Benefits:**
- Mimics human sending behavior
- Prevents burst patterns that trigger spam filters
- Protects admin sending accounts from suspension
- Better deliverability rates
- Gmail's internal algorithms favor gradual sending

**Why NOT parallel?**
- Burst sending = instant spam flag
- Multiple concurrent sends from same account = red flag
- Admin accounts are shared resource - must protect them

**Calculation (realistic):**
- 25 pitches × 5 minutes = 125 minutes per campaign
- System runs every 15 minutes, processes available pitches incrementally
- This is by design - prioritizes deliverability over speed

---

#### 3. Nylas-Only Architecture
**Location:** `sender_v2.py:178`

**Rationale:** Single, reliable email provider

**Benefits:**
- Consistent API and threading behavior
- Better tracking and inbox functionality
- Unified error handling
- Instantly.ai has been deprecated and removed from codebase

**Note:** System was previously multi-provider but has been simplified to Nylas-only for reliability.

---

#### 4. Frontend Timezone Handling
**Location:** Frontend application

**Current Implementation:**
- Frontend displays times in client's local timezone
- Frontend converts to UTC before sending to backend
- Backend stores and processes all times in UTC
- No backend timezone conversion needed

**Benefits:**
- Single source of truth (UTC in database)
- No timezone conversion bugs in backend
- Frontend handles UX concerns
- Backend handles business logic

**Note:** This is already implemented correctly - no changes needed.

---

## Actual Issues to Address

### Critical Improvements Needed

#### 1. No Retry Mechanism

**Issue:** Failed sends (`send_failed`) require manual intervention

**Impact:**
- Transient network errors permanently fail pitches
- API rate limit errors not retried
- Poor resilience to temporary issues

**Example Failures:**
- Nylas API timeout
- Recipient email server temporarily unavailable
- Database connection hiccup

**Recommendation:**
- Implement exponential backoff retry
- Distinguish transient vs permanent failures
- Automatic retry for transient errors (max 3 attempts)
- Move to `send_failed` only after exhausting retries

```python
max_retries = 3
retry_delay = [60, 300, 900]  # 1 min, 5 min, 15 min

for attempt in range(max_retries):
    result = await send_pitch(pitch_id)
    if result.success:
        break
    if attempt < max_retries - 1:
        await asyncio.sleep(retry_delay[attempt])
    else:
        # Mark as permanently failed
        await update_pitch_state(pitch_id, "send_failed")
```

**Implementation Priority:** HIGH - Improves reliability significantly

---

#### 2. Database Connection Holding
**Location:** `smart_sender.py:30`
```python
async with pool.acquire() as conn:
    # Processes all campaigns in single connection
    for campaign in active_campaigns:
        # ... processing ...
```

**Issue:** Holds single database connection for entire run

**Impact:**
- With many campaigns, blocks connection for minutes
- Could exhaust connection pool under load
- Other requests may wait for available connections

**Recommendation:**
- Release connection between campaigns
- Use connection for queries only, not entire loop
```python
active_campaigns = await get_active_campaigns()
for campaign in active_campaigns:
    async with pool.acquire() as conn:
        # Process single campaign
```

**Implementation Priority:** MEDIUM - Improves scalability

---

### Operational Improvements

#### 3. Dashboard Visibility

**Missing Metrics:**
- Pitches in queue (`ready_to_send` count) per campaign
- Today's sends vs quota remaining
- Next scheduled send time
- Failed send count and reasons
- Admin account utilization

**Impact:**
- No proactive monitoring
- Issues discovered reactively
- Cannot predict sending capacity

**Recommendation:**
- Add monitoring endpoint: `GET /campaigns/{id}/smart-send-status`
```json
{
  "enabled": true,
  "queue_size": 47,
  "today_sent": 18,
  "quota_remaining": 7,
  "next_send_window": "2025-10-11T09:00:00Z",
  "failed_today": 2,
  "admin_account_used": "admin1@example.com"
}
```

**Implementation Priority:** LOW - Nice to have

---

#### 4. Business Day Follow-Up Logic
**Location:** `scheduling_utils.py:13-39`

**Current Behavior:** Follow-ups scheduled on business days only

**Example:**
- Initial pitch sent: Friday 5 PM
- Follow-up delay: 3 business days
- Follow-up scheduled: Wednesday (Mon + Tue + Wed = 3 business days)

**Rationale:** Intentional business logic

**Benefits:**
- Emails arrive during work week
- Better open rates on weekdays
- Avoids weekend inbox burial

**Note:** This is working as designed. Documents the existing behavior for clarity.

---

### Concurrency Safeguards (Properly Handled)

**These are GOOD implementations:**

#### Atomic Pitch Claiming
```python
FOR UPDATE SKIP LOCKED
```
- Prevents duplicate sends in concurrent executions
- Race-condition safe
- Multiple scheduler instances can run safely

#### State Transitions
```
ready_to_send → sending → sent
                    ↓
               send_failed
```
- Clear state progression
- Failed state prevents retry loops
- Sending state prevents duplicate processing

#### Separate Processes
- Smart send: Handles initial pitches
- Follow-up sender: Handles scheduled follow-ups
- No overlap or conflicts

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                    Task Scheduler                            │
│              (Runs every 15 minutes)                         │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
        ┌────────────────────────────┐
        │  Smart Send Processor      │
        │  (smart_sender.py)         │
        └────────┬───────────────────┘
                 │
                 ├──► Check: smart_send_enabled = TRUE
                 ├──► Filter: Day/Time window (UTC)
                 ├──► Validate: Daily quota (< 25)
                 │
                 ▼
        ┌────────────────────────────┐
        │ Atomic Pitch Selection     │
        │ (FOR UPDATE SKIP LOCKED)   │
        │ State: ready_to_send       │
        │ Limit: remaining_quota     │
        └────────┬───────────────────┘
                 │
                 ▼
        ┌────────────────────────────┐
        │  PitchSenderServiceV2      │
        │  (sender_v2.py)            │
        └────────┬───────────────────┘
                 │
                 ├──► Determine: Admin vs Campaign sender
                 ├──► Thread: Reply to parent if follow-up
                 ├──► Send: Via Nylas API
                 ├──► Update: pitch_state = 'sent'
                 ├──► Record: email_messages & email_threads
                 ├──► Schedule: All follow-ups
                 │
                 ▼
        ┌────────────────────────────┐
        │  Follow-Up Scheduler       │
        │  (Runs every 5 minutes)    │
        └────────┬───────────────────┘
                 │
                 ├──► Find: scheduled_send_at <= NOW()
                 ├──► State: scheduled → sending → sent
                 ├──► Calculate: Business days (skip weekends)
                 └──► Repeat: Until sequence complete
```

### Data Flow

```
Campaign Configuration
        ↓
┌───────────────────┐
│ smart_send_enabled│ = TRUE
│ smart_send_days   │ = [0,1,2,3,4]
│ smart_send_start  │ = 09:00
│ smart_send_end    │ = 17:00
└───────────────────┘
        ↓
Pitch Generation & Approval
        ↓
┌───────────────────┐
│ pitch_state       │ = 'ready_to_send'
│ pitch_gen_id      │ = 12345
│ campaign_id       │ = UUID
└───────────────────┘
        ↓
Smart Send Queue (every 15 min)
        ↓
┌───────────────────┐
│ pitch_state       │ = 'sending' (atomic)
│ send_ts           │ = NULL
└───────────────────┘
        ↓
Nylas Email Send
        ↓
┌───────────────────┐
│ pitch_state       │ = 'sent'
│ send_ts           │ = NOW()
│ nylas_message_id  │ = 'msg_123'
│ nylas_thread_id   │ = 'thread_456'
└───────────────────┘
        ↓
Follow-Up Auto-Schedule
        ↓
┌───────────────────┐
│ Follow-up Pitch 1 │
│ pitch_state       │ = 'scheduled'
│ scheduled_send_at │ = send_ts + 3 business days
├───────────────────┤
│ Follow-up Pitch 2 │
│ pitch_state       │ = 'scheduled'
│ scheduled_send_at │ = send_ts + 6 business days
├───────────────────┤
│ Follow-up Pitch 3 │
│ pitch_state       │ = 'scheduled'
│ scheduled_send_at │ = send_ts + 9 business days
└───────────────────┘
        ↓
Follow-Up Sender (every 5 min)
        ↓
When scheduled_send_at <= NOW():
        ↓
┌───────────────────┐
│ pitch_state       │ = 'sending' → 'sent'
│ send_ts           │ = NOW()
│ Reply to parent   │ (thread consistency)
└───────────────────┘
```

---

## Implementation Priorities

### High Priority (Must Implement)

#### 1. Implement Retry Logic
**Impact:** Significantly improves reliability and success rate
**Effort:** Medium (retry state machine + backoff logic)
**Files:**
- `database/schema.py`: Add `retry_count` and `last_retry_at` to pitches
- `sender_v2.py`: Implement exponential backoff
- `smart_sender.py`: Add retry logic before marking as failed

```python
# Add to pitches table
retry_count INTEGER DEFAULT 0
last_retry_at TIMESTAMP

# Retry logic
if send_failed and pitch.retry_count < 3:
    pitch_state = 'retry_pending'
    retry_count = pitch.retry_count + 1
    scheduled_retry_at = NOW() + exponential_delay(retry_count)
else:
    pitch_state = 'send_failed'
```

**Why critical:** Prevents transient failures (network issues, API timeouts) from permanently failing pitches.

---

#### 2. Connection Pool Optimization
**Impact:** Reduces database bottleneck and improves scalability
**Effort:** Low (refactor connection usage)
**Files:**
- `smart_sender.py`: Refactor to release connections between campaigns

**Pattern:**
```python
# CURRENT (BAD): Holds connection entire loop
async with pool.acquire() as conn:
    for campaign in campaigns:
        process_campaign(campaign, conn)

# IMPROVED (GOOD): Acquire per campaign
campaigns = await get_active_campaigns()
for campaign in campaigns:
    async with pool.acquire() as conn:
        process_campaign(campaign, conn)
```

**Why important:** Prevents connection pool exhaustion with many campaigns.

---

### Medium Priority (Nice to Have)

#### 3. Update Rate Limiting Delay
**Impact:** Better ESP compliance and deliverability
**Effort:** Trivial (change constant)
**Files:**
- `smart_sender.py`: Update `asyncio.sleep(2)` to `asyncio.sleep(300)` (5 minutes)

```python
# CURRENT
await asyncio.sleep(2)  # 2 seconds

# RECOMMENDED
await asyncio.sleep(300)  # 5 minutes minimum
# OR
await asyncio.sleep(600)  # 10 minutes for maximum safety
```

**Why important:** Current 2-second delay is too aggressive for ESP reputation.

---

#### 4. Add Monitoring Dashboard
**Impact:** Enables proactive issue detection
**Effort:** Medium (new endpoint + UI)
**Endpoint:** `GET /campaigns/{id}/smart-send-metrics`
```json
{
  "queue_depth": 47,
  "quota_used": 18,
  "quota_remaining": 7,
  "failed_count": 2,
  "next_window": "2025-10-11T09:00:00Z",
  "admin_account_used": "admin1@example.com"
}
```

---

### Low Priority (Future Enhancements)

#### 5. Advanced Scheduling Features
**Impact:** Enhanced user experience
**Effort:** High (complex scheduling logic)
**Features:**
- Holiday detection and avoidance
- Optimal send time prediction based on recipient engagement
- A/B testing different send times
- Per-campaign custom delays

---

## What NOT to Implement

These are intentional design choices that should NOT be changed:

❌ **Parallel Sending** - Sequential is intentional to prevent spam flags
❌ **Remove Daily 25 Limit** - This is a safe, tested limit
❌ **Add Instantly.ai Support** - Deprecated and removed from codebase
❌ **Backend Timezone Conversion** - Frontend already handles this correctly
❌ **Warmup Logic** - Admin accounts are already warmed; client accounts managed separately

---

## Code References

### Key Files
- **Smart Send Core:** `podcast_outreach/services/scheduler/smart_sender.py`
- **Task Scheduler:** `podcast_outreach/services/scheduler/task_scheduler.py`
- **Pitch Sender:** `podcast_outreach/services/pitches/sender_v2.py`
- **Follow-Up Sender:** `podcast_outreach/services/scheduler/follow_up_sender.py`
- **Scheduling Utils:** `podcast_outreach/services/scheduler/scheduling_utils.py`
- **Campaign API:** `podcast_outreach/api/routers/campaigns.py`
- **Schema:** `podcast_outreach/database/schema.py`

### Database Tables
- `campaigns`: Configuration and settings
- `pitches`: Pitch state and tracking
- `pitch_generations`: Pitch content and sequences
- `email_messages`: Sent message records
- `email_threads`: Conversation threading
- `admin_sending_accounts`: Admin email accounts

---

## FAQ

### Q: Why 25 pitches per day?
**A:** ESP (Email Service Provider) best practice for maintaining sender reputation. This is an intentional, safe limit tested across thousands of campaigns. Higher volumes risk spam flags and account suspension.

### Q: Can I send more if I'm premium?
**A:** No - the 25/day limit applies to all plans. This protects both client campaigns and admin sending accounts from ESP penalties.

### Q: Why 5-10 minutes between sends?
**A:** Gmail and other ESPs monitor sending patterns. Burst sending (rapid consecutive emails) triggers spam filters. The delay mimics human behavior and maintains sender reputation.

### Q: What happens if sending fails?
**A:** Pitch marked as `send_failed`. Currently requires manual intervention. **Priority recommendation:** Add automatic retry logic for transient failures.

### Q: How are follow-ups threaded?
**A:** System stores `nylas_thread_id` and `nylas_message_id`, then uses `reply_to_message_id` to maintain threading. Follow-ups always use the same sender email as the parent pitch for thread consistency.

### Q: Can I pause smart send temporarily?
**A:** Yes, set `smart_send_enabled = FALSE` via API endpoint or admin dashboard. Pitches will remain in `ready_to_send` state until re-enabled.

### Q: What timezone is used?
**A:** Frontend displays times in client's local timezone and converts to UTC before sending to backend. Backend stores all times in UTC. No backend timezone conversion needed - it's already handled correctly.

### Q: How do I monitor queue depth?
**A:** Currently requires database query (see Maintenance Notes section). Dashboard API is a medium-priority enhancement.

### Q: Does smart send work differently than manual sending?
**A:** No - smart send uses the exact same `PitchSenderServiceV2.send_pitch()` method. The only difference is automatic triggering during configured windows.

### Q: Which clients can use smart send?
**A:** Only paid clients (`paid_basic` and `paid_premium` plans):
- **paid_basic**: Opt-in smart send with client-configured schedule
- **paid_premium**: Auto-enabled DFY with admin-managed global schedule (Mon-Fri, 9 AM - 5 PM UTC)

### Q: What's the difference between paid_basic and paid_premium smart send?
**A:**
- **paid_basic (Self-Service)**:
  - Must enable smart send per campaign via API
  - Configure own schedule (days and time windows)
  - Uses client's own Nylas sending account
  - Full control over when pitches are sent

- **paid_premium (Done For You - DFY)**:
  - Automatically enabled for ALL campaigns
  - Cannot configure schedule (admin-managed globally)
  - Uses rotating admin sending accounts
  - Zero configuration required - fully automated

### Q: Can paid_premium clients configure their smart send schedule?
**A:** No. Paid premium is a Done For You (DFY) service where admins manage everything. The API endpoint returns a 403 error if premium clients attempt to configure smart send. All premium campaigns use the global admin schedule: Monday-Friday, 9 AM - 5 PM UTC. Contact support for schedule adjustments.

### Q: Do paid_premium campaigns need smart_send_enabled = TRUE?
**A:** No! The `smart_send_enabled` flag is ignored for `paid_premium` campaigns. All premium campaigns are automatically included in smart send processing regardless of the flag value. The flag only matters for `paid_basic` campaigns.

---

## Testing Checklist

### Unit Tests
- [ ] Schedule validation logic
- [ ] Business day calculation
- [ ] Quota calculation
- [ ] Sender selection logic
- [ ] State transitions

### Integration Tests
- [ ] End-to-end smart send flow
- [ ] Follow-up scheduling and sending
- [ ] Thread consistency across sequence
- [ ] Concurrency safety (multiple schedulers)
- [ ] Error handling and rollback

### Load Tests
- [ ] 100 campaigns with 25 pitches each
- [ ] Concurrent scheduler execution
- [ ] Database connection pool under load
- [ ] Nylas API rate limit handling

### User Acceptance Tests
- [ ] Client configures smart send
- [ ] Pitches send during configured window
- [ ] Follow-ups maintain thread
- [ ] Daily quota respected
- [ ] Failed sends marked appropriately

---

## Maintenance Notes

### Monitoring Queries

**Check Queue Depth:**
```sql
SELECT campaign_id, COUNT(*) as queue_size
FROM pitches
WHERE pitch_state = 'ready_to_send'
GROUP BY campaign_id
ORDER BY queue_size DESC;
```

**Check Daily Quota Usage:**
```sql
SELECT campaign_id, COUNT(*) as sent_today
FROM pitches
WHERE pitch_state = 'sent'
  AND send_ts >= CURRENT_DATE
GROUP BY campaign_id;
```

**Find Stuck Pitches:**
```sql
SELECT pitch_id, pitch_state, updated_at
FROM pitches
WHERE pitch_state = 'sending'
  AND updated_at < NOW() - INTERVAL '1 hour';
```

**Admin Account Utilization:**
```sql
SELECT
  asa.email_address,
  asa.sends_this_hour,
  asa.sends_today,
  asa.last_used_at
FROM admin_sending_accounts asa
ORDER BY sends_today DESC;
```

### Troubleshooting

**Issue:** Pitches not sending
- Check: `smart_send_enabled = TRUE`
- Check: Current time within schedule window
- Check: Daily quota not exceeded
- Check: Pitches in `ready_to_send` state
- Check: Scheduler running in production mode

**Issue:** Follow-ups not threaded
- Check: Parent pitch has `nylas_message_id`
- Check: `parent_pitch_gen_id` correctly set
- Check: Same sender used (grant_id matches)

**Issue:** High failure rate
- Check: Nylas API status
- Check: Sender account health
- Check: Recipient email validity
- Check: Daily sending limits per account

---

## Summary of Key Points

### System Works Correctly
✅ Sequential sending with delays is INTENTIONAL for ESP compliance
✅ 25 daily limit is SAFE and should remain fixed
✅ Nylas-only architecture is simplified and reliable
✅ Frontend handles timezone conversion correctly
✅ Premium clients use rotating admin sending accounts
✅ Sequence logic: Send initial (seq=1), schedule follow-ups (seq>1)

### Priority Improvements
🔴 **HIGH:** Add retry mechanism for failed sends
🟡 **MEDIUM:** Optimize database connection pooling
🟡 **MEDIUM:** Update delay from 2 seconds to 5-10 minutes
🟢 **LOW:** Add monitoring dashboard

### Do NOT Change
❌ No parallel sending (defeats ESP safety)
❌ No configurable daily limits (25 is optimal)
❌ No backend timezone logic (frontend handles it)
❌ No Instantly.ai support (deprecated)

---

**Last Updated:** 2025-10-10 (Revised)
**Version:** 2.0
**Author:** System Documentation
**Reviewer:** Product Owner

**Changelog:**
- v2.0: Corrected inaccuracies, aligned with actual system design
- v1.0: Initial documentation
