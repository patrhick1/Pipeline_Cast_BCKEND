"""
Email Verification Service using Kickbox API.

Provides email validation at multiple stages:
1. Discovery - Queue for bulk verification during podcast discovery
2. Bulk - Batch verification for large datasets
3. Pre-send - Final check before email sending (cache-only)
4. Cache management - Smart caching to reduce API costs

Based on specification: podcast_contact_verifier.md v2.5
"""

import logging
import asyncio
import os
import json
from typing import Tuple, Dict, Optional, List
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

# Load environment variables from .env file (if present)
load_dotenv()

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.integrations.kickbox import KickboxClient

logger = logging.getLogger(__name__)


# ========================================================================
# Rate Limiter for Kickbox API (Token Bucket Algorithm)
# ========================================================================
class TokenBucketRateLimiter:
    """
    Token bucket rate limiter for API calls.

    Kickbox limits:
    - Single verification: 200 requests/minute
    - Bulk verification: 10 jobs/minute

    This implementation uses a conservative limit of 150 req/min for single
    verification to provide a safety buffer and prevent hitting rate limits.
    """

    def __init__(self, rate_per_minute: int = 150):
        """
        Initialize rate limiter.

        Args:
            rate_per_minute: Maximum requests per minute (default: 150)
        """
        self.rate_per_minute = rate_per_minute
        self.tokens = rate_per_minute  # Start with full bucket
        self.max_tokens = rate_per_minute
        self.last_refill = datetime.now(timezone.utc)
        self.lock = asyncio.Lock()

        # Metrics
        self.total_requests = 0
        self.total_rate_limited = 0
        self.total_wait_time_seconds = 0.0

        logger.info(f"TokenBucketRateLimiter initialized: {rate_per_minute} requests/minute")

    async def acquire(self, tokens: int = 1) -> float:
        """
        Acquire tokens from the bucket, waiting if necessary.

        Args:
            tokens: Number of tokens to acquire (default: 1)

        Returns:
            Wait time in seconds (0 if no wait needed)
        """
        async with self.lock:
            # Refill tokens based on time elapsed
            now = datetime.now(timezone.utc)
            time_passed = (now - self.last_refill).total_seconds()
            tokens_to_add = (time_passed / 60.0) * self.rate_per_minute

            self.tokens = min(self.max_tokens, self.tokens + tokens_to_add)
            self.last_refill = now

            # Check if we have enough tokens
            if self.tokens >= tokens:
                # Enough tokens available
                self.tokens -= tokens
                self.total_requests += 1
                return 0.0
            else:
                # Not enough tokens - calculate wait time
                tokens_needed = tokens - self.tokens
                wait_seconds = (tokens_needed / self.rate_per_minute) * 60.0

                # Update metrics
                self.total_requests += 1
                self.total_rate_limited += 1
                self.total_wait_time_seconds += wait_seconds

                logger.warning(
                    f"Rate limit reached - waiting {wait_seconds:.2f}s "
                    f"(tokens available: {self.tokens:.2f}, needed: {tokens})"
                )

                # Wait for tokens to refill
                await asyncio.sleep(wait_seconds)

                # Deduct tokens after waiting
                self.tokens = max(0, self.tokens - tokens + (wait_seconds / 60.0) * self.rate_per_minute)
                self.last_refill = datetime.now(timezone.utc)

                return wait_seconds

    def get_metrics(self) -> Dict:
        """Get rate limiter metrics."""
        return {
            'total_requests': self.total_requests,
            'total_rate_limited': self.total_rate_limited,
            'total_wait_time_seconds': self.total_wait_time_seconds,
            'rate_limit_hit_percentage': (
                (self.total_rate_limited / self.total_requests * 100)
                if self.total_requests > 0 else 0
            ),
            'current_tokens': self.tokens,
            'max_tokens': self.max_tokens
        }


# Global rate limiter instance (shared across all EmailVerificationService instances)
_global_rate_limiter = None

