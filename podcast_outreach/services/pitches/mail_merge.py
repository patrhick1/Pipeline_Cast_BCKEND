# podcast_outreach/services/pitches/mail_merge.py

"""
Mail merge service for free users to create pitches from templates.
No AI required - just simple placeholder replacement.
"""

import re
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime

from podcast_outreach.database.queries import pitch_templates as template_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import media_kits as media_kits_queries

logger = logging.getLogger(__name__)


class MailMergeService:
    """
    Service to perform mail merge for email templates.
    Replaces placeholders with actual data from the database.
    """
    
    def __init__(self):
        self.placeholder_pattern = re.compile(r'\{([^}]+)\}')
    
    async def get_merge_data(
        self,
        match_id: int,
        user: Dict[str, Any]
    ) -> Dict[str, str]:
        """
        Gather all data needed for mail merge from the database.
        
        Args:
            match_id: The match suggestion ID
            user: Current user context
            
        Returns:
            Dictionary of placeholder names to values
        """
        merge_data = {}
        
        try:
            # Get match details
            match = await match_queries.get_match_suggestion_by_id_from_db(match_id)
            if not match:
                raise ValueError(f"Match {match_id} not found")
            
            campaign_id = match['campaign_id']
            media_id = match['media_id']
            
            # Get campaign data
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if campaign:
                merge_data['goal_note'] = campaign.get('goal_note', '')
                
                # Get client's actual name from people table
                person_id = campaign.get('person_id')
                if person_id:
                    person = await people_queries.get_person_by_id_from_db(person_id)
                    if person:
                        merge_data['client_name'] = person.get('full_name', campaign.get('campaign_name', ''))
                else:
                    merge_data['client_name'] = campaign.get('campaign_name', '')
                
                # Get media kit data for better bio and angles
                media_kit = await media_kits_queries.get_media_kit_by_campaign_id_from_db(campaign_id)
                if media_kit:
                    # Use introduction from media kit for client bio
                    merge_data['client_bio'] = media_kit.get('introduction', campaign.get('campaign_bio', ''))
                    merge_data['client_bio_short'] = (media_kit.get('introduction', campaign.get('campaign_bio', ''))[:150] + '...') if len(media_kit.get('introduction', campaign.get('campaign_bio', ''))) > 150 else media_kit.get('introduction', campaign.get('campaign_bio', ''))
                    
                    # Get talking points for angles
                    talking_points = media_kit.get('talking_points', [])
                    if talking_points and isinstance(talking_points, list) and len(talking_points) > 0:
                        # Format talking points as angles
                        angles_list = []
                        for point in talking_points[:3]:  # Get up to 3 talking points
                            if isinstance(point, dict):
                                title = point.get('title', '')
                                if title:
                                    angles_list.append(title)
                        merge_data['campaign_angles'] = ' • '.join(angles_list) if angles_list else campaign.get('campaign_angles', '')
                    else:
                        merge_data['campaign_angles'] = campaign.get('campaign_angles', '')
                else:
                    # Fallback to campaign data if no media kit
                    merge_data['client_bio'] = campaign.get('campaign_bio', '')
                    merge_data['client_bio_short'] = (campaign.get('campaign_bio', '')[:150] + '...') if len(campaign.get('campaign_bio', '')) > 150 else campaign.get('campaign_bio', '')
                    merge_data['campaign_angles'] = campaign.get('campaign_angles', '')
                
                # Format keywords as comma-separated
                keywords = campaign.get('campaign_keywords', [])
                if keywords:
                    merge_data['campaign_keywords_formatted'] = ', '.join(keywords)
                else:
                    merge_data['campaign_keywords_formatted'] = ''
                
                # Media kit snippet
                media_kit = campaign.get('media_kit_content', '')
                if media_kit:
                    merge_data['media_kit_snippet'] = (media_kit[:200] + '...') if len(media_kit) > 200 else media_kit
                else:
                    merge_data['media_kit_snippet'] = ''
            
            # Get media (podcast) data
            media = await media_queries.get_media_by_id_from_db(media_id)
            if media:
                merge_data['podcast_name'] = media.get('name', '')
                merge_data['podcast_category'] = media.get('category', '')
                merge_data['podcast_description'] = media.get('description', '')
                
                # Get first host name
                host_names = media.get('host_names', [])
                if host_names and len(host_names) > 0:
                    merge_data['host_name'] = host_names[0]
                else:
                    # If no host name, use generic greeting
                    merge_data['host_name'] = 'there'
            
            # Get most recent episode for this media
            episodes = await episode_queries.get_episodes_for_media_paginated(media_id, offset=0, limit=1)
            if episodes and len(episodes) > 0:
                episode = episodes[0]
                merge_data['episode_title'] = episode.get('title', '')
                merge_data['episode_guest_name'] = episode.get('guest_names', '')
                
                # Get first theme if available (no AI processing needed, just reading existing data)
                episode_themes = episode.get('episode_themes', [])
                if episode_themes and len(episode_themes) > 0:
                    merge_data['episode_theme'] = episode_themes[0]
                    merge_data['episode_topic'] = episode_themes[0]  # Alias for flexibility
                else:
                    merge_data['episode_theme'] = ''
                    merge_data['episode_topic'] = ''
                
                # Get first keyword if available
                episode_keywords = episode.get('episode_keywords', [])
                if episode_keywords and len(episode_keywords) > 0:
                    merge_data['episode_keyword'] = episode_keywords[0]
                else:
                    merge_data['episode_keyword'] = ''
                
                # Format date nicely
                publish_date = episode.get('publish_date')
                if publish_date:
                    if isinstance(publish_date, str):
                        merge_data['episode_date'] = publish_date
                    else:
                        merge_data['episode_date'] = publish_date.strftime('%B %d, %Y')
            else:
                # Provide defaults if no episodes
                merge_data['episode_title'] = 'your recent episode'
                merge_data['episode_guest_name'] = ''
                merge_data['episode_date'] = ''
                merge_data['episode_theme'] = ''
                merge_data['episode_topic'] = ''
                merge_data['episode_keyword'] = ''
            
            # Get user (sender) data
            if user.get('person_id'):
                person = await people_queries.get_person_by_id_from_db(user['person_id'])
                if person:
                    merge_data['client_email'] = person.get('email', '')
            
            # Add system data
            merge_data['current_date'] = datetime.now().strftime('%B %d, %Y')
            merge_data['current_month'] = datetime.now().strftime('%B')
            merge_data['current_year'] = str(datetime.now().year)
            
            # Clean up empty values
            for key in merge_data:
                if merge_data[key] is None:
                    merge_data[key] = ''
            
            return merge_data
            
        except Exception as e:
            logger.error(f"Error gathering merge data: {e}")
            raise
    
    async def merge_template(
        self,
        template_id: str,
        merge_data: Dict[str, str]
    ) -> Dict[str, str]:
        """
        Perform mail merge on a template.
        
        Args:
            template_id: The template to use
            merge_data: Dictionary of placeholder values
            
        Returns:
            Dictionary with merged subject and body
        """
        try:
            # Get template from database
            template = await template_queries.get_template_by_id(template_id)
            if not template:
                raise ValueError(f"Template {template_id} not found")
            
            if template.get('template_type') != 'email_template':
                raise ValueError(f"Template {template_id} is not an email template")
            
            # Get template body
            template_body = template.get('prompt_body', '')
            
            # Replace placeholders
            merged_body = self._replace_placeholders(template_body, merge_data)
            
            # Try to get subject template from database first
            subject = await self._get_subject_from_db(template_id, merge_data)
            
            # If no database subject, use generated one
            if not subject:
                subject = self._generate_subject_line(template_id, merge_data)
            
            return {
                'subject': subject,
                'body': merged_body,
                'template_used': template_id
            }
            
        except Exception as e:
            logger.error(f"Error merging template: {e}")
            raise
    
    async def _get_subject_from_db(
        self,
        template_id: str,
        merge_data: Dict[str, str]
    ) -> Optional[str]:
        """
        Get subject template from database and merge with data.
        
        Args:
            template_id: The template ID
            merge_data: Dictionary of placeholder values
            
        Returns:
            Merged subject string or None if not found
        """
        from podcast_outreach.database.connection import get_db_pool
        
        try:
            pool = await get_db_pool()
            
            # Query to get subject template
            query = """
                SELECT 
                    tm.subject_template,
                    tm.subject_variations
                FROM template_metadata tm
                WHERE tm.template_id = $1
            """
            
            async with pool.acquire() as conn:
                row = await conn.fetchrow(query, template_id)
                
                if not row or not row['subject_template']:
                    return None
                
                # Get primary template or random variation
                subject_template = row['subject_template']
                
                # Optionally use a variation for variety
                if row['subject_variations'] and len(row['subject_variations']) > 0:
                    import random
                    all_templates = [subject_template] + row['subject_variations']
                    subject_template = random.choice(all_templates)
                
                # Replace placeholders in subject
                subject = self._replace_placeholders(subject_template, merge_data)
                
                # Ensure subject line isn't too long
                if len(subject) > 70:
                    subject = subject[:67] + "..."
                
                return subject
                
        except Exception as e:
            logger.warning(f"Could not get subject from database: {e}")
            return None
    
    def _replace_placeholders(
        self,
        template: str,
        data: Dict[str, str]
    ) -> str:
        """
        Replace all {placeholders} in template with actual values.
        
        Args:
            template: Template string with {placeholders}
            data: Dictionary of values
            
        Returns:
            Merged string
        """
        def replace_func(match):
            placeholder = match.group(1)
            # Return the value if it exists, otherwise keep the placeholder
            return data.get(placeholder, match.group(0))
        
        return self.placeholder_pattern.sub(replace_func, template)
    
    def _generate_subject_line(
        self,
        template_id: str,
        merge_data: Dict[str, str]
    ) -> str:
        """
        Generate an appropriate subject line based on template type.
        
        Args:
            template_id: The template being used
            merge_data: Available data
            
        Returns:
            Subject line string
        """
        client_name = merge_data.get('client_name', 'Guest Expert')
        podcast_name = merge_data.get('podcast_name', 'your podcast')
        episode_title = merge_data.get('episode_title', '')
        episode_theme = merge_data.get('episode_theme', '')
        host_name = merge_data.get('host_name', '')
        
        # Template-specific subject lines with theme prioritization
        subject_templates = {
            'email_template_standard': [
                f"Great episode about {episode_theme} - {client_name} would add value" if episode_theme else f"Loved your episode on \"{episode_title}\" - {client_name} would be a great guest" if episode_title else f"{client_name} - Guest proposal for {podcast_name}",
                f"Your {episode_theme} discussion → {client_name} has insights to share" if episode_theme else f"Great conversation about {episode_title[:30]}..." if episode_title and len(episode_title) > 30 else None,
            ],
            'email_template_quick': [
                f"Quick thought on your {episode_theme} episode" if episode_theme else f"Quick thought after listening to {podcast_name}",
                f"Re: {episode_theme} - perfect guest for you" if episode_theme else f"Re: {episode_title[:40]}... - guest suggestion" if episode_title else f"Quick guest proposal for {podcast_name}",
            ],
            'email_template_topic_match': [
                f"Expert on {episode_theme} for {podcast_name}" if episode_theme else f"Your {episode_title} episode → perfect follow-up guest" if episode_title else f"Perfect guest for {podcast_name}",
                f"Following your {episode_theme} discussion - guest suggestion" if episode_theme else f"Building on your recent {podcast_name} episode" if episode_title else None,
            ],
            'email_template_followup': [
                f"Following up - {client_name} for {podcast_name}",
                f"Re: {client_name} as a guest on {podcast_name}",
            ]
        }
        
        # Get template-specific subjects or use defaults
        template_subjects = subject_templates.get(template_id, [])
        
        # Filter out None values and pick the first valid one
        valid_subjects = [s for s in template_subjects if s]
        
        if valid_subjects:
            # Use the first valid subject
            subject = valid_subjects[0]
        else:
            # Default fallback
            if 'followup' in template_id:
                subject = f"Re: {client_name} as a guest on {podcast_name}"
            elif 'quick' in template_id:
                subject = f"Quick guest proposal for {podcast_name}"
            elif 'topic' in template_id:
                category = merge_data.get('podcast_category', '')
                if category:
                    subject = f"Perfect {category} expert for {podcast_name}"
                else:
                    subject = f"Perfect guest for {podcast_name}"
            else:
                subject = f"{client_name} - Guest proposal for {podcast_name}"
        
        # Ensure subject line isn't too long (recommended max 60-70 chars)
        if len(subject) > 70:
            subject = subject[:67] + "..."
            
        return subject
    
    async def get_available_templates(
        self,
        target_media_type: str = 'podcast'
    ) -> List[Dict[str, Any]]:
        """
        Get list of available email templates for free users.
        
        Args:
            target_media_type: Type of media (podcast, blog, etc.)
            
        Returns:
            List of template info with metadata
        """
        from podcast_outreach.database.connection import get_db_pool
        
        try:
            pool = await get_db_pool()
            
            query = """
                SELECT 
                    pt.template_id,
                    pt.tone,
                    pt.language_code,
                    tm.display_name,
                    tm.description,
                    tm.use_case,
                    tm.sort_order,
                    SUBSTRING(pt.prompt_body, 1, 150) || '...' as preview
                FROM pitch_templates pt
                LEFT JOIN template_metadata tm ON pt.template_id = tm.template_id
                WHERE pt.template_type = 'email_template'
                AND (pt.target_media_type = $1 OR pt.target_media_type IS NULL)
                ORDER BY COALESCE(tm.sort_order, 999), pt.created_at DESC
            """
            
            async with pool.acquire() as conn:
                rows = await conn.fetch(query, target_media_type)
                
                templates = []
                for row in rows:
                    templates.append({
                        'template_id': row['template_id'],
                        'display_name': row['display_name'] or row['template_id'],
                        'description': row['description'] or '',
                        'use_case': row['use_case'] or '',
                        'tone': row['tone'],
                        'preview': row['preview'],
                        'sort_order': row['sort_order'] or 999
                    })
                
                return templates
                
        except Exception as e:
            logger.error(f"Error fetching available templates: {e}")
            return []
    
    async def preview_template(
        self,
        template_id: str,
        match_id: int,
        user: Dict[str, Any]
    ) -> Dict[str, str]:
        """
        Preview how a template will look with actual data.
        
        Args:
            template_id: Template to preview
            match_id: Match to use for data
            user: Current user context
            
        Returns:
            Merged subject and body for preview
        """
        try:
            # Get merge data
            merge_data = await self.get_merge_data(match_id, user)
            
            # Merge template
            result = await self.merge_template(template_id, merge_data)
            
            return result
            
        except Exception as e:
            logger.error(f"Error previewing template: {e}")
            raise


# Singleton instance
mail_merge_service = MailMergeService()