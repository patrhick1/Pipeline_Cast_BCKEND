# Stripe Performance Package Setup Guide

Complete configuration guide for setting up Stripe payment links and webhooks for the performance-based pricing system.

---

## 🎯 Quick Answer

### **Required Webhook Event:**
```
checkout.session.completed
```

### **Required Price Description:**
When creating your Price in Stripe Dashboard, add a description that contains:
```
performance
```

**Example Price Descriptions:**
- `"performance"` ✅
- `"Performance-based package"` ✅
- `"5 placements performance guarantee"` ✅

**Note:** The price description is **backend-only** and invisible to customers!

---

## 📋 Detailed Setup Instructions

### **Step 1: Configure Stripe Webhook**

#### 1.1 Create/Update Webhook Endpoint

Go to: **Stripe Dashboard → Developers → Webhooks**

**Endpoint URL:**
```
https://your-domain.com/api/webhooks/stripe
```

For local testing:
```
http://localhost:8000/api/webhooks/stripe
```

#### 1.2 Select Events to Listen To

Enable this webhook event:
- ✅ **`checkout.session.completed`** ← REQUIRED for performance packages

Optional (for other payment types):
- `charge.succeeded` (for regular one-time payments)
- `customer.subscription.created`
- `customer.subscription.updated`
- `customer.subscription.deleted`
- `invoice.paid`
- `invoice.payment_failed`

#### 1.3 Save Webhook Secret

After creating the webhook, Stripe will show you a webhook signing secret like:
```
whsec_xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

Add this to your `.env` file:
```env
STRIPE_WEBHOOK_SECRET=whsec_xxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

---

### **Step 2: Create Performance Package Payment Link**

Go to: **Stripe Dashboard → Products → Payment Links → Create Payment Link**

#### 2.1 Product Details

**Product Name:**
```
Performance Package - 5 Guaranteed Placements
```

**Description:**
```
Performance-based package: 5 guaranteed podcast placements in 6 months. If we don't deliver, you get a full refund.
```

**Price:**
```
$1,000.00 USD (one-time)
```

#### 2.2 Payment Link Settings

**Collection Method:**
- ✅ One-time payment (not subscription)

**Collect Customer Email:**
- ✅ **REQUIRED** - Email is used to match the customer to their account

**Success URL (optional):**
```
https://your-frontend.com/payment-success
```

**Cancel URL (optional):**
```
https://your-frontend.com/pricing
```

#### 2.3 **CRITICAL: Add Price Description** ⚠️

**IMPORTANT:** Dashboard-created Payment Links cannot have backend metadata. Instead, we use the **Price Description**.

**How to Add Price Description:**

1. In Stripe Dashboard → **Products** → Find or create your product
2. Click on the **Price** (not the product itself)
3. In the price settings, find **"Description"** field
4. Enter: `performance` (or any text containing "performance")

**Example Price Descriptions:**
```
performance
Performance-based package
5 placements performance guarantee
```

**Why This Works:**
- Price description is backend-only (customers never see it)
- The webhook handler retrieves line_items with expanded prices
- Checks if price.description contains "performance"
- If found, creates the performance package automatically

**Optional Metadata (for customization):**

While you can't add metadata to Payment Links via Dashboard, if you need custom values for `placements_guaranteed` or `deadline_months`, you would need to:
- Create Checkout Sessions programmatically via API, OR
- Accept the defaults (5 placements, 6 months)

#### 2.4 Save Payment Link

Copy the payment link URL, it will look like:
```
https://buy.stripe.com/test_xxxxxxxxxxxxx
```

---

## 🔍 How Detection Works

The `checkout.session.completed` webhook handler detects performance packages by:

### **Step 1: Retrieve Session with Expanded Line Items**
```python
expanded_session = stripe.checkout.Session.retrieve(
    session_id,
    expand=['line_items', 'line_items.data.price']
)
```

### **Step 2: Check Each Line Item's Price Description**
```python
for item in line_items:
    price = item.get('price', {})
    price_description = price.get('description', '')

    if price_description and 'performance' in price_description.lower():
        # Create performance package
        is_performance_package = True
```

### **Step 3: Validate and Create Package**
```python
if is_performance_package and mode == 'payment':  # Only one-time payments
    # Extract customer email from session.customer_details
    # Match to account via people.email
    # Create performance package
```

**Key Advantages:**
- ✅ Works with Dashboard-created Payment Links
- ✅ Price description is invisible to customers
- ✅ No custom fields or visible metadata needed
- ✅ Reliable detection via backend-only field

---

## 🧪 Testing with Stripe Test Mode

### Test Card Numbers

Use Stripe's test cards for different scenarios:

**Successful Payment:**
```
Card Number: 4242 4242 4242 4242
Expiry:      Any future date (e.g., 12/25)
CVC:         Any 3 digits (e.g., 123)
ZIP:         Any 5 digits (e.g., 12345)
```

**Payment Requires Authentication (3D Secure):**
```
Card Number: 4000 0027 6000 3184
```

**Declined Card:**
```
Card Number: 4000 0000 0000 0002
```

### Test Email

**CRITICAL:** The email you enter in Stripe checkout **MUST MATCH** an existing account email:

For our test account:
```
Email: test_performance@example.com
```

---

## ✅ Verification Checklist