def get_rate_limiter() -> TokenBucketRateLimiter:
    """Get or create the global rate limiter instance."""
    global _global_rate_limiter
    if _global_rate_limiter is None:
        # Get rate limit from environment (default: 150 req/min)
        rate_limit = int(os.getenv("KICKBOX_RATE_LIMIT_PER_MINUTE", "150"))
        _global_rate_limiter = TokenBucketRateLimiter(rate_per_minute=rate_limit)
    return _global_rate_limiter
# ========================================================================

# Configuration (can be overridden by environment variables)
VERIFICATION_CACHE_TTL_DAYS = int(os.getenv("EMAIL_VERIFICATION_CACHE_TTL_DAYS", "60"))
KICKBOX_SCORE_THRESHOLD = int(os.getenv("EMAIL_VERIFICATION_SCORE_THRESHOLD", "50"))
BULK_BATCH_SIZE = int(os.getenv("EMAIL_VERIFICATION_BULK_BATCH_SIZE", "500"))
VERIFICATION_ENABLED = os.getenv("EMAIL_VERIFICATION_ENABLED", "true").lower() == "true"
# Enable just-in-time inline verification for legacy pitches (created before rollout date)
VERIFY_LEGACY_PITCHES_INLINE = os.getenv("VERIFY_LEGACY_PITCHES_INLINE", "true").lower() == "true"

# Backward Compatibility: Feature Rollout Date
# Pitches created BEFORE this date will bypass verification checks (legacy data)
# Pitches created AFTER this date will require verification
# Format: YYYY-MM-DD (parsed to UTC midnight)
_ROLLOUT_DATE_STR = os.getenv("EMAIL_VERIFICATION_ROLLOUT_DATE", "2025-10-26")
try:
    VERIFICATION_FEATURE_ROLLOUT_DATE = datetime.strptime(_ROLLOUT_DATE_STR, "%Y-%m-%d").replace(tzinfo=timezone.utc)
except ValueError:
    # Fallback to a safe default if parsing fails
    VERIFICATION_FEATURE_ROLLOUT_DATE = datetime(2025, 10, 26, tzinfo=timezone.utc)
    logger.warning(f"Invalid EMAIL_VERIFICATION_ROLLOUT_DATE format: {_ROLLOUT_DATE_STR}, using default: 2025-10-26")


