# Performance Package Testing Guide

Complete step-by-step guide to test the performance-based pricing system end-to-end.

## 🎯 Testing Objectives

1. ✅ Create test account and campaign
2. ✅ Activate performance package via Stripe test payment
3. ✅ Test atomic placement increment logic
4. ✅ Verify auto-completion and downgrade at 5/5
5. ✅ Confirm Slack notifications
6. ✅ Validate JSONB data integrity

---

## 📋 Prerequisites

- PostgreSQL database running
- `.env` file configured with database credentials
- Stripe test mode enabled
- Stripe webhook configured for performance package payments
- Slack webhook configured (optional for notifications)

---

## 🚀 Step-by-Step Testing Workflow

### **Step 1: Create Test Account**

Run the setup script to create a test user, campaign, and media records:

```bash
venv/Scripts/python.exe test_performance_setup.py
```

**What this does:**
- Creates user: `test_performance@example.com`
- Creates a test campaign
- Creates/finds 5 media (podcast) records
- Saves account info to `test_performance_account_info.txt`

**Expected Output:**
```
✓ Created new test user: test_performance@example.com
✓ Person ID: 123
✓ Campaign ID: uuid-here
✓ Found 5 existing media records
```

**Verify:** Check that `test_performance_account_info.txt` was created with account details.

---

### **Step 2: Verify Initial State**

Before activating the package, verify the client is on the free plan:

```bash
venv/Scripts/python.exe verify_performance_package.py
```

**Expected Output:**
```
Plan Type:      free
Payment Model:  subscription
Package Active: False
⚠ No package_details found
```

This confirms the account starts in the correct state.

---

### **Step 3: Activate Performance Package via Stripe Test Payment**

**CRITICAL: The email used in Stripe MUST match `test_performance@example.com`**

1. Get your Stripe test payment link for performance packages
2. Use Stripe test card: `4242 4242 4242 4242`
3. Enter test email: `test_performance@example.com` (MUST MATCH)
4. Complete payment

**What happens:**
- Stripe sends webhook to `/api/webhooks/stripe`
- Webhook handler in `billing.py` detects performance package payment
- `create_performance_package_from_payment()` is called
- Client upgraded to `paid_premium` with `payment_model='performance_package'`
- Package details stored in JSONB with 0/5 placements

**Verify the package was created:**

```bash
venv/Scripts/python.exe verify_performance_package.py
```

**Expected Output:**
```
Plan Type:                paid_premium
Payment Model:            performance_package
Package Active:           True

Package Details:
  Status:                  active
  Placements Delivered:    0
  Placements Guaranteed:   5
  Amount Paid:             $1000.00
  Counted Placement IDs:   []
```

**Troubleshooting:**
- If package not created, check Stripe webhook logs
- Ensure email in Stripe matches test account email exactly
- Check webhook endpoint is receiving POST requests
- Review Slack for creation notification

---

### **Step 4: Create Test Placements**

Run the placement workflow script:

```bash
venv/Scripts/python.exe test_placement_workflow.py
```

**Interactive Menu - Choose Option 1:**
```
1. Create test placements (5 placements)
```

**Expected Output:**
```
✓ Created Placement 1: ID 101 (Media: 1)
✓ Created Placement 2: ID 102 (Media: 2)
✓ Created Placement 3: ID 103 (Media: 3)
✓ Created Placement 4: ID 104 (Media: 4)
✓ Created Placement 5: ID 105 (Media: 5)
```

**Verify placements created:**

```bash
venv/Scripts/python.exe verify_performance_package.py
```

Look for the "PLACEMENTS VERIFICATION" section showing all 5 placements with status `pending`.

---

### **Step 5: Test Placement Status Updates (Non-Recorded)**

Test that non-'recorded' statuses don't increment the counter.

**In the placement workflow menu, choose Option 3:**
```
3. Update placement status
```

**Test sequence:**
1. Select Placement 1
2. Change status to `contacted`
3. Verify package still shows 0/5

