"""
Compare System-Generated Pitches Against Successful Pitches

This script:
1. Fetches pitch templates from the database
2. Generates sample pitches using the system's generator
3. Scores them against the rubric from successful pitches
4. Creates a comparison report

Author: Claude
Date: 2025-09-24
"""

import os
import sys
import asyncio
import json
import asyncpg
from datetime import datetime
from typing import Dict, Any, List
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from pitch_scorer import PitchScorer

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def get_db_connection():
    """Create a database connection using credentials from .env"""
    # Get database credentials from environment
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')
    PGPORT = os.getenv('PGPORT', '5432')

    # Build connection string
    connection_string = f"postgresql://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{PGDATABASE}?sslmode=require"

    # Create connection
    conn = await asyncpg.connect(connection_string)
    return conn


async def fetch_pitch_templates():
    """Fetch all pitch templates from the database."""
    logger.info("Fetching pitch templates from database...")

    conn = await get_db_connection()
    try:
        # Get email templates for free users
        query = """
            SELECT
                template_id,
                template_type,
                prompt_body,
                tone
            FROM pitch_templates
            WHERE template_type = 'email_template'
            ORDER BY template_id
        """

        templates = await conn.fetch(query)

        # Also get AI prompt templates for premium users
        ai_query = """
            SELECT
                template_id,
                template_type,
                prompt_body,
                tone
            FROM pitch_templates
            WHERE template_type = 'pitch_generation'
            ORDER BY template_id
            LIMIT 5
        """

        ai_templates = await conn.fetch(ai_query)

        logger.info(f"Found {len(templates)} email templates and {len(ai_templates)} AI templates")
        return templates, ai_templates
    finally:
        await conn.close()


async def get_sample_data_for_merge():
    """Get sample campaign and media data for mail merge."""

    # Sample data that would normally come from database
    sample_data = {
        'host_name': 'John',
        'podcast_name': 'The Business Growth Show',
        'podcast_category': 'Business',
        'episode_title': 'How to Scale Your Startup',
        'client_name': 'Dr. Sarah Johnson',
        'client_bio': 'Dr. Sarah Johnson is a renowned business strategist with 20 years of experience helping companies scale sustainably. She has worked with over 500 startups and authored three bestselling books on business growth.',
        'client_bio_short': 'Dr. Sarah Johnson is a renowned business strategist with 20 years of experience helping companies scale sustainably.',
        'campaign_angles': '• How to identify the right time to scale your business\n• Building systems that support 10x growth\n• Avoiding the top 5 scaling mistakes that kill startups',
        'campaign_keywords_formatted': 'business growth, scaling, startup strategy, sustainable growth'
    }

    return sample_data


async def test_email_templates():
    """Test the mail merge templates (for free users)."""
    templates, _ = await fetch_pitch_templates()
    sample_data = await get_sample_data_for_merge()

    scorer = PitchScorer()
    results = []

    logger.info("\n" + "="*60)
    logger.info("TESTING EMAIL TEMPLATES (Mail Merge)")
    logger.info("="*60)

    for template in templates:
        template_id = template['template_id']
        template_body = template['prompt_body']

        # Perform mail merge
        merged_pitch = template_body
        for key, value in sample_data.items():
            placeholder = f"{{{key}}}"
            if placeholder in merged_pitch:
                merged_pitch = merged_pitch.replace(placeholder, str(value))

        # Score the pitch
        score = scorer.score_pitch(merged_pitch, template_id)

        results.append({
            'template_id': template_id,
            'template_type': 'email_template',
            'score': score.total_score,
            'passes': score.passes_threshold,
            'excellent': score.is_excellent,
            'strengths': score.strengths[:3],
            'weaknesses': score.weaknesses[:3],
            'pitch_text': merged_pitch[:200] + '...' if len(merged_pitch) > 200 else merged_pitch
        })

        logger.info(f"\nTemplate: {template_id}")
        logger.info(f"Score: {score.total_score}/100")
        logger.info(f"Status: {'EXCELLENT' if score.is_excellent else 'PASSES' if score.passes_threshold else 'NEEDS IMPROVEMENT'}")

    return results


async def test_ai_templates():
    """Test AI-generated pitches (for premium users)."""
    _, ai_templates = await fetch_pitch_templates()

    if not ai_templates:
        logger.info("No AI templates found in database")
        return []

    # We would need actual campaign and media data to generate real pitches
    # For now, let's show what would happen
    logger.info("\n" + "="*60)
    logger.info("AI TEMPLATES FOUND (Would need real campaign data to test)")
    logger.info("="*60)

    results = []
    for template in ai_templates:
        logger.info(f"\nTemplate ID: {template['template_id']}")
        logger.info(f"Template Type: {template['template_type']}")
        logger.info(f"Tone: {template['tone']}")
        # Show first 200 chars of prompt
        prompt_preview = template['prompt_body'][:200] + '...' if len(template['prompt_body']) > 200 else template['prompt_body']
        logger.info(f"Prompt Preview: {prompt_preview}")

        results.append({
            'template_id': template['template_id'],
            'template_type': template['template_type'],
            'note': 'Requires actual campaign data and API calls to test'
        })

    return results


