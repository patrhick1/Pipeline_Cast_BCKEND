#!/usr/bin/env python3
"""
Script to create client accounts without email verification.
Includes creation of associated client profile with appropriate plan settings.
"""

import asyncio
import getpass
from datetime import datetime, timezone
from dotenv import load_dotenv
from passlib.context import CryptContext
import uuid

# Load environment variables
load_dotenv()

# Import database functions
from podcast_outreach.database.connection import init_db_pool, close_db_pool, get_db_pool
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.database.queries import campaigns as campaign_queries

# Password hashing context (same as used in the app)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Default password for new client accounts
DEFAULT_CLIENT_PASSWORD = "Welcome123!"

# Plan types and their match limits
PLAN_TYPES = {
    "1": {"type": "free", "limit": 50, "name": "Free Plan"},
    "2": {"type": "paid_basic", "limit": 200, "name": "Paid Basic Plan"},
    "3": {"type": "paid_premium", "limit": 500, "name": "Paid Premium Plan"}
}

async def create_client_account():
    """Create a client account with provided email and optional campaign."""

    # Get user input
    print("\n" + "=" * 60)
    print("CREATE CLIENT ACCOUNT")
    print("=" * 60)

    # Get email
    email = input("Enter client email address: ").strip().lower()
    if not email or '@' not in email:
        print("❌ Invalid email address")
        return False

    # Get full name
    full_name = input("Enter client full name: ").strip()
    if not full_name:
        print("❌ Full name is required")
        return False

    # Get company (optional)
    company_name = input("Enter company name (optional): ").strip()

    # Select plan type
    print("\nSelect plan type:")
    for key, plan in PLAN_TYPES.items():
        print(f"  {key}. {plan['name']} ({plan['limit']} matches/week)")

    plan_choice = input("Choose plan (1-3) [default: 1]: ").strip() or "1"

    if plan_choice not in PLAN_TYPES:
        print("❌ Invalid plan choice, using Free plan")
        plan_choice = "1"

    selected_plan = PLAN_TYPES[plan_choice]

    # Optional: Allow custom password or use default
    print(f"\nDefault password: {DEFAULT_CLIENT_PASSWORD}")
    use_custom = input("Use custom password? (y/N): ").strip().lower()

    if use_custom == 'y':
        password = getpass.getpass("Enter password (min 8 characters): ")
        if len(password) < 8:
            print("❌ Password must be at least 8 characters")
            return False
    else:
        password = DEFAULT_CLIENT_PASSWORD

    # Ask if they want to create a campaign
    create_campaign = input("\nCreate initial campaign for this client? (y/N): ").strip().lower()

    # Initialize database
    await init_db_pool()
    pool = await get_db_pool()

    try:
        async with pool.acquire() as conn:
            # Check if user already exists
            existing_user = await people_queries.get_person_by_email_from_db(email)

            if existing_user:
                print(f"\n❌ User with email {email} already exists!")
                print(f"   Current role: {existing_user.get('role')}")

                # Ask if they want to update to client role
                if existing_user.get('role') != 'client':
                    update_role = input(f"Update existing user to client role? (y/N): ").strip().lower()
                    if update_role == 'y':
                        # Update existing user to client role
                        update_data = {
                            "role": "client",
                            "dashboard_password_hash": pwd_context.hash(password),
                            "dashboard_username": email,
                            "email_verified": True,  # Mark as verified when updating to client
                            "email_verified_at": datetime.now(timezone.utc),  # Set verification timestamp
                            "onboarding_completed": True  # Mark onboarding as complete when updating to client
                        }
                        updated_person = await people_queries.update_person_in_db(
                            existing_user['person_id'],
                            update_data
                        )

                        if updated_person:
                            # Ensure client profile exists
                            await ensure_client_profile(updated_person['person_id'], selected_plan)
                            print(f"\n✅ Successfully updated user {email} to client role!")
                            print(f"   Person ID: {updated_person['person_id']}")
                            print(f"   Plan: {selected_plan['name']}")
                            return True
                        else:
                            print(f"❌ Failed to update user role")
                            return False
                return False

            # Hash the password
            hashed_password = pwd_context.hash(password)

            # Create new client user
            person_data = {
                "full_name": full_name,
                "email": email,
                "dashboard_username": email,
                "dashboard_password_hash": hashed_password,
                "role": "client",
                "email_verified": True,  # Skip email verification for manually created accounts
                "email_verified_at": datetime.now(timezone.utc),  # Set verification timestamp
                "onboarding_completed": True  # Skip onboarding for manually created accounts
                # created_at and updated_at have DEFAULT CURRENT_TIMESTAMP in database
            }

            # Insert into database
            new_person = await people_queries.create_person_in_db(person_data)

            if new_person:
                print(f"\n✅ Successfully created client account!")
                print(f"   Email: {email}")
                print(f"   Name: {full_name}")
                print(f"   Role: client")
                print(f"   Person ID: {new_person['person_id']}")
                print(f"   Plan: {selected_plan['name']}")
                print(f"   Password: {password if use_custom == 'y' else DEFAULT_CLIENT_PASSWORD}")

                # Create client profile
                client_profile = await ensure_client_profile(new_person['person_id'], selected_plan)

                if client_profile:
                    print(f"   Profile ID: {client_profile['client_profile_id']}")
                    print(f"   Weekly Match Limit: {selected_plan['limit']}")

                # Create campaign if requested
                if create_campaign == 'y':
                    campaign_id = await create_initial_campaign(new_person['person_id'], full_name, company_name)
                    if campaign_id:
                        print(f"   Campaign ID: {campaign_id}")

                print(f"\n📝 Note: Please ask the client to change their password after first login")
                return True
            else:
                print(f"❌ Failed to create client account")
                return False

    except Exception as e:
        print(f"❌ Error creating client account: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await close_db_pool()

async def ensure_client_profile(person_id, selected_plan):
    """Create or update client profile with appropriate plan settings."""
    try:
        # Check if profile exists
        existing_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)

        if existing_profile:
            # Update existing profile's plan type
            updated = await client_profile_queries.update_client_plan_type(person_id, selected_plan['type'])
            if updated:
                # Get the updated profile
                return await client_profile_queries.get_client_profile_by_person_id(person_id)
            return existing_profile
        else:
            # Create new profile with notifications disabled for manually created accounts
            # This prevents sending notifications to clients before they're properly onboarded
            new_profile = await client_profile_queries.create_client_profile(
                person_id,
                selected_plan['type'],
                match_notification_enabled=False  # Disable notifications for manually created accounts
            )
            return new_profile

    except Exception as e:
        print(f"⚠️ Warning: Could not create client profile: {e}")
        return None

