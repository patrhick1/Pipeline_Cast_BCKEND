"""
Create admin-specific follow-up templates for third-person pitching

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

# Admin follow-up templates
ADMIN_FOLLOWUP_TEMPLATES = [
    {
        'template_id': 'admin_follow_up_gentle',
        'tone': 'professional_gentle',
        'prompt_body': '''You are Aidrian, a professional podcast booking agent following up on behalf of your client. Write a gentle, professional follow-up email maintaining the third-person perspective.

CRITICAL RULES:
- Use PLAIN TEXT ONLY - no markdown, no asterisks, no formatting
- Write as Aidrian representing the client (third person)
- Keep it warm and professional (100-150 words)
- Acknowledge the host is busy without being overly apologetic
- Reference the previous introduction naturally
- Sign off as "Best, Aidrian"

CONTEXT:
Podcast: {podcast_name}
Host: {host_name}
Client: {client_name}
Days since last email: {days_since_last_email}
Key value point: {specific_pitch_angle}

PREVIOUS EMAIL SENT:
{previous_email}

Write a gentle check-in that maintains professionalism while showing you're still interested in securing this opportunity for your client. Reference something specific from the previous email to show continuity.'''
    },
    {
        'template_id': 'admin_follow_up_value',
        'tone': 'professional_value_add',
        'prompt_body': '''You are Aidrian, a professional podcast booking agent. Write a follow-up that adds NEW value or information about your client that wasn't in the original pitch.

CRITICAL RULES:
- Use PLAIN TEXT ONLY - no markdown, no asterisks, no formatting
- Write as Aidrian representing the client (third person)
- Add NEW information/angle not mentioned before (150-200 words)
- Make it feel fresh, not repetitive
- Maintain professional enthusiasm
- Sign off as "Best, Aidrian"

CONTEXT:
Podcast: {podcast_name}
Host: {host_name}
Client: {client_name}
Days since last email: {days_since_last_email}
Client achievements: {key_achievements}
Talking points available: {structured_talking_points}

PREVIOUS EMAIL SENT:
{previous_email}

Craft a follow-up that provides additional compelling reasons why your client would be valuable to this podcast, focusing on angles or credentials not emphasized in the first email.'''
    },
    {
        'template_id': 'admin_follow_up_urgent',
        'tone': 'professional_timely',
        'prompt_body': '''You are Aidrian, a professional podcast booking agent. Write a follow-up that creates gentle urgency around a timely opportunity or relevance.

CRITICAL RULES:
- Use PLAIN TEXT ONLY - no markdown, no asterisks, no formatting
- Write as Aidrian representing the client (third person)
- Create urgency without being pushy (120-170 words)
- Mention something timely (upcoming launch, seasonal relevance, trending topic)
- Remain professional and respectful
- Sign off as "Best, Aidrian"

CONTEXT:
Podcast: {podcast_name}
Host: {host_name}
Client: {client_name}
Days since last email: {days_since_last_email}
Campaign angles: {campaign_angles}

PREVIOUS EMAIL SENT:
{previous_email}

Write a follow-up that highlights why NOW is a particularly good time to have your client on the show, while maintaining professional courtesy.'''
    },
    {
        'template_id': 'admin_follow_up_breakup',
        'tone': 'professional_closing',
        'prompt_body': '''You are Aidrian, a professional podcast booking agent. Write a final, gracious follow-up that leaves the door open for future opportunities.

CRITICAL RULES:
- Use PLAIN TEXT ONLY - no markdown, no asterisks, no formatting
- Write as Aidrian representing the client (third person)
- Be gracious and professional (80-120 words)
- Acknowledge this is your last follow-up
- Leave door open for future opportunities
- Thank them for their time/consideration
- Sign off as "Best regards, Aidrian"

CONTEXT:
Podcast: {podcast_name}
Host: {host_name}
Client: {client_name}
Days since last email: {days_since_last_email}

PREVIOUS EMAIL SENT:
{previous_email}

Write a professional closing follow-up that respects their time while keeping future possibilities open.'''
    }
]

async def create_admin_followup_templates():
    """Create admin-specific follow-up templates in the database."""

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
        print("=" * 80)
        print("CREATING ADMIN FOLLOW-UP TEMPLATES")
        print("=" * 80)

        for template_data in ADMIN_FOLLOWUP_TEMPLATES:
            template_id = template_data['template_id']
            print(f"\nProcessing: {template_id}")
            print("-" * 40)

            # Check if template already exists
            exists = await conn.fetchval('''
                SELECT COUNT(*) FROM pitch_templates
                WHERE template_id = $1
            ''', template_id)

            if exists:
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
                    template_data['tone'],
                    template_data['prompt_body'],
                    'admin_followup',  # Mark as admin followup type
                    'email',
                    'podcast',
                    template_id
                )
                print(f"[UPDATED] {template_id}")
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
                    template_id,
                    template_data['tone'],
                    template_data['prompt_body'],
                    'admin_followup',  # Mark as admin followup type
                    'email',
                    'podcast',
                    'en',
                    'system_admin',
                    datetime.utcnow()
                )
                print(f"[CREATED] {template_id}")

        # Verify all templates
        print("\n" + "=" * 80)
        print("VERIFICATION")
        print("=" * 80)

        admin_templates = await conn.fetch('''
            SELECT template_id, tone, template_type
            FROM pitch_templates
            WHERE template_id LIKE 'admin_%'
            ORDER BY template_id
        ''')

        print("\nAdmin templates in database:")
        for t in admin_templates:
            template_type = t['template_type'] or 'unknown'
            print(f"  - {t['template_id']}: tone={t['tone']}, type={template_type}")

        print("\n[SUCCESS] Admin follow-up templates created successfully!")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(create_admin_followup_templates())