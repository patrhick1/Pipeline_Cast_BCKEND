# User Tracking in Status History - How It Works

## Summary
**No frontend changes needed!** The system automatically tracks who makes placement status changes using the authenticated user's session data.

## How It Works

### 1. User Authentication & Session (Already Working)
When a user logs in via `/auth/login`:
- Backend authenticates the user
- Creates a session with user data:
  ```python
  {
    "username": "user@example.com",
    "role": "client",
    "person_id": 123,
    "full_name": "John Doe",
    "stripe_customer_id": "cus_xxx"
  }
  ```
- Session cookie is sent to frontend
- Frontend includes this cookie in all subsequent requests

### 2. Placement Status Update Request (Frontend)
When frontend updates a placement status, it simply calls:

```javascript
// Frontend code - NO CHANGES NEEDED
PATCH /placements/{placement_id}
Headers: {
  Cookie: session_cookie  // Automatically included by browser
}
Body: {
  "current_status": "scheduled"
}
```

**Frontend does NOT need to pass:**
- ❌ User email
- ❌ User ID
- ❌ Dashboard username
- ❌ Any user identifier

### 3. Backend Processing (Automatic)

```python
# API endpoint (placements.py:426-431)
@router.put("/{placement_id}")
async def update_placement_api(
    placement_id: int,
    placement_update_data: PlacementUpdate,
    user: dict = Depends(get_current_user)  # ← Session data automatically injected
):
    # user dict automatically contains:
    # {
    #   "person_id": 123,
    #   "username": "user@example.com",
    #   "role": "client",
    #   ...
    # }

    if status_changed:
        await placement_service.create_status_history(
            placement_id=placement_id,
            old_status=current_placement.get("current_status"),
            new_status=update_data["current_status"],
            person_id=user.get("person_id")  # ← Automatically from session
        )
```

### 4. User Lookup & Storage (Automatic)

```python
# PlacementService.create_status_history (services/placements.py:72-135)
async def create_status_history(
    self,
    placement_id: int,
    old_status: Optional[str],
    new_status: str,
    person_id: Optional[int] = None
):
    # Automatically fetches dashboard_username from people table
    if person_id:
        person = await people_queries.get_person_by_id_from_db(person_id)
        if person:
            user_identifier = (
                person.get("dashboard_username") or  # Preferred
                person.get("email") or               # Fallback
                f"user_{person_id}"                  # Last resort
            )

    # Stores in status_history table
    INSERT INTO status_history (
        placement_id, old_status, new_status, changed_by, changed_at
    ) VALUES (
        123, 'interested', 'scheduled', 'john.doe', NOW()
    );
```

## Data Flow Diagram

```
┌─────────────┐
│  Frontend   │
└──────┬──────┘
       │ PATCH /placements/123
       │ Cookie: session_id=xyz
       │ Body: { "current_status": "scheduled" }
       ↓
┌──────────────────────────────────────────┐
│  FastAPI Dependency: get_current_user()  │
│  Reads session from cookie               │
│  Returns: { person_id: 123, ... }        │
└──────┬───────────────────────────────────┘
       ↓
┌──────────────────────────────────────────┐
│  API Router: update_placement_api()      │
│  Receives: user dict with person_id      │
└──────┬───────────────────────────────────┘
       ↓
┌──────────────────────────────────────────┐
│  PlacementService.create_status_history()│
│  1. Receives person_id                   │
│  2. Queries people table                 │
│  3. Gets dashboard_username              │
│  4. Inserts into status_history          │
└──────┬───────────────────────────────────┘
       ↓
┌──────────────────────────┐
│  Database                │
│  status_history table    │
│  changed_by: "john.doe"  │
└──────────────────────────┘
```

## What Gets Stored

### Before (Old System)
```sql
placement_id | old_status  | new_status | changed_by           | changed_at
-------------|-------------|------------|---------------------|------------------
123          | interested  | scheduled  | user@example.com    | 2025-10-16 12:00
```

### After (New System)
```sql
placement_id | old_status  | new_status | changed_by    | changed_at
-------------|-------------|------------|---------------|------------------
123          | interested  | scheduled  | john.doe      | 2025-10-16 12:00
```

## Benefits

1. **No Frontend Changes Required**
   - Session-based auth already provides all needed data
   - Cookie automatically sent with every request

2. **Human-Readable Audit Trail**
   - "john.doe" instead of "user@example.com"
   - Easier to identify who made changes

3. **Automatic Fallback**
   - If no dashboard_username: uses email
   - If no person_id: uses "system"
   - Always captures something

4. **Backward Compatible**
   - Old records keep their original changed_by values
   - New records automatically use dashboard_username
   - No data migration needed

## Testing the User Tracking

When you update a placement status through the frontend:

1. **Log in to the dashboard**
2. **Update any placement status** (e.g., interested → scheduled)
3. **Check the database:**

```sql
SELECT
    placement_id,
    old_status,
    new_status,
    changed_by,
    changed_at
FROM status_history
ORDER BY changed_at DESC
LIMIT 10;
```

You should see your `dashboard_username` in the `changed_by` column for new changes!

## System Changes (For Reference)

### Files Modified:
1. **`podcast_outreach/services/placements.py`** (lines 72-135)
   - Added `person_id` parameter
   - Auto-fetches dashboard_username from people table

2. **`podcast_outreach/api/routers/placements.py`** (line 430)
   - Changed from `changed_by=user.get("email")`
   - To `person_id=user.get("person_id")`

### Files NOT Modified:
- ❌ Frontend code
- ❌ API schemas
- ❌ Database schema
- ❌ Authentication system

## Conclusion

**Frontend developers: No action required!**

The system automatically:
- ✅ Extracts user from session cookie
- ✅ Gets person_id from session
- ✅ Fetches dashboard_username from database
- ✅ Stores it in status_history

Everything happens transparently on the backend. 🎉
