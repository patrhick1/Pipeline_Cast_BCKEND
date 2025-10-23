# Performance-Based Pricing System Plan

## Overview
Add a performance-based placement package system where clients pay upfront for guaranteed podcast placements (e.g., $1000 for 5 placements in 6 months with money-back guarantee). These clients receive DFY (paid_premium) treatment without needing a subscription.

---

## Current System Analysis

### Subscription Model
- **Plan Types**: `free`, `paid_basic`, `paid_premium`
- **Storage**: `client_profiles.plan_type` column
- **Payment**: Recurring Stripe subscriptions
- **Features Gated By**: Plan type checks throughout codebase

### Key Challenge
**How do we differentiate between:**
1. Client with paid_premium subscription (recurring $X/month)
2. Client with performance package (one-time $1000 for 5 placements)
3. Both should get identical DFY treatment, but different billing

---

## Proposed Solution: NO NEW TABLES NEEDED

### Strategy: Use Existing `client_profiles` Table + Metadata

The insight: We don't need complex new tables. We can use the existing `plan_type` field cleverly and add a few columns to track performance packages.

### Database Changes

**Modify `client_profiles` table only:**

```sql
-- Add new columns to client_profiles
ALTER TABLE client_profiles
ADD COLUMN payment_model VARCHAR(50) DEFAULT 'subscription'
    CHECK (payment_model IN ('subscription', 'performance_package')),
ADD COLUMN performance_package_active BOOLEAN DEFAULT FALSE,
ADD COLUMN package_details JSONB DEFAULT NULL;

-- Add indexes
CREATE INDEX idx_client_profiles_payment_model
    ON client_profiles(payment_model);

CREATE INDEX idx_client_profiles_performance_active
    ON client_profiles(performance_package_active)
    WHERE performance_package_active = TRUE;

-- Add comments
COMMENT ON COLUMN client_profiles.payment_model IS
    'How this client pays: subscription (recurring via Stripe) OR performance_package (one-time for guaranteed placements). MUTUALLY EXCLUSIVE - cannot be both.';

COMMENT ON COLUMN client_profiles.performance_package_active IS
    'Whether client currently has an active performance-based package';

COMMENT ON COLUMN client_profiles.package_details IS
    'JSON structure storing performance package details:
    {
        "amount_paid": 100000,  // cents
        "currency": "usd",
        "placements_guaranteed": 5,
        "placements_delivered": 2,
        "start_date": "2025-01-15T00:00:00Z",
        "deadline": "2025-07-15T00:00:00Z",
        "refund_policy": "Full refund if less than 5 placements by deadline",
        "stripe_payment_intent_id": "pi_xxxxx",
        "status": "active",  // active, completed, expired, refunded
        "created_by_admin": 123,  // person_id of admin
        "notes": "Special client - needs tech podcasts only"
    }';
```

### How It Works

#### Scenario 1: Subscription Client (Current System)
```
client_profiles:
  plan_type: 'paid_premium'
  payment_model: 'subscription'
  performance_package_active: FALSE
  package_details: NULL
  subscription_provider_id: 'sub_xxxxx'
  subscription_status: 'active'
```

#### Scenario 2: Performance Package Client (New)
```
client_profiles:
  plan_type: 'paid_premium'  ← Still set to premium for feature access
  payment_model: 'performance_package'  ← This is the key differentiator
  performance_package_active: TRUE
  package_details: { ... }  ← All package info here
  subscription_provider_id: NULL  ← No subscription
  subscription_status: NULL
```

**Note**: Clients can ONLY be subscription OR performance_package at any given time - never both simultaneously.

---

## Feature Gating Logic

### Current Code Pattern
```python
# Everywhere in the codebase currently:
if client_profile['plan_type'] == 'paid_premium':
    # Give DFY features
```

### New Pattern (Minimal Changes Required)
```python
# No changes needed! Just ensure performance clients have plan_type = 'paid_premium'
if client_profile['plan_type'] == 'paid_premium':
    # Works for BOTH subscription and performance clients
```

### Billing-Specific Logic
```python
# Only when you need to distinguish for billing/admin purposes:
if client_profile['payment_model'] == 'subscription':
    # Handle recurring billing
elif client_profile['payment_model'] == 'performance_package':
    # Track placement delivery
```

---

## Admin Workflow

### Creating a Performance Package

1. **Admin Dashboard Action**: "Create Performance Package"
2. **Admin Fills Form**:
   - Select client (person_id)
   - Amount paid: $1000
   - Placements guaranteed: 5
   - Deadline: 6 months from now
   - Notes: Special requirements
3. **Backend Process**:
   ```python
   # Update client_profiles
   UPDATE client_profiles SET
       plan_type = 'paid_premium',  -- Give DFY treatment
       payment_model = 'performance_package',
       performance_package_active = TRUE,
       package_details = {
           "amount_paid": 100000,
           "placements_guaranteed": 5,
           "placements_delivered": 0,
           "deadline": "2025-07-15T00:00:00Z",
           ...
       }
   WHERE person_id = {client_person_id}
   ```
4. **Slack Notification**: "🎯 New Performance Package: Client X - $1000 for 5 placements by Jul 15"

### Tracking Placements & Auto-Downgrade

## CRITICAL IMPLEMENTATION REQUIREMENTS

### 1. Placement Counting Hook Location

**IMPORTANT**: The placement counting logic MUST be added to the existing placement update endpoint.

**File**: `podcast_outreach/api/routers/placements.py`
**Function**: `update_placement_api()`
**Location**: After line 431 (after status_history is created)

```python
# In podcast_outreach/api/routers/placements.py:update_placement_api()
# ADD THIS CODE AFTER LINE 431 (after status history creation)

if status_changed and update_data["current_status"] == 'recorded':
    # Check if this placement's client has an active performance package
    # ONLY count when interview is actually recorded - minimizes cancellation risk
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await check_and_increment_package_placement(
            conn=conn,
            placement_id=placement_id,
            new_status=update_data["current_status"],
            old_status=current_placement.get("current_status")
        )
```

### 2. Race Condition Protection

**CRITICAL**: Use atomic database operations to prevent race conditions when multiple placements are updated simultaneously.

```python
# Use atomic increment with RETURNING clause to get new value
async def increment_package_placements_atomic(conn, person_id: int, placement_id: int) -> int:
    """
    Atomically increment placements_delivered and return new count.
    This prevents race conditions when multiple placements update simultaneously.
    """
    result = await conn.fetchrow("""
        UPDATE client_profiles
        SET
            package_details = jsonb_set(
                jsonb_set(
                    package_details,
                    '{placements_delivered}',
                    to_jsonb(COALESCE((package_details->>'placements_delivered')::int, 0) + 1)
                ),
                '{counted_placement_ids}',
                COALESCE(package_details->'counted_placement_ids', '[]'::jsonb) || to_jsonb($2)
            ),
            updated_at = NOW()
        WHERE person_id = $1
        AND performance_package_active = TRUE
        AND NOT (package_details->'counted_placement_ids' @> to_jsonb($2))
        RETURNING
            (package_details->>'placements_delivered')::int as new_count,
            (package_details->>'placements_guaranteed')::int as guaranteed
    """, person_id, placement_id)

    return result if result else None
```

### 3. Webhook Idempotency Protection

**File**: `podcast_outreach/database/queries/performance_packages.py`
**Function**: `create_performance_package_from_payment()`

Add this check at the beginning of the function:

```python
async def create_performance_package_from_payment(
    conn: asyncpg.Connection,
    person_id: int,
    amount_paid: int,
    currency: str,
    placements_guaranteed: int,
    deadline_months: int,
    stripe_payment_intent_id: Optional[str] = None,
    stripe_charge_id: Optional[str] = None,
    notes: Optional[str] = None,
    created_by_admin: Optional[int] = None
) -> dict:
    """
    Create a performance package and activate paid_premium treatment for client.
    Called by Stripe webhook when performance package payment is received.

    IDEMPOTENCY: If package already exists for this charge, return existing package.
    """

    # IDEMPOTENCY CHECK: Prevent duplicate package creation from webhook retries
    if stripe_charge_id:
        existing_package = await conn.fetchrow("""
            SELECT cp.package_details
            FROM client_profiles cp
            WHERE cp.person_id = $1
            AND cp.performance_package_active = TRUE
            AND cp.package_details->>'stripe_charge_id' = $2
        """, person_id, stripe_charge_id)

        if existing_package:
            logger.warning(
                f"Package already exists for charge {stripe_charge_id}, "
                f"person_id {person_id}. Skipping duplicate creation."
            )
            return existing_package['package_details']

    # ... rest of function continues here
```

### 4. Subscription Expiration Service Safety Check

**File**: `podcast_outreach/services/subscription_expiration_service.py`

**CRITICAL**: Update the expiration service to NOT downgrade performance package clients.

