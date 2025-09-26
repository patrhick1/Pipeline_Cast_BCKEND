"""
Test the admin pitch template

Author: Claude
Date: 2025-09-25
"""

import asyncio
import os
import sys
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables
load_dotenv('.env')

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
    import asyncpg
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')
    PGPORT = os.getenv('PGPORT', 5432)

    connection_string = f"postgresql://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{PGDATABASE}?sslmode=require"
    conn = await asyncpg.connect(connection_string)
    return conn


async def test_admin_template():
    """Test the admin pitch template."""

    conn = await get_db_connection()

    try:
        # 1. Get test data
        print("=" * 80)
        print("TESTING ADMIN PITCH TEMPLATE")
        print("=" * 80)
        print("\nFetching test data...")

        # Get a test campaign - using the same one from before
        campaign = await conn.fetchrow("""
            SELECT c.*, p.full_name as client_name
            FROM campaigns c
            JOIN people p ON c.person_id = p.person_id
            WHERE c.campaign_name = $1
        """, "Anna SItkoff's First Campaign")

        if not campaign:
            print("ERROR: Test campaign not found")
            return

        # Get any valid media and episode for testing
        media = await conn.fetchrow("""
            SELECT m.* FROM media m
            JOIN episodes e ON e.media_id = m.media_id
            WHERE m.title ILIKE '%aligned%rise%'
            LIMIT 1
        """)

        if not media:
            # Fallback to any podcast with episodes
            media = await conn.fetchrow("""
                SELECT m.* FROM media m
                JOIN episodes e ON e.media_id = m.media_id
                WHERE m.host_names IS NOT NULL
                LIMIT 1
            """)

        if not media:
            print("ERROR: No media found in database")
            return

        episode = await conn.fetchrow("""
            SELECT * FROM episodes
            WHERE media_id = $1
            AND title IS NOT NULL
            ORDER BY publish_date DESC
            LIMIT 1
        """, media['media_id'])

        print(f"  Campaign: {campaign['campaign_name']}")
        print(f"  Client: {campaign['client_name']}")
        print(f"  Podcast: {media['title']}")
        print(f"  Episode: {episode['title'][:60] if episode else 'No episode found'}...")

        # 2. Generate pitch using admin template
        print("\n" + "=" * 80)
        print("GENERATING ADMIN PITCH (3rd Person as Aidrian)")
        print("=" * 80)

        # Initialize the pitch generator
        generator = PitchGeneratorService()

        # Generate the pitch
        email_body, subject_line, token_usage, exec_time = await generator.generate_pitch_from_template(
            campaign_data=dict(campaign),
            media_data=dict(media),
            episode_data=dict(episode),
            pitch_template_id_str='admin_pitch_authority_v2',  # Using admin template
            media_kit_content=None
        )

        # Display the generated pitch
        print("\nGENERATED SUBJECT:")
        print("-" * 60)
        print(subject_line)
        print("\nGENERATED PITCH:")
        print("-" * 60)
        print(email_body)
        print("\n" + "=" * 80)

        # 3. Score the pitch
        print("\nSCORING THE ADMIN PITCH...")
        print("-" * 60)

        scorer = PitchScorer()
        score = scorer.score_pitch(email_body, 'admin_pitch_authority_v2')

        print(f"\nSCORE: {score.total_score}/100")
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

        # 4. Save the result
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"airtable_exports/generated_admin_pitch_{timestamp}.txt"

        with open(filename, 'w', encoding='utf-8') as f:
            f.write("ADMIN PITCH TEMPLATE TEST\n")
            f.write("=" * 80 + "\n")
            f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Template: admin_pitch_authority_v2\n")
            f.write(f"Score: {score.total_score}/100\n")
            f.write(f"Campaign: {campaign['campaign_name']}\n")
            f.write(f"Podcast: {media['title']}\n")
            f.write("=" * 80 + "\n\n")
            f.write("SUBJECT LINE:\n")
            f.write("-" * 80 + "\n")
            f.write(subject_line + "\n\n")
            f.write("GENERATED PITCH:\n")
            f.write("-" * 80 + "\n")
            f.write(email_body)
            f.write("\n\n" + "=" * 80 + "\n")
            f.write("SCORING DETAILS:\n")
            f.write("-" * 80 + "\n")
            for dim, val in score.dimension_scores.items():
                f.write(f"{dim}: {val:.1f}/100\n")

        print(f"\n[SUCCESS] Saved to: {filename}")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(test_admin_template())