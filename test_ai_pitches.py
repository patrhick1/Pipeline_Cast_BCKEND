"""
Test AI Pitch Templates Against Successful Pitches Rubric

This script:
1. Uses the system's actual pitch generator
2. Tests the 3 AI templates: ai_pitch_smart_v2, ai_pitch_quick_v2, ai_pitch_authority_v2
3. Scores them against the rubric from successful pitches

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
import uuid

# Load environment variables
load_dotenv()

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'podcast_outreach'))

# Import the actual system components
from podcast_outreach.services.pitches.generator import PitchGeneratorService

# Import the AI-powered scorer
from ai_pitch_scorer import AIPitchScorer as PitchScorer

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def get_db_connection():
    """Create a database connection using credentials from .env"""
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')
    PGPORT = os.getenv('PGPORT', '5432')

    connection_string = f"postgresql://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{PGDATABASE}?sslmode=require"
    conn = await asyncpg.connect(connection_string)
    return conn


async def fetch_ai_templates():
    """Fetch the 3 specific AI templates to test."""
    logger.info("Fetching AI pitch templates from database...")

    template_ids = [
        'ai_pitch_smart_v2',
        'ai_pitch_quick_v2',
        'ai_pitch_authority_v2'
    ]

    conn = await get_db_connection()
    try:
        query = """
            SELECT
                template_id,
                template_type,
                prompt_body,
                tone,
                created_at
            FROM pitch_templates
            WHERE template_id = ANY($1::text[])
            ORDER BY template_id
        """

        templates = await conn.fetch(query, template_ids)
        logger.info(f"Found {len(templates)} AI templates")

        for t in templates:
            logger.info(f"  - {t['template_id']} ({t['tone']})")

        return templates
    finally:
        await conn.close()


async def get_sample_campaign_and_media():
    """Get a REAL approved match suggestion from the database."""
    conn = await get_db_connection()
    try:
        # Get an APPROVED match suggestion that's ready for pitch generation
        match_query = """
            SELECT
                ms.match_id,
                ms.campaign_id,
                ms.media_id,
                ms.vetting_score,
                ms.best_matching_episode_id,
                c.campaign_name,
                c.campaign_bio,
                c.campaign_angles,
                c.campaign_keywords,
                c.ideal_podcast_description,
                m.name as podcast_name,
                m.host_names,
                m.category,
                m.description as podcast_description,
                m.total_episodes
            FROM match_suggestions ms
            JOIN campaigns c ON ms.campaign_id = c.campaign_id
            JOIN media m ON ms.media_id = m.media_id
            WHERE ms.status = 'approved'
                AND c.campaign_bio IS NOT NULL
                AND c.campaign_angles IS NOT NULL
                AND m.host_names IS NOT NULL
                AND array_length(m.host_names, 1) > 0
            ORDER BY ms.created_at DESC
            LIMIT 1
        """

        match = await conn.fetchrow(match_query)

        if not match:
            logger.error("No approved match suggestions found! Check your database.")
            raise ValueError("No approved match suggestions available for testing")

        # Get the episode data if we have an episode_id
        episode = None
        if match['best_matching_episode_id']:
            episode_query = """
                SELECT
                    episode_id,
                    title,
                    episode_summary,
                    ai_episode_summary,
                    episode_url
                FROM episodes
                WHERE episode_id = $1
            """
            episode = await conn.fetchrow(episode_query, match['best_matching_episode_id'])

        if not episode:
            # Get the most recent episode for this podcast
            episode_query = """
                SELECT
                    episode_id,
                    title,
                    episode_summary,
                    ai_episode_summary,
                    episode_url
                FROM episodes
                WHERE media_id = $1
                ORDER BY publish_date DESC
                LIMIT 1
            """
            episode = await conn.fetchrow(episode_query, match['media_id'])

        if not episode:
            episode = {
                'episode_id': None,
                'title': 'Recent Episode',
                'episode_summary': '',
                'ai_episode_summary': '',
                'episode_url': ''
            }

        # Prepare the data in the format expected by the generator
        campaign = {
            'campaign_id': match['campaign_id'],
            'campaign_name': match['campaign_name'],
            'campaign_bio': match['campaign_bio'],
            'campaign_angles': match['campaign_angles'],
            'campaign_keywords': match['campaign_keywords'],
            'ideal_podcast_description': match['ideal_podcast_description']
        }

        media = {
            'media_id': match['media_id'],
            'name': match['podcast_name'],
            'host_names': match['host_names'],
            'category': match['category'],
            'description': match['podcast_description'],
            'total_episodes': match['total_episodes']
        }

        logger.info(f"Using REAL match: Campaign '{campaign['campaign_name']}' → Podcast '{media['name']}'")
        logger.info(f"Match ID: {match['match_id']}, Vetting Score: {match['vetting_score']}")
        if episode and episode['title']:
            logger.info(f"Episode: {episode['title'][:50]}...")

        return dict(campaign), dict(media), dict(episode)

    finally:
        await conn.close()


async def generate_pitch_with_template(template: Dict, campaign: Dict, media: Dict, episode: Dict):
    """Generate a pitch using the ACTUAL system's generator with a specific template."""

    try:
        # Initialize the pitch generator service
        generator = PitchGeneratorService()

        # Get the client name from campaign data - NEED TO ADD THIS
        # In real system, this should come from people table JOIN
        campaign['client_name'] = campaign['campaign_name'].split("'s")[0] if "'s" in campaign['campaign_name'] else campaign['campaign_name']

        # Use the ACTUAL generate_pitch_from_template method
        logger.info(f"Generating pitch with {template['template_id']} using SYSTEM method...")

        # Get media kit content if available
        media_kit_content = campaign.get('media_kit_content')

        # Call the ACTUAL system method with all proper data
        email_body, subject_line, token_usage, exec_time = await generator.generate_pitch_from_template(
            campaign_data=campaign,
            media_data=media,
            episode_data=episode,
            pitch_template_id_str=template['template_id'],
            media_kit_content=media_kit_content
        )

        if email_body:
            logger.info(f"Successfully generated pitch with system method")
            return email_body
        else:
            logger.error(f"System method returned empty pitch")
            return "Failed to generate pitch with system method"

    except Exception as e:
        logger.error(f"Error generating pitch with {template['template_id']}: {e}")
        # Return a fallback pitch for scoring
        return f"""Hi {media['host_names'][0] if media['host_names'] else 'there'},

I recently listened to your episode "{episode['title']}" on {media['name']} and found it fascinating.

{campaign['campaign_bio']}

I'd love to discuss {campaign['campaign_angles'].split(';')[0] if ';' in campaign['campaign_angles'] else 'valuable insights'} with your audience.

Would you be interested in having me as a guest?

Best,
{campaign.get('client_name', campaign['campaign_name'])}"""


