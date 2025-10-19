"""
Service to handle subscription expiration checks and downgrades.
Automatically downgrades expired subscriptions from paid to free plans.
"""

import os
import asyncpg
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)

class SubscriptionExpirationService:
    """Service for managing subscription expirations and plan downgrades."""
    
    @staticmethod
    async def get_db_pool():
        """Create a connection pool to the database."""
        return await asyncpg.create_pool(
            host=os.getenv('PGHOST'),
            port=os.getenv('PGPORT'),
            user=os.getenv('PGUSER'),
            password=os.getenv('PGPASSWORD'),
            database=os.getenv('PGDATABASE'),
            min_size=1,
            max_size=5
        )
    
    @staticmethod
    async def check_and_process_expired_subscriptions() -> Dict[str, Any]:
        """
        Check for expired subscriptions and downgrade them to free plan.
        
        Returns:
            Dict containing processing results and statistics
        """
        pool = await SubscriptionExpirationService.get_db_pool()
        processed_count = 0
        error_count = 0
        processed_users = []
        
        try:
            async with pool.acquire() as conn:
                # Find all subscriptions that should be downgraded
                expired_subscriptions = await SubscriptionExpirationService._find_expired_subscriptions(conn)
                
                if not expired_subscriptions:
                    logger.info("No expired subscriptions found.")
                    return {
                        "processed": 0,
                        "errors": 0,
                        "users": []
                    }
                
                logger.info(f"Found {len(expired_subscriptions)} expired subscription(s) to process.")
                
                # Process each expired subscription
                for subscription in expired_subscriptions:
                    try:
                        success = await SubscriptionExpirationService._downgrade_subscription(
                            conn, subscription
                        )
                        if success:
                            processed_count += 1
                            processed_users.append(subscription['email'])
                            logger.info(f"Successfully downgraded {subscription['email']} to free plan")
                    except Exception as e:
                        error_count += 1
                        logger.error(f"Error processing subscription for {subscription['email']}: {e}")
                
                logger.info(f"Subscription expiration check completed. Processed: {processed_count}, Errors: {error_count}")
                
        except Exception as e:
            logger.error(f"Error in subscription expiration check: {e}")
            raise
        finally:
            await pool.close()
        
        return {
            "processed": processed_count,
            "errors": error_count,
            "users": processed_users
        }
    
    @staticmethod
    async def _find_expired_subscriptions(conn: asyncpg.Connection) -> List[Dict[str, Any]]:
        """
        Find all subscriptions that have expired and need to be downgraded.
        
        Criteria:
        1. Plan is not 'free' 
        2. Either subscription_ends_at has passed OR
           cancel_at_period_end is true and current_period_end has passed
        """
        query = """
            SELECT DISTINCT
                cp.client_profile_id,
                cp.person_id,
                cp.subscription_provider_id,
                cp.subscription_ends_at,
                cp.plan_type,
                cp.subscription_status,
                p.email,
                p.full_name,
                sh.cancel_at_period_end,
                sh.current_period_end,
                sh.stripe_subscription_id
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            LEFT JOIN subscription_history sh ON
                sh.stripe_subscription_id = cp.subscription_provider_id
                AND sh.id = (
                    SELECT id FROM subscription_history
                    WHERE stripe_subscription_id = cp.subscription_provider_id
                    ORDER BY updated_at DESC LIMIT 1
                )
            WHERE
                cp.plan_type != 'free'
                AND cp.payment_model = 'subscription'  -- CRITICAL: Only subscription clients, NOT performance packages
                AND (
                    -- Subscription has ended based on subscription_ends_at
                    (cp.subscription_ends_at IS NOT NULL AND cp.subscription_ends_at < NOW())
                    OR
                    -- Subscription set to cancel at period end and period has passed
                    (sh.cancel_at_period_end = TRUE AND sh.current_period_end < NOW())
                    OR
                    -- Subscription status is already 'canceled' but plan hasn't been downgraded
                    (cp.subscription_status = 'canceled' AND cp.plan_type != 'free')
                )
        """
        
        rows = await conn.fetch(query)
        return [dict(row) for row in rows]
    
    @staticmethod
    async def _downgrade_subscription(
        conn: asyncpg.Connection, 
        subscription: Dict[str, Any]
    ) -> bool:
        """
        Downgrade a single subscription to free plan.
        
        Args:
            conn: Database connection
            subscription: Subscription data dictionary
            
        Returns:
            True if successful, False otherwise
        """
        try:
            client_profile_id = subscription['client_profile_id']
            subscription_id = subscription['subscription_provider_id']
            email = subscription['email']
            current_plan = subscription['plan_type']
            
            logger.info(f"Processing expired subscription for {email}")
            logger.info(f"  Current plan: {current_plan}")
            logger.info(f"  Subscription ID: {subscription_id}")
            
            # Start transaction
            async with conn.transaction():
                # Update client profile to free plan
                await conn.execute("""
                    UPDATE client_profiles 
                    SET 
                        plan_type = 'free',
                        subscription_status = 'expired',
                        subscription_provider_id = NULL,
                        subscription_ends_at = NULL,
                        weekly_match_allowance = 50,
                        updated_at = NOW()
                    WHERE client_profile_id = $1
                """, client_profile_id)
                
                # Update subscription history to mark as ended
                if subscription_id:
                    await conn.execute("""
                        UPDATE subscription_history
                        SET 
                            status = 'canceled',
                            ended_at = COALESCE(ended_at, NOW()),
                            updated_at = NOW()
                        WHERE stripe_subscription_id = $1
                            AND ended_at IS NULL
                    """, subscription_id)
                
                logger.info(f"Successfully downgraded {email} from {current_plan} to free plan")
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to downgrade subscription for {subscription['email']}: {e}")
            return False
    
    @staticmethod
    async def check_subscription_status(email: str) -> Dict[str, Any]:
        """
        Check the current subscription status for a specific user.
        
        Args:
            email: User's email address
            
        Returns:
            Dict containing subscription status information
        """
        pool = await SubscriptionExpirationService.get_db_pool()
        
        try:
            async with pool.acquire() as conn:
                query = """
                    SELECT 
                        p.email,
                        cp.plan_type,
                        cp.subscription_status,
                        cp.subscription_provider_id,
                        cp.subscription_ends_at,
                        cp.weekly_match_allowance,
                        sh.cancel_at_period_end,
                        sh.current_period_end,
                        sh.status as history_status
                    FROM people p
                    JOIN client_profiles cp ON p.person_id = cp.person_id
                    LEFT JOIN subscription_history sh ON 
                        sh.stripe_subscription_id = cp.subscription_provider_id
                        AND sh.id = (
                            SELECT id FROM subscription_history 
                            WHERE stripe_subscription_id = cp.subscription_provider_id 
                            ORDER BY updated_at DESC LIMIT 1
                        )
                    WHERE p.email = $1
                """
                
                row = await conn.fetchrow(query, email)
                
                if not row:
                    return {"error": f"No user found with email {email}"}
                
                return {
                    "email": row['email'],
                    "plan_type": row['plan_type'],
                    "subscription_status": row['subscription_status'],
                    "subscription_id": row['subscription_provider_id'],
                    "subscription_ends_at": row['subscription_ends_at'].isoformat() if row['subscription_ends_at'] else None,
                    "weekly_match_allowance": row['weekly_match_allowance'],
                    "cancel_at_period_end": row['cancel_at_period_end'],
                    "current_period_end": row['current_period_end'].isoformat() if row['current_period_end'] else None,
                    "history_status": row['history_status']
                }
                
        except Exception as e:
            logger.error(f"Error checking subscription status for {email}: {e}")
            return {"error": str(e)}
        finally:
            await pool.close()

# Create a singleton instance
subscription_expiration_service = SubscriptionExpirationService()