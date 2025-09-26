"""
Standalone script to manage admin pitch template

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

        print(f"Found template: {authority_template.get('name', authority_template.get('template_id'))}")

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
            print("✓ Successfully deleted ai_pitch_quick_v2 template")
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
- Areas of Expertise: {areas_of_expertise}
- Why They Want to Be on Podcasts: {why_podcasts}
- Key Topics They Can Discuss: {key_topics}
- Unique Angles: {unique_angles}
- Availability: {availability_timeline}

Podcast Information:
- Podcast Name: {podcast_name}
- Host Name: {host_names}
- Podcast Description: {podcast_description}
- Recent Episodes: {recent_episodes}
- Episode Analyzed: {episode_notes}

CRITICAL INSTRUCTIONS:
1. Write from Aidrian's perspective as a third party representing the client
2. Use "I'd like to introduce you to [client name]" or similar phrasing
3. Reference specific recent episode content to show you've done research
4. Explain why this client would be perfect for this specific podcast
5. Present the client's credentials and expertise in third person
6. Include 2-3 specific topics the client can discuss with clear value props
7. Maintain professional authority while being personable
8. Keep between 250-350 words
9. Sign off as "Best, Aidrian"

TONE: Professional, authoritative, but warm. You're a trusted advisor making a high-value introduction.

FORMAT:
- Start with a personal connection to recent episode content
- Introduce the client and why they're relevant to this show
- Present credentials and social proof
- Offer specific valuable topics
- Clear call to action
- Professional sign-off as Aidrian

Write the pitch email now:'''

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
                    name = $1,
                    tone = $2,
                    prompt_body = $3,
                    subject_line_template = $4,
                    template_type = $5
                WHERE template_id = $6
            ''',
                'Admin Authority Pitch (3rd Person)',
                'authoritative_third_person',
                admin_prompt_body,
                authority_template.get('subject_line_template', ''),  # Keep same subject line structure
                'admin',
                'admin_pitch_authority_v2'
            )
            print("✓ Successfully updated existing admin_pitch_authority_v2 template")
        else:
            # Insert new - check which columns exist
            columns_check = await conn.fetchrow('''
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'pitch_templates'
                AND column_name = 'is_admin_template'
            ''')

            if columns_check:
                # Column exists
                await conn.execute('''
                    INSERT INTO pitch_templates (
                        template_id,
                        template_name,
                        tone,
                        prompt_body,
                        subject_line_template,
                        template_type,
                        is_admin_template,
                        created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ''',
                    'admin_pitch_authority_v2',
                    'Admin Authority Pitch (3rd Person)',
                    'authoritative_third_person',
                    admin_prompt_body,
                    authority_template['subject_line_template'],
                    'admin',
                    True,
                    datetime.utcnow()
                )
            else:
                # Column doesn't exist
                await conn.execute('''
                    INSERT INTO pitch_templates (
                        template_id,
                        template_name,
                        tone,
                        prompt_body,
                        subject_line_template,
                        template_type,
                        created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                ''',
                    'admin_pitch_authority_v2',
                    'Admin Authority Pitch (3rd Person)',
                    'authoritative_third_person',
                    admin_prompt_body,
                    authority_template['subject_line_template'],
                    'admin',
                    datetime.utcnow()
                )
            print("✓ Successfully created admin_pitch_authority_v2 template")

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
            SELECT template_id, template_name, tone
            FROM pitch_templates
            WHERE template_id LIKE 'ai_pitch_%' OR template_id LIKE 'admin_pitch_%'
            ORDER BY template_id
        ''')

        print(f"\nTotal AI/Admin templates: {template_count}")
        print("\nCurrent templates:")
        for t in templates:
            print(f"  - {t['template_id']}: {t['template_name']} (tone: {t['tone']})")

        print("\n✓ Template management completed successfully!")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(manage_templates())