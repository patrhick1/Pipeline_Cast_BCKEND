#!/usr/bin/env python3
"""
Script to create staff role accounts without email verification.
Staff users will be prompted to change password on first login.
"""

import asyncio
import getpass
from datetime import datetime
from dotenv import load_dotenv
from passlib.context import CryptContext
import uuid

# Load environment variables
load_dotenv()

# Import database functions
from podcast_outreach.database.connection import init_db_pool, close_db_pool, get_db_pool
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries

# Password hashing context (same as used in the app)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Default password for new staff accounts
DEFAULT_STAFF_PASSWORD = "ChangeMe123!"

async def create_staff_account():
    """Create a staff account with provided email and default password."""

    # Get user input
    print("\n" + "=" * 60)
    print("CREATE STAFF ACCOUNT")
    print("=" * 60)

    # Get email
    email = input("Enter staff email address: ").strip().lower()
    if not email or '@' not in email:
        print("❌ Invalid email address")
        return False

    # Get full name
    full_name = input("Enter staff full name: ").strip()
    if not full_name:
        print("❌ Full name is required")
        return False

    # Optional: Allow custom password or use default
    print(f"\nDefault password: {DEFAULT_STAFF_PASSWORD}")
    use_custom = input("Use custom password? (y/N): ").strip().lower()

    if use_custom == 'y':
        password = getpass.getpass("Enter password (min 8 characters): ")
        if len(password) < 8:
            print("❌ Password must be at least 8 characters")
            return False
    else:
        password = DEFAULT_STAFF_PASSWORD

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

                # Ask if they want to update to staff role
                if existing_user.get('role') != 'staff':
                    update_role = input(f"Update existing user to staff role? (y/N): ").strip().lower()
                    if update_role == 'y':
                        # Update existing user to staff role
                        update_data = {
                            "role": "staff",
                            "dashboard_password_hash": pwd_context.hash(password),
                            "dashboard_username": email
                        }
                        updated_person = await people_queries.update_person_in_db(
                            existing_user['person_id'],
                            update_data
                        )
                        if updated_person:
                            print(f"\n✅ Successfully updated user {email} to staff role!")
                            print(f"   Person ID: {updated_person['person_id']}")
                            return True
                        else:
                            print(f"❌ Failed to update user role")
                            return False
                return False

            # Hash the password
            hashed_password = pwd_context.hash(password)

            # Create new staff user
            person_data = {
                "full_name": full_name,
                "email": email,
                "dashboard_username": email,
                "dashboard_password_hash": hashed_password,
                "role": "staff"
                # created_at and updated_at have DEFAULT CURRENT_TIMESTAMP in database
            }

            # Insert into database
            new_person = await people_queries.create_person_in_db(person_data)

            if new_person:
                print(f"\n✅ Successfully created staff account!")
                print(f"   Email: {email}")
                print(f"   Name: {full_name}")
                print(f"   Role: staff")
                print(f"   Person ID: {new_person['person_id']}")
                print(f"   Password: {password if use_custom == 'y' else DEFAULT_STAFF_PASSWORD}")
                print(f"\n📝 Note: Please ask the user to change their password after first login")
                return True
            else:
                print(f"❌ Failed to create staff account")
                return False

    except Exception as e:
        print(f"❌ Error creating staff account: {e}")
        return False
    finally:
        await close_db_pool()

async def main():
    """Main function to run the staff account creation."""
    success = await create_staff_account()

    if success:
        # Option to create another account
        create_another = input("\nCreate another staff account? (y/N): ").strip().lower()
        if create_another == 'y':
            await main()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user")
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")