# Analytics & Placement Tracking - Backend API Endpoints Documentation

**Date:** 2025-10-16
**Purpose:** Comprehensive mapping of all backend endpoints used in Analytics and PlacementTracking pages
**Frontend Files Analyzed:**
- `/client/src/pages/Analytics.tsx`
- `/client/src/pages/PlacementTracking.tsx`
- `/client/src/components/analytics/PlacementStatusAnalytics.tsx`
- `/client/src/components/analytics/PlacementAnalyticsDashboard.tsx`
- `/client/src/components/analytics/PitchAnalyticsDashboard.tsx`

---

## Table of Contents
1. [Analytics Page Endpoints](#analytics-page-endpoints)
2. [PlacementTracking Page Endpoints](#placementtracking-page-endpoints)
3. [Shared Endpoints Across Both Pages](#shared-endpoints-across-both-pages)
4. [Summary & Potential Issues](#summary--potential-issues)

---

## Analytics Page Endpoints

### Location: `/client/src/pages/Analytics.tsx`

#### 1. GET `/campaigns/with-subscriptions`
**Purpose:** Fetch all campaigns with subscription information for filtering
**Used in:** Campaign dropdown filter
**Parameters:** None (auto-filters by logged-in user on backend)
**Frontend Code Location:** Lines 26-41

**Request:**
```typescript
GET /campaigns/with-subscriptions
```

**Response Expected:**
```typescript
Campaign[] // Array of campaign objects with subscription_plan field
```

**Response Structure:**
```typescript
interface Campaign {
  id: string;
  name: string;
  client_name?: string;
  subscription_plan?: string; // e.g., 'free', 'paid_premium'
}
```

**Fallback:** If fails, falls back to `GET /campaigns/`

**Frontend Logic:**
- Admin/Staff users: Filter to show only `subscription_plan === 'paid_premium'` campaigns
- Client users: Show all their campaigns

---

#### 2. GET `/analytics/summary/filtered`
**Purpose:** Fetch aggregated analytics summary with optional campaign and date range filters
**Used in:** Main analytics summary cards, both Pitch and Placement analytics tabs
**Frontend Code Location:** Lines 50-55

**Request:**
```typescript
GET /analytics/summary/filtered?campaign_id={uuid}&days={number}
```

**Query Parameters:**
- `campaign_id` (optional, UUID): Specific campaign to filter by. Omitted = all campaigns
- `days` (optional, number): Number of days to look back (7, 14, 30, 60, 90, 365). Default: 30

**Example Requests:**
```
GET /analytics/summary/filtered?days=30                          // All campaigns, last 30 days
GET /analytics/summary/filtered?campaign_id=abc-123&days=60      // Specific campaign, last 60 days
GET /analytics/summary/filtered                                  // All campaigns, default range
```

**Response Expected:**
```typescript
interface AnalyticsSummary {
  active_campaigns: number;
  unique_outreach: number;           // Distinct podcasts contacted (NO duplicate follow-ups)
  outreach_with_followups: number;   // Count of outreach that got follow-ups
  interested_responses: number;      // Podcasts that showed interest
  confirmed_bookings: number;        // Confirmed podcast bookings
  completed_placements: number;      // Completed recordings
  live_episodes: number;             // Published episodes
  upcoming_recordings: number;       // Scheduled future recordings
  pending_reviews: number;           // Pitches pending approval
  approved_placements?: number;      // Optional
  success_rate_placements?: number;  // Optional
}
```

**Frontend Usage:**
1. **Quick Stats Cards** (5 cards at top):
   - Active Campaigns
   - Unique Outreach
   - Interested Responses
   - Completed Placements
   - Live Episodes

2. **Pitch Analytics Tab** (`PitchAnalyticsDashboard`):
   - When no specific campaign selected (`campaignId === undefined`)
   - Converts summary data to pitch metrics format
   - Shows reply rates, acceptance rates, status distribution

3. **Placement Analytics Tab** (`PlacementAnalyticsDashboard`):
   - Fetches placement metrics using this endpoint
   - Shows placement funnel visualization

**⚠️ CRITICAL:** Backend must auto-filter by logged-in user:
- Clients see only their campaigns' data
- Admin/Staff see all campaigns or filtered by `campaign_id` parameter

---

## PlacementTracking Page Endpoints

### Location: `/client/src/pages/PlacementTracking.tsx`

#### 3. GET `/placements/` (for Admin/Staff)
**Purpose:** Fetch paginated list of all placements with enriched campaign/media data
**Used in:** Placements table/cards in "Placements" tab
**Frontend Code Location:** Lines 704-721

**Request:**
```typescript
GET /placements/?campaign_id={uuid}&status={string}&page={number}&size={number}
```

**Query Parameters:**
- `campaign_id` (optional, UUID): Filter by specific campaign
- `status` (optional, string): Filter by placement status (e.g., 'scheduled', 'completed', 'live')
- `page` (optional, number): Page number for pagination. Default: 1
- `size` (optional, number): Items per page. Default: 20

**Example Requests:**
```
GET /placements/?page=1&size=20                                          // All placements, page 1
GET /placements/?campaign_id=abc-123&page=1&size=20                     // Specific campaign
GET /placements/?status=scheduled&page=1&size=20                        // By status
GET /placements/?campaign_id=abc-123&status=live&page=2&size=20        // Combined filters
```

**Response Expected:**
```typescript
interface PlacementsResponse {
  items: Placement[];
  total: number;    // Total count across all pages
  page: number;     // Current page number
  size: number;     // Items per page
  pages: number;    // Total number of pages
}

interface Placement {
  placement_id: number;
  campaign_id: string;
  media_id: number;
  current_status?: string | null;
  status_ts?: string | null;          // ISO 8601 DateTime
  meeting_date?: string | null;       // ISO 8601 DateTime
  call_date?: string | null;          // ISO 8601 DateTime
  recording_date?: string | null;     // ISO 8601 DateTime
  go_live_date?: string | null;       // ISO 8601 DateTime
  follow_up_date?: string | null;     // ISO 8601 DateTime
  outreach_topic?: string | null;
  episode_link?: string | null;
  notes?: string | null;
  pitch_id?: number | null;
  created_at: string;                 // ISO 8601 DateTime
  // Enriched fields from backend joins:
  campaign_name?: string | null;
  client_name?: string | null;
  media_name?: string | null;
  media_website?: string | null;
}
```

**Frontend Usage:**
- Powers the main placements table with search and filters
- Frontend applies additional client-side search filtering on media_name, client_name, campaign_name, outreach_topic

---

#### 4. GET `/placements/my-placements` (for Clients)
**Purpose:** Fetch paginated list of client's own placements
**Used in:** Placements table/cards in "Placements" tab (client users only)
**Frontend Code Location:** Lines 693-695

**Request:**
```typescript
GET /placements/my-placements?campaign_id={uuid}&status={string}&page={number}&size={number}
```

**Query Parameters:** Same as `/placements/`

**Response Expected:** Same structure as `/placements/` response

**⚠️ IMPORTANT:** Backend must auto-filter to show only logged-in client's placements

---

#### 5. POST `/placements/`
**Purpose:** Create a new placement record
**Used in:** "Add Placement" button (staff/admin only)
**Frontend Code Location:** Lines 175-191

**Request:**
```typescript
POST /placements/
Content-Type: application/json

{
  campaign_id: string (UUID, required),
  media_id: number (required),
  current_status?: string,
  meeting_date?: string | null,        // ISO 8601 DateTime or null
  call_date?: string | null,           // ISO 8601 DateTime or null
  recording_date?: string | null,      // ISO 8601 DateTime or null
  go_live_date?: string | null,        // ISO 8601 DateTime or null
  follow_up_date?: string | null,      // ISO 8601 DateTime or null
  outreach_topic?: string,
  episode_link?: string | null,
  notes?: string,
  pitch_id?: number | null
}
```

**Response Expected:**
```typescript
Placement // The created placement object
```

---

#### 6. PUT `/placements/{placement_id}`
**Purpose:** Full update of an existing placement
**Used in:** Edit placement dialog, status change dialog
**Frontend Code Location:** Lines 188, 343

**Request:**
```typescript
PUT /placements/123
Content-Type: application/json

{
  // Same fields as POST, all fields should be included
  campaign_id: string,
  media_id: number,
  current_status?: string,
  meeting_date?: string | null,
  // ... all other fields
}
```

**Response Expected:**
```typescript
Placement // The updated placement object
```

---

#### 7. PATCH `/placements/{placement_id}`
**Purpose:** Partial update of placement (inline table editing)
**Used in:** Batch inline editing in placements table
**Frontend Code Location:** Lines 794-843

**Request:**
```typescript
PATCH /placements/123
Content-Type: application/json

{
  // Only fields being updated (partial)
  current_status?: string,
  recording_date?: string | null,
  episode_link?: string | null,
  // ... any other fields
}
```

**Example Requests:**
```json
PATCH /placements/123
{
  "current_status": "scheduled",
  "recording_date": "2025-11-15T14:00:00Z"
}

PATCH /placements/456
{
  "episode_link": "https://example.com/episode",
  "current_status": "live"
}
```

**Response Expected:**
```typescript
Placement // The updated placement object
```

**⚠️ IMPORTANT:** Frontend converts `datetime-local` format (YYYY-MM-DDTHH:mm) to UTC ISO 8601 before sending

---

#### 8. DELETE `/placements/{placement_id}`
**Purpose:** Delete a placement record
**Used in:** Delete button in placements table (admin only)
**Frontend Code Location:** Lines 761-770

**Request:**
```typescript
DELETE /placements/123
```

**Response Expected:**
```typescript
{ message: "Placement deleted successfully" }
// Or 204 No Content
```

---

#### 9. GET `/media/`
**Purpose:** Fetch all media (podcasts) for dropdown in placement form
**Used in:** Create/Edit placement dialog
**Frontend Code Location:** Lines 750-758

**Request:**
```typescript
GET /media/?limit=1000
```

**Query Parameters:**
- `limit` (optional, number): Max items to return. Default: 1000

**Response Expected:**
```typescript
MediaItem[] // Array of media items

interface MediaItem {
  media_id: number;
  name: string | null;
  // ... other fields
}
```

---

#### 10. GET `/analytics/summary/filtered` (Reused in PlacementTracking)
**Purpose:** Fetch analytics summary for metric cards at top of page
**Used in:** 5 quick stat cards above tabs
**Frontend Code Location:** Lines 872-877

**Request:**
```typescript
GET /analytics/summary/filtered?campaign_id={uuid}&days={number}
```

**Same as Analytics page endpoint #2** (see above for full details)

**Frontend Usage in PlacementTracking:**
- Active Campaigns card
- Unique Outreach card
- Completed Placements card
- Live Episodes card
- Upcoming Recordings card

---

## Analytics Components (Tabs within PlacementTracking)

### Component: PlacementStatusAnalytics (Status Flow Tab)

#### 11. GET `/placements/analytics/status-history`
**Purpose:** Fetch detailed status history analytics with transitions and time-in-status metrics
**Used in:** "Status Flow" tab in PlacementTracking page
**Frontend Code Location:** `/components/analytics/PlacementStatusAnalytics.tsx` lines 141-148

**Request:**
```typescript
GET /placements/analytics/status-history?campaign_id={uuid}&period={string}&start_date={date}&end_date={date}
```

**Query Parameters:**
- `campaign_id` (optional, UUID): Filter by specific campaign
- `period` (required, string): Aggregation period - `day`, `week`, `month`, or `quarter`
- `start_date` (required, string): Start date in YYYY-MM-DD format
- `end_date` (required, string): End date in YYYY-MM-DD format

**Example Requests:**
```
GET /placements/analytics/status-history?period=week&start_date=2025-09-16&end_date=2025-10-16
GET /placements/analytics/status-history?campaign_id=abc-123&period=month&start_date=2025-07-16&end_date=2025-10-16
```

**Response Expected:**
```typescript
interface StatusHistoryData {
  period: string;
  date_range: {
    start: string;
    end: string;
  };
  current_status_distribution: Array<{
    status: string;
    count: number;
    percentage: number;
  }>;
  status_history_by_period: Array<{
    period: string;              // Date for that period
    total: number;
    statuses: Record<string, {
      count: number;
      percentage: number;
    }>;
  }>;
  status_transitions: Array<{
    from_status: string;
    to_status: string;
    count: number;
    avg_days_in_from_status: number;
  }>;
  time_in_status: Array<{
    status: string;
    metrics: {
      occurrences: number;
      avg_days: number;
      min_days: number;
      max_days: number;
      median_days: number;
    };
  }>;
  conversion_funnel: {
    contacted: number;
    confirmed: number;
    scheduled: number;
    recorded: number;
    published: number;
    paid: number;
    confirmation_rate: number;    // Percentage
    recording_rate: number;       // Percentage
    publish_rate: number;         // Percentage
  };
}
```

**Frontend Usage:**
- Current status distribution pie chart
- Status changes over time area chart
- Conversion funnel metrics (3 key rate cards)
- Average time in status bar chart
- Top status transitions list

**⚠️ POTENTIAL ISSUE:** Verify backend properly handles `campaign_id` parameter for filtering

---

### Component: PlacementAnalyticsDashboard (Metrics Tab)

#### 12. GET `/analytics/summary/filtered` (Reused)
**Purpose:** Fetch placement metrics for funnel visualization
**Used in:** "Metrics" tab in PlacementTracking page
**Frontend Code Location:** `/components/analytics/PlacementAnalyticsDashboard.tsx` lines 50-52

**Request:**
```typescript
GET /analytics/summary/filtered?campaign_id={uuid}&days={number}
```

**Same as endpoint #2** (see Analytics Page Endpoints)

**Frontend Usage:**
- Converts summary data to placement metrics
- Total Placements card
- Placement Rate card
- Completion Rate card
- Placement Funnel visualization (5 stages)

---

#### 13. GET `/placements` (for list data)
**Purpose:** Fetch placements list to identify upcoming/past placements
**Used in:** "Metrics" tab - Upcoming and Completed subtabs
**Frontend Code Location:** `/components/analytics/PlacementAnalyticsDashboard.tsx` lines 55-58

**Request:**
```typescript
GET /placements?campaign_id={uuid}&size=100
```

**Query Parameters:**
- `campaign_id` (optional, UUID): Filter by specific campaign
- `size` (optional, number): Max items to return. Default: 100

**Response Expected:**
```typescript
{
  items: Placement[];  // Array of placement objects (same structure as endpoint #3)
  total: number;
  // ... other pagination fields
}
```

**Frontend Processing:**
- Filters for `current_status === 'scheduled'` AND `recording_date` in future = **Upcoming Placements**
- Filters for `current_status === 'completed'` OR `recording_date` in past = **Past Placements**
- Used for calendar view highlighting

**⚠️ POTENTIAL ISSUE:** This endpoint might be slow for large datasets. Consider dedicated endpoints:
- `GET /placements/upcoming?campaign_id={uuid}`
- `GET /placements/completed?campaign_id={uuid}`

---

### Component: PitchAnalyticsDashboard (Pitch Insights Tab)

#### 14. GET `/api/campaigns/{campaign_id}/metrics` (Campaign-Specific)
**Purpose:** Fetch detailed pitch metrics for a specific campaign
**Used in:** "Pitch Insights" tab when a specific campaign is selected
**Frontend Code Location:** `/components/analytics/PitchAnalyticsDashboard.tsx` lines 41-45

**Request:**
```typescript
GET /api/campaigns/abc-123-uuid/metrics?days={number}
```

**Query Parameters:**
- `days` (optional, number): Number of days to look back. Default: 30

**Example Requests:**
```
GET /api/campaigns/abc-123/metrics
GET /api/campaigns/abc-123/metrics?days=60
```

**Response Expected:**
```typescript
interface CampaignMetrics {
  campaign_name: string;
  pitch_metrics: PitchMetrics;
  timeline_events?: TimelineEvent[];
}

interface PitchMetrics {
  total_sent: number;
  reply_rate: number;           // Percentage (0-100)
  acceptance_rate: number;      // Percentage (0-100)
  average_response_time?: number; // In seconds
  by_status: {
    pending: number;
    replied: number;
    accepted: number;
    rejected: number;
  };
}

interface TimelineEvent {
  id: number | string;
  type: 'email_sent' | 'email_replied' | 'booking_confirmed' | 'placement_completed';
  timestamp: string;  // ISO 8601
  details: string;
}
```

**Frontend Usage:**
- Campaign-specific pitch analytics
- 3 key metric cards: Sent, Reply Rate, Acceptance Rate
- Status distribution pie chart
- Timeline of pitch events
- Performance funnel visualization

---

#### 15. GET `/analytics/summary/filtered` (Aggregate Pitch Analytics)
**Purpose:** Fetch aggregated pitch metrics across all/filtered campaigns
**Used in:** "Pitch Insights" tab when "All Campaigns" is selected
**Frontend Code Location:** `/components/analytics/PitchAnalyticsDashboard.tsx` lines 44

**Request:**
```typescript
GET /analytics/summary/filtered?days={number}
```

**Same as endpoint #2** (see Analytics Page Endpoints)

**Frontend Processing:**
- Converts `AnalyticsSummary` to `PitchMetrics` format:
  - `total_sent` = `unique_outreach`
  - `reply_rate` = `(interested_responses / unique_outreach) * 100`
  - `acceptance_rate` = `(confirmed_bookings / unique_outreach) * 100`
  - `by_status.pending` = `pending_reviews`
  - `by_status.replied` = `interested_responses`
  - `by_status.accepted` = `confirmed_bookings`
  - `by_status.rejected` = 0 (not available in summary)

**⚠️ POTENTIAL ISSUE:** No `timeline_events` in summary format. Timeline tab will show "No timeline events available" when viewing all campaigns.

---

## Shared Endpoints Across Both Pages

### 16. GET `/campaigns/with-subscriptions`
**Used in:**
- Analytics page (endpoint #1)
- PlacementTracking page (lines 727-742)

**Purpose:** Fetch campaigns with subscription info for dropdown filters

**Same details as endpoint #1** (see Analytics Page Endpoints)

---

## Summary & Potential Issues

### ✅ Endpoints Working Correctly

1. **`GET /analytics/summary/filtered`** - Primary analytics endpoint, used extensively ✅
2. **`GET /campaigns/with-subscriptions`** - Campaign dropdown ✅
3. **`POST /placements/`** - Create placement ✅
4. **`PUT /placements/{id}`** - Full update ✅
5. **`PATCH /placements/{id}`** - Partial update ✅
6. **`DELETE /placements/{id}`** - Delete placement ✅
7. **`GET /media/`** - Media dropdown ✅

### ⚠️ Potential Issues to Verify with Backend Engineer

#### Issue 1: Missing `/placements` endpoint documentation
**Endpoints:**
- `GET /placements/` (admin/staff)
- `GET /placements/my-placements` (clients)

**Questions for Backend:**
1. Do these endpoints return paginated results with `{items, total, page, size, pages}` structure?
2. Are the enriched fields (`campaign_name`, `client_name`, `media_name`, `media_website`) included in response?
3. Does `/placements/my-placements` auto-filter by logged-in client user?
4. Do both endpoints support query parameters: `campaign_id`, `status`, `page`, `size`?

**Frontend assumes:** YES to all above

---

#### Issue 2: `/placements/analytics/status-history` - Campaign filtering
**Endpoint:** `GET /placements/analytics/status-history`

**Questions for Backend:**
1. Does this endpoint support `campaign_id` query parameter for filtering?
2. If not, should frontend stop passing it or should backend add support?

**Frontend currently:** Passes `campaign_id` parameter but may be ignored by backend

---

#### Issue 3: `/api/campaigns/{id}/metrics` - Timeline events verification
**Endpoint:** `GET /api/campaigns/{campaign_id}/metrics`

**✅ CONFIRMED:** Path `/api/campaigns/{id}/metrics` is correct (intentional `/api/` prefix per backend architecture)

**Questions for Backend:**
1. ✅ ~~Is the correct path `/api/campaigns/{id}/metrics` or `/campaigns/{id}/metrics`?~~ **CONFIRMED: `/api/campaigns/{id}/metrics` is correct**
2. Does it support `days` query parameter?
3. Does it return `timeline_events` array?

**Frontend assumes:**
- Path: `/api/campaigns/{id}/metrics?days={number}` ✅
- Returns: `CampaignMetrics` with `pitch_metrics` and optional `timeline_events`

---

#### Issue 4: Performance concern - `/placements` in analytics
**Endpoint:** `GET /placements?campaign_id={uuid}&size=100`

**Issue:** Fetching 100 placements to filter for upcoming/completed in frontend is inefficient

**Recommendation:** Create dedicated endpoints:
- `GET /placements/upcoming?campaign_id={uuid}&days={number}` - Returns only future scheduled placements
- `GET /placements/completed?campaign_id={uuid}&days={number}` - Returns only completed placements

**Current workaround:** Frontend fetches up to 100 and filters client-side

---

#### Issue 5: Missing timeline events in aggregated view
**Endpoint:** `GET /analytics/summary/filtered`

**Issue:** No `timeline_events` field in response, causing empty timeline tab when viewing "All Campaigns"

**Options:**
1. Add `timeline_events` array to summary response (limited to recent N events)
2. Create separate endpoint: `GET /analytics/timeline?campaign_id={uuid}&days={number}`
3. Accept limitation and hide timeline tab when viewing all campaigns

**Frontend currently:** Shows "No timeline events available" message

---

#### Issue 6: Date/Time handling - UTC conversion
**All datetime fields in requests**

**Question for Backend:**
1. Do all datetime fields expect ISO 8601 format with UTC timezone? (e.g., `2025-10-16T14:00:00Z`)
2. Are all datetime responses in ISO 8601 UTC format?

**Frontend assumes:** YES - converts all datetime-local inputs to UTC before sending

**Fields affected:**
- `meeting_date`
- `call_date`
- `recording_date`
- `go_live_date`
- `follow_up_date`
- `status_ts`
- `created_at`

---

#### Issue 7: Auto-filtering by user role
**All read endpoints**

**Critical Question for Backend:**
Do all GET endpoints automatically filter data by logged-in user role?
- **Clients:** See only their own campaigns/placements/analytics
- **Staff/Admin:** See all campaigns/placements/analytics (or filtered by `campaign_id` if provided)

**Frontend assumes:** YES - Backend handles all authorization and data filtering based on JWT/session

**Affected endpoints:**
- `GET /analytics/summary/filtered`
- `GET /placements/`
- `GET /placements/my-placements`
- `GET /placements/analytics/status-history`
- `GET /campaigns/with-subscriptions`

---

### 📊 Endpoint Usage Summary Table

| Endpoint | Analytics Page | PlacementTracking Page | Purpose |
|----------|---------------|----------------------|---------|
| `GET /campaigns/with-subscriptions` | ✅ Campaign filter | ✅ Campaign filter | Dropdown options |
| `GET /analytics/summary/filtered` | ✅ Summary cards, both tabs | ✅ Stats cards, 2 tabs | Primary metrics |
| `GET /placements/` | ❌ | ✅ Admin/staff list | Placements table |
| `GET /placements/my-placements` | ❌ | ✅ Client list | Placements table |
| `POST /placements/` | ❌ | ✅ Create | Add placement |
| `PUT /placements/{id}` | ❌ | ✅ Update | Edit/status change |
| `PATCH /placements/{id}` | ❌ | ✅ Batch update | Inline editing |
| `DELETE /placements/{id}` | ❌ | ✅ Delete | Remove placement |
| `GET /media/` | ❌ | ✅ Form dropdown | Media selection |
| `GET /placements/analytics/status-history` | ❌ | ✅ Status Flow tab | Status analytics |
| `GET /api/campaigns/{id}/metrics` | ✅ Pitch tab (specific) | ✅ Pitch Insights tab | Campaign metrics |

---

### 🔧 Recommended Backend Endpoint Additions

1. **`GET /placements/upcoming`**
   - Returns only future scheduled placements
   - Params: `campaign_id` (optional), `days` (optional)

2. **`GET /placements/completed`**
   - Returns only completed placements
   - Params: `campaign_id` (optional), `days` (optional)

3. **`GET /analytics/timeline`**
   - Returns timeline events for analytics
   - Params: `campaign_id` (optional), `days` (optional)
   - Response: Array of timeline events

4. **~~Normalize endpoint paths~~** ✅ RESOLVED
   - `/api/campaigns/{id}/metrics` uses `/api/` prefix intentionally per backend architecture
   - Other endpoints correctly use no prefix

---

### 📝 Questions for Backend Engineer

**High Priority:**
1. Confirm `/placements/` and `/placements/my-placements` response structure matches expected format
2. Verify `/placements/analytics/status-history` supports and filters by `campaign_id` parameter
3. ✅ ~~Clarify correct path for campaign metrics endpoint~~ **CONFIRMED: `/api/campaigns/{id}/metrics` is correct**
4. Confirm `/api/campaigns/{id}/metrics` returns `timeline_events` array
5. Confirm all datetime fields use ISO 8601 UTC format for requests and responses
6. Verify auto-filtering by user role works across all read endpoints

**Medium Priority:**
7. Consider adding dedicated `/placements/upcoming` and `/placements/completed` endpoints for performance
8. Decide on timeline events strategy for aggregated analytics view

**Low Priority:**
9. Document expected error response formats for all endpoints
10. Clarify pagination defaults (page, size) for list endpoints

---

## Endpoint Testing Checklist

### For Backend Engineer to Verify:

#### Analytics Summary Endpoint
- [ ] `GET /analytics/summary/filtered` without params returns all campaigns data
- [ ] `GET /analytics/summary/filtered?days=30` filters to last 30 days
- [ ] `GET /analytics/summary/filtered?campaign_id={uuid}` filters to specific campaign
- [ ] `GET /analytics/summary/filtered?campaign_id={uuid}&days=60` combines both filters
- [ ] Client users only see their own campaigns' data
- [ ] Admin/staff see all campaigns' data
- [ ] Response includes all 9 metrics fields

#### Placements Endpoints
- [ ] `GET /placements/?page=1&size=20` returns paginated results
- [ ] `GET /placements/?campaign_id={uuid}` filters by campaign
- [ ] `GET /placements/?status=scheduled` filters by status
- [ ] Response includes enriched fields (campaign_name, client_name, media_name)
- [ ] `GET /placements/my-placements` auto-filters for client user
- [ ] `POST /placements/` creates placement with all datetime fields as ISO 8601
- [ ] `PUT /placements/{id}` updates all fields
- [ ] `PATCH /placements/{id}` updates only provided fields
- [ ] `DELETE /placements/{id}` removes placement (admin only)

#### Status History Endpoint
- [ ] `GET /placements/analytics/status-history?period=week&start_date=...&end_date=...` returns status analytics
- [ ] `campaign_id` parameter filters results
- [ ] Response includes all expected sections (distribution, history, transitions, time_in_status, funnel)

#### Campaign Metrics Endpoint
- [ ] `GET /api/campaigns/{id}/metrics` returns campaign-specific metrics
- [ ] `days` parameter filters date range
- [ ] Response includes `timeline_events` array
- [ ] Client users can only access their own campaigns

---

**End of Documentation**

*This document should be reviewed with the backend engineer to confirm all assumptions and resolve identified issues.*
