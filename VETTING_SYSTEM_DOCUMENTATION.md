# AI Vetting System Documentation

## Overview
Our AI vetting system evaluates podcast opportunities for clients using a sophisticated multi-step process that focuses primarily on content alignment rather than vanity metrics. The system uses Gemini AI to dynamically generate criteria and score podcasts based on available data.

## Key Philosophy
- **Content Over Metrics**: Topic alignment is valued more than audience size
- **Graceful Degradation**: Missing data doesn't penalize scores
- **Generous Scoring**: We surface opportunities rather than being restrictive
- **Dynamic Criteria**: Each campaign gets custom vetting criteria

## The Vetting Pipeline

### Step 1: Client Profile Extraction
The system extracts comprehensive data from campaign questionnaire responses:

```python
# Data extracted from questionnaire:
- ideal_podcast_description
- expertise_topics[]
- suggested_topics[]
- key_messages[]
- audience_requirements{}
- media_preferences{}
- promotion_items[]
- social_proof{}
- content_themes[]
```

### Step 2: Dynamic Checklist Generation

#### Prompt for Criteria Generation
```
Based on the following comprehensive client profile, create a prioritized checklist of 7-10 specific, measurable criteria to evaluate potential podcasts. 

IMPORTANT: Focus primarily on CONTENT ALIGNMENT and TOPIC RELEVANCE rather than audience metrics, as most podcasts lack reliable audience data.

Client Profile:
{client_profile_details}

Create criteria that focus on:
1. Topic alignment with the client's expertise (MOST IMPORTANT - weight 5)
2. Content themes and discussion topics match (weight 4-5)
3. Target audience alignment based on content/description (weight 3-4)
4. Promotional opportunities and call-to-action allowance (weight 3)
5. Regular publishing schedule (if data available) (weight 2-3)
6. Professional presentation (based on description/titles) (weight 2)

AVOID or DE-EMPHASIZE criteria about:
- Specific download numbers (data rarely available)
- Social media follower counts (mostly missing)
- Ratings/reviews (sparse data)
- Publishing frequency metrics (0% availability)

Instead of "Must have 1000+ downloads", use "Shows signs of active audience engagement"
Instead of "High social media presence", use "Demonstrates professional online presence"

For each criterion, provide:
- A clear, specific criterion that can be evaluated from podcast description and episode titles
- Why it matters for this specific client
- A weight from 1 (least important) to 5 (most important)

Generate a JSON object that adheres to the VettingChecklist schema.
```

#### Example Generated Criteria
```json
{
  "checklist": [
    {
      "criterion": "Podcast discusses business automation, AI, or digital operations",
      "reasoning": "Directly aligns with client's core expertise areas",
      "weight": 5
    },
    {
      "criterion": "Content targets business owners, operators, or decision-makers",
      "reasoning": "Matches client's ideal audience profile",
      "weight": 4
    },
    {
      "criterion": "Shows evidence of regular publishing (recent episodes)",
      "reasoning": "Indicates active audience and ongoing opportunity",
      "weight": 3
    }
  ]
}
```

### Step 3: Evidence Gathering

#### Data Collected from Media Record
```python
# Podcast Overview
- name
- description
- ai_description (if available)
- category
- host_names[]
- audience_size (if available)
- listen_score (if available)
- twitter_followers, linkedin_followers (if available)
- quality_score (if available)
- publishing_frequency (if available)
- average_episode_length

# Recent Episodes Analysis (top 5)
- title
- publish_date
- episode_summary / ai_episode_summary
- episode_themes[]
- episode_keywords[]
- guest_info

# Aggregated Patterns
- Top recurring themes
- Top keywords
- Typical guest types
```

### Step 4: AI Scoring

#### Scoring Prompt
```
You are an expert podcast vetting analyst. Evaluate the following podcast based on the provided checklist and evidence, focusing primarily on CONTENT and TOPIC ALIGNMENT.

{checklist_and_evidence}

IMPORTANT SCORING GUIDELINES:
1. BE GENEROUS - We want to surface opportunities, not be overly restrictive
2. If audience metrics are missing (NULL), assume they're acceptable and focus on content
3. Use this ADJUSTED scoring scale:
   - 0-20: No alignment or completely wrong fit
   - 21-40: Limited alignment, major topic mismatch
   - 41-60: Moderate alignment, some good overlap but gaps exist
   - 61-75: Good alignment, solid topic match with minor gaps
   - 76-85: Strong alignment, excellent topic match
   - 86-95: Near-perfect alignment (reserve for exceptional matches)
   - 96-100: Perfect alignment (extremely rare, only for exact matches)

4. DEFAULT ASSUMPTIONS when data is missing:
   - If no audience size data → assume it's appropriate for the client
   - If no social media data → focus on content quality instead
   - If no ratings → evaluate based on description and episode titles
   - If no publishing frequency → check if they have recent episodes

5. TOPIC MATCHING is MOST important:
   - Strong topic match alone should score 70-85
   - Even partial topic overlap should score 50-70
   - Give extra points for conceptual alignment, not just keyword matches

6. Be encouraging - if a podcast could potentially work, lean toward higher scores

Additionally, provide:
- A topic_match_analysis (100-150 words): Brief analysis of topic alignment with client's expertise
- A final_summary (80-110 words): Comprehensive assessment of overall fit explaining the score

Generate a JSON object that adheres to the VettingAnalysis schema.
```

