# AI Cost Tracking - Complete Usage Guide

**Date:** 2025-10-23
**Purpose:** Comprehensive guide for tracking AI costs from discovery to pitching

---

## Overview

The PGL system tracks AI costs across all workflows:
- **Discovery**: Keyword expansion, podcast description generation
- **Vetting**: Match scoring, qualitative assessment
- **Pitching**: Subject line + body generation
- **Enrichment**: Host enrichment, transcription, media kit generation

All costs are tracked in the `ai_usage_logs` table and linked via:
- `related_campaign_id` - Campaign UUID
- `related_media_id` - Podcast/Media ID
- `related_pitch_gen_id` - Pitch generation ID

---

## API Endpoints

### 1. Campaign Cost Breakdown (NEW! ⭐)

**Endpoint:** `GET /ai-usage/campaign/{campaign_id}`

**Description:** Get complete end-to-end AI cost breakdown for a campaign from discovery through pitching.

**Query Parameters:**
- `campaign_id` (required, UUID) - Campaign UUID
- `start_date` (optional, YYYY-MM-DD) - Filter by start date
- `end_date` (optional, YYYY-MM-DD) - Filter by end date

**Example Request:**
```bash
GET /ai-usage/campaign/abc-123-def-456?start_date=2025-01-01&end_date=2025-01-31
```

**Example Response:**
```json
{
  "campaign_id": "abc-123-def-456",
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
    "vetting": {
      "total_cost": 5.123456,
      "total_calls": 100,
      "total_tokens": 40000,
      "workflows": [...]
    },
    "pitching": {
      "total_cost": 4.987655,
      "total_calls": 25,
      "total_tokens": 35000,
      "workflows": [...]
    },
    "enrichment": {
      "total_cost": 0.0,
      "total_calls": 0,
      "total_tokens": 0,
      "workflows": []
    },
    "other": {
      "total_cost": 0.0,
      "total_calls": 0,
      "total_tokens": 0,
      "workflows": []
    }
  },
  "workflow_details": [
    {
      "workflow": "determine_fit_qualitative",
      "calls": 100,
      "total_cost": 5.123456,
      "total_tokens": 40000,
      "tokens_in": 30000,
      "tokens_out": 10000,
      "avg_cost_per_call": 0.051234,
      "avg_execution_time": 3.5
    },
    ...
  ],
  "metrics": {
    "unique_podcasts_processed": 50,
    "pitches_generated": 25,
    "pitches_sent": 20,
    "avg_cost_per_podcast": 0.249135,
    "avg_cost_per_pitch_generation_only": 0.199506,
    "avg_cost_per_pitch_end_to_end": 0.622567,
    "avg_cost_per_sent_pitch": 0.622567,
    "total_ai_calls": 175,
    "total_tokens_used": 100000
  },
  "date_range": {
    "start_date": "2025-01-01",
    "end_date": "2025-01-31"
  }
}
```

**Access:** Admin only

---

### 2. General AI Usage Statistics

**Endpoint:** `GET /ai-usage/`

**Query Parameters:**
- `start_date` (optional, YYYY-MM-DD)
- `end_date` (optional, YYYY-MM-DD)
- `group_by` (default: "model") - Field to group by: 'model', 'workflow', 'endpoint', 'related_pitch_gen_id', 'related_campaign_id', or 'related_media_id'
- `format` (default: "json") - Output format: 'json', 'text', or 'csv'

**Example:**
```bash
GET /ai-usage/?start_date=2025-01-01&end_date=2025-01-31&group_by=workflow
```

---

### 3. Pitch Generation Cost

**Endpoint:** `GET /ai-usage/cost/{pitch_gen_id}`

**Description:** Get AI cost for a specific pitch generation.

**Example:**
```bash
GET /ai-usage/cost/123
```

---

### 4. Pitch Cost Dashboard (HTML)

**Endpoint:** `GET /ai-usage/cost-dashboard/{pitch_gen_id}`

**Description:** Renders an HTML dashboard with cost details.

---

## 📊 Understanding Cost Metrics

The API returns multiple cost metrics to help you understand spending at different levels:

### **1. Cost per Podcast** (`avg_cost_per_podcast`)
**Formula:** `total_ai_cost / unique_podcasts_processed`

**What it measures:** Average AI cost to process one podcast through all workflows (discovery, vetting, pitching).

**Use for:**
- Comparing campaign efficiency
- Budgeting for new campaigns
- Understanding total cost per target

**Example:** $0.249 per podcast

---

