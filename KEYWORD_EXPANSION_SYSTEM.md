# Keyword Expansion System

## Overview

The Keyword Expansion System is an intelligent, AI-powered feature that automatically generates new discovery keywords when a campaign has exhausted its current keyword list but still has remaining match quota. This ensures continuous podcast discovery without manual intervention.

## Problem Solved

**Before**: When all `campaign_keywords` were added to `discovered_keywords`, the discovery process would stop, even if the user still had match quota remaining.

**After**: The system intelligently generates new, semantically related keywords based on:
- Campaign content (bio, angles, questionnaire responses)
- Successful match patterns (what worked well)
- High-scoring discoveries (relevance insights)
- Related topics and semantic variations

## Architecture

### Core Components

#### 1. **KeywordExpansionService** (`podcast_outreach/services/discovery/keyword_expansion_service.py`)

The main service responsible for:
- Checking if keyword expansion is appropriate
- Analyzing successful match patterns
- Generating new keywords using AI (Gemini)
- Updating campaigns with expanded keywords

**Key Methods**:
- `should_expand_keywords(campaign_id)` - Determines if expansion should occur
- `generate_expansion_keywords(campaign_id, previous_keywords, campaign_data)` - Generates new keywords
- `update_campaign_with_expanded_keywords(campaign_id, new_keywords, expansion_round)` - Updates campaign

#### 2. **AutomatedDiscoveryService Integration** (`podcast_outreach/services/discovery/automated_discovery_service.py`)

Modified to include keyword expansion logic in the discovery flow:
- After processing all available media, checks if expansion is needed
- Triggers keyword generation if conditions are met
- Fetches and processes podcasts for new keywords
- Continues the discovery pipeline seamlessly

### Database Schema

**Existing Fields Used**:
- `campaigns.campaign_keywords` (TEXT[]) - Primary keywords for discovery
- `campaigns.discovered_keywords` (TEXT[]) - Keywords already searched
- `campaigns.auto_discovery_progress` (JSONB) - Stores expansion metadata

**Expansion Metadata in `auto_discovery_progress`**:
```json
{
  "keyword_expansion_count": 2,
  "last_expansion_at": "2025-01-15T10:30:00Z",
  "keywords_added_round_1": ["leadership", "executive coaching", ...],
  "keywords_added_round_2": ["organizational culture", "team dynamics", ...]
}
```

## How It Works

### Expansion Trigger Conditions

Keyword expansion occurs when **ALL** of the following are true:

1. ✅ All current keywords have been discovered (`campaign_keywords` ⊆ `discovered_keywords`)
2. ✅ User still has remaining match quota (`current_weekly_matches` < `weekly_match_allowance`)
3. ✅ Maximum expansion rounds not reached (default: 5 rounds)
4. ✅ Campaign has `auto_discovery_enabled = TRUE`

### Expansion Process Flow

```mermaid
graph TD
    A[Discovery Exhausts Keywords] --> B{Check Expansion Conditions}
    B -->|Not Met| C[Complete Discovery]
    B -->|Met| D[Analyze Success Patterns]
    D --> E[Build AI Context]
    E --> F[Generate New Keywords via LLM]
    F --> G[Filter & Validate Keywords]
    G --> H[Update Campaign]
    H --> I[Fetch Podcasts for New Keywords]
    I --> J[Process Through Vetting Pipeline]
    J --> K{Quota Reached?}
    K -->|No| L{More Expansion Needed?}
    K -->|Yes| M[Pause Discovery]
    L -->|Yes| D
    L -->|No| C
```

### AI-Powered Keyword Generation

The system uses **Gemini 2.0 Flash** to generate contextually relevant keywords.

**Input Context**:
- Campaign bio and angles
- Ideal podcast description
- Areas of expertise from questionnaire
- Previous keywords (to avoid duplicates)
- Successful keywords (what worked well)
- High-scoring match topics
- Top matching podcast names and categories