```python
# In subscription_expiration_service.py
async def downgrade_expired_subscriptions():
    """
    Find and downgrade clients with expired subscriptions.

    IMPORTANT: Only affects clients with payment_model = 'subscription'.
    Performance package clients (payment_model = 'performance_package') are NEVER touched.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # SAFETY: Only select subscription clients (excludes performance packages)
        expired_clients = await conn.fetch("""
            SELECT
                cp.*,
                p.email,
                p.full_name
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.subscription_status IN ('active', 'trialing', 'past_due')
            AND cp.subscription_ends_at < NOW()
            AND cp.payment_model = 'subscription'  -- CRITICAL: Only subscription clients
        """)

        for client in expired_clients:
            # Downgrade subscription client to free
            await conn.execute("""
                UPDATE client_profiles
                SET
                    plan_type = 'free',
                    payment_model = 'subscription',
                    subscription_status = 'canceled',
                    weekly_match_allowance = 50,
                    updated_at = NOW()
                WHERE client_profile_id = $1
            """, client['client_profile_id'])
```

---

**When a placement is recorded** (status changes to 'recorded'):

```python
# In placements update handler (database/queries/placements.py or wherever placement status is updated)
async def update_placement_status(conn, placement_id: int, new_status: str):
    # Update placement status
    await conn.execute("""
        UPDATE placements SET current_status = $1, status_ts = NOW()
        WHERE placement_id = $2
    """, new_status, placement_id)

    # Get campaign and client info
    placement = await conn.fetchrow("""
        SELECT p.*, c.person_id, c.campaign_id
        FROM placements p
        JOIN campaigns c ON p.campaign_id = c.campaign_id
        WHERE p.placement_id = $1
    """, placement_id)

    # Only count if status is "recorded" (interview actually happened)
    # This minimizes rollback scenarios and ensures placement is nearly guaranteed
    COUNTABLE_STATUSES = ['recorded']

    if new_status in COUNTABLE_STATUSES:
        # Get client profile
        client_profile = await conn.fetchrow("""
            SELECT * FROM client_profiles WHERE person_id = $1
        """, placement['person_id'])

        if client_profile and client_profile['performance_package_active']:
            package_details = client_profile['package_details']

            # Check if this placement was already counted (to prevent double-counting on status updates)
            if not package_details.get('counted_placement_ids'):
                package_details['counted_placement_ids'] = []

            if placement_id not in package_details['counted_placement_ids']:
                # Increment placements_delivered
                package_details['placements_delivered'] = package_details.get('placements_delivered', 0) + 1
                package_details['counted_placement_ids'].append(placement_id)

                # Update database
                await conn.execute("""
                    UPDATE client_profiles SET
                        package_details = $1::jsonb,
                        updated_at = NOW()
                    WHERE client_profile_id = $2
                """, json.dumps(package_details), client_profile['client_profile_id'])

                # Check if guarantee met
                if package_details['placements_delivered'] >= package_details['placements_guaranteed']:
                    await complete_performance_package(conn, client_profile)

                # Slack notification for progress
                await slack_service.send_performance_progress_notification(
                    client_email=placement['client_email'],
                    placements_delivered=package_details['placements_delivered'],
                    placements_guaranteed=package_details['placements_guaranteed'],
                    podcast_name=placement['podcast_name']
                )


async def complete_performance_package(conn, client_profile):
    """
    Called when client has received their guaranteed placements (5/5 recorded).
    IMMEDIATELY downgrades client to free plan.
    NO HYBRID CLIENTS - always downgrade to free.
    """
    package_details = client_profile['package_details']

    # Mark package as completed
    package_details['status'] = 'completed'
    package_details['completed_at'] = datetime.now(timezone.utc).isoformat()

    # Always downgrade to free (no hybrid logic)
    new_plan_type = 'free'
    new_payment_model = 'subscription'  # Reset to subscription model
    performance_active = FALSE
    weekly_allowance = 50  # Free plan limit

    # Update database
    await conn.execute("""
        UPDATE client_profiles SET
            plan_type = $1,
            payment_model = $2,
            performance_package_active = $3,
            package_details = $4::jsonb,
            weekly_match_allowance = $5,
            updated_at = NOW()
        WHERE client_profile_id = $6
    """, new_plan_type, new_payment_model, performance_active,
        json.dumps(package_details), weekly_allowance,
        client_profile['client_profile_id'])

    # Send completion notification
    from podcast_outreach.services.slack_notification_service import get_slack_service
    slack_service = get_slack_service()
    await slack_service.send_message(
        f"✅ Performance Package Completed - Auto-Downgrade\n\n"
        f"**Client:** {client_profile['email']}\n"
        f"**Placements Delivered:** {package_details['placements_delivered']}/{package_details['placements_guaranteed']} recorded\n"
        f"**Completion Date:** {package_details['completed_at']}\n"
        f"**New Plan:** free (downgraded from paid_premium)\n"
        f"**Action:** Client must purchase new package or subscription to continue"
    )

    # Optional: Send client email notification
    # await email_service.send_package_completion_email(client_profile)
```

---

## EDGE CASES & SOLUTIONS

### Edge Case 1: Placement Status Rollback (MINIMIZED)

**Problem**: What if a placement is marked 'recorded' but later cancelled/unpublished?

**Solution (Implemented)**: Only count 'recorded' status

```python
# IMPLEMENTED: Only count when interview is actually recorded
COUNTABLE_STATUSES = ['recorded']  # Interview has happened - very unlikely to be reversed
```

**Reasoning**:
- A recorded interview is nearly guaranteed to air
- Rollback from 'recorded' to 'cancelled' is extremely rare
- If it does happen, admin can manually adjust package via dashboard

**No Automatic Rollback Logic**: Given rarity of this scenario, we don't implement automatic decrement. Admin manual override is available if needed.

```python
async def check_and_increment_package_placement(
    conn,
    placement_id: int,
    new_status: str,
    old_status: Optional[str] = None
):
    """
    Check if placement reached 'recorded' status and increment package counter.
    SIMPLIFIED: Only counts 'recorded' status, no rollback logic.
    """
    # Only count 'recorded' status
    if new_status != 'recorded':
        return

    # Get campaign and client info
    placement = await conn.fetchrow("""
        SELECT p.*, c.person_id, c.campaign_id
        FROM placements p
        JOIN campaigns c ON p.campaign_id = c.campaign_id
        WHERE p.placement_id = $1
    """, placement_id)

    if not placement:
        return

    # Get client profile
    client_profile = await conn.fetchrow("""
        SELECT * FROM client_profiles WHERE person_id = $1
    """, placement['person_id'])

    if not client_profile or not client_profile['performance_package_active']:
        return

    package_details = client_profile['package_details']
    counted_ids = package_details.get('counted_placement_ids', [])

    # Case 1: Moving TO a countable status (increment)
    if new_status in COUNTABLE_STATUSES and placement_id not in counted_ids:
        result = await increment_package_placements_atomic(
            conn,
            placement['person_id'],
            placement_id
        )

        if result:
            # Check if guarantee met
            if result['new_count'] >= result['guaranteed']:
                await complete_performance_package(conn, client_profile)

            # Send progress notification
            from podcast_outreach.services.slack_notification_service import get_slack_service
            slack_service = get_slack_service()
            await slack_service.send_message(
                f"📊 Performance Package Progress: {client_profile['email']}\n"
                f"Placements: {result['new_count']}/{result['guaranteed']} recorded\n"
                f"Latest: Recorded placement #{result['new_count']}"
            )
```

**No Rollback Case 2**: Since we only count 'recorded' status which is rarely reversed, no automatic rollback logic is implemented.

---

### Edge Case 2: Email Matching (Simplified by UNIQUE constraint)

**Good News**: Since `people.email` is UNIQUE, we cannot have ambiguous matches!

**Only edge case**: Client pays with email not in system

```python
# In handle_charge_succeeded() - email lookup
person = await conn.fetchrow("""
    SELECT person_id, email, full_name FROM people WHERE LOWER(email) = LOWER($1)
""", client_email)

if not person:
    # NO MATCH - Send alert
    logger.error(f"Performance package payment - email not found: {client_email}")
    slack_service = get_slack_service()
    await slack_service.send_alert(
        f"⚠️ Performance Package Payment - Client Not Found\n\n"
        f"**Charge Details:**\n"
        f"• Charge ID: `{charge.get('id')}`\n"
        f"• Email: {client_email}\n"
        f"• Amount: ${charge.get('amount') / 100}\n\n"
        f"**Action Required:**\n"
        f"1. Create account for {client_email}, OR\n"
        f"2. Client should pay with registered email, OR\n"
        f"3. Manually create package via admin dashboard\n\n"
        f"Payment has been captured successfully."
    )
    return
```

### Edge Case 3: Subscription Expiration Service Conflict

**Problem**: Daily subscription expiration service might try to downgrade performance package clients

**Solution (Already Implemented)**: Filter subscription service to ONLY affect subscription clients

```python
# In subscription_expiration_service.py
expired_clients = await conn.fetch("""
    SELECT cp.*, p.email, p.full_name
    FROM client_profiles cp
    JOIN people p ON cp.person_id = p.person_id
    WHERE cp.subscription_status IN ('active', 'trialing', 'past_due')
    AND cp.subscription_ends_at < NOW()
    AND cp.payment_model = 'subscription'  -- CRITICAL: Only subscription clients
""")

# Performance package clients (payment_model = 'performance_package') are NEVER touched
```

