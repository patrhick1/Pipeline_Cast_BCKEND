#!/usr/bin/env python3
"""
Script to upgrade a user from free to paid_basic plan after Stripe payment.
This handles the complete upgrade process including:
1. Updating client profile plan type
2. Updating Stripe customer ID
3. Adjusting weekly match allowance
4. Updating subscription details

Usage:
    python upgrade_to_paid_basic.py                    # Interactive mode
    python upgrade_to_paid_basic.py <person_id> <stripe_customer_id> [campaign_id] [amount]

Examples:
    python upgrade_to_paid_basic.py 123 cus_ABC123DEF456
    python upgrade_to_paid_basic.py 123 cus_ABC123DEF456 campaign-uuid-here 299.99
"""

import asyncio
import logging
from datetime import datetime, timezone, timedelta
import sys
import os
import argparse
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Add the podcast_outreach directory to the Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.database.connection import init_db_pool, get_db_pool, close_db_pool
from podcast_outreach.database.queries import client_profiles as client_queries
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.logging_config import setup_logging, get_logger

# Setup logging
setup_logging()
logger = get_logger(__name__)

# Constants
NEW_PLAN_TYPE = 'paid_basic'
DEFAULT_AMOUNT = 299.99  # Basic plan price
BASIC_MATCH_ALLOWANCE = 200  # Basic plan gets 200 matches/week
DEFAULT_SUBSCRIPTION_DAYS = 30  # Monthly subscription


def parse_arguments():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Upgrade a user from free to paid_basic plan",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('person_id', type=int, nargs='?',
                       help='Person ID to upgrade')
    parser.add_argument('stripe_customer_id', type=str, nargs='?',
                       help='Stripe customer ID')
    parser.add_argument('campaign_id', type=str, nargs='?', default='',
                       help='Campaign ID to enable auto-discovery (optional)')
    parser.add_argument('amount', type=float, nargs='?', default=DEFAULT_AMOUNT,
                       help=f'Amount paid (default: ${DEFAULT_AMOUNT})')

    return parser.parse_args()


def get_interactive_input():
    """Get input interactively from the user."""
    print("\n" + "="*60)
    print("INTERACTIVE UPGRADE TO PAID BASIC")
    print("="*60)

    try:
        # Get person ID
        while True:
            person_id_str = input("\nEnter Person ID: ").strip()
            if person_id_str.isdigit():
                person_id = int(person_id_str)
                break
            print("Invalid input. Please enter a numeric Person ID.")

        # Get Stripe customer ID
        while True:
            stripe_customer_id = input("Enter Stripe Customer ID (e.g., cus_ABC123): ").strip()
            if stripe_customer_id and stripe_customer_id.startswith('cus_'):
                break
            print("Invalid input. Stripe Customer ID should start with 'cus_'")

        # Get optional campaign ID
        campaign_id = input("Enter Campaign ID (optional, press Enter to skip): ").strip()

        # Get amount
        amount_str = input(f"Enter amount paid (default ${DEFAULT_AMOUNT}): ").strip()
        if amount_str:
            try:
                amount = float(amount_str)
            except ValueError:
                print(f"Invalid amount. Using default ${DEFAULT_AMOUNT}")
                amount = DEFAULT_AMOUNT
        else:
            amount = DEFAULT_AMOUNT

        return person_id, stripe_customer_id, campaign_id, amount

    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user.")
        sys.exit(0)


async def get_user_info(person_id):
    """Get user and profile information."""
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        # Get person details
        person_query = """
        SELECT person_id, full_name, email, stripe_customer_id
        FROM people
        WHERE person_id = $1
        """
        person = await conn.fetchrow(person_query, person_id)

        if not person:
            return None, None

        # Get current client profile
        profile_query = """
        SELECT person_id, plan_type, weekly_match_allowance, current_weekly_matches,
               subscription_status, subscription_provider_id
        FROM client_profiles
        WHERE person_id = $1
        """
        profile = await conn.fetchrow(profile_query, person_id)

        return person, profile


