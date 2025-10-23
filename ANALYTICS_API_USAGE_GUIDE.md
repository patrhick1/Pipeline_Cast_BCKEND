# Analytics API Usage Guide

Complete guide for using the improved analytics endpoints with request/response examples.

---

## Table of Contents
1. [Overview](#overview)
2. [Authentication](#authentication)
3. [Endpoint 1: Analytics Summary](#endpoint-1-analytics-summary)
4. [Endpoint 2: Filtered Analytics Summary](#endpoint-2-filtered-analytics-summary)
5. [Endpoint 3: Campaign Metrics](#endpoint-3-campaign-metrics)
6. [Error Handling](#error-handling)
7. [Use Cases & Examples](#use-cases--examples)

---

## Overview

### Available Endpoints

| Endpoint | Method | Purpose | Filters |
|----------|--------|---------|---------|
| `/analytics/summary` | GET | Overall analytics snapshot | None (auto-filters by user) |
| `/analytics/summary/filtered` | GET | Filtered analytics | campaign_id, days |
| `/api/campaigns/{campaign_id}/metrics` | GET | Detailed campaign metrics | days, start_date, end_date |

### Key Metrics Explained

**Outreach Metrics:**
- `unique_outreach`: Number of distinct podcasts contacted (1 podcast = 1 count)
- `outreach_with_followups`: How many of those received follow-up emails

**Placement Funnel:**
- `interested_responses`: Podcasts showing positive interest (interested → paid statuses)
- `confirmed_bookings`: Bookings with scheduled recording date (scheduled → paid)
- `completed_placements`: Recordings that have been done (recorded → paid)
- `live_episodes`: Published podcast episodes (published, paid)

---

## Authentication

All endpoints require authentication via Bearer token.

### Headers Required:
```http
Authorization: Bearer YOUR_JWT_TOKEN_HERE
Content-Type: application/json
```

### Role-Based Access:
- **Client users**: See only their own campaigns (auto-filtered by person_id)
- **Admin/Staff users**: Can view all campaigns

---

## Endpoint 1: Analytics Summary

### Basic Information

**URL:** `/analytics/summary`
**Method:** `GET`
**Description:** Get overall analytics summary for the authenticated user

### Request

#### No Query Parameters Required
The endpoint automatically filters data based on the authenticated user's role and person_id.

#### Example Request (cURL):
```bash
curl -X GET "http://localhost:8000/analytics/summary" \
  -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
```

#### Example Request (JavaScript/Axios):
```javascript
const response = await axios.get('/analytics/summary', {
  headers: {
    'Authorization': `Bearer ${authToken}`
  }
});
```

#### Example Request (Python):
```python
import requests

headers = {
    'Authorization': f'Bearer {auth_token}'
}
response = requests.get('http://localhost:8000/analytics/summary', headers=headers)
data = response.json()
```

### Response

#### Success Response (200 OK):
```json
{
  "active_campaigns": 3,
  "unique_outreach": 160,
  "outreach_with_followups": 73,
  "interested_responses": 12,
  "confirmed_bookings": 4,
  "completed_placements": 2,
  "live_episodes": 2,
  "upcoming_recordings": 1,
  "pending_reviews": 5
}
```

#### Response Fields:

| Field | Type | Description |
|-------|------|-------------|
| `active_campaigns` | integer | Number of active campaigns (no end_date or end_date >= today) |
| `unique_outreach` | integer | Distinct podcasts contacted (only sent pitches) |
| `outreach_with_followups` | integer | Podcasts that received follow-up emails |
| `interested_responses` | integer | Placements with positive interest (any stage) |
| `confirmed_bookings` | integer | Placements with scheduled recordings |
| `completed_placements` | integer | Recorded episodes (not yet published) |
| `live_episodes` | integer | Published podcast episodes |
| `upcoming_recordings` | integer | Future scheduled recordings |
| `pending_reviews` | integer | Review tasks awaiting approval |

#### Error Response (403 Forbidden):
```json
{
  "detail": "Client user not properly identified."
}
```

#### Error Response (500 Internal Server Error):
```json
{
  "detail": "Could not fetch analytics summary."
}
```

---

## Endpoint 2: Filtered Analytics Summary

### Basic Information

**URL:** `/analytics/summary/filtered`
**Method:** `GET`
**Description:** Get analytics summary with optional campaign and time-based filtering

### Request

#### Query Parameters:

| Parameter | Type | Required | Description | Example |
|-----------|------|----------|-------------|---------|
| `campaign_id` | UUID | No | Filter to specific campaign | `dbe2f2a9-bed7-4175-ad72-34f608bf7b4b` |
| `days` | integer | No | Number of days to look back (1-365) | `7`, `30`, `90` |

**Note:** Parameters can be used independently or together.

#### Example Requests:

**1. Filter by Campaign ID:**
```bash
curl -X GET "http://localhost:8000/analytics/summary/filtered?campaign_id=dbe2f2a9-bed7-4175-ad72-34f608bf7b4b" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

**2. Filter by Last 7 Days:**
```bash
curl -X GET "http://localhost:8000/analytics/summary/filtered?days=7" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

**3. Filter by Both Campaign and Time:**
```bash
curl -X GET "http://localhost:8000/analytics/summary/filtered?campaign_id=dbe2f2a9-bed7-4175-ad72-34f608bf7b4b&days=30" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

#### JavaScript/Axios Examples:

**Filter by Campaign:**
```javascript
const campaignId = 'dbe2f2a9-bed7-4175-ad72-34f608bf7b4b';
const response = await axios.get('/analytics/summary/filtered', {
  params: { campaign_id: campaignId },
  headers: { 'Authorization': `Bearer ${authToken}` }
});
```

**Filter by Last 30 Days:**
```javascript
const response = await axios.get('/analytics/summary/filtered', {
  params: { days: 30 },
  headers: { 'Authorization': `Bearer ${authToken}` }
});
```

**Filter by Both:**
```javascript
const response = await axios.get('/analytics/summary/filtered', {
  params: {
    campaign_id: 'dbe2f2a9-bed7-4175-ad72-34f608bf7b4b',
    days: 30
  },
  headers: { 'Authorization': `Bearer ${authToken}` }
});
```

#### Python Examples:

**Filter by Campaign:**
```python
import requests

params = {
    'campaign_id': 'dbe2f2a9-bed7-4175-ad72-34f608bf7b4b'
}
headers = {
    'Authorization': f'Bearer {auth_token}'
}
response = requests.get(
    'http://localhost:8000/analytics/summary/filtered',
    params=params,
    headers=headers
)
data = response.json()
```

**Filter by Days:**
```python
params = {'days': 7}
response = requests.get(
    'http://localhost:8000/analytics/summary/filtered',
    params=params,
    headers=headers
)
```

### Response

#### Success Response (200 OK):
Same structure as `/analytics/summary`:
```json
{
  "active_campaigns": 1,
  "unique_outreach": 83,
  "outreach_with_followups": 35,
  "interested_responses": 12,
  "confirmed_bookings": 4,
  "completed_placements": 2,
  "live_episodes": 2,
  "upcoming_recordings": 1,
  "pending_reviews": 2
}
```

**Note:** All metrics are filtered according to the provided parameters.

#### Time-Based Filtering Behavior:

| Metric | Time Filter Applied To |
|--------|----------------------|
| `active_campaigns` | No time filter (always shows active) |
| `unique_outreach` | Pitches sent in last N days |
| `outreach_with_followups` | Outreach initiated in last N days |
| `interested_responses` | Placements created in last N days |
| `confirmed_bookings` | Placements created in last N days |
| `completed_placements` | Placements created in last N days |
| `live_episodes` | Placements created in last N days |
| `upcoming_recordings` | Recordings scheduled within next N days |
| `pending_reviews` | Review tasks created in last N days |

#### Error Responses:

**403 Forbidden (Client accessing another user's campaign):**
```json
{
  "detail": "You don't have access to this campaign."
}
```

**422 Unprocessable Entity (Invalid days parameter):**
```json
{
  "detail": [
    {
      "loc": ["query", "days"],
      "msg": "ensure this value is greater than or equal to 1",
      "type": "value_error.number.not_ge"
    }
  ]
}
```

---

## Endpoint 3: Campaign Metrics

### Basic Information

**URL:** `/api/campaigns/{campaign_id}/metrics`
**Method:** `GET`
**Description:** Get detailed metrics for a specific campaign with breakdowns

### Request

#### Path Parameters:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `campaign_id` | UUID | Yes | Campaign identifier |

#### Query Parameters:

| Parameter | Type | Required | Description | Default |
|-----------|------|----------|-------------|---------|
| `days` | integer | No | Number of days to look back (1-365) | 30 days |
| `start_date` | datetime | No | Start of date range (ISO 8601) | 30 days ago |
| `end_date` | datetime | No | End of date range (ISO 8601) | Now |

**Note:** If `days` is provided, it takes precedence over `start_date`/`end_date`.

#### Example Requests:

**1. Default (Last 30 Days):**
```bash
curl -X GET "http://localhost:8000/api/campaigns/dbe2f2a9-bed7-4175-ad72-34f608bf7b4b/metrics" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

**2. Last 7 Days:**
```bash
curl -X GET "http://localhost:8000/api/campaigns/dbe2f2a9-bed7-4175-ad72-34f608bf7b4b/metrics?days=7" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

**3. Custom Date Range:**
```bash
curl -X GET "http://localhost:8000/api/campaigns/dbe2f2a9-bed7-4175-ad72-34f608bf7b4b/metrics?start_date=2025-01-01T00:00:00&end_date=2025-01-31T23:59:59" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

#### JavaScript/Axios Examples:

**Last 30 Days:**
```javascript
const campaignId = 'dbe2f2a9-bed7-4175-ad72-34f608bf7b4b';
const response = await axios.get(`/api/campaigns/${campaignId}/metrics`, {
  params: { days: 30 },
  headers: { 'Authorization': `Bearer ${authToken}` }
});
```

**Custom Date Range:**
```javascript
const response = await axios.get(`/api/campaigns/${campaignId}/metrics`, {
  params: {
    start_date: '2025-01-01T00:00:00',
    end_date: '2025-01-31T23:59:59'
  },
  headers: { 'Authorization': `Bearer ${authToken}` }
});
```

### Response

#### Success Response (200 OK):
```json
{
  "campaign_id": "dbe2f2a9-bed7-4175-ad72-34f608bf7b4b",
  "campaign_name": "Anna's Tech Podcast Tour",
  "date_range": {
    "start": "2025-09-16T00:00:00",
    "end": "2025-10-16T00:00:00"
  },
  "summary": {
    "total_pitches": 100,
    "total_sent": 95,
    "unique_podcasts_contacted": 60,
    "unique_podcasts_sent": 58,
    "total_clicked": 20,
    "total_replied": 15,
    "total_bounced": 2,
    "placements_created": 5
  },
  "rates": {
    "send_rate": 95.0,
    "click_rate": 21.05,
    "reply_rate": 15.79,
    "bounce_rate": 2.11,
    "booking_rate": 5.26,
    "unique_booking_rate": 8.62
  },
  "engagement": {
    "avg_clicks_per_email": 1.35
  },
  "deliverability": {
    "hard_bounces": 1,
    "soft_bounces": 1,
    "total_bounces": 2
  },
  "classifications": [
    {
      "type": "interested",
      "count": 8,
      "avg_confidence": 0.87
    },
    {
      "type": "not_interested",
      "count": 4,
      "avg_confidence": 0.92
    },
    {
      "type": "neutral",
      "count": 3,
      "avg_confidence": 0.65
    }
  ],
  "daily_breakdown": [
    {
      "date": "2025-10-01",
      "sent": 10,
      "clicked": 3,
      "replied": 2
    },
    {
      "date": "2025-10-02",
      "sent": 12,
      "clicked": 4,
      "replied": 1
    }
    // ... more daily entries
  ]
}
```

#### Response Fields Explained:

**Summary Section:**
- `total_pitches`: All pitch records (including follow-ups)
- `total_sent`: All sent pitches
- `unique_podcasts_contacted`: Distinct podcasts (regardless of send status)
- `unique_podcasts_sent`: Distinct podcasts where pitches were actually sent
- `total_clicked`: Pitches with at least one click
- `total_replied`: Pitches with at least one reply
- `total_bounced`: Bounced emails
- `placements_created`: Number of placement records created

**Rates Section (Percentages):**
- `send_rate`: (sent / total_pitches) × 100
- `click_rate`: (clicked / sent) × 100
- `reply_rate`: (replied / sent) × 100
- `bounce_rate`: (bounced / sent) × 100
- `booking_rate`: (placements / sent) × 100
- `unique_booking_rate`: (placements / unique_sent) × 100 ← **NEW**

**Engagement Section:**
- `avg_clicks_per_email`: Average number of clicks per sent email

**Deliverability Section:**
- `hard_bounces`: Permanent delivery failures
- `soft_bounces`: Temporary delivery failures
- `total_bounces`: Sum of hard + soft bounces

**Classifications Section:**
- Reply classification breakdown with AI confidence scores
- Types: interested, not_interested, neutral, etc.

**Daily Breakdown:**
- Day-by-day metrics for charting/visualization
- Shows sent, clicked, and replied counts per day

#### Error Response (404 Not Found):
```json
{
  "detail": "Campaign not found"
}
```

---

## Error Handling

### Common HTTP Status Codes

| Code | Status | Meaning |
|------|--------|---------|
| 200 | OK | Request successful |
| 400 | Bad Request | Invalid parameters |
| 401 | Unauthorized | Missing or invalid auth token |
| 403 | Forbidden | Access denied to resource |
| 404 | Not Found | Campaign/resource not found |
| 422 | Unprocessable Entity | Validation error |
| 500 | Internal Server Error | Server-side error |

### Error Response Format

All errors follow FastAPI's standard format:
```json
{
  "detail": "Error message description"
}
```

Or for validation errors:
```json
{
  "detail": [
    {
      "loc": ["query", "days"],
      "msg": "error description",
      "type": "error_type"
    }
  ]
}
```

---

## Use Cases & Examples

### Use Case 1: Dashboard Overview

**Goal:** Show user's overall campaign performance on main dashboard

**Endpoint:** `/analytics/summary`

**Implementation:**
```javascript
// Fetch and display overall metrics
async function loadDashboard() {
  try {
    const response = await axios.get('/analytics/summary', {
      headers: { 'Authorization': `Bearer ${authToken}` }
    });

    const data = response.data;

    // Display metrics
    document.getElementById('active-campaigns').textContent = data.active_campaigns;
    document.getElementById('unique-outreach').textContent = data.unique_outreach;
    document.getElementById('live-episodes').textContent = data.live_episodes;

    // Calculate and display conversion rate
    const conversionRate = ((data.live_episodes / data.unique_outreach) * 100).toFixed(2);
    document.getElementById('conversion-rate').textContent = `${conversionRate}%`;

  } catch (error) {
    console.error('Failed to load dashboard:', error);
  }
}
```

---

### Use Case 2: Weekly Performance Report

**Goal:** Show performance for the last 7 days

**Endpoint:** `/analytics/summary/filtered?days=7`

**Implementation:**
```javascript
async function loadWeeklyReport() {
  const response = await axios.get('/analytics/summary/filtered', {
    params: { days: 7 },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  const weekly = response.data;

  // Display weekly metrics
  console.log(`Last 7 Days Performance:
    Outreach: ${weekly.unique_outreach}
    Interested: ${weekly.interested_responses}
    Confirmed: ${weekly.confirmed_bookings}
    Live: ${weekly.live_episodes}
  `);

  return weekly;
}
```

---

### Use Case 3: Campaign-Specific Dashboard

**Goal:** Show detailed metrics for a specific campaign

**Endpoint:** `/analytics/summary/filtered?campaign_id={id}`

**Implementation:**
```javascript
async function loadCampaignDashboard(campaignId) {
  // Get summary metrics
  const summary = await axios.get('/analytics/summary/filtered', {
    params: { campaign_id: campaignId },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Get detailed metrics
  const details = await axios.get(`/api/campaigns/${campaignId}/metrics`, {
    params: { days: 30 },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Display funnel
  displayFunnel({
    outreach: summary.data.unique_outreach,
    interested: summary.data.interested_responses,
    confirmed: summary.data.confirmed_bookings,
    completed: summary.data.completed_placements,
    live: summary.data.live_episodes
  });

  // Display conversion rates
  displayRates(details.data.rates);

  // Render daily chart
  renderDailyChart(details.data.daily_breakdown);
}
```

---

### Use Case 4: Placement Funnel Visualization

**Goal:** Create a visual funnel showing drop-off at each stage

**Endpoint:** `/analytics/summary/filtered?campaign_id={id}`

**Implementation:**
```javascript
async function createPlacementFunnel(campaignId) {
  const response = await axios.get('/analytics/summary/filtered', {
    params: { campaign_id: campaignId },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  const data = response.data;

  // Calculate conversion rates between stages
  const funnelData = [
    {
      stage: 'Outreach',
      count: data.unique_outreach,
      percentage: 100
    },
    {
      stage: 'Interested',
      count: data.interested_responses,
      percentage: (data.interested_responses / data.unique_outreach * 100).toFixed(1)
    },
    {
      stage: 'Confirmed',
      count: data.confirmed_bookings,
      percentage: (data.confirmed_bookings / data.unique_outreach * 100).toFixed(1)
    },
    {
      stage: 'Completed',
      count: data.completed_placements,
      percentage: (data.completed_placements / data.unique_outreach * 100).toFixed(1)
    },
    {
      stage: 'Live',
      count: data.live_episodes,
      percentage: (data.live_episodes / data.unique_outreach * 100).toFixed(1)
    }
  ];

  // Render funnel chart (using Chart.js, D3, etc.)
  renderFunnelChart(funnelData);
}
```

---

### Use Case 5: Comparing Time Periods

**Goal:** Compare this month vs last month performance

**Endpoints:** Multiple calls with different `days` parameters

**Implementation:**
```javascript
async function compareMonthlyPerformance(campaignId) {
  // Get current month (last 30 days)
  const currentMonth = await axios.get('/analytics/summary/filtered', {
    params: {
      campaign_id: campaignId,
      days: 30
    },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Get previous month (31-60 days ago)
  // Note: This requires custom date range support
  const previousMonth = await axios.get(`/api/campaigns/${campaignId}/metrics`, {
    params: {
      start_date: getPreviousMonthStart(),
      end_date: getPreviousMonthEnd()
    },
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Calculate changes
  const comparison = {
    outreach: {
      current: currentMonth.data.unique_outreach,
      previous: previousMonth.data.summary.unique_podcasts_sent,
      change: calculatePercentageChange(
        previousMonth.data.summary.unique_podcasts_sent,
        currentMonth.data.unique_outreach
      )
    },
    liveEpisodes: {
      current: currentMonth.data.live_episodes,
      previous: countLiveFromPrevious(previousMonth.data),
      change: calculatePercentageChange(
        countLiveFromPrevious(previousMonth.data),
        currentMonth.data.live_episodes
      )
    }
  };

  return comparison;
}

function calculatePercentageChange(oldVal, newVal) {
  if (oldVal === 0) return newVal > 0 ? 100 : 0;
  return ((newVal - oldVal) / oldVal * 100).toFixed(1);
}
```

---

### Use Case 6: Multi-Campaign Analytics

**Goal:** Get aggregated metrics across all campaigns

**Endpoint:** `/analytics/summary` (no filters)

**Implementation:**
```javascript
async function getAllCampaignsMetrics() {
  // Get overall summary (all campaigns)
  const overall = await axios.get('/analytics/summary', {
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Get list of campaigns
  const campaigns = await axios.get('/api/campaigns', {
    headers: { 'Authorization': `Bearer ${authToken}` }
  });

  // Get individual campaign metrics
  const campaignMetrics = await Promise.all(
    campaigns.data.map(campaign =>
      axios.get('/analytics/summary/filtered', {
        params: { campaign_id: campaign.campaign_id },
        headers: { 'Authorization': `Bearer ${authToken}` }
      })
    )
  );

  // Display comparison table
  displayCampaignComparison({
    overall: overall.data,
    campaigns: campaignMetrics.map((m, i) => ({
      name: campaigns.data[i].name,
      metrics: m.data
    }))
  });
}
```

---

## Quick Reference

### Endpoint Comparison Table

| Feature | `/analytics/summary` | `/analytics/summary/filtered` | `/api/campaigns/{id}/metrics` |
|---------|---------------------|-------------------------------|-------------------------------|
| Requires campaign_id | No | Optional | Yes (in path) |
| Supports time filter | No | Yes (days) | Yes (days or date range) |
| Auto-filters by user | Yes | Yes | No (any campaign) |
| Placement funnel | Yes | Yes | No (only count) |
| Daily breakdown | No | No | Yes |
| Email classifications | No | No | Yes |
| Deliverability details | No | No | Yes |
| Response time | Fast (~200ms) | Fast (~250ms) | Medium (~400ms) |

### Best Practices

1. **Use `/analytics/summary` for:**
   - Main dashboard overview
   - Quick metrics display
   - User homepage

2. **Use `/analytics/summary/filtered` for:**
   - Campaign-specific views
   - Time-period comparisons
   - Filtered reporting

3. **Use `/api/campaigns/{id}/metrics` for:**
   - Detailed campaign analysis
   - Charts and visualizations
   - Exporting detailed reports

4. **Performance Tips:**
   - Cache summary data for 5-10 minutes
   - Use time filters to reduce data processing
   - Fetch detailed metrics only when needed

5. **Error Handling:**
   - Always handle 403 errors (unauthorized access)
   - Implement retry logic for 500 errors
   - Validate UUIDs before making requests

---

## Support & Documentation

**API Base URL (Development):** `http://localhost:8000`
**API Base URL (Production):** `https://your-production-domain.com`

**Related Documentation:**
- Implementation Summary: `ANALYTICS_IMPROVEMENTS_SUMMARY.md`
- Test Script: `test_analytics_improvements.py`
- Database Schema: `podcast_outreach/database/schema.py`

**Questions?** Check the test script for working examples of all endpoints.
