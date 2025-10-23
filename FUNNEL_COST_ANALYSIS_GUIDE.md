# Funnel Cost Analysis Guide

**Date:** 2025-10-23
**Purpose:** Understanding TRUE AI costs accounting for the entire campaign funnel

---

## 🎯 The Problem

When calculating AI costs, you need to account for TWO perspectives:

### 1. **Per-Media Cost** (Individual Journey)
"How much did we spend on ONE specific podcast that made it through?"

### 2. **Funnel-Adjusted Cost** (Campaign Reality)
"What's the TRUE cost per result, including all the drop-offs?"

---

## 📊 The Funnel

Every campaign follows this funnel:

```
Discovery: 500 podcasts found
    ↓ (60% drop)
Vetting: 200 podcasts qualify
    ↓ (40% drop)
Pitching: 120 pitches sent
    ↓ (67% drop)
Responses: 40 respond positively
    ↓ (50% conversion)
Placements: 20 bookings confirmed
```

**The Key Insight:** Even though 380 podcasts dropped out after discovery, **their discovery costs are still part of your campaign spend!**

---

## 💡 Two Types of Cost Calculations

### **Type 1: Per-Media End-to-End Cost** ⭐

**Question:** "How much did we spend processing ONE podcast through the entire journey?"

**Formula:**
```
avg_cost_per_media_end_to_end = Sum of costs for each media_id / Count of media with costs
```

**Example:**
- Podcast A: Discovery ($0.02) + Vetting ($0.05) + Pitch ($0.01) = $0.08
- Podcast B: Discovery ($0.02) + Vetting ($0.05) + Pitch ($0.01) = $0.08
- Average: **$0.08 per completed podcast**

**Use Cases:**
- Optimizing per-podcast processing
- Understanding individual workflow efficiency
- Comparing different AI models

---

### **Type 2: Funnel-Adjusted Costs** ⭐⭐ **MOST IMPORTANT**

**Question:** "What's the TRUE cost per placement, accounting for all the wasted spend on podcasts that didn't convert?"

**Formula:**
```
avg_cost_per_placement = TOTAL campaign AI cost / Placements confirmed
avg_cost_per_response = TOTAL campaign AI cost / Responses received
```

**Example Campaign:**
- Total AI Cost: $100
- Discovered: 500 podcasts
- Pitched: 120
- Responses: 40
- Placements: 20

**Funnel-Adjusted Costs:**
```json
{
  "avg_cost_per_response": 2.50,      // $100 / 40
  "avg_cost_per_placement": 5.00       // $100 / 20
}
```

**Use Cases:**
- **ROI calculations** (TRUE cost per outcome)
- **Pricing decisions** (what to charge clients)
- **Budget forecasting** (realistic cost per result)
- **Profitability analysis**

---

## 🔍 Why They're Different

### Scenario:
- 100 podcasts discovered (cost: $50 discovery + vetting)
- 50 podcasts pitched (cost: $10 pitching)
- 10 responses received
- 5 placements confirmed
- **Total: $60**

### Per-Media Cost:
```
$60 / 50 pitched = $1.20 per completed media
```
**Meaning:** On average, each podcast that made it through the full workflow cost $1.20

