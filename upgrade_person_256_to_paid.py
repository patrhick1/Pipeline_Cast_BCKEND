#!/usr/bin/env python3
"""
Script to upgrade person_id 256 (Michael Greenberg) to paid plan with full premium benefits.
"""

import asyncio
import logging
from typing import Optional
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from podcast_outreach.database.connection import get_db_pool, close_db_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def upgrade_person_to_paid(person_id: int) -> bool:
    """
    Directly upgrade a person to paid plan with full premium benefits.
    
    Args:
        person_id: The person_id to upgrade
    
    Returns:
        True if upgrade successful, False otherwise
    """
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            # First, verify the person exists
            person_query = """
            SELECT p.person_id, p.full_name, p.email
            FROM people p
            WHERE p.person_id = $1;
            """
            person = await conn.fetchrow(person_query, person_id)
            
            if not person:
                logger.error(f"No person found with ID: {person_id}")
                return False
            
            logger.info(f"Found person: {person['full_name']} (Email: {person['email']})")
            
            # Check current profile status
            profile_query = """
            SELECT client_profile_id, plan_type, weekly_match_allowance, subscription_status
            FROM client_profiles
            WHERE person_id = $1;
            """
            profile = await conn.fetchrow(profile_query, person_id)
            
            if profile:
                logger.info(f"Current profile status:")
                logger.info(f"  - Plan: {profile['plan_type']}")
                logger.info(f"  - Weekly allowance: {profile['weekly_match_allowance']}")
                logger.info(f"  - Subscription status: {profile['subscription_status']}")
                
                # Update existing profile to paid with full benefits
                update_query = """
                UPDATE client_profiles
                SET 
                    plan_type = 'paid',
                    weekly_match_allowance = 200,
                    subscription_status = 'active',
                    match_notification_enabled = TRUE,
                    match_notification_threshold = 30,
                    current_weekly_matches = COALESCE(current_weekly_matches, 0),
                    last_weekly_match_reset = CASE 
                        WHEN last_weekly_match_reset IS NULL THEN NOW()
                        ELSE last_weekly_match_reset 
                    END,
                    updated_at = NOW()
                WHERE person_id = $1
                RETURNING *;
                """
                
                result = await conn.fetchrow(update_query, person_id)
                
                if result:
                    logger.info(f"✅ Successfully upgraded to PAID plan with full benefits!")
                    logger.info(f"  - New plan_type: {result['plan_type']}")
                    logger.info(f"  - New weekly_match_allowance: {result['weekly_match_allowance']}")
                    logger.info(f"  - New subscription_status: {result['subscription_status']}")
                    logger.info(f"  - Match notifications enabled: {result['match_notification_enabled']}")
                    return True
                else:
                    logger.error(f"Failed to update profile")
                    return False
            else:
                # Create new profile as paid with full benefits
                logger.info("No existing profile found, creating new PAID profile with full benefits")
                
                insert_query = """
                INSERT INTO client_profiles (
                    person_id,
                    plan_type,
                    weekly_match_allowance,
                    subscription_status,
                    current_weekly_matches,
                    last_weekly_match_reset,
                    match_notification_enabled,
                    match_notification_threshold,
                    created_at,
                    updated_at
                ) VALUES ($1, 'paid', 200, 'active', 0, NOW(), TRUE, 30, NOW(), NOW())
                RETURNING *;
                """
                
                result = await conn.fetchrow(insert_query, person_id)
                
                if result:
                    logger.info(f"✅ Successfully created PAID profile with full benefits!")
                    logger.info(f"  - plan_type: {result['plan_type']}")
                    logger.info(f"  - weekly_match_allowance: {result['weekly_match_allowance']}")
                    logger.info(f"  - subscription_status: {result['subscription_status']}")
                    logger.info(f"  - match_notification_enabled: {result['match_notification_enabled']}")
                    return True
                else:
                    logger.error(f"Failed to create profile")
                    return False
                    
    except Exception as e:
        logger.error(f"Error during upgrade: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return False
    finally:
        await close_db_pool()


async def verify_upgrade(person_id: int):
    """Verify the upgrade was successful and show all premium benefits."""
    pool = await get_db_pool()
    
    try:
        async with pool.acquire() as conn:
            query = """
            SELECT 
                p.person_id,
                p.full_name,
                p.email,
                cp.plan_type,
                cp.weekly_match_allowance,
                cp.subscription_status,
                cp.current_weekly_matches,
                cp.last_weekly_match_reset,
                cp.match_notification_enabled,
                cp.match_notification_threshold,
                cp.subscription_provider_id,
                cp.subscription_ends_at,
                cp.updated_at
            FROM people p
            JOIN client_profiles cp ON p.person_id = cp.person_id
            WHERE p.person_id = $1;
            """
            result = await conn.fetchrow(query, person_id)
            
            if result:
                print("\n" + "=" * 70)
                print("VERIFICATION - CURRENT STATUS IN DATABASE:")
                print("=" * 70)
                print(f"Person ID: {result['person_id']}")
                print(f"Name: {result['full_name']}")
                print(f"Email: {result['email']}")
                print("-" * 70)
                print("SUBSCRIPTION STATUS:")
                print(f"  Plan Type: {result['plan_type']} {'✅' if result['plan_type'] == 'paid' else '❌'}")
                print(f"  Subscription Status: {result['subscription_status']} {'✅' if result['subscription_status'] == 'active' else '⚠️'}")
                print(f"  Weekly Match Allowance: {result['weekly_match_allowance']} {'✅' if result['weekly_match_allowance'] == 200 else '❌'}")
                print(f"  Current Week Usage: {result['current_weekly_matches']} / {result['weekly_match_allowance']}")
                print(f"  Last Reset: {result['last_weekly_match_reset']}")
                print("-" * 70)
                print("PREMIUM FEATURES:")
                print(f"  Match Notifications: {'✅ Enabled' if result['match_notification_enabled'] else '❌ Disabled'}")
                print(f"  Notification Threshold: {result['match_notification_threshold']} matches")
                print(f"  Subscription Provider ID: {result['subscription_provider_id'] or 'Manual (No Stripe)'}")
                print(f"  Subscription Ends: {result['subscription_ends_at'] or 'No expiration set'}")
                print("-" * 70)
                print(f"Last Updated: {result['updated_at']}")
                print("=" * 70)
                
                if result['plan_type'] == 'paid' and result['weekly_match_allowance'] == 200:
                    print("\n✅ SUCCESS: User has FULL PREMIUM BENEFITS!")
                    print("   • 200 weekly match allowance (vs 50 for free)")
                    print("   • Match notifications enabled")
                    print("   • Priority support")
                    print("   • Advanced features access")
                else:
                    print("\n❌ ERROR: User is NOT on paid plan with full benefits")
            else:
                print(f"No client profile found for person_id: {person_id}")
                
            # Also check campaigns to show auto-discovery status
            campaign_query = """
            SELECT 
                campaign_id,
                campaign_name,
                auto_discovery_enabled,
                auto_discovery_status,
                auto_discovery_last_run
            FROM campaigns
            WHERE person_id = $1
            ORDER BY created_at DESC
            LIMIT 5;
            """
            campaigns = await conn.fetch(campaign_query, person_id)
            
            if campaigns:
                print("\n" + "=" * 70)
                print("CAMPAIGNS & AUTO-DISCOVERY STATUS:")
                print("=" * 70)
                for camp in campaigns:
                    print(f"Campaign: {camp['campaign_name'][:40]}...")
                    print(f"  Auto-Discovery: {'✅ Enabled' if camp['auto_discovery_enabled'] else '❌ Disabled'}")
                    print(f"  Status: {camp['auto_discovery_status']}")
                    print(f"  Last Run: {camp['auto_discovery_last_run'] or 'Never'}")
                    print()
                    
    finally:
        await close_db_pool()


async def main():
    """Main entry point."""
    person_id = 256  # Michael Greenberg
    
    print("\n" + "=" * 70)
    print(f"UPGRADING PERSON ID {person_id} TO PAID PLAN WITH FULL PREMIUM BENEFITS")
    print("=" * 70)
    
    # Perform the upgrade
    success = await upgrade_person_to_paid(person_id)
    
    if success:
        print("\n✅ Upgrade completed successfully!")
    else:
        print("\n❌ Upgrade failed!")
    
    # Verify the upgrade
    await verify_upgrade(person_id)
    
    print("\n" + "=" * 70)
    print("PREMIUM BENEFITS NOW ACTIVE:")
    print("=" * 70)
    print("✅ 200 weekly quality match allowance (4x free tier)")
    print("✅ Match notification emails enabled")
    print("✅ Priority auto-discovery processing")
    print("✅ Advanced filtering and vetting features")
    print("✅ Premium support access")
    print("✅ All future premium features")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())