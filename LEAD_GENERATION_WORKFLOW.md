# Lead Generation Workflow

Complete workflow for generating and enriching podcast guest leads for PGL.

## Overview

This workflow processes podcast episode data to create a clean, deduplicated, and enriched lead list of potential clients.

## Scripts

### 1. `deduplicate_guest_leads.py`
**Purpose:** Create deduplicated guest list from episode data

**Input:** `best_pitches_episodes_database.xlsx` (Episodes sheet)

**Output:** `deduplicated_guests_lead_list.xlsx` with 2 sheets:
- **Deduplicated_Guests**: Unique guests (9,953 from 12,042 episodes)
- **Podcast**: RSS feed mappings for podcasts

**Key Features:**
- Expands multi-guest rows (comma-separated) into individual records
- Deduplicates by normalized `name + company`
- Keeps first episode URL (most recent)
- Adds empty `episode_description` column for next step

**Columns in Output:**
- `guest_name`, `guest_company`, `guest_title`
- `guest_linkedin_url`, `guest_email`, `guest_website`
- `num_appearances`, `podcast_name`, `episode_title`
- `episode_url`, `episode_description`

**Run:**
```bash
venv/Scripts/python.exe deduplicate_guest_leads.py
```

---

### 2. `update_deduplicated_episode_descriptions.py`
**Purpose:** Fetch episode descriptions for enrichment context

**Input:** `deduplicated_guests_lead_list.xlsx`

**Output:** Same file with `episode_description` column populated

**Data Sources:**
- **ListenNotes API** for ListenNotes URLs
- **RSS Feed Parsing** for other URLs (using Podcast sheet mappings)

**Features:**
- Caches RSS episodes by podcast to minimize fetches
- Matches episodes by URL
- Only processes rows with empty descriptions
- Incremental (can be re-run safely)

**Run:**
```bash
venv/Scripts/python.exe update_deduplicated_episode_descriptions.py
```

**Note:** Currently running in background. Check progress in logs.

---

### 3. `enrich_deduplicated_guests.py`
**Purpose:** Enrich guest data using People Data Labs API

**Input:** `deduplicated_guests_lead_list.xlsx`

**Output:** Same file with enriched data in:
- `guest_email` (if missing)
- `guest_linkedin_url` (if missing)
- `company_size` (new column)

**API:** People Data Labs (PDL)
- API Key: Loaded from `.env` (`PDL_API_KEY`)
- Rate limit: 0.5s delay between requests
- Min likelihood: 2

**Match Parameters:**
- `name`: Guest full name (required)
- `company`: Guest company (optional, improves match rate)
- `profile`: LinkedIn URL (optional, for verification)

**Success Rate:** ~30% for guests without company names, higher with company

**Run:**
```bash
venv/Scripts/python.exe enrich_deduplicated_guests.py
```

**Cost Considerations:**
- ~9,953 guests need enrichment
- PDL charges per API call
- TEST_MODE currently disabled (processes all rows)

---

## Workflow Execution Order

```
┌─────────────────────────────────────────┐
│  1. Deduplicate Guest Leads             │
│  deduplicate_guest_leads.py             │
│  Input: best_pitches_episodes_database  │
│  Output: 9,953 unique guests            │
└──────────────┬──────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────┐
│  2. Fetch Episode Descriptions          │
│  update_deduplicated_episode_desc...py  │
│  Sources: ListenNotes API + RSS         │
│  Status: Currently running              │
└──────────────┬──────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────┐
│  3. Enrich Guest Data (PDL API)         │
│  enrich_deduplicated_guests.py          │
│  Adds: Email, LinkedIn, Company Size    │
│  Run after descriptions complete        │
└──────────────┬──────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────┐
│  4. Generate Pitches (Next Step)        │
│  Use enriched data + descriptions       │
│  for personalized outreach              │
└─────────────────────────────────────────┘
```

---

## Data Quality Stats

**Current State:**
- Total unique guests: 9,953
- Missing email: 9,313 (93.6%)
- Missing LinkedIn: 6,522 (65.5%)
- Missing company size: 9,953 (100% - new column)
- Missing episode descriptions: 9,908 (99.5% - being populated)

**After Enrichment (Estimated):**
- Email recovery: ~30-40% with PDL
- LinkedIn recovery: ~40-50% with PDL
- Company size: ~30-40% coverage

---

## Environment Variables Required

Add to `.env` file:
```
LISTEN_NOTES_API_KEY=your_key_here
PDL_API_KEY=your_key_here
```

---

## Notes

1. **Deduplication Logic:**
   - Uses `lowercase(name) + lowercase(company)` as unique key
   - Keeps first occurrence (most recent episode based on input order)
   - 3,145 duplicates removed (24% reduction)

2. **Episode URL Selection:**
   - First URL is kept (assumes most recent based on scraping order)
   - For guests on multiple podcasts, uses their first appearance

3. **PDL Enrichment:**
   - Works best when both name AND company are provided
   - LinkedIn URL helps verify correct person
   - Company size ranges: "1-10", "11-50", "51-200", etc.

4. **RSS Feed Caching:**
   - Fetches up to 100 episodes per podcast RSS
   - Caches in memory during script execution
   - Reduces redundant network requests

---

## Troubleshooting

**PDL 404 Errors:**
- Person not found in PDL database
- Try providing more context (company, LinkedIn)
- Common for less prominent individuals

**PDL 400 Errors:**
- Missing required data combination
- Occurs when only name provided without company/LinkedIn
- Expected for guests without company names

**RSS Parsing Failures:**
- Check Podcast sheet has correct RSS URLs
- Some feeds may require authentication
- Verify URL matches episode URL format

---

## Next Steps

After enrichment completes:
1. Review enriched data quality
2. Filter leads based on completeness (email + LinkedIn preferred)
3. Prepare for pitch generation using `generate_guest_pitches.py` (to be adapted)
4. Export high-quality leads for outreach campaigns