**LLM Prompt Strategy**:
```
Generate 15 NEW keywords that are:
1. Semantically related but DIFFERENT from previous keywords
2. Adjacent topics, subtopics, related industries
3. Based on insights from successful matches
4. Focused on topics the client can speak about
5. Mix of broad and specific terms
6. Alternative terminology and cross-industry applications
```

**Output**: 15 validated, filtered keywords

### Keyword Filtering

Generated keywords are filtered to ensure quality:

1. **Minimum Length**: Must be ≥ 3 characters
2. **Exact Duplicate Check**: Remove keywords already in `campaign_keywords`
3. **Similarity Check**: Skip keywords too similar to existing ones (substring match)
4. **Deduplication**: Remove duplicates within generated set
5. **Limit**: Maximum 15 keywords per expansion round

## Configuration

### Constants (in `KeywordExpansionService`)

```python
MAX_EXPANSION_ROUNDS = 5        # Maximum expansion rounds per campaign
KEYWORDS_PER_EXPANSION = 15     # Keywords generated per round
MIN_KEYWORD_LENGTH = 3          # Minimum keyword length
SIMILARITY_THRESHOLD = 0.85     # Similarity threshold for filtering
```

## Usage

### Automatic Usage

The system runs automatically as part of the `AutomatedDiscoveryService`:

```python
# Called periodically by scheduler
service = AutomatedDiscoveryService()
results = await service.check_and_run_discoveries()
```

### Manual Testing

Use the test script to check expansion eligibility and generate keywords:

```bash
# List campaigns eligible for expansion
python test_keyword_expansion.py list

# Test expansion for specific campaign
python test_keyword_expansion.py <campaign_id>
```

### Programmatic Usage

```python
from podcast_outreach.services.discovery.keyword_expansion_service import KeywordExpansionService

expansion_service = KeywordExpansionService()

# Check if expansion is appropriate
check = await expansion_service.should_expand_keywords(campaign_id)

if check['should_expand']:
    # Generate new keywords
    new_keywords = await expansion_service.generate_expansion_keywords(
        campaign_id,
        previous_keywords,
        campaign_data
    )

    # Update campaign
    success = await expansion_service.update_campaign_with_expanded_keywords(
        campaign_id,
        new_keywords,
        expansion_round
    )
```

## Benefits

### 1. **Continuous Discovery**
Never runs out of keywords as long as user has match quota

### 2. **Smart Expansion**
New keywords based on what's actually working (successful matches)

### 3. **Better Coverage**
Explores adjacent topics, related niches, and alternative terminology

### 4. **Automatic Operation**
No manual intervention needed - fully automated

### 5. **Quota-Aware**
Respects weekly match limits for all user tiers

### 6. **Cost-Efficient**
Only expands when needed, limited to 5 rounds maximum

### 7. **Quality-Focused**
Filters out duplicates and irrelevant keywords automatically

## Monitoring & Logging

### Log Messages

**Expansion Triggered**:
```
✨ EXPANDING KEYWORDS for campaign <id> - Round 2/5
```

**Keywords Generated**:
```
✅ Successfully added 15 new keywords for campaign <id>: leadership, coaching, ...
```

**New Podcasts Found**:
```
Found 47 additional podcasts with expanded keywords
```

**Match Created**:
```
Created match from expanded keywords: 12/50
```

### Progress Tracking

Check campaign's `auto_discovery_progress` field:

```sql
SELECT
    campaign_id,
    campaign_name,
    auto_discovery_progress->'keyword_expansion_count' as expansion_count,
    auto_discovery_progress->'last_expansion_at' as last_expansion
FROM campaigns
WHERE campaign_id = '<campaign_id>';
```

## Safety Measures

### 1. **Max Expansion Rounds**
Limited to 5 rounds to prevent infinite loops and control costs

### 2. **Keyword Quality Filter**
Ensures generated keywords are relevant and not duplicates

### 3. **Similarity Check**
Prevents generating keywords too similar to existing ones

