"""
Debug Pitch Prompts - See exactly what's being sent to Claude

This script shows the full prompt that gets sent to Claude after all
template processing and data injection from the database.

Author: Claude
Date: 2025-09-24
"""

import os
import sys
import asyncio
import asyncpg
from datetime import datetime
from dotenv import load_dotenv
import json

# Load environment variables
load_dotenv()

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'podcast_outreach'))

# Import the actual pitch generator service
from podcast_outreach.services.pitches.generator import PitchGeneratorService
from podcast_outreach.database.queries import media_kits as media_kit_queries
import uuid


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


async def get_test_data():
    """Get real data from database to test with."""
    conn = await get_db_connection()
    try:
        # Get the 3 AI templates
        template_ids = [
            'ai_pitch_smart_v2',
            'ai_pitch_quick_v2',
            'ai_pitch_authority_v2'
        ]

        template_query = """
            SELECT
                template_id,
                template_type,
                prompt_body,
                tone
            FROM pitch_templates
            WHERE template_id = ANY($1::text[])
            ORDER BY template_id
        """
        templates = await conn.fetch(template_query, template_ids)

        # Get a real approved match with all data INCLUDING client name from people table
        match_query = """
            SELECT
                ms.match_id,
                ms.campaign_id,
                ms.media_id,
                ms.best_matching_episode_id,
                ms.vetting_score,
                c.campaign_name,
                c.campaign_bio,
                c.campaign_angles,
                c.campaign_keywords,
                c.ideal_podcast_description,
                c.media_kit_content,
                c.compiled_social_posts,
                c.podcast_transcript_content,
                c.compiled_articles_content,
                c.person_id,
                p.full_name as client_full_name,
                p.email as client_email,
                m.name as podcast_name,
                m.host_names,
                m.category,
                m.description as podcast_description,
                m.total_episodes
            FROM match_suggestions ms
            JOIN campaigns c ON ms.campaign_id = c.campaign_id
            JOIN media m ON ms.media_id = m.media_id
            LEFT JOIN people p ON c.person_id = p.person_id
            WHERE ms.status = 'approved'
                AND c.campaign_bio IS NOT NULL
                AND c.campaign_angles IS NOT NULL
                AND m.host_names IS NOT NULL
                AND array_length(m.host_names, 1) > 0
            ORDER BY ms.created_at DESC
            LIMIT 1
        """
        match = await conn.fetchrow(match_query)

        # Get episode data
        episode = None
        if match and match['best_matching_episode_id']:
            episode_query = """
                SELECT
                    episode_id,
                    title,
                    episode_summary,
                    ai_episode_summary,
                    transcript,
                    guest_names
                FROM episodes
                WHERE episode_id = $1
            """
            episode = await conn.fetchrow(episode_query, match['best_matching_episode_id'])

        # Get media kit if exists
        media_kit = None
        if match:
            try:
                campaign_uuid = uuid.UUID(str(match['campaign_id']))
                media_kit = await media_kit_queries.get_media_kit_by_campaign_id_from_db(campaign_uuid)
            except Exception as e:
                print(f"Could not fetch media kit: {e}")

        return templates, dict(match) if match else None, dict(episode) if episode else None, media_kit

    finally:
        await conn.close()