class EmailVerificationService:
    """
    Centralized email verification service.

    Handles:
    - Real-time verification during discovery (queue for bulk)
    - Bulk verification for batch processing
    - Pre-send checks with caching
    - Result storage and retrieval
    - Rate limiting to prevent API throttling
    - Metrics tracking for cost monitoring
    """

    def __init__(self):
        """Initialize the email verification service"""
        self.kickbox = KickboxClient()
        self.rate_limiter = get_rate_limiter()

        # Metrics tracking
        self.metrics = {
            'inline_verifications': 0,
            'bulk_verifications': 0,
            'cache_hits': 0,
            'cache_misses': 0,
            'api_errors': 0,
            'total_cost_inline': 0.0,  # $0.010 per inline verification
            'total_cost_bulk': 0.0,     # $0.006 per bulk verification
        }

        logger.info("EmailVerificationService initialized with Kickbox and rate limiting")

    async def verify_email(
        self,
        email: str,
        verification_mode: str = 'bulk',
        force_refresh: bool = False
    ) -> Tuple[bool, Dict]:
        """
        Verify a single email address.

        Args:
            email: Email address to verify
            verification_mode: 'inline' for real-time, 'bulk' for batch (default: 'bulk')
            force_refresh: Skip cache and force fresh verification

        Returns:
            Tuple of (is_valid, verification_info)
            - is_valid: True if email is deliverable
            - verification_info: Dict with status, reason, provider, etc.
        """
        # Check if verification is enabled
        if not VERIFICATION_ENABLED:
            return True, {
                "status": "bypassed",
                "reason": "Email verification disabled",
                "source": "bypass"
            }

        email = email.strip().lower()

        # Step 1: Check local blocklist (instant rejection)
        is_blocked, block_reason = await self._check_blocklist(email)
        if is_blocked:
            return False, {
                "status": "blocked",
                "reason": block_reason,
                "source": "local_blocklist"
            }

        # Step 2: Check cached verification (if not forcing refresh)
        if not force_refresh:
            cached_result = await self._get_cached_verification(email)
            if cached_result:
                is_valid = cached_result['is_deliverable']
                cache_age_days = (datetime.now(timezone.utc) - cached_result['verification_checked_at']).days
                logger.info(f"Cache HIT for {email} - age: {cache_age_days} days")

                # Update metrics
                self.metrics['cache_hits'] += 1

                return is_valid, {
                    "status": cached_result['verification_status'],
                    "reason": f"Cached: {cached_result.get('verification_result', '')}",
                    "source": "cache",
                    "checked_at": cached_result['verification_checked_at']
                }
            else:
                logger.info(f"Cache MISS for {email} - performing fresh verification")
                self.metrics['cache_misses'] += 1

        # Step 3: Perform fresh verification via Kickbox
        try:
            if verification_mode == 'bulk':
                # Queue for bulk processing
                logger.info(f"Queueing {email} for bulk verification")
                await self._queue_for_bulk_verification(email)

                # Update metrics
                self.metrics['bulk_verifications'] += 1
                self.metrics['total_cost_bulk'] += 0.006

                return True, {
                    "status": "queued",
                    "reason": "Queued for bulk verification",
                    "source": "bulk_queue"
                }
            else:
                # Real-time verification (inline) with rate limiting
                logger.info(f"Performing real-time verification for {email}")

                # Acquire rate limiter token (wait if necessary)
                wait_time = await self.rate_limiter.acquire(tokens=1)
                if wait_time > 0:
                    logger.info(f"Rate limiter delayed verification by {wait_time:.2f}s")

                # Perform Kickbox API call
                kickbox_result = await self.kickbox.verify_single(email)

                # Map Kickbox result to our schema
                is_valid, verification_data = self._map_kickbox_result(kickbox_result)

                # Store verification result
                await self._store_verification(email, verification_data)

                # Update metrics
                self.metrics['inline_verifications'] += 1
                self.metrics['total_cost_inline'] += 0.010

                logger.info(
                    f"Verified {email}: {verification_data['verification_status']} "
                    f"(sendex: {verification_data.get('provider_metadata', {}).get('sendex_score', 'N/A')})"
                )

                return is_valid, verification_data

        except Exception as e:
            logger.error(f"Verification API error for {email}: {e}")

            # Update metrics
            self.metrics['api_errors'] += 1

            # Determine fail-open/fail-closed behavior
            fail_open = os.getenv("VERIFICATION_FAIL_OPEN", "true").lower() == "true"

            # CRITICAL FIX: Always create FULL verification record, even on API error
            # This prevents emails from being sent without any verification record
            verification_data = {
                "verification_status": "error",  # Mark as error status
                "verification_result": f"API error: {str(e)}",
                "is_deliverable": fail_open,  # Allow if fail-open, block if fail-closed
                "is_disposable": False,
                "is_role_address": False,
                "is_free_email": False,
                "accepts_all": False,
                "provider_metadata": {
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "fail_mode": "open" if fail_open else "closed"
                }
            }

            # Store the full verification record
            try:
                await self._store_verification(email, verification_data)
                logger.info(f"Stored error verification record for {email} (fail-{'open' if fail_open else 'closed'})")
            except Exception as storage_error:
                # If storage fails, log but don't propagate - let the original error handling continue
                logger.error(f"CRITICAL: Failed to store error verification for {email}: {storage_error}")
                # Still increment error counter as fallback
                await self._record_verification_error(email, str(e))

            if fail_open:
                # Allow email on API error (default) but with full record
                return True, {
                    "status": "error",
                    "reason": f"API error: {str(e)} - allowed (fail-open)",
                    "source": "api_error"
                }
            else:
                # Block email on API error (conservative)
                return False, {
                    "status": "error",
                    "reason": f"API error: {str(e)} - blocked (fail-closed)",
                    "source": "api_error"
                }

    async def pre_send_check(self, email: str) -> Tuple[bool, Dict]:
        """
        Fast pre-send verification check - CACHE ONLY.
        Does NOT perform inline verification if cache miss.

        Args:
            email: Email to check

        Returns:
            Tuple of (is_safe_to_send, verification_info)
        """
        # Check if verification is enabled
        if not VERIFICATION_ENABLED:
            return True, {
                "status": "bypassed",
                "reason": "Email verification disabled"
            }

        email = email.strip().lower()

        # Quick blocklist check
        is_blocked, block_reason = await self._check_blocklist(email)
        if is_blocked:
            return False, {
                "status": "blocked",
                "reason": block_reason
            }

        # Check cached verification
        cached = await self._get_cached_verification(email)

        if cached:
            # Cache hit - use stored result
            is_safe = cached['is_deliverable'] is True
            return is_safe, {
                "status": cached['verification_status'],
                "reason": cached.get('verification_result'),
                "source": "cache"
            }

        # No cache - email not yet verified
        logger.warning(f"Pre-send check: {email} not in cache (verification pending)")
        return False, {
            "status": "unknown",
            "reason": "Email verification pending - not yet processed",
            "retry_later": True
        }

    async def is_email_verified(self, email: str) -> Tuple[bool, Dict]:
        """
        Check if email has been verified and is deliverable.
        Used by match creation logic.

        Args:
            email: Email to check

        Returns:
            Tuple of (is_verified, verification_info)
        """
        # Check if verification is enabled
        if not VERIFICATION_ENABLED:
            return True, {
                "status": "bypassed",
                "reason": "Email verification disabled"
            }

        email = email.strip().lower()

        pool = await get_db_pool()
        async with pool.acquire() as conn:
            result = await conn.fetchrow("""
                SELECT
                    verification_status,
                    is_deliverable,
                    verification_checked_at,
                    verification_result,
                    status,
                    do_not_contact
                FROM contact_status
                WHERE email = $1
            """, email)

            if not result:
                # No verification record - not verified
                return False, {
                    "status": "unverified",
                    "reason": "Email has not been verified"
                }

            # Check if blocked
            if result['do_not_contact'] or result['status'] in ('bounced', 'cleaned'):
                return False, {
                    "status": "blocked",
                    "reason": f"Email {result['status']} or in do-not-contact list"
                }

            # Check if deliverable
            if result['is_deliverable'] is True:
                return True, {
                    "status": result['verification_status'],
                    "reason": "Email verified as deliverable",
                    "checked_at": result['verification_checked_at']
                }

            # Not deliverable
            return False, {
                "status": result['verification_status'] or 'unverified',
                "reason": result['verification_result'] or 'Email not deliverable'
            }

    async def get_queue_health(self) -> Dict:
        """
        Check the health of the verification queue for monitoring/alerting.

        Returns:
            Dict with queue health metrics and alert status
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Count queued emails
            queued_result = await conn.fetchrow("""
                SELECT COUNT(*) as count
                FROM contact_status
                WHERE verification_status = 'queued'
            """)
            queued_count = queued_result['count'] if queued_result else 0

            # Count pending emails (older than 24 hours)
            stale_result = await conn.fetchrow("""
                SELECT COUNT(*) as count
                FROM contact_status
                WHERE verification_status = 'queued'
                  AND updated_at < NOW() - INTERVAL '24 hours'
            """)
            stale_count = stale_result['count'] if stale_result else 0

            # Get last bulk job time
            last_bulk_job = await self._get_last_bulk_job_time()

            # Calculate time since last bulk job
            if last_bulk_job:
                minutes_since_bulk = (datetime.now(timezone.utc) - last_bulk_job).total_seconds() / 60
            else:
                minutes_since_bulk = None

        # Determine alert levels
        alerts = []

        if queued_count > 1000:
            alerts.append({
                'level': 'warning',
                'message': f'Large queue backlog: {queued_count} emails pending verification',
                'metric': 'queue_size',
                'threshold': 1000,
                'value': queued_count
            })

        if stale_count > 100:
            alerts.append({
                'level': 'critical',
                'message': f'Stale queue detected: {stale_count} emails pending >24h',
                'metric': 'stale_queue',
                'threshold': 100,
                'value': stale_count
            })

        if minutes_since_bulk and minutes_since_bulk > 180:  # 3 hours
            alerts.append({
                'level': 'warning',
                'message': f'Bulk verification overdue: last ran {minutes_since_bulk:.0f} min ago',
                'metric': 'bulk_job_delay',
                'threshold': 180,
                'value': minutes_since_bulk
            })

        # Calculate health score (0-100)
        health_score = 100
        if queued_count > 1000:
            health_score -= 20
        if stale_count > 100:
            health_score -= 30
        if minutes_since_bulk and minutes_since_bulk > 180:
            health_score -= 20

        return {
            'health_score': max(0, health_score),
            'status': 'healthy' if health_score >= 80 else ('warning' if health_score >= 50 else 'critical'),
            'queue_metrics': {
                'queued_emails': queued_count,
                'stale_emails': stale_count,
                'last_bulk_job_minutes_ago': minutes_since_bulk
            },
            'alerts': alerts,
            'timestamp': datetime.now(timezone.utc).isoformat()
        }

    def get_metrics(self) -> Dict:
        """
        Get verification metrics for monitoring and cost tracking.

        Returns:
            Dict with verification statistics and costs
        """
        rate_limiter_metrics = self.rate_limiter.get_metrics()

        total_verifications = self.metrics['inline_verifications'] + self.metrics['bulk_verifications']
        total_cost = self.metrics['total_cost_inline'] + self.metrics['total_cost_bulk']

        return {
            'verification_counts': {
                'inline': self.metrics['inline_verifications'],
                'bulk': self.metrics['bulk_verifications'],
                'total': total_verifications
            },
            'cache_performance': {
                'hits': self.metrics['cache_hits'],
                'misses': self.metrics['cache_misses'],
                'hit_rate_percentage': (
                    (self.metrics['cache_hits'] / (self.metrics['cache_hits'] + self.metrics['cache_misses']) * 100)
                    if (self.metrics['cache_hits'] + self.metrics['cache_misses']) > 0 else 0
                )
            },
            'costs': {
                'inline_total': round(self.metrics['total_cost_inline'], 2),
                'bulk_total': round(self.metrics['total_cost_bulk'], 2),
                'grand_total': round(total_cost, 2),
                'avg_cost_per_verification': (
                    round(total_cost / total_verifications, 4)
                    if total_verifications > 0 else 0
                )
            },
            'rate_limiting': rate_limiter_metrics,
            'errors': {
                'api_errors': self.metrics['api_errors'],
                'error_rate_percentage': (
                    (self.metrics['api_errors'] / total_verifications * 100)
                    if total_verifications > 0 else 0
                )
            }
        }

    async def verify_bulk(self, emails: List[str]) -> Dict:
        """
        Bulk verify a list of emails using parallel single-verification API calls.

        Note: Kickbox batch API (/verify-batch) returns 404 on some plans.
        This implementation uses parallel single-verification calls instead,
        which works reliably across all Kickbox plan types.

        Args:
            emails: List of email addresses to verify

        Returns:
            Dict with verification results and stats
        """
        logger.info(f"Starting bulk verification for {len(emails)} emails (parallel single-verification)")

        # Filter out already verified emails (within cache TTL)
        emails_to_verify = []
        skipped_cached = 0

        for email in emails:
            cached = await self._get_cached_verification(email.strip().lower())
            if not cached:
                emails_to_verify.append(email.strip().lower())
            else:
                skipped_cached += 1

        logger.info(
            f"Bulk verification: {len(emails_to_verify)} to verify, "
            f"{skipped_cached} skipped (cached)"
        )

        if not emails_to_verify:
            return {
                "status": "completed",
                "total": len(emails),
                "verified": 0,
                "skipped_cached": skipped_cached
            }

        # Verify emails using parallel single-verification API calls
        # Note: Kickbox batch API (/verify-batch) returns 404 on some plans
        # This parallel approach works reliably across all plan types
        results = []
        batch_size = min(BULK_BATCH_SIZE, 20)  # Max 20 concurrent to respect rate limits

        for i in range(0, len(emails_to_verify), batch_size):
            batch = emails_to_verify[i:i + batch_size]

            try:
                # Create verification tasks for this batch
                tasks = [self._verify_single_email(email) for email in batch]
                batch_results = await asyncio.gather(*tasks, return_exceptions=True)

                # Process results
                for email, result in zip(batch, batch_results):
                    if isinstance(result, Exception):
                        logger.error(f"Verification failed for {email}: {result}")
                        continue

                    if result:
                        is_valid, verification_data = result
                        await self._store_verification(email, verification_data)
                        results.append((email, is_valid, verification_data))
                        logger.debug(f"Verified {email}: {verification_data.get('status')}")

                logger.info(f"Processed batch {i//batch_size + 1}: {len(batch)} emails")

                # Delay between batches to respect rate limits (2 seconds)
                if i + batch_size < len(emails_to_verify):
                    await asyncio.sleep(2.0)

            except Exception as e:
                logger.error(f"Batch verification error: {e}")
                continue

        # Calculate stats
        deliverable_count = sum(1 for _, is_valid, _ in results if is_valid)
        undeliverable_count = len(results) - deliverable_count

        logger.info(
            f"Bulk verification completed: {len(results)} verified, "
            f"{deliverable_count} deliverable, {undeliverable_count} undeliverable"
        )

        return {
            "status": "completed",
            "total": len(emails),
            "verified": len(results),
            "skipped_cached": skipped_cached,
            "deliverable": deliverable_count,
            "undeliverable": undeliverable_count,
            "results": results
        }

    async def _verify_single_email(self, email: str) -> tuple:
        """
        Verify a single email using Kickbox single verification endpoint.

        Args:
            email: Email address to verify

        Returns:
            Tuple of (is_valid, verification_data)
        """
        try:
            # Apply rate limiting to avoid 429 errors
            await self.rate_limiter.acquire()
            kickbox_result = await self.kickbox.verify_single(email)
            is_valid, verification_data = self._map_kickbox_result(kickbox_result)
            return (is_valid, verification_data)
        except Exception as e:
            logger.error(f"Single verification error for {email}: {e}")
            raise

    # --- Private Helper Methods ---

    async def _get_last_bulk_job_time(self) -> Optional[datetime]:
        """
        Get the timestamp of the last bulk verification job.

        Returns:
            Datetime of last bulk job, or None if never run
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # We'll store this in contact_status with a special email key
            result = await conn.fetchrow("""
                SELECT verification_checked_at
                FROM contact_status
                WHERE email = '__bulk_job_tracker__'
            """)

            if result and result['verification_checked_at']:
                return result['verification_checked_at']
            return None

    async def _record_bulk_job_start(self):
        """Record that a bulk verification job started."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO contact_status (
                    email,
                    verification_status,
                    verification_checked_at,
                    updated_at
                ) VALUES (
                    '__bulk_job_tracker__',
                    'processing',
                    NOW(),
                    NOW()
                )
                ON CONFLICT (email) DO UPDATE
                SET verification_status = 'processing',
                    verification_checked_at = NOW(),
                    updated_at = NOW()
            """)
            logger.info("Recorded bulk job start timestamp")

    async def _should_wait_for_bulk(self, email_queued_time: Optional[datetime]) -> bool:
        """
        Determine if we should wait for bulk verification instead of inline.

        Args:
            email_queued_time: When the email was queued for bulk verification

        Returns:
            True if we should wait for bulk, False if we should verify inline
        """
        last_bulk_job = await self._get_last_bulk_job_time()

        if not last_bulk_job:
            # No bulk job has ever run - check how old the queue is
            if email_queued_time:
                age_minutes = (datetime.now(timezone.utc) - email_queued_time).total_seconds() / 60
                if age_minutes < 60:
                    # Email queued recently (< 1 hour) - wait for bulk
                    logger.info(
                        f"Email queued {age_minutes:.0f} min ago, no bulk job history - "
                        f"waiting for bulk verification"
                    )
                    return True
            return False  # Old queue or no timestamp - verify inline

        # Check how long ago the last bulk job ran
        minutes_since_bulk = (datetime.now(timezone.utc) - last_bulk_job).total_seconds() / 60

        if minutes_since_bulk < 120:
            # Bulk job ran recently (< 2 hours) - likely processing soon
            logger.info(
                f"Bulk job ran {minutes_since_bulk:.0f} min ago - "
                f"waiting for bulk verification to complete"
            )
            return True
        else:
            # Bulk job hasn't run in a while - verify inline to avoid delays
            logger.info(
                f"Bulk job last ran {minutes_since_bulk:.0f} min ago - "
                f"verifying inline to avoid waiting"
            )
            return False

    async def _check_blocklist(self, email: str) -> Tuple[bool, Optional[str]]:
        """Check if email is in local blocklist."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            result = await conn.fetchrow("""
                SELECT status, do_not_contact, verification_status
                FROM contact_status
                WHERE email = $1
            """, email)

            if not result:
                return False, None

            if result['do_not_contact']:
                return True, "Email in do-not-contact list"

            if result['status'] in ('bounced', 'cleaned'):
                return True, f"Email previously {result['status']}"

            if result['verification_status'] == 'undeliverable':
                return True, "Email marked as undeliverable"

            return False, None

    async def _get_cached_verification(self, email: str) -> Optional[Dict]:
        """Retrieve cached verification if fresh enough."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            result = await conn.fetchrow("""
                SELECT
                    verification_status,
                    verification_result,
                    verification_checked_at,
                    is_deliverable,
                    is_disposable,
                    is_role_address,
                    is_free_email,
                    accepts_all,
                    provider_metadata
                FROM contact_status
                WHERE email = $1
                  AND verification_checked_at IS NOT NULL
            """, email)

            if not result:
                return None

            # Check if cache is fresh
            cache_age = (datetime.now(timezone.utc) - result['verification_checked_at']).days

            if cache_age > VERIFICATION_CACHE_TTL_DAYS:
                logger.debug(f"Cache expired for {email} (age: {cache_age} days)")
                return None

            return dict(result)

    async def _store_verification(self, email: str, verification_data: Dict):
        """Store verification result in contact_status table (OPTIMIZED SCHEMA)."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO contact_status (
                    email,
                    verification_status,
                    verification_result,
                    verification_checked_at,
                    is_deliverable,
                    is_disposable,
                    is_role_address,
                    is_free_email,
                    accepts_all,
                    provider_metadata,
                    verification_attempts,
                    updated_at
                ) VALUES (
                    $1, $2, $3, NOW(), $4, $5, $6, $7, $8, $9, 1, NOW()
                )
                ON CONFLICT (email) DO UPDATE
                SET
                    verification_status = EXCLUDED.verification_status,
                    verification_result = EXCLUDED.verification_result,
                    verification_checked_at = NOW(),
                    is_deliverable = EXCLUDED.is_deliverable,
                    is_disposable = EXCLUDED.is_disposable,
                    is_role_address = EXCLUDED.is_role_address,
                    is_free_email = EXCLUDED.is_free_email,
                    accepts_all = EXCLUDED.accepts_all,
                    provider_metadata = EXCLUDED.provider_metadata,
                    verification_attempts = contact_status.verification_attempts + 1,
                    updated_at = NOW()
            """,
                email,
                verification_data['verification_status'],
                verification_data['verification_result'],
                verification_data['is_deliverable'],
                verification_data.get('is_disposable', False),
                verification_data.get('is_role_address', False),
                verification_data.get('is_free_email', False),
                verification_data.get('accepts_all', False),
                json.dumps(verification_data.get('provider_metadata', {}))
            )

    async def _record_verification_error(self, email: str, error_message: str):
        """Record verification error for tracking."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO contact_status (email, last_verification_error, verification_attempts, updated_at)
                VALUES ($1, $2, 1, NOW())
                ON CONFLICT (email) DO UPDATE
                SET last_verification_error = EXCLUDED.last_verification_error,
                    verification_attempts = contact_status.verification_attempts + 1,
                    updated_at = NOW()
            """, email, error_message)

    async def _queue_for_bulk_verification(self, email: str):
        """Queue email for bulk verification processing."""
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO contact_status (email, verification_status, updated_at)
                VALUES ($1, 'queued', NOW())
                ON CONFLICT (email) DO UPDATE
                SET verification_status = CASE
                    -- Don't overwrite already verified emails (within cache TTL)
                    WHEN contact_status.verification_status IN ('deliverable', 'undeliverable', 'risky')
                         AND contact_status.verification_checked_at > NOW() - INTERVAL '60 days'
                    THEN contact_status.verification_status
                    ELSE 'queued'
                END,
                updated_at = NOW()
            """, email)

    def _map_kickbox_result(self, kickbox_result: Dict) -> Tuple[bool, Dict]:
        """
        Map Kickbox API response to our verification schema.

        Kickbox results:
        - deliverable: Email is safe to send to
        - undeliverable: Email will bounce
        - risky: Might bounce (accept-all, unknown)
        - unknown: Cannot determine

        Our decision: Block 'risky' by default (safe approach)
        """
        result = kickbox_result.get('result', 'unknown')
        reason = kickbox_result.get('reason', '')
        sendex = kickbox_result.get('sendex', 0)  # Kickbox returns 0-1 decimal range
        sendex_percentage = sendex * 100  # Convert to 0-100 percentage for comparison

        # Map result to our status
        status_map = {
            'deliverable': ('deliverable', True),
            'undeliverable': ('undeliverable', False),
            'risky': ('risky', False),           # Block risky by default
            'unknown': ('unknown', False),        # Block unknown by default
            'accept_all': ('risky', False)        # Accept-all is risky
        }

        verification_status, is_deliverable = status_map.get(result, ('unknown', False))

        # Override deliverable if sendex score is too low
        if is_deliverable and sendex_percentage < KICKBOX_SCORE_THRESHOLD:
            logger.warning(f"Overriding deliverable status due to low sendex score: {sendex_percentage}% (threshold: {KICKBOX_SCORE_THRESHOLD}%)")
            is_deliverable = False
            verification_status = 'risky'

        return is_deliverable, {
            'verification_status': verification_status,
            'verification_result': result,
            'is_deliverable': is_deliverable,
            'is_disposable': kickbox_result.get('disposable', False),
            'is_role_address': kickbox_result.get('role', False),
            'is_free_email': kickbox_result.get('free', False),
            'accepts_all': kickbox_result.get('accept_all', False),
            'provider_metadata': {
                'kickbox_full_response': kickbox_result,
                'sendex_score': sendex_percentage,  # Store as percentage
                'reason': reason
            }
        }


# Convenience function for quick email verification
async def verify_email_quick(email: str) -> bool:
    """
    Quick convenience function to check if email is verified and deliverable.

    Args:
        email: Email address to check

    Returns:
        True if email is verified and deliverable, False otherwise
    """
    service = EmailVerificationService()
    is_verified, _ = await service.is_email_verified(email)
    return is_verified
