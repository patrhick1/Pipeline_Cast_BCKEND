# Testing Keyword Expansion System

## Overview

This guide walks you through finding and testing campaigns that are eligible for keyword expansion.

## Step 1: Find Eligible Campaigns

### Option A: SQL Query (Recommended - No dependencies)

Run the SQL file directly in your database client:

```bash
psql -h your-host -U your-user -d your-database -f find_exhausted_campaigns.sql
```

Or copy the queries from `find_exhausted_campaigns.sql` into your database GUI (pgAdmin, DataGrip, etc.)

The query will show:
1. **Eligible campaigns** - All keywords discovered, has remaining match quota
2. **Summary statistics** - Overall counts
3. **Close to exhaustion** - Campaigns within 5 keywords of completion
4. **Expansion history** - Campaigns that have already been expanded
5. **Top 3 candidates** - Best campaigns for testing

### Option B: Python Script (Requires .env setup)

If you have database credentials in `.env`:

```bash
python find_exhausted_campaigns.py
```

## Step 2: Understanding Eligibility

A campaign is eligible for keyword expansion when **ALL** of these are true:

✅ All `campaign_keywords` are in `discovered_keywords`
✅ User has remaining match quota (`current_weekly_matches` < `weekly_match_allowance`)
✅ Expansion count < 5 rounds
✅ `auto_discovery_enabled = TRUE`

## Step 3: Test Keyword Expansion Analysis

Once you have a campaign ID from Step 1, test the expansion service:

```bash
python test_keyword_expansion.py <campaign_id>
```

### What This Shows

The test script will display:

1. **Eligibility Check**
   ```
   Should Expand: True
   Reason: All 20 keywords discovered, 35 matches remaining
   Expansion Count: 0
   ```

2. **Current Keywords**
   ```
   Current Keywords (20):
   1. entrepreneurship
   2. business strategy
   3. leadership
   ...
   ```

3. **Success Analysis**
   ```
   Total successful matches: 12
     - High-scoring matches (70+): 8
     - Client-approved matches: 6

   ✓ CLIENT-APPROVED keywords (HIGH PRIORITY): leadership, coaching, culture
   ```

4. **Generated Keywords** (if eligible)
   ```
   ✅ Successfully generated 15 new keywords:
   1. executive coaching
   2. organizational culture
   3. team leadership
   4. management development
   ...
   ```

## Step 4: Manual Keyword Expansion Trigger

To manually trigger keyword expansion for a specific campaign, create a trigger script:

### Create `trigger_keyword_expansion.py`:

```python
#!/usr/bin/env python3
import asyncio
import sys
import uuid
from pathlib import Path
from dotenv import load_dotenv

# Load environment
project_root = Path(__file__).parent
load_dotenv(project_root / "podcast_outreach" / ".env")

from podcast_outreach.services.discovery.keyword_expansion_service import KeywordExpansionService
from podcast_outreach.database.queries import campaigns as campaign_queries

async def trigger_expansion(campaign_id_str: str):
    """Manually trigger keyword expansion for a campaign"""

    campaign_id = uuid.UUID(campaign_id_str)
    expansion_service = KeywordExpansionService()

    # Check if eligible
    check = await expansion_service.should_expand_keywords(campaign_id)

    if not check['should_expand']:
        print(f"❌ Campaign not eligible: {check['reason']}")
        return

    print(f"✅ Campaign eligible for expansion")

    # Get campaign data
    campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
    previous_keywords = campaign_data.get('campaign_keywords', [])

    # Generate keywords
    print(f"🔄 Generating new keywords...")
    new_keywords = await expansion_service.generate_expansion_keywords(
        campaign_id,
        previous_keywords,
        campaign_data
    )

    if not new_keywords:
        print("❌ No keywords generated")
        return

    print(f"✅ Generated {len(new_keywords)} keywords:")
    for i, kw in enumerate(new_keywords, 1):
        print(f"   {i}. {kw}")

    # Confirm before updating
    response = input("\n⚠️  Update campaign with these keywords? (yes/no): ")

    if response.lower() == 'yes':
        expansion_round = check['expansion_count'] + 1
        success = await expansion_service.update_campaign_with_expanded_keywords(
            campaign_id,
            new_keywords,
            expansion_round
        )

        if success:
            print(f"✅ Campaign updated successfully (round {expansion_round})")
            print(f"\n📝 Next: Run auto-discovery service to fetch podcasts")
        else:
            print("❌ Failed to update campaign")
    else:
        print("❌ Cancelled")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python trigger_keyword_expansion.py <campaign_id>")
        sys.exit(1)

    asyncio.run(trigger_expansion(sys.argv[1]))
```

### Run it:

```bash
python trigger_keyword_expansion.py <campaign_id>
```

## Step 5: Test Full Discovery Pipeline

To test the complete end-to-end flow (keyword expansion → discovery → vetting → matching):

```bash
# This would trigger the full automated discovery service
# which includes keyword expansion
python -m podcast_outreach.services.discovery.automated_discovery_service
```

Or via API endpoint (if you have the service running):

```bash
curl -X POST http://localhost:8000/api/admin/trigger-discovery/<campaign_id>
```

## Step 6: Monitor Results

### Check Expansion Metadata