### Step 5: Weighted Score Calculation

```python
def calculate_final_weighted_score(analysis, checklist):
    total_score = 0
    total_weight = 0
    
    for criterion in checklist:
        criterion_score = get_score_for_criterion(criterion)
        weight = criterion.weight  # 1-5
        
        total_score += criterion_score * weight
        total_weight += weight
    
    final_score = total_score / total_weight
    return round(final_score)
```

## Data Requirements

### Minimum Required Data
- **media.name**: Podcast name
- **media.description**: Podcast description
- **episodes**: At least some episode data for pattern analysis

### Optional but Valuable
- **media.ai_description**: Enhanced description from AI analysis
- **media.host_names[]**: List of host names
- **episodes.ai_episode_summary**: AI-generated episode summaries
- **episodes.episode_themes[]**: Extracted themes
- **episodes.episode_keywords[]**: Extracted keywords

### Data We DON'T Require (but use if available)
- audience_size (88% missing)
- listen_score (93% missing)
- social media metrics (96% missing)
- ratings (95% missing)
- publishing_frequency (100% missing)

## Scoring Outcomes

### Score Ranges and Meanings
- **86-100**: Exceptional match - Strong recommendation
- **76-85**: Excellent match - High priority opportunity  
- **61-75**: Good match - Worth pursuing
- **50-60**: Moderate match - Consider with adjustments
- **40-49**: Below average - Significant gaps
- **20-39**: Poor match - Major misalignment
- **0-19**: No fit - Wrong audience/topic entirely

### Quality Threshold
- **Scores ≥ 50**: Considered "quality matches" that count toward limits
- **Scores < 50**: Low-quality matches, may not be shown to clients

## Example Vetting Output

```json
{
  "vetting_score": 78,
  "vetting_reasoning": "This podcast demonstrates strong alignment with the client's expertise in business automation and AI. Recent episodes cover digital transformation, process optimization, and scaling strategies that directly match the client's talking points.",
  "topic_match_analysis": "The podcast consistently features discussions on operational efficiency, technology integration, and business scaling - all core areas for the client. Episode themes around AI adoption and automation challenges provide excellent opportunities to showcase the client's expertise. While the audience skews slightly more enterprise than the client's SMB focus, the content overlap is substantial.",
  "vetting_checklist": {
    "checklist": [...]
  },
  "vetting_criteria_scores": [
    {
      "criterion": "Podcast discusses business automation, AI, or digital operations",
      "score": 85,
      "justification": "Multiple recent episodes directly address AI implementation and automation strategies"
    },
    {
      "criterion": "Content targets business owners, operators, or decision-makers",
      "score": 75,
      "justification": "Guest list includes CEOs and operations leaders, indicating target audience alignment"
    }
  ],
  "client_expertise_matched": ["AI", "Automation", "Digital Operations", "Process Optimization"]
}
```

## Configuration Constants

### Source Confidence Weights (from HostConfidenceVerifier)
```python
SOURCE_CONFIDENCE_WEIGHTS = {
    "manual_entry": 1.0,           # Manually entered by user
    "rss_owner": 0.9,             # From RSS feed owner field
    "episode_transcript": 0.85,    # Extracted from transcripts
    "ai_analysis": 0.8,           # From AI episode analysis
    "podcast_description": 0.8,    # From description with AI
    "tavily_search": 0.75,        # From web search
    "llm_extraction": 0.65,       # From LLM without specific source
    "social_media": 0.5,          # From social profiles
}
```

## Troubleshooting Common Issues

### Low Scores Across the Board
- Check if ideal_podcast_description is too specific
- Verify expertise_topics are broad enough
- Consider if requirements are too restrictive

### No Scores Above 80
- This is normal! 80+ indicates exceptional alignment
- Most good matches score 60-75
- System is working as designed to identify truly great fits

### Inconsistent Scoring
- Ensure questionnaire data is complete
- Check for conflicting requirements in campaign setup
- Verify media records have basic description data

## Future Improvements

1. **Adaptive Weighting**: Adjust criterion weights based on client preferences
2. **Feedback Loop**: Learn from client approvals/rejections
3. **Industry Templates**: Pre-built criteria for common industries
4. **Enrichment Priority**: Focus enrichment on high-potential matches
5. **Confidence Scoring**: Add confidence intervals to scores

## API Endpoints

- **Vetting Pipeline Trigger**: `POST /api/vetting/run`
- **Get Vetting Results**: `GET /api/match-suggestions/{match_id}/vetting`
- **Manual Re-vetting**: `POST /api/match-suggestions/{match_id}/revet`

## Database Tables

### campaign_media_discoveries
- Stores vetting results and workflow status
- Fields: vetting_score, vetting_reasoning, vetting_criteria_met, topic_match_analysis

### match_suggestions  
- Stores approved matches with vetting data
- Fields: vetting_score, vetting_reasoning, vetting_checklist

## Monitoring & Metrics

Key metrics to track:
- Average vetting score by campaign
- Score distribution (should be bell curve around 50-60)
- Percentage of matches above quality threshold (50+)
- Time to vet per podcast
- Client approval rate by score range