After completing Stripe setup, verify:

### Webhook Configuration:
- [ ] Endpoint URL is correct and accessible
- [ ] `charge.succeeded` event is enabled
- [ ] Webhook secret is saved in `.env`
- [ ] Webhook is in "test mode" for testing

### Payment Link Configuration:
- [ ] Product is one-time payment (not subscription)
- [ ] Price is set correctly ($1000.00)
- [ ] Email collection is enabled
- [ ] Metadata includes `package_type = performance`
- [ ] Metadata includes `placements_guaranteed = 5` (optional)
- [ ] Metadata includes `deadline_months = 6` (optional)

### Backend Configuration:
- [ ] `.env` has `STRIPE_WEBHOOK_SECRET`
- [ ] Webhook endpoint `/api/webhooks/stripe` is registered
- [ ] Server is running and accessible
- [ ] Slack notifications are configured (optional)

---

## 🚀 Test the Full Flow

### 1. Make Test Payment

1. Open the payment link in test mode
2. Enter test account email: `test_performance@example.com`
3. Use test card: `4242 4242 4242 4242`
4. Complete payment

### 2. Check Webhook Received

In your server logs, you should see:
```
One-time payment charge succeeded: ch_xxxxx
Detected performance package payment: ch_xxxxx
Successfully created performance package for test_performance@example.com
```

### 3. Check Slack Notification

You should receive a Slack message:
```
🎯 Performance Package Created!

**Client:** test_performance@example.com
**Amount:** $1000.00
**Guarantee:** 5 recorded placements in 6 months
**Status:** Activated - Client upgraded to paid_premium
```

### 4. Verify in Database

Run verification script:
```bash
venv/Scripts/python.exe verify_performance_package.py
```

Expected output:
```
Plan Type:                paid_premium
Payment Model:            performance_package
Package Active:           True
Placements Delivered:     0
Placements Guaranteed:    5
Amount Paid:              $1000.00
Stripe Charge ID:         ch_xxxxxxxxxxxxx
```

---

## 🐛 Troubleshooting

### Package Not Created After Payment

**Check 1: Webhook Received?**
Look in server logs for:
```
Received Stripe webhook: charge.succeeded
```

If not received:
- Verify webhook endpoint URL is correct
- Check if server is accessible from internet (use ngrok for local testing)
- Verify webhook secret matches `.env`

**Check 2: Performance Package Detected?**
Look in server logs for:
```
Detected performance package payment: ch_xxxxx
```

If not detected:
- Verify metadata has `package_type = performance`
- Or verify description contains "performance package"

**Check 3: Email Match?**
Look in server logs for:
```
No account found for performance package payment: email@example.com
```

If email not found:
- Create account with matching email first
- Or check for typos in email

### Webhook Signature Verification Failed

Error:
```
Stripe webhook signature verification failed
```

Solution:
- Verify `STRIPE_WEBHOOK_SECRET` in `.env` matches Stripe dashboard
- Don't use the test webhook secret in production

### Duplicate Packages Created

If the same charge creates multiple packages:
- Check idempotency logic (should prevent this)
- Look for `stripe_charge_id` in existing package_details
- Webhook may be configured in multiple places

---

## 📊 Webhook Event Data Structure

For reference, here's what `charge.succeeded` sends:

```json
{
  "id": "evt_xxxxx",
  "type": "charge.succeeded",
  "data": {
    "object": {
      "id": "ch_xxxxx",
      "amount": 100000,
      "currency": "usd",
      "customer": "cus_xxxxx",
      "description": "Performance Package - 5 Guaranteed Placements",
      "metadata": {
        "package_type": "performance",
        "placements_guaranteed": "5",
        "deadline_months": "6"
      },
      "payment_intent": "pi_xxxxx",
      "receipt_email": "test_performance@example.com"
    }
  }
}
```

The handler extracts:
- `amount` → `package_details.amount_paid`
- `currency` → `package_details.currency`
- `metadata` → Package configuration
- `receipt_email` → Match to `people.email`
- `id` → `package_details.stripe_charge_id`
- `payment_intent` → `package_details.stripe_payment_intent_id`

---

## 🔐 Security Notes

1. **Always verify webhook signatures** - Already implemented in `billing.py`
2. **Use HTTPS in production** - Never use HTTP for webhook endpoints
3. **Store webhook secret securely** - In `.env`, not in code
4. **Log webhook failures** - Already implemented with Slack alerts
5. **Idempotency protection** - Already implemented via `stripe_charge_id` check

---

## 📝 Summary

### Minimal Required Setup:

**Stripe Webhook:**
```
Event: charge.succeeded
Endpoint: https://your-domain.com/api/webhooks/stripe
Secret: Add to .env
```

**Payment Link Metadata:**
```
package_type = performance
```

**Customer Email:**
```
Must match existing account email exactly
```

That's it! The system handles the rest automatically.

---

**For Testing:**
1. Use test mode payment link
2. Email: `test_performance@example.com`
3. Card: `4242 4242 4242 4242`
4. Verify with: `venv/Scripts/python.exe verify_performance_package.py`

---

**Questions?**
- Check server logs for detailed error messages
- Check Slack for alerts and notifications
- Review `podcast_outreach/api/routers/billing.py` lines 621-689 for detection logic
