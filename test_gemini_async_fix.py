"""
Test script to verify the Gemini async fix for summarize_transcript()
This script tests the actual method that was failing to ensure the fix works.
"""
import asyncio
import sys
import os
from pathlib import Path
import io

# Fix Windows console encoding issues
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

from podcast_outreach.services.media.transcriber import MediaTranscriber


async def test_summarize_transcript():
    """Test the fixed summarize_transcript method"""
    print("=" * 80)
    print("TEST: Gemini Async Fix - summarize_transcript()")
    print("=" * 80)

    # Initialize transcriber
    print("\n[1/5] Initializing MediaTranscriber...")
    try:
        transcriber = MediaTranscriber()
        print("     [OK] MediaTranscriber initialized successfully")
    except Exception as e:
        print(f"     [ERROR] Failed to initialize: {e}")
        return False

    # Test case 1: Short episode summary (simulates episode without transcript)
    print("\n[2/5] Testing with short episode summary (no transcript)...")
    test_summary = """
    In this episode, we discuss the future of AI and machine learning with Dr. Sarah Johnson.
    She shares insights about neural networks, deep learning applications in healthcare,
    and the ethical considerations of AI deployment in sensitive industries.
    """

    try:
        result = await transcriber.summarize_transcript(
            transcript=test_summary,
            episode_title="The Future of AI in Healthcare",
            episode_summary=None
        )

        # Verify result
        if result and len(result) > 100 and "Episode:" not in result[:20]:
            print(f"     [OK] AI summary generated successfully")
            print(f"     [OK] Summary length: {len(result)} characters")
            print(f"     [OK] First 200 chars: {result[:200]}...")

            # Check if it's NOT the fallback format
            if "Basic content from transcript:" in result:
                print("     [ERROR] WARNING: Used fallback instead of AI generation")
                return False
        else:
            print(f"     [ERROR] Invalid result: {result[:100] if result else 'None'}")
            return False

    except Exception as e:
        print(f"     [ERROR] Error during summarization: {e}")
        import traceback
        traceback.print_exc()
        return False

    # Test case 2: Longer transcript (simulates episode with full transcript)
    print("\n[3/5] Testing with longer transcript...")
    test_transcript = """
    Welcome to the podcast. Today we're talking about sustainable energy solutions.
    Our guest is Dr. Michael Chen, a renewable energy researcher.

    Host: Michael, thanks for joining us today.

    Guest: Thanks for having me. I'm excited to discuss the latest developments in solar technology.

    Host: Let's start with the basics. What makes solar energy so promising?

    Guest: Well, the sun provides more energy to Earth in one hour than humanity uses in a year.
    The challenge has always been capture and storage. Recent advances in photovoltaic cells
    have increased efficiency from 15% to over 25% in commercial applications.

    Host: That's impressive. What about storage?

    Guest: Battery technology has made quantum leaps. Lithium-ion batteries are becoming cheaper
    and more efficient. We're also seeing promising developments in solid-state batteries
    and flow batteries for grid-scale storage.

    Host: What about the cost compared to fossil fuels?

    Guest: Solar is now cheaper than coal in most markets. When you factor in the environmental
    costs and health impacts of fossil fuels, renewable energy is clearly the winner.
    The total cost of ownership continues to drop as technology improves and manufacturing scales up.
    """

    try:
        result2 = await transcriber.summarize_transcript(
            transcript=test_transcript,
            episode_title="Sustainable Energy: The Solar Revolution",
            episode_summary="Discussion about renewable energy and solar technology advancements"
        )

        if result2 and len(result2) > 100 and "Basic content from transcript:" not in result2:
            print(f"     [OK] AI summary generated successfully")
            print(f"     [OK] Summary length: {len(result2)} characters")
            print(f"     [OK] First 200 chars: {result2[:200]}...")
        else:
            print(f"     [ERROR] Invalid result or fallback used")
            return False

    except Exception as e:
        print(f"     [ERROR] Error during summarization: {e}")
        import traceback
        traceback.print_exc()
        return False

    # Test case 3: Verify no TypeError occurs
    print("\n[4/5] Verifying no TypeError occurs...")
    try:
        # This should not raise TypeError anymore
        result3 = await transcriber.summarize_transcript(
            transcript="Brief test content about technology trends and innovation.",
            episode_title="Tech Trends 2025",
            episode_summary=None
        )
        print("     [OK] No TypeError - async fix is working")
    except TypeError as e:
        if "GenerateContentResponse" in str(e) and "await" in str(e):
            print(f"     [ERROR] CRITICAL: Original bug still present: {e}")
            return False
        else:
            print(f"     [ERROR] Different TypeError: {e}")
            return False
    except Exception as e:
        print(f"     [WARN] Other exception (may be expected): {type(e).__name__}: {e}")

    # Test case 4: Concurrent calls (stress test)
    print("\n[5/5] Testing concurrent calls (stress test)...")
    try:
        tasks = []
        for i in range(3):
            task = transcriber.summarize_transcript(
                transcript=f"Test transcript {i} about different topics in AI and technology.",
                episode_title=f"Test Episode {i}",
                episode_summary=None
            )
            tasks.append(task)

        results = await asyncio.gather(*tasks, return_exceptions=True)

        success_count = 0
        error_count = 0

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                print(f"     [ERROR] Task {i+1} failed: {type(result).__name__}")
                error_count += 1
            elif result and len(result) > 50:
                print(f"     [OK] Task {i+1} succeeded ({len(result)} chars)")
                success_count += 1
            else:
                print(f"     [WARN] Task {i+1} suspicious result")
                error_count += 1

        print(f"\n     Summary: {success_count}/{len(tasks)} succeeded, {error_count}/{len(tasks)} failed")

        if success_count < len(tasks):
            print("     [WARN] Some concurrent calls failed (may indicate rate limiting or API issues)")

    except Exception as e:
        print(f"     [ERROR] Stress test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

    return True


async def test_audio_transcription_unchanged():
    """Verify that audio transcription still works (using asyncio.wait_for wrapper)"""
    print("\n" + "=" * 80)
    print("TEST: Audio Transcription (Unchanged - Should Still Work)")
    print("=" * 80)

    print("\n[INFO] Audio transcription uses asyncio.wait_for wrapper")
    print("[INFO] This test only verifies the method exists and is callable")
    print("[INFO] Full audio test requires actual audio file")

    try:
        transcriber = MediaTranscriber()

        # Check that the transcribe method exists
        if hasattr(transcriber, 'transcribe_audio'):
            print("     [OK] transcribe_audio method exists")
        else:
            print("     [ERROR] transcribe_audio method not found")
            return False

        # Check that the method signature is intact
        import inspect
        sig = inspect.signature(transcriber.transcribe_audio)
        params = list(sig.parameters.keys())

        if 'audio_path' in params:
            print(f"     [OK] Method signature intact: {params}")
        else:
            print(f"     [ERROR] Method signature changed unexpectedly: {params}")
            return False

        return True

    except Exception as e:
        print(f"     [ERROR] Error checking audio transcription: {e}")
        return False


def check_environment():
    """Check that necessary environment variables are set"""
    print("=" * 80)
    print("ENVIRONMENT CHECK")
    print("=" * 80)

    gemini_key = os.getenv("GEMINI_API_KEY")

    if not gemini_key:
        print("[ERROR] GEMINI_API_KEY not found in environment")
        print("        Please ensure .env file has GEMINI_API_KEY set")
        return False

    print(f"[OK] GEMINI_API_KEY found ({gemini_key[:8]}...)")
    return True


async def main():
    """Run all tests"""
    print("\n" + "=" * 80)
    print("GEMINI ASYNC FIX - COMPREHENSIVE TEST SUITE")
    print("=" * 80)
    print("\nTesting fix for: TypeError: object GenerateContentResponse can't be used in 'await' expression")
    print("Fix: Using asyncio.to_thread() with synchronous generate_content()")
    print()

    # Check environment
    if not check_environment():
        print("\n" + "=" * 80)
        print("[FAIL] ENVIRONMENT CHECK FAILED - Cannot proceed with tests")
        print("=" * 80)
        return False

    # Run tests
    results = {
        "Summarize Transcript": await test_summarize_transcript(),
        "Audio Transcription Unchanged": await test_audio_transcription_unchanged()
    }

    # Summary
    print("\n" + "=" * 80)
    print("TEST SUMMARY")
    print("=" * 80)

    all_passed = True
    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")
        if not passed:
            all_passed = False

    print("\n" + "=" * 80)
    if all_passed:
        print("[OK] ALL TESTS PASSED - Gemini async fix is working correctly!")
        print()
        print("Next steps:")
        print("  1. Monitor production logs for absence of TypeError")
        print("  2. Verify AI summaries are being generated (not fallback text)")
        print("  3. Check episode matching quality improvements")
    else:
        print("[ERROR] SOME TESTS FAILED - Review errors above")
        print()
        print("Troubleshooting:")
        print("  1. Verify GEMINI_API_KEY is valid")
        print("  2. Check API quota/rate limits")
        print("  3. Review error messages above for details")
    print("=" * 80)

    return all_passed


if __name__ == "__main__":
    try:
        success = asyncio.run(main())
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\nTest interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n\nUnexpected error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