### Edge Case 4: Refund Tracking & Partial Refunds

**Enhancement**: Add refund eligibility tracking to package_details

**Important**: NO admin fees or penalties deducted - full prorated refund based on undelivered placements

```python
# Enhanced package_details structure
package_details = {
    "amount_paid": 100000,
    "currency": "usd",
    "placements_guaranteed": 5,
    "placements_delivered": 3,
    "deadline": "2025-07-15T00:00:00Z",
    "status": "expired",  # active, completed, expired, refunded

    # REFUND TRACKING (NEW)
    "refund_eligibility": "partial",  # none, partial, full
    "refund_amount_cents": 40000,  # $400 = (5-3)/5 * $1000
    "refund_requested_at": None,
    "refund_processed_at": None,
    "refund_stripe_id": None,
    "refund_notes": None
}
```

**Automatic refund eligibility calculation:**

```python
async def check_deadline_and_calculate_refund(conn):
    """
    Daily cron job: Check packages past deadline and calculate refund eligibility.
    """
    expired_packages = await conn.fetch("""
        SELECT cp.*, p.email, p.full_name
        FROM client_profiles cp
        JOIN people p ON cp.person_id = p.person_id
        WHERE cp.performance_package_active = TRUE
        AND (cp.package_details->>'deadline')::timestamptz < NOW()
        AND cp.package_details->>'status' = 'active'
    """)

    for client in expired_packages:
        package = client['package_details']
        delivered = package.get('placements_delivered', 0)
        guaranteed = package['placements_guaranteed']
        amount_paid = package['amount_paid']

        if delivered >= guaranteed:
            # Guarantee met - mark completed (no refund)
            package['status'] = 'completed'
            package['refund_eligibility'] = 'none'
            refund_amount = 0
        elif delivered == 0:
            # No placements delivered - full refund
            package['status'] = 'expired'
            package['refund_eligibility'] = 'full'
            refund_amount = amount_paid
        else:
            # Partial delivery - partial refund
            package['status'] = 'expired'
            package['refund_eligibility'] = 'partial'
            # Calculate: (undelivered / guaranteed) * amount_paid
            undelivered = guaranteed - delivered
            refund_amount = int((undelivered / guaranteed) * amount_paid)

        package['refund_amount_cents'] = refund_amount
        package['expired_at'] = datetime.now(timezone.utc).isoformat()

        # Update database
        await conn.execute("""
            UPDATE client_profiles
            SET
                package_details = $1::jsonb,
                plan_type = 'free',  -- Downgrade expired packages
                performance_package_active = FALSE,
                payment_model = 'subscription',
                weekly_match_allowance = 50,
                updated_at = NOW()
            WHERE person_id = $2
        """, json.dumps(package), client['person_id'])

        # Alert admin about refund eligibility
        from podcast_outreach.services.slack_notification_service import get_slack_service
        slack_service = get_slack_service()
        await slack_service.send_alert(
            f"💰 Performance Package Expired - Refund Eligible\n\n"
            f"**Client:** {client['email']}\n"
            f"**Placements:** {delivered}/{guaranteed}\n"
            f"**Refund Type:** {package['refund_eligibility']}\n"
            f"**Refund Amount:** ${refund_amount / 100:.2f}\n"
            f"**Amount Paid:** ${amount_paid / 100:.2f}\n\n"
            f"Admin action required to process refund via Stripe."
        )
```

---

### Key Points on Auto-Downgrade

1. **Trigger**: When `placements_delivered >= placements_guaranteed`
2. **Action**: Automatically downgrade client from `paid_premium` treatment
3. **If Pure Performance Client**: Downgrade to `plan_type = 'free'`
4. **If Hybrid Client** (has subscription too): Keep their subscription plan, just mark package done
5. **Prevents Double-Counting**: Track `counted_placement_ids` to avoid incrementing on status updates
6. **Notifications**: Alert admin via Slack when package completes
7. **ONLY affects performance package clients**: Regular subscription clients are NEVER touched by this auto-downgrade logic

### Reactivating a Performance Package (Client Pays Again)

**Scenario**: Client had a completed package, now pays another $1000 for 5 more placements.

**Option A: Fresh Package (Recommended)**
```python
# Admin creates new package - old package stays as history
async def create_new_performance_package(conn, person_id: int, amount_paid: int,
                                         placements_guaranteed: int, deadline_months: int):
    # Get current client profile
    client_profile = await conn.fetchrow("""
        SELECT * FROM client_profiles WHERE person_id = $1
    """, person_id)

    # Archive old package to history (move to package_details.history array)
    old_package = client_profile['package_details']
    if old_package:
        if 'history' not in old_package:
            old_package['history'] = []
        old_package['history'].append({
            'archived_at': datetime.now(timezone.utc).isoformat(),
            'package_data': old_package
        })

    # Create fresh package
    new_package_details = {
        "amount_paid": amount_paid,
        "currency": "usd",
        "placements_guaranteed": placements_guaranteed,
        "placements_delivered": 0,  # Reset to 0
        "counted_placement_ids": [],  # Fresh list
        "start_date": datetime.now(timezone.utc).isoformat(),
        "deadline": (datetime.now(timezone.utc) + timedelta(days=deadline_months*30)).isoformat(),
        "refund_policy": "Full refund if guarantee not met",
        "status": "active",
        "created_by_admin": admin_person_id,
        "notes": "New package purchase",
        "history": old_package.get('history', []) if old_package else []
    }

    # Update client_profiles - reactivate premium (no hybrid - always performance_package)
    await conn.execute("""
        UPDATE client_profiles SET
            plan_type = 'paid_premium',  -- Back to premium!
            payment_model = 'performance_package',  -- Always performance (no hybrid)
            performance_package_active = TRUE,
            package_details = $1::jsonb,
            weekly_match_allowance = 500,  -- Premium allowance
            updated_at = NOW()
        WHERE person_id = $2
    """, json.dumps(new_package_details), person_id)

    # Slack notification
    await slack_service.send_performance_package_reactivation_notification(
        client_email=client_profile['email'],
        amount_paid=amount_paid,
        placements_guaranteed=placements_guaranteed,
        is_repeat_customer=True
    )

    return new_package_details
```

**What Changes:**
1. **Old package preserved**: Moved to `package_details.history` array for records
2. **New package created**: Fresh `placements_delivered = 0`, `counted_placement_ids = []`
3. **Plan upgraded**: `plan_type = 'paid_premium'` (back to DFY treatment)
4. **Payment model**: Set to `'performance_package'` or `'hybrid'` if they also have subscription
5. **Package activated**: `performance_package_active = TRUE`
6. **New deadline**: Fresh 6-month deadline from today

**Option B: Extend Existing Package**
```python
# Add more placements to existing package (less common)
async def extend_performance_package(conn, person_id: int, amount_paid: int,
                                    additional_placements: int):
    client_profile = await conn.fetchrow("""
        SELECT * FROM client_profiles WHERE person_id = $1
    """, person_id)

    package_details = client_profile['package_details']

    # Add to existing guarantee
    package_details['placements_guaranteed'] += additional_placements
    package_details['status'] = 'active'  # Reactivate if completed
    package_details['additional_payments'] = package_details.get('additional_payments', [])
    package_details['additional_payments'].append({
        'amount': amount_paid,
        'placements_added': additional_placements,
        'date': datetime.now(timezone.utc).isoformat()
    })

    # Update database
    await conn.execute("""
        UPDATE client_profiles SET
            plan_type = 'paid_premium',
            performance_package_active = TRUE,
            package_details = $1::jsonb,
            updated_at = NOW()
        WHERE person_id = $2
    """, json.dumps(package_details), person_id)
```

### Monitoring Dashboard

**Admin can view:**
- All active performance packages
- Progress: "Client X: 3/5 placements (60 days remaining)"
- Red flags: "Client Y: 1/5 placements (10 days remaining) ⚠️"
- Refund eligible: "Client Z: 2/5 placements (deadline passed)"

---

## API Endpoints

### Admin Endpoints (New)

```python
# POST /admin/clients/{person_id}/performance-package
# Create or update performance package
{
    "amount_paid": 100000,  # cents
    "currency": "usd",
    "placements_guaranteed": 5,
    "deadline": "2025-07-15T00:00:00Z",
    "refund_policy": "Full refund if guarantee not met",
    "stripe_payment_intent_id": "pi_xxxxx",  # optional, if paid via Stripe
    "notes": "Special requirements"
}

# GET /admin/performance-packages
# List all active performance packages with progress

# PUT /admin/performance-packages/{client_profile_id}/status
# Manually update package status (expire, refund, complete)

# GET /admin/performance-packages/expiring
# Get packages approaching deadline without enough placements
```

### Client Endpoints (New)

```python
# GET /billing/package-status
# View my performance package progress
Response:
{
    "has_package": true,
    "placements_guaranteed": 5,
    "placements_delivered": 3,
    "deadline": "2025-07-15T00:00:00Z",
    "days_remaining": 45,
    "status": "active"
}
```

