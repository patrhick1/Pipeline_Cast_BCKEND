# Host Enrichment System Documentation

## Overview

The new host enrichment system uses **structured AI output with Pydantic models** instead of regex patterns to accurately extract podcast host names. This ensures we get real human names instead of podcast titles or incorrect matches from web searches.

## Architecture Components

### 1. Pydantic Models for Structured Output

```python
class HostInfo(BaseModel):
    """Information about a podcast host."""
    full_name: str = Field(description="Full name of the host (first and last name)")
    confidence: float = Field(description="Confidence level (0.0 to 1.0) that this is correct", ge=0.0, le=1.0)
    source_evidence: str = Field(description="Brief text showing where this host name was found")

class HostExtraction(BaseModel):
    """Extracted host information from podcast content."""
    hosts: List[HostInfo] = Field(
        description="List of identified hosts. Empty if no hosts found.",
        default_factory=list
    )
    is_guest_format: bool = Field(
        description="True if this podcast primarily features guests rather than fixed hosts",
        default=False
    )
    extraction_notes: str = Field(
        description="Any notes about the extraction (e.g., why hosts couldn't be found)",
        default=""
    )
```

These models enforce structure on the AI's response, ensuring we get:
- Properly formatted host names
- Confidence scores for each host
- Evidence of where the name was found
- Metadata about the podcast format

### 2. Multi-Source Discovery Pipeline

The system checks sources in priority order (most reliable first):

```
1. AI Description (confidence multiplier: 0.95)
   ↓ If no hosts found
2. HTML-cleaned Description (confidence multiplier: 0.85)
   ↓ If no hosts found
3. Episode Transcripts (confidence multiplier: 0.90)
   ↓ If no hosts found
4. Tavily Web Search + AI Verification (confidence multiplier: 0.70)
```

## Detailed Process Flow

### Step 1: AI Description Analysis (Most Reliable)

```python
ai_description = media_data.get('ai_description')
if ai_description:
    extraction = await self._extract_hosts_with_ai(
        media_data['name'],
        ai_description,
        media_id,
        source_type='ai_description'
    )
```

The AI description is a pre-processed, clean summary of the podcast that often explicitly mentions hosts. This is the most reliable source because:
- It's already been analyzed and cleaned by AI
- It typically contains host information in a clear format
- It doesn't have HTML tags or formatting issues

### Step 2: HTML-Cleaned Description

If no hosts found in AI description:

```python
description = media_data.get('description')
if description:
    # Clean HTML from description
    clean_description = self._clean_html(description)
```

The HTML cleaning process:
1. Uses BeautifulSoup to parse HTML
2. Extracts plain text without tags
3. Removes extra whitespace

This is crucial because descriptions often contain HTML like:
```html
<p><strong>Hosts </strong><a href="...">Darko Mareš</a> and <a href="...">Edita Bandur</a>...</p>
```

### Step 3: Episode Transcript Analysis

If still no hosts found:

```python
episodes = await episode_queries.get_episodes_for_media_paginated(
    media_id, offset=0, limit=2  # Check first 2 episodes
)
# Combine first 500 chars of each transcript
combined_content = ""
for episode in episodes:
    if episode.get('transcript_summary'):
        combined_content += episode['transcript_summary'][:500] + "\n\n"
```

Transcripts often contain host introductions like "Hi, I'm John Smith" at the beginning.

### Step 4: Tavily Web Search with AI Verification

As a last resort:

```python
search_query = f'"{podcast_name}" podcast "hosted by" OR "host" -guest'
result = await async_tavily_search(...)

# CRITICAL: We don't use regex on Tavily results!
# Instead, we pass it to AI for verification
return await self._extract_hosts_with_ai(
    podcast_name,
    result['answer'],
    media_id,
    source_type='tavily'
)
```

**Why this is important**: Tavily might return information about a different podcast with a similar name (like finding "Willa Zhou" for a different "Seen & Heard" podcast). The AI verification ensures we only extract hosts that match the context.

## The AI Extraction Process

### Prompt Engineering

The prompt is carefully designed to avoid common mistakes:

```python
prompt_template = """
You are an expert at identifying podcast hosts from descriptions and content.

Analyze the following podcast information and extract ONLY the regular hosts (not guests).

{user_query}

Instructions:
1. Extract ONLY regular/permanent hosts, NOT guests or interviewees
2. For each host, provide their full name (first and last name if available)
3. Assess your confidence in each identification (0.0 to 1.0)
4. Include a brief quote showing where you found each host's name
5. If this is primarily a guest-interview format show, set is_guest_format to true
6. If no clear host names are found, return an empty hosts list
7. Do NOT return generic terms like "The Host" or podcast names as host names
8. Be very careful to distinguish between the podcast name and actual human host names

{format_instructions}
"""
```

