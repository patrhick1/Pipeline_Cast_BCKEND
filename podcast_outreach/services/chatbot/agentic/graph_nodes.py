# podcast_outreach/services/chatbot/agentic/graph_nodes.py

from typing import Dict, Any, List, Optional
from datetime import datetime
import logging

from .graph_state import GraphState, GraphStateManager
from .state_manager import StateManager, BucketEntry, Message
from .message_classifier import MessageClassifier, ClassificationResult
from .bucket_manager import BucketManager
from .bucket_definitions import INFORMATION_BUCKETS
from .response_builder import ResponseBuilder

from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# --- State Restoration Helper Functions ---

def _parse_ts(ts: Any) -> datetime:
    """Safely parse a timestamp from various formats into a naive UTC datetime."""
    if isinstance(ts, datetime):
        dt = ts
    elif isinstance(ts, str):
        s = ts.replace('Z', '+00:00')
        try:
            dt = datetime.fromisoformat(s)
        except (ValueError, TypeError):
            dt = datetime.utcnow().replace(tzinfo=timezone.utc)
    else:
        dt = datetime.utcnow().replace(tzinfo=timezone.utc)
    
    # Normalize to UTC-naive
    if dt.tzinfo:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt

def _coerce_entries(raw: Any) -> List[BucketEntry]:
    """Accepts scalar | dict | BucketEntry | list of the above and returns a flat List[BucketEntry]."""
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out: List[BucketEntry] = []
    for item in items:
        if isinstance(item, BucketEntry):
            out.append(item)
        elif isinstance(item, dict):
            out.append(BucketEntry(
                value=item.get('value'),
                confidence=item.get('confidence', 0.9),
                timestamp=_parse_ts(item.get('timestamp')),
                source_message_index=item.get('source_message_index', 0),
                is_corrected=item.get('is_corrected', False),
                previous_value=item.get('previous_value'),
            ))
        elif isinstance(item, list):
            out.extend(_coerce_entries(item))  # Flatten nested lists
        else:
            out.append(BucketEntry(
                value=item,
                confidence=0.8,
                timestamp=_parse_ts(None),
                source_message_index=0,
            ))
    return out