async def generate_comparison_report(email_results: List[Dict], ai_results: List[Dict]):
    """Generate a comprehensive comparison report."""

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_file = f"airtable_exports/template_comparison_report_{timestamp}.json"

    # Calculate statistics
    email_scores = [r['score'] for r in email_results if 'score' in r]

    report = {
        'analysis_date': datetime.now().isoformat(),
        'summary': {
            'total_templates_tested': len(email_results),
            'average_score': sum(email_scores) / len(email_scores) if email_scores else 0,
            'passing_templates': sum(1 for r in email_results if r.get('passes', False)),
            'excellent_templates': sum(1 for r in email_results if r.get('excellent', False)),
            'templates_needing_improvement': sum(1 for r in email_results if not r.get('passes', False))
        },
        'email_template_results': email_results,
        'ai_template_info': ai_results,
        'recommendations': []
    }

    # Generate recommendations
    if report['summary']['average_score'] < 75:
        report['recommendations'].append("Email templates need significant improvement to match successful pitch patterns")

    if report['summary']['excellent_templates'] == 0:
        report['recommendations'].append("No templates achieve excellence (90+ score) - consider adding more personalization")

    # Find common weaknesses
    all_weaknesses = []
    for r in email_results:
        all_weaknesses.extend(r.get('weaknesses', []))

    if all_weaknesses:
        from collections import Counter
        weakness_counts = Counter(all_weaknesses)
        top_weaknesses = weakness_counts.most_common(3)
        report['recommendations'].append(f"Top areas for improvement: {', '.join([w[0] for w in top_weaknesses])}")

    # Save report
    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)

    # Also create human-readable report
    text_report_file = f"airtable_exports/template_comparison_report_{timestamp}.txt"
    with open(text_report_file, 'w', encoding='utf-8') as f:
        f.write("="*80 + "\n")
        f.write("PITCH TEMPLATE COMPARISON REPORT\n")
        f.write("="*80 + "\n\n")
        f.write(f"Analysis Date: {report['analysis_date']}\n\n")

        f.write("SUMMARY\n")
        f.write("-"*40 + "\n")
        f.write(f"Templates Tested: {report['summary']['total_templates_tested']}\n")
        f.write(f"Average Score: {report['summary']['average_score']:.1f}/100\n")
        f.write(f"Passing Templates: {report['summary']['passing_templates']}\n")
        f.write(f"Excellent Templates: {report['summary']['excellent_templates']}\n")
        f.write(f"Need Improvement: {report['summary']['templates_needing_improvement']}\n\n")

        f.write("INDIVIDUAL TEMPLATE SCORES\n")
        f.write("-"*40 + "\n")
        for result in email_results:
            if 'score' in result:
                status = "EXCELLENT" if result['excellent'] else "PASSES" if result['passes'] else "NEEDS WORK"
                f.write(f"\n{result['template_id']}: {result['score']:.1f}/100 [{status}]\n")
                if result['strengths']:
                    f.write("  Strengths:\n")
                    for s in result['strengths']:
                        f.write(f"    + {s}\n")
                if result['weaknesses']:
                    f.write("  Weaknesses:\n")
                    for w in result['weaknesses']:
                        f.write(f"    - {w}\n")

        if report['recommendations']:
            f.write("\n" + "="*80 + "\n")
            f.write("RECOMMENDATIONS\n")
            f.write("="*80 + "\n")
            for i, rec in enumerate(report['recommendations'], 1):
                f.write(f"{i}. {rec}\n")

    logger.info(f"\nReports saved:")
    logger.info(f"  JSON: {report_file}")
    logger.info(f"  Text: {text_report_file}")

    return report


async def main():
    """Main function to run the comparison."""
    try:
        # Test email templates
        email_results = await test_email_templates()

        # Get info about AI templates
        ai_results = await test_ai_templates()

        # Generate comparison report
        report = await generate_comparison_report(email_results, ai_results)

        print("\n" + "="*60)
        print("COMPARISON COMPLETE")
        print("="*60)
        print(f"Average Score: {report['summary']['average_score']:.1f}/100")
        print(f"Passing Templates: {report['summary']['passing_templates']}/{report['summary']['total_templates_tested']}")

        if report['recommendations']:
            print("\nKey Recommendations:")
            for rec in report['recommendations']:
                print(f"  • {rec}")

    except Exception as e:
        logger.error(f"Error during comparison: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())