### **2. Cost per Pitch Generation Only** (`avg_cost_per_pitch_generation_only`)
**Formula:** `pitching_stage_cost / pitches_generated`

**What it measures:** Average cost to generate the pitch content (subject + body) only.

**Use for:**
- Optimizing pitch generation
- Comparing different AI models
- Monitoring pitch generation efficiency

**Example:** $0.010 per pitch (just the generation)

---

### **3. Cost per Pitch End-to-End** (`avg_cost_per_pitch_end_to_end`) ⭐ **MOST USEFUL**
**Formula:** `total_ai_cost / pitches_sent`

**What it measures:** True total AI cost per pitch sent, including:
- Discovery (finding the podcast)
- Vetting (scoring/qualifying the match)
- Enrichment (gathering data)
- Pitch generation (creating the pitch)

**Use for:**
- **True ROI calculation** - This is the real cost per outreach
- Budget forecasting
- Pricing decisions
- Client billing calculations

**Example:** $0.622 per pitch (discovery + vetting + generation)

---

### **4. Pitches Sent vs Pitches Generated**

**Important distinction:**
- **`pitches_generated`**: Count of pitch_gen_id records (AI generations)
- **`pitches_sent`**: Count of pitches actually sent (from `pitches` table where `send_ts IS NOT NULL`)

Not all generated pitches get sent (some may be rejected in review).

---

### **Cost Metric Comparison Example**

For a campaign that:
- Discovered 50 podcasts
- Generated 60 pitches
- Sent 45 pitches
- Total AI cost: $28.00

**Metrics would be:**
```json
{
  "avg_cost_per_podcast": 0.56,           // $28 / 50 podcasts
  "avg_cost_per_pitch_generation_only": 0.10,  // $6 / 60 (pitch gen cost only)
  "avg_cost_per_pitch_end_to_end": 0.622      // $28 / 45 (TRUE COST)
}
```

**Why end-to-end cost is higher:**
- Includes discovery cost ($10)
- Includes vetting cost ($12)
- Includes pitch generation ($6)
- Divided by fewer pitches (45 sent vs 60 generated)

---

## Python Usage Examples

### Get Campaign Cost Breakdown

```python
from podcast_outreach.database.queries import ai_usage as ai_usage_queries
import uuid
from datetime import date

# Get full campaign cost breakdown
campaign_id = uuid.UUID("abc-123-def-456")
breakdown = await ai_usage_queries.get_campaign_cost_breakdown(
    campaign_id=campaign_id,
    start_date=date(2025, 1, 1),
    end_date=date(2025, 1, 31)
)

print(f"Total AI Cost: ${breakdown['total_ai_cost']:.2f}")
print(f"Discovery Cost: ${breakdown['cost_breakdown']['discovery']['total_cost']:.2f}")
print(f"Vetting Cost: ${breakdown['cost_breakdown']['vetting']['total_cost']:.2f}")
print(f"Pitching Cost: ${breakdown['cost_breakdown']['pitching']['total_cost']:.2f}")
print(f"Avg Cost per Podcast: ${breakdown['metrics']['avg_cost_per_podcast']:.4f}")
print(f"Avg Cost per Pitch: ${breakdown['metrics']['avg_cost_per_pitch']:.4f}")
```

### Using the Tracker Service

```python
from podcast_outreach.services.ai.tracker import tracker
import uuid

# Get campaign cost breakdown via tracker
campaign_id = uuid.UUID("abc-123-def-456")
breakdown = await tracker.get_campaign_cost_breakdown(
    campaign_id=campaign_id,
    start_date="2025-01-01",
    end_date="2025-01-31"
)
```

### Calculate Average Cost Per Client

```python
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import ai_usage as ai_usage_queries

async def get_client_total_ai_cost(person_id: int):
    """Calculate total AI cost for all of a client's campaigns."""

    # Get all campaigns for this client
    campaigns = await campaign_queries.get_campaigns_by_person_id(person_id)

    total_cost = 0
    total_podcasts = 0
    total_pitches = 0

    for campaign in campaigns:
        breakdown = await ai_usage_queries.get_campaign_cost_breakdown(
            campaign_id=campaign['campaign_id']
        )
        total_cost += breakdown['total_ai_cost']
        total_podcasts += breakdown['metrics']['unique_podcasts_processed']
        total_pitches += breakdown['metrics']['pitches_generated']

    return {
        'total_ai_cost': total_cost,
        'total_campaigns': len(campaigns),
        'total_podcasts_processed': total_podcasts,
        'total_pitches_generated': total_pitches,
        'avg_cost_per_campaign': total_cost / len(campaigns) if campaigns else 0,
        'avg_cost_per_podcast': total_cost / total_podcasts if total_podcasts > 0 else 0,
        'avg_cost_per_pitch': total_cost / total_pitches if total_pitches > 0 else 0
    }
```