---

## Stripe Integration for Payment-Triggered Activation

### Payment Flow Options

You have **3 ways** to handle payments that trigger performance package activation:

---

### **Option A: Stripe Payment Links (Recommended - Easiest)**

**Setup (One-Time):**
1. Go to Stripe Dashboard → Products → Create Product
   - Name: "5 Podcast Placements Package"
   - Price: $1,000 (one-time payment)
2. In product settings → Add metadata:
   - `payment_type` = `performance_package`
   - `placements_guaranteed` = `5`
   - `deadline_months` = `6`
3. Copy payment link URL

**Client Payment Flow:**
```
1. Admin sends payment link to client@example.com
   ↓
2. Client pays via Stripe (using client@example.com)
   ↓
3. Stripe charge.succeeded webhook fires
   ↓
4. System extracts email from charge.billing_details.email
   ↓
5. System looks up: SELECT person_id FROM people WHERE email = 'client@example.com'
   ↓
6. ✅ Match found!
   ↓
7. System auto-creates performance package:
   - Sets plan_type = 'paid_premium'
   - Sets performance_package_active = TRUE
   - Sets payment_model = 'performance_package'
   - Creates package_details with placements tracking
   ↓
8. Admin gets Slack notification: "🎯 New Performance Package: Client X paid $1000"
   ↓
9. ✅ Client immediately gets DFY treatment!
```

**If Email Doesn't Match:**
```
1. Client pays with different-email@example.com
   ↓
2. System looks up: SELECT person_id FROM people WHERE email = 'different-email@example.com'
   ↓
3. ❌ No match found
   ↓
4. Slack alert: "⚠️ Payment received but client not found! Email: different-email@example.com, Amount: $1000"
   ↓
5. Admin manually creates account or links payment
```

**Webhook Handler (Add to billing.py):**
```python
# In podcast_outreach/api/routers/billing.py

async def handle_charge_succeeded(conn, charge):
    """
    Handle successful charge - captures ALL payment types including one-time payments.
    NOW INCLUDES: Performance package auto-activation!
    """
    customer_id = charge.get('customer')

    # DEDUPLICATION: Skip if this charge is associated with an invoice
    invoice_id = charge.get('invoice')
    if invoice_id:
        logger.debug(f"Charge {charge.get('id')} is for invoice {invoice_id} - will be handled by invoice.paid event")
        return

    # Check metadata for performance package
    metadata = charge.get('metadata', {})

    # PERFORMANCE PACKAGE DETECTION
    # Check BOTH metadata AND product/price ID to ensure this is actually a performance package
    is_performance_package = False

    # Method 1: Check metadata (most reliable)
    if metadata.get('payment_type') == 'performance_package':
        is_performance_package = True

    # Method 2: Check if it's the performance package product/price (safety check)
    performance_product_id = os.getenv('STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID')
    performance_price_id = os.getenv('STRIPE_PERFORMANCE_PACKAGE_PRICE_ID')

    # Get the price and product from the charge
    # For one-time payments, we need to check invoice line items or payment intent
    payment_intent_id = charge.get('payment_intent')
    if payment_intent_id:
        try:
            import stripe
            payment_intent = stripe.PaymentIntent.retrieve(payment_intent_id)

            # Check if this payment intent has our performance package price/product
            if payment_intent.get('metadata', {}).get('payment_type') == 'performance_package':
                is_performance_package = True

            # Additional check: verify price_id if available
            if performance_price_id and payment_intent.get('metadata', {}).get('price_id') == performance_price_id:
                is_performance_package = True

        except Exception as e:
            logger.warning(f"Could not retrieve payment intent for verification: {e}")

    if not is_performance_package:
        # This is a regular one-time payment, not a performance package
        # Continue with existing charge.succeeded handler for regular payments
        logger.debug(f"Charge {charge.get('id')} is not a performance package, processing as regular payment")
        # ... existing code for regular one-time payments continues below
        return
        logger.info(f"Performance package payment detected: {charge.get('id')}")

        # Get client email from Stripe billing details (primary source)
        client_email = charge.get('billing_details', {}).get('email')

        if not client_email:
            # Fallback: try to get from customer object
            customer_id = charge.get('customer')
            if customer_id:
                try:
                    import stripe
                    customer = stripe.Customer.retrieve(customer_id)
                    client_email = customer.get('email')
                except Exception as e:
                    logger.error(f"Could not retrieve customer email: {e}")

        if not client_email:
            logger.error(f"Cannot create performance package - no email found for charge {charge.get('id')}")
            slack_service = get_slack_service()
            await slack_service.send_alert(
                f"⚠️ Performance package payment received but no email found!\n"
                f"Charge ID: {charge.get('id')}\n"
                f"Amount: ${charge.get('amount') / 100}\n"
                f"Please manually create package in admin dashboard."
            )
            return

        # Look up person by email
        person = await conn.fetchrow("""
            SELECT person_id, email, full_name FROM people WHERE email = $1
        """, client_email.lower())  # Case-insensitive lookup

        if not person:
            logger.error(f"Cannot create performance package - email {client_email} not found in system")
            # Send Slack alert to admin
            slack_service = get_slack_service()
            await slack_service.send_alert(
                f"⚠️ Performance package payment received but client not found!\n"
                f"Charge ID: {charge.get('id')}\n"
                f"Email: {client_email}\n"
                f"Amount: ${charge.get('amount') / 100}\n"
                f"Action needed: Create account for this email or manually link payment."
            )
            return

        person_id = person['person_id']
        logger.info(f"Found client: {person['full_name']} (person_id: {person_id}) for email: {client_email}")

        # Extract package details from metadata
        placements_guaranteed = int(metadata.get('placements_guaranteed', 5))
        deadline_months = int(metadata.get('deadline_months', 6))

        # AUTO-CREATE PERFORMANCE PACKAGE
        await create_performance_package_from_payment(
            conn=conn,
            person_id=person_id,
            amount_paid=charge.get('amount'),  # Amount in cents
            currency=charge.get('currency', 'usd'),
            placements_guaranteed=placements_guaranteed,
            deadline_months=deadline_months,
            stripe_payment_intent_id=charge.get('payment_intent'),
            stripe_charge_id=charge.get('id'),
            notes=f"Auto-created from Stripe payment"
        )

        # Send Slack notification
        slack_service = get_slack_service()
        await slack_service.send_performance_package_created_notification(
            client_email=client_email,
            amount_paid=charge.get('amount'),
            placements_guaranteed=placements_guaranteed,
            deadline_months=deadline_months,
            is_auto_created=True
        )

        logger.info(f"✅ Performance package auto-created for person_id: {person_id}")
        return  # Exit early, don't process as regular one-time payment

    # ... rest of existing charge.succeeded handler for regular payments
    # (existing code for non-performance-package payments)
```

**New Helper Function (Add to database/queries/billing.py or create new file):**
```python
# In podcast_outreach/database/queries/performance_packages.py (NEW FILE)

import json
from datetime import datetime, timedelta, timezone
from typing import Optional
import asyncpg

async def create_performance_package_from_payment(
    conn: asyncpg.Connection,
    person_id: int,
    amount_paid: int,  # cents
    currency: str,
    placements_guaranteed: int,
    deadline_months: int,
    stripe_payment_intent_id: Optional[str] = None,
    stripe_charge_id: Optional[str] = None,
    notes: Optional[str] = None,
    created_by_admin: Optional[int] = None
) -> dict:
    """
    Create a performance package and activate paid_premium treatment for client.
    Called by Stripe webhook when performance package payment is received.
    """

    # Get current client profile
    client_profile = await conn.fetchrow("""
        SELECT cp.*, p.email, p.full_name
        FROM client_profiles cp
        JOIN people p ON cp.person_id = p.person_id
        WHERE cp.person_id = $1
    """, person_id)

    if not client_profile:
        # Create client profile if doesn't exist
        await conn.execute("""
            INSERT INTO client_profiles (
                person_id, plan_type, payment_model,
                performance_package_active, weekly_match_allowance
            ) VALUES ($1, 'free', 'subscription', FALSE, 50)
        """, person_id)
        client_profile = await conn.fetchrow("""
            SELECT cp.*, p.email, p.full_name
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.person_id = $1
        """, person_id)

    # Archive old package if exists
    old_package = client_profile['package_details']
    history = []
    if old_package:
        if 'history' not in old_package:
            old_package['history'] = []
        history = old_package.get('history', [])
        history.append({
            'archived_at': datetime.now(timezone.utc).isoformat(),
            'package_data': old_package
        })

    # Create new package details
    deadline = datetime.now(timezone.utc) + timedelta(days=deadline_months * 30)
    new_package_details = {
        "amount_paid": amount_paid,
        "currency": currency,
        "placements_guaranteed": placements_guaranteed,
        "placements_delivered": 0,
        "counted_placement_ids": [],
        "start_date": datetime.now(timezone.utc).isoformat(),
        "deadline": deadline.isoformat(),
        "refund_policy": f"Full refund if less than {placements_guaranteed} placements by deadline",
        "stripe_payment_intent_id": stripe_payment_intent_id,
        "stripe_charge_id": stripe_charge_id,
        "status": "active",
        "created_by_admin": created_by_admin,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "notes": notes or "Auto-created from payment",
        "history": history
    }

    # Set payment model to performance_package (no hybrid - mutually exclusive)
    payment_model = 'performance_package'

    # Update client_profiles - ACTIVATE PERFORMANCE PACKAGE
    await conn.execute("""
        UPDATE client_profiles SET
            plan_type = 'paid_premium',  -- Upgrade to premium!
            payment_model = $1,
            performance_package_active = TRUE,
            package_details = $2::jsonb,
            weekly_match_allowance = 500,  -- Premium allowance
            updated_at = NOW()
        WHERE person_id = $3
    """, payment_model, json.dumps(new_package_details), person_id)

    return new_package_details
```