async def upgrade_user_to_basic(person_id, stripe_customer_id, campaign_id, amount):
    """
    Upgrade user from free to paid_basic plan.
    """
    try:
        logger.info(f"Starting upgrade process for person_id: {person_id}")
        logger.info(f"New plan: {NEW_PLAN_TYPE} (${amount})")

        pool = await get_db_pool()

        # 1. Get current user and client profile info
        person, profile = await get_user_info(person_id)

        if not person:
            logger.error(f"Person with ID {person_id} not found!")
            return False

        if not profile:
            logger.error(f"Client profile for person_id {person_id} not found!")
            return False

        logger.info(f"Found user: {person['full_name']} ({person['email']})")
        logger.info(f"Current plan: {profile['plan_type']}")
        logger.info(f"Current weekly allowance: {profile['weekly_match_allowance']}")
        logger.info(f"Current weekly matches used: {profile['current_weekly_matches']}")

        # 2. Update Stripe customer ID in people table
        if person['stripe_customer_id'] != stripe_customer_id:
            logger.info(f"Updating Stripe customer ID from {person['stripe_customer_id']} to {stripe_customer_id}")

            async with pool.acquire() as conn:
                update_stripe_query = """
                UPDATE people
                SET stripe_customer_id = $2,
                    updated_at = CURRENT_TIMESTAMP
                WHERE person_id = $1
                RETURNING person_id
                """
                result = await conn.fetchrow(update_stripe_query, person_id, stripe_customer_id)
                if result:
                    logger.info("✓ Stripe customer ID updated")
                else:
                    logger.error("Failed to update Stripe customer ID")
                    return False

        # 3. Update client profile to paid_basic
        async with pool.acquire() as conn:
            # Calculate subscription end date (30 days from now for monthly basic plan)
            subscription_ends_at = datetime.now(timezone.utc) + timedelta(days=DEFAULT_SUBSCRIPTION_DAYS)

            update_profile_query = """
            UPDATE client_profiles
            SET
                plan_type = $2,
                weekly_match_allowance = $3,  -- Basic gets 200 matches/week
                subscription_status = 'active',
                subscription_provider_id = $4,  -- Store Stripe customer ID
                subscription_ends_at = $5,
                updated_at = CURRENT_TIMESTAMP
            WHERE person_id = $1
            RETURNING person_id, plan_type, weekly_match_allowance
            """

            result = await conn.fetchrow(
                update_profile_query,
                person_id,
                NEW_PLAN_TYPE,
                BASIC_MATCH_ALLOWANCE,
                stripe_customer_id,
                subscription_ends_at
            )

            if result:
                logger.info(f"✓ Client profile updated to {result['plan_type']}")
                logger.info(f"✓ Weekly match allowance set to {result['weekly_match_allowance']}")
                logger.info(f"✓ Subscription active until {subscription_ends_at.date()}")
            else:
                logger.error("Failed to update client profile")
                return False

        # 4. Log the subscription in subscription_history table (if it exists)
        try:
            async with pool.acquire() as conn:
                history_query = """
                INSERT INTO subscription_history
                (person_id, plan_type, action, amount, stripe_transaction_id, created_at)
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING id
                """

                history_result = await conn.fetchrow(
                    history_query,
                    person_id,
                    NEW_PLAN_TYPE,
                    'upgrade',
                    amount,
                    stripe_customer_id,
                    datetime.now(timezone.utc)
                )

                if history_result:
                    logger.info(f"✓ Subscription history recorded (ID: {history_result['id']})")
        except Exception as e:
            logger.warning(f"Could not log to subscription_history (table might not exist): {e}")

        # 5. Update campaign if needed (optional - enable auto-discovery for basic plan)
        if campaign_id:
            async with pool.acquire() as conn:
                campaign_query = """
                UPDATE campaigns
                SET auto_discovery_enabled = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE campaign_id = $1 AND person_id = $2
                RETURNING campaign_id, campaign_name
                """

                campaign_result = await conn.fetchrow(campaign_query, campaign_id, person_id)
                if campaign_result:
                    logger.info(f"✓ Campaign '{campaign_result['campaign_name']}' auto-discovery enabled")

        # 6. Display final status
        logger.info("\n" + "="*60)
        logger.info("UPGRADE SUCCESSFUL!")
        logger.info("="*60)

        async with pool.acquire() as conn:
            # Get updated profile
            final_query = """
            SELECT
                p.full_name,
                p.email,
                cp.plan_type,
                cp.weekly_match_allowance,
                cp.current_weekly_matches,
                cp.subscription_status,
                cp.subscription_ends_at
            FROM people p
            JOIN client_profiles cp ON p.person_id = cp.person_id
            WHERE p.person_id = $1
            """
            final_result = await conn.fetchrow(final_query, person_id)

            if final_result:
                logger.info(f"User: {final_result['full_name']} ({final_result['email']})")
                logger.info(f"Plan: {final_result['plan_type']} ✓")
                logger.info(f"Weekly Match Allowance: {final_result['weekly_match_allowance']} matches")
                logger.info(f"Current Week Usage: {final_result['current_weekly_matches']} matches")
                logger.info(f"Subscription Status: {final_result['subscription_status']}")
                logger.info(f"Subscription Ends: {final_result['subscription_ends_at'].date() if final_result['subscription_ends_at'] else 'N/A'}")
                logger.info(f"Stripe Customer ID: {stripe_customer_id}")

        return True

    except Exception as e:
        logger.error(f"Error during upgrade process: {e}", exc_info=True)
        return False