**Expected Behavior:**
- Status changes successfully
- Package counter remains at 0/5
- No Slack notification sent

This confirms only 'recorded' status increments the counter.

---

### **Step 6: Test First 'Recorded' Placement**

**In the placement workflow menu, choose Option 4:**
```
4. Mark placement as 'recorded'
```

**Select Placement 1**

**Expected Output:**
```
📝 Updating placement 101 to 'recorded'...
   ✓ Status changed: contacted → recorded

🎯 Status is 'recorded' - triggering performance package increment...
   ✓ Performance package increment completed

CURRENT PERFORMANCE PACKAGE STATUS
==================================================
Package Details:
  Placements Delivered: 1
  Placements Guaranteed: 5
  Counted Placement IDs: [101]

Progress: 1/5 (20.0%)
Progress Bar: [====                ]
```

**Verify in database:**

```bash
venv/Scripts/python.exe verify_performance_package.py
```

**Check INCREMENT LOGIC VERIFICATION section:**
```
✅ PASS: counted_placement_ids array length matches placements_delivered
✅ PASS: All recorded placements are correctly counted
```

**Check Slack:** You should see a notification like:
```
📊 Performance Package Progress: test_performance@example.com
Placements: 1/5 recorded
Latest: Recorded placement #1
```

---

### **Step 7: Test Idempotency (Double-Counting Protection)**

Try marking the same placement as 'recorded' again.

**Expected Behavior:**
- Update succeeds (status remains 'recorded')
- Counter DOES NOT increment (stays at 1/5)
- No duplicate in `counted_placement_ids` array

**Verify:**
```bash
venv/Scripts/python.exe verify_performance_package.py
```

The atomic query in `increment_package_placements_atomic()` uses:
```sql
WHERE NOT (package_details->'counted_placement_ids' @> to_jsonb($2))
```

This ensures no double-counting.

---

### **Step 8: Quick Test - Mark All 5 as Recorded**

For rapid testing of the full flow, use Option 6:

```
6. Run quick test (mark all 5 as recorded)
```

This will:
1. Mark Placement 1 as 'recorded' → 1/5
2. Mark Placement 2 as 'recorded' → 2/5
3. Mark Placement 3 as 'recorded' → 3/5
4. Mark Placement 4 as 'recorded' → 4/5
5. Mark Placement 5 as 'recorded' → 5/5 **AUTO-COMPLETION TRIGGERED**

**Expected Auto-Completion Behavior at 5/5:**

```
🎯 Status is 'recorded' - triggering performance package increment...
   ✓ Performance package increment completed

CURRENT PERFORMANCE PACKAGE STATUS
==================================================
Plan Type:      free           ← DOWNGRADED
Payment Model:  subscription   ← CHANGED
Package Active: False          ← DEACTIVATED

Package Details:
  Status:              completed
  Placements Delivered: 5
  Placements Guaranteed: 5
  Refund Eligibility:  none

Progress: 5/5 (100.0%)
Progress Bar: [====================]
```

**Verify auto-completion:**

```bash
venv/Scripts/python.exe verify_performance_package.py
```

**Check AUTO-COMPLETION VERIFICATION section:**
```
🎯 GUARANTEE MET (5/5 or more recorded)

✅ PASS: Package status is 'completed'
✅ PASS: Client downgraded to 'free' plan
✅ PASS: Payment model changed to 'subscription'
✅ PASS: Package deactivated (performance_package_active = FALSE)
✅ PASS: Refund eligibility set to 'none' (guarantee met)
```

**Check Slack:** You should see:
```
🎉 Performance Package COMPLETED!
Client: test_performance@example.com
Final: 5/5 recorded placements delivered
Client downgraded to: free plan
```

---

## 🔍 Verification Checklist

### ✅ Database State Checks

Run verification script after each major step:

```bash
venv/Scripts/python.exe verify_performance_package.py
```

**Key fields to verify:**

