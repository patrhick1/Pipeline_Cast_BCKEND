# podcast_outreach/services/pitches/config.py

"""
Configuration constants for pitch generation services.
Includes rate limiting settings for parallel API calls to Anthropic.
"""

# ============================================================================
# Anthropic Rate Limits (From Account Console)
# ============================================================================
# These values should match your account tier limits
# Check: https://console.anthropic.com/settings/limits

ANTHROPIC_MESSAGES_RPM = 500  # Messages API requests per minute
ANTHROPIC_ITPM = 200_000  # Input tokens per minute
ANTHROPIC_OTPM = 200_000  # Output tokens per minute

# ============================================================================
# Average Token Usage Per Pitch
# ============================================================================
# Based on typical pitch generation patterns:
# - Input: Campaign bio + episode summary + template + system prompt
# - Output: Pitch body (~400-600 words) + subject line (~5-10 words)

AVG_INPUT_TOKENS = 4200  # Typical input size for pitch generation (measured from logs)
AVG_OUTPUT_TOKENS = 580  # Typical output size (body + subject)

# ============================================================================
# Calculated Safe Throughput Rates
# ============================================================================
# Based on the formula from parrallel_pitching.md:
# safe_rps = min(Messages_RPM/60, ITPM/(avg_input*60), OTPM/(avg_output*60))

# Token-based limits:
# - Input limit: 200,000 / (4,200 * 60) = 0.79 rps (using 0.78 for safety margin)
# - Output limit: 200,000 / (580 * 60) = 5.75 rps
# - Messages limit: 500 / 60 = 8.33 rps
# Bottleneck: Input tokens at 0.78 rps

TARGET_RPS = 0.78  # Requests per second (safe launch rate)
LAUNCH_INTERVAL = 1.28  # Seconds between launching new requests (1/0.78)

# ============================================================================
# Concurrency Settings
# ============================================================================
# Number of requests that can be "in-flight" (started but not completed)
# We can have many requests running concurrently, as long as we throttle
# the START rate to stay within TARGET_RPS

PARALLEL_CONCURRENCY = 2  # Max in-flight requests (conservative for account tier + prompt caching)

# ============================================================================
# Retry Logic Settings
# ============================================================================
# For handling rate limit errors and transient API failures

MAX_RETRIES = 3  # Maximum retry attempts per API call
BASE_BACKOFF = 2  # Initial backoff delay in seconds
MAX_BACKOFF = 60  # Maximum backoff delay in seconds (cap for exponential growth)

# If API returns Retry-After header, we respect that
# Otherwise use exponential backoff: BASE_BACKOFF * (2 ** attempt)

# ============================================================================
# Batch Size Thresholds
# ============================================================================
# Determines when to use parallel vs sequential generation

PARALLEL_BATCH_THRESHOLD = 5  # Use parallel generation for batches >= this size
LARGE_BATCH_THRESHOLD = 100  # Consider using Batch API for batches >= this size

# ============================================================================
# Model Configuration
# ============================================================================
# Default models for pitch generation

DEFAULT_PITCH_MODEL = "claude-sonnet-4-5"  # For pitch body generation
DEFAULT_SUBJECT_MODEL = "claude-sonnet-4-5"  # For subject line generation

# Model temperature settings
PITCH_TEMPERATURE = 0.4  # Balanced creativity/consistency for pitch body
SUBJECT_TEMPERATURE = 0.3  # Lower temperature for subject lines (more focused)

# Max tokens per generation
MAX_TOKENS_PITCH_BODY = 1500  # Max tokens for pitch body
MAX_TOKENS_SUBJECT = 100  # Max tokens for subject line

# ============================================================================
# Feature Flags
# ============================================================================
# Toggle features on/off for gradual rollout

ENABLE_PARALLEL_GENERATION = True  # Master switch for parallel generation
ENABLE_RETRY_LOGIC = True  # Enable automatic retry on rate limit errors
ENABLE_BATCH_API = False  # Use Anthropic Batch API for large jobs (future)

# ============================================================================
# Logging Configuration
# ============================================================================

LOG_RATE_LIMIT_HITS = True  # Log when rate limits are hit
LOG_RETRY_ATTEMPTS = True  # Log retry attempts
LOG_BATCH_PROGRESS = True  # Log progress during batch generation
LOG_TOKEN_USAGE = True  # Log token usage per batch
