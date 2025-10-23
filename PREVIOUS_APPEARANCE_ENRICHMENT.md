# Previous Appearance Enrichment System

## Overview

The Previous Appearance Enrichment system automatically enhances podcast appearance data from client questionnaires with rich metadata from the Listen Notes API. This provides audio URLs, podcast images, descriptions, and other details for display in media kits.

## Implementation

### Components

1. **AppearanceEnricher Service** (`podcast_outreach/services/enrichment/appearance_enricher.py`)
   - Searches Listen Notes API for episode matches
   - Uses fuzzy matching to find best match
   - Enriches appearance data with metadata
   - Handles errors gracefully

2. **Questionnaire Processor Integration** (`podcast_outreach/services/campaigns/questionnaire_processor.py`)
   - Enriches appearances during questionnaire processing
   - Runs before saving to database
   - Non-blocking (errors don't fail questionnaire submission)

3. **Media Kit Generator** (`podcast_outreach/services/media_kits/generator.py`)
   - Reads enriched appearance data
   - Displays audio URLs, images, descriptions in media kits
   - Backward compatible with unenriched data

### Workflow

```
Client Submits Questionnaire
        ↓
QuestionnaireProcessor receives data
        ↓
AppearanceEnricher.enrich_appearances()
        ├─→ For each appearance:
        │    ├─→ Clean title (remove episode numbers, normalize)
        │    ├─→ Search Listen Notes (exact match, then broad)
        │    ├─→ Fuzzy match results
        │    ├─→ Get episode details
        │    └─→ Add enriched fields
        ↓
Save enriched questionnaire_responses to DB
        ↓
MediaKitGenerator creates media kit
        ├─→ Reads enriched appearance data
        └─→ Displays audio_url, podcast_image, etc.
```

### Enriched Data Format

**Before (sparse)**:
```json
{
  "link": "https://example.com/podcast",
  "showName": "Business Brain – Episode 650"
}
```

**After (enriched)**:
```json
{
  "link": "https://example.com/podcast",
  "showName": "Business Brain – Episode 650",
  "enrichment_status": "success",
  "audio_url": "https://cdn.listennotes.com/audio/...",
  "podcast_image": "https://cdn.listennotes.com/image/...",
  "description": "In this episode, we discuss...",
  "pub_date": "2024-03-15",
  "pub_date_ms": 1710460800000,
  "duration_sec": 3600,
  "listennotes_episode_id": "abc123...",
  "listennotes_podcast_id": "xyz789...",
  "podcast_title": "Business Brain"
}
```

### Enrichment Statuses

- `success`: Episode found and enriched successfully
- `not_found`: No search results from Listen Notes
- `no_match`: Search returned results but no good match found (similarity < 0.4)
- `missing_title`: Appearance has no title to search for
- `client_unavailable`: Listen Notes client failed to initialize
- `error`: Unexpected error during enrichment

## Limitations

### 1. Coverage

Not all podcast episodes are indexed in Listen Notes:
- Smaller or newer podcasts may not be in their database
- Private/unlisted episodes won't be found
- Episodes behind paywalls or on closed platforms won't match

### 2. Matching Accuracy

The system uses fuzzy matching (40% similarity threshold) which means:
- Very different titles may not match
- Multiple podcasts with similar names may cause false matches
- Episode numbers and special characters can affect matching

### 3. API Limitations

- Search relies on Listen Notes search quality
- Some podcast platforms (iHeart, Apple Podcasts pages) don't directly match RSS episode data
- Regional restrictions may affect results

## Testing

Test the enrichment system with:

```bash
venv/Scripts/python.exe test_appearance_enrichment.py
```

The test script verifies:
1. Single appearance enrichment
2. Full questionnaire batch enrichment
3. Edge case handling (missing data, non-existent podcasts)

## Monitoring

Check enrichment success rates by:

1. Query campaigns with previous appearances:
```sql
SELECT
  campaign_id,
  jsonb_array_length(questionnaire_responses->'mediaExperience'->'previousAppearances') as total,
  (SELECT COUNT(*)
   FROM jsonb_array_elements(questionnaire_responses->'mediaExperience'->'previousAppearances')
   WHERE value->>'enrichment_status' = 'success') as enriched
FROM campaigns
WHERE questionnaire_responses->'mediaExperience'->'previousAppearances' IS NOT NULL;
```

2. Check logs for enrichment errors:
```bash
grep "Error enriching appearance" logs/*.log
```

## Future Improvements

1. **Fallback to Podscan**: If Listen Notes fails, try Podscan API
2. **Manual Enrichment UI**: Allow admins to manually map appearances to episodes
3. **Caching**: Cache Listen Notes results to avoid redundant API calls
4. **Re-enrichment**: Background job to re-try failed appearances periodically
5. **URL Parsing**: Extract episode IDs from Apple/Spotify URLs directly

## Related Files

- `/podcast_outreach/services/enrichment/appearance_enricher.py` - Core enrichment service
- `/podcast_outreach/services/campaigns/questionnaire_processor.py` - Integration point
- `/podcast_outreach/services/media_kits/generator.py` - Media kit display logic
- `/podcast_outreach/integrations/listen_notes.py` - Listen Notes API client
- `/test_appearance_enrichment.py` - Test script

## Support

For issues with enrichment:
1. Check Listen Notes API key is configured (`LISTEN_NOTES_API_KEY`)
2. Verify podcast exists in Listen Notes (search manually at listennotes.com)
3. Review logs for specific error messages
4. Consider manual enrichment for critical appearances

