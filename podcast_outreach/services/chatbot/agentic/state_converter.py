# podcast_outreach/services/chatbot/agentic/state_converter.py

from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timezone
import json
import logging

from .bucket_definitions import INFORMATION_BUCKETS
from .db_summary_builder import build_complete_summary_from_db

logger = logging.getLogger(__name__)

class StateConverter:
    """
    Converts between legacy chatbot state format and new agentic state format
    
    Legacy format uses:
    - Phases (introduction, basic_info, experience, etc.)
    - Extracted data as flat dictionary
    - Question tracking
    
    Agentic format uses:
    - Buckets with validation and confidence
    - Structured state with corrections
    - Intelligent context
    """
    
    def __init__(self):
        # Phase to bucket mapping
        self.phase_to_buckets = {
            'introduction': ['full_name', 'email'],
            'basic_info': ['current_role', 'company', 'linkedin_url'],
            'experience': ['years_experience', 'expertise_keywords', 'professional_bio'],
            'achievements': ['success_stories', 'achievements'],
            'podcast_fit': ['podcast_topics', 'unique_perspective', 'target_audience'],
            'speaking_experience': ['media_experience', 'speaking_experience'],
            'content_ideas': ['interesting_hooks', 'controversial_takes'],
            'additional_info': ['website', 'fun_fact']
        }
        
        # Legacy field to bucket mapping - comprehensive mapping
        self.field_to_bucket = {
            # Name variations
            'name': 'full_name',
            'full_name': 'full_name',
            
            # Contact info
            'email': 'email',
            'phone': 'phone',
            'linkedin': 'linkedin_url',
            'linkedin_url': 'linkedin_url',
            'website': 'website',
            'social_media': 'social_media',
            
            # Professional info
            'role': 'current_role',
            'current_role': 'current_role',
            'company': 'company',
            'organization': 'company',  # Alternative field name
            'years_experience': 'years_experience',
            'years': 'years_experience',  # Alternative field name
            'bio': 'professional_bio',
            'professional_bio': 'professional_bio',
            
            # Expertise
            'expertise': 'expertise_keywords',
            'expertise_keywords': 'expertise_keywords',
            'achievements': 'achievements',
            'success_stories': 'success_stories',
            'unique_perspective': 'unique_perspective',
            'differentiator': 'unique_perspective',  # Alternative field name
            
            # Podcast focus
            'topics': 'podcast_topics',
            'podcast_topics': 'podcast_topics',
            'audience': 'target_audience',
            'target_audience': 'target_audience',
            'key_message': 'key_message',
            'media_experience': 'media_experience',
            'speaking_experience': 'speaking_experience',
            
            # Additional info
            'hooks': 'interesting_hooks',
            'interesting_hooks': 'interesting_hooks',
            'controversial_takes': 'controversial_takes',
            'fun_fact': 'fun_fact',
            'scheduling_preference': 'scheduling_preference',
            'promotion_items': 'promotion_items',
            'ideal_podcast': 'ideal_podcast'
        }
        
        # Canonical mapping from bucket to primary field for saving state
        self.bucket_to_primary_field = {
            'full_name': 'full_name',
            'email': 'email',
            'phone': 'phone',
            'linkedin_url': 'linkedin_url',
            'website': 'website',
            'social_media': 'social_media',
            'current_role': 'current_role',
            'company': 'company',
            'professional_bio': 'professional_bio',
            'years_experience': 'years_experience',
            'expertise_keywords': 'expertise_keywords',
            'success_stories': 'success_stories',
            'achievements': 'achievements',
            'unique_perspective': 'unique_perspective',
            'podcast_topics': 'podcast_topics',
            'target_audience': 'target_audience',
            'key_message': 'key_message',
            'speaking_experience': 'speaking_experience',
            'media_experience': 'media_experience',
            'interesting_hooks': 'interesting_hooks',
            'controversial_takes': 'controversial_takes',
            'fun_fact': 'fun_fact',
            'scheduling_preference': 'scheduling_preference',
            'promotion_items': 'promotion_items',
            'ideal_podcast': 'ideal_podcast'
        }
    
    def legacy_to_agentic(self, legacy_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert legacy conversation data to agentic format
        
        Args:
            legacy_data: Legacy format conversation data
            
        Returns:
            Agentic format state dictionary
        """
        try:
            # Extract core information
            person_id = legacy_data.get('person_id', 0)
            campaign_id = legacy_data.get('campaign_id', '')
            conversation_id = str(legacy_data.get('conversation_id', ''))
            
            # Parse JSON fields if they're strings
            messages = legacy_data.get('messages', [])
            if isinstance(messages, str):
                messages = json.loads(messages)
            
            extracted_data = legacy_data.get('extracted_data', {})
            if isinstance(extracted_data, str):
                extracted_data = json.loads(extracted_data)
                
            conversation_metadata = legacy_data.get('conversation_metadata', {})
            if isinstance(conversation_metadata, str):
                conversation_metadata = json.loads(conversation_metadata)
            
            # Debug logging
            logger.info(f"StateConverter - legacy_data keys: {list(legacy_data.keys())}")
            logger.info(f"StateConverter - conversation_metadata: {conversation_metadata}")
            logger.info(f"StateConverter - awaiting_confirmation from metadata: {conversation_metadata.get('awaiting_confirmation')}")
            logger.info(f"StateConverter - is_reviewing from metadata: {conversation_metadata.get('is_reviewing')}")
            
            # Convert messages
            agentic_messages = self._convert_messages(messages)
            
            # Convert extracted data to buckets
            buckets = self._convert_extracted_data_to_buckets(
                extracted_data,
                legacy_data.get('conversation_phase', 'introduction')
            )
            
            # Build agentic state
            agentic_state = {
                'person_id': person_id,
                'campaign_id': campaign_id,
                'conversation_id': conversation_id,
                'session_id': conversation_id,
                'company_id': campaign_id,  # For compatibility
                'buckets': buckets,
                'messages': agentic_messages,
                'user_corrections': [],
                'completion_signals': [],
                'context_summary': self._generate_context_summary(legacy_data),
                'created_at': legacy_data.get('created_at', datetime.utcnow().isoformat()),
                'last_updated': datetime.utcnow().isoformat(),
                'is_complete': legacy_data.get('status') == 'completed',
                'completion_confirmed': conversation_metadata.get('completion_confirmed', False),
                'is_reviewing': conversation_metadata.get('is_reviewing', False),
                'awaiting_confirmation': conversation_metadata.get('awaiting_confirmation'),
                'communication_style': {},
                'db_extracted_data': extracted_data,  # Preserve original DB data
                'skipped_optional_buckets': conversation_metadata.get('skipped_optional_buckets', [])
            }
            
            return agentic_state
            
        except Exception as e:
            logger.error(f"Error converting legacy to agentic: {e}")
            # Return minimal valid state
            return {
                'person_id': legacy_data.get('person_id', 0),
                'campaign_id': legacy_data.get('campaign_id', ''),
                'buckets': {},
                'messages': [],
                'last_updated': datetime.utcnow().isoformat()
            }
    
    def agentic_to_legacy_response(self, response: str, new_state: Dict[str, Any], old_conversation_data: Dict[str, Any]) -> Dict[str, Any]:
        """Convert agentic response to legacy format, merging state to prevent data loss."""
        try:
            # Build extracted data from only the buckets updated in the current turn
            new_extracted = self._convert_buckets_to_extracted_data(new_state.get('buckets', {}))

            # Merge with previously saved data to prevent overwriting full state with partial state
            old_extracted = old_conversation_data.get('extracted_data') or {}
            if isinstance(old_extracted, str):
                try:
                    old_extracted = json.loads(old_extracted)
                except json.JSONDecodeError:
                    old_extracted = {}
            
            merged_extracted = self._merge_extracted_data(old_extracted, new_extracted)

            # Determine phase and progress from the most complete state available
            phase = self._determine_phase_from_buckets(new_state.get('buckets', {}), old_conversation_data.get('phase', 'introduction'))
            
            # Calculate progress but ensure it never decreases (monotonic)
            new_progress = self._calculate_progress(new_state.get('buckets', {}))
            old_progress = float(old_conversation_data.get('progress', 0))
            
            # Also compute progress from the merged extracted_data perspective
            merged_buckets = self._convert_extracted_data_to_buckets(
                merged_extracted,
                old_conversation_data.get('phase', 'introduction')
            )
            merged_progress = self._calculate_progress(merged_buckets)
            
            # Use the maximum of all three to ensure monotonic progress
            progress = max(old_progress, new_progress, merged_progress)  # Never allow progress to decrease

            # Extract keywords and topics from the merged data
            keywords, topics, keyword_count = self._extract_keywords_topics(merged_extracted)
            
            # Get quick replies from the new state
            quick_replies = new_state.get('quick_replies') or []

            # Make the buckets_filled counter monotonic to prevent shrinkage
            prev_filled = 0
            meta = old_conversation_data.get('conversation_metadata') or {}
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta) if meta else {}
                except json.JSONDecodeError:
                    meta = {}
            prev_filled = int(meta.get('buckets_filled', 0) or 0)
            
            # The new count is the max of the previous count and the current count from merged data
            # This is a rough proxy but ensures the number never regresses.
            merged_bucket_count = max(
                prev_filled,
                len([k for k, v in merged_extracted.items() if v])
            )

            # Check if LinkedIn analysis was completed (indicated by presence of LinkedIn-sourced buckets)
            linkedin_analysis_complete = False
            if 'linkedin_url' in merged_extracted or 'linkedin' in merged_extracted:
                # Check for buckets typically filled by LinkedIn analysis
                linkedin_derived_fields = ['headline', 'summary', 'followers_count', 'years_experience', 
                                         'success_stories', 'has_professional_summary', 'has_expertise']
                if any(field in merged_extracted for field in linkedin_derived_fields):
                    linkedin_analysis_complete = True
            
            # Prepare metadata dict
            metadata_dict = {
                'is_agentic': True,
                'buckets_filled': merged_bucket_count,
                'completion_confirmed': new_state.get('completion_confirmed', False),
                'is_reviewing': new_state.get('is_reviewing', False),
                'awaiting_confirmation': new_state.get('awaiting_confirmation'),
                'skipped_optional_buckets': new_state.get('skipped_optional_buckets', []),
                'linkedin_analysis_complete': linkedin_analysis_complete
            }
            
            return {
                'bot_message': response,
                'extracted_data': merged_extracted,
                'progress': progress,
                'phase': phase,
                'keywords_found': keyword_count,
                'keywords': keywords,
                'topics': topics,
                'quick_replies': quick_replies,
                'ready_for_completion': new_state.get('completion_confirmed', False),
                'awaiting_confirmation': new_state.get('awaiting_confirmation'),
                'metadata': metadata_dict,
                'conversation_metadata': metadata_dict  # Write to both keys for compatibility
            }
            
        except Exception as e:
            logger.error(f"Error converting agentic to legacy response: {e}", exc_info=True)
            return {
                'bot_message': response,
                'extracted_data': old_conversation_data.get('extracted_data', {}),
                'progress': old_conversation_data.get('progress', 0),
                'phase': 'error',
                'keywords_found': 0,
                'quick_replies': []
            }

    def _merge_extracted_data(self, old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
        """Deep-merge extracted_data so we don't lose previously saved fields."""
        if not old:
            return new or {}
        if not new:
            return old

        merged = dict(old)

        for k, v in new.items():
            if k == 'topics' and isinstance(v, dict):
                ov = merged.get('topics', {})
                if isinstance(ov, dict):
                    tmp = dict(ov)
                    for tk, tv in v.items():
                        if isinstance(tv, list) and isinstance(tmp.get(tk), list):
                            seen = set()
                            combined = []
                            for item in (tmp[tk] + tv):
                                key = json.dumps(item, sort_keys=True) if isinstance(item, (dict, list)) else str(item)
                                if key not in seen:
                                    seen.add(key)
                                    combined.append(item)
                            tmp[tk] = combined
                        else:
                            tmp[tk] = tv
                    merged['topics'] = tmp
                else:
                    merged['topics'] = v
            elif k == 'social_media' and isinstance(v, list) and isinstance(merged.get('social_media'), list):
                existing = merged['social_media']
                seen = set(json.dumps(x, sort_keys=True) if isinstance(x, (dict, list)) else str(x) for x in existing)
                for item in v:
                    key = json.dumps(item, sort_keys=True) if isinstance(item, (dict, list)) else str(item)
                    if key not in seen:
                        existing.append(item)
                        seen.add(key)
                merged['social_media'] = existing
            elif isinstance(v, list) and isinstance(merged.get(k), list):
                existing = merged[k]
                seen = set(json.dumps(x, sort_keys=True) if isinstance(x, (dict, list)) else str(x) for x in existing)
                for item in v:
                    key = json.dumps(item, sort_keys=True) if isinstance(item, (dict, list)) else str(item)
                    if key not in seen:
                        existing.append(item)
                        seen.add(key)
                merged[k] = existing
            else:
                merged[k] = v

        return merged
    
    def agentic_summary_to_legacy(self, summary: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert agentic summary to legacy format
        
        Args:
            summary: Agentic conversation summary
            
        Returns:
            Legacy format summary
        """
        return {
            'completion_percentage': summary.get('completion_percentage', 0),
            'filled_fields': summary.get('filled_buckets', 0),
            'total_fields': summary.get('total_buckets', 20),
            'key_information': summary.get('key_information', {}),
            'quality_scores': summary.get('quality_scores', {}),
            'is_complete': summary.get('completion_percentage', 0) >= 80,
            'metadata': {
                'is_agentic': True,
                'empty_required': summary.get('empty_required_buckets', [])
            }
        }
    
    def _convert_messages(self, legacy_messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert legacy messages to agentic format"""
        converted = []
        
        for msg in legacy_messages:
            converted.append({
                'role': 'user' if msg.get('type') == 'user' else 'assistant',
                'content': msg.get('content', ''),
                'timestamp': msg.get('timestamp', datetime.utcnow().isoformat())
            })
        
        return converted
    
    def _convert_extracted_data_to_buckets(
        self,
        extracted_data: Dict[str, Any],
        current_phase: str
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Convert legacy extracted data to bucket format - handles nested database structures"""
        buckets = {}
        
        # Debug logging
        logger.debug(f"Converting extracted_data to buckets. Keys: {list(extracted_data.keys())}")
        if 'topics' in extracted_data:
            logger.debug(f"Topics structure: {extracted_data['topics']}")
        if 'key_message' in extracted_data:
            logger.debug(f"Direct key_message: {extracted_data['key_message']}")
        
        # Helper function to create bucket entry
        def create_entry(value, source='database'):
            return {
                'value': value,
                'confidence': 0.9,
                'timestamp': datetime.utcnow().isoformat(),
                'source': source,
                'is_corrected': False
            }
        
        # 1. Handle contact_info nested structure
        if 'contact_info' in extracted_data and isinstance(extracted_data['contact_info'], dict):
            contact_info = extracted_data['contact_info']
            if contact_info.get('fullName'):
                buckets['full_name'] = [create_entry(contact_info['fullName'])]
            if contact_info.get('email'):
                buckets['email'] = [create_entry(contact_info['email'])]
            if contact_info.get('phone'):
                buckets['phone'] = [create_entry(contact_info['phone'])]
            if contact_info.get('linkedin_url'):
                buckets['linkedin_url'] = [create_entry(contact_info['linkedin_url'])]
            if contact_info.get('website'):
                buckets['website'] = [create_entry(contact_info['website'])]
            if contact_info.get('socialMedia') and isinstance(contact_info['socialMedia'], list):
                # Preserve the structure of social media data
                buckets['social_media'] = [create_entry(item) for item in contact_info['socialMedia']]
        
        # 2. Handle professional_bio nested structure
        if 'professional_bio' in extracted_data and isinstance(extracted_data['professional_bio'], dict):
            prof_bio = extracted_data['professional_bio']
            if prof_bio.get('about_work'):
                buckets['professional_bio'] = [create_entry(prof_bio['about_work'])]
            if prof_bio.get('expertise_topics') and isinstance(prof_bio['expertise_topics'], list):
                if 'expertise_keywords' not in buckets:
                    buckets['expertise_keywords'] = []
                buckets['expertise_keywords'].extend([create_entry(topic) for topic in prof_bio['expertise_topics']])
            if prof_bio.get('fullName') and 'full_name' not in buckets:
                buckets['full_name'] = [create_entry(prof_bio['fullName'])]
        
        # 3. Handle topics structure
        if 'topics' in extracted_data and isinstance(extracted_data['topics'], dict):
            topics = extracted_data['topics']
            if topics.get('suggested') and isinstance(topics['suggested'], list):
                # Handle nested array structure [[topics]] that comes from DB
                suggested_topics = topics['suggested']
                if suggested_topics and isinstance(suggested_topics[0], list):
                    # Flatten nested array
                    flat_topics = suggested_topics[0] if suggested_topics else []
                else:
                    flat_topics = suggested_topics
                
                buckets['podcast_topics'] = [create_entry(topic) for topic in flat_topics if topic]
                logger.info(f"Loaded {len(buckets['podcast_topics'])} podcast topics from 'topics.suggested' field")
            # Handle both key_messages and key_message
            if topics.get('key_messages'):
                km = topics['key_messages']
                if isinstance(km, list):
                    buckets['key_message'] = [create_entry(x) for x in km if x]
                else:
                    buckets['key_message'] = [create_entry(km)]
            elif topics.get('key_message'):
                buckets['key_message'] = [create_entry(topics['key_message'])]
        
        # 3b. Also check for direct key_message field (DB stores it at top level too)
        if 'key_message' not in buckets and 'key_message' in extracted_data:
            if extracted_data['key_message']:
                buckets['key_message'] = [create_entry(extracted_data['key_message'])]
                logger.info("Loaded key_message from top-level field")
        
        # 3b. FALLBACK: Also check for direct podcast_topics field (in case of old data)
        if 'podcast_topics' not in buckets and 'podcast_topics' in extracted_data:
            if isinstance(extracted_data['podcast_topics'], list):
                buckets['podcast_topics'] = [create_entry(topic) for topic in extracted_data['podcast_topics'] if topic]
                logger.info(f"Loaded {len(buckets['podcast_topics'])} podcast topics from FALLBACK 'podcast_topics' field")
        
        # 4. Handle stories array (DB stores as 'stories', not 'success_stories')
        if 'stories' in extracted_data and isinstance(extracted_data['stories'], list):
            buckets['success_stories'] = []
            for story in extracted_data['stories']:
                if isinstance(story, dict):
                    story_text = story.get('subject', '')
                    if story.get('result'):
                        story_text = f"{story_text} - {story['result']}" if story_text else story['result']
                    if story.get('challenge'):
                        story_text = f"{story_text}. Challenge: {story['challenge']}"
                    if story_text:
                        buckets['success_stories'].append(create_entry(story_text))
                elif isinstance(story, str) and story:
                    buckets['success_stories'].append(create_entry(story))
            if buckets['success_stories']:
                logger.info(f"Loaded {len(buckets['success_stories'])} success stories from 'stories' field")
        
        # 4b. FALLBACK: Also check for success_stories field (in case of old data)
        if 'success_stories' not in buckets and 'success_stories' in extracted_data:
            if isinstance(extracted_data['success_stories'], list):
                buckets['success_stories'] = [create_entry(story) for story in extracted_data['success_stories'] if story]
                logger.info(f"Loaded {len(buckets['success_stories'])} success stories from FALLBACK 'success_stories' field")
        
        # 5. Handle achievements array
        if 'achievements' in extracted_data and isinstance(extracted_data['achievements'], list):
            buckets['achievements'] = []
            for achievement in extracted_data['achievements']:
                if isinstance(achievement, dict) and achievement.get('description'):
                    buckets['achievements'].append(create_entry(achievement['description']))
                elif isinstance(achievement, str) and achievement:
                    buckets['achievements'].append(create_entry(achievement))
        
        # 6. Handle keywords structure
        if 'keywords' in extracted_data and isinstance(extracted_data['keywords'], dict):
            keywords = extracted_data['keywords']
            all_keywords = []
            for ktype in ['explicit', 'implicit', 'contextual']:
                if ktype in keywords and isinstance(keywords[ktype], list):
                    all_keywords.extend(keywords[ktype])
            if all_keywords and 'expertise_keywords' not in buckets:
                buckets['expertise_keywords'] = [create_entry(kw) for kw in all_keywords[:10]]
        
        # 7. Handle media_experience structure
        if 'media_experience' in extracted_data and isinstance(extracted_data['media_experience'], dict):
            media_exp = extracted_data['media_experience']
            if media_exp.get('previous_podcasts'):
                buckets['media_experience'] = [create_entry(media_exp['previous_podcasts'])]
            if media_exp.get('speaking_experience'):
                buckets['speaking_experience'] = [create_entry(media_exp['speaking_experience'])]
        
        # 8. Handle LinkedIn-derived fields to ensure they're restored
        # These fields indicate LinkedIn analysis was completed
        linkedin_fields_mapping = {
            'headline': 'headline',
            'summary': 'professional_bio',  # LinkedIn summary often maps to professional bio
            'followers_count': 'followers_count',
            'has_professional_summary': 'has_professional_summary',
            'has_expertise': 'has_expertise',
            'has_stories': 'has_stories',
            'analysis_complete': 'analysis_complete'
        }
        
        for field, bucket_id in linkedin_fields_mapping.items():
            if field in extracted_data and extracted_data[field]:
                # Create bucket entry if it doesn't exist
                if bucket_id not in buckets:
                    buckets[bucket_id] = [create_entry(extracted_data[field], source='linkedin')]
        
        # 9. Handle direct top-level fields using original mapping
        for field, value in extracted_data.items():
            if value and field in self.field_to_bucket:
                bucket_id = self.field_to_bucket[field]
                # Skip if already populated from nested structure
                if bucket_id not in buckets:
                    if isinstance(value, list):
                        buckets[bucket_id] = [create_entry(item) for item in value if item]
                    else:
                        buckets[bucket_id] = [create_entry(value)]
        
        # 9. Handle special fields that might be stored differently
        if 'unique_value' in extracted_data and extracted_data['unique_value'] and 'unique_perspective' not in buckets:
            buckets['unique_perspective'] = [create_entry(extracted_data['unique_value'])]
        
        if 'topics_can_discuss' in extracted_data and extracted_data['topics_can_discuss']:
            if 'podcast_topics' not in buckets:
                buckets['podcast_topics'] = []
            if isinstance(extracted_data['topics_can_discuss'], list):
                buckets['podcast_topics'].extend([create_entry(topic) for topic in extracted_data['topics_can_discuss']])
            else:
                buckets['podcast_topics'].append(create_entry(extracted_data['topics_can_discuss']))
        
        if 'promotion_preferences' in extracted_data and extracted_data['promotion_preferences'] and 'promotion_items' not in buckets:
            buckets['promotion_items'] = [create_entry(extracted_data['promotion_preferences'])]
        
        # Log restoration for debugging
        if buckets:
            logger.info(f"Restored {len(buckets)} buckets from database after server restart")
            filled_required = sum(1 for bid in ['full_name', 'email', 'current_role', 'professional_bio', 
                                               'expertise_keywords', 'podcast_topics', 'success_stories'] 
                                if bid in buckets and buckets[bid])
            logger.info(f"Restored {filled_required} required buckets")
        
        return buckets
    
    def _convert_buckets_to_extracted_data(
        self,
        buckets: Dict[str, List[Dict[str, Any]]]
    ) -> Dict[str, Any]:
        """Convert agentic buckets back to legacy extracted data"""
        extracted = {}
        
        # Debug logging
        if 'key_message' in buckets:
            logger.info(f"Converting key_message bucket with {len(buckets['key_message'])} entries")
            if buckets['key_message']:
                logger.info(f"Key message value: {buckets['key_message'][-1]}")
        
        # Use the canonical mapping for saving
        bucket_to_field = self.bucket_to_primary_field
        
        for bucket_id, entries in buckets.items():
            if entries:
                # Get the latest value
                latest = entries[-1]
                # Handle different entry formats
                if isinstance(latest, dict):
                    value = latest.get('value')
                elif hasattr(latest, 'value'):
                    value = latest.value
                else:
                    value = latest
                
                # Use original field name if available
                field_name = bucket_to_field.get(bucket_id, bucket_id)
                
                # Handle multiple values
                bucket_def = INFORMATION_BUCKETS.get(bucket_id)
                if len(entries) > 1 and bucket_def and bucket_def.allow_multiple:
                    values = []
                    for e in entries:
                        if isinstance(e, dict):
                            values.append(e.get('value'))
                        elif hasattr(e, 'value'):
                            values.append(e.value)
                        else:
                            values.append(e)
                    extracted[field_name] = values
                else:
                    extracted[field_name] = value
                
                # Special handling for key_message - ensure it's stored in topics structure
                if bucket_id == 'key_message' and value:
                    if 'topics' not in extracted:
                        extracted['topics'] = {}
                    extracted['topics']['key_message'] = value
                
                # Special handling for social_media - preserve structure
                if bucket_id == 'social_media':
                    seq = [value] if 'values' not in locals() else values
                    extracted['social_media'] = seq
        
        # CRITICAL FIX: Handle field name mismatches to prevent data loss
        # These buckets load from different field names than they save to
        
        # 1. Fix success_stories: loads from 'stories' but was saving to 'success_stories'
        if 'success_stories' in buckets and buckets['success_stories']:
            stories_list = []
            for entry in buckets['success_stories']:
                if isinstance(entry, dict):
                    story_value = entry.get('value')
                elif hasattr(entry, 'value'):
                    story_value = entry.value
                else:
                    story_value = entry
                if story_value and story_value != "none":
                    stories_list.append(story_value)
            
            if stories_list:
                # Save as 'stories' to match the load expectation
                extracted['stories'] = stories_list
                # Remove the incorrect field name if present
                if 'success_stories' in extracted:
                    del extracted['success_stories']
                logger.info(f"Fixed success_stories persistence: saving {len(stories_list)} stories to 'stories' field")
        
        # 2. Fix podcast_topics: loads from 'topics' structure but was saving to 'podcast_topics'
        if 'podcast_topics' in buckets and buckets['podcast_topics']:
            topics_list = []
            for entry in buckets['podcast_topics']:
                if isinstance(entry, dict):
                    topic_value = entry.get('value')
                elif hasattr(entry, 'value'):
                    topic_value = entry.value
                else:
                    topic_value = entry
                if topic_value and topic_value != "none":
                    topics_list.append(topic_value)
            
            if topics_list:
                # Ensure topics structure exists
                if 'topics' not in extracted:
                    extracted['topics'] = {}
                # Save in the structure that matches the loader expectation
                extracted['topics']['suggested'] = topics_list
                # Keep podcast_topics for backward compatibility if it's not redundant
                # but prioritize the topics.suggested structure
                if 'podcast_topics' in extracted and extracted.get('podcast_topics') == topics_list:
                    # Remove redundant field to avoid confusion
                    del extracted['podcast_topics']
                logger.info(f"Fixed podcast_topics persistence: saving {len(topics_list)} topics to 'topics.suggested' field")
        
        # 3. Fix unique_perspective: ensure consistent naming
        # The bucket is 'unique_perspective' but sometimes saved as 'differentiator'
        if 'unique_perspective' in buckets and buckets['unique_perspective']:
            # Get the value
            perspective_value = None
            entries = buckets['unique_perspective']
            if entries:
                latest = entries[-1]
                if isinstance(latest, dict):
                    perspective_value = latest.get('value')
                elif hasattr(latest, 'value'):
                    perspective_value = latest.value
                else:
                    perspective_value = latest
            
            if perspective_value and perspective_value != "none":
                # Save as both for compatibility
                extracted['unique_perspective'] = perspective_value
                extracted['differentiator'] = perspective_value
                logger.info("Fixed unique_perspective persistence: saving to both 'unique_perspective' and 'differentiator' fields")
        
        # 4. Fix LinkedIn URL persistence: ensure it's saved in contact_info structure
        if 'linkedin_url' in buckets and buckets['linkedin_url']:
            # Get the value
            linkedin_value = None
            entries = buckets['linkedin_url']
            if entries:
                latest = entries[-1]
                if isinstance(latest, dict):
                    linkedin_value = latest.get('value')
                elif hasattr(latest, 'value'):
                    linkedin_value = latest.value
                else:
                    linkedin_value = latest
            
            if linkedin_value and linkedin_value != "none":
                # Ensure contact_info structure exists
                if 'contact_info' not in extracted:
                    extracted['contact_info'] = {}
                # Save LinkedIn URL in contact_info for proper restoration
                extracted['contact_info']['linkedin_url'] = linkedin_value
                # Also save at top level for backward compatibility
                if 'linkedin_url' not in extracted:
                    extracted['linkedin_url'] = linkedin_value
                logger.debug(f"Ensured LinkedIn URL persistence: {linkedin_value}")
        
        # 5. Preserve LinkedIn analysis metadata if present in state
        # This helps track that LinkedIn analysis was already completed
        if 'linkedin_analysis_status' in buckets and buckets['linkedin_analysis_status']:
            entries = buckets['linkedin_analysis_status']
            if entries:
                latest = entries[-1]
                if isinstance(latest, dict):
                    status_value = latest.get('value')
                else:
                    status_value = latest if not hasattr(latest, 'value') else latest.value
                
                if status_value:
                    extracted['linkedin_analysis_status'] = status_value
                    logger.debug(f"Preserved LinkedIn analysis status: {status_value}")
        
        # Also check for fields that indicate LinkedIn analysis was done
        linkedin_indicator_fields = ['headline', 'summary', 'followers_count', 'has_professional_summary']
        if any(field in extracted for field in linkedin_indicator_fields):
            if 'linkedin_analysis_status' not in extracted:
                extracted['linkedin_analysis_status'] = 'success'
                logger.debug("Inferred LinkedIn analysis was completed based on presence of LinkedIn-specific fields")
        
        # Log the final extracted data structure for debugging
        logger.debug(f"Final extracted_data keys after fixes: {list(extracted.keys())}")
        if 'topics' in extracted:
            logger.debug(f"Topics structure: {list(extracted['topics'].keys())}")
        
        return extracted
    
    def _determine_phase_from_buckets(
        self,
        buckets: Dict[str, List[Any]],
        current_phase: str
    ) -> str:
        """Determine the appropriate phase based on filled buckets"""
        
        # Count filled buckets per phase
        phase_completion = {}
        
        for phase, phase_buckets in self.phase_to_buckets.items():
            filled = sum(1 for b in phase_buckets if b in buckets and buckets[b])
            total = len(phase_buckets)
            phase_completion[phase] = (filled, total)
        
        # Find the first incomplete phase
        phase_order = [
            'introduction', 'basic_info', 'experience', 
            'achievements', 'podcast_fit', 'speaking_experience',
            'content_ideas', 'additional_info'
        ]
        
        for phase in phase_order:
            filled, total = phase_completion.get(phase, (0, 1))
            if filled < total:
                return phase
        
        # All phases complete
        return 'review'
    
    def _calculate_progress(self, buckets: Dict[str, List[Any]]) -> int:
        """Calculate overall progress percentage"""
        
        # Count all filled buckets (not just required)
        filled_buckets = sum(
            1 for bid in INFORMATION_BUCKETS
            if bid in buckets and buckets[bid]
        )
        
        total_buckets = len(INFORMATION_BUCKETS)
        
        if not total_buckets:
            return 100
        
        # Calculate based on total buckets and cap at 100%
        progress = int((filled_buckets / total_buckets) * 100)
        return min(100, progress)
    
    def _extract_keywords_topics(
        self,
        extracted_data: Dict[str, Any]
    ) -> Tuple[List[str], List[str], int]:
        """Extract keywords and topics from data"""
        
        keywords, topics = [], []

        # expertise
        if 'expertise_keywords' in extracted_data:
            ek = extracted_data['expertise_keywords']
            keywords.extend(ek if isinstance(ek, list) else [str(ek)])

        # topics: check both legacy and structured
        if 'podcast_topics' in extracted_data:
            pt = extracted_data['podcast_topics']
            topics.extend(pt if isinstance(pt, list) else [str(pt)])
        else:
            tstruct = extracted_data.get('topics')
            if isinstance(tstruct, dict) and isinstance(tstruct.get('suggested'), list):
                topics.extend(tstruct['suggested'])

        return keywords, topics, len(keywords)
    
    def _generate_context_summary(self, legacy_data: Dict[str, Any]) -> str:
        """Generate a context summary from legacy data"""
        
        phase = legacy_data.get('phase', 'introduction')
        progress = legacy_data.get('progress', 0)
        
        return f"Conversation in {phase} phase with {progress}% completion. Migrated from legacy system."

    def convert_legacy_to_buckets(self, chatbot_state_dict: dict) -> dict:
        """
        Returns {bucket_id: [ {value, confidence, timestamp, ...}, ... ] }
        Uses db_extracted_data and common legacy top-level fields.
        """
        now = datetime.utcnow().replace(tzinfo=timezone.utc).isoformat()
        def wrap(v, conf=0.9):
            if v is None or v == "":
                return []
            if isinstance(v, list):
                return [{"value": x, "confidence": conf, "timestamp": now} for x in v if x is not None]
            return [{"value": v, "confidence": conf, "timestamp": now}]

        legacy = chatbot_state_dict or {}
        db = (legacy.get("db_extracted_data") or
              legacy.get("extracted_data") or {})  # tolerate both

        out = {}

        # Map legacy DB keys -> bucket ids (extend as needed)
        mapping = {
            "full_name": "full_name",
            "email": "email",
            "linkedin_url": "linkedin_url",
            "professional_bio": "professional_bio",
            "expertise_keywords": "expertise_keywords",
            "years_experience": "years_experience",
            "success_stories": "success_stories",
            "stories": "success_stories",  # Support the canonical saved field
            "podcast_topics": "podcast_topics",
            "unique_perspective": "unique_perspective",
            "target_audience": "target_audience",
            "achievements": "achievements",  # Direct mapping for achievements
            "key_achievements": "achievements",  # Alternative name mapping
            "current_role": "current_role",
            "company": "company",
            "key_message": "key_message",
        }

        # 1) from db_extracted_data
        for src, bucket in mapping.items():
            if src in db:
                out[bucket] = wrap(db[src])

        # 2) common top-level fallbacks
        top_level_fallbacks = {
            "full_name": "full_name",
            "email": "email",
            "campaign_bio": "professional_bio",
            "campaign_keywords": "expertise_keywords",
        }
        for src, bucket in top_level_fallbacks.items():
            if src in legacy and not out.get(bucket):
                out[bucket] = wrap(legacy[src])

        # 3) special fields sometimes stored nested
        topics = (legacy.get("topics", {}) or {}).get("suggested")
        if topics and not out.get("podcast_topics"):
            out["podcast_topics"] = wrap(topics)

        differentiator = legacy.get("differentiator")
        if differentiator and not out.get("unique_perspective"):
            out["unique_perspective"] = wrap(differentiator)

        return {k: v for k, v in out.items() if v}