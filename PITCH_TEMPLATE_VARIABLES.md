# Pitch Template Variables Reference

This document lists all available variables that can be used in pitch templates. Variables are inserted using double curly braces: `{{variable_name}}`

## Table of Contents
- [Podcast Information](#podcast-information)
- [Client Information](#client-information)
- [Pitch Details](#pitch-details)
- [Media Kit Structured Data](#media-kit-structured-data)
- [Context Awareness (Follow-ups)](#context-awareness-follow-ups)
- [Follow-up Specific Variables](#follow-up-specific-variables)
- [Legacy Compatibility Variables](#legacy-compatibility-variables)
- [Additional Placeholders](#additional-placeholders)

---

## Podcast Information

Variables related to the podcast being pitched to.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{podcast_name}}` | Name of the podcast | "The Tim Ferriss Show" |
| `{{host_name}}` | First host name from the podcast | "Tim Ferriss" (or "there" if no host name available) |
| `{{episode_title}}` | Title of the best matching episode | "How to Build Mental Toughness" |
| `{{episode_summary}}` | Original episode description/summary | "In this episode, we discuss..." |
| `{{ai_summary_of_best_episode}}` | AI-generated summary of the best matching episode | Concise 400-600 word summary |
| `{{latest_news_from_podcast}}` | Recent updates from the podcast | Currently empty - TODO feature |
| `{{podcast_category}}` | Category/genre of the podcast | "business", "technology", "health" |

---

## Client Information

Variables about the guest/client being pitched.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{client_name}}` | Full name of the client | "Sarah Johnson" |
| `{{client_bio_summary}}` | Full campaign bio (no truncation) | Complete bio from campaign |
| `{{client_key_talking_point_1}}` | First key talking point extracted from angles | "Digital transformation strategies" |
| `{{client_key_talking_point_2}}` | Second key talking point | "AI implementation in enterprise" |
| `{{client_key_talking_point_3}}` | Third key talking point | "Change management best practices" |

---

## Pitch Details

Variables for pitch customization and personalization.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{specific_pitch_angle}}` | AI-matched angle most relevant to the podcast | "discussing digital transformation in healthcare" |

---

## Media Kit Structured Data

Professional information from the client's media kit (if available).

| Variable | Description | Example |
|----------|-------------|---------|
| `{{key_achievements}}` | Formatted list of top 5 achievements | "• Published bestselling book\n• Featured in Forbes\n• Keynoted at TechCrunch" |
| `{{previous_appearances}}` | Top 3 previous podcast/media appearances | "• The Joe Rogan Experience\n• Harvard Business Review Podcast\n• TED Talk 2023" |
| `{{social_media_stats}}` | Social media follower counts | "• LinkedIn: 50,000 followers\n• Twitter: 25,000 followers\n• Instagram: 15,000 followers" |
| `{{structured_talking_points}}` | Pre-formatted talking points from media kit | "• AI ethics in healthcare\n• Patient data privacy\n• Future of telemedicine" |
| `{{testimonials}}` | Client testimonials section | Full testimonial text from media kit |
| `{{media_kit_url}}` | **NEW** - Public URL to client's media kit page | "https://www.podcastguestlaunch.com/media-kit/sarah-johnson-ai-expert" |

> **Note**: Media kit variables return empty strings if no media kit exists or is not public.

---

## Context Awareness (Follow-ups)

Variables for maintaining conversation context in follow-up emails.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{previous_context}}` | Summary of previous communication | "Previous email sent 3 days ago. Full content below." |
| `{{context_guidelines}}` | Instructions for follow-up behavior | "This is follow-up #1, scheduled 3 days after the previous email." |
| `{{previous_email}}` | Full content of the previous email in the sequence | Complete email body text |

> **Usage**: These are automatically populated for follow-up pitches and should guide tone/content.

---

## Follow-up Specific Variables

Numeric variables for follow-up email logic.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{days_since_last_email}}` | Number of days since last email | 3 (for initial pitch: 0) |
| `{{follow_up_number}}` | Which follow-up number this is | 1, 2, 3, etc. (for initial pitch: 0) |

> **Default Delays**: follow_up_1: 3 days, follow_up_2: 3 days, follow_up_3: 3 days, follow_up_breakup: 14 days

---

## Legacy Compatibility Variables

Maintained for backward compatibility with older templates.

| Variable | Description | Notes |
|----------|-------------|-------|
| `{{pitch_topics}}` | Same as campaign_angles | Use campaign_angles instead |
| `{{client_bio}}` | Same as client_bio_summary | Use client_bio_summary instead |
| `{{ai_summary}}` | Same as ai_summary_of_best_episode | Use ai_summary_of_best_episode instead |
| `{{guest_name}}` | Guest name from episode (if applicable) | Usually refers to podcast's guest, not your client |

---

## Additional Placeholders

Other useful template variables.

| Variable | Description | Example |
|----------|-------------|---------|
| `{{campaign_angles}}` | Full campaign angles text | Multi-line text with all pitch angles |
| `{{client_bio_short}}` | Truncated bio (200 chars + "...") | Shortened version for subject lines or previews |

---

## Variable Availability by Pitch Type

| Variable Category | Initial Pitch | Follow-up Pitches |
|-------------------|---------------|-------------------|
| Podcast Information | ✅ All available | ✅ All available |
| Client Information | ✅ All available | ✅ All available |
| Media Kit Data | ✅ All available | ✅ All available |
| Context Awareness | ❌ Empty | ✅ Populated |
| Follow-up Specific | ❌ Set to 0 | ✅ Populated |

---

## Best Practices

### 1. **Personalization First**
Always use specific variables like `{{episode_title}}` and `{{ai_summary_of_best_episode}}` to show genuine podcast familiarity.

### 2. **Media Kit URL Usage**
Include the media kit URL for professional credibility:
```
Learn more about {{client_name}}: {{media_kit_url}}
```

### 3. **Conditional Logic**
Remember that media kit variables may be empty. Write templates that work with or without them:
```
{{client_name}} is {{client_bio_short}}

{{#if key_achievements}}
Key achievements include:
{{key_achievements}}
{{/if}}
```

### 4. **Follow-up Context**
For follow-up templates, always reference the previous context:
```
Following up on my email from {{days_since_last_email}} days ago about {{specific_pitch_angle}}.
```

### 5. **Avoid Generic Phrases**
Use specific variables instead of generic text:
- ❌ "I loved your show"
- ✅ "I really enjoyed your episode with {{guest_name}} on {{episode_title}}"

---

## Example Template Usage

### Basic Initial Pitch Template
```
Hi {{host_name}},

I recently listened to your episode "{{episode_title}}" on {{podcast_name}} and thought your discussion about [specific topic from {{ai_summary_of_best_episode}}] was particularly insightful.

I'd love to introduce you to {{client_name}}, who has extensive experience in {{specific_pitch_angle}}.

{{client_name}}'s background includes:
{{key_achievements}}

Here are some topics {{client_name}} could discuss with your audience:
• {{client_key_talking_point_1}}
• {{client_key_talking_point_2}}
• {{client_key_talking_point_3}}

You can learn more about {{client_name}} here: {{media_kit_url}}

Would this be a good fit for {{podcast_name}}?

Best regards,
[Your name]
```

### Follow-up Template Example
```
Hi {{host_name}},

I wanted to follow up on my email from {{days_since_last_email}} days ago about having {{client_name}} on {{podcast_name}}.

{{previous_context}}

I understand you're busy, but I genuinely think {{client_name}}'s insights on {{specific_pitch_angle}} would resonate with your audience, especially given your recent episode on {{episode_title}}.

{{#if previous_appearances}}
{{client_name}} has appeared on:
{{previous_appearances}}
{{/if}}

Would you be open to a brief conversation about this?

Best regards,
[Your name]
```

---

## Template Format Notes

- **Variable Syntax**: Use `{{variable_name}}` (double curly braces)
- **Line Breaks**: Use `\n` or actual line breaks in templates
- **Empty Variables**: Empty variables render as empty strings (no error)
- **Case Sensitive**: Variable names are case-sensitive

---

## Technical Implementation

All variables are populated in `podcast_outreach/services/pitches/generator.py` in the `generate_pitch_from_template()` method at lines 437-485.

For media kit URL construction, see `_fetch_and_process_media_kit()` method at lines 131-194.

---

## Updates & Changes

**Last Updated**: 2025-10-08

**Recent Additions**:
- `{{media_kit_url}}` - Added for direct links to client media kit pages

**Deprecated Variables**:
- None currently, but legacy variables may be removed in future versions

---

## Support

For questions about pitch template variables or to request new variables, contact the development team or open an issue in the repository.
