# Placements Pagination Fix - Implementation Summary

## Problem Identified

The frontend was implementing client-side filtering on paginated data, which caused users to be unable to see matching records across different pages. When the backend returned 20 items for page 1, the frontend would filter those 20 items, preventing access to matches on subsequent pages.

## Solution Implemented

Implemented **backend-side filtering and search** to enable proper pagination across all matching records.

### Changes Made

#### 1. Database Query Layer (`podcast_outreach/database/queries/placements.py`)

**Added search and status filtering to `get_placements_paginated()`:**
- New parameter: `status: Optional[str]` - Filter by placement status
- New parameter: `search: Optional[str]` - Search across podcast name, client name, and campaign name
- Implemented SQL ILIKE search with proper table joins
- Added intelligent join management to avoid duplicate table joins

**Enhanced `get_placements_for_person_paginated()`:**
- Added `search: Optional[str]` parameter for client-specific searches
- Search works across podcast names and campaign names

**Removed duplicate function:**
- Deleted the duplicate `get_placements_paginated()` function at lines 151-188
- The function was being overridden by a second definition with the same name

#### 2. API Router Layer (`podcast_outreach/api/routers/placements.py`)

**Updated `/placements/` endpoint:**
- Added `status` query parameter for filtering by placement status
- Added `search` query parameter for searching across podcast/client/campaign names
- Updated all internal function calls to pass the new filter parameters
- Fixed parameter name mismatch: `campaign_id_filter` → `campaign_id`

### API Usage

#### Endpoint: `GET /placements/`

**Query Parameters:**
- `campaign_id` (UUID, optional) - Filter by specific campaign
- `person_id` (int, optional) - Filter by client's person ID (admin/staff only)
- `status` (string, optional) - Filter by placement status (e.g., "scheduled", "recorded", "published")
- `search` (string, optional) - Search by podcast name, client name, or campaign name (case-insensitive)
- `page` (int, default: 1) - Page number (1-indexed)
- `size` (int, default: 20, max: 100) - Items per page

**Example Requests:**

```bash
# Basic pagination
GET /placements/?page=1&size=20

# Filter by campaign and status
GET /placements/?campaign_id=dbe2f2a9-bed7-4175-ad72-34f608bf7b4b&status=scheduled&page=1&size=20

# Search for a podcast or client
GET /placements/?search=Spirit&page=1&size=20

# Combined filters
GET /placements/?campaign_id=xxx&status=recorded&search=podcast&page=1&size=20
```

**Response Format:**
```json
{
  "items": [
    {
      "placement_id": 76,
      "campaign_id": "...",
      "media_id": 123,
      "current_status": "scheduled",
      "media_name": "Spirit Sessions: Sex, Spirit & Self-Care",
      "campaign_name": "Anna's Campaign",
      "client_name": "Anna Sitkoff",
      ...
    }
  ],
  "total": 25,
  "page": 1,
  "size": 20
}
```

### Search Functionality

The search parameter performs a case-insensitive search across:
1. **Podcast name** (media.name)
2. **Client name** (people.full_name)
3. **Campaign name** (campaigns.campaign_name)

The search uses PostgreSQL's `ILIKE` operator with `%search%` pattern for partial matching.

### Test Results

All tests passed successfully:

✅ **Basic Pagination**:
- Total records: 25
- Page 1: 20 items (IDs starting with 76)
- Page 2: 5 items (IDs starting with 16)
- ✓ Different records on each page

✅ **Status Filter**:
- Filtered for `status='scheduled'`
- Found 2 matching placements
- ✓ All returned items have correct status

✅ **Search Filter**:
- Searched for "Spirit"
- Found 1 matching podcast: "Spirit Sessions: Sex, Spirit & Self-Care"
- ✓ Search works across podcast/client/campaign names

✅ **Combined Filters**:
- Applied multiple filters with pagination
- ✓ Filters work correctly together

### Frontend Migration Guide

To use the new backend filtering:

#### Before (Frontend Filtering):
```javascript
// ❌ DON'T DO THIS - filters only work on current page
const filteredPlacements = placements.filter(p =>
  p.current_status === selectedStatus &&
  p.media_name.includes(searchTerm)
);
```

#### After (Backend Filtering):
```javascript
// ✅ DO THIS - filters work across all pages
const params = {
  page: currentPage,
  size: 20,
  campaign_id: selectedCampaign,
  status: selectedStatus,  // Pass to backend
  search: searchTerm       // Pass to backend
};

const response = await fetch(`/placements/?${new URLSearchParams(params)}`);
const data = await response.json();

// Use data.items directly - already filtered by backend
displayPlacements(data.items);
updatePagination(data.page, data.total, data.size);
```

#### Key Frontend Changes Needed:

1. **Remove client-side filtering** - Delete `filteredPlacements` logic
2. **Pass filters as query parameters** - Add `status` and `search` to API calls
3. **Display items directly** - Use `data.items` without additional filtering
4. **Update pagination** - Use `data.total` for accurate page count
5. **Trigger API call on filter change** - Re-fetch when status/search changes

### Benefits

1. **Scalability** - Works with thousands of placements
2. **Performance** - Only fetches required data
3. **Accuracy** - Pagination counts reflect filtered results
4. **Consistency** - Matches pattern used in other endpoints
5. **UX** - Users can find placements across all pages

### Backward Compatibility

✅ **Fully backward compatible** - Existing API calls without search/status parameters continue to work as before.

### Files Changed

- `podcast_outreach/database/queries/placements.py`
- `podcast_outreach/api/routers/placements.py`

### Testing

Run the test suite:
```bash
python test_placements_pagination.py
```

Test script location: `test_placements_pagination.py`

---

## Summary

The pagination issue has been **fully resolved** by moving filtering logic from the frontend to the backend. This is the recommended architectural approach for paginated data and will scale properly as the dataset grows.

**Frontend developers** should update their code to pass `status` and `search` as query parameters instead of filtering locally.
