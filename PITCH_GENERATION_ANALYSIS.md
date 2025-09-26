# Pitch Generation Analysis & Quality Improvement Project

## 🎯 Project Goal

To analyze and improve the quality of AI-generated podcast pitch emails by:
1. Learning from 116 successful pitches that actually landed clients on podcasts (from Airtable)
2. Creating a scoring rubric based on what actually works
3. Testing current system templates against this rubric
4. Identifying why current templates are underperforming
5. Providing data-driven recommendations for improvement

**Current Status:** System templates are scoring 48.3/100 average (passing score: 80/100)

---

## 📊 Key Findings

### What Makes Successful Pitches Work
Based on analysis of 116 successful pitches from Airtable:

1. **Personalization (25% weight)**
   - 100% address host by name
   - 31% reference specific episodes
   - 94% demonstrate show understanding
   - Personal connection phrases ("resonated with", "fascinated by")

2. **Value Proposition (30% weight)**
   - Clear guest credentials
   - 2-3 specific topic suggestions
   - Explicit audience benefit
   - Actionable content promises

3. **Structure (20% weight)**
   - Optimal length: 250-350 words
   - 8-10 paragraphs
   - Bullet points for topics
   - Clear, readable sentences

4. **Professional Tone (15% weight)**
   - Warm but professional greeting
   - Shows alignment with show mission
   - Respectful, non-pushy

5. **Call to Action (10% weight)**
   - Clear ask for guest appearance
   - Shows flexibility
   - Offers next steps

### Current System Problems

1. **Template Variable Issues**
   - Missing variables: `{ai_summary_of_best_episode}`, `{client_bio_summary}`
   - Empty data: social media stats, previous appearances
   - Wrong variable names not matching database fields

2. **Prompt Engineering Issues**
   - Templates dump raw bio text instead of using it as context
   - Claude sees unfilled placeholders and refuses to generate proper pitches
   - Not instructing Claude to write FROM the client's perspective

3. **Database Integration Issues**
   - Not fetching actual client name from `people.full_name`
   - Episode summaries not properly mapped
   - Media kit data not fully utilized

---

## 🛠️ Scripts Created

### 1. **fetch_airtable_pitches.py**
**Purpose:** Extract successful pitches from Airtable for analysis
- Fetches from Campaign Manager table, "Best Pitches" view
- Extracted 116 pitch emails that successfully landed clients on podcasts
- Saves to: `airtable_exports/pitch_emails_[timestamp].txt`

### 2. **analyze_successful_pitches.py**
**Purpose:** Analyze patterns in successful pitches and create quality rubric
- Analyzes structure, personalization, value proposition patterns
- Generates weighted scoring rubric based on success patterns
- Creates JSON rubric for automated scoring
- Output: `pitch_quality_rubric_[timestamp].json`

### 3. **pitch_scorer.py** (Regex-based - Deprecated)
**Purpose:** Initial attempt at scoring using regex patterns
- Problem: Too rigid, doesn't understand natural language variations
- Replaced by AI-powered scorer

### 4. **ai_pitch_scorer.py**
**Purpose:** Uses Claude 3.5 Sonnet to intelligently score pitches
- Natural language understanding instead of rigid patterns
- Scores against the rubric with human-like judgment
- Provides detailed feedback on each dimension
- More accurate assessment of pitch quality

### 5. **test_ai_pitches.py**
**Purpose:** Test system templates and score them
- Tests 3 templates: `ai_pitch_smart_v2`, `ai_pitch_quick_v2`, `ai_pitch_authority_v2`
- Uses real approved match data from database
- Generates pitches using system's PitchGeneratorService
- Scores using AI scorer
- Saves full pitches and scores
- Output: `generated_pitch_[template]_[timestamp].txt`

### 6. **debug_pitch_prompts.py**
**Purpose:** Debug what's actually being sent to Claude
- Shows all available context variables
- Identifies missing/empty placeholders
- Displays the final prompt after template filling
- Critical for understanding why pitches fail
- Output: `debug_prompt_[template]_[timestamp].txt`