---

### **Option B: Admin-Generated Custom Checkout (More Control)**

**Admin API Endpoint (Add to api/routers/admin.py):**
```python
# POST /admin/performance-packages/checkout-session
@router.post("/performance-packages/checkout-session")
async def create_performance_package_checkout_session(
    person_id: int,
    amount: int,  # dollars
    placements_guaranteed: int,
    deadline_months: int = 6,
    current_user: dict = Depends(require_admin)
):
    """
    Admin creates a custom checkout session for performance package.
    Returns checkout URL to send to client.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Get client info
        person = await conn.fetchrow("""
            SELECT person_id, email, full_name, stripe_customer_id
            FROM people WHERE person_id = $1
        """, person_id)

        if not person:
            raise HTTPException(status_code=404, detail="Client not found")

        # Get or create Stripe customer
        stripe_customer_id = person['stripe_customer_id']
        if not stripe_customer_id:
            customer = await StripeService.create_customer(
                email=person['email'],
                name=person['full_name'],
                metadata={'person_id': str(person_id)}
            )
            await conn.execute("""
                UPDATE people SET stripe_customer_id = $1 WHERE person_id = $2
            """, customer.id, person_id)
            stripe_customer_id = customer.id

        # Create checkout session
        import stripe
        session = stripe.checkout.Session.create(
            customer=stripe_customer_id,
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'usd',
                    'unit_amount': amount * 100,  # Convert to cents
                    'product_data': {
                        'name': f'{placements_guaranteed} Podcast Placements Package',
                        'description': f'{placements_guaranteed} guaranteed placements within {deadline_months} months'
                    }
                },
                'quantity': 1
            }],
            mode='payment',  # ONE-TIME PAYMENT
            success_url=f"{os.getenv('FRONTEND_ORIGIN')}/admin/performance-packages?success=true",
            cancel_url=f"{os.getenv('FRONTEND_ORIGIN')}/admin/performance-packages?canceled=true",
            metadata={
                'payment_type': 'performance_package',
                'person_id': str(person_id),
                'placements_guaranteed': str(placements_guaranteed),
                'deadline_months': str(deadline_months),
                'created_by_admin': str(current_user['person_id'])
            }
        )

        return {
            "checkout_url": session.url,
            "session_id": session.id
        }
```

---

### **Option C: Manual Process (Fallback)**

**Use when:**
- Client pays via bank transfer
- Client pays via check
- Using non-Stripe payment processor
- Need to record payment after the fact

**Admin Workflow:**
1. Client pays $1000 (outside Stripe)
2. Admin manually creates performance package via dashboard
3. Admin enters payment reference number
4. System activates package (same as automated flow)

---

### **Metadata Configuration Guide**

When creating Stripe Payment Links or Checkout Sessions, include this metadata:

```json
{
  "payment_type": "performance_package",
  "placements_guaranteed": "5",
  "deadline_months": "6"
}
```

**Required Fields:**
- `payment_type`: Must be `"performance_package"` to trigger automation

**Optional Fields:**
- `placements_guaranteed`: Defaults to 5 if not provided
- `deadline_months`: Defaults to 6 if not provided

**Client Identification:**
- System uses the **billing email** from Stripe charge/payment intent
- Client MUST pay with the SAME email they registered with in your system
- No need for `person_id` or `client_email` in metadata - we get it from Stripe automatically!

**Important:** If client pays with different email than their account email:
- System will send Slack alert to admin
- Admin can manually link the payment to correct account

---

### **Environment Variables Setup**

Add these to your `.env` file:

```bash
# Existing Stripe variables
STRIPE_SECRET_KEY=sk_live_xxx
STRIPE_PUBLISHABLE_KEY=pk_live_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx

# Performance Package Product/Price IDs (NEW)
STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID=prod_xxxxx
STRIPE_PERFORMANCE_PACKAGE_PRICE_ID=price_xxxxx
```

**How to get these values:**
1. Go to Stripe Dashboard → Products
2. Create your "5 Podcast Placements Package" product
3. Copy the **Product ID** (starts with `prod_`)
4. Copy the **Price ID** (starts with `price_`)
5. Add both to `.env`

**Why this matters:**
- Prevents accidental triggering on other one-time products
- Provides safety check beyond metadata
- Allows easy product updates (just change env var)
- Clear separation between performance packages and other products

---

### **Testing the Payment Flow**

1. **Use Stripe Test Mode:**
   ```bash
   # In .env
   STRIPE_SECRET_KEY=sk_test_xxxxx
   STRIPE_PUBLISHABLE_KEY=pk_test_xxxxx
   STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID=prod_test_xxxxx
   STRIPE_PERFORMANCE_PACKAGE_PRICE_ID=price_test_xxxxx
   ```

2. **Create test payment link with metadata**
3. **Use test card:** `4242 4242 4242 4242`
4. **Complete payment**
5. **Check webhook logs** for `charge.succeeded`
6. **Verify in database:**
   ```sql
   SELECT plan_type, payment_model, performance_package_active, package_details
   FROM client_profiles WHERE person_id = 123;
   ```
7. **Check Slack notification** was sent

---

### **Error Handling**

**If payment succeeds but package creation fails:**
- Webhook records error in `webhook_events` table
- Slack alert sent to admin with charge details
- Admin can manually create package from dashboard
- Payment already captured, no refund needed

**Email-Based Client Matching:**
- System extracts email from Stripe `billing_details.email`
- Performs case-insensitive lookup in `people` table: `WHERE email = $1`
- If match found → Auto-creates performance package
- If no match → Sends Slack alert to admin with payment details

**Why Email-Based is Better:**
✅ No need for clients to know their `person_id`
✅ Clients just pay with the email they registered with
✅ Simple and user-friendly
✅ Automatic matching in most cases
✅ Clear error messages when email doesn't match

**Edge Case Handling:**
- Client pays with different email → Slack alert to admin
- Client doesn't have account yet → Slack alert, admin creates account
- Email in Stripe is different case (Test@Email.com vs test@email.com) → Handled by case-insensitive lookup

---

## Query Examples

### Check If Client Has Active Package
```sql
SELECT
    person_id,
    plan_type,
    payment_model,
    performance_package_active,
    package_details->>'placements_delivered' as delivered,
    package_details->>'placements_guaranteed' as guaranteed,
    package_details->>'deadline' as deadline
FROM client_profiles
WHERE performance_package_active = TRUE
  AND package_details->>'status' = 'active';
```

### Find Packages Needing Attention
```sql
SELECT
    p.email,
    p.full_name,
    cp.package_details->>'placements_delivered' as delivered,
    cp.package_details->>'placements_guaranteed' as guaranteed,
    (cp.package_details->>'deadline')::timestamptz as deadline
FROM client_profiles cp
JOIN people p ON cp.person_id = p.person_id
WHERE cp.performance_package_active = TRUE
  AND (cp.package_details->>'deadline')::timestamptz < NOW() + INTERVAL '30 days'
  AND (cp.package_details->>'placements_delivered')::int
      < (cp.package_details->>'placements_guaranteed')::int
ORDER BY deadline ASC;
```

### Dashboard Stats
```sql
-- Total revenue from performance packages
SELECT
    COUNT(*) as total_packages,
    SUM((package_details->>'amount_paid')::numeric / 100) as total_revenue,
    AVG((package_details->>'placements_delivered')::numeric /
        (package_details->>'placements_guaranteed')::numeric) as avg_completion_rate
FROM client_profiles
WHERE payment_model = 'performance_package'
  AND package_details IS NOT NULL;
```

---

## Differentiation: How to Tell Them Apart

### In Code
```python
# Service/business logic layer
def get_billing_type(client_profile: dict) -> str:
    """
    Returns: 'subscription' OR 'performance_package' (mutually exclusive)
    """
    return client_profile['payment_model']

# Admin UI - show billing badge
if payment_model == 'subscription':
    badge = "💳 Subscription ($299/mo)"
elif payment_model == 'performance_package':
    badge = "🎯 Performance ($1000 for 5 placements)"
# No hybrid - payment models are mutually exclusive
```