Key instructions that prevent errors:
- **"ONLY regular/permanent hosts, NOT guests"** - Prevents extracting interviewee names
- **"Do NOT return generic terms"** - Prevents "The Host", "Leaders Podcast" type errors
- **"distinguish between the podcast name and actual human host names"** - Prevents returning "The Ecommerce Roadmap" as a host name

### Structured Output via Gemini

```python
result = await self.gemini_service.get_structured_data(
    prompt_template_str=prompt_template,
    user_query=user_query,
    output_model=HostExtraction,  # Pydantic model
    temperature=0.1,  # Low temperature for consistency
    workflow="host_extraction",
    related_media_id=media_id
)
```

The Gemini service uses LangChain's `PydanticOutputParser` to:
1. Generate format instructions from the Pydantic model
2. Parse the AI's response into the structured format
3. Validate the response against the model schema

### Post-Processing Validation

After getting the AI's response, we filter out obviously wrong names:

```python
filtered_hosts = []
for host in result.hosts:
    name_parts = host.full_name.split()
    if (
        len(name_parts) >= 2 and len(name_parts) <= 4 and  # Real names are 2-4 words
        not any(word.lower() in ['podcast', 'show', 'the', 'between', 'with']
               for word in name_parts) and  # Filter out podcast-related words
        host.full_name.lower() not in [podcast_name.lower(), 'unknown', 'host']  # Not the podcast name
    ):
        filtered_hosts.append(host)
```

## Confidence Scoring System

### Two-Level Confidence

1. **AI Confidence**: Each host gets a confidence score (0.0-1.0) from the AI based on how clearly they were identified
2. **Source Confidence Multiplier**: Applied based on the reliability of the source

```python
source_confidence_map = {
    'ai_description': 0.95,  # Most reliable
    'transcript': 0.9,       # Very reliable (actual spoken words)
    'description': 0.85,      # Reliable but may have parsing issues
    'tavily': 0.7,           # Less reliable (might be wrong podcast)
}

# Final confidence calculation
final_confidence = ai_confidence * source_multiplier
```

### Overall Confidence

The system takes the maximum confidence among all discovered hosts:

```python
overall_confidence = max(confidence_scores.values()) if confidence_scores else 0.5
```

This overall confidence must be **≥ 0.8** for the media to proceed to vetting.

## Database Integration

### Finding Media to Enrich

```sql
SELECT DISTINCT m.media_id, m.name, m.description, m.ai_description, ...
FROM media m
JOIN campaign_media_discoveries cmd ON m.media_id = cmd.media_id
WHERE cmd.enrichment_status = 'completed'
AND cmd.vetting_status = 'pending'
AND m.ai_description IS NOT NULL
AND (
    m.host_names IS NULL
    OR array_length(m.host_names, 1) = 0
    OR m.host_names_confidence IS NULL
    OR m.host_names_confidence < 0.8
)
```

This query finds media that:
- Have completed enrichment
- Are waiting for vetting
- Have AI descriptions (required for vetting)
- Either lack host names or have low confidence scores

### Storing Results

```sql
UPDATE media
SET host_names = $1,  -- Array of host names
    host_names_confidence = $2,  -- Overall confidence score
    host_names_discovery_confidence = $3::jsonb,  -- Per-host confidence
    host_names_discovery_sources = $4::jsonb,  -- Sources used
    host_names_last_verified = NOW(),
    updated_at = NOW()
WHERE media_id = $5
```

### Database Fields Used

| Field | Type | Description |
|-------|------|-------------|
| `host_names` | `text[]` | Array of host names |
| `host_names_confidence` | `float` | Overall confidence score (0.0-1.0) |
| `host_names_discovery_confidence` | `jsonb` | Per-host confidence scores |
| `host_names_discovery_sources` | `jsonb` | Array of sources used |
| `host_names_last_verified` | `timestamp` | Last verification timestamp |

## Integration Points

### 1. Automated Pre-Vetting Enrichment

In `EnhancedVettingOrchestrator`:

```python
async def run_vetting_pipeline(self, batch_size: int = 50):
    # First, enrich any missing host names
    enrichment_results = await self.host_enricher.enrich_hosts_for_vetting_queue(limit=batch_size)

    # Then proceed with vetting
    discoveries_to_vet = await cmd_queries.acquire_vetting_work_batch(limit=batch_size)
```

### 2. Manual Enrichment Script

