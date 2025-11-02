# podcast_outreach/services/pitches/parallel_generator.py

"""
Parallel pitch generation service using native AsyncAnthropic client.
Implements rate-limited concurrent API calls to maximize throughput while staying within Anthropic limits.

Based on the pattern from parrallel_pitching.md with proper rate limiting and retry logic.
"""

import asyncio
import time
import logging
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime

# Native Anthropic SDK for async support
from anthropic import AsyncAnthropic, RateLimitError, APIError

# Project imports
from podcast_outreach.config import ANTHROPIC_API_KEY
from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries import pitch_generations as pitch_gen_queries
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import review_tasks as review_task_queries
from podcast_outreach.database.queries import pitch_templates as pitch_template_queries
from podcast_outreach.services.ai.tracker import tracker as ai_tracker

# Import configuration constants
from podcast_outreach.services.pitches.config import (
    TARGET_RPS,
    LAUNCH_INTERVAL,
    PARALLEL_CONCURRENCY,
    MAX_RETRIES,
    BASE_BACKOFF,
    MAX_BACKOFF,
    DEFAULT_PITCH_MODEL,
    DEFAULT_SUBJECT_MODEL,
    PITCH_TEMPERATURE,
    SUBJECT_TEMPERATURE,
    MAX_TOKENS_PITCH_BODY,
    MAX_TOKENS_SUBJECT,
    ENABLE_RETRY_LOGIC,
    LOG_RATE_LIMIT_HITS,
    LOG_RETRY_ATTEMPTS,
    LOG_BATCH_PROGRESS,
    LOG_TOKEN_USAGE
)

# Import helper methods from existing generator
from podcast_outreach.services.pitches.generator import PitchGeneratorService

logger = get_logger(__name__)


class ParallelPitchGenerator:
    """
    Parallel pitch generation using AsyncAnthropic with rate limiting.

    Features:
    - Concurrent API calls with semaphore control (15 in-flight max)
    - Launch rate throttling (1.67 rps to stay within token limits)
    - Automatic retry with exponential backoff for rate limit errors
    - Reuses existing pitch generation logic from PitchGeneratorService
    """

    def __init__(self):
        """Initialize the parallel pitch generator with rate limiting."""
        # Native AsyncAnthropic client for parallel calls
        self.client = AsyncAnthropic(api_key=ANTHROPIC_API_KEY)

        # Concurrency control: max in-flight requests
        self.semaphore = asyncio.Semaphore(PARALLEL_CONCURRENCY)

        # Rate limiting: track last launch time
        self._last_launch_time = 0.0
        self._launch_lock = asyncio.Lock()

        # Get existing generator service for helper methods
        self.generator_service = PitchGeneratorService()

        logger.info(
            f"ParallelPitchGenerator initialized: "
            f"concurrency={PARALLEL_CONCURRENCY}, target_rps={TARGET_RPS}, "
            f"launch_interval={LAUNCH_INTERVAL}s"
        )

    async def _build_system_prompt_with_context(
        self,
        campaign_data: Dict[str, Any],
        is_subject_line: bool = False
    ) -> str:
        """
        Build a system prompt that includes cached campaign context.

        The campaign data is included in the system message so it benefits
        from prompt caching across all pitches from the same campaign.

        Args:
            campaign_data: Campaign information (cached across pitches)
            is_subject_line: If True, generate subject line prompt; else pitch body

        Returns:
            System prompt string with integrated campaign context
        """
        campaign_name = campaign_data.get('client_name', 'Guest')
        campaign_bio = campaign_data.get('campaign_bio', '')
        campaign_angles = campaign_data.get('campaign_angles', '')

        if is_subject_line:
            base_prompt = """You are an expert at writing compelling, concise email subject lines for podcast pitch emails.

Your subject lines have an 85% open rate because they:
1. Are specific and relevant to the recipient
2. Create curiosity without being clickbait
3. Keep under 60 characters for mobile optimization
4. Sound personal, not automated
5. Often reference a specific episode or topic

Generate ONLY the subject line text - no quotes, no "Subject:" prefix, just the text."""
        else:
            base_prompt = """You are an elite podcast pitch writer who has successfully booked hundreds of podcast appearances. Your pitches have an 85% open rate and 40% positive response rate.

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

        # Add cached campaign context to system prompt
        cached_context = f"""