```sql
SELECT
    campaign_id,
    campaign_name,
    array_length(campaign_keywords, 1) as keyword_count,
    auto_discovery_progress->'keyword_expansion_count' as expansion_count,
    auto_discovery_progress->'last_expansion_at' as last_expansion,
    auto_discovery_progress->'keywords_added_round_1' as round_1_keywords
FROM campaigns
WHERE campaign_id = '<campaign_id>';
```

### Check New Discoveries

```sql
SELECT
    COUNT(*) as new_discoveries,
    COUNT(*) FILTER (WHERE vetting_score >= 70) as high_quality,
    COUNT(*) FILTER (WHERE match_created = TRUE) as matches_created
FROM campaign_media_discoveries
WHERE campaign_id = '<campaign_id>'
AND discovered_at > NOW() - INTERVAL '1 hour';
```

### Check Match Creation

```sql
SELECT
    ms.match_id,
    m.name as podcast_name,
    ms.vetting_score,
    cmd.discovery_keyword,
    ms.created_at
FROM match_suggestions ms
JOIN media m ON ms.media_id = m.media_id
JOIN campaign_media_discoveries cmd ON
    cmd.campaign_id = ms.campaign_id AND cmd.media_id = ms.media_id
WHERE ms.campaign_id = '<campaign_id>'
ORDER BY ms.created_at DESC
LIMIT 20;
```

## Expected Results

### Before Expansion

```
Campaign: John's Leadership Campaign
Keywords: 20
Discovered: 20 (ALL)
Matches: 15/50
Status: Completed (no more keywords)
```

### After Expansion Round 1

```
Campaign: John's Leadership Campaign
Keywords: 35 (20 original + 15 new)
Discovered: 20
Matches: 15/50
Status: Running (discovering new keywords)
```

### After Processing New Keywords

```
Campaign: John's Leadership Campaign
Keywords: 35
Discovered: 35 (ALL)
Matches: 28/50
Status: Completed (or ready for round 2)
```

## Testing Checklist

- [ ] Find eligible campaigns using SQL query
- [ ] Run `test_keyword_expansion.py` on at least one campaign
- [ ] Verify keywords are semantically relevant
- [ ] Check that client-approved keywords are prioritized
- [ ] Manually trigger expansion on one campaign
- [ ] Verify campaign is updated with new keywords
- [ ] Check that new keywords appear in `campaign_keywords`
- [ ] Monitor expansion metadata in `auto_discovery_progress`
- [ ] Verify expansion count increments
- [ ] Test that max 5 rounds are enforced
- [ ] Verify quota limits are respected

## Common Issues & Solutions

### Issue: No eligible campaigns found

**Solution**:
- Check if campaigns have `auto_discovery_enabled = TRUE`
- Verify campaigns have remaining match quota
- Confirm campaigns have actually discovered all keywords

### Issue: Keywords not semantically relevant

**Solution**:
- Check campaign has sufficient content (bio, angles, description)
- Verify successful matches exist to learn from
- Review LLM prompt in `_generate_keywords_with_llm()`

### Issue: Expansion not triggered automatically

**Solution**:
- Ensure `AutomatedDiscoveryService` is running
- Check campaign `auto_discovery_status` is not stuck
- Verify no errors in `auto_discovery_error` field
- Run cleanup: `automated_discovery_service.startup_cleanup()`

### Issue: Database connection errors in test scripts

**Solution**:
- Ensure `.env` file exists in `podcast_outreach/` directory
- Check database credentials are correct
- Verify database is accessible from your machine
- Use SQL queries as alternative (no dependencies)

## Validation Tests

### 1. Keyword Quality Test

Generated keywords should:
- Be semantically related to campaign topic
- Not duplicate existing keywords
- Be relevant to podcast discovery
- Include mix of broad and specific terms

### 2. Approval Prioritization Test

If campaign has approved matches:
- Check `approved_keywords` list is populated
- Verify LLM context highlights approved keywords
- Confirm new keywords relate to approved matches

### 3. Quota Enforcement Test

- Expansion should stop when quota reached
- Match creation should respect limits
- Counter should increment correctly

### 4. Round Limit Test

- Expansion should stop after 5 rounds
- `keyword_expansion_count` should not exceed 5
- Status should be 'completed' not 'paused' after max rounds

## Performance Benchmarks

Expected timings:
- Eligibility check: < 100ms
- Pattern analysis: < 500ms
- Keyword generation (LLM): 2-5 seconds
- Campaign update: < 200ms
- Full expansion: 3-8 seconds

Expected costs:
- LLM call: ~$0.0001 per expansion
- 5 rounds max: ~$0.0005 per campaign

## Next Steps After Testing

Once testing is successful:

1. **Deploy to production** - The system runs automatically
2. **Monitor expansion metrics** - Track quality and conversion rates
3. **Tune parameters** - Adjust `KEYWORDS_PER_EXPANSION` if needed
4. **Review generated keywords** - Spot check for quality
5. **Analyze approval correlation** - Do expanded keywords lead to approvals?

## Support

If you encounter issues:
1. Check logs: `tail -f logs/discovery.log`
2. Review database state using SQL queries
3. Run test script for debugging
4. Check `auto_discovery_error` field for error messages