async def create_initial_campaign(person_id, client_name, company_name=None):
    """Create an initial campaign for the new client."""
    try:
        campaign_name = input("Enter campaign name: ").strip()
        if not campaign_name:
            campaign_name = f"{client_name}'s Campaign"

        campaign_bio = input("Enter brief bio/description (optional): ").strip()

        # Create campaign
        campaign_data = {
            "campaign_id": str(uuid.uuid4()),
            "person_id": person_id,
            "campaign_name": campaign_name,
            "campaign_type": "targetted media campaign",
            "campaign_bio": campaign_bio or f"Campaign for {client_name}",
            "auto_discovery_enabled": True,
            "auto_discovery_status": "pending"
            # created_at has DEFAULT CURRENT_TIMESTAMP in database
        }

        new_campaign = await campaign_queries.create_campaign_in_db(campaign_data)

        if new_campaign:
            print(f"\n✅ Created campaign: {campaign_name}")
            return new_campaign['campaign_id']
        else:
            print(f"⚠️ Could not create campaign")
            return None

    except Exception as e:
        print(f"⚠️ Warning: Could not create campaign: {e}")
        return None

async def main():
    """Main function to run the client account creation."""
    success = await create_client_account()

    if success:
        # Option to create another account
        create_another = input("\nCreate another client account? (y/N): ").strip().lower()
        if create_another == 'y':
            await main()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user")
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")