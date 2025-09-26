"""
Score the generated follow-up pitches

Author: Claude
Date: 2025-09-25
"""

import os
import glob
import time
from ai_pitch_scorer import AIPitchScorer

def extract_pitch_body(content):
    """Extract just the pitch body from the file content."""
    if "BODY:\n" in content and "\n================" in content:
        start = content.index("BODY:\n") + 6
        end = content.index("\n================", start)
        return content[start:end].strip()
    return None

def main():
    print("=" * 80)
    print("SCORING FOLLOW-UP PITCHES")
    print("=" * 80)

    # Find all follow-up files
    followup_files = glob.glob("airtable_exports/followup_follow_up_*.txt")

    if not followup_files:
        print("No follow-up files found!")
        return

    print(f"Found {len(followup_files)} follow-up pitches to score\n")

    scorer = AIPitchScorer()
    results = []

    for filepath in sorted(followup_files):
        filename = os.path.basename(filepath)
        # Extract template name
        template_name = filename.replace("followup_", "").split("_202")[0]

        print(f"\nScoring: {template_name}")
        print("-" * 60)

        # Load pitch
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                content = f.read()

            pitch_body = extract_pitch_body(content)
            if not pitch_body:
                print("ERROR: Could not extract pitch body")
                continue

            print(f"Pitch loaded ({len(pitch_body.split())} words)")

            # Score with retries for API limits
            max_retries = 3
            retry_delay = 10

            for attempt in range(max_retries):
                try:
                    score = scorer.score_pitch(pitch_body, template_name)

                    print(f"\nSCORE: {score.total_score}/100")
                    print(f"Status: {'EXCELLENT' if score.is_excellent else 'PASSES' if score.passes_threshold else 'NEEDS IMPROVEMENT'}")

                    print("\nDimension Scores:")
                    for dim, val in score.dimension_scores.items():
                        rating = "Excellent" if val >= 90 else "Good" if val >= 70 else "Fair" if val >= 50 else "Poor"
                        print(f"  {dim}: {val:.1f}/100 [{rating}]")

                    if score.strengths:
                        print("\nTop Strengths:")
                        for s in score.strengths[:2]:
                            print(f"  + {s}")

                    results.append({
                        'template': template_name,
                        'score': score.total_score,
                        'passes': score.passes_threshold,
                        'excellent': score.is_excellent
                    })
                    break

                except Exception as e:
                    if "529" in str(e) or "overloaded" in str(e).lower():
                        if attempt < max_retries - 1:
                            print(f"API overloaded, waiting {retry_delay} seconds...")
                            time.sleep(retry_delay)
                            retry_delay *= 2
                            continue
                    print(f"ERROR scoring: {e}")
                    results.append({
                        'template': template_name,
                        'score': 0,
                        'passes': False,
                        'excellent': False
                    })
                    break

        except Exception as e:
            print(f"ERROR reading file: {e}")
            continue

    # Summary
    print("\n" + "=" * 80)
    print("FOLLOW-UP SCORING SUMMARY")
    print("=" * 80)
    print("\nTemplate Performance:")

    for r in sorted(results, key=lambda x: x['score'] if isinstance(x['score'], (int, float)) else 0, reverse=True):
        status = "[EXCELLENT]" if r['excellent'] else "[PASSES]" if r['passes'] else "[NEEDS WORK]"
        print(f"  {r['template']}: {r['score']}/100 {status}")

    if results:
        avg_score = sum(r['score'] for r in results if isinstance(r['score'], (int, float))) / len(results)
        passing = sum(1 for r in results if r['passes'])
        excellent = sum(1 for r in results if r['excellent'])

        print(f"\nOverall Stats:")
        print(f"  Average Score: {avg_score:.1f}/100")
        print(f"  Passing: {passing}/{len(results)}")
        print(f"  Excellent: {excellent}/{len(results)}")

if __name__ == "__main__":
    main()