def _create_state_manager_from_graph_state(state: GraphState) -> StateManager:
    """Creates and populates a StateManager from the graph's chatbot_state, ensuring no data is lost."""
    chatbot_state_dict = state['chatbot_state']
    
    conversation_id = chatbot_state_dict.get('conversation_id') or chatbot_state_dict.get('session_id') or 'default'
    campaign_id = chatbot_state_dict.get('campaign_id') or chatbot_state_dict.get('company_id') or 'default'

    person_id = chatbot_state_dict.get('person_id')
    if person_id is None:
        logger.warning("person_id missing in chatbot_state; defaulting to 0")
        person_id = 0

    state_manager = StateManager(
        conversation_id=conversation_id,
        campaign_id=campaign_id,
        person_id=person_id
    )

    all_bucket_ids = INFORMATION_BUCKETS.keys()
    for bucket_id in all_bucket_ids:
        state_manager.state['buckets'][bucket_id] = []

    if 'buckets' in chatbot_state_dict and chatbot_state_dict['buckets']:
        for bucket_id, entries in chatbot_state_dict['buckets'].items():
            if bucket_id in all_bucket_ids and entries:
                state_manager.state['buckets'][bucket_id] = _coerce_entries(entries)

    db_data = chatbot_state_dict.get('db_extracted_data') or {}
    if db_data:
        from .state_converter import StateConverter
        converter = StateConverter()
        db_buckets = converter._convert_extracted_data_to_buckets(db_data, '')
        
        for bucket_id, db_entries in db_buckets.items():
            if bucket_id in all_bucket_ids and db_entries:
                # Fix: Check if bucket is empty (not just if it exists)
                existing_bucket = state_manager.state['buckets'].get(bucket_id, [])
                if not existing_bucket:  # Empty list evaluates to False
                    logger.info(f"Merging bucket '{bucket_id}' from db_extracted_data.")
                    state_manager.state['buckets'][bucket_id] = _coerce_entries(db_entries)

    # Shrinkage Guard
    expected_buckets = (chatbot_state_dict.get('conversation_metadata') or {}).get('buckets_filled', 0)
    actual_buckets = sum(1 for v in state_manager.state['buckets'].values() if v)

    if expected_buckets and actual_buckets < expected_buckets:
        missing = [k for k,v in state_manager.state['buckets'].items() if not v]
        logger.warning(f"Bucket shrinkage detected: actual={actual_buckets} expected={expected_buckets}; "
                       f"first_missing={missing[:5]}")
        try:
            from .state_converter import StateConverter
            sc = StateConverter()
            # This public method needs to be created on StateConverter
            more_buckets = sc.convert_legacy_to_buckets(chatbot_state_dict)
            for k, v in (more_buckets or {}).items():
                if v and not state_manager.state['buckets'].get(k):
                    state_manager.state['buckets'][k] = _coerce_entries(v)
            actual_buckets = sum(1 for v in state_manager.state['buckets'].values() if v)
            logger.info(f"Rehydration complete. Buckets now: {actual_buckets}")
        except Exception as e:
            logger.exception(f"Rehydration failed: {e}")

    filled_buckets = {k: v for k, v in state_manager.state['buckets'].items() if v}
    logger.info(f"Successfully restored {len(filled_buckets)} buckets: {list(filled_buckets.keys())}")

    keys_to_restore = [
        'user_corrections', 'completion_signals', 'context_summary',
        'last_updated', 'communication_style', 'is_reviewing', 
        'awaiting_confirmation', 'completion_confirmed', 'skipped_optional_buckets',
        'db_extracted_data', 'conversation_metadata'
    ]
    for key in keys_to_restore:
        if key in chatbot_state_dict:
            state_manager.state[key] = chatbot_state_dict[key]

    if 'messages' in chatbot_state_dict:
        msgs = []
        for m in chatbot_state_dict['messages']:
            if isinstance(m, Message):
                msgs.append(m)
            elif isinstance(m, dict):
                msgs.append(Message(
                    role=m.get('role', 'user'),
                    content=m.get('content', ''),
                    timestamp=_parse_ts(m.get('timestamp')),
                    metadata=m.get('metadata', {}),
                ))
        state_manager.state['messages'] = msgs

    return state_manager

# Node functions for LangGraph

async def classification_node(state: GraphState) -> GraphState:
    """
    Classify the current message to extract intents and bucket updates
    
    This node:
    1. Takes the current message
    2. Runs it through the MessageClassifier
    3. Updates the state with classification results
    4. Determines the next action
    """
    try:
        if not state.get('current_message'):
            logger.warning("No current_message in state; skipping classification")
            state['next_action'] = 'generate_response'
            return state

        # Initialize classifier
        classifier = MessageClassifier()
        state_manager = _create_state_manager_from_graph_state(state)
        
        # Classify the message
        classification = await classifier.classify_message(
            message=state['current_message'],
            state=state_manager,
            context_window=5
        )
        
        # Update graph state
        state = GraphStateManager.update_after_classification(state, classification)
        
        # Log classification
        logger.info(
            f"Classified message - Intent: {classification.user_intent}, "
            f"Buckets: {list(classification.bucket_updates.keys())}, "
            f"Ambiguous: {classification.ambiguous}"
        )
        
        return state
        
    except Exception as e:
        logger.error(f"Error in classification node: {e}")
        state['error'] = f"Classification error: {str(e)}"
        state['error_count'] += 1
        state['last_error_timestamp'] = datetime.utcnow()
        state['next_action'] = 'error'
        return state


