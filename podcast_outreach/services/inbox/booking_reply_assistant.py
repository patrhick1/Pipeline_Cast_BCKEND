"""
Booking Reply Assistant Service
Internal AI-powered draft generation for pitch replies using LangGraph
"""

import logging
from typing import Dict, Any, Optional
from langgraph.graph import StateGraph, END
from podcast_outreach.services.inbox.reply_nodes import (
    AgentState,
    should_continue_processing,
    classify_node,
    get_database_context_node,
    get_example_threads_node,
    rejection_router,
    rejection_strategy_node,
    soft_rejection_drafting_node,
    draft_node,
    edit_draft_node,
    save_draft_to_db_node,
    passing_node
)
from podcast_outreach.database.connection import get_db_async

logger = logging.getLogger(__name__)


class BookingReplyAssistant:
    """
    AI-powered service for generating intelligent pitch reply drafts.

    Features:
    - Classifies email responses (Accepted, Conditional, Rejection types, etc.)
    - Extracts campaign/media_kit context from PostgreSQL
    - Generates context-aware draft responses
    - Handles rejection counter-offers intelligently
    - Saves drafts to database for client review
    """

    def __init__(self):
        """Initialize the LangGraph workflow"""
        self.graph = self._build_graph()
        logger.info("BookingReplyAssistant initialized with LangGraph workflow")

    def _build_graph(self) -> StateGraph:
        """
        Build the LangGraph workflow for draft generation.

        Flow:
        1. Filter spam/irrelevant
        2. Classify response type
        3. Get DB context (campaign, media kit, etc.)
        4. Get example threads
        5. Route: rejection path OR standard path
        6. Generate draft
        7. Edit/polish draft
        8. Save to database
        """
        builder = StateGraph(AgentState)

        # Add all nodes
        builder.add_node("classify", classify_node)
        builder.add_node("get_context", get_database_context_node)
        builder.add_node("get_examples", get_example_threads_node)
        builder.add_node("rejection_routing", passing_node)
        builder.add_node("rejection_strategy", rejection_strategy_node)
        builder.add_node("soft_rejection_drafting", soft_rejection_drafting_node)
        builder.add_node("generate_draft", draft_node)
        builder.add_node("edit_draft", edit_draft_node)
        builder.add_node("save_draft", save_draft_to_db_node)

        # Define edges
        builder.set_entry_point("classify")

        # Main flow
        builder.add_edge("classify", "get_context")
        builder.add_edge("get_context", "get_examples")
        builder.add_edge("get_examples", "rejection_routing")

        # Rejection routing
        builder.add_conditional_edges(
            "rejection_routing",
            rejection_router,
            {
                "handle_rejection": "rejection_strategy",
                "standard_pipeline": "generate_draft"
            }
        )

        # Rejection path
        builder.add_edge("rejection_strategy", "soft_rejection_drafting")
        builder.add_edge("soft_rejection_drafting", "edit_draft")

        # Standard path
        builder.add_edge("generate_draft", "edit_draft")

        # Common path (both converge)
        builder.add_edge("edit_draft", "save_draft")
        builder.add_edge("save_draft", END)

        return builder.compile()

    async def generate_reply_draft(
        self,
        nylas_thread_id: str,
        email_text: str,
        subject: str,
        sender_email: str,
        sender_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generate an AI-powered draft reply for a pitch response.

        Args:
            nylas_thread_id: Nylas thread ID to link draft to existing conversation
            email_text: The email body content to respond to
            subject: Email subject line
            sender_email: Sender's email address
            sender_name: Sender's name (optional)

        Returns:
            Dictionary containing:
                - status: 'success', 'skipped', or 'error'
                - classification: Email category
                - draft: Generated draft text
                - draft_id: Saved draft message_id (if successful)
                - final_draft: Polished draft text
                - context_used: Whether DB context was successfully extracted
                - rejection_type: 'Hard Rejection', 'Soft Rejection', or None

        Example:
            >>> assistant = BookingReplyAssistant()
            >>> result = await assistant.generate_reply_draft(
            ...     nylas_thread_id="abc123",
            ...     email_text="Thanks for reaching out! Could you send over his bio?",
            ...     subject="Re: Podcast Guest Inquiry",
            ...     sender_email="host@podcast.com",
            ...     sender_name="Jane Doe"
            ... )
            >>> print(result['final_draft'])
        """
        try:
            # Build initial state
            initial_state = {
                "nylas_thread_id": nylas_thread_id,
                "email_text": email_text,
                "subject": subject,
                "sender_email": sender_email,
                "sender_name": sender_name or "Unknown"
            }

            # Check if we should process this email
            should_process = await should_continue_processing(initial_state)

            if should_process == "end":
                logger.info(f"Email filtered out as spam/irrelevant: {subject}")
                return {
                    "status": "skipped",
                    "reason": "Email classified as spam or irrelevant",
                    "classification": "spam"
                }

            # Run the graph
            logger.info(f"Processing email reply for thread: {nylas_thread_id}")
            final_state = await self.graph.ainvoke(initial_state)

            # Extract results
            return {
                "status": "success" if final_state.get("draft_id") else "partial_success",
                "classification": final_state.get("label", "unknown"),
                "draft": final_state.get("draft", ""),
                "final_draft": final_state.get("final_draft", ""),
                "draft_id": final_state.get("draft_id"),
                "draft_status": final_state.get("draft_status", ""),
                "context_used": final_state.get("document_extraction_status") == "Success",
                "rejection_type": final_state.get("rejection_type"),
                "challenge_angles": final_state.get("challenge_angles", []),
                "campaign_id": final_state.get("campaign_id"),
                "sender_email": sender_email,
                "sender_name": sender_name,
                "subject": subject
            }

        except Exception as e:
            logger.error(f"Error in generate_reply_draft: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "classification": "unknown"
            }

    async def get_thread_info(self, nylas_thread_id: str) -> Optional[Dict[str, Any]]:
        """
        Get thread information from database to verify it exists and is linked to a pitch.

        Args:
            nylas_thread_id: Nylas thread ID

        Returns:
            Dictionary with thread info or None if not found
        """
        try:
            async with get_db_async() as db:
                thread_info = await db.fetch_one("""
                    SELECT
                        et.thread_id,
                        et.pitch_id,
                        et.campaign_id,
                        et.subject,
                        et.last_message_at,
                        c.campaign_name,
                        p.full_name as client_name
                    FROM email_threads et
                    LEFT JOIN campaigns c ON et.campaign_id = c.campaign_id
                    LEFT JOIN people p ON c.person_id = p.person_id
                    WHERE et.nylas_thread_id = $1
                """, nylas_thread_id)

                return dict(thread_info) if thread_info else None

        except Exception as e:
            logger.error(f"Error getting thread info: {e}")
            return None


# Singleton instance
booking_reply_assistant = BookingReplyAssistant()


# Convenience function for direct use
async def generate_pitch_reply(
    nylas_thread_id: str,
    email_text: str,
    subject: str,
    sender_email: str,
    sender_name: Optional[str] = None
) -> Dict[str, Any]:
    """
    Convenience function to generate a pitch reply draft.

    Args:
        nylas_thread_id: Nylas thread ID
        email_text: Email body to respond to
        subject: Email subject
        sender_email: Sender's email
        sender_name: Sender's name (optional)

    Returns:
        Draft generation result dictionary

    Example:
        >>> from podcast_outreach.services.inbox.booking_reply_assistant import generate_pitch_reply
        >>> result = await generate_pitch_reply(
        ...     nylas_thread_id="thread123",
        ...     email_text="I'd love to have your client on the show!",
        ...     subject="Re: Guest Inquiry",
        ...     sender_email="host@example.com"
        ... )
        >>> print(result['final_draft'])
    """
    return await booking_reply_assistant.generate_reply_draft(
        nylas_thread_id=nylas_thread_id,
        email_text=email_text,
        subject=subject,
        sender_email=sender_email,
        sender_name=sender_name
    )