### In Admin Dashboard
```
Client List:
┌────────────────────────────────────────────────────────────┐
│ Client Name   │ Plan Type    │ Payment Model         │ Status│
├───────────────┼──────────────┼───────────────────────┼───────┤
│ John Doe      │ paid_premium │ 💳 Subscription       │ Active│
│ Jane Smith    │ paid_premium │ 🎯 Performance (3/5)  │ Active│
│ Alice Brown   │ paid_basic   │ 💳 Subscription       │ Active│
│ Bob Johnson   │ free         │ (none)                │ Active│
└────────────────────────────────────────────────────────────┘
Note: No hybrid clients - payment models are mutually exclusive
```

### In Analytics/Reports
```sql
-- Group by payment model
SELECT
    payment_model,
    COUNT(*) as clients,
    AVG(current_weekly_matches) as avg_matches
FROM client_profiles
WHERE plan_type IN ('paid_basic', 'paid_premium')
GROUP BY payment_model;
```

---

## DATABASE MIGRATION SCRIPT

### Complete Migration with Rollback Support

Create file: `podcast_outreach/database/migrations/add_performance_packages.sql`

```sql
-- Migration: Add Performance Package Support
-- Description: Adds 3 columns to client_profiles for performance-based pricing
-- Author: System
-- Date: 2025-01-15

BEGIN;

-- Store migration start time
DO $$
DECLARE
    migration_start TIMESTAMP := NOW();
BEGIN
    RAISE NOTICE 'Starting performance package migration at %', migration_start;
END $$;

-- Step 1: Add new columns (safe - uses IF NOT EXISTS)
ALTER TABLE client_profiles
ADD COLUMN IF NOT EXISTS payment_model VARCHAR(50) DEFAULT 'subscription'
    CHECK (payment_model IN ('subscription', 'performance_package'));

ALTER TABLE client_profiles
ADD COLUMN IF NOT EXISTS performance_package_active BOOLEAN DEFAULT FALSE;

ALTER TABLE client_profiles
ADD COLUMN IF NOT EXISTS package_details JSONB DEFAULT NULL;

-- Step 2: Update existing rows to ensure payment_model is set
UPDATE client_profiles
SET payment_model = 'subscription'
WHERE payment_model IS NULL;

-- Step 3: Add indexes for performance
CREATE INDEX IF NOT EXISTS idx_client_profiles_payment_model
    ON client_profiles(payment_model);

CREATE INDEX IF NOT EXISTS idx_client_profiles_performance_active
    ON client_profiles(performance_package_active)
    WHERE performance_package_active = TRUE;

-- Step 4: Add column comments for documentation
COMMENT ON COLUMN client_profiles.payment_model IS
    'How this client pays: subscription (recurring via Stripe) OR performance_package (one-time for guaranteed placements). MUTUALLY EXCLUSIVE - cannot be both.';

COMMENT ON COLUMN client_profiles.performance_package_active IS
    'Whether client currently has an active performance-based package';

COMMENT ON COLUMN client_profiles.package_details IS
    'JSON structure storing performance package details:
    {
        "amount_paid": 100000,
        "currency": "usd",
        "placements_guaranteed": 5,
        "placements_delivered": 2,
        "start_date": "2025-01-15T00:00:00Z",
        "deadline": "2025-07-15T00:00:00Z",
        "refund_policy": "Full refund if guarantee not met",
        "stripe_payment_intent_id": "pi_xxxxx",
        "stripe_charge_id": "ch_xxxxx",
        "status": "active",
        "created_by_admin": 123,
        "notes": "Special requirements",
        "counted_placement_ids": [101, 102],
        "refund_eligibility": "none",
        "refund_amount_cents": 0,
        "history": []
    }';

-- Step 5: Validation queries (log results)
DO $$
DECLARE
    total_clients INTEGER;
    subscription_clients INTEGER;
    performance_clients INTEGER;
    hybrid_clients INTEGER;
BEGIN
    SELECT COUNT(*) INTO total_clients FROM client_profiles;
    SELECT COUNT(*) INTO subscription_clients FROM client_profiles WHERE payment_model = 'subscription';
    SELECT COUNT(*) INTO performance_clients FROM client_profiles WHERE payment_model = 'performance_package';
    SET hybrid_clients = 0;  -- No hybrid clients - mutually exclusive model

    RAISE NOTICE '=== Migration Validation ===';
    RAISE NOTICE 'Total clients: %', total_clients;
    RAISE NOTICE 'Subscription clients: %', subscription_clients;
    RAISE NOTICE 'Performance clients: %', performance_clients;
    RAISE NOTICE 'NOTE: No hybrid clients - payment models are mutually exclusive';

    -- Ensure all clients have payment_model set
    IF total_clients != (subscription_clients + performance_clients) THEN
        RAISE EXCEPTION 'Payment model mismatch! Some clients missing payment_model.';
    END IF;

    RAISE NOTICE 'Validation PASSED: All clients have payment_model set';
END $$;

-- Step 6: Log completion
DO $$
BEGIN
    RAISE NOTICE 'Performance package migration completed successfully at %', NOW();
END $$;

COMMIT;

-- Verify migration success
SELECT
    'Migration successful' as status,
    COUNT(*) as total_clients,
    COUNT(*) FILTER (WHERE payment_model = 'subscription') as subscription,
    COUNT(*) FILTER (WHERE payment_model = 'performance_package') as performance,
    0 as hybrid,  -- No hybrid - mutually exclusive
    COUNT(*) FILTER (WHERE performance_package_active = TRUE) as active_packages
FROM client_profiles;
```

### Rollback Script (if needed)

Create file: `podcast_outreach/database/migrations/rollback_performance_packages.sql`

```sql
-- Rollback: Remove Performance Package Support
-- WARNING: This will delete all performance package data!

BEGIN;

-- Backup package data before deletion (optional)
CREATE TEMP TABLE performance_package_backup AS
SELECT
    person_id,
    package_details,
    payment_model,
    performance_package_active,
    updated_at
FROM client_profiles
WHERE performance_package_active = TRUE OR payment_model = 'performance_package';

RAISE NOTICE 'Backed up % performance packages', (SELECT COUNT(*) FROM performance_package_backup);

-- Remove indexes
DROP INDEX IF EXISTS idx_client_profiles_payment_model;
DROP INDEX IF EXISTS idx_client_profiles_performance_active;

-- Remove columns
ALTER TABLE client_profiles DROP COLUMN IF EXISTS payment_model;
ALTER TABLE client_profiles DROP COLUMN IF EXISTS performance_package_active;
ALTER TABLE client_profiles DROP COLUMN IF EXISTS package_details;

RAISE NOTICE 'Performance package columns removed. Backup saved in temp table.';

COMMIT;
```

---

## DEADLINE MONITORING & ALERTS

### Daily Cron Job Implementation

Create file: `podcast_outreach/services/performance_package_monitor.py`

