"""
Score the admin pitch that was generated

Author: Claude
Date: 2025-09-25
"""

import asyncio
import time
from ai_pitch_scorer import AIPitchScorer

def load_pitch_from_file(filepath):
    """Load a pitch from the text file."""
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    # Extract the pitch text from between the delimiters
    start_marker = "GENERATED PITCH:\n" + "-" * 80 + "\n"
    end_marker = "\n" + "=" * 80

    if start_marker in content:
        start_idx = content.index(start_marker) + len(start_marker)
        if end_marker in content[start_idx:]:
            end_idx = content.index(end_marker, start_idx)
            pitch_text = content[start_idx:end_idx].strip()
            return pitch_text

    return None

async def score_admin_pitch():
    """Score the admin pitch with retry logic."""

    filepath = "airtable_exports/generated_admin_pitch_20250925_093836.txt"

    print("=" * 80)
    print("SCORING ADMIN PITCH")
    print("=" * 80)

    # Load the pitch
    pitch_text = load_pitch_from_file(filepath)

    if not pitch_text:
        print("ERROR: Could not extract pitch from file")
        return

    print(f"Pitch loaded ({len(pitch_text.split())} words)")
    print("-" * 80)

    # Initialize the AI scorer
    scorer = AIPitchScorer()

    # Score with retry logic
    max_retries = 5
    retry_delay = 15  # Start with 15 second delay

    for attempt in range(max_retries):
        try:
            print(f"\nAttempt {attempt + 1}/{max_retries}: Scoring pitch...")
            score = scorer.score_pitch(pitch_text, "admin_pitch_authority_v2")

            # Success! Display results
            print(f"\n[SUCCESS] SCORE: {score.total_score}/100")
            print(f"Status: {'EXCELLENT' if score.is_excellent else 'PASSES' if score.passes_threshold else 'NEEDS IMPROVEMENT'}")

            print(f"\nDimension Scores:")
            for dim, val in score.dimension_scores.items():
                rating = "Excellent" if val >= 90 else "Good" if val >= 70 else "Fair" if val >= 50 else "Poor"
                print(f"  {dim}: {val:.1f}/100 [{rating}]")

            if score.strengths:
                print(f"\nTop Strengths:")
                for s in score.strengths[:3]:
                    print(f"  + {s}")

            if score.weaknesses:
                print(f"\nTop Weaknesses:")
                for w in score.weaknesses[:3]:
                    print(f"  - {w}")

            if score.recommendations:
                print(f"\nRecommendations:")
                for r in score.recommendations[:3]:
                    print(f"  → {r}")

            # Save detailed report
            report_file = "airtable_exports/admin_pitch_score_report.txt"
            with open(report_file, 'w', encoding='utf-8') as f:
                f.write(scorer.generate_report(score))

            print(f"\n[SUCCESS] Detailed report saved to: {report_file}")
            break

        except Exception as e:
            if "529" in str(e) or "overloaded" in str(e).lower():
                if attempt < max_retries - 1:
                    print(f"  API overloaded, waiting {retry_delay} seconds before retry...")
                    time.sleep(retry_delay)
                    retry_delay = min(retry_delay * 1.5, 60)  # Increase delay, max 60 seconds
                    continue
                else:
                    print(f"ERROR: API still overloaded after {max_retries} retries")
            else:
                print(f"ERROR: {e}")
                break
    else:
        print("\nFailed to score after all retries")

if __name__ == "__main__":
    asyncio.run(score_admin_pitch())