CACHED CAMPAIGN CONTEXT (consistent across all pitches):
Guest Name: {campaign_name}
Guest Bio: {campaign_bio}
Campaign Angles: {campaign_angles}"""

        return base_prompt + cached_context

    async def _throttled_launch(self, coro):
        """
        Launch a coroutine with rate limiting.
        Ensures we don't exceed TARGET_RPS by adding delays between launches.

        Pattern from parrallel_pitching.md (lines 67-73).
        """
        async with self._launch_lock:
            current_time = time.monotonic()
            wait_time = max(0.0, self._last_launch_time + LAUNCH_INTERVAL - current_time)
            if wait_time > 0:
                await asyncio.sleep(wait_time)
            self._last_launch_time = time.monotonic()

        return await coro

    async def _call_claude_with_retry(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str = DEFAULT_PITCH_MODEL,
        temperature: float = PITCH_TEMPERATURE,
        max_tokens: int = MAX_TOKENS_PITCH_BODY,
        attempt_context: str = "API call"
    ) -> Tuple[Optional[str], Dict[str, int]]:
        """
        Make a single Claude API call with retry logic.

        Args:
            system_prompt: System instruction for Claude
            user_prompt: User message with pitch request
            model: Model name (e.g., "claude-sonnet-4-5")
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            attempt_context: Description for logging (e.g., "pitch body", "subject line")

        Returns:
            Tuple of (generated_text, token_usage_dict)
        """
        token_usage = {"input_tokens": 0, "output_tokens": 0}

        for attempt in range(MAX_RETRIES):
            try:
                # Make the API call
                response = await self.client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=[{
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"}
                    }],
                    messages=[{"role": "user", "content": user_prompt}]
                )

                # Extract response text
                generated_text = response.content[0].text if response.content else None

                # Track token usage
                token_usage["input_tokens"] = response.usage.input_tokens
                token_usage["output_tokens"] = response.usage.output_tokens

                if LOG_TOKEN_USAGE:
                    logger.debug(
                        f"{attempt_context}: tokens={token_usage['input_tokens']}in + "
                        f"{token_usage['output_tokens']}out"
                    )

                return generated_text, token_usage

            except RateLimitError as e:
                # Rate limit hit - implement retry with backoff
                if not ENABLE_RETRY_LOGIC or attempt >= MAX_RETRIES - 1:
                    logger.error(f"{attempt_context}: Rate limit hit, no retries left")
                    raise

                # Calculate backoff time
                # Respect Retry-After header if present, otherwise use exponential backoff
                retry_after = None
                if hasattr(e, 'response') and hasattr(e.response, 'headers'):
                    retry_after = e.response.headers.get('retry-after')

                if retry_after:
                    backoff_time = int(retry_after)
                else:
                    backoff_time = min(BASE_BACKOFF * (2 ** attempt), MAX_BACKOFF)

                if LOG_RATE_LIMIT_HITS or LOG_RETRY_ATTEMPTS:
                    logger.warning(
                        f"{attempt_context}: Rate limit hit, retrying in {backoff_time}s "
                        f"(attempt {attempt + 1}/{MAX_RETRIES})"
                    )

                await asyncio.sleep(backoff_time)

            except APIError as e:
                # Other API errors - log and retry
                if attempt >= MAX_RETRIES - 1:
                    logger.error(f"{attempt_context}: API error after {MAX_RETRIES} attempts: {e}")
                    raise

                backoff_time = min(BASE_BACKOFF * (2 ** attempt), MAX_BACKOFF)

                if LOG_RETRY_ATTEMPTS:
                    logger.warning(
                        f"{attempt_context}: API error, retrying in {backoff_time}s: {e}"
                    )

                await asyncio.sleep(backoff_time)

        # Should not reach here, but handle gracefully
        logger.error(f"{attempt_context}: Failed after {MAX_RETRIES} attempts")
        return None, token_usage

    async def _generate_pitch_body(
        self,
        campaign_data: Dict[str, Any],
        user_prompt: str
    ) -> Tuple[Optional[str], Dict[str, int]]:
        """Generate pitch email body using Claude API with cached campaign context."""
        system_prompt = await self._build_system_prompt_with_context(
            campaign_data=campaign_data,
            is_subject_line=False
        )

        return await self._call_claude_with_retry(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=DEFAULT_PITCH_MODEL,
            temperature=PITCH_TEMPERATURE,
            max_tokens=MAX_TOKENS_PITCH_BODY,
            attempt_context="Pitch body generation"
        )

    async def _generate_subject_line(
        self,
        campaign_data: Dict[str, Any],
        media_data: Dict[str, Any],
        episode_data: Dict[str, Any],
        generated_body: str
    ) -> Tuple[Optional[str], Dict[str, int]]:
        """Generate subject line for the pitch email using Claude API with cached campaign context."""
        # Build system prompt with cached campaign context
        system_prompt = await self._build_system_prompt_with_context(
            campaign_data=campaign_data,
            is_subject_line=True
        )

        podcast_name = media_data.get('name', '')
        host_name = media_data.get('host_names', [''])[0] if media_data.get('host_names') else ''
        client_name = campaign_data.get('client_name', '')
        episode_title = episode_data.get('title', '')

        user_prompt = f"""Generate a compelling subject line for this podcast pitch email.