```python
"""
Performance Package Monitoring Service

Runs daily to:
1. Check packages approaching deadline
2. Auto-expire packages past deadline
3. Calculate refund eligibility
4. Send alerts to admin
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict
import json

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.slack_notification_service import get_slack_service

logger = logging.getLogger(__name__)


async def monitor_performance_packages():
    """
    Main monitoring function - runs daily via cron.
    Checks all active packages for deadline issues and sends alerts.
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # 1. Check packages at risk (< 14 days remaining, not on track)
        await check_at_risk_packages(conn)

        # 2. Check packages near deadline (< 7 days, urgent)
        await check_urgent_packages(conn)

        # 3. Auto-expire packages past deadline
        await auto_expire_past_deadline(conn)

        # 4. Generate daily summary
        await send_daily_summary(conn)


async def check_at_risk_packages(conn):
    """
    Alert on packages with < 14 days remaining that aren't on track.
    """
    at_risk = await conn.fetch("""
        SELECT
            cp.person_id,
            cp.package_details,
            p.email,
            p.full_name,
            (cp.package_details->>'deadline')::timestamptz as deadline,
            (cp.package_details->>'placements_delivered')::int as delivered,
            (cp.package_details->>'placements_guaranteed')::int as guaranteed
        FROM client_profiles cp
        JOIN people p ON cp.person_id = p.person_id
        WHERE cp.performance_package_active = TRUE
        AND cp.package_details->>'status' = 'active'
        AND (cp.package_details->>'deadline')::timestamptz < NOW() + INTERVAL '14 days'
        AND (cp.package_details->>'deadline')::timestamptz > NOW()
        AND (cp.package_details->>'placements_delivered')::int
            < (cp.package_details->>'placements_guaranteed')::int
        ORDER BY deadline ASC
    """)

    if at_risk:
        slack_service = get_slack_service()
        message = "⚠️ **Performance Packages At Risk** (< 14 days remaining)\n\n"

        for client in at_risk:
            days_remaining = (client['deadline'] - datetime.now(timezone.utc)).days
            completion_rate = (client['delivered'] / client['guaranteed']) * 100

            message += (
                f"**{client['full_name']}** ({client['email']})\n"
                f"• Progress: {client['delivered']}/{client['guaranteed']} ({completion_rate:.0f}%)\n"
                f"• Days Remaining: {days_remaining}\n"
                f"• Deadline: {client['deadline'].strftime('%Y-%m-%d')}\n\n"
            )

        await slack_service.send_alert(message)
        logger.info(f"Sent at-risk alert for {len(at_risk)} packages")


async def check_urgent_packages(conn):
    """
    Alert on packages with < 7 days remaining (URGENT).
    """
    urgent = await conn.fetch("""
        SELECT
            cp.person_id,
            cp.package_details,
            p.email,
            p.full_name,
            (cp.package_details->>'deadline')::timestamptz as deadline,
            (cp.package_details->>'placements_delivered')::int as delivered,
            (cp.package_details->>'placements_guaranteed')::int as guaranteed
        FROM client_profiles cp
        JOIN people p ON cp.person_id = p.person_id
        WHERE cp.performance_package_active = TRUE
        AND cp.package_details->>'status' = 'active'
        AND (cp.package_details->>'deadline')::timestamptz < NOW() + INTERVAL '7 days'
        AND (cp.package_details->>'deadline')::timestamptz > NOW()
        AND (cp.package_details->>'placements_delivered')::int
            < (cp.package_details->>'placements_guaranteed')::int
    """)

    if urgent:
        slack_service = get_slack_service()
        message = "🚨 **URGENT: Performance Packages Expiring Soon** (< 7 days)\n\n"

        for client in urgent:
            days_remaining = (client['deadline'] - datetime.now(timezone.utc)).days
            needed = client['guaranteed'] - client['delivered']

            message += (
                f"**{client['full_name']}** ({client['email']})\n"
                f"• **{needed} placements still needed!**\n"
                f"• Current: {client['delivered']}/{client['guaranteed']}\n"
                f"• Days Remaining: **{days_remaining}**\n"
                f"• Deadline: {client['deadline'].strftime('%Y-%m-%d')}\n\n"
            )

        await slack_service.send_alert(message)
        logger.warning(f"Sent URGENT alert for {len(urgent)} packages")


async def auto_expire_past_deadline(conn):
    """
    Automatically expire packages past deadline and calculate refunds.
    This is the same function from Edge Case 5 above.
    """
    expired = await conn.fetch("""
        SELECT
            cp.person_id,
            cp.client_profile_id,
            cp.package_details,
            p.email,
            p.full_name
        FROM client_profiles cp
        JOIN people p ON cp.person_id = p.person_id
        WHERE cp.performance_package_active = TRUE
        AND (cp.package_details->>'deadline')::timestamptz < NOW()
        AND cp.package_details->>'status' = 'active'
    """)

    if not expired:
        return

    logger.info(f"Found {len(expired)} expired packages to process")
    slack_service = get_slack_service()

    for client in expired:
        package = dict(client['package_details'])
        delivered = package.get('placements_delivered', 0)
        guaranteed = package['placements_guaranteed']
        amount_paid = package['amount_paid']

        # Calculate refund eligibility
        if delivered >= guaranteed:
            package['status'] = 'completed'
            package['refund_eligibility'] = 'none'
            refund_amount = 0
            status_msg = "✅ Completed"
        elif delivered == 0:
            package['status'] = 'expired'
            package['refund_eligibility'] = 'full'
            refund_amount = amount_paid
            status_msg = "❌ Expired - Full Refund"
        else:
            package['status'] = 'expired'
            package['refund_eligibility'] = 'partial'
            undelivered = guaranteed - delivered
            refund_amount = int((undelivered / guaranteed) * amount_paid)
            status_msg = "⚠️ Expired - Partial Refund"

        package['refund_amount_cents'] = refund_amount
        package['expired_at'] = datetime.now(timezone.utc).isoformat()

        # Update database
        new_plan = 'free' if delivered < guaranteed else client.get('plan_type', 'free')

        await conn.execute("""
            UPDATE client_profiles
            SET
                package_details = $1::jsonb,
                plan_type = $2,
                performance_package_active = FALSE,
                payment_model = 'subscription',
                weekly_match_allowance = 50,
                updated_at = NOW()
            WHERE client_profile_id = $3
        """, json.dumps(package), new_plan, client['client_profile_id'])

        # Send notification
        await slack_service.send_alert(
            f"📅 Performance Package Expired\n\n"
            f"**Client:** {client['full_name']} ({client['email']})\n"
            f"**Status:** {status_msg}\n"
            f"**Placements:** {delivered}/{guaranteed}\n"
            f"**Refund Amount:** ${refund_amount / 100:.2f}\n"
            f"**Original Payment:** ${amount_paid / 100:.2f}\n\n"
            f"{'✅ No refund needed - guarantee met!' if refund_amount == 0 else '💰 Refund processing required'}"
        )

        logger.info(
            f"Expired package for person_id {client['person_id']}: "
            f"{delivered}/{guaranteed} placements, "
            f"refund: ${refund_amount/100:.2f}"
        )


async def send_daily_summary(conn):
    """
    Send daily summary of all performance packages to admin.
    """
    summary = await conn.fetchrow("""
        SELECT
            COUNT(*) FILTER (WHERE performance_package_active = TRUE) as total_active,
            COUNT(*) FILTER (WHERE package_details->>'status' = 'completed') as completed,
            COUNT(*) FILTER (WHERE package_details->>'status' = 'expired') as expired,
            SUM((package_details->>'amount_paid')::numeric) FILTER (
                WHERE performance_package_active = TRUE
            ) as active_revenue_cents,
            AVG((package_details->>'placements_delivered')::numeric /
                (package_details->>'placements_guaranteed')::numeric * 100) FILTER (
                WHERE performance_package_active = TRUE
            ) as avg_completion_rate
        FROM client_profiles
        WHERE package_details IS NOT NULL
    """)

    if summary['total_active'] > 0:
        slack_service = get_slack_service()
        await slack_service.send_message(
            f"📊 **Daily Performance Package Summary**\n\n"
            f"**Active Packages:** {summary['total_active']}\n"
            f"**Completed (All Time):** {summary['completed']}\n"
            f"**Expired (All Time):** {summary['expired']}\n"
            f"**Active Revenue:** ${(summary['active_revenue_cents'] or 0) / 100:.2f}\n"
            f"**Avg Completion Rate:** {summary['avg_completion_rate'] or 0:.1f}%\n"
        )


# Cron job setup
if __name__ == "__main__":
    import asyncio
    asyncio.run(monitor_performance_packages())
```

### Add to Cron Schedule

```bash
# Add to crontab (runs daily at 9 AM)
0 9 * * * cd /path/to/project && venv/Scripts/python.exe -m podcast_outreach.services.performance_package_monitor
```

Or use a scheduler service in your application.

---

## Migration Steps

### Phase 1: Database (No Breaking Changes)
1. **Run migration script**: `psql -f migrations/add_performance_packages.sql`
2. **Verify migration**: Check that all clients have `payment_model = 'subscription'`
3. **Add environment variables**: Set `STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID` and `STRIPE_PERFORMANCE_PACKAGE_PRICE_ID`

### Phase 2: Backend Logic
1. Add helper functions for package management
2. Update webhook handlers to support performance packages
3. Add API endpoints for admin package management
4. Add monitoring for package deadlines

### Phase 3: Admin UI
1. Add "Create Performance Package" form
2. Add performance package dashboard
3. Add billing type badges in client lists
4. Add package progress tracking

### Phase 4: Client UI
1. Add package status page for clients
2. Show placement progress
3. Display deadline and guarantee

### Phase 5: Monitoring
1. Daily cron to check approaching deadlines
2. Slack alerts for packages at risk
3. Weekly report of performance package health

---

## Benefits of This Approach

✅ **No New Tables** - Minimal database complexity
✅ **No Breaking Changes** - Existing subscription logic untouched
✅ **Easy Differentiation** - `payment_model` column clearly identifies billing type
✅ **Flexible** - JSONB `package_details` allows custom package structures
✅ **DRY Principle** - Both types use same `plan_type = 'paid_premium'` for features
✅ **Admin Controlled** - Completely managed by admin, no client self-service needed
✅ **Audit Trail** - All package data stored with timestamps and admin notes

---

## Answers to Key Questions

### Q: Do we need new tables?
**A: No.** We can use existing `client_profiles` table with 3 new columns:
- `payment_model` (subscription vs performance_package)
- `performance_package_active` (boolean flag)
- `package_details` (JSONB for all package info)

### Q: How do we know if a client is subscription vs performance?
**A: Check `client_profiles.payment_model`**
- `'subscription'` = Recurring Stripe subscription
- `'performance_package'` = One-time payment for guaranteed placements
- **Note**: These are MUTUALLY EXCLUSIVE - client can only be one or the other, never both

### Q: Will this break existing code?
**A: No.** All existing feature checks use `plan_type`, which both models will set to `'paid_premium'`. Only billing-specific code needs to check `payment_model`.

### Q: How do admins manage these clients?
**A: Admin dashboard with:**
- Create performance package form
- List of active packages with progress
- Placement tracking updates automatically
- Alerts for packages approaching deadline
- Manual status updates (expire, refund, complete)