async def bucket_update_node(state: GraphState) -> GraphState:
    """
    Update buckets based on classification results
    
    This node:
    1. Takes classification results
    2. Updates the appropriate buckets
    3. Handles duplicates and corrections
    4. Updates the state with results
    5. Analyzes LinkedIn profile if provided
    """
    try:
        state.setdefault('successful_extractions', 0)
        if not state['classification_result']:
            state['next_action'] = 'generate_response'
            return state
        
        # Initialize bucket manager
        manager = BucketManager()
        state_manager = _create_state_manager_from_graph_state(state)
        
        # Process the classification
        update_result = await manager.process_classification(
            classification=state['classification_result'],
            state=state_manager,
            user_message=state['current_message']
        )
        
        # Update chatbot state with new bucket values
        state['chatbot_state'] = state_manager.state
        
        # Update graph state
        state = GraphStateManager.update_after_bucket_update(state, update_result)
        
        # Log update results
        logger.info(
            f"Bucket update - Success: {update_result.success}, "
            f"Updated: {update_result.updated_buckets}, "
            f"Failed: {list(update_result.failed_buckets.keys())}, "
            f"Duplicates: {update_result.duplicates_prevented}"
        )
        
        # Check if LinkedIn URL was just provided
        if 'linkedin_url' in update_result.updated_buckets:
            linkedin_url = state_manager.get_bucket_value('linkedin_url')
            if linkedin_url:
                logger.info(f"LinkedIn URL provided: {linkedin_url}. Analyzing profile...")
                
                # Import LinkedIn analyzer
                from podcast_outreach.services.chatbot.linkedin_analyzer import LinkedInAnalyzer
                analyzer = LinkedInAnalyzer()
                
                # Track LinkedIn analysis state
                linkedin_success = False
                linkedin_retry_scheduled = False
                
                try:
                    # First attempt at LinkedIn analysis
                    analysis_results = await analyzer.analyze_profile(linkedin_url)
                    
                    if analysis_results:
                        logger.info(f"LinkedIn analysis successful. Extracted data: {list(analysis_results.keys())}")
                        linkedin_success = True
                        
                        # Pre-fill buckets with LinkedIn data
                        linkedin_updates = {}
                        
                        # Map LinkedIn data to buckets
                        # Auto-fill name from LinkedIn if available
                        if analysis_results.get('full_name'):
                            linkedin_updates['full_name'] = analysis_results['full_name']
                        
                        if analysis_results.get('professional_bio'):
                            linkedin_updates['professional_bio'] = analysis_results['professional_bio']
                        
                        if analysis_results.get('expertise_keywords'):
                            linkedin_updates['expertise_keywords'] = analysis_results['expertise_keywords']
                        
                        if analysis_results.get('years_experience'):
                            linkedin_updates['years_experience'] = analysis_results['years_experience']
                        
                        if analysis_results.get('success_stories'):
                            linkedin_updates['success_stories'] = analysis_results['success_stories']
                        
                        if analysis_results.get('podcast_topics'):
                            linkedin_updates['podcast_topics'] = analysis_results['podcast_topics']
                        
                        if analysis_results.get('unique_perspective'):
                            linkedin_updates['unique_perspective'] = analysis_results['unique_perspective']
                        
                        if analysis_results.get('target_audience'):
                            linkedin_updates['target_audience'] = analysis_results['target_audience']
                        
                        if analysis_results.get('key_achievements'):
                            linkedin_updates['achievements'] = analysis_results['key_achievements']
                        
                        # Update buckets with LinkedIn data
                        for bucket_id, value in linkedin_updates.items():
                            if bucket_id in INFORMATION_BUCKETS and not state_manager.get_bucket_value(bucket_id):
                                # Only update if bucket is empty
                                state_manager.update_bucket(bucket_id, value, confidence=0.8)
                                logger.info(f"Pre-filled {bucket_id} from LinkedIn analysis")
                        
                        # Store analysis results in chatbot state metadata
                        state_manager.state['linkedin_analysis'] = analysis_results
                        state_manager.state['linkedin_prefilled_buckets'] = list(linkedin_updates.keys())
                        state_manager.state['linkedin_analysis_status'] = 'success'
                        
                        # Update successful extractions count
                        state['successful_extractions'] = state.get('successful_extractions', 0) + len(linkedin_updates)
                    else:
                        logger.warning("LinkedIn analysis returned no results - will retry in background")
                        linkedin_retry_scheduled = True
                        
                except Exception as e:
                    logger.error(f"Error analyzing LinkedIn profile: {e}")
                    linkedin_retry_scheduled = True
                
                # Schedule retry if initial analysis failed
                if not linkedin_success and linkedin_retry_scheduled:
                    # Mark in state that we're retrying
                    state_manager.state['linkedin_analysis_status'] = 'retrying'
                    state_manager.state['linkedin_retry_scheduled'] = True
                    
                    # Schedule background retry task
                    import asyncio
                    conversation_id = (state['chatbot_state'].get('conversation_id')
                                     or state['chatbot_state'].get('session_id'))
                    
                    # Import the retry function
                    from .linkedin_retry import retry_linkedin_analysis
                    
                    # Create background task for retry
                    asyncio.create_task(
                        retry_linkedin_analysis(
                            linkedin_url, 
                            conversation_id,
                            max_retries=3
                        )
                    )
                    
                    logger.info(f"Scheduled LinkedIn retry task for {linkedin_url}")
                
                # Update chatbot state regardless of success
                state['chatbot_state'] = state_manager.state
        
        return state
        
    except Exception as e:
        logger.error(f"Error in bucket update node: {e}")
        state['error'] = f"Bucket update error: {str(e)}"
        state['error_count'] += 1
        state['last_error_timestamp'] = datetime.utcnow()
        state['next_action'] = 'error'
        return state


