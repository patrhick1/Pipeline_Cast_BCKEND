# Google Generative AI Async Error Fix

## Issue Summary

**Error:** `TypeError: object GenerateContentResponse can't be used in 'await' expression`

**Location:** `podcast_outreach/services/media/transcriber.py:693` in `summarize_transcript()` method

**Date Fixed:** 2025-10-23

## Problem Description

### Symptoms
- Error logs showing: `TypeError: object GenerateContentResponse can't be used in 'await' expression`
- Stack trace pointing to Google's `async_client.py` at line: `response = await rpc(...)`
- System continues functioning but falls back to basic summaries instead of AI-generated summaries
- Logs show `[OK] Generated AI summary` but error occurs during processing

### Root Cause

The `google-generativeai==0.8.5` library has a known bug in its asynchronous gRPC pathway:

1. **Bug Location:** Internal to Google's `generativelanguage_v1beta/services/generative_service/async_client.py`
2. **What Happens:** The RPC call returns a `GenerateContentResponse` object directly instead of returning an awaitable coroutine
3. **Impact:** `generate_content_async()` method fails with TypeError when awaited
4. **Upstream Issue:** Tracked in [googleapis/gapic-generator-python#1962](https://github.com/googleapis/gapic-generator-python/issues/1962)
5. **GitHub Issue:** [google-gemini/deprecated-generative-ai-python#732](https://github.com/google-gemini/deprecated-generative-ai-python/issues/732)

### Why System Didn't Break

The error was caught by exception handling at line 698:
```python
except Exception as e:
    logger.error(f"Error generating comprehensive episode summary: {e}", exc_info=True)
    # Fallback to basic summary if AI fails
    return f"Episode: {episode_title}\n\nBasic content from transcript: {transcript[:800]}..."
```

This fallback mechanism prevented system failure but resulted in **degraded AI summary quality**.

### Why Audio Transcription Worked

Audio transcription (line 447) uses the same `generate_content_async()` call but wrapped in `asyncio.wait_for()`:
```python
response = await asyncio.wait_for(
    self._model.generate_content_async([audio_input, prompt], ...),
    timeout=600
)
```

This wrapper may coincidentally avoid the bug, though the exact mechanism is unclear.

## Solution Implemented

### Fix Applied

Replaced the problematic async call with the synchronous method wrapped in `asyncio.to_thread()`:

**Before (line 693-696):**
```python
response = await self._model.generate_content_async(
    [prompt],
    generation_config={"temperature": 0.3, "max_output_tokens": 4096}
)
```

**After (line 695-699):**
```python
# Use asyncio.to_thread to avoid the known bug in generate_content_async
# See: https://github.com/google-gemini/deprecated-generative-ai-python/issues/732
response = await asyncio.to_thread(
    self._model.generate_content,
    [prompt],
    generation_config={"temperature": 0.3, "max_output_tokens": 4096}
)
```

### How It Works

1. **`asyncio.to_thread()`** runs the synchronous `generate_content()` method in a separate thread
2. Returns an awaitable that resolves when the thread completes
3. Maintains async behavior for the event loop (doesn't block)
4. Bypasses the buggy async gRPC pathway entirely
5. Uses the stable synchronous API which is confirmed working

### Why This Approach

**Pros:**
- ✅ Minimal code change (3 lines modified)
- ✅ Proven workaround from GitHub issues
- ✅ Maintains async/await pattern
- ✅ Doesn't block the event loop
- ✅ Uses stable synchronous API
- ✅ Quick to implement and test

**Cons:**
- ⚠️ Still uses deprecated `google-generativeai` library
- ⚠️ Creates a thread per call (minimal overhead with semaphore limiting concurrent calls)

## Alternative Solutions Considered

### Option 1: Wrap with asyncio.wait_for (Not Recommended)
Similar to audio transcription approach, but unclear why it works and may fail unpredictably.

### Option 2: Migrate to New google-genai SDK (Future Work)
The `google-generativeai` library is deprecated. The new `google-genai` SDK is recommended:

```python
# Old (deprecated):
import google.generativeai as genai
model = genai.GenerativeModel('gemini-2.0-flash')
response = await model.generate_content_async(prompt)

# New (recommended):
from google import genai
client = genai.Client()
response = await client.aio.models.generate_content(
    model='gemini-2.0-flash',
    contents=prompt
)
```

**Migration Considerations:**
- Large refactoring effort across entire codebase
- Requires updating all `GenerativeModel` usage
- New SDK has different API patterns
- Performance issues reported with new SDK's async implementation
- Extensive testing required

**Recommendation:** Plan migration for future sprint but use current fix for immediate stability.

## Testing & Validation

### How to Verify Fix

1. **Monitor Logs:** Error should no longer appear in logs
   ```bash
   # Look for absence of:
   # "TypeError: object GenerateContentResponse can't be used in 'await' expression"
   ```

2. **Check AI Summary Quality:** Summaries should be AI-generated, not fallback text
   ```sql
   SELECT episode_id, ai_episode_summary
   FROM episodes
   WHERE ai_episode_summary IS NOT NULL
   AND ai_episode_summary NOT LIKE 'Episode:%Basic content from transcript:%'
   ORDER BY created_at DESC
   LIMIT 10;
   ```

3. **Verify Episode Matching:** Improved summaries should lead to better match quality

### Expected Behavior After Fix

- ✅ No TypeError in logs
- ✅ AI summaries generated successfully
- ✅ Summaries are 400-600 words of structured content
- ✅ Episode matching improves with better semantic embeddings

## Impact Assessment

### Before Fix
- **AI Summary Success Rate:** Estimated ~0% (always falling back)
- **Summary Quality:** Basic first 800 characters of transcript
- **Episode Matching:** Degraded due to poor semantic representation
- **System Stability:** Functional but suboptimal

### After Fix
- **AI Summary Success Rate:** Expected ~100% (unless API issues)
- **Summary Quality:** Full AI-generated semantic summaries
- **Episode Matching:** Improved semantic matching accuracy
- **System Stability:** Stable with enhanced functionality

## Related Files

- `podcast_outreach/services/media/transcriber.py` - Primary fix location
- `podcast_outreach/database/queries/episodes.py` - AI summary storage
- `podcast_outreach/services/matches/episode_matcher.py` - Uses AI summaries for matching

## Future Work

### Short-term (Next Sprint)
- ✅ Monitor fix effectiveness in production
- ⬜ Add metrics for AI summary generation success rate
- ⬜ Consider applying same fix to audio transcription (proactively)

### Long-term (Future Quarter)
- ⬜ Migrate to new `google-genai` SDK
- ⬜ Evaluate performance of new SDK
- ⬜ Update all Gemini API calls consistently
- ⬜ Remove deprecated library dependency

## References

- [GitHub Issue #732](https://github.com/google-gemini/deprecated-generative-ai-python/issues/732) - Original bug report
- [googleapis/gapic-generator-python#1962](https://github.com/googleapis/gapic-generator-python/issues/1962) - Upstream fix tracking
- [Google AI Migration Guide](https://ai.google.dev/gemini-api/docs/migrate) - Migration to new SDK
- [asyncio.to_thread() Documentation](https://docs.python.org/3/library/asyncio-task.html#asyncio.to_thread) - Python async threading

---

**Fix Status:** ✅ Implemented and Ready for Testing
**Priority:** High (Affects data quality)
**Risk Level:** Low (Minimal code change, proven workaround)
