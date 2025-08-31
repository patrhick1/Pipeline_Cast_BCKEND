# podcast_outreach/services/chatbot/agentic/linkedin_retry.py

import asyncio
import json
import logging
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)

async def retry_linkedin_analysis(
    linkedin_url: str, 
    conversation_id: str,
    max_retries: int = 3,
    initial_delay: int = 30
) -> bool:
    """
    Background task to retry LinkedIn analysis with exponential backoff
    
    Args:
        linkedin_url: The LinkedIn profile URL to analyze
        conversation_id: Conversation ID for tracking
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds before first retry
        
    Returns:
        True if analysis eventually succeeded, False otherwise
    """
    from podcast_outreach.services.chatbot.linkedin_analyzer import LinkedInAnalyzer
    from podcast_outreach.database.queries import chatbot_conversations as conv_queries
    
    analyzer = LinkedInAnalyzer()
    retry_count = 0
    delay = initial_delay
    
    while retry_count < max_retries:
        try:
            # Wait before retry
            logger.info(f"LinkedIn retry attempt {retry_count + 1}/{max_retries} for {linkedin_url} - waiting {delay}s")
            await asyncio.sleep(delay)
            
            # Try analysis
            analysis_results = await analyzer.analyze_profile(linkedin_url)
            
            if analysis_results:
                logger.info(f"LinkedIn retry successful on attempt {retry_count + 1}")
                
                # Update the conversation in database
                conv = await conv_queries.get_conversation_by_id(UUID(conversation_id))
                if conv:
                    extracted_data = json.loads(conv['extracted_data'])
                    metadata = json.loads(conv['conversation_metadata'])
                    
                    # Store LinkedIn analysis results
                    metadata['linkedin_analysis'] = analysis_results
                    metadata['linkedin_analysis_status'] = 'success_after_retry'
                    metadata['linkedin_retry_attempts'] = retry_count + 1
                    
                    # Update extracted data with LinkedIn results if not already filled
                    # Auto-fill name from LinkedIn if available
                    if analysis_results.get('full_name') and 'full_name' not in extracted_data:
                        extracted_data['full_name'] = analysis_results['full_name']
                    
                    if analysis_results.get('professional_bio') and 'professional_bio' not in extracted_data:
                        extracted_data['professional_bio'] = analysis_results['professional_bio']
                    
                    if analysis_results.get('expertise_keywords') and 'expertise_keywords' not in extracted_data:
                        extracted_data['expertise_keywords'] = analysis_results['expertise_keywords']
                    
                    if analysis_results.get('years_experience') and 'years_experience' not in extracted_data:
                        extracted_data['years_experience'] = str(analysis_results['years_experience'])
                    
                    if analysis_results.get('success_stories') and 'success_stories' not in extracted_data:
                        extracted_data['success_stories'] = analysis_results['success_stories']
                    
                    if analysis_results.get('podcast_topics') and 'podcast_topics' not in extracted_data:
                        extracted_data['podcast_topics'] = analysis_results['podcast_topics']
                    
                    if analysis_results.get('unique_perspective') and 'unique_perspective' not in extracted_data:
                        extracted_data['unique_perspective'] = analysis_results['unique_perspective']
                    
                    if analysis_results.get('target_audience') and 'target_audience' not in extracted_data:
                        extracted_data['target_audience'] = analysis_results['target_audience']
                    
                    if analysis_results.get('key_achievements') and 'achievements' not in extracted_data:
                        extracted_data['achievements'] = analysis_results['key_achievements']
                    
                    # Track which fields were prefilled
                    prefilled_fields = []
                    for field in ['full_name', 'professional_bio', 'expertise_keywords', 'years_experience', 
                                  'success_stories', 'podcast_topics', 'unique_perspective', 
                                  'target_audience', 'achievements']:
                        if field in extracted_data and analysis_results.get(field if field != 'achievements' else 'key_achievements'):
                            prefilled_fields.append(field)
                    
                    metadata['linkedin_prefilled_buckets'] = prefilled_fields
                    
                    # Update conversation
                    await conv_queries.update_conversation(
                        UUID(conversation_id),
                        json.loads(conv['messages']),  # Keep existing messages
                        extracted_data,
                        metadata,
                        conv['conversation_phase'],  # Keep existing phase
                        conv.get('progress', 0)  # Keep existing progress
                    )
                    
                    logger.info(f"LinkedIn data successfully saved to database after {retry_count + 1} retries")
                    logger.info(f"Prefilled fields: {prefilled_fields}")
                    return True
                else:
                    logger.error(f"Could not find conversation {conversation_id} to update with LinkedIn data")
                    return False
            
            # If analysis failed, prepare for next retry
            retry_count += 1
            delay = int(delay * 1.5)  # Exponential backoff: 30s, 45s, 67.5s
            
        except Exception as e:
            logger.error(f"LinkedIn retry {retry_count + 1} failed: {e}")
            retry_count += 1
            delay = int(delay * 1.5)
    
    # All retries failed - update status
    try:
        conv = await conv_queries.get_conversation_by_id(UUID(conversation_id))
        if conv:
            metadata = json.loads(conv['conversation_metadata'])
            metadata['linkedin_analysis_status'] = 'failed_all_retries'
            metadata['linkedin_retry_attempts'] = max_retries
            
            await conv_queries.update_conversation(
                UUID(conversation_id),
                json.loads(conv['messages']),
                json.loads(conv['extracted_data']),
                metadata,
                conv['conversation_phase'],
                conv.get('progress', 0)
            )
    except Exception as e:
        logger.error(f"Failed to update LinkedIn failure status: {e}")
    
    logger.error(f"All LinkedIn retry attempts failed for {linkedin_url}")
    return False