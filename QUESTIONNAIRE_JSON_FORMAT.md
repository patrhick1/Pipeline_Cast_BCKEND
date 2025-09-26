# Questionnaire JSON Format for Media Kit Generation

This document describes the JSON format used for the questionnaire data that is used to build media kits after questionnaire and chatbot completion.

## Complete JSON Structure

```json
{
  "contactInfo": {
    "fullName": "string",
    "email": "string",
    "phone": "string",
    "website": "string",
    "socialMedia": [
      {
        "platform": "string",  // e.g., "twitter", "instagram", "linkedin", "youtube", "facebook", "tiktok", "github", "medium", "other"
        "url": "string"        // Full URL to the social media profile
      }
    ]
  },
  "professionalBio": {
    "aboutWork": "string",           // Description of current role and professional background
    "expertiseTopics": "string",      // Comma-separated list of expertise areas
    "achievements": "string | array", // Can be either:
                                     // - String: pipe-separated (|) or comma-separated for multiple items
                                     // - Array: ["Achievement 1", "Achievement 2", ...]
    "uniquePerspectives": "string"    // What makes this person's perspective unique
  },
  "suggestedTopics": {
    "topics": "string",                    // Comma-separated list of podcast topics they can speak on
    "keyStoriesOrMessages": "string"       // Key messages or stories they want to share
  },
  "sampleQuestions": {
    "frequentlyAsked": "string",      // Questions they're frequently asked in interviews
    "loveToBeAsked": "string"         // Questions they love to be asked
  },
  "socialProof": {
    "testimonials": "string",         // Client testimonials or endorsements
    "notableStats": "string"          // Notable metrics or statistics (comma-separated)
  },
  "mediaExperience": {
    "previousAppearances": [],        // Array of previous podcast/media appearances
    "speakingClips": []              // Links to speaking clips or demos
  },
  "promotionPrefs": {
    "preferredIntro": "string",       // How they prefer to be introduced
    "itemsToPromote": "string"        // Products, services, or links to promote
  },
  "finalNotes": {
    "idealPodcastDescription": "string",  // Description of ideal podcasts to appear on
    "anythingElse": "string"              // Additional notes or information
  }
}
```

## Field Descriptions

### contactInfo
Contains basic contact information and social media profiles:
- **fullName**: The person's full name
- **email**: Primary contact email
- **phone**: Contact phone number
- **website**: Personal or business website URL
- **socialMedia**: Array of social media profiles, each with:
  - **platform**: The social media platform name (lowercase)
  - **url**: Full URL to the profile

### professionalBio
Professional background and expertise:
- **aboutWork**: Current role, company, and professional background
- **expertiseTopics**: Areas of expertise as comma-separated values
- **achievements**: Notable achievements, can be either:
  - String format: Use pipe separator (|) or comma separator for multiple items
  - Array format: `["Achievement 1", "Achievement 2", "Achievement 3"]`
  - The system will parse both formats correctly
- **uniquePerspectives**: What makes their perspective unique or valuable

### suggestedTopics
Topics for podcast discussions:
- **topics**: Specific topics they can discuss, comma-separated
- **keyStoriesOrMessages**: Core messages or stories to share

### sampleQuestions
Interview questions:
- **frequentlyAsked**: Questions they commonly receive
- **loveToBeAsked**: Questions that showcase their expertise best

### socialProof
Credibility indicators:
- **testimonials**: Client or peer testimonials
- **notableStats**: Metrics, achievements, or statistics

### mediaExperience
Previous media appearances:
- **previousAppearances**: Array of previous podcast/media appearances
- **speakingClips**: Array of URLs to speaking samples

### promotionPrefs
Promotional preferences:
- **preferredIntro**: How they want to be introduced
- **itemsToPromote**: Products, services, or links to promote

### finalNotes
Additional information:
- **idealPodcastDescription**: Description of target podcasts
- **anythingElse**: Any additional relevant information

## Data Sources

The questionnaire data can come from multiple sources:

1. **Direct Questionnaire Form**: Users filling out the structured form
2. **Chatbot Conversation**: Extracted from chatbot interactions using the DataMerger service
3. **Hybrid**: Combination of questionnaire and chatbot data

## Integration with Media Kit Generation

The media kit generator (`podcast_outreach/services/media_kits/generator.py`) processes this JSON structure to:

1. Extract content for bio sections
2. Generate talking points from expertise and topics
3. Create sample interview questions
4. Format social media links and stats
5. Build a comprehensive media kit for podcast pitching

## Database Storage

The questionnaire data is stored in the `campaigns` table in the `questionnaire_responses` JSONB column. This allows for flexible schema evolution while maintaining structured data access.

## Example Usage

### Example 1: Achievements as String (pipe-separated)
```python
await update_campaign_questionnaire_data(
    campaign_id=campaign_id,
    questionnaire_data={
        "contactInfo": {
            "fullName": "John Doe",
            "email": "john@example.com",
            "socialMedia": [
                {"platform": "twitter", "url": "https://twitter.com/johndoe"},
                {"platform": "linkedin", "url": "https://linkedin.com/in/johndoe"}
            ]
        },
        "professionalBio": {
            "aboutWork": "CEO of Tech Startup, 10+ years in AI/ML",
            "expertiseTopics": "artificial intelligence, machine learning, entrepreneurship",
            "achievements": "Raised $10M Series A | Featured in Forbes 30 Under 30 | Built team from 2 to 50 employees",
            "uniquePerspectives": "Bridge between technical AI capabilities and business applications"
        },
        # ... additional fields
    }
)
```

### Example 2: Achievements as Array
```python
await update_campaign_questionnaire_data(
    campaign_id=campaign_id,
    questionnaire_data={
        "professionalBio": {
            "aboutWork": "CEO of Tech Startup, 10+ years in AI/ML",
            "expertiseTopics": "artificial intelligence, machine learning, entrepreneurship",
            "achievements": [
                "Raised $10M Series A funding",
                "Featured in Forbes 30 Under 30",
                "Built team from 2 to 50 employees",
                "Launched AI product with 10,000+ users",
                "Speaker at 20+ tech conferences"
            ],
            "uniquePerspectives": "Bridge between technical AI capabilities and business applications"
        },
        # ... additional fields
    }
)
```

## Notes

- Empty fields can be omitted or set to empty strings/arrays
- The DataMerger service handles conversion from various chatbot formats to this structure
- Social media platforms are normalized to lowercase
- Multiple values in string fields can use comma or pipe separators as indicated