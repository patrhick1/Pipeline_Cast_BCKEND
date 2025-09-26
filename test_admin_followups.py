"""
Test admin follow-up templates using the admin pitch as previous email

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

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# The previous admin pitch email
PREVIOUS_ADMIN_PITCH = """Hi Alyssa,

Your recent episode about your 8-year fertility journey deeply resonated with me, especially when you discussed the importance of both conventional and holistic approaches to healing. Your story of transformation from chronic pain to vibrant health aligns perfectly with the expertise I'd like to share with you today.

I'd like to introduce you to Dr. Anna Sitkoff, a licensed naturopathic doctor and medicinal mushroom expert who specializes in women's health and postpartum wellness. As a new mother herself who's dedicated her career to helping women find natural solutions to complex health challenges, she would bring immense value to your audience.

Anna is the Co-founder and Chief Science Officer of Lucidum Medicinals, where she formulates evidence-based mushroom supplements for immune and hormonal health. She's also a contributing author to the Textbook of Natural Medicine, the leading reference used by clinicians and medical schools worldwide.

I believe your audience would gain tremendous insight from Anna on topics such as:
- Natural approaches to hormonal balance and fertility support, including how specific medicinal mushrooms can enhance reproductive health and postpartum recovery
- The science behind using adaptogens for chronic conditions and inflammation, particularly for women dealing with endometriosis and related challenges
- Evidence-based strategies for combining conventional treatments with natural therapies for optimal results

Given your focus on empowering women through their health journeys, Anna's blend of clinical expertise and personal experience as a new mother would resonate deeply with your community.

Would you be interested in having Anna share her insights with your audience? I'm happy to provide more information or schedule a brief call to discuss potential topics that would best serve your listeners.

Best,
Aidrian"""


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


async def test_admin_followup_templates():
    """Test all admin follow-up templates."""

    conn = await get_db_connection()

    try:
        print("=" * 80)
        print("TESTING ADMIN FOLLOW-UP TEMPLATES (3rd Person)")
        print("=" * 80)
        print("\nUsing previous admin pitch email as context...")
        print("Previous email signed as: Aidrian (3rd person)")

        # Get test data
        campaign = await conn.fetchrow("""
            SELECT c.*, p.full_name as client_name
            FROM campaigns c
            JOIN people p ON c.person_id = p.person_id
            WHERE c.campaign_name = $1
        """, "Anna SItkoff's First Campaign")

        media = await conn.fetchrow("""
            SELECT m.* FROM media m
            JOIN episodes e ON e.media_id = m.media_id
            WHERE m.host_names IS NOT NULL
            LIMIT 1
        """)

        episode = await conn.fetchrow("""
            SELECT * FROM episodes
            WHERE media_id = $1
            AND title IS NOT NULL
            ORDER BY publish_date DESC
            LIMIT 1
        """, media['media_id'])

        print(f"\n  Campaign: {campaign['campaign_name']}")
        print(f"  Client: {campaign['client_name']}")
        print(f"  Podcast: {media['title']}")

        # Get admin follow-up templates
        admin_followup_templates = await conn.fetch("""
            SELECT template_id, tone
            FROM pitch_templates
            WHERE template_id IN ('admin_follow_up_gentle', 'admin_follow_up_value',
                                  'admin_follow_up_urgent', 'admin_follow_up_breakup')
            ORDER BY
                CASE template_id
                    WHEN 'admin_follow_up_gentle' THEN 1
                    WHEN 'admin_follow_up_value' THEN 2
                    WHEN 'admin_follow_up_urgent' THEN 3
                    WHEN 'admin_follow_up_breakup' THEN 4
                END
        """)

        print(f"\nTesting {len(admin_followup_templates)} admin follow-up templates...")
        print("-" * 80)

        # Initialize the pitch generator
        generator = PitchGeneratorService()

        # Track days for simulation
        days_mapping = {
            'admin_follow_up_gentle': 7,   # 1 week later
            'admin_follow_up_value': 14,   # 2 weeks later
            'admin_follow_up_urgent': 21,  # 3 weeks later
            'admin_follow_up_breakup': 30  # 1 month later
        }

        for template in admin_followup_templates:
            template_id = template['template_id']
            days_since = days_mapping.get(template_id, 7)

            print(f"\n[{template_id}]")
            print(f"  Tone: {template['tone']}")
            print(f"  Days since last email: {days_since}")
            print("-" * 60)

            try:
                # Prepare campaign data with follow-up context
                campaign_data = dict(campaign)

                # Add follow-up specific data
                campaign_data['previous_email'] = PREVIOUS_ADMIN_PITCH
                campaign_data['days_since_last_email'] = days_since
                campaign_data['pitch_type'] = f'follow_up_{1 if days_since == 7 else 2 if days_since == 14 else 3}'

                # Generate the follow-up
                email_body, subject_line, token_usage, exec_time = await generator.generate_pitch_from_template(
                    campaign_data=campaign_data,
                    media_data=dict(media),
                    episode_data=dict(episode),
                    pitch_template_id_str=template_id,
                    media_kit_content=None
                )

                print(f"\nSUBJECT: {subject_line}")
                print(f"\nBODY:")
                print(email_body)

                # Verify it's signed as Aidrian
                if "Aidrian" in email_body:
                    print("\n[SUCCESS] Correctly signed as Aidrian (3rd person)")
                else:
                    print("\n[WARNING] May not be signed as Aidrian")

                # Save to file
                filename = f"airtable_exports/admin_followup_{template_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
                with open(filename, 'w', encoding='utf-8') as f:
                    f.write(f"ADMIN FOLLOW-UP TEMPLATE: {template_id}\n")
                    f.write("=" * 80 + "\n")
                    f.write(f"Tone: {template['tone']}\n")
                    f.write(f"Days since last email: {days_since}\n")
                    f.write(f"Type: 3rd Person (Admin as Aidrian)\n")
                    f.write("=" * 80 + "\n\n")
                    f.write("SUBJECT:\n" + subject_line + "\n\n")
                    f.write("BODY:\n" + email_body + "\n\n")
                    f.write("=" * 80 + "\n")
                    f.write("PREVIOUS EMAIL:\n" + PREVIOUS_ADMIN_PITCH)

                print(f"\n[SUCCESS] Saved to: {filename}")

            except Exception as e:
                print(f"ERROR generating follow-up: {e}")
                logger.error(f"Error details: {e}", exc_info=True)
                continue

        print("\n" + "=" * 80)
        print("ADMIN FOLLOW-UP TEST COMPLETE")
        print("=" * 80)
        print("\nAll admin follow-ups should:")
        print("  1. Be written in 3rd person (Aidrian representing client)")
        print("  2. Reference the previous email appropriately")
        print("  3. Maintain professional tone throughout")
        print("  4. Sign off as Aidrian or Best regards, Aidrian")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(test_admin_followup_templates())