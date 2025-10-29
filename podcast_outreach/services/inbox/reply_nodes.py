"""
Reply Assistant Nodes
LangGraph node implementations for AI-powered pitch reply generation
"""

import os
import json
import re
import logging
import asyncio
from typing import TypedDict, List, Optional, Dict, Any
from anthropic import Anthropic, RateLimitError, APITimeoutError, APIConnectionError
from podcast_outreach.database.connection import get_db_async
from podcast_outreach.services.email.draft_manager import DraftManager
from podcast_outreach.services.inbox.reply_prompts import (
    continuation_decision_prompt,
    classification_fewshot,
    draft_generation_prompt,
    rejection_strategy_prompt,
    soft_rejection_drafting_prompt,
    draft_editing_prompt
)
from podcast_outreach.utils.email_formatter import text_to_html

logger = logging.getLogger(__name__)

# Initialize Anthropic client
anthropic_client = Anthropic(api_key=os.getenv("ANTHROPIC_API"))


# --- Retry Logic for AI API Calls ---
async def retry_with_exponential_backoff(
    func,
    max_retries=3,
    initial_delay=1.0,
    max_delay=60.0,
    exponential_base=2.0
):
    """
    Retry a function with exponential backoff for rate limit and timeout errors.

    Args:
        func: Function to retry (should be a callable)
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds
        max_delay: Maximum delay in seconds
        exponential_base: Base for exponential backoff

    Returns:
        Result of the function call

    Raises:
        Exception: If all retries are exhausted
    """
    delay = initial_delay

    for attempt in range(max_retries + 1):
        try:
            return func()
        except (RateLimitError, APITimeoutError, APIConnectionError) as e:
            if attempt == max_retries:
                logger.error(f"Max retries ({max_retries}) exhausted for AI API call: {e}", exc_info=True)
                raise

            # Calculate delay with jitter
            import random
            jitter = random.uniform(0, 0.1 * delay)
            wait_time = min(delay + jitter, max_delay)

            logger.warning(
                f"AI API error (attempt {attempt + 1}/{max_retries + 1}): {type(e).__name__}. "
                f"Retrying in {wait_time:.2f}s..."
            )

            await asyncio.sleep(wait_time)
            delay = min(delay * exponential_base, max_delay)
        except Exception as e:
            # Don't retry for other errors
            logger.error(f"Non-retryable error in AI API call: {e}", exc_info=True)
            raise


# --- State Definition ---
class AgentState(TypedDict):
    """State object passed between LangGraph nodes"""
    # Input fields
    nylas_thread_id: str
    email_text: str
    subject: str
    sender_name: str
    sender_email: str

    # Processing fields
    label: str  # Classification
    relevant_threads: List[str]  # Example email threads
    relevant_document_content: str  # Client context from DB
    rejection_type: str  # Hard or Soft rejection
    challenge_angles: List[str]  # For soft rejections

    # Output fields
    draft: str  # Generated draft
    final_draft: str  # Polished draft
    draft_status: str  # Status of draft save
    draft_id: Optional[int]  # Saved draft message_id

    # Metadata
    campaign_id: Optional[str]
    client_info: Dict[str, Any]
    podcast_info: Dict[str, Any]
    document_extraction_status: str


# --- Node Implementations ---

async def should_continue_processing(state: AgentState) -> str:
    """
    Entry filter: Determines if email should be processed.
    Returns 'end' for spam/irrelevant, 'continue' for valid emails.
    """
    try:
        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=10,
                messages=[{
                    "role": "user",
                    "content": f"{continuation_decision_prompt}\n\n{state['email_text']}"
                }]
            )
        )

        decision = response.content[0].text.strip().lower()
        logger.info(f"Continue processing decision: {decision}")

        return "end" if decision == "no" else "continue"

    except Exception as e:
        logger.error(f"Error in should_continue_processing: {e}")
        return "continue"  # Default to continue on error


async def classify_node(state: AgentState) -> dict:
    """
    Classifies incoming email into categories:
    - Accepted, Conditional, Rejection types, Pay-to-Play, No Guests, Others
    """
    try:
        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=50,
                messages=[{
                    "role": "user",
                    "content": f"{classification_fewshot}\n\nEmail to classify:\n{state['email_text']}"
                }]
            )
        )

        label = response.content[0].text.strip()
        logger.info(f"Email classified as: {label}")

        return {"label": label}

    except Exception as e:
        logger.error(f"Error in classify_node: {e}")
        return {"label": "Others"}