async def response_generation_node(state: GraphState) -> GraphState:
    """
    Generate an appropriate response based on current state
    
    This node:
    1. Analyzes the current conversation state
    2. Determines the best response strategy
    3. Generates a contextual response
    4. Suggests next questions if needed
    """
    try:
        state_manager = _create_state_manager_from_graph_state(state)
        response_builder = ResponseBuilder()
        response, quick_replies = await response_builder.build_response(state, state_manager)
        
        # Ensure response is a string
        if not isinstance(response, str):
            logger.error(f"Response is not a string: {type(response)} - {response}")
            response = "Could you please provide your information?"
        
        # Ensure response quality
        response = response_builder.ensure_response_quality(response)
        
        # Update chatbot state from state manager (important for state changes in response builder)
        state['chatbot_state'] = state_manager.state
        state['quick_replies'] = quick_replies
        
        # Update state
        state = GraphStateManager.update_after_response_generation(
            state, response, 'intelligent'
        )
        
        # Log response for debugging
        logger.info(f"Generated intelligent response (length: {len(response)} chars)")
        logger.info(f"Response has {response.count(chr(10))} newlines")
        logger.info(f"First 300 chars: {repr(response[:300])}")
        
        return state
        
    except Exception as e:
        logger.error(f"Error in response generation node: {e}")
        state['error'] = f"Response generation error: {str(e)}"
        state['error_count'] += 1
        state['last_error_timestamp'] = datetime.utcnow()
        state['next_action'] = 'error'
        return state


async def verification_node(state: GraphState) -> GraphState:
    """
    Verify ambiguous input or confirm user intent
    
    This node:
    1. Generates clarification questions
    2. Confirms critical data
    3. Resolves ambiguities
    """
    try:
        if not state['classification_result']:
            state['next_action'] = 'generate_response'
            return state
        
        classifier = MessageClassifier()
        
        # Generate clarification message
        clarification = classifier.create_clarification_message(
            state['classification_result']
        )
        
        # Set as response
        state['generated_response'] = clarification
        state['response_strategy'] = 'clarify'
        state['requires_verification'] = True
        state['next_action'] = 'complete'
        
        logger.info("Generated clarification request")
        
        return state
        
    except Exception as e:
        logger.error(f"Error in verification node: {e}")
        state['error'] = f"Verification error: {str(e)}"
        state['error_count'] += 1
        state['last_error_timestamp'] = datetime.utcnow()
        state['next_action'] = 'error'
        return state