Podcast: {podcast_name}
Host: {host_name}
Guest: {client_name}
Episode referenced: {episode_title}

Email body preview (first 200 chars):
{generated_body[:200]}

Generate a subject line that will get this email opened."""

        return await self._call_claude_with_retry(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=DEFAULT_SUBJECT_MODEL,
            temperature=SUBJECT_TEMPERATURE,
            max_tokens=MAX_TOKENS_SUBJECT,
            attempt_context="Subject line generation"
        )

    async def generate_pitch_parallel(
        self,
        match_id: int,
        pitch_template_id: str = "generic_pitch_v1",
        pitch_type: str = "initial",
        parent_pitch_gen_id: Optional[int] = None,
        follow_up_delay_days: Optional[int] = None,
        progress_callback: Optional[callable] = None
    ) -> Dict[str, Any]:
        """
        Generate a single pitch using parallel-optimized AsyncAnthropic client.

        This method is designed to be called concurrently for multiple matches.
        Uses semaphore control and rate limiting to stay within API limits.

        Args:
            match_id: Match suggestion ID
            pitch_template_id: Template to use for generation
            pitch_type: Type of pitch (initial, follow_up_1, etc.)
            parent_pitch_gen_id: Parent pitch for follow-ups
            follow_up_delay_days: Delay for follow-ups
            progress_callback: Optional callback for progress tracking

        Returns:
            Result dict with status, pitch_gen_id, and details
        """
        result = {
            "status": "failed",
            "message": "An unexpected error occurred.",
            "pitch_gen_id": None,
            "match_id": match_id,
            "error_details": None
        }

        async with self.semaphore:  # Acquire semaphore slot
            try:
                # Fetch match data
                match_suggestion = await match_queries.get_match_suggestion_by_id_from_db(match_id)
                if not match_suggestion:
                    result["message"] = f"Match {match_id} not found"
                    return result

                if match_suggestion.get('status') != 'approved':
                    result["message"] = f"Match {match_id} not approved (status: {match_suggestion.get('status')})"
                    return result

                campaign_id = match_suggestion['campaign_id']
                media_id = match_suggestion['media_id']

                # Fetch related data in parallel
                campaign_data, media_data = await asyncio.gather(
                    campaign_queries.get_campaign_by_id(campaign_id),
                    media_queries.get_media_by_id_from_db(media_id)
                )

                if not campaign_data or not media_data:
                    result["message"] = "Campaign or Media data not found"
                    return result

                # Get best episode
                best_matching_episode_id = match_suggestion.get('best_matching_episode_id')
                if best_matching_episode_id:
                    best_episode_data = await episode_queries.get_episode_by_id(best_matching_episode_id)
                    match_score = match_suggestion.get('match_score', 0)
                else:
                    best_episode_data, match_score = await self.generator_service.select_best_episode(
                        campaign_id, media_id
                    )

                if not best_episode_data:
                    result["message"] = "No suitable episode found"
                    return result

                # Get sequence number
                sequence_number = await pitch_gen_queries.get_next_sequence_number(match_id)

                # Fetch template from DB
                db_template = await pitch_template_queries.get_template_by_id(pitch_template_id)
                if not db_template or not db_template.get('prompt_body'):
                    result["message"] = f"Template '{pitch_template_id}' not found"
                    return result

                # Build input variables using shared helper from generator service
                inputs = await self.generator_service._build_pitch_inputs(
                    campaign_data=campaign_data,
                    media_data=media_data,
                    episode_data=best_episode_data,
                    pitch_type=pitch_type,
                    parent_pitch_gen_id=parent_pitch_gen_id,
                    follow_up_delay_days=follow_up_delay_days
                )

                # Convert template format and fill with inputs
                pitch_template_content = self.generator_service._convert_template_format(db_template['prompt_body'])

                # Build user prompt with template and inputs
                user_prompt = pitch_template_content.format(**inputs) + "\n\nGenerate the pitch email based on the above template and the provided information."

                # Generate pitch body using native AsyncAnthropic with throttled parallel call
                # System prompt is built with cached campaign context in _generate_pitch_body
                start_time = time.time()
                pitch_body, body_tokens = await self._throttled_launch(
                    self._generate_pitch_body(campaign_data, user_prompt)
                )

                if not pitch_body:
                    result["message"] = "Failed to generate pitch body"
                    return result

                # Strip "Subject:" line if AI incorrectly adds it (same as sequential)
                if pitch_body.strip().startswith('Subject:'):
                    lines = pitch_body.split('\n')
                    for i, line in enumerate(lines):
                        if i == 0:
                            continue
                        if line.strip():
                            pitch_body = '\n'.join(lines[i:])
                            logger.warning(f"Stripped 'Subject:' line from pitch body")
                            break

                # Generate/reuse subject line (same logic as sequential generator)
                subject_line = None
                subject_tokens = {"input_tokens": 0, "output_tokens": 0}

                if sequence_number >= 2 and match_id:
                    # Reuse initial pitch subject line for follow-ups
                    initial_pitch = await pitch_gen_queries.get_pitch_generation_by_match_and_sequence(
                        match_id=match_id, sequence_number=1
                    )
                    if initial_pitch:
                        initial_pitch_record = await pitch_queries.get_pitch_by_pitch_gen_id(
                            initial_pitch['pitch_gen_id']
                        )
                        if initial_pitch_record and initial_pitch_record.get('subject_line'):
                            subject_line = initial_pitch_record['subject_line']
                            logger.info(f"Reusing subject from initial pitch: {subject_line}")

                    if not subject_line:
                        subject_line = f"Re: {media_data.get('name', 'your podcast')}"
                        logger.warning(f"Using fallback subject: {subject_line}")
                else:
                    # Generate new subject line for initial pitch
                    subject_line, subject_tokens = await self._generate_subject_line(
                        campaign_data=campaign_data,
                        media_data=media_data,
                        episode_data=best_episode_data,
                        generated_body=pitch_body
                    )

                    if not subject_line:
                        subject_line = f"Regarding {media_data.get('name', 'your podcast')}: Guest idea"
                        logger.warning(f"Using fallback subject: {subject_line}")

                # Clean subject line
                subject_line = subject_line.strip().strip('"\'')

                # Aggregate token usage
                token_usage = {
                    "input_tokens": body_tokens.get("input_tokens", 0) + subject_tokens.get("input_tokens", 0),
                    "output_tokens": body_tokens.get("output_tokens", 0) + subject_tokens.get("output_tokens", 0)
                }
                exec_time = time.time() - start_time

                if not pitch_body or not subject_line:
                    result["message"] = "AI failed to generate complete pitch"
                    result["error_details"] = {"pitch_body": pitch_body, "subject_line": subject_line}
                    return result

                # Check for duplicates
                if pitch_type != 'custom':
                    existing = await pitch_gen_queries.get_pitch_generation_by_match_and_type(
                        match_id, pitch_type
                    )
                    if existing:
                        result["message"] = f"A {pitch_type} pitch already exists for match {match_id}"
                        result["pitch_gen_id"] = existing['pitch_gen_id']
                        result["status"] = "duplicate"
                        return result

                # Set default follow-up delays
                if follow_up_delay_days is None and pitch_type != 'initial':
                    default_delays = {
                        'follow_up_1': 3, 'follow_up_2': 3, 'follow_up_3': 3,
                        'follow_up_4': 3, 'follow_up_breakup': 14
                    }
                    follow_up_delay_days = default_delays.get(pitch_type, 3)

                # Save pitch generation
                pitch_gen_data = {
                    "campaign_id": campaign_id,
                    "media_id": media_id,
                    "match_id": match_id,
                    "pitch_type": pitch_type,
                    "sequence_number": sequence_number,
                    "parent_pitch_gen_id": parent_pitch_gen_id,
                    "template_id": pitch_template_id,
                    "draft_text": pitch_body,
                    "ai_model_used": DEFAULT_PITCH_MODEL,
                    "pitch_topic": best_episode_data.get('title'),
                    "temperature": PITCH_TEMPERATURE,
                    "generation_status": "draft",
                    "send_ready_bool": False,
                    "follow_up_delay_days": follow_up_delay_days
                }

                created_pitch_gen = await pitch_gen_queries.create_pitch_generation_in_db(
                    pitch_gen_data, generated_by=-2  # System AI
                )

                if not created_pitch_gen:
                    result["message"] = "Failed to save pitch generation to database"
                    return result

                result["pitch_gen_id"] = created_pitch_gen['pitch_gen_id']

                # Use verified emails from match
                verified_emails = match_suggestion.get('verified_recipient_emails')
                recipient_email = verified_emails if verified_emails else media_data.get('contact_email')

                # Create pitch record
                pitch_data = {
                    "campaign_id": campaign_id,
                    "media_id": media_id,
                    "attempt_no": 1,
                    "match_score": match_score,
                    "matched_keywords": match_suggestion.get('matched_keywords'),
                    "score_evaluated_at": datetime.utcnow(),
                    "outreach_type": "cold_email",
                    "recipient_email": recipient_email,
                    "subject_line": subject_line,
                    "body_snippet": pitch_body[:250],
                    "pitch_gen_id": created_pitch_gen['pitch_gen_id'],
                    "pitch_state": "generated",
                    "client_approval_status": "pending_review"
                }

                created_pitch = await pitch_queries.create_pitch_in_db(pitch_data, created_by=-2)

                if not created_pitch:
                    result["message"] = "Failed to save pitch record"
                    return result

                # Create review task
                review_task_data = {
                    "task_type": "pitch_review",
                    "related_id": created_pitch_gen['pitch_gen_id'],
                    "campaign_id": campaign_id,
                    "status": "pending",
                    "notes": f"Review generated pitch for '{campaign_data.get('campaign_name')}' and '{media_data.get('name')}'."
                }

                created_review_task = await review_task_queries.create_review_task_in_db(review_task_data)

                if created_review_task:
                    result["review_task_id"] = created_review_task['review_task_id']

                # Track AI usage
                await ai_tracker.log_usage(
                    workflow="pitch_generation_body",
                    model=DEFAULT_PITCH_MODEL,
                    tokens_in=token_usage.get("input_tokens", 0),
                    tokens_out=token_usage.get("output_tokens", 0),
                    execution_time=exec_time,
                    endpoint="parallel_pitch_generation",
                    related_media_id=media_data.get('media_id'),
                    related_campaign_id=campaign_data.get('campaign_id')
                )

                result["status"] = "success"
                result["message"] = "Pitch generated successfully"
                result["token_usage"] = token_usage

                # Call progress callback if provided
                if progress_callback:
                    await progress_callback(match_id, result)

                return result

            except Exception as e:
                logger.error(f"Error generating pitch for match {match_id}: {e}", exc_info=True)
                result["message"] = f"Error: {str(e)}"
                result["error_details"] = str(e)
                return result

    async def generate_batch_parallel(
        self,
        match_requests: List[Dict[str, Any]],
        progress_callback: Optional[callable] = None
    ) -> Dict[str, Any]:
        """
        Generate pitches for multiple matches in parallel.

        Args:
            match_requests: List of dicts with keys: match_id, pitch_template_id, pitch_type, etc.
            progress_callback: Optional callback for progress updates

        Returns:
            Summary dict with successful, failed, and duplicate results
        """
        start_time = time.time()
        total_matches = len(match_requests)

        logger.info(
            f"Starting parallel pitch generation for {total_matches} matches "
            f"(concurrency={PARALLEL_CONCURRENCY}, target_rps={TARGET_RPS})"
        )

        # Create tasks for all matches
        tasks = [
            asyncio.create_task(
                self.generate_pitch_parallel(
                    match_id=req['match_id'],
                    pitch_template_id=req.get('pitch_template_id', 'generic_pitch_v1'),
                    pitch_type=req.get('pitch_type', 'initial'),
                    parent_pitch_gen_id=req.get('parent_pitch_gen_id'),
                    follow_up_delay_days=req.get('follow_up_delay_days'),
                    progress_callback=progress_callback
                )
            )
            for req in match_requests
        ]

        # Wait for all tasks to complete
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Categorize results
        successful = []
        failed = []
        duplicates = []
        total_tokens = {"input_tokens": 0, "output_tokens": 0}

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                failed.append({
                    "match_id": match_requests[i]['match_id'],
                    "error": str(result)
                })
            elif result.get('status') == 'success':
                successful.append(result)
                # Aggregate token usage
                if 'token_usage' in result:
                    total_tokens['input_tokens'] += result['token_usage'].get('input_tokens', 0)
                    total_tokens['output_tokens'] += result['token_usage'].get('output_tokens', 0)
            elif result.get('status') == 'duplicate':
                duplicates.append(result)
            else:
                failed.append(result)

        elapsed_time = time.time() - start_time

        summary = {
            "total_requested": total_matches,
            "successful": len(successful),
            "failed": len(failed),
            "duplicates": len(duplicates),
            "successful_pitches": successful,
            "failed_pitches": failed,
            "duplicate_pitches": duplicates,
            "total_token_usage": total_tokens,
            "elapsed_time_seconds": round(elapsed_time, 2),
            "average_time_per_pitch": round(elapsed_time / total_matches, 2) if total_matches > 0 else 0
        }

        logger.info(
            f"Parallel pitch generation complete: {len(successful)}/{total_matches} successful "
            f"in {elapsed_time:.2f}s ({len(failed)} failed, {len(duplicates)} duplicates)"
        )

        if LOG_TOKEN_USAGE:
            logger.info(
                f"Total tokens: {total_tokens['input_tokens']} input + "
                f"{total_tokens['output_tokens']} output"
            )

        return summary


# Singleton instance for reuse
parallel_pitch_generator = ParallelPitchGenerator()
