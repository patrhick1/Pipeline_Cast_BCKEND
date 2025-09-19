#!/usr/bin/env python3
"""
Script to upgrade a user from free to paid_premium plan after Stripe payment.
This handles the complete upgrade process including:
1. Updating client profile plan type
2. Updating Stripe customer ID
3. Adjusting weekly match allowance
4. Updating subscription details
"""

import asyncio
import logging
from datetime import datetime, timezone, timedelta
import sys
import os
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

# User details from Stripe payment
PERSON_ID = 320
CAMPAIGN_ID = 'dbe2f2a9-bed7-4175-ad72-34f608bf7b4b'
STRIPE_CUSTOMER_ID = 'cus_T4EbzxYaKSt9EU'
NEW_PLAN_TYPE = 'paid_premium'
AMOUNT_PAID = 799.99


async def upgrade_user_to_premium():
    """
    Upgrade user from free to paid_premium plan.
    """
    try:
        logger.info(f"Starting upgrade process for person_id: {PERSON_ID}")
        logger.info(f"New plan: {NEW_PLAN_TYPE} (${AMOUNT_PAID})")

        pool = await get_db_pool()

        # 1. Get current user and client profile info
        async with pool.acquire() as conn:
            # Get person details
            person_query = """
            SELECT person_id, full_name, email, stripe_customer_id
            FROM people
            WHERE person_id = $1
            """
            person = await conn.fetchrow(person_query, PERSON_ID)

            if not person:
                logger.error(f"Person with ID {PERSON_ID} not found!")
                return False

            logger.info(f"Found user: {person['full_name']} ({person['email']})")

            # Get current client profile
            profile_query = """
            SELECT person_id, plan_type, weekly_match_allowance, current_weekly_matches,
                   subscription_status, subscription_provider_id
            FROM client_profiles
            WHERE person_id = $1
            """
            profile = await conn.fetchrow(profile_query, PERSON_ID)

            if not profile:
                logger.error(f"Client profile for person_id {PERSON_ID} not found!")
                return False

            logger.info(f"Current plan: {profile['plan_type']}")
            logger.info(f"Current weekly allowance: {profile['weekly_match_allowance']}")
            logger.info(f"Current weekly matches used: {profile['current_weekly_matches']}")

        # 2. Update Stripe customer ID in people table
        if person['stripe_customer_id'] != STRIPE_CUSTOMER_ID:
            logger.info(f"Updating Stripe customer ID from {person['stripe_customer_id']} to {STRIPE_CUSTOMER_ID}")

            async with pool.acquire() as conn:
                update_stripe_query = """
                UPDATE people
                SET stripe_customer_id = $2,
                    updated_at = CURRENT_TIMESTAMP
                WHERE person_id = $1
                RETURNING person_id
                """
                result = await conn.fetchrow(update_stripe_query, PERSON_ID, STRIPE_CUSTOMER_ID)
                if result:
                    logger.info("✓ Stripe customer ID updated")
                else:
                    logger.error("Failed to update Stripe customer ID")
                    return False

        # 3. Update client profile to paid_premium
        async with pool.acquire() as conn:
            # Calculate subscription end date (1 year from now for annual plan)
            subscription_ends_at = datetime.now(timezone.utc) + timedelta(days=365)

            update_profile_query = """
            UPDATE client_profiles
            SET
                plan_type = $2,
                weekly_match_allowance = 500,  -- Premium gets 500 matches/week
                subscription_status = 'active',
                subscription_provider_id = $3,  -- Store Stripe customer ID
                subscription_ends_at = $4,
                updated_at = CURRENT_TIMESTAMP
            WHERE person_id = $1
            RETURNING person_id, plan_type, weekly_match_allowance
            """

            result = await conn.fetchrow(
                update_profile_query,
                PERSON_ID,
                NEW_PLAN_TYPE,
                STRIPE_CUSTOMER_ID,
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
                    PERSON_ID,
                    NEW_PLAN_TYPE,
                    'upgrade',
                    AMOUNT_PAID,
                    STRIPE_CUSTOMER_ID,
                    datetime.now(timezone.utc)
                )

                if history_result:
                    logger.info(f"✓ Subscription history recorded (ID: {history_result['id']})")
        except Exception as e:
            logger.warning(f"Could not log to subscription_history (table might not exist): {e}")

        # 5. Update campaign if needed (optional - enable auto-discovery)
        if CAMPAIGN_ID:
            async with pool.acquire() as conn:
                campaign_query = """
                UPDATE campaigns
                SET auto_discovery_enabled = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE campaign_id = $1 AND person_id = $2
                RETURNING campaign_id, campaign_name
                """

                campaign_result = await conn.fetchrow(campaign_query, CAMPAIGN_ID, PERSON_ID)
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
            final_result = await conn.fetchrow(final_query, PERSON_ID)

            if final_result:
                logger.info(f"User: {final_result['full_name']} ({final_result['email']})")
                logger.info(f"Plan: {final_result['plan_type']} ✓")
                logger.info(f"Weekly Match Allowance: {final_result['weekly_match_allowance']} matches")
                logger.info(f"Current Week Usage: {final_result['current_weekly_matches']} matches")
                logger.info(f"Subscription Status: {final_result['subscription_status']}")
                logger.info(f"Subscription Ends: {final_result['subscription_ends_at'].date() if final_result['subscription_ends_at'] else 'N/A'}")
                logger.info(f"Stripe Customer ID: {STRIPE_CUSTOMER_ID}")

        return True

    except Exception as e:
        logger.error(f"Error during upgrade process: {e}", exc_info=True)
        return False


async def main():
    """Main function to run the upgrade."""
    try:
        # Initialize database connection pool
        logger.info("Initializing database connection...")
        await init_db_pool()

        # Run the upgrade
        success = await upgrade_user_to_premium()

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
    # Confirmation prompt
    print("\n" + "="*60)
    print("USER UPGRADE TO PAID PREMIUM")
    print("="*60)
    print(f"Person ID: {PERSON_ID}")
    print(f"Campaign ID: {CAMPAIGN_ID}")
    print(f"Stripe Customer ID: {STRIPE_CUSTOMER_ID}")
    print(f"New Plan: {NEW_PLAN_TYPE}")
    print(f"Amount Paid: ${AMOUNT_PAID}")
    print("="*60)

    confirm = input("\nAre you sure you want to upgrade this user? (yes/no): ")
    if confirm.lower() != 'yes':
        print("Upgrade cancelled.")
        sys.exit(0)

    # Run the async main function
    asyncio.run(main())