async def completion_check_node(state: GraphState) -> GraphState:
    """
    Check if conversation can be completed
    
    This node:
    1. Validates all required buckets are filled
    2. Prepares completion summary
    3. Confirms with user
    """
    try:
        state_manager = _create_state_manager_from_graph_state(state)
        
        # Check required buckets
        empty_required = state_manager.get_empty_required_buckets()
        
        if empty_required:
            # Can't complete yet
            state['completion_feasible'] = False
            state['missing_required'] = empty_required
            
            # Generate message about missing info
            missing_names = [
                INFORMATION_BUCKETS[bid].name 
                for bid in empty_required[:3]  # Show max 3
            ]
            
            if len(empty_required) > 3:
                missing_text = ", ".join(missing_names[:2]) + f" and {len(empty_required)-2} more items"
            else:
                missing_text = ", ".join(missing_names[:-1]) + f" and {missing_names[-1]}" if len(missing_names) > 1 else missing_names[0]
            
            response = (
                f"I'd love to submit your information, but I still need a few required details: {missing_text}. "
                f"Would you like to provide these now, or would you prefer to continue later?"
            )
            
            state['generated_response'] = response
            state['response_strategy'] = 'incomplete_completion'
        else:
            # Can complete!
            state['completion_feasible'] = True
            
            # Generate summary
            filled_buckets = state_manager.get_filled_buckets()
            summary_parts = []
            
            # Key information summary
            if 'full_name' in filled_buckets:
                summary_parts.append(f"Name: {filled_buckets['full_name']}")
            if 'email' in filled_buckets:
                summary_parts.append(f"Email: {filled_buckets['email']}")
            if 'current_role' in filled_buckets:
                summary_parts.append(f"Role: {filled_buckets['current_role']}")
            
            summary = "\n".join(summary_parts[:5])  # Show top 5 items
            
            response = (
                f"Great! I have all the required information. Here's a quick summary:\n\n"
                f"{summary}\n\n"
                f"Is everything correct? Type 'yes' to submit or let me know if you need to change anything."
            )
            
            state['generated_response'] = response
            state['response_strategy'] = 'confirm_completion'
            state['chatbot_state']['awaiting_confirmation'] = 'completion'
        
        state['next_action'] = 'complete'
        
        return state
        
    except Exception as e:
        logger.error(f"Error in completion check node: {e}")
        state['error'] = f"Completion check error: {str(e)}"
        state['error_count'] += 1
        state['last_error_timestamp'] = datetime.utcnow()
        state['next_action'] = 'error'
        return state


async def error_handling_node(state: GraphState) -> GraphState:
    """
    Handle errors gracefully
    
    This node:
    1. Logs errors
    2. Generates user-friendly error messages
    3. Attempts recovery
    """
    try:
        # Determine error response based on context
        if state['error_count'] > 3:
            response = (
                "I'm having some technical difficulties. "
                "Your information has been saved, and you can continue later. "
                "If this persists, please contact support."
            )
            state['conversation_momentum'] = 'stalled'
        else:
            response = (
                "I didn't quite catch that. Could you please rephrase? "
                "I'm here to collect your information for podcast appearances."
            )
        
        state['generated_response'] = response
        state['response_strategy'] = 'error_recovery'
        state['next_action'] = 'complete'
        
        return state
        
    except Exception as e:
        logger.error(f"Error in error handling node: {e}")
        # Final fallback
        state['generated_response'] = "I apologize, but I'm experiencing technical issues. Please try again later."
        state['next_action'] = 'complete'
        return state


# Helper functions

