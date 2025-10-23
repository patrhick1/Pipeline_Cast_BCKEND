# Testing the Campaign AI Cost Endpoint

This guide explains how to test the new `/ai-usage/campaign/{campaign_id}` endpoint.

---

## Quick Start

### 1. Setup Configuration

Copy the example config file:
```bash
copy test_config_example.py test_config.py
```

Edit `test_config.py` with your values:
```python
# Get a campaign_id from your database
TEST_CAMPAIGN_ID = "123e4567-e89b-12d3-a456-426614174000"

# Your admin credentials
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "your-password"
```

### 2. Start the Server

```bash
venv\Scripts\python.exe -m uvicorn podcast_outreach.main:app --reload
```

### 3. Run the Test Script

```bash
venv\Scripts\python.exe test_campaign_cost_endpoint.py
```

---

## Finding a Campaign ID

### Option 1: From Database
```sql
-- Connect to your PostgreSQL database
SELECT campaign_id, campaign_name
FROM campaigns
WHERE campaign_id IN (
    SELECT DISTINCT related_campaign_id
    FROM ai_usage_logs
    WHERE related_campaign_id IS NOT NULL
)
LIMIT 5;
```

### Option 2: From API
```bash
# Get campaigns (requires authentication)
curl http://localhost:8000/campaigns/
```

### Option 3: Script Auto-Detection
The test script will automatically try to fetch a campaign ID from the database if none is provided.

---

## Test Script Features

The script tests:

### ✅ Basic Campaign Cost Query
- Fetches complete cost breakdown for a campaign
- Shows costs by stage (discovery, vetting, pitching, enrichment)
- Displays key metrics and top workflows

### ✅ Date Filter Testing
- Tests with custom date ranges
- Verifies date parameter handling

### ✅ Error Handling
- Tests with missing campaign_id
- Tests with invalid UUID format
- Verifies proper error responses

### ✅ Authentication
- Logs in with admin credentials
- Maintains session for authenticated requests

---

## Expected Output

```
==============================================================
CAMPAIGN AI COST ENDPOINT TEST SUITE
==============================================================

✅ Loaded configuration from test_config.py

🔐 Logging in as admin@example.com...
✅ Login successful!

==============================================================
TEST 1: Basic Campaign Cost Query
==============================================================

📊 Testing Campaign Cost Endpoint
URL: http://localhost:8000/ai-usage/campaign/123e4567-e89b-12d3-a456-426614174000
Params: None
------------------------------------------------------------
Status Code: 200
✅ Request successful!

==============================================================
CAMPAIGN COST BREAKDOWN
==============================================================

📋 Campaign ID: 123e4567-e89b-12d3-a456-426614174000
💰 Total AI Cost: $12.456789

==============================================================
COST BY STAGE
==============================================================

🔹 DISCOVERY
   Total Cost: $2.345678
   Calls: 50
   Tokens: 25,000
   Workflows:
      • podcast_description_generation: $1.500000 (30 calls)
      • keyword_expansion: $0.845678 (20 calls)

🔹 VETTING
   Total Cost: $5.123456
   Calls: 100
   Tokens: 40,000
   Workflows:
      • determine_fit_qualitative: $5.123456 (100 calls)

🔹 PITCHING
   Total Cost: $4.987655
   Calls: 25
   Tokens: 35,000
   Workflows:
      • pitch_generation_body: $3.987655 (25 calls)
      • pitch_generation_subject: $1.000000 (25 calls)

==============================================================
KEY METRICS
==============================================================

📊 Podcasts Processed: 50
📝 Pitches Generated: 25
💵 Avg Cost per Podcast: $0.249136
💵 Avg Cost per Pitch: $0.199506
🔢 Total AI Calls: 175
🎯 Total Tokens Used: 100,000

💾 Full response saved to: campaign_cost_breakdown_123e4567-e89b-12d3-a456-426614174000.json

==============================================================
✅ ALL TESTS COMPLETE
==============================================================
```

---

## Response Data Structure

The endpoint returns a JSON object with:

```json
{
  "campaign_id": "string",
  "total_ai_cost": 12.456789,
  "cost_breakdown": {
    "discovery": {
      "total_cost": 2.345678,
      "total_calls": 50,
      "total_tokens": 25000,
      "workflows": [
        {
          "workflow": "podcast_description_generation",
          "calls": 30,
          "total_cost": 1.5,
          "total_tokens": 15000,
          "tokens_in": 10000,
          "tokens_out": 5000,
          "avg_cost_per_call": 0.05,
          "avg_execution_time": 2.3
        }
      ]
    },
    "vetting": { ... },
    "pitching": { ... },
    "enrichment": { ... },
    "other": { ... }
  },
  "workflow_details": [...],
  "metrics": {
    "unique_podcasts_processed": 50,
    "pitches_generated": 25,
    "avg_cost_per_podcast": 0.249136,
    "avg_cost_per_pitch": 0.199506,
    "total_ai_calls": 175,
    "total_tokens_used": 100000
  },
  "date_range": {
    "start_date": "2025-01-01",
    "end_date": "2025-01-31"
  }
}
```

---

## Troubleshooting

### ❌ "No campaign_id available for testing"
**Solution:** Set `TEST_CAMPAIGN_ID` in `test_config.py` or ensure your database has campaigns with AI usage logs.

### ❌ "Authentication required"
**Solution:** Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `test_config.py`.

### ❌ "Connection refused"
**Solution:** Make sure the server is running on the correct port:
```bash
venv\Scripts\python.exe -m uvicorn podcast_outreach.main:app --reload
```

### ❌ "Campaign not found or no data available"
**Solution:** The campaign might not have any AI usage logs yet. Try a different campaign_id or run some workflows (discovery, vetting, pitching) first.

### ⚠️ Empty cost breakdown
**Solution:** The campaign hasn't run any AI workflows yet. This is normal for newly created campaigns.

---

## Manual Testing with cURL

### Basic Request
```bash
curl -X GET "http://localhost:8000/ai-usage/campaign/123e4567-e89b-12d3-a456-426614174000" \
  -H "Cookie: session=your-session-cookie"
```

### With Date Filters
```bash
curl -X GET "http://localhost:8000/ai-usage/campaign/123e4567-e89b-12d3-a456-426614174000?start_date=2025-01-01&end_date=2025-01-31" \
  -H "Cookie: session=your-session-cookie"
```

### Get Session Cookie
```bash
# Login first to get session cookie (OAuth2 format)
curl -X POST "http://localhost:8000/auth/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin@example.com&password=your-password" \
  -c cookies.txt

# Then use the cookie
curl -X GET "http://localhost:8000/ai-usage/campaign/123e4567-e89b-12d3-a456-426614174000" \
  -b cookies.txt
```

---

## Integration with Other Tools

### Postman
1. Import the endpoint: `GET http://localhost:8000/ai-usage/campaign/{campaign_id}`
2. Set path variable: `campaign_id`
3. Add query params: `start_date`, `end_date` (optional)
4. Authenticate with session cookie or Bearer token

### Python Requests
```python
import requests

session = requests.Session()

# Login (OAuth2 format)
session.post("http://localhost:8000/auth/token", data={
    "username": "admin@example.com",
    "password": "your-password"
})

# Get campaign costs
response = session.get(
    f"http://localhost:8000/ai-usage/campaign/{campaign_id}",
    params={"start_date": "2025-01-01", "end_date": "2025-01-31"}
)

data = response.json()
print(f"Total Cost: ${data['total_ai_cost']:.2f}")
```

---

## Next Steps

After successful testing:

1. ✅ Verify costs match expected values
2. ✅ Test with multiple campaigns
3. ✅ Test date filtering functionality
4. ✅ Integrate into your analytics dashboard
5. ✅ Set up automated cost monitoring

---

## Support

For issues or questions:
- Check logs: `ai_usage_logs` table
- Review documentation: `AI_COST_TRACKING_USAGE_GUIDE.md`
- Check endpoint code: `podcast_outreach/api/routers/ai_usage.py`