async def get_database_context_node(state: AgentState) -> dict:
    """
    Extract comprehensive context from PostgreSQL database.
    Replaces Google Drive document extraction.

    Steps:
    1. Find pitch from thread_id
    2. Get campaign, media_kit, person, podcast details
    3. Format as structured context for AI
    """
    nylas_thread_id = state.get("nylas_thread_id")

    if not nylas_thread_id:
        return {
            "relevant_document_content": "",
            "document_extraction_status": "No thread_id provided",
            "campaign_id": None,
            "client_info": {},
            "podcast_info": {}
        }

    try:
        async with get_db_async() as db:
            # Step 1: Get comprehensive context from DB
            context_query = """
            SELECT
                -- Campaign info
                c.campaign_id,
                c.campaign_name,
                c.campaign_bio,
                c.campaign_angles,
                c.campaign_keywords,
                c.ideal_podcast_description,

                -- Person/Client info
                p.person_id,
                p.full_name as client_name,
                p.bio as person_bio,
                p.email as client_email,
                p.linkedin_profile_url,
                p.twitter_profile_url,

                -- Media Kit info (rich context)
                mk.full_bio_content,
                mk.summary_bio_content,
                mk.short_bio_content,
                mk.talking_points,
                mk.sample_questions,
                mk.key_achievements,
                mk.previous_appearances,
                mk.headline,
                mk.tagline,
                mk.introduction,

                -- Podcast/Media info
                m.media_id,
                m.name as podcast_name,
                m.description as podcast_description,
                m.category as podcast_category,
                m.website as podcast_website,
                m.host_names,

                -- Pitch info (original outreach)
                pit.pitch_id,
                pit.subject_line as original_subject,
                pit.body_snippet as original_pitch_body,
                pit.recipient_email as host_email

            FROM email_threads et
            JOIN pitches pit ON et.pitch_id = pit.pitch_id
            JOIN campaigns c ON pit.campaign_id = c.campaign_id
            JOIN people p ON c.person_id = p.person_id
            LEFT JOIN media_kits mk ON c.campaign_id = mk.campaign_id
            LEFT JOIN media m ON pit.media_id = m.media_id
            WHERE et.nylas_thread_id = $1
            """

            context_row = await db.fetch_one(context_query, nylas_thread_id)

            if not context_row:
                return {
                    "relevant_document_content": "",
                    "document_extraction_status": "No context found - thread not linked to pitch",
                    "campaign_id": None,
                    "client_info": {},
                    "podcast_info": {}
                }

            # Step 2: Format context for AI (mimics Google Drive document structure)
            # Parse JSONB fields
            talking_points = context_row['talking_points'] or []
            sample_questions = context_row['sample_questions'] or []
            key_achievements = context_row['key_achievements'] or []
            previous_appearances = context_row['previous_appearances'] or []
            campaign_keywords = context_row['campaign_keywords'] or []

            context_text = f"""
═══════════════════════════════════════════════════
CLIENT INFORMATION
═══════════════════════════════════════════════════

Full Name: {context_row['client_name']}
Email: {context_row['client_email']}

Campaign: {context_row['campaign_name']}

FULL BIO:
{context_row['full_bio_content'] or context_row['campaign_bio'] or 'Not available'}

SUMMARY BIO:
{context_row['summary_bio_content'] or 'Not available'}

SHORT BIO (One-liner):
{context_row['short_bio_content'] or 'Not available'}

HEADLINE:
{context_row['headline'] or 'Not available'}

TAGLINE:
{context_row['tagline'] or 'Not available'}

INTRODUCTION:
{context_row['introduction'] or 'Not available'}

═══════════════════════════════════════════════════
TALKING POINTS / ANGLES
═══════════════════════════════════════════════════

Campaign Angles:
{context_row['campaign_angles'] or 'Not specified'}

Campaign Keywords: {', '.join(campaign_keywords)}

Detailed Talking Points:
{json.dumps(talking_points, indent=2) if talking_points else 'Not available'}

═══════════════════════════════════════════════════
SAMPLE INTERVIEW QUESTIONS
═══════════════════════════════════════════════════

{json.dumps(sample_questions, indent=2) if sample_questions else 'Not available'}

═══════════════════════════════════════════════════
KEY ACHIEVEMENTS & CREDENTIALS
═══════════════════════════════════════════════════

{json.dumps(key_achievements, indent=2) if key_achievements else 'Not available'}

═══════════════════════════════════════════════════
PREVIOUS MEDIA APPEARANCES
═══════════════════════════════════════════════════

{json.dumps(previous_appearances, indent=2) if previous_appearances else 'Not available'}

═══════════════════════════════════════════════════
SOCIAL MEDIA PROFILES
═══════════════════════════════════════════════════

LinkedIn: {context_row['linkedin_profile_url'] or 'Not available'}
Twitter: {context_row['twitter_profile_url'] or 'Not available'}

═══════════════════════════════════════════════════
PODCAST SHOW INFORMATION
═══════════════════════════════════════════════════

Podcast Name: {context_row['podcast_name']}
Host(s): {', '.join(context_row['host_names']) if context_row['host_names'] else 'Unknown'}
Category: {context_row['podcast_category'] or 'Not specified'}
Website: {context_row['podcast_website'] or 'Not available'}

Description:
{context_row['podcast_description'] or 'Not available'}

Ideal Podcast Type We Target:
{context_row['ideal_podcast_description'] or 'Not specified'}

═══════════════════════════════════════════════════
ORIGINAL PITCH CONTEXT
═══════════════════════════════════════════════════

Original Subject: {context_row['original_subject']}

Original Pitch Body:
{context_row['original_pitch_body']}

Host Email: {context_row['host_email']}
"""

            return {
                "relevant_document_content": context_text,
                "document_extraction_status": "Success",
                "campaign_id": str(context_row['campaign_id']),
                "client_info": {
                    "person_id": context_row['person_id'],
                    "name": context_row['client_name'],
                    "email": context_row['client_email']
                },
                "podcast_info": {
                    "media_id": context_row['media_id'],
                    "name": context_row['podcast_name'],
                    "host_email": context_row['host_email']
                }
            }

    except Exception as e:
        logger.error(f"Error in get_database_context_node: {e}", exc_info=True)
        return {
            "relevant_document_content": "",
            "document_extraction_status": f"Error: {str(e)}",
            "campaign_id": None,
            "client_info": {},
            "podcast_info": {}
        }


