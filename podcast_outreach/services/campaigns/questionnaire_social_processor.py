# podcast_outreach/services/campaigns/questionnaire_social_processor.py

import logging
import re
import asyncio
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from datetime import datetime

from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.ai.openai_client import OpenAIService

logger = logging.getLogger(__name__)

async def extract_topics_from_questionnaire(questionnaire: Dict[str, Any]) -> Dict[str, Any]:
    """Extract key information from questionnaire responses."""
    info = {
        'expertise_topics': [],
        'target_audience': '',
        'key_messages': [],
        'previous_shows': [],
        'current_role': '',
        'unique_perspective': '',
        'ideal_podcast_preference': ''  # New field for user's preference
    }
    
    # Extract expertise topics
    professional_bio = questionnaire.get('professionalBio', {})
    if isinstance(professional_bio, dict):
        expertise = professional_bio.get('expertiseTopics', '')
        if expertise:
            if isinstance(expertise, list):
                info['expertise_topics'] = expertise
            else:
                info['expertise_topics'] = [t.strip() for t in str(expertise).split(',') if t.strip()]
    
    # Extract current role and unique perspective
    contact_info = questionnaire.get('contactInfo', {})
    if isinstance(contact_info, dict):
        info['current_role'] = contact_info.get('title', '')
    
    unique_value = questionnaire.get('uniqueValue', {})
    if isinstance(unique_value, dict):
        info['unique_perspective'] = unique_value.get('description', '')
    
    # Extract target audience
    target_audience = questionnaire.get('targetAudience', {})
    if isinstance(target_audience, dict):
        info['target_audience'] = target_audience.get('description', '')
    
    # Extract key messages
    suggested_topics = questionnaire.get('suggestedTopics', {})
    if isinstance(suggested_topics, dict):
        topics = suggested_topics.get('topics', '')
        key_message = suggested_topics.get('keyMessage', '')
        
        if topics:
            if isinstance(topics, list):
                info['key_messages'] = topics
            else:
                topic_list = re.split(r'\d+\.\s*|\n|,', str(topics))
                info['key_messages'] = [t.strip() for t in topic_list if t.strip()]
        
        if key_message and key_message not in info['key_messages']:
            info['key_messages'].append(key_message)
    
    # Extract previous shows
    media_exp = questionnaire.get('mediaExperience', {})
    if isinstance(media_exp, dict):
        previous = media_exp.get('previousAppearances', [])
        if isinstance(previous, list):
            info['previous_shows'] = [
                show.get('showName', '') for show in previous 
                if isinstance(show, dict) and show.get('showName')
            ]
    
    ideal_podcast = questionnaire.get('idealPodcast', {})
    if isinstance(ideal_podcast, dict):
        info['ideal_podcast_preference'] = ideal_podcast.get('description', '')
    
    return info

async def generate_ideal_description(campaign_data: Dict[str, Any], openai_service: OpenAIService) -> str:
    """Generate ideal podcast description using AI."""
    questionnaire = campaign_data.get('questionnaire_responses', {})
    if not questionnaire:
        return ""
    
    info = await extract_topics_from_questionnaire(questionnaire)
    
    if not info['expertise_topics'] and not info['key_messages']:
        return ""
    
    primary_expertise = info['expertise_topics'][:3] if info['expertise_topics'] else []
    primary_topics = info['key_messages'][:3] if info['key_messages'] else []
    
    if info['ideal_podcast_preference']:
        prompt = f"""Based on the following client information and their stated preference, create a 2-3 sentence description of the ideal podcasts they should appear on:

Client's Stated Preference: {info['ideal_podcast_preference']}

Additional Context:
- Current Role: {info['current_role']}
- Primary Expertise Areas: {', '.join(primary_expertise)}
- Main Discussion Topics: {', '.join(primary_topics)}
- Target Audience: {info['target_audience']}
- Unique Perspective: {info['unique_perspective']}

IMPORTANT GUIDELINES:
1. Use "OR" logic to make the description inclusive (e.g., "podcasts focusing on X, Y, or Z")
2. Focus on the 1-2 PRIMARY areas of expertise, not all areas
3. Keep the description flexible to allow for broader matching
4. Avoid requiring ALL criteria to be met - use phrases like "particularly those" or "especially shows that"

Create a flexible, inclusive description that will match a good range of relevant podcasts."""
    else:
        prompt = f"""Based on the following client information, create a 2-3 sentence description of the ideal podcasts they should appear on:

Professional Background:
- Current Role: {info['current_role']}
- Primary Expertise Areas (TOP 2-3): {', '.join(primary_expertise)}
- Unique Perspective: {info['unique_perspective']}

Content Focus:
- Main Discussion Topics (TOP 2-3): {', '.join(primary_topics)}
- Target Audience: {info['target_audience']}
- Previous Podcast Experience: {', '.join(info['previous_shows'][:3]) if info['previous_shows'] else 'None mentioned'}

IMPORTANT GUIDELINES:
1. Use "OR" logic instead of "AND" logic (e.g., "Podcasts focusing on web development, entrepreneurship, or digital marketing")
2. Focus ONLY on the 1-2 PRIMARY areas, not all expertise areas
3. Use inclusive language like "particularly those discussing" or "especially shows that cover"
4. Make the description flexible enough to match 30-40% of relevant podcasts, not just 5-10%
5. Avoid overly specific requirements that few podcasts would meet

Example of GOOD description:
"Podcasts focusing on web development, technology careers, or leadership in tech, particularly those discussing career transitions or building technical skills."

Example of BAD description:
"Podcasts focused on Sales, Web Development, Customer interaction, Leadership with audiences interested in specific demographic."

Generate a flexible, inclusive description that prioritizes the PRIMARY expertise areas."""

    try:
        response = await openai_service.create_chat_completion(
            system_prompt="You are an expert at matching podcast guests with ideal podcasts. Generate flexible, inclusive descriptions that focus on PRIMARY expertise areas using OR logic, not AND logic. Your descriptions should help match a good range of relevant podcasts (30-40%), not just a narrow few (5-10%).",
            prompt=prompt,
            workflow="ideal_podcast_generation"
        )
        return response.strip()
    except Exception as e:
        logger.error(f"Error generating description: {e}")
        return ""

