# podcast_outreach/services/chatbot/agentic/response_builder.py

from typing import Dict, List, Optional, Any, Tuple
import re
import logging
import json

from .response_strategies import (
    ResponseStrategyEngine, 
    ResponseStrategy, 
    ConversationStyle,
    StrategyContext
)
from .question_generator import IntelligentQuestionGenerator, GeneratedQuestion
from .response_templates import ResponseTemplates
from .state_manager import StateManager
from .graph_state import GraphState
from .bucket_definitions import INFORMATION_BUCKETS
from podcast_outreach.services.ai.gemini_client import GeminiService

logger = logging.getLogger(__name__)

class ResponseBuilder:
    """
    Builds complete, context-aware responses by combining strategies,
    questions, and templates
    """
    
    def __init__(self):
        self.strategy_engine = ResponseStrategyEngine()
        self.question_generator = IntelligentQuestionGenerator()
        self.templates = ResponseTemplates()
        self.gemini_service = GeminiService()

    async def _generate_dynamic_quick_replies(self, bot_question: str, state_manager: StateManager) -> List[str]:
        """Generates dynamic quick replies using an AI model."""
        default_replies = ["Skip", "I'm not sure", "Can you help?"]
        try:
            empty_required = state_manager.get_empty_required_buckets()
            next_topics = [INFORMATION_BUCKETS[b].name for b in empty_required[:3]]

            prompt = f"""You are a helpful assistant designing user-friendly chatbot interactions.
            The chatbot just asked the user the following question:
            '{bot_question}'

            The next topics the chatbot wants to cover are: {next_topics}

            Based on the question, generate 3 concise quick replies (under 4 words each) that would be helpful for the user.
            One of the replies should always be a way to skip or decline (e.g., "Skip for now", "I don't have this").
            The other replies should be common, positive actions or answers related to the question.

            Return ONLY a valid JSON array of strings.
            Example: ["Sure, here it is", "I'll do it later", "Skip for now"]
            """

            response = await self.gemini_service.create_message(
                prompt=prompt,
                model="gemini-2.0-flash",
                workflow="chatbot_quick_replies"
            )

            logger.info(f"Raw quick replies response from AI: {response}")

            # Clean and parse the JSON response
            # Find the start and end of the JSON array
            start_index = response.find('[')
            end_index = response.rfind(']')
            
            if start_index != -1 and end_index != -1:
                json_str = response[start_index:end_index+1]
                try:
                    replies = json.loads(json_str)
                    if isinstance(replies, list) and all(isinstance(r, str) for r in replies):
                        logger.info(f"Successfully parsed quick replies: {replies}")
                        return replies[:3]  # Ensure we only return up to 3 replies
                    else:
                        logger.warning(f"Parsed quick replies is not a list of strings: {replies}")
                except json.JSONDecodeError:
                    logger.error(f"Failed to parse extracted JSON for quick replies: {json_str}")
            else:
                logger.error(f"Could not find JSON array in quick reply response: {response}")

        except Exception as e:
            logger.error(f"Error generating dynamic quick replies: {e}", exc_info=True)
        
        # Fallback to default static replies
        logger.warning("Falling back to default quick replies.")
        return default_replies
    
    def _build_complete_summary(self, filled_buckets: Dict[str, Any]) -> str:
        """Build a complete summary showing all collected information"""
        summary_parts = []
        
        # Track what we've added to avoid duplicates
        added_buckets = set()
        
        # CONTACT INFORMATION
        contact_info = []
        contact_buckets = ['full_name', 'email', 'phone', 'linkedin_url', 'website', 'social_media']
        for bucket_id in contact_buckets:
            if bucket_id in filled_buckets and filled_buckets[bucket_id] != "none":
                value = filled_buckets[bucket_id]
                bucket_name = INFORMATION_BUCKETS[bucket_id].name
                display_value = self._format_bucket_value(bucket_id, value)
                contact_info.append(f"• {bucket_name}: {display_value}")
                added_buckets.add(bucket_id)
        
        if contact_info:
            summary_parts.append("CONTACT INFORMATION:")
            summary_parts.extend(contact_info)
            summary_parts.append("")
        
        # PROFESSIONAL BACKGROUND
        professional_info = []
        professional_buckets = ['current_role', 'company', 'years_experience', 'professional_bio']
        for bucket_id in professional_buckets:
            if bucket_id in filled_buckets and filled_buckets[bucket_id] != "none":
                value = filled_buckets[bucket_id]
                bucket_name = INFORMATION_BUCKETS[bucket_id].name
                display_value = self._format_bucket_value(bucket_id, value)
                professional_info.append(f"• {bucket_name}: {display_value}")
                added_buckets.add(bucket_id)
        
        if professional_info:
            summary_parts.append("PROFESSIONAL BACKGROUND:")
            summary_parts.extend(professional_info)
            summary_parts.append("")
        
        # EXPERTISE & ACCOMPLISHMENTS
        expertise_info = []
        expertise_buckets = ['expertise_keywords', 'success_stories', 'achievements', 'unique_perspective']
        for bucket_id in expertise_buckets:
            if bucket_id in filled_buckets and filled_buckets[bucket_id] != "none":
                value = filled_buckets[bucket_id]
                bucket_name = INFORMATION_BUCKETS[bucket_id].name
                display_value = self._format_bucket_value(bucket_id, value)
                expertise_info.append(f"• {bucket_name}: {display_value}")
                added_buckets.add(bucket_id)
        
        if expertise_info:
            summary_parts.append("EXPERTISE & ACCOMPLISHMENTS:")
            summary_parts.extend(expertise_info)
            summary_parts.append("")
        
        # PODCAST FOCUS
        podcast_info = []
        podcast_buckets = ['podcast_topics', 'target_audience', 'key_message', 'speaking_experience', 'media_experience']
        for bucket_id in podcast_buckets:
            if bucket_id in filled_buckets and filled_buckets[bucket_id] != "none":
                value = filled_buckets[bucket_id]
                bucket_name = INFORMATION_BUCKETS[bucket_id].name
                display_value = self._format_bucket_value(bucket_id, value)
                podcast_info.append(f"• {bucket_name}: {display_value}")
                added_buckets.add(bucket_id)
        
        if podcast_info:
            summary_parts.append("PODCAST FOCUS:")
            summary_parts.extend(podcast_info)
            summary_parts.append("")
        
        # ADDITIONAL INFORMATION
        additional_info = []
        additional_buckets = ['scheduling_preference', 'promotion_items', 'interesting_hooks', 'controversial_takes', 'fun_fact']
        for bucket_id in additional_buckets:
            if bucket_id in filled_buckets and filled_buckets[bucket_id] != "none":
                value = filled_buckets[bucket_id]
                bucket_name = INFORMATION_BUCKETS[bucket_id].name
                display_value = self._format_bucket_value(bucket_id, value)
                additional_info.append(f"• {bucket_name}: {display_value}")
                added_buckets.add(bucket_id)
        
        # Add any remaining buckets that weren't categorized
        for bucket_id, value in filled_buckets.items():
            if bucket_id not in added_buckets and value != "none":
                bucket_name = INFORMATION_BUCKETS.get(bucket_id, {}).name if bucket_id in INFORMATION_BUCKETS else bucket_id
                display_value = self._format_bucket_value(bucket_id, value)
                additional_info.append(f"• {bucket_name}: {display_value}")
        
        if additional_info:
            summary_parts.append("ADDITIONAL INFORMATION:")
            summary_parts.extend(additional_info)
        
        # Remove trailing empty lines
        while summary_parts and summary_parts[-1] == "":
            summary_parts.pop()
        
        return "\n".join(summary_parts)
    
    def _format_bucket_value(self, bucket_id: str, value: Any) -> str:
        """Format a bucket value for display"""
        if value == "none":
            return "None provided"
        elif isinstance(value, list) and len(value) > 0:
            if bucket_id == 'expertise_keywords':
                return ", ".join(str(item) for item in value)
            elif bucket_id == 'podcast_topics':
                # Handle special case where podcast_topics might contain dict with key_message
                formatted_topics = []
                for topic in value:
                    if isinstance(topic, dict) and 'key_message' in topic:
                        # Extract the key_message value from the dict
                        formatted_topics.append(str(topic['key_message']))
                    else:
                        formatted_topics.append(str(topic))
                return "\n  " + "\n  ".join([f"{i+1}. {formatted_topics[i]}" for i in range(len(formatted_topics))])
            elif bucket_id in ['success_stories', 'achievements', 'speaking_experience']:
                return "\n  " + "\n  ".join([f"{i+1}. {str(item)}" for i, item in enumerate(value)])
            elif bucket_id == 'social_media':
                return "\n  " + "\n  ".join([f"- {str(item)}" for item in value])
            else:
                return ", ".join(str(item) for item in value)
        elif isinstance(value, dict):
            # Handle dict values - extract meaningful content
            if bucket_id == 'key_message' and 'value' in value:
                # Extract the value from key_message dict structure
                return str(value['value'])
            elif 'key_message' in value:
                # If it's a dict containing key_message, extract it
                return str(value['key_message'])
            else:
                # For other dicts, try to format them nicely
                return str(value)
        else:
            return str(value)
        
    async def build_response(
        self,
        state: GraphState,
        state_manager: StateManager
    ) -> Tuple[str, List[str]]:
        """
        Build a complete response based on current state
        
        Args:
            state: Current graph state
            state_manager: State manager with conversation history
            
        Returns:
            A tuple containing the response string and a list of quick replies.
        """
        default_replies = ["Skip", "I'm not sure", "Can you help?"]
        response_message = ""

        # Debug logging
        logger.info(f"build_response - awaiting_confirmation: {state_manager.state.get('awaiting_confirmation')}")
        logger.info(f"build_response - is_reviewing: {state_manager.state.get('is_reviewing')}")
        
        classification = state.get('classification_result')
        if classification:
            logger.info(f"build_response - user_intent: {classification.user_intent}")

        # Check if we're in a confirmation state and user is responding
        if state_manager.state.get('awaiting_confirmation') == 'profile_review':
            classification = state.get('classification_result')
            if classification:
                if classification.user_intent in ['completion', 'acknowledgment', 'affirmation']:
                    logger.info("User confirmed profile - ready for completion")
                    state_manager.state['completion_confirmed'] = True
                    state_manager.state['awaiting_confirmation'] = None
                    state['chatbot_state'] = state_manager.state
                    response_message = "Perfect! Your profile is now complete. Click the 'Complete' button to finalize your media kit. This will include your professional bio, suggested podcast topics, and all the information needed for podcast hosts. Thank you for taking the time to share your expertise!"
                    return response_message, ["Got it, thanks!", "What's next?"]
                elif classification.user_intent == 'correction' or classification.bucket_updates:
                    state_manager.state['is_reviewing'] = False
                    state_manager.state['awaiting_confirmation'] = None
                    state['chatbot_state'] = state_manager.state
                    logger.info("User wants to make changes during review")
                else:
                    response_message = "Please review your profile above. If everything looks correct, confirm to finalize. If you'd like to make changes, just tell me what you'd like to update."
                    return response_message, ["Yes, it's correct", "I need to change something", "What happens now?"]

        if not response_message: # If not returned from confirmation logic
            strategy_context = self.strategy_engine.analyze_conversation_state(state, state_manager)
            logger.info(f"Strategy determined: {strategy_context.strategy}, priority buckets: {strategy_context.priority_buckets}")

            if strategy_context.strategy == ResponseStrategy.ACKNOWLEDGE_PROGRESS:
                response_message = await self._build_progress_response(state, state_manager, strategy_context)
            elif strategy_context.strategy == ResponseStrategy.GATHER_REQUIRED:
                response_message = await self._build_gather_response(state_manager, strategy_context, required=True)
            elif strategy_context.strategy == ResponseStrategy.GATHER_OPTIONAL:
                response_message = await self._build_gather_response(state_manager, strategy_context, required=False)
            elif strategy_context.strategy == ResponseStrategy.CLARIFY_AMBIGUOUS:
                response_message = self._build_clarification_response(state, strategy_context)
            elif strategy_context.strategy == ResponseStrategy.COMPLETION_READY:
                # All buckets are filled - show the summary for review
                filled = state_manager.get_filled_buckets()
                logger.info(f"COMPLETION_READY - showing summary for {len(filled)} buckets")
                
                if filled:
                    summary = self._build_complete_summary(filled)
                    state_manager.state['awaiting_confirmation'] = 'profile_review'
                    state_manager.state['is_reviewing'] = True
                    state['chatbot_state'] = state_manager.state
                    response_message = f"Great! I've collected all the information I need. Here's your complete profile:\n\n{summary}\n\nPlease review everything carefully. If you'd like to make any changes or additions, just let me know! Otherwise, confirm to finalize your media kit."
                else:
                    response_message = "Is there anything else you'd like to add?"
            else: # Fallback to other strategies
                response_message = await self._build_gather_response(state_manager, strategy_context, required=False)

        # After determining the response_message, generate dynamic quick replies
        quick_replies = default_replies
        if "?" in response_message:  # Only generate for questions
            quick_replies = await self._generate_dynamic_quick_replies(response_message, state_manager)

        return response_message, quick_replies
    
    def _build_welcome_response(self, context: StrategyContext) -> str:
        """Build welcome response"""
        # Check if we have specific buckets to ask for
        if context.priority_buckets:
            bucket_id = context.priority_buckets[0]
            
            # Generate a contextual welcome with the appropriate question
            if bucket_id == 'email':
                return "Welcome! I'll help you create your podcast guest profile. This usually takes about 15-20 minutes, and I'll guide you through everything step by step. Let's begin - what's the best email address for podcast hosts to contact you?"
            elif bucket_id == 'linkedin_url':
                return "Great! Now, could you share your LinkedIn profile URL? This will help me gather your professional background information."
            elif bucket_id == 'full_name':
                return "Welcome! I'll help you create your podcast guest profile. Let's start with your name."
            else:
                # Generate question for other buckets
                bucket_def = INFORMATION_BUCKETS.get(bucket_id)
                if bucket_def:
                    return f"Welcome! Let's continue building your profile. {bucket_def.description}?"
                else:
                    return self.templates.get_template(
                        'warm_welcome',
                        style=context.style_adjustment
                    )
        else:
            # Fall back to default template
            return self.templates.get_template(
                'warm_welcome',
                style=context.style_adjustment
            )
    
    async def _build_progress_response(
        self,
        state: GraphState,
        state_manager: StateManager,
        context: StrategyContext
    ) -> str:
        """Build response that acknowledges progress and continues"""
        
        # If user just said "continue" or similar (no update_result), 
        # skip straight to asking the next question
        if not state.get('update_result'):
            if context.priority_buckets:
                logger.info(f"No update result - asking next question for: {context.priority_buckets}")
                question = await self._generate_next_question(state_manager, context)
                return question
            else:
                return "Is there anything else you'd like to add?"
        
        parts = []
        
        logger.info(f"Building progress response with update result")
        
        # Acknowledgment based on what was just provided
        if state.get('update_result'):
            update_result = state['update_result']
            
            # Check if LinkedIn was analyzed
            if 'linkedin_url' in update_result.updated_buckets:
                linkedin_status = state_manager.state.get('linkedin_analysis_status', 'pending')
                
                if linkedin_status == 'success' and state_manager.state.get('linkedin_analysis'):
                    # Simplified LinkedIn acknowledgment for successful analysis
                    prefilled = state_manager.state.get('linkedin_prefilled_buckets', [])
                    parts.append(f"Excellent! I've analyzed your LinkedIn profile and extracted key information about your background and expertise.")
                    logger.info(f"LinkedIn analysis prefilled: {prefilled}")
                    
                elif linkedin_status == 'retrying':
                    # LinkedIn analysis failed but retry scheduled
                    parts.append("Thanks for the LinkedIn profile! I'm having a slight connection issue accessing it right now, but I'll try again in the background. Let's continue with a few questions in the meantime.")
                    logger.info("LinkedIn analysis failed, retry scheduled")
                    
                else:
                    # LinkedIn URL received but no analysis attempted yet
                    parts.append("Thanks for sharing your LinkedIn profile!")
                # Don't return early - continue to ask next question
                
            elif update_result.corrections_applied:
                # Correction was made
                parts.append(self.templates.get_template(
                    'acknowledge_correction',
                    style=context.style_adjustment
                ))
            elif len(update_result.updated_buckets) > 1:
                # Multiple items provided
                bucket_names = [
                    INFORMATION_BUCKETS[bid].name 
                    for bid in update_result.updated_buckets
                ]
                formatted_items = self.templates.format_bucket_list(
                    bucket_names, 
                    context.style_adjustment or ConversationStyle.CASUAL
                )
                parts.append(self.templates.get_template(
                    'acknowledge_multiple',
                    style=context.style_adjustment,
                    items=formatted_items
                ))
            else:
                # Single item
                parts.append(self.templates.get_template(
                    'acknowledge_single',
                    style=context.style_adjustment
                ))
        
        # Progress update if needed
        if context.show_progress:
            filled = len(state_manager.get_filled_buckets())
            total_buckets = len(INFORMATION_BUCKETS)
            # Calculate percentage based on total buckets, not just required
            percent = int((filled / total_buckets) * 100) if total_buckets > 0 else 0
            # Cap at 100% to avoid confusion
            percent = min(100, percent)
            
            parts.append(self.templates.get_template(
                'progress_update',
                style=context.style_adjustment,
                percent=percent
            ))
        
        # Next question - ALWAYS ask if we have priority buckets
        if context.priority_buckets:
            logger.info(f"Generating next question for buckets: {context.priority_buckets}")
            
            # If parts is empty (no acknowledgment), we need to make sure we ask the question
            # This happens when user just says "continue" or similar
            
            question = await self._generate_next_question(
                state_manager, context
            )
            if question:
                parts.append(question)
            else:
                logger.error(f"No question generated for buckets: {context.priority_buckets}")
                # Fallback to direct question
                if context.priority_buckets[0] == 'current_role':
                    parts.append("What's your current role and job title?")
                else:
                    parts.append("Could you provide more information?")
        else:
            # Check if we still have empty required buckets
            empty_required = state_manager.get_empty_required_buckets()
            logger.warning(f"No priority buckets but empty required: {empty_required}")
            if empty_required:
                # Force asking for the next required bucket
                context.priority_buckets = empty_required[:1]
                question = await self._generate_next_question(
                    state_manager, context
                )
                parts.append(question)
            else:
                # Check for empty optional buckets before showing review
                empty_optional = state_manager.get_empty_optional_buckets()
                if empty_optional:
                    # Continue with optional buckets
                    logger.info(f"All required buckets filled - continuing with optional: {empty_optional[:3]}")
                    context.priority_buckets = empty_optional[:1]  # Ask one at a time
                    question = await self._generate_next_question(
                        state_manager, context
                    )
                    parts.append(question)
                else:
                    
                    # All buckets filled - show automatic review
                    logger.info("All buckets (required and optional) filled - showing automatic review")
                    filled = state_manager.get_filled_buckets()
                    logger.info(f"Total filled buckets: {len(filled)}")
                    logger.info(f"Filled bucket IDs: {list(filled.keys())}")
                    
                    if filled:
                        # Use the new complete summary builder
                        summary = self._build_complete_summary(filled)
                        
                        # Mark that we're awaiting confirmation
                        state_manager.state['awaiting_confirmation'] = 'profile_review'
                        state_manager.state['is_reviewing'] = True
                        state['chatbot_state'] = state_manager.state
                        
                        return f"Great! I've collected all the information I need. Here's your complete profile:\n\n{summary}\n\nPlease review everything carefully. If you'd like to make any changes or additions, just let me know! Otherwise, confirm to finalize your media kit."
                    else:
                        parts.append("Is there anything else you'd like to add?")
        
        final_response = "\n\n".join(p.strip() for p in parts if p and p.strip())
        logger.info(f"Final progress response ({len(parts)} parts): {final_response[:100]}...")
        return final_response
    
    async def _build_gather_response(
        self,
        state_manager: StateManager,
        context: StrategyContext,
        required: bool
    ) -> str:
        """Build response for gathering information"""
        
        parts = []
        
        # Acknowledgment if we have previous info
        if context.acknowledge_previous:
            filled = state_manager.get_filled_buckets()
            if filled:
                parts.append(self.templates.get_template(
                    'acknowledge_single',
                    style=context.style_adjustment
                ))
        
        # Generate question
        question = await self._generate_next_question(state_manager, context)
        
        # Add transition if needed
        if parts and question:
            # We have acknowledgment, question is already a string
            # No need to add transition since _generate_next_question handles that
            parts.append(question)
        else:
            parts.append(question)
        
        return "\n\n".join(p.strip() for p in parts if p and p.strip())
    
    def _build_clarification_response(
        self,
        state: GraphState,
        context: StrategyContext
    ) -> str:
        """Build clarification response"""
        
        classification = state.get('classification_result')
        if classification and classification.needs_clarification:
            clarification = classification.needs_clarification
        else:
            clarification = "could you provide more details?"
        
        return self.templates.get_template(
            'need_clarification',
            style=context.style_adjustment,
            clarification=clarification
        )
    
    def _build_completion_response(
        self,
        state_manager: StateManager,
        context: StrategyContext
    ) -> str:
        """Build completion confirmation response"""
        
        filled = state_manager.get_filled_buckets()
        # Use the comprehensive summary builder instead of templates.format_summary
        summary = self._build_complete_summary(filled)
        
        return self.templates.get_template(
            'completion_ready',
            style=context.style_adjustment,
            summary=summary
        )
    
    def _build_blocked_completion_response(
        self,
        state_manager: StateManager,
        context: StrategyContext
    ) -> str:
        """Build response when completion is blocked"""
        
        empty_required = state_manager.get_empty_required_buckets()
        
        # Format missing items
        missing_names = [
            INFORMATION_BUCKETS[bid].name
            for bid in empty_required[:3]  # Show max 3
        ]
        
        formatted_missing = self.templates.format_bucket_list(
            missing_names,
            context.style_adjustment or ConversationStyle.CASUAL
        )
        
        if len(empty_required) > 3:
            formatted_missing += f" ({len(empty_required) - 3} more)"
        
        return self.templates.get_template(
            'completion_blocked',
            style=context.style_adjustment,
            missing=formatted_missing
        )
    
    def _build_error_response(self, context: StrategyContext) -> str:
        """Build error recovery response"""
        return self.templates.get_template(
            'error_recovery',
            style=context.style_adjustment
        )
    
    def _build_rescue_response(
        self,
        state_manager: StateManager,
        context: StrategyContext
    ) -> str:
        """Build conversation rescue response"""
        return self.templates.get_template(
            'conversation_rescue',
            style=context.style_adjustment
        )
    
    async def _generate_next_question(
        self,
        state_manager: StateManager,
        context: StrategyContext
    ) -> str:
        """Generate the next question based on context"""
        
        # Check for user hints about specific information they want to provide
        messages = state_manager.state.get('messages', [])
        if messages:
            last_message = messages[-1]
            last_content = last_message.content if hasattr(last_message, 'content') else last_message.get('content', '')
            
            # Check for LinkedIn hint
            if 'linkedin' in last_content.lower():
                filled = state_manager.get_filled_buckets()
                if 'linkedin_url' not in filled:
                    return "Yes! Please share your LinkedIn profile URL - it helps podcast hosts learn more about your professional background."
        
        if not context.priority_buckets:
            # Check if we should proactively suggest LinkedIn
            filled = state_manager.get_filled_buckets()
            if 'email' in filled and 'linkedin_url' not in filled and 'phone' not in filled:
                # Prioritize LinkedIn after email
                return "Would you like to share your LinkedIn profile URL? It's optional but helps podcast hosts learn more about your professional background."
            return "Is there anything else you'd like to share?"
        
        # Get bucket contexts
        bucket_contexts = [
            self.strategy_engine.get_bucket_context(bucket_id, state_manager)
            for bucket_id in context.priority_buckets
        ]
        
        # Generate question
        question = self.question_generator.generate_question(
            context, state_manager, bucket_contexts
        )
        
        # Handle different return types
        if hasattr(question, 'question_text'):
            # It's a GeneratedQuestion object
            question_text = question.question_text
        elif isinstance(question, str):
            # It's already a string
            question_text = question
        else:
            # Fallback
            logger.error(f"Unexpected question type: {type(question)} - {question}")
            question_text = "What other information would you like to share?"
        
        # Ensure we return a string
        if not isinstance(question_text, str):
            logger.error(f"Question text is not a string: {type(question_text)} - {question_text}")
            return "What other information would you like to share?"
        
        return question_text
    
    def ensure_response_quality(self, response: str) -> str:
        import re

        # ---- diagnostics (optional but super helpful)
        logger.info(
            "ensure_response_quality: pre  real_n=%d, escaped_n=%d",
            response.count("\n"), response.count("\\n")
        )

        if not isinstance(response, str):
            response = str(response)

        # Normalize newline types
        response = response.replace("\r\n", "\n").replace("\r", "\n")

        # Turn *escaped* newlines into real ones (avoid inside code fences)
        if "```" not in response:
            response = response.replace("\\n", "\n")

        # Collapse 3+ consecutive newlines to 2 to keep things tidy
        response = re.sub(r"\n{3,}", "\n\n", response)

        # Per-line whitespace cleanup (preserve line structure)
        lines = response.split("\n")
        cleaned_lines = [" ".join(ln.split()).strip() for ln in lines]
        response = "\n".join(cleaned_lines).strip()

        # Ensure the message ends cleanly (avoid adding punctuation after a blank line)
        if response and response[-1] not in ".!?\n":
            response += "."

        # De-dupe immediate repeated words per line (case-insensitive)
        final_lines = []
        for ln in response.split("\n"):
            if not ln.strip():
                final_lines.append("")
                continue
            tokens = ln.split()
            dedup = [tokens[0]]
            for i in range(1, len(tokens)):
                if tokens[i].lower() != tokens[i - 1].lower():
                    dedup.append(tokens[i])
            final_lines.append(" ".join(dedup))
        response = "\n".join(final_lines)

        logger.info(
            "ensure_response_quality: post real_n=%d, escaped_n=%d",
            response.count("\n"), response.count("\\n")
        )

        return response