### 4. **Cost Control**
Tracks LLM usage for keyword generation workflow

### 5. **Quota Enforcement**
Always respects weekly match limits

### 6. **Error Handling**
Graceful fallback if keyword generation fails

## Performance Considerations

### LLM Cost

Each expansion round costs:
- **1 AI call** for keyword generation (~500 tokens)
- ~$0.0001 per expansion (using Gemini 2.0 Flash)

### Discovery Time

Keyword expansion adds:
- ~2-5 seconds for keyword generation
- Additional discovery time proportional to new podcasts found
- Overall: +30-60 seconds per expansion round

### Memory Usage

- Minimal additional memory overhead
- Keywords stored as TEXT[] in PostgreSQL
- Progress metadata stored as JSONB (< 1KB)

## Future Enhancements

### 1. **Semantic Search Fallback**
If keyword expansion is exhausted, use vector similarity search on `media` table

### 2. **Learning from Rejections**
Avoid keywords similar to rejected matches

### 3. **Multi-Language Support**
Generate keywords in client's preferred language

### 4. **Category-Based Expansion**
Expand based on podcast categories that scored well

### 5. **Collaborative Filtering**
Use keywords that worked well for similar campaigns

## Troubleshooting

### Expansion Not Triggering

**Check**:
1. Are all keywords in `discovered_keywords`?
2. Does user have remaining match quota?
3. Has max expansion rounds been reached?
4. Is `auto_discovery_enabled = TRUE`?

**Query**:
```sql
SELECT
    c.campaign_keywords,
    c.discovered_keywords,
    array_length(c.campaign_keywords, 1) as total_keywords,
    array_length(c.discovered_keywords, 1) as discovered_count,
    cp.current_weekly_matches,
    cp.weekly_match_allowance,
    c.auto_discovery_progress->'keyword_expansion_count' as expansion_count
FROM campaigns c
JOIN client_profiles cp ON c.person_id = cp.person_id
WHERE c.campaign_id = '<campaign_id>';
```

### No Keywords Generated

**Possible Causes**:
1. LLM API error or timeout
2. Campaign missing bio/angles/description
3. No successful matches to learn from

**Solution**: Check logs for errors, ensure campaign has sufficient content

### Generated Keywords Too Similar

**Solution**: Adjust `SIMILARITY_THRESHOLD` in `KeywordExpansionService`

## Related Documentation

- [Discovery Workflow](DISCOVERY_ENRICHMENT_VETTING_MATCHING.md)
- [Automated Discovery Service](podcast_outreach/services/discovery/automated_discovery_service.py)
- [Campaign Schema](podcast_outreach/database/schema.py)

## API Integration

Keyword expansion runs automatically but can be monitored via:

### Check Expansion Eligibility

```http
GET /api/campaigns/{campaign_id}/expansion-check
```

**Response**:
```json
{
  "should_expand": true,
  "reason": "All 20 keywords discovered, 35 matches remaining",
  "expansion_count": 2,
  "remaining_matches": 35,
  "keywords_count": 20,
  "discovered_count": 20
}
```

### Manually Trigger Expansion (Admin Only)

```http
POST /api/admin/campaigns/{campaign_id}/expand-keywords
```

**Response**:
```json
{
  "success": true,
  "keywords_added": 15,
  "expansion_round": 3,
  "new_keywords": ["leadership", "executive coaching", ...]
}
```

## Summary

The Keyword Expansion System ensures campaigns never run out of discovery opportunities. By intelligently generating new keywords based on campaign context and success patterns, it maximizes the value of each user's match quota while maintaining quality and relevance.

**Key Metrics**:
- ✅ Up to 5 expansion rounds per campaign
- ✅ 15 new keywords per round (75 total possible)
- ✅ ~$0.0001 cost per expansion
- ✅ Fully automated, no manual intervention
- ✅ Quality-filtered and duplicate-free
- ✅ Respects all user quotas and limits