async def main():
    """Main function to run the upgrade."""
    try:
        # Parse arguments
        args = parse_arguments()

        # Get input either from args or interactively
        if args.person_id and args.stripe_customer_id:
            # Use command line arguments
            person_id = args.person_id
            stripe_customer_id = args.stripe_customer_id
            campaign_id = args.campaign_id
            amount = args.amount
        else:
            # Interactive mode
            person_id, stripe_customer_id, campaign_id, amount = get_interactive_input()

        # Initialize database connection pool
        logger.info("Initializing database connection...")
        await init_db_pool()

        # Show what we're about to do
        person, profile = await get_user_info(person_id)

        if not person:
            logger.error(f"Person with ID {person_id} not found!")
            sys.exit(1)

        print("\n" + "="*60)
        print("USER UPGRADE TO PAID BASIC")
        print("="*60)
        print(f"User: {person['full_name']} ({person['email']})")
        print(f"Current Plan: {profile['plan_type'] if profile else 'No profile found'}")
        print(f"Person ID: {person_id}")
        print(f"Campaign ID: {campaign_id or 'None'}")
        print(f"Stripe Customer ID: {stripe_customer_id}")
        print(f"New Plan: {NEW_PLAN_TYPE}")
        print(f"Amount Paid: ${amount}")
        print(f"Weekly Match Allowance: {BASIC_MATCH_ALLOWANCE} matches")
        print("="*60)

        confirm = input("\nAre you sure you want to upgrade this user? (yes/no): ")
        if confirm.lower() != 'yes':
            print("Upgrade cancelled.")
            sys.exit(0)

        # Run the upgrade
        success = await upgrade_user_to_basic(person_id, stripe_customer_id, campaign_id, amount)

        if success:
            logger.info("\n✅ Upgrade completed successfully!")
        else:
            logger.error("\n❌ Upgrade failed. Check the logs above for details.")
            sys.exit(1)

    except KeyboardInterrupt:
        logger.info("\n\nProcess interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        sys.exit(1)
    finally:
        # Clean up database connection
        logger.info("Closing database connection...")
        await close_db_pool()


if __name__ == "__main__":
    # Run the async main function
    asyncio.run(main())