async def get_example_threads_node(state: AgentState) -> dict:
    """
    Fetch successful email thread examples from database.
    Replaces AstraDB vector search.
    """
    email_label = state.get("label", "Others")

    try:
        async with get_db_async() as db:
            # Query for example threads matching classification
            example_query = """
            SELECT
                thread_description,
                example_response,
                outcome
            FROM email_thread_examples
            WHERE classification = $1
               OR classification = 'general'
            ORDER BY success_rating DESC, created_at DESC
            LIMIT 5
            """

            examples = await db.fetch_all(example_query, email_label)

            if not examples:
                # Fallback to general examples
                examples = await db.fetch_all("""
                    SELECT thread_description, example_response, outcome
                    FROM email_thread_examples
                    WHERE classification = 'general'
                    ORDER BY success_rating DESC
                    LIMIT 3
                """)

            # Format examples for the prompt
            formatted_threads = []
            for ex in examples:
                formatted_threads.append(
                    f"--- Example Thread ---\n"
                    f"Scenario: {ex['thread_description']}\n"
                    f"Response: {ex['example_response']}\n"
                    f"Outcome: {ex['outcome']}\n"
                )

            # If no examples in DB, return empty list (AI will still work)
            if not formatted_threads:
                logger.warning(f"No example threads found for classification: {email_label}")

            return {
                "relevant_threads": formatted_threads
            }

    except Exception as e:
        logger.error(f"Error in get_example_threads_node: {e}")
        # Return empty list on error - AI can still generate drafts
        return {
            "relevant_threads": []
        }


def rejection_router(state: AgentState) -> str:
    """
    Routes to rejection handling path if rejection type detected.
    """
    rejection_types = ["Identity-based rejection", "Topic-based rejection", "Qualification-based rejection"]

    if state.get("label") in rejection_types:
        return "handle_rejection"
    else:
        return "standard_pipeline"


