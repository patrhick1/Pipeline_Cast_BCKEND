# Fix Incomplete Campaigns Script

## Overview

The `fix_incomplete_campaigns.py` script identifies and fixes campaigns that have questionnaire data but are missing critical generated content like bio, angles, ideal podcast descriptions, keywords, and embeddings.

## Problem It Solves

Some campaigns may have incomplete data due to:
- Previous system bugs or workflow failures
- Manual questionnaire uploads that bypassed the automated workflow
- Failed bio/angles generation processes
- Database migrations or data issues

This script ensures all campaigns with questionnaire data have complete, production-ready content.

---

## What It Does

### 1. **Identification Phase**
Finds campaigns that have:
- ✅ `questionnaire_responses` (JSON data exists)
- ❌ Missing `campaign_bio` (NULL or empty) OR
- ❌ Missing `campaign_angles` (NULL or empty) OR
- ❌ Missing `ideal_podcast_description` (NULL or empty) OR
- ❌ Missing/empty `campaign_keywords` OR
- ❌ Missing `embedding` (only flagged if bio/angles exist but embedding doesn't)

**Note**: Embeddings are generated from bio/angles content. If bio/angles are missing, the embedding will be regenerated automatically during the workflow, so we don't flag it as missing upfront.

### 2. **Processing Phase**
For each incomplete campaign, it:
1. Processes questionnaire through `QuestionnaireProcessor`
   - Generates 20 keywords from questionnaire (via LLM)
   - Generates mock interview transcript
   - **Automatically triggers** `AnglesProcessorPG`

2. Generates bio & angles (via `AnglesProcessorPG`)
   - Creates 3 bios (Full, Summary, Short)
   - Creates 10-12 podcast angles
   - Generates 20 keywords from bio/angles
   - Generates ideal podcast description
   - **Automatically triggers** `ClientContentProcessor`

3. Processes content & embeddings (via `ClientContentProcessor`)
   - Aggregates all text
   - Consolidates keywords → 25-30 final keywords
   - Generates OpenAI embeddings
   - **Automatically triggers** `MediaKitService`

4. Generates media kit (via `MediaKitService`)
   - Creates complete media kit from all data

### 3. **Verification Phase**
Confirms what was successfully generated for each campaign.

---

## Usage

### Basic Commands

```bash
# Run with Python from virtual environment
venv/Scripts/python.exe fix_incomplete_campaigns.py

# Check what would be fixed (dry run - no changes)
venv/Scripts/python.exe fix_incomplete_campaigns.py --dry-run

# Fix specific campaign
venv/Scripts/python.exe fix_incomplete_campaigns.py --campaign-id <uuid>

# Auto-confirm without prompt (useful for automation)
venv/Scripts/python.exe fix_incomplete_campaigns.py --yes
```

### Examples

#### 1. Dry Run (Preview Mode)
```bash
venv/Scripts/python.exe fix_incomplete_campaigns.py --dry-run
```

**Output:**
```
================================================================================
FIX INCOMPLETE CAMPAIGNS SCRIPT
================================================================================
🔍 DRY RUN MODE - No changes will be made
Target: All campaigns with missing data

Searching for incomplete campaigns...
Found 5 incomplete campaign(s)

Summary of incomplete campaigns:
--------------------------------------------------------------------------------
1. John Doe Tech Expert (ID: abc-123-def-456)
   Missing: bio, angles, ideal_podcast_description

2. Sarah Johnson Marketing (ID: def-456-ghi-789)
   Missing: ideal_podcast_description, keywords, embedding

3. Mike Chen Entrepreneur (ID: ghi-789-jkl-012)
   Missing: bio, angles
--------------------------------------------------------------------------------

🔍 DRY RUN COMPLETE - No changes were made
Would process 5 campaign(s)
```

#### 2. Fix All Incomplete Campaigns
```bash
venv/Scripts/python.exe fix_incomplete_campaigns.py
```

**Interactive Prompt:**
```
Found 5 incomplete campaign(s)

Summary of incomplete campaigns:
...

Process 5 campaigns? (y/n): y
```

#### 3. Fix Specific Campaign
```bash
venv/Scripts/python.exe fix_incomplete_campaigns.py --campaign-id 27705741-ace3-40fd-a410-8e473de9c4b8
```

#### 4. Automated Run (No Confirmation)
```bash
venv/Scripts/python.exe fix_incomplete_campaigns.py --yes
```

---

## Command Line Options

| Option | Description |
|--------|-------------|
| `--campaign-id <uuid>` | Fix specific campaign by UUID |
| `--dry-run` | Preview what would be fixed without making changes |
| `--yes` or `-y` | Skip confirmation prompt (auto-confirm) |

---

## Output Example

### Successful Processing

```
================================================================================
FIX INCOMPLETE CAMPAIGNS SCRIPT
================================================================================
Started at: 2025-10-07T14:30:00

Found 3 incomplete campaign(s)

Summary of incomplete campaigns:
--------------------------------------------------------------------------------
1. John Doe Tech Expert (ID: abc-123-def-456)
   Missing: bio, angles, ideal_podcast_description, keywords, embedding
--------------------------------------------------------------------------------

Process 3 campaigns? (y/n): y

================================================================================
PROCESSING CAMPAIGNS
================================================================================

[1/3] Processing campaign...
================================================================================
Processing: John Doe Tech Expert (ID: abc-123-def-456)
Missing items: bio, angles, ideal_podcast_description, keywords, embedding
================================================================================
Starting complete workflow for campaign abc-123-def-456...
✅ Campaign abc-123-def-456 processed successfully
   Generated: bio, angles, ideal_podcast_description, keywords (28), embedding

[2/3] Processing campaign...
...

================================================================================
FINAL SUMMARY
================================================================================
Total campaigns processed: 3
✅ Successful: 3
❌ Failed: 0

✅ Successfully processed campaigns:
   - John Doe Tech Expert (ID: abc-123-def-456)
     Generated: bio, angles, ideal_podcast_description, keywords (28), embedding
   - Sarah Johnson Marketing (ID: def-456-ghi-789)
     Generated: ideal_podcast_description, keywords (25), embedding
   - Mike Chen Entrepreneur (ID: ghi-789-jkl-012)
     Generated: bio, angles

Completed at: 2025-10-07T14:35:00
================================================================================
```

---

## What Gets Generated

For each incomplete campaign, the script generates:

| Item | Description |
|------|-------------|
| **Bio** | 3 versions: Full (2-3 paragraphs), Summary (2 paragraphs), Short (<280 chars) |
| **Angles** | 10-12 podcast angles with Topic, Outcome, and Description |
| **Keywords** | 25-30 refined keywords from questionnaire + bio/angles |
| **Ideal Podcast Description** | AI-generated description of target podcasts |
| **Mock Interview Transcript** | AI-generated interview transcript for context |
| **Embeddings** | OpenAI embeddings from aggregated campaign text |
| **Media Kit** | Complete media kit with all generated data |

---

## Database Changes

The script updates the following fields in the `campaigns` table:

```sql
UPDATE campaigns SET
    questionnaire_keywords = [...],          -- 20 keywords from questionnaire
    mock_interview_transcript = '...',       -- AI-generated transcript
    campaign_bio = '...',                    -- Full, Summary, Short bios
    campaign_angles = '...',                 -- 10-12 angles
    gdoc_keywords = [...],                   -- 20 keywords from bio/angles
    ideal_podcast_description = '...',       -- Target podcast description
    campaign_keywords = [...],               -- 25-30 final refined keywords
    embedding = [...]                        -- OpenAI embedding vector
WHERE campaign_id = $1;
```

Additionally, creates/updates entry in `media_kits` table.

---

## Safety Features

1. **Dry Run Mode** - Preview changes before making them
2. **Confirmation Prompt** - Asks before processing multiple campaigns
3. **Campaign Validation** - Only processes campaigns with valid questionnaire data
4. **Error Handling** - Continues processing other campaigns if one fails
5. **Detailed Logging** - Comprehensive logs for debugging
6. **Progress Tracking** - Shows what was generated and what's still missing

---

## Error Handling

### Common Errors and Solutions

#### 1. "No questionnaire_responses found"
**Cause:** Campaign has no questionnaire data
**Solution:** Campaign needs questionnaire data first - use media kit tool to upload questionnaire JSON

#### 2. "Failed to process campaign"
**Cause:** LLM API errors, network issues, or invalid questionnaire data
**Solution:** Check logs for specific error, verify API keys and network connectivity

#### 3. "Still missing: [items]"
**Cause:** Some items failed to generate during processing
**Solution:** Check logs for specific failures, may need manual intervention

---

## When to Use This Script

✅ **Use this script when:**
- Campaigns have questionnaire data but missing bio/angles
- Previous media kit tool uploads didn't complete the workflow
- Database migrations left campaigns incomplete
- You need to regenerate content after fixing system bugs

❌ **Don't use this script when:**
- Campaigns have no questionnaire data (upload questionnaire first)
- You want to regenerate content for complete campaigns (use `--campaign-id` for specific campaigns)
- System is under heavy load (script uses LLM APIs which can be expensive)

---

## Performance Considerations

- **Processing Time**: ~30-60 seconds per campaign (includes LLM API calls)
- **Rate Limiting**: Built-in 2-second delay between campaigns
- **API Costs**: Uses Gemini 2.0-flash and OpenAI APIs (charged per campaign)
- **Concurrency**: Processes campaigns sequentially to avoid rate limits

### Estimated Costs per Campaign
- Gemini API calls: ~$0.10 - $0.20
- OpenAI embedding: ~$0.01 - $0.02
- **Total per campaign**: ~$0.11 - $0.22

---

## Monitoring and Logs

### Log Locations
Logs are output to console with structured formatting:
- `INFO`: Progress updates and success messages
- `WARNING`: Non-critical issues (e.g., some items still missing)
- `ERROR`: Failures and exceptions

### Key Log Messages

| Message | Meaning |
|---------|---------|
| `✅ Campaign X processed successfully` | Campaign fixed successfully |
| `Generated: bio, angles, keywords (28), embedding` | What was created |
| `Still missing: ideal_podcast_description` | What still needs attention |
| `❌ Failed to process campaign` | Campaign processing failed |

---

## Troubleshooting

### Script Won't Run

**Check:**
1. Virtual environment activated: `venv/Scripts/activate`
2. Dependencies installed: `pip install -r requirements.txt`
3. Database accessible: Check `.env` file for correct credentials
4. API keys configured: Verify `GEMINI_API_KEY`, `OPENAI_API`, etc.

### Campaigns Still Incomplete After Running

**Possible Causes:**
1. **Invalid questionnaire data** - Check questionnaire JSON structure
2. **API failures** - Check logs for specific errors
3. **Database issues** - Verify campaign records exist and are accessible

**Solutions:**
1. Run with `--campaign-id` for problematic campaign to see detailed logs
2. Check API key quotas and rate limits
3. Verify database connection and permissions

---

## Related Scripts

- **`process_client_questionnaire.py`** - Process questionnaire from JSON file for a campaign
- **`generate_media_kit_for_campaign.py`** - Generate media kit for specific campaign
- **Media Kit Tool (Admin UI)** - Upload questionnaire via web interface

---

## Best Practices

1. **Always run `--dry-run` first** to preview changes
2. **Process during off-peak hours** to minimize API costs and load
3. **Monitor logs** for errors or warnings
4. **Verify results** by checking a few campaigns manually after processing
5. **Document any failures** for pattern analysis

---

## Example Workflow

```bash
# Step 1: Preview what needs fixing
venv/Scripts/python.exe fix_incomplete_campaigns.py --dry-run

# Step 2: Fix all incomplete campaigns
venv/Scripts/python.exe fix_incomplete_campaigns.py

# Step 3: Verify a specific campaign was fixed
venv/Scripts/python.exe fix_incomplete_campaigns.py --campaign-id <uuid> --dry-run

# Step 4: Check database to confirm
# (Use admin UI or database query to verify bio, angles, etc. exist)
```

---

## Support

For issues or questions:
1. Check logs for detailed error messages
2. Review this guide for common solutions
3. Contact development team with:
   - Command used
   - Error messages from logs
   - Campaign IDs affected