| Field | Initial | After Payment | After 1st Recorded | After 5th Recorded |
|-------|---------|---------------|-------------------|-------------------|
| `plan_type` | `free` | `paid_premium` | `paid_premium` | `free` |
| `payment_model` | `subscription` | `performance_package` | `performance_package` | `subscription` |
| `performance_package_active` | `FALSE` | `TRUE` | `TRUE` | `FALSE` |
| `package_details.status` | `NULL` | `active` | `active` | `completed` |
| `package_details.placements_delivered` | `NULL` | `0` | `1` | `5` |
| `package_details.counted_placement_ids` | `NULL` | `[]` | `[101]` | `[101,102,103,104,105]` |
| `package_details.refund_eligibility` | `NULL` | `full` | `partial` | `none` |

---

## 📊 Manual SQL Queries for Deep Verification

### Check Client Profile:
```sql
SELECT
    p.email,
    cp.plan_type,
    cp.payment_model,
    cp.performance_package_active,
    cp.package_details
FROM client_profiles cp
JOIN people p ON cp.person_id = p.person_id
WHERE p.email = 'test_performance@example.com';
```

### Check Package Progress:
```sql
SELECT
    package_details->>'status' as status,
    package_details->>'placements_delivered' as delivered,
    package_details->>'placements_guaranteed' as guaranteed,
    package_details->'counted_placement_ids' as counted_ids
FROM client_profiles cp
JOIN people p ON cp.person_id = p.person_id
WHERE p.email = 'test_performance@example.com';
```

### Check All Placements:
```sql
SELECT
    p.placement_id,
    p.current_status,
    m.title,
    p.status_ts
FROM placements p
JOIN campaigns c ON p.campaign_id = c.campaign_id
JOIN people pe ON c.person_id = pe.person_id
LEFT JOIN media m ON p.media_id = m.media_id
WHERE pe.email = 'test_performance@example.com'
ORDER BY p.placement_id;
```

---

## 🧪 Edge Cases to Test

### 1. **Race Condition Test**
Manually update two placements to 'recorded' in rapid succession in separate database sessions to test atomic increment.

**Expected:** Both should be counted exactly once, no duplicates.

### 2. **Status Rollback Test**
Change a 'recorded' placement back to 'pending'.

**Expected:** Counter should NOT decrement (as per simplified design).

### 3. **Payment Idempotency Test**
Send the same Stripe charge_id twice via webhook.

**Expected:** Second webhook should return existing package, not create duplicate.

### 4. **Email Mismatch Test**
Pay via Stripe with different email than test account.

**Expected:** Webhook logs warning, no package created for test account.

### 5. **Partial Completion Test**
Only mark 3/5 placements as 'recorded', then check refund eligibility.

**Expected:**
- `refund_eligibility = 'partial'`
- `refund_amount_cents = 40000` (40% of $1000)

---

## 🔔 Slack Notification Verification

You should see these Slack messages during testing:

### 1. Package Created:
```
🎯 Performance Package Created!
Client: test_performance@example.com
Amount: $1000.00
Guarantee: 5 recorded placements in 6 months
```

### 2. Progress Updates (after each recorded placement):
```
📊 Performance Package Progress: test_performance@example.com
Placements: 1/5 recorded
Latest: Recorded placement #1
```

### 3. Completion:
```
🎉 Performance Package COMPLETED!
Client: test_performance@example.com
Final: 5/5 recorded placements delivered
Client downgraded to: free plan
```

---

## 🐛 Troubleshooting

### Package Not Created After Stripe Payment

**Check:**
1. Stripe webhook is configured and active
2. Email in Stripe exactly matches test account email
3. Webhook endpoint `/api/webhooks/stripe` is accessible
4. Check server logs for errors during webhook processing
5. Verify Stripe metadata includes `package_type='performance'` or description contains "performance package"

**Manual Fix:**
Use admin dashboard to manually create package:
```
/admin → Performance Packages → + Create Package
```

### Counter Not Incrementing