async def rejection_strategy_node(state: AgentState) -> dict:
    """
    Analyzes rejection type (Hard vs Soft) and identifies challenge angles.
    Uses actual client/podcast data from database context.
    """
    try:
        # Build prompt with actual context
        prompt = rejection_strategy_prompt.replace("{{email}}", state["email_text"])
        prompt = prompt.replace("{{client}}", state.get("relevant_document_content", "Client information not available"))
        prompt = prompt.replace("{{podcast}}", state.get("podcast_info", {}).get("name", "Podcast information not available"))
        prompt = prompt.replace("{{host_info}}", state.get("sender_name", "Host information not available"))

        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=2000,
                messages=[{
                    "role": "user",
                    "content": prompt
                }]
            )
        )

        response_content = response.content[0].text

        # Extract JSON from response
        try:
            json_start = response_content.rfind("{")
            json_end = response_content.rfind("}") + 1
            json_str = response_content[json_start:json_end]
            result = json.loads(json_str)

            return {
                "rejection_type": result.get("rejection_type", "Hard Rejection"),
                "challenge_angles": result.get("angles", [])
            }
        except Exception:
            logger.warning("Failed to parse rejection strategy JSON, defaulting to Hard Rejection")
            return {"rejection_type": "Hard Rejection", "challenge_angles": []}

    except Exception as e:
        logger.error(f"Error in rejection_strategy_node: {e}")
        return {"rejection_type": "Hard Rejection", "challenge_angles": []}


async def soft_rejection_drafting_node(state: AgentState) -> dict:
    """
    Drafts persuasive counter-response for soft rejections.
    Uses challenge angles and client context.
    """
    try:
        prompt = soft_rejection_drafting_prompt.replace("{{rejection_scenario}}", state["label"])

        angles = state.get("challenge_angles", [])
        angle_replacements = {
            "{{angle1}}": angles[0] if angles else "No specific angle available",
            "{{angle2}}": angles[1] if len(angles) > 1 else "No specific angle available",
            "{{angle3}}": angles[2] if len(angles) > 2 else "No specific angle available"
        }

        for placeholder, value in angle_replacements.items():
            prompt = prompt.replace(placeholder, value)

        prompt = prompt.replace("{{emailthreadhere}}", state["email_text"])

        # Add client context (truncate if too long)
        if state.get("relevant_document_content"):
            context_snippet = state["relevant_document_content"][:2000] + "..." if len(state["relevant_document_content"]) > 2000 else state["relevant_document_content"]
            prompt += f"\n\nAdditional Client Context from Database:\n{context_snippet}"

        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=1500,
                messages=[{
                    "role": "user",
                    "content": prompt
                }]
            )
        )

        draft = response.content[0].text

        # Extract response from tags if present
        if "<response>" in draft and "</response>" in draft:
            start_idx = draft.find("<response>") + len("<response>")
            end_idx = draft.find("</response>")
            draft = draft[start_idx:end_idx].strip()

        # Add signature
        signature = "\n\nBest regards,\nAidrian\nPodcast Guest Relations Manager"
        if not draft.strip().endswith(("Best regards,", "Aidrian", "Podcast Guest Relations Manager")):
            draft = draft.rstrip() + signature

        return {"draft": draft}

    except Exception as e:
        logger.error(f"Error in soft_rejection_drafting_node: {e}", exc_info=True)
        return {"draft": "Error generating rejection response draft."}


async def draft_node(state: AgentState) -> dict:
    """
    Generates standard draft responses (non-rejection cases).
    Uses example threads and client context from database.
    """
    try:
        # Get example threads
        example_threads = state.get("relevant_threads", [])
        examples_text = "\n\n".join(example_threads) if example_threads else "No example threads available"

        # Build prompt with examples
        prompt = draft_generation_prompt.replace("{samplemailshere}", examples_text)

        # Add client context
        if state.get("relevant_document_content"):
            additional_context = f"\n\nAdditional Client Context from Database:\n{state['relevant_document_content']}"
            prompt += additional_context

        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=1500,
                messages=[
                    {
                        "role": "user",
                        "content": f"{prompt}\n\nEmail to respond to:\n{state['email_text']}"
                    }
                ]
            )
        )

        draft = response.content[0].text

        # Add signature
        signature = "\n\nBest regards,\nAidrian\nPodcast Guest Relations Manager"
        if not draft.strip().endswith(("Best regards,", "Aidrian", "Podcast Guest Relations Manager")):
            draft = draft.rstrip() + signature

        logger.info(f"Draft generated: {len(draft)} characters")

        return {"draft": draft}

    except Exception as e:
        logger.error(f"Error in draft_node: {e}", exc_info=True)
        return {"draft": "Error generating draft response."}