def _determine_response_strategy(state: GraphState, state_manager: StateManager) -> str:
    """Determine the best response strategy"""
    
    # Check if we should offer help
    if GraphStateManager.should_offer_help(state):
        return 'offer_help'
    
    # Check if reviewing
    if state['chatbot_state']['is_reviewing']:
        return 'review'
    
    # Check update results
    if state['update_result']:
        if state['update_result'].corrections_applied:
            return 'acknowledge_correction'
        elif state['update_result'].duplicates_prevented:
            return 'acknowledge_duplicate'
        elif state['update_result'].success:
            return 'acknowledge_and_continue'
    
    # Check empty buckets
    empty_required = state_manager.get_empty_required_buckets()
    if empty_required:
        return 'ask_required'
    
    # Optional buckets
    bucket_manager = BucketManager()
    suggestions = bucket_manager.suggest_next_buckets(state_manager)
    if suggestions:
        return 'ask_optional'
    
    # Default
    return 'general_prompt'


async def _generate_response(
    state: GraphState,
    state_manager: StateManager,
    strategy: str
) -> str:
    """Generate response based on strategy"""
    
    bucket_manager = BucketManager()
    
    if strategy == 'acknowledge_correction':
        corrected = state['update_result'].corrections_applied
        return f"Got it, I've updated that information. What else would you like to share?"
    
    elif strategy == 'acknowledge_duplicate':
        return "I already have that information, but thank you for confirming! What else can you tell me?"
    
    elif strategy == 'acknowledge_and_continue':
        # Smart acknowledgment based on what was provided
        updated = state['update_result'].updated_buckets
        if 'full_name' in updated:
            name = state_manager.get_bucket_value('full_name')
            return f"Nice to meet you, {name}! What's the best email for podcast hosts to reach you?"
        elif 'email' in updated:
            return "Perfect, I've got your email. Could you tell me about your current role and what you do?"
        else:
            return "Great! I've saved that information. What else would you like to share?"
    
    elif strategy == 'ask_required':
        # Ask for the next required bucket
        empty_required = state_manager.get_empty_required_buckets()
        suggestions = bucket_manager.suggest_next_buckets(state_manager)
        
        if suggestions and suggestions[0] in empty_required:
            bucket_id = suggestions[0]
            bucket_def = INFORMATION_BUCKETS[bucket_id]
            
            # Custom questions for specific buckets
            if bucket_id == 'full_name':
                return "Let's start with your name. What should I call you?"
            elif bucket_id == 'email':
                return "What's the best email address for podcast hosts to contact you?"
            elif bucket_id == 'professional_bio':
                return "Could you share a brief professional bio? Just 2-3 sentences about what you do."
            elif bucket_id == 'expertise_keywords':
                return "What are your main areas of expertise? (Please list 3-5 topics you could speak about)"
            else:
                return f"Could you provide your {bucket_def.name.lower()}?"
    
    elif strategy == 'ask_optional':
        # Ask for optional related information
        suggestions = bucket_manager.suggest_next_buckets(state_manager)
        if suggestions:
            bucket_id = suggestions[0]
            bucket_def = INFORMATION_BUCKETS[bucket_id]
            
            if bucket_id == 'linkedin_url':
                return "Would you like to share your LinkedIn profile URL? (Optional)"
            elif bucket_id == 'achievements':
                return "Any notable achievements or awards you'd like to mention? (Optional)"
            else:
                return f"Would you like to add your {bucket_def.name.lower()}? (Optional)"
    
    elif strategy == 'offer_help':
        return (
            "I notice we might be having some difficulty. Would you like me to guide you through "
            "the information I need step by step, or would you prefer to tell me in your own words?"
        )
    
    elif strategy == 'review':
        filled = state_manager.get_filled_buckets()
        summary_parts = []
        for bucket_id, value in list(filled.items())[:5]:
            bucket_name = INFORMATION_BUCKETS[bucket_id].name
            summary_parts.append(f"• {bucket_name}: {value}")
        
        summary = "\n".join(summary_parts)
        return f"Here's what I have so far:\n\n{summary}\n\nWhat would you like to add or change?"
    
    # Default
    return "What other information would you like to share about yourself?"