### 7. **compare_system_pitches.py** (Unused)
**Purpose:** Compare mail merge templates vs AI templates
- Intended for testing both free and premium user templates
- Not fully utilized in analysis

---

## 📁 Output Files

### Analysis Reports
- `pitch_emails_[timestamp].txt` - Raw successful pitches from Airtable
- `pitch_quality_rubric_[timestamp].json` - Scoring rubric based on successful pitches
- `pitch_analysis_report_[timestamp].txt` - Human-readable analysis report

### Test Results
- `ai_template_scores_[timestamp].json` - Test results with scores
- `ai_template_scores_[timestamp].txt` - Human-readable score report
- `generated_pitch_[template]_[timestamp].txt` - Full generated pitches

### Debug Files
- `debug_prompt_[template]_[timestamp].txt` - Exact prompts sent to Claude
- Shows variable mapping and placeholder issues

---

## 🔴 Critical Issues Found

### 1. Variable Mapping Problems
```
❌ {ai_summary_of_best_episode} -> Not in context
❌ {client_bio_summary} -> Not in context
❌ {client_name} -> Using campaign name instead of people.full_name
```

### 2. Template Instructions Problem
Current template tells Claude to "Write as {client_name}" but then includes:
```
Expertise: {client_bio_summary}
```
Result: Claude dumps the entire bio text verbatim instead of using it as context.

### 3. Empty Data Fields
- `previous_appearances` - Always empty
- `social_media_stats` - Always empty
These create broken sections in the prompt

---

## ✅ Recommended Fixes

### 1. Fix Variable Names in Templates
```python
# Replace in templates:
{ai_summary_of_best_episode} → {episode_summary}
{client_bio_summary} → Use first 500 chars of {campaign_bio}
{client_name} → Fetch from people.full_name
```

### 2. Rewrite Template Instructions
Instead of:
```
Write a pitch as {client_name}...
Expertise: {client_bio_summary}
```

Use:
```
You are {client_name}. Using this background:
{client_bio_summary}

Write a first-person pitch that...
```

### 3. Handle Empty Fields Gracefully
```python
# In template processing:
if not previous_appearances:
    # Don't include "Media Credibility:" section
if not social_media_stats:
    # Don't include "Social Proof:" section
```

### 4. Add Required Personalization Elements
Every template MUST include:
- Host name in greeting
- Specific episode reference
- Show understanding demonstration
- 2-3 bullet pointed topics
- Clear value to audience

---

## 📈 Success Metrics

### Current Performance
- **ai_pitch_smart_v2**: 65/100 ❌
- **ai_pitch_quick_v2**: 15/100 ❌
- **ai_pitch_authority_v2**: 65/100 ❌
- **Average**: 48.3/100 (Passing: 80/100)

### Target Performance
- All templates scoring 80+ (passing)
- At least one template scoring 90+ (excellent)
- Proper personalization in all pitches
- No template placeholders in output

---

## 🚀 Next Steps

1. **Update pitch templates** with correct variable names
2. **Rewrite template prompts** to properly instruct Claude
3. **Update PitchGeneratorService** to fetch client name from people table
4. **Add fallbacks** for empty data fields
5. **Re-test** with fixed templates
6. **Deploy** improved templates to production

---

## 📝 Lessons Learned

1. **Successful pitches are highly personalized** - Generic templates don't work
2. **Episode references matter** - Shows genuine interest
3. **Structure is crucial** - Bullet points and clear organization improve readability
4. **Less is more** - 250-350 words is optimal, not longer
5. **Soft CTAs work better** - "Would you be interested" vs pushy sales
6. **Variable names must match database** - Always verify before deploying
7. **AI scoring > Regex patterns** - Natural language understanding is essential

---

## 🔗 Related Documentation

- [API Documentation](API_DOCUMENTATION.md) - System API endpoints
- [Database Schema](podcast_outreach/database/schema.py) - Database structure
- [Pitch Templates](podcast_outreach/database/queries/pitch_templates.py) - Template queries
- [Generator Service](podcast_outreach/services/pitches/generator.py) - Pitch generation logic

---

*Generated: 2025-09-25*
*Purpose: Document pitch quality improvement analysis project*
*Status: Analysis complete, implementation pending*