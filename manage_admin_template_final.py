"""
Manage admin pitch template - delete quick_v2 and create admin version of authority_v2

Author: Claude
Date: 2025-09-25
"""

import asyncio
import asyncpg
import os
from datetime import datetime
from dotenv import load_dotenv

# Load the .env file
load_dotenv('.env')

async def manage_templates():
    """Delete quick_v2 and create admin authority template."""

    # Get credentials from environment variables
    PGHOST = os.getenv('PGHOST')
    PGDATABASE = os.getenv('PGDATABASE')
    PGUSER = os.getenv('PGUSER')
    PGPASSWORD = os.getenv('PGPASSWORD')
    PGPORT = os.getenv('PGPORT', 5432)

    # Connect using connection string
    connection_string = f"postgresql://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{PGDATABASE}?sslmode=require"
    conn = await asyncpg.connect(connection_string)

    try:
        # 1. First get the current ai_pitch_authority_v2 template as a base
        print("Fetching ai_pitch_authority_v2 template...")
        authority_template = await conn.fetchrow('''
            SELECT * FROM pitch_templates
            WHERE template_id = 'ai_pitch_authority_v2'
        ''')

        if not authority_template:
            print("ERROR: ai_pitch_authority_v2 template not found!")
            return

        print(f"Found template: ai_pitch_authority_v2 (tone: {authority_template['tone']})")

        # 2. Delete ai_pitch_quick_v2
        print("\n" + "=" * 80)
        print("DELETING ai_pitch_quick_v2 template...")
        print("=" * 80)

        # Check if it exists first
        quick_exists = await conn.fetchval('''
            SELECT COUNT(*) FROM pitch_templates
            WHERE template_id = 'ai_pitch_quick_v2'
        ''')

        if quick_exists:
            await conn.execute('''
                DELETE FROM pitch_templates
                WHERE template_id = 'ai_pitch_quick_v2'
            ''')
            print("[SUCCESS] Successfully deleted ai_pitch_quick_v2 template")
        else:
            print("- ai_pitch_quick_v2 template not found (already deleted?)")

        # 3. Create admin version of authority template
        print("\n" + "=" * 80)
        print("CREATING admin_pitch_authority_v2 template...")
        print("=" * 80)

        # Modify the prompt body for admin/3rd person perspective
        admin_prompt_body = '''You are Aidrian, a professional podcast booking agent representing high-value clients. Your job is to pitch your client to podcast hosts in a way that demonstrates authority and expertise while maintaining a professional, third-person perspective.

Write a pitch email for {client_name} to appear on {podcast_name}.

Context about the client:
- Client Bio: {client_bio_summary}
- Key Achievements: {key_achievements}
- Campaign Angles: {campaign_angles}
- Talking Point 1: {client_key_talking_point_1}
- Talking Point 2: {client_key_talking_point_2}
- Talking Point 3: {client_key_talking_point_3}
- Structured Talking Points: {structured_talking_points}

Podcast Information:
- Podcast Name: {podcast_name}
- Host Name: {host_name}
- Episode Title: {episode_title}
- Episode Summary: {episode_summary}
- AI Summary: {ai_summary_of_best_episode}

CRITICAL INSTRUCTIONS:
1. Write from Aidrian's perspective as a third party representing the client
2. Use "I'd like to introduce you to [client name]" or similar phrasing
3. Reference specific recent episode content to show you've done research
4. Explain why this client would be perfect for this specific podcast
5. Present the client's credentials and expertise in third person
6. Include 2-3 specific topics the client can discuss with clear value props
7. Maintain professional authority while being personable
8. Keep between 250-350 words
9. Sign off as "Best,\nAidrian"

TONE: Professional, authoritative, but warm. You're a trusted advisor making a high-value introduction.

FORMAT:
- Start with a personal connection to recent episode content
- Introduce the client and why they're relevant to this show
- Present credentials and social proof
- Offer specific valuable topics
- Clear call to action
- Professional sign-off as Aidrian

The subject line should follow this format:
"Introduction: [Client Name] for [Podcast Name]"

Write the pitch email now (just the body, the subject line will be handled separately):'''

        # Check if admin version already exists
        admin_exists = await conn.fetchval('''
            SELECT COUNT(*) FROM pitch_templates
            WHERE template_id = 'admin_pitch_authority_v2'
        ''')

        if admin_exists:
            # Update existing
            await conn.execute('''
                UPDATE pitch_templates
                SET
                    tone = $1,
                    prompt_body = $2,
                    template_type = $3,
                    media_type = $4,
                    target_media_type = $5
                WHERE template_id = $6
            ''',
                'authoritative_third_person',
                admin_prompt_body,
                'admin_pitch',  # Different type for admin templates
                'email',
                'podcast',
                'admin_pitch_authority_v2'
            )
            print("[SUCCESS] Successfully updated existing admin_pitch_authority_v2 template")
        else:
            # Insert new
            await conn.execute('''
                INSERT INTO pitch_templates (
                    template_id,
                    tone,
                    prompt_body,
                    template_type,
                    media_type,
                    target_media_type,
                    language_code,
                    created_by,
                    created_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ''',
                'admin_pitch_authority_v2',
                'authoritative_third_person',
                admin_prompt_body,
                'admin_pitch',  # Different type for admin templates
                'email',
                'podcast',
                'en',
                'system_admin',
                datetime.utcnow()
            )
            print("[SUCCESS] Successfully created admin_pitch_authority_v2 template")

        # 4. Verify the changes
        print("\n" + "=" * 80)
        print("VERIFICATION")
        print("=" * 80)

        # Count templates
        template_count = await conn.fetchval('''
            SELECT COUNT(*) FROM pitch_templates
            WHERE template_id LIKE 'ai_pitch_%' OR template_id LIKE 'admin_pitch_%'
        ''')

        # List all AI/admin templates
        templates = await conn.fetch('''
            SELECT template_id, tone, template_type
            FROM pitch_templates
            WHERE template_id LIKE 'ai_pitch_%' OR template_id LIKE 'admin_pitch_%'
            ORDER BY template_id
        ''')

        print(f"\nTotal AI/Admin templates: {template_count}")
        print("\nCurrent templates:")
        for t in templates:
            template_type = t['template_type'] or 'ai_pitch'
            print(f"  - {t['template_id']}: tone={t['tone']}, type={template_type}")

        print("\n[SUCCESS] Template management completed successfully!")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(manage_templates())