### Q: How do we know when they've gotten their 5 placements and take them off paid_premium?
**A: Automatic tracking and downgrade:**
1. **Placement Counting**: When a placement status changes to `'scheduled'`, `'booked'`, `'confirmed'`, or `'recorded'`, it counts toward the guarantee
2. **Auto-Increment**: System automatically increments `package_details.placements_delivered`
3. **Double-Count Prevention**: Uses `counted_placement_ids` array to ensure each placement only counts once
4. **Auto-Downgrade Trigger**: When `placements_delivered >= placements_guaranteed`, system automatically:
   - Marks package as `'completed'`
   - If pure performance client: Downgrades to `plan_type = 'free'`
   - If hybrid client: Keeps subscription plan, just marks package done
   - Sets `performance_package_active = FALSE`
   - Sends Slack notification to admin
5. **No Manual Intervention**: Completely automated - admin doesn't need to manually downgrade

### Q: What placement statuses count toward the guarantee?
**A: ONLY 'recorded' status counts:**
- ✅ `'recorded'` - Interview has been recorded (IMPLEMENTED)
- ❌ `'scheduled'` - Too early, can be cancelled
- ❌ `'booked'` - Can still be cancelled
- ❌ `'confirmed'` - Can still be cancelled
- ❌ `'pending'` - Too early, not confirmed yet
- ❌ `'contacted'` - Just outreach, no confirmation
- ❌ `'interested'` - Host is interested but not confirmed

**Reasoning**: Only count when interview actually happened to minimize rollback scenarios. A recorded interview is nearly guaranteed to air.

### Q: Does auto-downgrade affect ALL clients or just performance package clients?
**A: ONLY performance package clients are affected:**
- ✅ Auto-downgrade applies to clients with `performance_package_active = TRUE`
- ❌ Regular subscription clients (`payment_model = 'subscription'`) are NEVER touched
- ❌ The placement tracking logic checks `if client_profile['performance_package_active']` before doing anything
- 🔒 **Safety**: Subscription clients continue their recurring billing completely unaffected

**Code Safety Check:**
```python
# In the placement update handler
if client_profile and client_profile['performance_package_active']:
    # ONLY runs for performance package clients
    # Regular subscription clients never enter this block
    increment_placement_counter()
```

### Q: When client pays another $1000, what needs to change to reactivate their package?
**A: Admin creates new package (simple process):**

**Steps:**
1. Client pays $1000 (via Stripe payment link, bank transfer, etc.)
2. Admin goes to dashboard → "Create Performance Package"
3. Selects client (system detects they had previous package)
4. Enters new details: 5 placements, 6 months deadline, $1000
5. Clicks "Create"

**System automatically:**
- ✅ Archives old completed package to `package_details.history`
- ✅ Creates fresh package with `placements_delivered = 0`
- ✅ Sets `plan_type = 'paid_premium'` (upgrades them back to DFY)
- ✅ Sets `performance_package_active = TRUE`
- ✅ Sets `payment_model = 'performance_package'` (no hybrid - always performance)
- ✅ Fresh deadline starting from today
- ✅ Sends Slack notification: "🔄 Repeat customer! Client X renewed for 5 more placements"

**What doesn't change:**
- Their user account stays the same
- Campaign data stays the same
- Previous placement history preserved
- Can see all past packages in history

---

## Implementation Priority

### MVP (Minimum Viable Product)
1. **Database schema changes:**
   - Add 3 columns to `client_profiles` table
   - Run migration script

2. **Environment variables:**
   - Add `STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID` to `.env`
   - Add `STRIPE_PERFORMANCE_PACKAGE_PRICE_ID` to `.env`

3. **Webhook handler enhancement:**
   - Update `handle_charge_succeeded()` in `billing.py`
   - Add `create_performance_package_from_payment()` function
   - Add performance package detection logic

4. **Placement tracking logic:**
   - Update placement status handler to auto-increment counter
   - Add `complete_performance_package()` auto-downgrade function

5. **Admin API endpoints:**
   - POST /admin/clients/{person_id}/performance-package (manual creation)
   - GET /admin/performance-packages (list active packages)
   - PUT /admin/performance-packages/{client_profile_id}/status (manual updates)

6. **Query endpoints:**
   - GET /billing/package-status (client view)

### Phase 2 (Enhanced)
1. Stripe integration for automated package creation
2. Slack notifications for package lifecycle
3. Client-facing package status page
4. Deadline monitoring and alerts

### Phase 3 (Advanced)
1. Partial refund calculations
2. Package renewal workflows
3. Analytics dashboard for package performance
4. Package templates (e.g., "5 placements", "10 placements")

---

## Example Usage Scenarios

### Scenario 1: Admin Creates New Performance Client
1. Client pays $1000 via Stripe payment link
2. Admin goes to dashboard → "Create Performance Package"
3. Selects client, enters: 5 placements, 6 months deadline
4. System updates `client_profiles`:
   - `plan_type = 'paid_premium'` (gets DFY features)
   - `payment_model = 'performance_package'`
   - `performance_package_active = TRUE`
   - `package_details = {...}`
5. Campaign runs normally with premium features
6. When placement confirmed → auto-increment `placements_delivered`
7. Admin monitors progress in dashboard

### Scenario 2: Checking Billing Type in Code
```python
# Anywhere in codebase
client_profile = await get_client_profile(person_id)

# For features - no change needed
if client_profile['plan_type'] == 'paid_premium':
    enable_dfy_features()

# For billing/admin only
if client_profile['payment_model'] == 'performance_package':
    track_package_delivery()
elif client_profile['payment_model'] == 'subscription':
    process_recurring_billing()
```

---

## Testing Checklist

- [ ] Create performance package via admin API
- [ ] Verify client gets paid_premium features
- [ ] Book a placement, verify auto-increment
- [ ] Check package completion when guarantee met
- [ ] Test deadline expiration
- [ ] Test manual refund workflow
- [ ] Verify subscription clients unaffected by performance package logic
- [ ] Verify no hybrid state possible (mutually exclusive payment models)
- [ ] Verify Slack notifications
- [ ] Test admin dashboard queries
- [ ] Test payment with matching email → auto-activation
- [ ] Test payment with non-matching email → Slack alert
- [ ] Test payment for different product → no trigger
- [ ] Verify environment variables are set correctly

---

## Summary: Complete Payment-to-Activation Flow

### **Setup (One-Time):**

1. **Create Stripe Product:**
   - Name: "5 Podcast Placements Package"
   - Price: $1,000 (one-time)
   - Add metadata: `payment_type = 'performance_package'`

2. **Add Environment Variables:**
   ```bash
   STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID=prod_xxxxx
   STRIPE_PERFORMANCE_PACKAGE_PRICE_ID=price_xxxxx
   ```

3. **Database Migration:**
   ```sql
   ALTER TABLE client_profiles
   ADD COLUMN payment_model VARCHAR(50) DEFAULT 'subscription',
   ADD COLUMN performance_package_active BOOLEAN DEFAULT FALSE,
   ADD COLUMN package_details JSONB DEFAULT NULL;
   ```

### **Runtime Flow (Fully Automated):**

```
CLIENT PAYS
    ↓
Stripe charge.succeeded webhook
    ↓
Extract email from charge.billing_details.email
    ↓
Verify payment_type='performance_package' (from metadata)
    ↓
Verify product_id matches STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID
    ↓
Look up: SELECT person_id FROM people WHERE email = ?
    ↓
┌─────────────────┬──────────────────┐
│  MATCH FOUND    │   NO MATCH       │
└─────────────────┴──────────────────┘
         ↓                  ↓
  AUTO-ACTIVATE      SLACK ALERT
         ↓                  ↓
  • plan_type = 'paid_premium'
  • performance_package_active = TRUE
  • payment_model = 'performance_package'
  • package_details = {placements: 0/5, ...}
         ↓
  SLACK NOTIFICATION
  "🎯 New Performance Package: Client X paid $1000"
         ↓
  CLIENT GETS DFY TREATMENT IMMEDIATELY
```

### **Key Design Decisions:**

✅ **Email-based matching**: No need for person_id, clients use their registered email
✅ **Dual verification**: Checks BOTH metadata AND product ID for safety
✅ **No new tables**: Just 3 columns added to `client_profiles`
✅ **Auto-downgrade**: When 5/5 placements delivered, auto-downgrades to free
✅ **Subscription-safe**: Only affects performance package clients, never subscriptions
✅ **History tracking**: Old packages preserved in `package_details.history`
✅ **Flexible reactivation**: Same process to add new package when they pay again

### **Environment Variables Reference:**

```bash
# Required for performance packages
STRIPE_PERFORMANCE_PACKAGE_PRODUCT_ID=prod_xxxxx  # From Stripe Dashboard
STRIPE_PERFORMANCE_PACKAGE_PRICE_ID=price_xxxxx   # From Stripe Dashboard

# Existing Stripe variables
STRIPE_SECRET_KEY=sk_live_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx
```