---

## Workflow Categories

The system automatically categorizes workflows into these stages:

### Discovery Workflows
- `external_discovery_query_analysis`
- `podcast_description_generation`
- `podcast_info_discovery`
- `keyword_expansion`
- `ai_description_generation`

### Vetting Workflows
- `determine_fit_qualitative`
- `vetting_score`
- `match_scoring`
- `episode_analysis`

### Pitching Workflows
- `pitch_generation_body`
- `pitch_generation_subject`
- `pitch_generation`
- `followup_generation`

### Enrichment Workflows
- `host_name_enrichment`
- `guest_enrichment`
- `episode_transcription`
- `media_kit_generation`

---

## Database Schema

### `ai_usage_logs` Table Structure

```sql
CREATE TABLE ai_usage_logs (
    log_id SERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    workflow TEXT NOT NULL,
    model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    cost NUMERIC(10, 6) NOT NULL,
    execution_time_sec NUMERIC(10, 3),
    endpoint TEXT,
    related_pitch_gen_id INTEGER REFERENCES pitch_generations(pitch_gen_id),
    related_campaign_id UUID REFERENCES campaigns(campaign_id),
    related_media_id INTEGER REFERENCES media(media_id)
);
```

**Key Indexes:**
- `idx_ai_usage_logs_workflow` - Fast filtering by workflow
- `idx_ai_usage_logs_campaign_id` - Fast campaign cost queries
- `idx_ai_usage_logs_pitch_gen_id` - Fast pitch cost queries
- `idx_ai_usage_logs_timestamp` - Fast date range queries

---

## Cost Calculation

Costs are calculated based on token usage and model pricing:

```python
input_cost = (tokens_in / 1000) * model_rates['input']
output_cost = (tokens_out / 1000) * model_rates['output']
total_cost = input_cost + output_cost
```

**Model Pricing (per 1K tokens):**
- Claude 3.5 Sonnet: $0.003 input, $0.015 output
- Claude 3.5 Haiku: $0.00025 input, $0.00125 output
- GPT-4o: $0.0025 input, $0.010 output
- Gemini 2.5 Flash: $0.0003 input, $0.0025 output

---

## Bug Fix: removed_match_suggestion_id

**Fixed:** `scorer.py:280` was attempting to pass `related_match_suggestion_id` to `ai_tracker.log_usage()`, but this column doesn't exist in the `ai_usage_logs` table.

**Solution:** Removed the invalid parameter. Vetting costs are now tracked via `related_campaign_id` and `related_media_id`, which is sufficient for all reporting needs.

---

## Common Use Cases

### 1. Monitor Campaign ROI
```python
# Get cost per successful placement
breakdown = await get_campaign_cost_breakdown(campaign_id)
placements = await get_campaign_placements(campaign_id)
cost_per_placement = breakdown['total_ai_cost'] / len(placements)
```

### 2. Compare Campaign Efficiency
```python
# Compare cost efficiency across campaigns
campaign_ids = [uuid1, uuid2, uuid3]
for campaign_id in campaign_ids:
    breakdown = await get_campaign_cost_breakdown(campaign_id)
    print(f"Campaign {campaign_id}: ${breakdown['metrics']['avg_cost_per_pitch']:.4f} per pitch")
```

### 3. Budget Forecasting
```python
# Estimate cost for N pitches
avg_cost_per_pitch = 0.20  # From historical data
target_pitches = 100
estimated_cost = avg_cost_per_pitch * target_pitches
print(f"Estimated cost for {target_pitches} pitches: ${estimated_cost:.2f}")
```

---

## Notes

1. **External API Costs Not Tracked:** ListenNotes and Podscan API costs are not included in AI cost tracking. Only AI model (Claude, GPT, Gemini) costs are tracked.

2. **Real-time Tracking:** All costs are logged in real-time as AI operations complete.

3. **Backup System:** Costs are also backed up to local CSV files and Google Drive (configurable).

4. **Admin-Only Access:** All AI cost endpoints require admin authentication.

5. **Performance:** Queries are optimized with indexes on campaign_id, workflow, and timestamp fields.

---

## Support

For questions or issues with AI cost tracking:
- Check logs in `ai_usage_logs` table
- Review `podcast_outreach/services/ai/tracker.py` for logging implementation
- Review `podcast_outreach/database/queries/ai_usage.py` for query functions