```bash
# Basic usage
python podcast_outreach/scripts/enrich_host_names.py --limit 50

# With confidence score fixing
python podcast_outreach/scripts/enrich_host_names.py --fix-confidence --limit 50

# Skip confirmation prompt
python podcast_outreach/scripts/enrich_host_names.py --limit 50 --yes
```

### 3. Standalone Re-enrichment Script

```bash
# Re-enrich media without host names
python reenrich_host_names.py --limit 50

# Also fix confidence scores
python reenrich_host_names.py --fix-confidence --limit 50
```

### 4. Scheduled Task

The vetting pipeline runs every 15 minutes via `TaskScheduler`, automatically triggering host enrichment.

## Success Metrics

From our testing:
- **90% success rate** in finding host names
- **Correct identification** of complex cases like "Darko Mareš" and "Edita Bandur"
- **Avoidance of false positives** like "Leaders Podcast" or "The Ecommerce Roadmap"
- **High confidence scores** (0.85-0.95) for clear identifications
- **23.8% of pending items** became ready for vetting after enrichment

## Key Advantages Over Old System

| Old System (Regex) | New System (AI + Pydantic) |
|--------------------|----------------------------|
| Complex regex patterns | Structured AI prompts |
| Breaks with format changes | Adapts to various formats |
| Can't understand context | Context-aware extraction |
| Extracts wrong names from similar podcasts | Verifies names match the specific podcast |
| No confidence scoring | Quantified confidence levels |
| Fails on HTML content | Properly cleans HTML |
| Returns podcast names as hosts | Filters out non-human names |

## Performance Optimization

### Current Settings (as of latest update)

- **Batch Size**: 50 items per run
- **Processing Rate**: 200 vettings per hour
- **Host Enrichment**: Processes up to 50 items before each vetting batch
- **Schedule**: Runs every 15 minutes
- **Estimated Time per Item**: ~10 seconds

### Cost Analysis

| Operation | Cost per Item | Cost per Batch (50) | Hourly Cost |
|-----------|---------------|---------------------|-------------|
| Host Extraction | ~$0.001 | ~$0.05 | ~$0.20 |
| Vetting Process | ~$0.01-0.013 | ~$0.50-0.65 | ~$2.00-2.60 |
| **Total** | ~$0.011-0.014 | ~$0.55-0.70 | ~$2.20-2.80 |

## Troubleshooting

### Common Issues

1. **No hosts found for guest-format podcasts**
   - This is expected behavior
   - The system correctly identifies these as `is_guest_format: true`

2. **Low confidence scores from Tavily**
   - Often indicates the search found a different podcast with a similar name
   - The AI verification step helps filter these out

3. **HTML in descriptions causing issues**
   - The `_clean_html()` method using BeautifulSoup handles this
   - Ensure BeautifulSoup4 is installed: `pip install beautifulsoup4`

### Monitoring

Check the logs for:
```
enrichment.host_name_enricher - INFO - Enriched host names for [podcast_name]: Hosts: [names], Confidence: X.XX
enrichment.host_name_enricher - WARNING - No host names found for: [podcast_name]
```

## File Locations

- **Main Service**: `/podcast_outreach/services/enrichment/host_name_enricher.py`
- **Integration**: `/podcast_outreach/services/matches/enhanced_vetting_orchestrator.py`
- **Manual Script**: `/podcast_outreach/scripts/enrich_host_names.py`
- **Re-enrichment**: `/reenrich_host_names.py`
- **Database Queries**: `/podcast_outreach/database/queries/campaign_media_discoveries.py`

## Example Usage

### Python Integration

```python
from podcast_outreach.services.enrichment.host_name_enricher import HostNameEnricher

# Initialize the enricher
enricher = HostNameEnricher()

# Enrich hosts for vetting queue
results = await enricher.enrich_hosts_for_vetting_queue(limit=50)

print(f"Processed: {results['total']}")
print(f"Enriched: {results['enriched']}")
print(f"Failed: {results['failed']}")
```

### SQL Query to Check Results

```sql
-- Check media with successfully enriched host names
SELECT
    media_id,
    name,
    host_names,
    host_names_confidence,
    host_names_discovery_sources
FROM media
WHERE host_names IS NOT NULL
AND host_names_confidence >= 0.8
ORDER BY host_names_last_verified DESC
LIMIT 10;

-- Check media still needing enrichment
SELECT COUNT(*) as needs_enrichment
FROM media m
JOIN campaign_media_discoveries cmd ON m.media_id = cmd.media_id
WHERE cmd.enrichment_status = 'completed'
AND cmd.vetting_status = 'pending'
AND (m.host_names_confidence IS NULL OR m.host_names_confidence < 0.8);
```