async def debug_prompt_generation():
    """Show the exact prompts being generated."""

    print("="*100)
    print("DEBUGGING PITCH GENERATOR PROMPTS")
    print("="*100)

    # Get real data
    templates, match_data, episode_data, media_kit = await get_test_data()

    if not templates:
        print("No templates found!")
        return

    if not match_data:
        print("No approved matches found!")
        return

    # Initialize the pitch generator service
    generator = PitchGeneratorService()

    print(f"\nMatch Data:")
    print(f"  Campaign: {match_data['campaign_name']}")
    print(f"  Client Name: {match_data.get('client_full_name', 'Not found in people table')}")
    print(f"  Podcast: {match_data['podcast_name']}")
    print(f"  Host: {match_data['host_names'][0] if match_data['host_names'] else 'Unknown'}")
    if episode_data:
        print(f"  Episode: {episode_data['title'][:60]}...")

    # Process media kit data like the generator does
    media_kit_data = await generator._fetch_and_process_media_kit(match_data['campaign_id'])

    print("\nMedia Kit Data Available:")
    print(f"  Key Achievements: {'Yes' if media_kit_data.get('key_achievements') else 'No'}")
    print(f"  Previous Appearances: {'Yes' if media_kit_data.get('previous_appearances') else 'No'}")
    print(f"  Social Media Stats: {'Yes' if media_kit_data.get('social_media_stats') else 'No'}")
    print(f"  Talking Points: {'Yes' if media_kit_data.get('structured_talking_points') else 'No'}")

    # Test each template
    for template in templates:
        print("\n" + "="*100)
        print(f"TEMPLATE: {template['template_id']}")
        print(f"TONE: {template['tone']}")
        print("="*100)

        # Build the full context that would be passed to the prompt
        prompt_template = template['prompt_body']

        # Extract talking points like the generator does
        talking_points = generator._extract_talking_points_from_angles(match_data.get('campaign_angles', ''))

        # Build context dictionary with ALL the variables the template might need
        context = {
            # Campaign data
            'campaign_name': match_data.get('campaign_name', ''),
            'campaign_bio': match_data.get('campaign_bio', ''),
            'campaign_angles': match_data.get('campaign_angles', ''),
            'campaign_keywords': match_data.get('campaign_keywords', []),
            'ideal_podcast_description': match_data.get('ideal_podcast_description', ''),

            # Podcast data
            'podcast_name': match_data.get('podcast_name', ''),
            'host_name': match_data['host_names'][0] if match_data.get('host_names') else '',
            'host_names': match_data.get('host_names', []),
            'podcast_category': match_data.get('category', ''),
            'podcast_description': match_data.get('podcast_description', ''),

            # Episode data
            'episode_title': episode_data.get('title', '') if episode_data else '',
            'episode_summary': episode_data.get('ai_episode_summary', '') or episode_data.get('episode_summary', '') if episode_data else '',
            # Add the variable names that templates are looking for
            'ai_summary_of_best_episode': episode_data.get('ai_episode_summary', '') or episode_data.get('episode_summary', '') if episode_data else '',

            # Media kit data
            'key_achievements': media_kit_data.get('key_achievements', ''),
            'previous_appearances': media_kit_data.get('previous_appearances', ''),
            'social_media_stats': media_kit_data.get('social_media_stats', ''),
            'structured_talking_points': media_kit_data.get('structured_talking_points', ''),
            'testimonials': media_kit_data.get('testimonials', ''),

            # Client data - USE THE ACTUAL CLIENT NAME FROM PEOPLE TABLE
            'client_name': match_data.get('client_full_name', '') or match_data.get('campaign_name', ''),
            'client_bio': match_data.get('campaign_bio', ''),
            'client_bio_summary': match_data.get('campaign_bio', '')[:500] if match_data.get('campaign_bio') else '',  # First 500 chars as summary
            'client_email': match_data.get('client_email', ''),

            'talking_point_1': talking_points[0] if talking_points else '',
            'talking_point_2': talking_points[1] if len(talking_points) > 1 else '',
            'talking_point_3': talking_points[2] if len(talking_points) > 2 else '',
            'specific_pitch_angle': talking_points[0] if talking_points else match_data.get('campaign_angles', '').split('\n')[0] if match_data.get('campaign_angles') else '',

            # Match data
            'vetting_score': match_data.get('vetting_score', ''),
            'match_id': match_data.get('match_id', ''),
        }

        print("\nCONTEXT VARIABLES AVAILABLE:")
        print("-"*50)
        for key, value in context.items():
            if value:
                value_str = str(value)[:100] + "..." if len(str(value)) > 100 else str(value)
                print(f"  {key}: {value_str}")
            else:
                print(f"  {key}: [EMPTY]")

        # Check for unfilled placeholders in template
        print("\nTEMPLATE PLACEHOLDERS CHECK:")
        print("-"*50)
        import re
        placeholders = re.findall(r'\{([^}]+)\}', prompt_template)
        for placeholder in placeholders:
            if placeholder in context:
                if context[placeholder]:
                    print(f"  [OK] {{{placeholder}}} - HAS DATA")
                else:
                    print(f"  [EMPTY] {{{placeholder}}} - EMPTY")
            else:
                print(f"  [MISSING] {{{placeholder}}} - NOT IN CONTEXT")

        # Fill the template
        filled_prompt = prompt_template
        for key, value in context.items():
            placeholder = f"{{{key}}}"
            if placeholder in filled_prompt:
                filled_prompt = filled_prompt.replace(placeholder, str(value))

        # Check if any placeholders remain
        remaining_placeholders = re.findall(r'\{([^}]+)\}', filled_prompt)
        if remaining_placeholders:
            print(f"\n[WARNING] Unfilled placeholders remain: {remaining_placeholders}")

        print("\nFINAL PROMPT SENT TO CLAUDE:")
        print("-"*100)
        print(filled_prompt)
        print("-"*100)

        # Save the prompt to file
        filename = f"airtable_exports/debug_prompt_{template['template_id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(f"Template: {template['template_id']}\n")
            f.write(f"Campaign: {match_data['campaign_name']}\n")
            f.write(f"Podcast: {match_data['podcast_name']}\n")
            f.write("="*100 + "\n\n")
            f.write("CONTEXT VARIABLES:\n")
            f.write("-"*50 + "\n")
            for key, value in context.items():
                if value:
                    f.write(f"{key}: {str(value)[:200]}...\n" if len(str(value)) > 200 else f"{key}: {value}\n")
                else:
                    f.write(f"{key}: [EMPTY]\n")
            f.write("\n" + "="*100 + "\n\n")
            f.write("FINAL PROMPT:\n")
            f.write("-"*50 + "\n")
            f.write(filled_prompt)

        print(f"\nSaved to: {filename}")


if __name__ == "__main__":
    asyncio.run(debug_prompt_generation())