### Funnel-Adjusted Cost per Placement:
```
$60 / 5 placements = $12.00 per placement
```
**Meaning:** When you account for ALL the podcasts (including the 50 that were discovered but not pitched, and the 45 that were pitched but didn't convert), the TRUE cost per placement is $12.00

---

## 📈 Comparison Table

| Metric | Formula | What It Includes | Best For |
|--------|---------|-----------------|----------|
| **Per-Media E2E** | Total cost / Podcasts with AI activity | Individual podcast processing | Workflow optimization |
| **Per-Pitch E2E** | Total cost / Pitches sent | Discovery + Vetting + Pitching | Understanding pitch cost |
| **Per Response (Funnel)** | Total cost / Responses | All costs + all drop-offs | ROI calculations |
| **Per Placement (Funnel)** | Total cost / Placements | All costs + all drop-offs | **Pricing & profitability** |

---

## 💰 Real Example from Test Campaign

### Campaign: `dbe2f2a9-bed7-4175-ad72-34f608bf7b4b`

**Metrics:**
- Total AI Cost: $5.52
- Podcasts Processed: 106
- Pitches Sent: 532
- Responses: 0
- Placements: 0

**Calculated Costs:**

| Type | Value | Explanation |
|------|-------|-------------|
| Per-Media E2E | $0.052 | Average cost per podcast processed |
| Per-Pitch (gen only) | $0.010 | Just the pitch creation |
| Per-Pitch E2E | $0.010 | Total / pitches sent |
| Per Response | $0.00 | No responses yet |
| Per Placement | $0.00 | No placements yet |

**Why are costs so low?**
- No discovery costs (manual selection)
- No vetting costs (manual qualification)
- Only pitch generation costs tracked
- High volume (532 pitches) spreads cost

---

## 🎯 Use Cases

### 1. **ROI Calculation** (Use Funnel-Adjusted)
```python
cost_per_placement = 5.00  # Funnel-adjusted
placement_value = 500.00   # Value of one placement
success_rate = 0.05        # 5% conversion

expected_value = placement_value * success_rate  # $25
roi = expected_value / cost_per_placement        # 5x return
```

### 2. **Client Pricing** (Use Funnel-Adjusted)
```python
cost_per_placement = 5.00  # TRUE cost
margin = 3.0               # 3x markup
client_price = cost_per_placement * margin  # $15 per placement
```

### 3. **Workflow Optimization** (Use Per-Media)
```python
current_cost_per_media = 0.08
target_cost_per_media = 0.05

# Optimize workflows to reduce per-media cost
# Focus on: discovery, vetting, pitch generation efficiency
```

### 4. **Budget Forecasting** (Use Funnel-Adjusted)
```python
target_placements = 100
cost_per_placement = 5.00
budget_needed = target_placements * cost_per_placement  # $500
```

---

## 📊 API Response Structure

```json
{
  "campaign_id": "...",
  "total_ai_cost": 100.00,

  "metrics": {
    // Per-Media Cost
    "avg_cost_per_media_end_to_end": 0.08,

    // Funnel Metrics
    "funnel_metrics": {
      "podcasts_discovered": 500,
      "podcasts_with_ai_activity": 500,
      "pitches_sent": 120,
      "responses_received": 40,
      "placements_confirmed": 20
    },

    // Funnel-Adjusted Costs (TRUE ECONOMICS)
    "funnel_adjusted_costs": {
      "avg_cost_per_response": 2.50,
      "avg_cost_per_placement": 5.00
    }
  }
}
```

---

## 🔑 Key Takeaways

### ✅ **Use Per-Media Cost For:**
- Optimizing AI workflows
- Comparing processing efficiency
- Understanding individual podcast costs

### ✅ **Use Funnel-Adjusted Costs For:**
- **ROI calculations** ⭐
- **Pricing decisions** ⭐
- **Budget forecasting** ⭐
- **Profitability analysis** ⭐
- **Client billing**

---

## 🎓 Example Scenarios

### Scenario 1: High Drop-Off After Discovery

**Campaign:**
- Discovered: 1000 podcasts ($50 cost)
- Pitched: 100 podcasts ($50 cost)
- Placements: 10

**Per-Media Cost:** $100 / 100 = $1.00
**Funnel Cost:** $100 / 10 = $10.00

**Insight:** 90% drop-off after discovery inflates TRUE cost per placement

---

### Scenario 2: High Quality Discovery

**Campaign:**
- Discovered: 200 podcasts ($50 cost)
- Pitched: 180 podcasts ($50 cost)
- Placements: 20

**Per-Media Cost:** $100 / 180 = $0.56
**Funnel Cost:** $100 / 20 = $5.00

**Insight:** Better discovery (90% pitch rate) reduces funnel-adjusted cost

---

## 🚨 Common Mistakes

### ❌ **Mistake 1:** Using pitch generation cost as "cost per pitch"
**Wrong:** "Our pitch cost is $0.01"
**Right:** "Our funnel-adjusted cost per placement is $5.00"

### ❌ **Mistake 2:** Ignoring drop-offs in pricing
**Wrong:** Charging $2 per pitch ($0.01 x 2 markup)
**Right:** Charging $15 per placement ($5.00 x 3 markup)

### ❌ **Mistake 3:** Not accounting for discovery waste
**Wrong:** Only counting costs for podcasts that got pitched
**Right:** Counting ALL campaign costs including failed discoveries

---

## 📞 Summary

**Two perspectives, both important:**

1. **Per-Media Cost** = How much does ONE podcast cost to process?
2. **Funnel-Adjusted Cost** = What's the TRUE cost per result?

**For business decisions, ALWAYS use funnel-adjusted costs.** They account for the reality that not every podcast discovered will convert to a placement.

**Formula to remember:**
```
TRUE Cost per Placement = Total Campaign Cost / Placements Confirmed
```

This is your most important metric for profitability!