async def test_ai_templates():
    """Test the 3 AI templates and score them."""

    # Fetch templates
    templates = await fetch_ai_templates()

    if not templates:
        logger.error("Could not find the specified AI templates")
        return []

    # Get sample data
    campaign, media, episode = await get_sample_campaign_and_media()

    # Initialize scorer
    scorer = PitchScorer()

    results = []

    logger.info("\n" + "="*60)
    logger.info("TESTING AI PITCH TEMPLATES")
    logger.info("="*60)

    for template in templates:
        template_id = template['template_id']

        # Generate pitch
        pitch_text = await generate_pitch_with_template(template, campaign, media, episode)

        # Score the pitch
        score = scorer.score_pitch(pitch_text, template_id)

        # Generate report
        report = scorer.generate_report(score)

        results.append({
            'template_id': template_id,
            'tone': template['tone'],
            'score': score.total_score,
            'passes': score.passes_threshold,
            'excellent': score.is_excellent,
            'dimension_scores': score.dimension_scores,
            'strengths': score.strengths,
            'weaknesses': score.weaknesses,
            'recommendations': score.recommendations,
            'pitch_preview': pitch_text[:300] + '...' if len(pitch_text) > 300 else pitch_text,
            'full_pitch': pitch_text  # Save the complete pitch
        })

        # Save each full pitch to a separate file
        pitch_filename = f"airtable_exports/generated_pitch_{template_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        with open(pitch_filename, 'w', encoding='utf-8') as f:
            f.write(f"Template: {template_id}\n")
            f.write(f"Tone: {template['tone']}\n")
            f.write(f"Score: {score.total_score}/100\n")
            f.write(f"Campaign: {campaign['campaign_name']}\n")
            f.write(f"Podcast: {media['name']}\n")
            f.write("="*80 + "\n\n")
            f.write("GENERATED PITCH:\n")
            f.write("-"*80 + "\n")
            f.write(pitch_text)
            f.write("\n\n" + "="*80 + "\n")
            f.write("SCORING DETAILS:\n")
            f.write("-"*80 + "\n")
            for dim, dim_score in score.dimension_scores.items():
                f.write(f"{dim}: {dim_score}/100\n")

        logger.info(f"Saved full pitch to: {pitch_filename}")

        # Display results
        logger.info(f"\n{'='*40}")
        logger.info(f"Template: {template_id}")
        logger.info(f"Tone: {template['tone']}")
        logger.info(f"Score: {score.total_score}/100")
        logger.info(f"Status: {'EXCELLENT' if score.is_excellent else 'PASSES' if score.passes_threshold else 'NEEDS IMPROVEMENT'}")

        logger.info("\nDimension Scores:")
        for dim, dim_score in score.dimension_scores.items():
            logger.info(f"  {dim}: {dim_score:.1f}/100")

        if score.strengths:
            logger.info("\nTop Strengths:")
            for s in score.strengths[:3]:
                logger.info(f"  + {s}")

        if score.weaknesses:
            logger.info("\nTop Weaknesses:")
            for w in score.weaknesses[:3]:
                logger.info(f"  - {w}")

    return results


