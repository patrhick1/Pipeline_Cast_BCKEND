"""
Database queries for performance package management.

This module handles:
- Creating performance packages from payments
- Tracking placement delivery progress
- Auto-downgrading when guarantee is met
- Package completion and refund eligibility
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import asyncpg

logger = logging.getLogger(__name__)


async def create_performance_package_from_payment(
    conn: asyncpg.Connection,
    person_id: int,
    amount_paid: int,  # cents
    currency: str,
    placements_guaranteed: int,
    deadline_months: int,
    stripe_payment_intent_id: Optional[str] = None,
    stripe_charge_id: Optional[str] = None,
    notes: Optional[str] = None,
    created_by_admin: Optional[int] = None
) -> Dict[str, Any]:
    """
    Create a performance package and activate paid_premium treatment for client.
    Called by Stripe webhook when performance package payment is received.

    IDEMPOTENCY: If package already exists for this charge, return existing package.
    NO HYBRID: Always sets payment_model = 'performance_package' (mutually exclusive with subscription)

    Args:
        conn: Database connection
        person_id: Client's person_id
        amount_paid: Amount in cents
        currency: Currency code (e.g., 'usd')
        placements_guaranteed: Number of placements guaranteed (typically 5)
        deadline_months: Months until deadline (typically 6)
        stripe_payment_intent_id: Stripe payment intent ID
        stripe_charge_id: Stripe charge ID (for idempotency)
        notes: Optional notes
        created_by_admin: Admin person_id if manually created

    Returns:
        dict: The created package_details
    """
    try:
        # IDEMPOTENCY CHECK: Prevent duplicate package creation from webhook retries
        if stripe_charge_id:
            existing_package = await conn.fetchrow("""
                SELECT cp.package_details
                FROM client_profiles cp
                WHERE cp.person_id = $1
                AND cp.performance_package_active = TRUE
                AND cp.package_details->>'stripe_charge_id' = $2
            """, person_id, stripe_charge_id)

            if existing_package:
                logger.warning(
                    f"Package already exists for charge {stripe_charge_id}, "
                    f"person_id {person_id}. Skipping duplicate creation."
                )
                return existing_package['package_details']

        # Get current client profile
        client_profile = await conn.fetchrow("""
            SELECT cp.*, p.email, p.full_name
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.person_id = $1
        """, person_id)

        if not client_profile:
            # Create client profile if doesn't exist
            await conn.execute("""
                INSERT INTO client_profiles (
                    person_id, plan_type, payment_model,
                    performance_package_active, weekly_match_allowance
                ) VALUES ($1, 'free', 'subscription', FALSE, 50)
            """, person_id)
            client_profile = await conn.fetchrow("""
                SELECT cp.*, p.email, p.full_name
                FROM client_profiles cp
                JOIN people p ON cp.person_id = p.person_id
                WHERE cp.person_id = $1
            """, person_id)

        # Archive old package if exists
        old_package = client_profile['package_details']
        history = []
        if old_package:
            history = old_package.get('history', []) if isinstance(old_package, dict) else []
            history.append({
                'archived_at': datetime.now(timezone.utc).isoformat(),
                'package_data': old_package
            })

        # Create new package details
        deadline = datetime.now(timezone.utc) + timedelta(days=deadline_months * 30)
        new_package_details = {
            "amount_paid": amount_paid,
            "currency": currency,
            "placements_guaranteed": placements_guaranteed,
            "placements_delivered": 0,
            "counted_placement_ids": [],
            "start_date": datetime.now(timezone.utc).isoformat(),
            "deadline": deadline.isoformat(),
            "refund_policy": f"Full refund if less than {placements_guaranteed} placements by deadline",
            "stripe_payment_intent_id": stripe_payment_intent_id,
            "stripe_charge_id": stripe_charge_id,
            "status": "active",
            "created_by_admin": created_by_admin,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "notes": notes or "Auto-created from payment",
            "refund_eligibility": "none",
            "refund_amount_cents": 0,
            "history": history
        }

        # Set payment model to performance_package (no hybrid - mutually exclusive)
        payment_model = 'performance_package'

        # Update client_profiles - ACTIVATE PERFORMANCE PACKAGE
        await conn.execute("""
            UPDATE client_profiles SET
                plan_type = 'paid_premium',  -- Upgrade to premium!
                payment_model = $1,
                performance_package_active = TRUE,
                package_details = $2::jsonb,
                weekly_match_allowance = 500,  -- Premium allowance
                updated_at = NOW()
            WHERE person_id = $3
        """, payment_model, json.dumps(new_package_details), person_id)

        logger.info(
            f"Created performance package for person_id {person_id}: "
            f"{placements_guaranteed} placements, ${amount_paid/100:.2f}, "
            f"deadline: {deadline.date()}"
        )

        return new_package_details

    except Exception as e:
        logger.error(f"Error creating performance package for person_id {person_id}: {e}")
        raise


async def increment_package_placements_atomic(
    conn: asyncpg.Connection,
    person_id: int,
    placement_id: int
) -> Optional[Dict[str, Any]]:
    """
    Atomically increment placements_delivered and return new count.
    This prevents race conditions when multiple placements update simultaneously.

    Uses PostgreSQL JSONB atomic operations with conditional WHERE to ensure:
    1. Only increments if package is active
    2. Only increments if placement not already counted
    3. Returns new count and guaranteed in single operation

    Args:
        conn: Database connection
        person_id: Client's person_id
        placement_id: Placement ID being counted

    Returns:
        dict with 'new_count' and 'guaranteed' if successful, None if already counted or no active package
    """
    try:
        result = await conn.fetchrow("""
            UPDATE client_profiles
            SET
                package_details = jsonb_set(
                    jsonb_set(
                        package_details,
                        '{placements_delivered}',
                        to_jsonb(COALESCE((package_details->>'placements_delivered')::int, 0) + 1)
                    ),
                    '{counted_placement_ids}',
                    COALESCE(package_details->'counted_placement_ids', '[]'::jsonb) || to_jsonb($2::int)
                ),
                updated_at = NOW()
            WHERE person_id = $1
            AND performance_package_active = TRUE
            AND NOT (package_details->'counted_placement_ids' @> to_jsonb($2::int))
            RETURNING
                (package_details->>'placements_delivered')::int as new_count,
                (package_details->>'placements_guaranteed')::int as guaranteed
        """, person_id, placement_id)

        if result:
            logger.info(
                f"Incremented package for person_id {person_id}: "
                f"{result['new_count']}/{result['guaranteed']} placements"
            )
        else:
            logger.debug(
                f"Placement {placement_id} already counted or no active package "
                f"for person_id {person_id}"
            )

        return dict(result) if result else None

    except Exception as e:
        logger.error(
            f"Error incrementing package for person_id {person_id}, "
            f"placement_id {placement_id}: {e}"
        )
        raise


async def check_and_increment_package_placement(
    conn: asyncpg.Connection,
    placement_id: int,
    new_status: str,
    old_status: Optional[str] = None
) -> None:
    """
    Check if placement reached 'scheduled' status and increment package counter.

    SIMPLIFIED: Only counts 'scheduled' status, no rollback logic.
    When placement reaches 'scheduled', increments counter and checks if guarantee is met.

    Args:
        conn: Database connection
        placement_id: Placement ID
        new_status: New placement status
        old_status: Previous placement status (not used currently)
    """
    try:
        # Only count 'scheduled' status
        if new_status != 'scheduled':
            return

        # Get campaign and client info
        placement = await conn.fetchrow("""
            SELECT p.placement_id, p.current_status, c.person_id, c.campaign_id
            FROM placements p
            JOIN campaigns c ON p.campaign_id = c.campaign_id
            WHERE p.placement_id = $1
        """, placement_id)

        if not placement:
            logger.warning(f"Placement {placement_id} not found")
            return

        # Get client profile
        client_profile = await conn.fetchrow("""
            SELECT cp.*, p.email, p.full_name
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.person_id = $1
        """, placement['person_id'])

        if not client_profile or not client_profile['performance_package_active']:
            logger.debug(
                f"No active performance package for person_id {placement['person_id']}"
            )
            return

        # Atomically increment counter
        result = await increment_package_placements_atomic(
            conn,
            placement['person_id'],
            placement_id
        )

        if not result:
            # Already counted or no active package
            return

        # Import here to avoid circular dependency
        from podcast_outreach.services.slack_notification_service import get_slack_service

        # Send progress notification
        slack_service = get_slack_service()
        if slack_service:
            await slack_service.send_message(
                f"📊 Performance Package Progress: {client_profile['email']}\n"
                f"Placements: {result['new_count']}/{result['guaranteed']} scheduled\n"
                f"Latest: Scheduled placement #{result['new_count']}"
            )

        # Check if guarantee met - auto-complete package
        if result['new_count'] >= result['guaranteed']:
            # Re-fetch client profile to get updated package_details after increment
            updated_client_profile = await conn.fetchrow("""
                SELECT cp.*, p.email, p.full_name
                FROM client_profiles cp
                JOIN people p ON cp.person_id = p.person_id
                WHERE cp.person_id = $1
            """, placement['person_id'])

            await complete_performance_package(conn, updated_client_profile)

    except Exception as e:
        logger.error(
            f"Error in check_and_increment_package_placement "
            f"for placement_id {placement_id}: {e}"
        )
        # Don't raise - we don't want to block placement updates
        # Log and continue


async def complete_performance_package(
    conn: asyncpg.Connection,
    client_profile: Dict[str, Any]
) -> None:
    """
    Called when client has received their guaranteed placements (5/5 recorded).
    IMMEDIATELY downgrades client to free plan.
    NO HYBRID CLIENTS - always downgrade to free.

    Args:
        conn: Database connection
        client_profile: Client profile dict (must include package_details)
    """
    try:
        package_details = client_profile['package_details']
        if not isinstance(package_details, dict):
            package_details = json.loads(package_details) if package_details else {}

        # Mark package as completed
        package_details['status'] = 'completed'
        package_details['completed_at'] = datetime.now(timezone.utc).isoformat()
        package_details['refund_eligibility'] = 'none'  # Guarantee met
        package_details['refund_amount_cents'] = 0

        # Always downgrade to free (no hybrid logic)
        new_plan_type = 'free'
        new_payment_model = 'subscription'  # Reset to subscription model
        performance_active = False
        weekly_allowance = 50  # Free plan limit

        # Update database
        await conn.execute("""
            UPDATE client_profiles SET
                plan_type = $1,
                payment_model = $2,
                performance_package_active = $3,
                package_details = $4::jsonb,
                weekly_match_allowance = $5,
                updated_at = NOW()
            WHERE person_id = $6
        """, new_plan_type, new_payment_model, performance_active,
            json.dumps(package_details), weekly_allowance,
            client_profile['person_id'])

        logger.info(
            f"Completed performance package for person_id {client_profile['person_id']}, "
            f"downgraded to {new_plan_type}"
        )

        # Send completion notification
        from podcast_outreach.services.slack_notification_service import get_slack_service

        slack_service = get_slack_service()
        if slack_service:
            await slack_service.send_message(
                f"✅ Performance Package Completed - Auto-Downgrade\n\n"
                f"**Client:** {client_profile.get('email', 'Unknown')}\n"
                f"**Placements Delivered:** {package_details.get('placements_delivered')}/{package_details.get('placements_guaranteed')} scheduled\n"
                f"**Completion Date:** {package_details.get('completed_at')}\n"
                f"**New Plan:** free (downgraded from paid_premium)\n"
                f"**Action:** Client must purchase new package or subscription to continue"
            )

    except Exception as e:
        logger.error(
            f"Error completing performance package for "
            f"person_id {client_profile.get('person_id')}: {e}"
        )
        raise


def get_slack_service():
    """Helper to get slack service instance (avoid circular import)"""
    try:
        from podcast_outreach.services.slack_notification_service import get_slack_service
        return get_slack_service()
    except ImportError:
        logger.warning("Could not import slack service")
        return None