@dataclass
class SocialMediaHandle:
    """Represents a social media handle/profile"""
    platform: str
    handle: str
    url: str
    raw_input: str  # Original input from user

@dataclass
class ClientSocialProfile:
    """Complete social media profile for a client"""
    handles: List[SocialMediaHandle]
    bio_summary: str
    expertise_topics: List[str]
    key_messages: List[str]
    content_themes: List[str]
    engagement_style: str
    follower_insights: Dict[str, Any]

class QuestionnaireSocialProcessor:
    """Processes social media data from questionnaire responses"""
    
    def __init__(self):
        self.gemini_service = GeminiService()
        self.openai_service = OpenAIService()
        
        self.social_patterns = {
            'linkedin': re.compile(
                r'(?:https?://)?(?:www\.)?linkedin\.com/in/([a-zA-Z0-9-]+)/?',
                re.IGNORECASE
            ),
            'twitter': re.compile(
                r'(?:https?://)?(?:www\.)?(?:twitter\.com|x\.com)/([a-zA-Z0-9_]+)/?',
                re.IGNORECASE
            ),
            'instagram': re.compile(
                r'(?:https?://)?(?:www\.)?instagram\.com/([a-zA-Z0-9._]+)/?',
                re.IGNORECASE
            ),
            'youtube': re.compile(
                r'(?:https?://)?(?:www\.)?youtube\.com/(?:c/|channel/|user/)?([a-zA-Z0-9_-]+)/?',
                re.IGNORECASE
            ),
            'tiktok': re.compile(
                r'(?:https?://)?(?:www\.)?tiktok\.com/@([a-zA-Z0-9_.]+)/?',
                re.IGNORECASE
            ),
            'facebook': re.compile(
                r'(?:https?://)?(?:www\.)?facebook\.com/([a-zA-Z0-9.]+)/?',
                re.IGNORECASE
            )
        }
        
        logger.info("QuestionnaireSocialProcessor initialized")

    def extract_ideal_podcast_description(self, questionnaire_data: Dict[str, Any]) -> str:
        """
        Generates an ideal podcast description using the more flexible and inclusive AI prompt logic.
        """
        logger.debug("Generating ideal podcast description using flexible prompt logic.")

        # This method is synchronous, but the generation logic is async.
        # Check if we're already in an event loop
        try:
            loop = asyncio.get_running_loop()
            # Already in async context, create a task instead
            logger.warning("extract_ideal_podcast_description called from async context - using fallback")
            # Fallback to a simple description based on questionnaire data
            expertise = questionnaire_data.get('professionalBio', {}).get('expertiseTopics', 'their industry')
            if isinstance(expertise, list):
                expertise = ', '.join(expertise[:3])
            return f"Podcasts focused on {expertise} or related professional topics."
        except RuntimeError:
            # No event loop running, safe to use asyncio.run()
            try:
                description = asyncio.run(generate_ideal_description(
                    {'questionnaire_responses': questionnaire_data},
                    self.openai_service
                ))
                return description
            except Exception as e:
                logger.error(f"Error running async description generation: {e}")
                # Fallback to a simple, safe description in case of error
                expertise = questionnaire_data.get('professionalBio', {}).get('expertiseTopics', 'their industry')
                return f"Podcasts focused on {expertise} or related professional topics."

    async def extract_ideal_podcast_description_async(self, questionnaire_data: Dict[str, Any]) -> str:
        """
        Async version of extract_ideal_podcast_description for use in async contexts.
        Generates an ideal podcast description using the more flexible and inclusive AI prompt logic.
        """
        logger.debug("Generating ideal podcast description using flexible prompt logic (async).")

        try:
            description = await generate_ideal_description(
                {'questionnaire_responses': questionnaire_data},
                self.openai_service
            )
            return description
        except Exception as e:
            logger.error(f"Error generating async description: {e}")
            # Fallback to a simple, safe description in case of error
            expertise = questionnaire_data.get('professionalBio', {}).get('expertiseTopics', 'their industry')
            if isinstance(expertise, list):
                expertise = ', '.join(expertise[:3])
            return f"Podcasts focused on {expertise} or related professional topics."

    async def process_questionnaire_social_data(
        self, 
        questionnaire_data: Dict[str, Any],
        campaign_id: str
    ) -> ClientSocialProfile:
        """
        Main entry point to process social media data from questionnaire
        """
        logger.info(f"Processing social media data for campaign {campaign_id}")
        
        try:
            social_handles = self._extract_social_handles(questionnaire_data)
            bio_info = self._extract_bio_information(questionnaire_data)
            content_analysis = await self._analyze_social_content(social_handles)
            profile_insights = await self._generate_profile_insights(
                bio_info, content_analysis, social_handles
            )
            
            client_profile = ClientSocialProfile(
                handles=social_handles,
                bio_summary=profile_insights.get('bio_summary', ''),
                expertise_topics=profile_insights.get('expertise_topics', []),
                key_messages=profile_insights.get('key_messages', []),
                content_themes=profile_insights.get('content_themes', []),
                engagement_style=profile_insights.get('engagement_style', ''),
                follower_insights=profile_insights.get('follower_insights', {})
            )
            
            logger.info(f"Successfully processed social profile for campaign {campaign_id}")
            return client_profile
            
        except Exception as e:
            logger.error(f"Error processing social media data for campaign {campaign_id}: {e}")
            raise

    def _extract_social_handles(self, questionnaire_data: Dict[str, Any]) -> List[SocialMediaHandle]:
        """Extract and validate social media handles from questionnaire"""
        handles = []
        contact_info = questionnaire_data.get('contactInfo', {})
        social_media = contact_info.get('socialMedia', [])

        # Ensure social_media is a list
        if not isinstance(social_media, list):
            logger.warning(f"socialMedia is not a list, got {type(social_media)}. Skipping social media extraction.")
            social_media = []

        for social_entry in social_media:
            # Ensure social_entry is a dict
            if not isinstance(social_entry, dict):
                logger.warning(f"Skipping invalid social_entry: {social_entry}")
                continue

            platform = social_entry.get('platform', '').lower()
            handle_input = social_entry.get('handle', '')

            if not handle_input:
                continue

            validated_handle = self._validate_and_normalize_handle(platform, handle_input)
            if validated_handle:
                handles.append(validated_handle)
        
        additional_handles = self._extract_handles_from_text_fields(questionnaire_data)
        handles.extend(additional_handles)
        
        unique_handles = []
        seen_urls = set()
        for handle in handles:
            if handle.url not in seen_urls:
                unique_handles.append(handle)
                seen_urls.add(handle.url)
        
        return unique_handles

    def _validate_and_normalize_handle(self, platform: str, handle_input: str) -> Optional[SocialMediaHandle]:
        """Validate and normalize a social media handle"""
        if not handle_input or not platform:
            return None
            
        handle_input = handle_input.strip()
        
        if platform not in self.social_patterns:
            logger.warning(f"Unknown social media platform: {platform}")
            return None
            
        pattern = self.social_patterns[platform]
        
        match = pattern.search(handle_input)
        if match:
            username = match.group(1)
            if platform == 'linkedin':
                full_url = f"https://linkedin.com/in/{username}"
            elif platform in ['twitter', 'x']:
                full_url = f"https://twitter.com/{username}"
            else:
                full_url = handle_input
                
            return SocialMediaHandle(
                platform=platform,
                handle=username,
                url=full_url,
                raw_input=handle_input
            )
        else:
            logger.warning(f"Could not parse {platform} handle: {handle_input}")
            return None

    def _extract_handles_from_text_fields(self, questionnaire_data: Dict[str, Any]) -> List[SocialMediaHandle]:
        """Extract social media handles from text fields in questionnaire"""
        handles = []
        text_fields = [
            questionnaire_data.get('professionalBio', {}).get('aboutWork', ''),
            questionnaire_data.get('promotionPrefs', {}).get('itemsToPromote', ''),
            questionnaire_data.get('finalNotes', {}).get('anythingElse', ''),
            questionnaire_data.get('socialProof', {}).get('notableStats', ''),
        ]
        combined_text = ' '.join(text_fields)
        
        for platform, pattern in self.social_patterns.items():
            matches = pattern.finditer(combined_text)
            for match in matches:
                handle_input = match.group(0)
                validated_handle = self._validate_and_normalize_handle(platform, handle_input)
                if validated_handle:
                    handles.append(validated_handle)
        
        return handles

    def _extract_bio_information(self, questionnaire_data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract biographical and professional information"""
        # ... (rest of the class methods remain unchanged)
        bio_info = {}
        professional_bio = questionnaire_data.get('professionalBio', {})
        bio_info['about_work'] = professional_bio.get('aboutWork', '')
        bio_info['achievements'] = professional_bio.get('achievements', '')
        bio_info['expertise_topics'] = professional_bio.get('expertiseTopics', '')
        contact_info = questionnaire_data.get('contactInfo', {})
        bio_info['full_name'] = contact_info.get('fullName', '')
        bio_info['website'] = contact_info.get('website', '')
        return bio_info

    async def _analyze_social_content(self, social_handles: List[SocialMediaHandle]) -> Dict[str, Any]:
        analysis = {
            'platforms': [handle.platform for handle in social_handles],
            'handle_count': len(social_handles),
            'primary_platforms': self._identify_primary_platforms(social_handles)
        }
        return analysis

    def _identify_primary_platforms(self, social_handles: List[SocialMediaHandle]) -> List[str]:
        platforms = [handle.platform for handle in social_handles]
        priority_order = ['linkedin', 'twitter', 'youtube', 'instagram', 'tiktok', 'facebook']
        primary_platforms = []
        for platform in priority_order:
            if platform in platforms:
                primary_platforms.append(platform)
        return primary_platforms[:3]

    async def _generate_profile_insights(
        self,
        bio_info: Dict[str, Any],
        content_analysis: Dict[str, Any],
        social_handles: List[SocialMediaHandle]
    ) -> Dict[str, Any]:
        social_platforms = ", ".join([handle.platform for handle in social_handles])
        prompt = f"""Analyze the following client profile information and generate insights:

PROFESSIONAL INFORMATION:
Name: {bio_info.get('full_name', 'N/A')}
About Work: {bio_info.get('about_work', 'N/A')}
Expertise Topics: {bio_info.get('expertise_topics', 'N/A')}

SOCIAL MEDIA PRESENCE:
Platforms: {social_platforms if social_platforms else 'None'}

Based on this information, provide:
1. A concise bio summary (2-3 sentences)
2. Up to 5 key expertise topics (as array)
3. Up to 3 key messages (as array)

IMPORTANT: Respond with ONLY valid JSON, no other text. Use this exact format:
{{"bio_summary": "...", "expertise_topics": ["...", "..."], "key_messages": ["...", "..."]}}"""

        try:
            response = await self.gemini_service.create_message(
                prompt=prompt,
                workflow="social_profile_insights"
            )
            import json
            # Clean up response - remove markdown code blocks if present
            response_text = response.strip()
            if response_text.startswith('```'):
                # Remove markdown code blocks
                response_text = response_text.split('\n', 1)[1]  # Remove first line
                response_text = response_text.rsplit('\n', 1)[0]  # Remove last line
                response_text = response_text.strip()
                if response_text.startswith('json'):
                    response_text = response_text[4:].strip()

            insights = json.loads(response_text)
            return insights
        except Exception as e:
            logger.error(f"Error generating profile insights: {e}")
            # Return default structure instead of empty dict
            return {
                'bio_summary': bio_info.get('about_work', 'Professional seeking podcast opportunities'),
                'expertise_topics': [bio_info.get('expertise_topics', 'General expertise')] if bio_info.get('expertise_topics') else [],
                'key_messages': []
            }
