# Recency Filter Implementation

## Problem
Media ID 49906 ("Herbology Talk") was discovered despite its last episode being published **10 months ago** (December 1, 2024 vs October 17, 2025). The system had **no recency filters** to prevent discovering inactive or stale podcasts.

## Solution
Added a **4-month recency threshold** to filter out podcasts that haven't published episodes in the last 4 months.

## Changes Made

### 1. Added Recency Constant
**File:** `podcast_outreach/services/media/podcast_fetcher.py`
```python
RECENCY_THRESHOLD_MONTHS = 4  # Only discover podcasts with episodes in the last 4 months
```

### 2. Calculate Recency Timestamp in MediaFetcher.__init__()
```python
# Calculate recency filter timestamp (4 months ago in Unix milliseconds for ListenNotes)
from datetime import timedelta
recency_cutoff = datetime.now(dt_timezone.utc) - timedelta(days=RECENCY_THRESHOLD_MONTHS * 30)
self.published_after_ms = int(recency_cutoff.timestamp() * 1000)
logger.info(f"MediaFetcher services initialized. Recency filter: only podcasts with episodes after {recency_cutoff.strftime('%Y-%m-%d')}")
```

### 3. Added Recency Check Method
```python
def _is_podcast_recent(self, podcast_data: Dict[str, Any], source_api: str) -> bool:
    """
    Check if a podcast has published an episode within the recency threshold (4 months).
    Returns True if recent, False if stale or missing date.
    """
```
This method:
- Parses `latest_pub_date_ms` for ListenNotes
- Parses `last_posted_at` for Podscan
- Compares against 4-month cutoff
- Logs filtered podcasts with details

### 4. Applied Filter to ListenNotes API Calls
Added `published_after=self.published_after_ms` parameter to ALL ListenNotes search calls:
- `_search_listennotes_with_tracking()` (line 945)
- `admin_discover_and_process_podcasts()` ListenNotes section (line 1126)

**ListenNotes API handles recency filtering server-side**, so stale podcasts are never returned.

### 5. Applied Filter to Podscan Results
Since **Podscan API doesn't support recency parameters**, added client-side filtering:
- `_search_podscan_with_tracking()` (line 1045-1047)
- `admin_discover_and_process_podcasts()` Podscan section (line 1189-1191)

```python
# RECENCY FILTER: Skip podcasts without recent episodes
if not self._is_podcast_recent(item, "PodscanFM"):
    continue
```

## Impact

### Before
- **No recency checks** - any podcast with 10+ episodes and guest interviews was discovered
- Stale podcasts (9-10+ months inactive) passed through
- Campaigns received matches to podcasts that may never respond

### After
- **4-month recency filter** applied to all discovery
- Only podcasts that published episodes in the last 120 days are discovered
- Media ID 49906 (last episode: Dec 1, 2024) would now be **filtered out**
- Better quality matches - only active, responsive podcasts

## Logging
When a podcast is filtered out, the system logs:
```
Filtering out stale podcast 'Herbology Talk' - last episode 320 days ago (2024-12-01)
```

## Testing
To verify the filter is working:
1. Run discovery for any campaign
2. Check logs for "Recency filter" initialization message
3. Look for "Filtering out stale podcast" messages
4. Verify no podcasts older than 4 months are discovered

## Configuration
To adjust the recency threshold, modify:
```python
RECENCY_THRESHOLD_MONTHS = 4  # Change to 3, 6, etc.
```
