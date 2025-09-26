"""
Score the generated pitches from text files

This script loads the previously generated pitches and scores them using the AI scorer.

Author: Claude
Date: 2025-09-25
"""

import os
import asyncio
import time
from datetime import datetime
from ai_pitch_scorer import AIPitchScorer

def load_pitch_from_file(filepath):
    """Load a pitch from a text file."""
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

async def score_saved_pitches():
    """Score the most recent generated pitches."""

    # Find the most recent pitch files
    export_dir = "airtable_exports"
    pitch_files = []

    # Get the latest files for each template from today
    templates = ['ai_pitch_authority_v2', 'ai_pitch_quick_v2', 'ai_pitch_smart_v2']

    for template in templates:
        # Find all files for this template from today
        template_files = [f for f in os.listdir(export_dir)
                         if f.startswith(f"generated_pitch_{template}_20250925")]
        if template_files:
            # Get the most recent one
            latest = sorted(template_files)[-1]
            pitch_files.append(os.path.join(export_dir, latest))

    if not pitch_files:
        print("No pitch files found from today")
        return

    # Initialize the AI scorer
    scorer = AIPitchScorer()

    print("=" * 80)
    print("SCORING GENERATED PITCHES")
    print("=" * 80)
    print(f"Found {len(pitch_files)} pitch files to score\n")

    results = []

    for filepath in pitch_files:
        filename = os.path.basename(filepath)
        # Extract template name from filename
        template_name = filename.replace("generated_pitch_", "").split("_2025")[0]

        print(f"\nProcessing: {template_name}")
        print("-" * 60)

        # Load the pitch
        pitch_text = load_pitch_from_file(filepath)

        if not pitch_text:
            print(f"  ERROR: Could not extract pitch from {filename}")
            continue

        print(f"  Pitch loaded ({len(pitch_text.split())} words)")

        # Score the pitch with retry logic for rate limiting
        print(f"  Scoring with AI...")
        max_retries = 3
        retry_delay = 10  # Start with 10 second delay

        for attempt in range(max_retries):
            try:
                score = scorer.score_pitch(pitch_text, template_name)
                break  # Success - exit retry loop
            except Exception as e:
                if "529" in str(e) or "overloaded" in str(e).lower():
                    if attempt < max_retries - 1:
                        print(f"    API overloaded, waiting {retry_delay} seconds before retry {attempt + 2}/{max_retries}...")
                        time.sleep(retry_delay)
                        retry_delay *= 2  # Exponential backoff
                        continue
                    else:
                        print(f"  ERROR: API still overloaded after {max_retries} retries")
                        continue
                else:
                    print(f"  ERROR scoring: {e}")
                    break
        else:
            # All retries failed
            continue

        # Display results (only if scoring succeeded)
        print(f"\n  SCORE: {score.total_score}/100")
        print(f"  Status: {'EXCELLENT' if score.is_excellent else 'PASSES' if score.passes_threshold else 'NEEDS IMPROVEMENT'}")

        print(f"\n  Dimension Scores:")
        for dim, val in score.dimension_scores.items():
            # Use text indicators instead of stars to avoid encoding issues
            rating = "Excellent" if val >= 90 else "Good" if val >= 70 else "Fair" if val >= 50 else "Poor"
            print(f"    {dim}: {val:.1f}/100 [{rating}]")

        if score.strengths:
            print(f"\n  Top Strengths:")
            for s in score.strengths[:3]:
                print(f"    + {s}")

        if score.weaknesses:
            print(f"\n  Top Weaknesses:")
            for w in score.weaknesses[:3]:
                print(f"    - {w}")

        results.append({
            'template': template_name,
            'score': score.total_score,
            'passes': score.passes_threshold,
            'excellent': score.is_excellent,
            'dimensions': score.dimension_scores,
            'strengths': score.strengths,
            'weaknesses': score.weaknesses
        })

    # Summary
    if results:
        print("\n" + "=" * 80)
        print("SUMMARY")
        print("=" * 80)

        # Sort by score
        results.sort(key=lambda x: x['score'], reverse=True)

        print("\nRanking:")
        for i, r in enumerate(results, 1):
            status = "[EXCELLENT]" if r['excellent'] else "[GOOD]" if r['passes'] else "[NEEDS WORK]"
            print(f"{i}. {r['template']}: {r['score']:.1f}/100 {status}")

        avg_score = sum(r['score'] for r in results) / len(results)
        print(f"\nAverage Score: {avg_score:.1f}/100")
        print(f"Passing: {sum(1 for r in results if r['passes'])}/{len(results)}")
        print(f"Excellent: {sum(1 for r in results if r['excellent'])}/{len(results)}")

        # Save detailed report
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_file = f"airtable_exports/pitch_scores_report_{timestamp}.txt"

        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("PITCH SCORING REPORT\n")
            f.write("=" * 80 + "\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

            for r in results:
                f.write(f"\nTemplate: {r['template']}\n")
                f.write(f"Score: {r['score']:.1f}/100\n")
                f.write("-" * 40 + "\n")

                f.write("Dimension Scores:\n")
                for dim, val in r['dimensions'].items():
                    f.write(f"  {dim}: {val:.1f}/100\n")

                if r['strengths']:
                    f.write("\nStrengths:\n")
                    for s in r['strengths']:
                        f.write(f"  + {s}\n")

                if r['weaknesses']:
                    f.write("\nWeaknesses:\n")
                    for w in r['weaknesses']:
                        f.write(f"  - {w}\n")

                f.write("\n" + "=" * 80 + "\n")

        print(f"\nDetailed report saved to: {report_file}")

if __name__ == "__main__":
    asyncio.run(score_saved_pitches())