async def edit_draft_node(state: AgentState) -> dict:
    """
    Polishes and refines the draft (removes fluff, ensures conciseness).
    """
    try:
        human_message_content = f"""Original Email:\n{state['email_text']}\n\nDraft Response:\n{state['draft']}"""

        response = await retry_with_exponential_backoff(
            lambda: anthropic_client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=1500,
                messages=[
                    {
                        "role": "user",
                        "content": f"{draft_editing_prompt}\n\n{human_message_content}"
                    }
                ]
            )
        )

        final_draft = response.content[0].text.strip()

        logger.info(f"Draft edited: {len(final_draft)} characters")

        return {"final_draft": final_draft}

    except Exception as e:
        logger.error(f"Error in edit_draft_node: {e}", exc_info=True)
        # Fallback to unedited draft
        return {"final_draft": state.get("draft", "")}


async def save_draft_to_db_node(state: AgentState) -> dict:
    """
    Save generated draft to email_messages table using DraftManager.
    Replaces Gmail API draft creation.

    For premium clients: Uses the same grant_id that was used to send the original pitch
    """
    try:
        campaign_id = state.get("campaign_id")
        nylas_thread_id = state.get("nylas_thread_id")
        client_info = state.get("client_info", {})
        podcast_info = state.get("podcast_info", {})

        if not nylas_thread_id:
            return {
                "draft_status": "Failed: No nylas_thread_id available",
                "draft_id": None
            }

        # Get grant_id from the thread's inbound messages
        # This is the UNIVERSAL solution that works for all plan types:
        # - Free/Paid Basic: Inbound message has their connected account's grant_id
        # - Paid Premium: Inbound message has the admin account's grant_id (the one receiving replies)
        async with get_db_async() as db:
            # Get grant_id from ANY message in this thread (prefer inbound, but any will work)
            # The grant_id on inbound messages indicates which account received the reply
            thread_grant = await db.fetch_one("""
                SELECT em.grant_id
                FROM email_threads et
                JOIN email_messages em ON et.thread_id = em.thread_id
                WHERE et.nylas_thread_id = $1
                  AND em.grant_id IS NOT NULL
                ORDER BY
                    CASE WHEN em.direction = 'inbound' THEN 0 ELSE 1 END,  -- Prefer inbound
                    em.message_date DESC  -- Most recent first
                LIMIT 1
            """, nylas_thread_id)

            grant_id = None
            if thread_grant and thread_grant['grant_id']:
                grant_id = thread_grant['grant_id']
                logger.info(f"Using grant_id from thread: {grant_id} (works for all plan types)")
            else:
                # Fallback: Check if campaign has its own grant_id (legacy/self-service)
                if campaign_id:
                    campaign = await db.fetch_one(
                        "SELECT nylas_grant_id FROM campaigns WHERE campaign_id = $1",
                        campaign_id
                    )
                    if campaign and campaign['nylas_grant_id']:
                        grant_id = campaign['nylas_grant_id']
                        logger.info(f"Using grant_id from campaign (fallback): {grant_id}")

            if not grant_id:
                return {
                    "draft_status": "Failed: No grant_id found in thread messages or campaign",
                    "draft_id": None
                }

        # Convert plain text draft to HTML format for proper email rendering
        final_draft_text = state['final_draft']
        final_draft_html = text_to_html(final_draft_text)

        # Determine recipient email: prioritize actual sender (who sent us the email)
        # over database host_email (which might be outdated)
        recipient_email = state.get('sender_email') or podcast_info.get('host_email')

        if not recipient_email:
            logger.error(f"No recipient email found for thread {nylas_thread_id}")
            return {
                "draft_status": "Failed: No recipient email available",
                "draft_id": None
            }

        logger.info(f"Creating draft reply to: {recipient_email} (sender: {state.get('sender_name', 'Unknown')})")

        # Create draft using DraftManager
        draft_result = await DraftManager.create_draft(
            grant_id=grant_id,
            to_emails=[recipient_email],
            subject=f"Re: {state.get('subject', 'Your Podcast Guest Inquiry')}",
            body=final_draft_html,
            created_by=client_info.get('person_id'),
            thread_id=nylas_thread_id  # Link to existing thread
        )

        logger.info(f"Draft saved successfully: message_id={draft_result['message_id']}")

        return {
            "draft_status": f"Success: Draft saved with ID {draft_result['message_id']}",
            "draft_id": draft_result['message_id']
        }

    except Exception as e:
        logger.error(f"Error saving draft to database: {e}", exc_info=True)
        return {
            "draft_status": f"Failed: {str(e)[:100]}...",
            "draft_id": None
        }


def passing_node(state: AgentState) -> AgentState:
    """
    Passthrough node for routing.
    """
    return state