**Check:**
1. Placement status is exactly 'recorded' (case-sensitive)
2. Client has active performance package (`performance_package_active = TRUE`)
3. Check server logs for errors in `check_and_increment_package_placement()`
4. Verify placement belongs to campaign owned by test user

**Manual SQL Fix:**
```sql
UPDATE client_profiles
SET package_details = jsonb_set(
    package_details,
    '{placements_delivered}',
    to_jsonb(1)
)
WHERE person_id = <test_person_id>;
```

### Auto-Completion Not Triggering

**Check:**
1. `placements_delivered` reached `placements_guaranteed`
2. Check server logs for errors in `complete_performance_package()`
3. Verify client profile updated correctly

**Manual SQL Fix:**
```sql
UPDATE client_profiles
SET
    plan_type = 'free',
    payment_model = 'subscription',
    performance_package_active = FALSE,
    package_details = jsonb_set(
        package_details,
        '{status}',
        '"completed"'
    )
WHERE person_id = <test_person_id>;
```

---

## 🧹 Cleanup After Testing

### Reset Test Account:
```sql
-- Reset client profile to free
UPDATE client_profiles
SET
    plan_type = 'free',
    payment_model = 'subscription',
    performance_package_active = FALSE,
    package_details = NULL,
    weekly_match_allowance = 50
WHERE person_id = (SELECT person_id FROM people WHERE email = 'test_performance@example.com');

-- Delete test placements
DELETE FROM placements
WHERE campaign_id = (
    SELECT campaign_id FROM campaigns WHERE person_id = (
        SELECT person_id FROM people WHERE email = 'test_performance@example.com'
    )
);
```

### Or delete test account entirely:
```sql
-- Delete campaign (will cascade delete placements)
DELETE FROM campaigns
WHERE person_id = (SELECT person_id FROM people WHERE email = 'test_performance@example.com');

-- Delete client profile
DELETE FROM client_profiles
WHERE person_id = (SELECT person_id FROM people WHERE email = 'test_performance@example.com');

-- Delete person
DELETE FROM people WHERE email = 'test_performance@example.com';
```

---

## 📝 Testing Scripts Summary

| Script | Purpose | Usage |
|--------|---------|-------|
| `test_performance_setup.py` | Create test account, campaign, media | Run once to set up |
| `test_placement_workflow.py` | Interactive placement management | Main testing interface |
| `verify_performance_package.py` | Comprehensive verification queries | Run after each step |

---

## ✅ Success Criteria

Your performance package system is working correctly if:

1. ✅ Test account created successfully
2. ✅ Stripe payment creates package with `payment_model='performance_package'`
3. ✅ Client upgraded to `paid_premium` after payment
4. ✅ Only 'recorded' status increments counter
5. ✅ No double-counting (idempotency works)
6. ✅ Counter increments atomically (no race conditions)
7. ✅ Progress tracked in `counted_placement_ids` array
8. ✅ Refund eligibility calculated correctly
9. ✅ Auto-completion triggers at 5/5
10. ✅ Client downgraded to `free` plan after completion
11. ✅ `payment_model` changed back to `subscription`
12. ✅ `performance_package_active` set to `FALSE`
13. ✅ Package status changed to `completed`
14. ✅ Slack notifications sent at each milestone

---

## 🎓 Next Steps After Testing

Once testing is complete and all checks pass:

1. **Production Deployment:**
   - Verify Stripe webhook configured in production
   - Test with Stripe live mode (small test payment)
   - Monitor Slack notifications in production channel

2. **Client Onboarding:**
   - Send payment link to real clients
   - Ensure email matching works correctly
   - Monitor first few packages closely

3. **Monitoring:**
   - Daily scheduler runs at 9 AM UTC
   - Check Slack for at-risk/urgent/expired alerts
   - Review admin dashboard regularly

4. **Documentation:**
   - Share testing results with team
   - Document any edge cases discovered
   - Update runbooks for support team

---

**Happy Testing! 🚀**
