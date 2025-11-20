# podcast_outreach/services/pitches/generator.py

import os
import logging
import re
import time
import asyncio
import numpy as np
from scipy.spatial.distance import cosine
from typing import Dict, List, Optional, Tuple, Any
from datetime import datetime
import uuid
 
# LangChain imports
from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import PromptTemplate, ChatPromptTemplate, HumanMessagePromptTemplate
from langchain_core.messages import SystemMessage
from langchain_core.exceptions import OutputParserException
 
# Anthropic for tokenizer (for accurate token counting)
import anthropic
 
# Project imports
from podcast_outreach.config import ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY, BACKEND_URL
from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.queries import pitch_templates as pitch_template_queries
from podcast_outreach.database.queries import media_kits as media_kit_queries
# Google Docs integration no longer needed - content now stored directly in database
# from podcast_outreach.integrations import google_docs as google_docs_integration
from podcast_outreach.services.ai.tracker import tracker as ai_tracker
from podcast_outreach.api.schemas.pitch_schemas import PitchEmail, SubjectLine
 
logger = get_logger(__name__)

 
class PitchGeneratorService:
    """
    Handles the process of creating pitch emails for podcast outreach.
    Fetches data from the database, selects the best episode, generates
    personalized pitches using an LLM, and updates records with the results.
    """
 
    def __init__(self):
        """Initialize services and configurations needed for pitch writing."""
        # Google Docs service no longer needed - content now stored directly in database
        # self.google_docs_service = google_docs_integration.GoogleDocsService()
 
        # Using Claude Sonnet 4.5 for high-quality pitch generation
        # Claude Sonnet 4.5 provides superior writing quality and context understanding
        self.model_name = "claude-sonnet-4-5"  # Always uses latest stable version
        self.llm = self._get_llm_client(self.model_name)
 
        self.anthropic_client = None
        if "claude" in self.model_name.lower() and ANTHROPIC_API_KEY:
            self.anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        elif "gemini" in self.model_name.lower() and GEMINI_API_KEY:
            pass
        
        logger.info(f"PitchGeneratorService initialized with LLM: {self.model_name}")
 
    def _get_llm_client(self, model_name: str):
        """Helper to get the correct LLM client based on model name."""
        if "claude" in model_name.lower():
            if not ANTHROPIC_API_KEY:
                raise ValueError("ANTHROPIC_API_KEY not set for Claude model.")
            return ChatAnthropic(
                model=model_name,
                anthropic_api_key=ANTHROPIC_API_KEY,
                temperature=0.4,
                max_tokens=2000
            )
        elif "gemini" in model_name.lower():
            if not GEMINI_API_KEY:
                raise ValueError("GEMINI_API_KEY not set for Gemini model.")
            return ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=GEMINI_API_KEY,
                temperature=0.4,
                max_output_tokens=2000
            )
        else:
            raise ValueError(f"Unsupported LLM model: {model_name}")
 
    # Google Doc ID extraction no longer needed - content stored directly in database
    # def _extract_google_doc_id(self, url: str) -> Optional[str]:
    #     """Extracts Google Document ID from a URL."""
    #     if not url:
    #         return None
    #     match = re.search(r'/document/d/([a-zA-Z0-9-_]+)', url)
    #     if match:
    #         return match.group(1)
    #     return None
 
    def _extract_talking_points_from_angles(self, angles_text: str) -> List[str]:
        """Extract key talking points from campaign angles text."""
        if not angles_text:
            return ["", "", ""]
        
        # Try to parse structured angles
        angle_lines = angles_text.strip().split('\n')
        talking_points = []
        
        for line in angle_lines[:10]:  # Look at first 10 lines/angles
            # Extract topic/outcome from various formats
            if ';' in line:
                parts = line.split(';')
                if len(parts) >= 2:
                    topic = parts[0].replace('Topic:', '').strip()
                    outcome = parts[1].replace('Outcome:', '').strip()
                    talking_points.append(f"{topic} - {outcome}")
            elif ':' in line and 'Topic' in line:
                topic_part = line.split(':', 1)[1].strip()
                talking_points.append(topic_part)
            elif line.strip() and not line.startswith(('*', '-', '•')):
                # Use the line as-is if it's not a bullet point
                talking_points.append(line.strip())
        
        # Ensure we have at least 3 talking points
        while len(talking_points) < 3:
            talking_points.append("")
        
        return talking_points[:3]

    async def _fetch_and_process_media_kit(self, campaign_id: str) -> Dict[str, Any]:
        """Fetch and process media kit data for a campaign."""
        try:
            # Convert campaign_id to UUID if needed
            import uuid
            campaign_uuid = uuid.UUID(str(campaign_id)) if isinstance(campaign_id, str) else campaign_id
            media_kit = await media_kit_queries.get_media_kit_by_campaign_id_from_db(campaign_uuid)

            if media_kit:
                # Process key achievements into a formatted string
                achievements = media_kit.get('key_achievements', [])
                achievements_text = ""
                if achievements and isinstance(achievements, list):
                    achievements_text = "\n".join([f"• {ach}" for ach in achievements[:5]])  # Top 5

                # Process previous appearances
                appearances = media_kit.get('previous_appearances', [])
                appearances_text = ""
                if appearances and isinstance(appearances, list):
                    appearances_text = "\n".join([f"• {app}" for app in appearances[:3]])  # Top 3

                # Process social media stats
                social_stats = media_kit.get('social_media_stats', {})
                social_proof_text = ""
                if social_stats and isinstance(social_stats, dict):
                    stats_lines = []
                    for platform, count in social_stats.items():
                        if count and (isinstance(count, (int, float)) and count > 0):
                            stats_lines.append(f"• {platform}: {count:,} followers")
                    social_proof_text = "\n".join(stats_lines[:3])  # Top 3 platforms

                # Get talking points from media kit
                talking_points = media_kit.get('talking_points', [])
                talking_points_text = ""
                if talking_points and isinstance(talking_points, list):
                    talking_points_text = "\n".join([f"• {tp}" for tp in talking_points[:3]])

                # Build media kit public URL if slug exists
                media_kit_url = ""
                slug = media_kit.get('slug')
                if slug and media_kit.get('is_public', False):
                    media_kit_url = f"https://www.podcastguestlaunch.com/media-kit/{slug}"

                return {
                    'key_achievements': achievements_text,
                    'previous_appearances': appearances_text,
                    'social_media_stats': social_proof_text,
                    'structured_talking_points': talking_points_text,
                    'testimonials': media_kit.get('testimonials_section', ''),
                    'media_kit_url': media_kit_url,
                    'raw_media_kit': media_kit  # Keep raw data for backward compatibility
                }
        except Exception as e:
            logger.warning(f"Could not fetch media kit for campaign {campaign_id}: {e}")

        return {
            'key_achievements': '',
            'previous_appearances': '',
            'social_media_stats': '',
            'structured_talking_points': '',
            'testimonials': '',
            'media_kit_url': '',
            'raw_media_kit': None
        }

    def _match_angles_to_podcast(self, campaign_angles: str, campaign_keywords: List[str],
                                episode_data: Dict[str, Any], media_data: Dict[str, Any]) -> str:
        """Match campaign angles to podcast content and return the most relevant angle."""
        if not campaign_angles:
            return "sharing valuable insights with your audience"
        
        # Combine episode and media data for matching - ensure all values are strings
        content_parts = []
        
        # Safely get episode data
        if episode_data:
            content_parts.append(str(episode_data.get('ai_episode_summary') or ''))
            content_parts.append(str(episode_data.get('episode_summary') or ''))
            content_parts.append(str(episode_data.get('title') or ''))
        
        # Safely get media data
        if media_data:
            content_parts.append(str(media_data.get('description') or ''))
            content_parts.append(str(media_data.get('ai_description') or ''))
        
        podcast_content = " ".join(content_parts).lower()
        
        # Score each angle based on keyword matches
        angle_lines = campaign_angles.strip().split('\n')
        best_angle = ""
        best_score = 0
        
        for line in angle_lines[:10]:
            if not line.strip():
                continue
                
            score = 0
            # Check campaign keywords
            for keyword in campaign_keywords:
                if keyword.lower() in podcast_content:
                    score += 2
                if keyword.lower() in line.lower():
                    score += 1
            
            # Check angle content against podcast
            angle_words = line.lower().split()
            for word in angle_words:
                if len(word) > 4 and word in podcast_content:
                    score += 0.5
            
            if score > best_score:
                best_score = score
                best_angle = line
        
        # Format the best angle for the pitch
        if best_angle:
            # Clean up formatting
            best_angle = best_angle.replace('Topic:', '').replace('Outcome:', '')
            if ';' in best_angle:
                parts = best_angle.split(';')
                return f"discussing {parts[0].strip()}"
            return best_angle.strip()
        
        return "sharing valuable insights with your audience"

    def _convert_template_format(self, template_content: str) -> str:
        """Convert double brace {{var}} to single brace {var} for LangChain compatibility."""
        return re.sub(r'\{\{(\w+)\}\}', r'{\1}', template_content)

    async def _build_pitch_inputs(
        self,
        campaign_data: Dict[str, Any],
        media_data: Dict[str, Any],
        episode_data: Dict[str, Any],
        pitch_type: str = "initial",
        parent_pitch_gen_id: Optional[int] = None,
        follow_up_delay_days: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Build the input variables dictionary for pitch template rendering.
        Shared logic used by both sequential and parallel pitch generation.
        """
        # Extract host names from media data
        host_names_list = media_data.get('host_names', [])
        host_name = host_names_list[0] if host_names_list else 'there'

        # Get client name
        client_name = campaign_data.get('client_name', '')
        if not client_name:
            logger.error(f"Client name not provided for campaign {campaign_data.get('campaign_id')}")
            client_name = 'Guest'  # Emergency fallback only

        # Extract talking points from campaign angles
        campaign_angles = campaign_data.get('campaign_angles', '')
        talking_points = self._extract_talking_points_from_angles(campaign_angles)

        # Match angles to podcast content
        matched_angle = self._match_angles_to_podcast(
            campaign_angles,
            campaign_data.get('campaign_keywords', []),
            episode_data,
            media_data
        )

        # Fetch and process media kit data
        media_kit_data = await self._fetch_and_process_media_kit(campaign_data.get('campaign_id'))

        # Calculate follow-up specific variables
        days_since_last_email = 0
        follow_up_number = 0
        previous_context = "No previous contact with this podcast host."
        context_guidelines = "This is the first contact with this podcast host. Use a standard introduction approach."
        previous_email = ""

        if pitch_type != "initial" and "follow_up" in pitch_type:
            try:
                follow_up_number = int(pitch_type.split("_")[-1])
            except ValueError:
                follow_up_number = 1

            days_since_last_email = follow_up_delay_days if follow_up_delay_days else 3

            if parent_pitch_gen_id:
                parent_pitch = await pitch_gen_queries.get_pitch_generation_by_id(parent_pitch_gen_id)
                if parent_pitch and parent_pitch.get('draft_text'):
                    previous_email = parent_pitch.get('draft_text', '')
                    previous_context = f"Previous email sent {days_since_last_email} days ago. Full content below."
                else:
                    previous_context = f"Previous email sent about {days_since_last_email} days ago introducing {client_name}."
            else:
                if follow_up_number == 1:
                    previous_context = f"Initial pitch sent about {days_since_last_email} days ago introducing {client_name}."
                else:
                    previous_context = f"Previous follow-up sent about {days_since_last_email} days ago. This is follow-up #{follow_up_number}."

            context_guidelines = f"This is follow-up #{follow_up_number}, scheduled {days_since_last_email} days after the previous email."

        return {
            # Podcast Information
            "podcast_name": media_data.get('name', 'the podcast'),
            "host_name": host_name,
            "episode_title": episode_data.get('title', 'a recent episode'),
            "episode_summary": episode_data.get('episode_summary', ''),
            "ai_summary_of_best_episode": episode_data.get('ai_episode_summary', ''),
            "latest_news_from_podcast": '',

            # Client Information
            "client_name": client_name,
            "client_bio_summary": campaign_data.get('campaign_bio', ''),
            "client_key_talking_point_1": talking_points[0],
            "client_key_talking_point_2": talking_points[1],
            "client_key_talking_point_3": talking_points[2],

            # Pitch Details
            "specific_pitch_angle": matched_angle,

            # Media Kit Structured Data
            "key_achievements": media_kit_data.get('key_achievements', ''),
            "previous_appearances": media_kit_data.get('previous_appearances', ''),
            "social_media_stats": media_kit_data.get('social_media_stats', ''),
            "structured_talking_points": media_kit_data.get('structured_talking_points', ''),
            "testimonials": media_kit_data.get('testimonials', ''),
            "media_kit_url": media_kit_data.get('media_kit_url', ''),

            # Context Awareness
            "previous_context": previous_context,
            "context_guidelines": context_guidelines,
            "previous_email": previous_email,

            # Follow-up specific variables
            "days_since_last_email": days_since_last_email,
            "follow_up_number": follow_up_number,

            # Legacy compatibility
            "pitch_topics": campaign_angles,
            "client_bio": campaign_data.get('campaign_bio', ''),
            "ai_summary": episode_data.get('ai_episode_summary', ''),
            "guest_name": episode_data.get('guest_names', ''),
            "campaign_angles": campaign_angles,
            "client_bio_short": (campaign_data.get('campaign_bio', '')[:200] + "...") if len(campaign_data.get('campaign_bio', '')) > 200 else campaign_data.get('campaign_bio', ''),
            "podcast_category": media_data.get('category', 'business')
        }

    def _count_tokens(self, text: str) -> int:
        """
        Count tokens accurately using the appropriate tokenizer for the LLM.
        """
        if "gpt" in self.model_name.lower():
            # GPT models use tiktoken for token counting
            # For now, use estimation (GPT typically uses ~1 token per 4 chars)
            return len(text) // 4
        elif "claude" in self.model_name.lower() and self.anthropic_client:
            try:
                count_result = self.anthropic_client.beta.messages.count_tokens(
                    model=self.model_name,
                    messages=[{"role": "user", "content": text}]
                )
                return count_result.input_tokens
            except Exception as e:
                logger.warning(f"Error counting Claude tokens: {str(e)}. Falling back to estimation.")
                return len(text) // 4
        elif "gemini" in self.model_name.lower():
            return len(text) // 4
        else:
            return len(text) // 4
 
    async def select_best_episode(self, campaign_id: uuid.UUID, media_id: int) -> Tuple[Optional[Dict[str, Any]], Optional[float]]:
        """
        Selects the best episode for pitching from a given media (podcast) based on campaign relevance.
        Uses chunked embeddings for better accuracy, with fallback to keyword matching.
        """
        logger.info(f"Selecting best episode for campaign {campaign_id} and media {media_id}")

        # Try using the new EpisodeMatcher with chunked embeddings first
        from podcast_outreach.services.matches.episode_matcher import EpisodeMatcher

        matcher = EpisodeMatcher()
        best_episode_id = await matcher.find_best_matching_episode(str(campaign_id), media_id)

        if best_episode_id:
            # Found episode using chunked embeddings
            best_episode = await episode_queries.get_episode_by_id(best_episode_id)
            if best_episode:
                # For chunked embeddings, we don't have a single score - use a high confidence value
                highest_score = 0.85  # High confidence score for chunked embedding matches
                logger.info(f"Best episode selected by chunked embeddings: {best_episode.get('title')} (Episode ID: {best_episode_id})")
                return best_episode, highest_score

        # Fallback to keyword matching if no embedding match found
        campaign = await campaign_queries.get_campaign_by_id(campaign_id)
        if not campaign:
            logger.error(f"Campaign {campaign_id} not found for episode selection.")
            return None, None

        campaign_keywords = campaign.get('campaign_keywords', [])

        episodes = await episode_queries.get_episodes_for_media_with_content(media_id)
        if not episodes:
            logger.warning(f"No episodes with content found for media {media_id}.")
            return None, None

        best_episode = None
        highest_score = -1.0

        if campaign_keywords:
            for episode in episodes:
                episode_summary = episode.get('ai_episode_summary') or episode.get('episode_summary') or episode.get('transcript')
                if episode_summary:
                    score = sum(1 for keyword in campaign_keywords if keyword.lower() in episode_summary.lower())
                    if score > highest_score:
                        highest_score = score
                        best_episode = episode

            if best_episode:
                logger.info(f"Best episode selected by keyword matching: {best_episode.get('title')} (Keyword Score: {highest_score})")
                return best_episode, highest_score

        # Final fallback to most recent episode
        if episodes:
            sorted_episodes = sorted(episodes, key=lambda x: x.get('publish_date', datetime.min), reverse=True)
            best_episode = sorted_episodes[0]
            highest_score = 0.0
            logger.info(f"Best episode selected by recency: {best_episode.get('title')} (Score: {highest_score})")
            return best_episode, highest_score

        logger.warning(f"Could not select a best episode for campaign {campaign_id} and media {media_id}.")
        return None, None
 
    async def generate_pitch_from_template(
        self,
        campaign_data: Dict[str, Any],
        media_data: Dict[str, Any],
        episode_data: Dict[str, Any],
        pitch_template_id_str: str,
        media_kit_content: Optional[str] = None,
        parent_pitch_gen_id: Optional[int] = None,
        pitch_type: str = "initial",
        follow_up_delay_days: Optional[int] = None,
        match_id: Optional[int] = None,
        sequence_number: int = 1
    ) -> Tuple[Optional[str], Optional[str], Dict[str, int], float]:
        """
        Generates a pitch email and subject line using an LLM and a specified template ID from the database.
        """
        start_time = time.time()
        total_token_usage = {"input_tokens": 0, "output_tokens": 0}
        
        # Fetch template from DB
        db_template = await pitch_template_queries.get_template_by_id(pitch_template_id_str)
        if not db_template or not db_template.get('prompt_body'):
            logger.error(f"Pitch template with ID '{pitch_template_id_str}' not found in DB or has no prompt_body.")
            return None, None, total_token_usage, 0.0
        
        # Convert template format if needed
        pitch_template_content = self._convert_template_format(db_template['prompt_body'])

        # Build input variables using shared helper method
        inputs = await self._build_pitch_inputs(
            campaign_data=campaign_data,
            media_data=media_data,
            episode_data=episode_data,
            pitch_type=pitch_type,
            parent_pitch_gen_id=parent_pitch_gen_id,
            follow_up_delay_days=follow_up_delay_days
        )
 
        generated_email_body = None
        generated_subject_line = None

        if "claude" in self.model_name.lower() or "gemini" in self.model_name.lower():
            system_message = """You are an elite podcast pitch writer who has successfully booked hundreds of podcast appearances. Your pitches have an 85% open rate and 40% positive response rate.

            Your task is to generate a highly personalized, compelling pitch email that feels genuinely crafted for this specific podcast and host.

            KEY PRINCIPLES:
            1. PERSONALIZATION: Reference specific episodes, topics, or discussions from the podcast to show genuine familiarity
            2. VALUE-FIRST: Lead with what the guest offers the audience, not what they want from the appearance
            3. SPECIFICITY: Use concrete examples and specific talking points rather than generic statements
            4. NATURAL VOICE: Write conversationally, like a real person reaching out, not a template
            5. CLEAR FIT: Make the connection between guest expertise and podcast themes immediately obvious

            QUALITY STANDARDS:
            - Every sentence should add value or build connection
            - Avoid all generic phrases like "I loved your show" or "great content"
            - Keep paragraphs short (2-3 sentences max)
            - Use the host's communication style when appropriate
            - End with an easy, low-commitment call to action

            IMPORTANT: Return ONLY the email body text, without any JSON formatting, field names, or metadata. The email should be ready to send as-is."""
            
            human_message_template = pitch_template_content + "\n\nGenerate the pitch email based on the above template and the provided information."
            
            prompt = ChatPromptTemplate.from_messages([
                SystemMessage(content=system_message),
                HumanMessagePromptTemplate.from_template(human_message_template)
            ])

            try:
                messages = prompt.format_messages(**inputs)
                response = await self.llm.ainvoke(messages)
                generated_email_body = response.content

                # BUGFIX: Strip "Subject: ..." line if AI incorrectly adds it to body
                # Claude sometimes adds subject line despite instructions not to
                import re
                if generated_email_body.strip().startswith('Subject:'):
                    # Remove first line (the subject) and any blank lines after it
                    lines = generated_email_body.split('\n')
                    # Find first non-empty line that's not the subject
                    for i, line in enumerate(lines):
                        if i == 0:  # Skip first line (Subject:)
                            continue
                        if line.strip():  # Found first real content line
                            generated_email_body = '\n'.join(lines[i:])
                            logger.warning(f"Stripped 'Subject:' line from AI-generated pitch body: {lines[0][:100]}")
                            break

                formatted_pitch_prompt = " ".join([m.content for m in messages])
                prompt_tokens = self._count_tokens(formatted_pitch_prompt)
                completion_tokens = self._count_tokens(generated_email_body)
                total_token_usage["input_tokens"] += prompt_tokens
                total_token_usage["output_tokens"] += completion_tokens

                await ai_tracker.log_usage(
                    workflow="pitch_generation_body",
                    model=self.model_name,
                    tokens_in=prompt_tokens,
                    tokens_out=completion_tokens,
                    execution_time=(time.time() - start_time),
                    endpoint="langchain.llm.ainvoke",
                    related_media_id=media_data.get('media_id'),
                    related_campaign_id=campaign_data.get('campaign_id')
                )
                logger.info(f"Generated pitch email for {media_data.get('name')}. Tokens: {prompt_tokens} in, {completion_tokens} out.")

            except Exception as e:
                logger.error(f"Error generating pitch email for {media_data.get('name')}: {e}", exc_info=True)
                generated_email_body = f"ERROR: Failed to generate pitch email. {str(e)}"
        else:
            # Use PromptTemplate for other models
            pitch_prompt_template = PromptTemplate(
                template=pitch_template_content,
                input_variables=list(inputs.keys())
            )
            pitch_chain = (
                pitch_prompt_template
                | self.llm.with_structured_output(PitchEmail)
            )
            try:
                formatted_pitch_prompt = pitch_prompt_template.format(**inputs)
                pitch_result = await pitch_chain.ainvoke(inputs)
                generated_email_body = pitch_result.email_body
     
                prompt_tokens = self._count_tokens(formatted_pitch_prompt)
                completion_tokens = self._count_tokens(generated_email_body)
                total_token_usage["input_tokens"] += prompt_tokens
                total_token_usage["output_tokens"] += completion_tokens
     
                await ai_tracker.log_usage(
                    workflow="pitch_generation_body",
                    model=self.model_name,
                    tokens_in=prompt_tokens,
                    tokens_out=completion_tokens,
                    execution_time=(time.time() - start_time),
                    endpoint="langchain.llm.ainvoke",
                    related_media_id=media_data.get('media_id'),
                    related_campaign_id=campaign_data.get('campaign_id')
                )
                logger.info(f"Generated pitch email for {media_data.get('name')}. Tokens: {prompt_tokens} in, {completion_tokens} out.")
     
            except OutputParserException as ope:
                logger.error(f"LLM output parsing failed for pitch email: {ope}. Raw content: {ope.llm_output}")
                generated_email_body = f"ERROR: Failed to generate pitch email due to parsing issue. {ope.llm_output}"
            except Exception as e:
                logger.error(f"Error generating pitch email for {media_data.get('name')}: {e}", exc_info=True)
                generated_email_body = f"ERROR: Failed to generate pitch email. {str(e)}"
 
        # Subject line generation
        # OPTIMIZATION: Follow-ups (sequence_number >= 2) are sent as replies in the same thread,
        # so we reuse the initial pitch's subject line instead of generating a new one with AI.
        # This saves 1 API call per follow-up and reduces rate limiting pressure.
        if sequence_number >= 2 and match_id:
            # For follow-ups, reuse the initial pitch's subject line
            logger.info(f"Follow-up detected (sequence {sequence_number}). Fetching initial pitch's subject line.")
            try:
                initial_pitch = await pitch_gen_queries.get_pitch_generation_by_match_and_sequence(
                    match_id=match_id,
                    sequence_number=1
                )
                if initial_pitch:
                    # Get the subject from the initial pitch's pitch record
                    initial_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(
                        initial_pitch['pitch_gen_id']
                    )
                    if initial_pitch_record and initial_pitch_record.get('subject_line'):
                        generated_subject_line = initial_pitch_record['subject_line']
                        logger.info(f"Reusing subject line from initial pitch (sequence 1): {generated_subject_line}")
                    else:
                        # Ultimate fallback if we can't find the initial subject
                        generated_subject_line = f"Re: {media_data.get('name', 'your podcast')}"
                        logger.warning(f"Initial pitch found but no subject line - using fallback: {generated_subject_line}")
                else:
                    # Fallback if initial pitch not found
                    generated_subject_line = f"Re: {media_data.get('name', 'your podcast')}"
                    logger.warning(f"Initial pitch not found for match {match_id} - using fallback: {generated_subject_line}")
            except Exception as e:
                logger.error(f"Error fetching initial pitch subject line: {e}. Using fallback.")
                generated_subject_line = f"Re: {media_data.get('name', 'your podcast')}"
        else:
            # For initial pitches (sequence_number == 1), generate subject line with AI
            subject_template_id_for_db = "subject_line_v1"
            db_subject_template = await pitch_template_queries.get_template_by_id(subject_template_id_for_db)

            if not db_subject_template or not db_subject_template.get('prompt_body'):
                # Template not found - use default subject line
                logger.warning("Subject line template not found. Using default subject line.")
                generated_subject_line = f"Regarding {media_data.get('name', 'your podcast')}: Guest idea - {campaign_data.get('campaign_name', 'Expert Guest')}"
            else:
                # Template found - proceed with generation
                subject_line_template_content = db_subject_template['prompt_body']
                subject_inputs = {
                    "podcast_name": media_data.get('name', 'your podcast'),
                    "host_name": media_data.get('host_names', [''])[0] if media_data.get('host_names') else 'the host',
                    "episode_title": episode_data.get('title', ''),
                    "episode_summary": episode_data.get('episode_summary') or '',  # Full context for better subject line generation
                    "ai_summary_of_best_episode": episode_data.get('ai_episode_summary') or '',  # Full AI summary context
                    "guest_name": episode_data.get('guest_names', ''),  # If episode had a guest
                    "client_name": campaign_data.get('campaign_name', 'a relevant guest'),
                    # Legacy field for backward compatibility with old templates - both pull from same source
                    "ai_summary": episode_data.get('ai_episode_summary') or ''  # Full context (no truncation)
                }
                # Use appropriate method for subject line generation based on model
                if "claude" in self.model_name.lower() or "gemini" in self.model_name.lower():
                    # Convert template for Gemini compatibility
                    subject_line_template_content = self._convert_template_format(db_subject_template['prompt_body'])

                    subject_system_message = """You are an expert at writing email subject lines that get opened.

                    Generate a subject line that is:
                1. SPECIFIC to this podcast or a recent episode topic (not generic)
                2. INTRIGUING without being clickbait
                3. UNDER 50 characters for mobile optimization
                4. NATURAL sounding (like a real person wrote it)
                5. RELEVANT to the host's interests or recent discussions

                Good examples:
                - "Great episode on [specific topic]!"
                - "Your episode on [specific topic] + my take"
                - "Quick thought on your [guest name] interview"
                - "[Specific insight] for [podcast name] listeners"
                - "Following up on your [topic] discussion"

                Bad examples (avoid these):
                - "Podcast Guest Opportunity"
                - "Would love to be on your show"
                - "Great content!"
                - "Interview Request"

                Return ONLY the subject line text, nothing else. No quotes, no explanation."""
                    subject_prompt = ChatPromptTemplate.from_messages([
                        SystemMessage(content=subject_system_message),
                        HumanMessagePromptTemplate.from_template(subject_line_template_content)
                    ])

                    try:
                        subject_messages = subject_prompt.format_messages(**subject_inputs)
                        subject_response = await self.llm.ainvoke(subject_messages)
                        generated_subject_line = subject_response.content.strip().strip('"\'')

                        prompt_text = " ".join([m.content for m in subject_messages])
                        prompt_tokens = self._count_tokens(prompt_text)
                        completion_tokens = self._count_tokens(generated_subject_line)
                        total_token_usage["input_tokens"] += prompt_tokens
                        total_token_usage["output_tokens"] += completion_tokens
                    except Exception as e:
                        logger.error(f"Error generating subject line: {str(e)}")
                        generated_subject_line = f"Podcast Guest Opportunity - {campaign_data.get('campaign_name', 'Your Expertise')}"
                        prompt_tokens = 0
                        completion_tokens = 0
                else:
                    # Non-Claude/Gemini models
                    subject_prompt_template = PromptTemplate(
                        template=subject_line_template_content,
                        input_variables=list(subject_inputs.keys())
                    )
                    subject_chain = (
                        subject_prompt_template
                        | self.llm.with_structured_output(SubjectLine)
                    )
                    try:
                        formatted_subject_prompt = subject_prompt_template.format(**subject_inputs)
                        subject_result = await subject_chain.ainvoke(subject_inputs)
                        generated_subject_line = subject_result.subject

                        prompt_tokens = self._count_tokens(formatted_subject_prompt)
                        completion_tokens = self._count_tokens(generated_subject_line)
                        total_token_usage["input_tokens"] += prompt_tokens
                        total_token_usage["output_tokens"] += completion_tokens
                    except OutputParserException as ope:
                        logger.error(f"LLM output parsing failed for subject line: {ope}. Raw content: {ope.llm_output}")
                        generated_subject_line = f"Regarding {media_data.get('name', 'your podcast')}: Guest idea - {campaign_data.get('campaign_name', 'Expert Guest')}"
                    except Exception as e:
                        logger.error(f"Error generating subject line for {media_data.get('name')}: {e}", exc_info=True)
                        generated_subject_line = f"Regarding {media_data.get('name', 'your podcast')}: Guest idea - {campaign_data.get('campaign_name', 'Expert Guest')}"
 
        execution_time = time.time() - start_time
        return generated_email_body, generated_subject_line, total_token_usage, execution_time
 
    async def generate_pitch_for_match(
        self, 
        match_id: int, 
        pitch_template_id: str = "generic_pitch_v1",
        pitch_type: str = "initial",
        parent_pitch_gen_id: Optional[int] = None,
        follow_up_delay_days: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Orchestrates the pitch generation process for an approved match suggestion.
        Uses the specified pitch_template_id from the database.
        Supports multiple pitches per match with pitch_type and parent tracking.
        """
        logger.info(f"Starting pitch generation for match_id: {match_id} using template_id: {pitch_template_id}, type: {pitch_type}")
        
        result = {
            "status": "failed",
            "message": "An unexpected error occurred.",
            "pitch_gen_id": None,
            "review_task_id": None,
            "campaign_id": None,
            "media_id": None,
            "generated_at": datetime.utcnow().isoformat(),
            "pitch_text_preview": None,
            "subject_line_preview": None,
            "error_details": None
        }
 
        try:
            match_suggestion = await match_queries.get_match_suggestion_by_id_from_db(match_id)
            if not match_suggestion:
                result["message"] = f"Match suggestion {match_id} not found."
                return result
            
            if match_suggestion.get('status') != 'approved':
                result["message"] = f"Match suggestion {match_id} is not approved (current status: {match_suggestion.get('status')})."
                return result
 
            campaign_id = match_suggestion['campaign_id']
            media_id = match_suggestion['media_id']
            result["campaign_id"] = campaign_id
            result["media_id"] = media_id
 
            campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
            media_data = await media_queries.get_media_by_id_from_db(media_id)
 
            if not campaign_data or not media_data:
                result["message"] = "Campaign or Media data not found for the match."
                return result
 
            # Check if match_suggestion has a pre-selected best_matching_episode_id
            best_matching_episode_id = match_suggestion.get('best_matching_episode_id')

            if best_matching_episode_id:
                # Use the pre-selected episode from the match suggestion
                logger.info(f"Using pre-selected episode {best_matching_episode_id} from match suggestion")
                best_episode_data = await episode_queries.get_episode_by_id(best_matching_episode_id)
                if not best_episode_data:
                    logger.warning(f"Pre-selected episode {best_matching_episode_id} not found, falling back to selection")
                    best_episode_data, match_score = await self.select_best_episode(campaign_id, media_id)
                else:
                    # Use the match_score from the match_suggestion
                    match_score = match_suggestion.get('match_score', 0)
            else:
                # Fallback to selecting an episode if no pre-selected episode exists
                logger.info("No pre-selected episode in match suggestion, selecting best episode")
                best_episode_data, match_score = await self.select_best_episode(campaign_id, media_id)

            if not best_episode_data:
                result["message"] = "Could not find or select a best episode for pitching."
                return result

            logger.info(f"Using episode {best_episode_data.get('episode_id')} ('{best_episode_data.get('title')}') for pitching.")
 
            # Media kit content is now stored directly in the database
            media_kit_content = campaign_data.get('media_kit_content')
            if media_kit_content:
                logger.info(f"Using media kit content from database (length: {len(media_kit_content)} chars).")
            else:
                logger.info("No media kit content available for this campaign.")

            # Get the next sequence number for this match BEFORE pitch generation
            # This is needed for the subject line optimization (reusing initial pitch subject for follow-ups)
            sequence_number = await pitch_gen_queries.get_next_sequence_number(match_id)

            email_body, subject_line, token_usage, exec_time = await self.generate_pitch_from_template(
                campaign_data, media_data, best_episode_data, pitch_template_id, media_kit_content,
                parent_pitch_gen_id, pitch_type, follow_up_delay_days, match_id, sequence_number
            )

            if not email_body or not subject_line:
                result["message"] = "AI failed to generate complete pitch email or subject line."
                result["error_details"] = {"email_body_error": email_body, "subject_line_error": subject_line}
                return result
 
            # Check if this pitch type already exists for this match (except for custom)
            if pitch_type != 'custom':
                existing = await pitch_gen_queries.get_pitch_generation_by_match_and_type(match_id, pitch_type)
                if existing:
                    result["message"] = f"A {pitch_type} pitch already exists for match {match_id}"
                    result["error_details"] = {"existing_pitch_gen_id": existing['pitch_gen_id']}
                    return result

            # Set default follow_up_delay_days based on pitch type if not provided
            if follow_up_delay_days is None and pitch_type != 'initial':
                # Default delays for different follow-up types (in business days, excluding weekends)
                default_delays = {
                    'follow_up_1': 3,  # 3 business days after initial
                    'follow_up_2': 3,  # 3 business days after follow_up_1
                    'follow_up_3': 3,  # 3 business days after follow_up_2
                    'follow_up_4': 3,  # 3 business days after follow_up_3
                    'follow_up_breakup': 14,  # Breakup email could be longer wait
                }
                follow_up_delay_days = default_delays.get(pitch_type, 3)
                logger.info(f"Setting default follow_up_delay_days={follow_up_delay_days} for pitch_type={pitch_type}")
            
            pitch_gen_data = {
                "campaign_id": campaign_id,
                "media_id": media_id,
                "match_id": match_id,
                "pitch_type": pitch_type,
                "sequence_number": sequence_number,
                "parent_pitch_gen_id": parent_pitch_gen_id,
                "template_id": pitch_template_id,
                "draft_text": email_body,
                "ai_model_used": self.model_name,
                "pitch_topic": best_episode_data.get('title'),
                "temperature": 0.4,
                "generation_status": "draft",
                "send_ready_bool": False,
                "follow_up_delay_days": follow_up_delay_days
            }
            # AI-generated pitch, so generated_by = -2 (System AI)
            created_pitch_gen = await pitch_gen_queries.create_pitch_generation_in_db(pitch_gen_data, generated_by=-2)
            if not created_pitch_gen:
                result["message"] = "Failed to save pitch generation to database."
                return result
            result["pitch_gen_id"] = created_pitch_gen['pitch_gen_id']
            result["pitch_text_preview"] = email_body[:500] + "..." if len(email_body) > 500 else email_body
            result["subject_line_preview"] = subject_line
 
            # ========================================================================
            # PITCH GENERATION: Use verified emails from match_suggestions
            # Based on: podcast_contact_verifier.md v2.5 - Phase 5
            # ========================================================================
            # Use verified_recipient_emails from match (populated by Checkpoint #2)
            # Fallback to media.contact_email for backwards compatibility (old matches)
            verified_emails = match_suggestion.get('verified_recipient_emails')
            recipient_email = (
                verified_emails if verified_emails  # Use verified emails from match
                else media_data.get('contact_email')  # Fallback for old matches
            )
            # ========================================================================

            pitch_data = {
                "campaign_id": campaign_id,
                "media_id": media_id,
                "attempt_no": 1,
                "match_score": match_score,
                "matched_keywords": match_suggestion.get('matched_keywords'),
                "score_evaluated_at": datetime.utcnow(),
                "outreach_type": "cold_email",
                "recipient_email": recipient_email,  # Use verified emails (or fallback)
                "subject_line": subject_line,
                "body_snippet": email_body[:250],
                "pitch_gen_id": created_pitch_gen['pitch_gen_id'],
                "pitch_state": "generated",
                "client_approval_status": "pending_review"
            }
            # AI-generated pitches use created_by = -2 (system_ai)
            created_pitch = await pitch_queries.create_pitch_in_db(pitch_data, created_by=-2)
            if not created_pitch:
                result["message"] = "Failed to save initial pitch record to database."
                return result
 
            review_task_data = {
                "task_type": "pitch_review",
                "related_id": created_pitch_gen['pitch_gen_id'],
                "campaign_id": campaign_id,
                "status": "pending",
                "notes": f"Review generated pitch for campaign '{campaign_data.get('campaign_name')}' and podcast '{media_data.get('name')}'."
            }
            created_review_task = await review_task_queries.create_review_task_in_db(review_task_data)
            if created_review_task:
                result["review_task_id"] = created_review_task['review_task_id']
                logger.info(f"Created pitch review task {created_review_task['review_task_id']} for pitch generation {created_pitch_gen['pitch_gen_id']}.")
            else:
                logger.warning(f"Failed to create review task for pitch generation {created_pitch_gen['pitch_gen_id']}.")
 
            result["status"] = "success"
            result["message"] = "Pitch generated and review task created successfully."
            return result

        except Exception as e:
            logger.error(f"Overall error in pitch generation for match {match_id}: {e}", exc_info=True)
            result["message"] = f"An unhandled error occurred during pitch generation: {str(e)}"
            result["error_details"] = str(e)
            return result

    async def generate_pitches_for_matches_parallel(
        self,
        match_requests: List[Dict[str, Any]],
        progress_callback: Optional[callable] = None
    ) -> Dict[str, Any]:
        """
        Generate pitches for multiple matches in parallel using AsyncAnthropic client.

        This method delegates to the ParallelPitchGenerator service which implements:
        - Concurrent API calls with semaphore control (15 in-flight max)
        - Launch rate throttling (1.67 rps to stay within token limits)
        - Automatic retry with exponential backoff for rate limit errors

        Args:
            match_requests: List of dicts with keys:
                - match_id (required): The match suggestion ID
                - pitch_template_id (optional): Template to use (default: "generic_pitch_v1")
                - pitch_type (optional): Type of pitch (default: "initial")
                - parent_pitch_gen_id (optional): Parent for follow-ups
                - follow_up_delay_days (optional): Delay for follow-ups
            progress_callback: Optional callback function for progress updates

        Returns:
            Summary dict with:
                - total_requested: Number of pitches requested
                - successful: Number of successful generations
                - failed: Number of failed generations
                - duplicates: Number of duplicate pitches (already exist)
                - successful_pitches: List of successful results
                - failed_pitches: List of failed results
                - duplicate_pitches: List of duplicate results
                - total_token_usage: Aggregated token usage
                - elapsed_time_seconds: Total time taken
                - average_time_per_pitch: Average time per pitch

        Example:
            >>> requests = [
            ...     {"match_id": 1, "pitch_template_id": "generic_pitch_v1"},
            ...     {"match_id": 2, "pitch_template_id": "generic_pitch_v1"},
            ...     {"match_id": 3, "pitch_template_id": "custom_template"}
            ... ]
            >>> result = await generator_service.generate_pitches_for_matches_parallel(requests)
            >>> print(f"Generated {result['successful']}/{result['total_requested']} pitches")
        """
        from podcast_outreach.services.pitches.parallel_generator import parallel_pitch_generator
        from podcast_outreach.services.pitches.config import ENABLE_PARALLEL_GENERATION

        # Feature flag check
        if not ENABLE_PARALLEL_GENERATION:
            logger.warning("Parallel generation disabled via config, using sequential fallback")
            # Fall back to sequential generation
            results = []
            for req in match_requests:
                result = await self.generate_pitch_for_match(
                    match_id=req['match_id'],
                    pitch_template_id=req.get('pitch_template_id', 'generic_pitch_v1'),
                    pitch_type=req.get('pitch_type', 'initial'),
                    parent_pitch_gen_id=req.get('parent_pitch_gen_id'),
                    follow_up_delay_days=req.get('follow_up_delay_days')
                )
                results.append(result)

            # Convert to summary format
            successful = [r for r in results if r.get('status') == 'success']
            failed = [r for r in results if r.get('status') != 'success']

            return {
                "total_requested": len(match_requests),
                "successful": len(successful),
                "failed": len(failed),
                "duplicates": 0,
                "successful_pitches": successful,
                "failed_pitches": failed,
                "duplicate_pitches": [],
                "total_token_usage": {"input_tokens": 0, "output_tokens": 0},
                "elapsed_time_seconds": 0,
                "average_time_per_pitch": 0
            }

        # Use parallel generator
        logger.info(f"Using parallel generation for {len(match_requests)} pitches")
        return await parallel_pitch_generator.generate_batch_parallel(
            match_requests=match_requests,
            progress_callback=progress_callback
        )