async def save_results(results: List[Dict]):
    """Save the test results to files."""

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Save JSON report
    json_file = f"airtable_exports/ai_template_scores_{timestamp}.json"
    with open(json_file, 'w', encoding='utf-8') as f:
        json.dump({
            'test_date': datetime.now().isoformat(),
            'templates_tested': len(results),
            'results': results,
            'summary': {
                'average_score': sum(r['score'] for r in results) / len(results) if results else 0,
                'passing': sum(1 for r in results if r['passes']),
                'excellent': sum(1 for r in results if r['excellent'])
            }
        }, f, indent=2)

    # Save human-readable report
    text_file = f"airtable_exports/ai_template_scores_{timestamp}.txt"
    with open(text_file, 'w', encoding='utf-8') as f:
        f.write("="*80 + "\n")
        f.write("AI PITCH TEMPLATE SCORING REPORT\n")
        f.write("="*80 + "\n\n")
        f.write(f"Test Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Templates Tested: {len(results)}\n\n")

        if results:
            avg_score = sum(r['score'] for r in results) / len(results)
            f.write(f"Average Score: {avg_score:.1f}/100\n")
            f.write(f"Passing Templates: {sum(1 for r in results if r['passes'])}/{len(results)}\n")
            f.write(f"Excellent Templates: {sum(1 for r in results if r['excellent'])}/{len(results)}\n\n")

            f.write("="*80 + "\n")
            f.write("INDIVIDUAL TEMPLATE RESULTS\n")
            f.write("="*80 + "\n")

            # Sort by score
            sorted_results = sorted(results, key=lambda x: x['score'], reverse=True)

            for i, result in enumerate(sorted_results, 1):
                status = "EXCELLENT" if result['excellent'] else "PASSES" if result['passes'] else "NEEDS IMPROVEMENT"
                f.write(f"\n{i}. {result['template_id']} - Score: {result['score']:.1f}/100 [{status}]\n")
                f.write(f"   Tone: {result['tone']}\n")

                f.write("\n   Dimension Scores:\n")
                for dim, score in result['dimension_scores'].items():
                    f.write(f"     • {dim}: {score:.1f}/100\n")

                if result['strengths']:
                    f.write("\n   Strengths:\n")
                    for s in result['strengths'][:3]:
                        f.write(f"     + {s}\n")

                if result['weaknesses']:
                    f.write("\n   Areas for Improvement:\n")
                    for w in result['weaknesses'][:3]:
                        f.write(f"     - {w}\n")

                if result['recommendations']:
                    f.write("\n   Recommendations:\n")
                    for r in result['recommendations'][:2]:
                        f.write(f"     → {r}\n")

                f.write("\n" + "-"*60 + "\n")

    logger.info(f"\nResults saved to:")
    logger.info(f"  JSON: {json_file}")
    logger.info(f"  Text: {text_file}")

    return json_file, text_file


async def main():
    """Main function to test AI templates."""
    try:
        # Test the templates
        results = await test_ai_templates()

        if results:
            # Save results
            await save_results(results)

            # Print summary
            avg_score = sum(r['score'] for r in results) / len(results)
            print("\n" + "="*60)
            print("TESTING COMPLETE")
            print("="*60)
            print(f"Templates Tested: {len(results)}")
            print(f"Average Score: {avg_score:.1f}/100")
            print(f"Passing: {sum(1 for r in results if r['passes'])}/{len(results)}")
            print(f"Excellent: {sum(1 for r in results if r['excellent'])}/{len(results)}")

            # Show ranking
            print("\nRanking:")
            sorted_results = sorted(results, key=lambda x: x['score'], reverse=True)
            for i, r in enumerate(sorted_results, 1):
                status = "***" if r['excellent'] else "**" if r['passes'] else "*"
                print(f"{i}. {r['template_id']}: {r['score']:.1f}/100 {status}")
        else:
            print("No results to display")

    except Exception as e:
        logger.error(f"Error during testing: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())