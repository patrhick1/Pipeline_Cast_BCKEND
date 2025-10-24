"""
Performance Package Monitoring Service

Runs daily to monitor performance package progress and deadlines.
Sends alerts for at-risk packages and auto-expires packages past deadline.

Features:
- At-risk alerts (< 14 days, not on track)
- Urgent alerts (< 7 days, not on track)
- Auto-expiration with refund calculation
- Daily summary report

Run manually:
    python -c "import asyncio; from podcast_outreach.services.performance_package_monitor import monitor_performance_packages; asyncio.run(monitor_performance_packages())"

Run via cron (recommended):
    Daily at 9 AM
"""

import os
import json
import logging
import asyncpg
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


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


async def monitor_performance_packages() -> Dict[str, Any]:
    """
    Main monitoring function - runs daily via cron.

    Checks all active performance packages and:
    1. Sends alerts for at-risk packages (< 14 days)
    2. Sends urgent alerts for critical packages (< 7 days)
    3. Auto-expires packages past deadline with refund calculation
    4. Sends daily summary report

    Returns:
        Dict with monitoring results
    """
    pool = await get_db_pool()
    results = {
        "at_risk_count": 0,
        "urgent_count": 0,
        "expired_count": 0,
        "active_packages": 0,
        "errors": []
    }

    try:
        async with pool.acquire() as conn:
            logger.info("Starting performance package monitoring...")

            # Check at-risk packages (< 14 days)
            at_risk = await check_at_risk_packages(conn)
            results["at_risk_count"] = len(at_risk)

            # Check urgent packages (< 7 days)
            urgent = await check_urgent_packages(conn)
            results["urgent_count"] = len(urgent)

            # Auto-expire past deadline
            expired = await auto_expire_past_deadline(conn)
            results["expired_count"] = len(expired)

            # Send daily summary
            await send_daily_summary(conn)

            # Get total active count
            active_count = await conn.fetchval("""
                SELECT COUNT(*) FROM client_profiles
                WHERE performance_package_active = TRUE
                AND payment_model = 'performance_package'
            """)
            results["active_packages"] = active_count

            logger.info(
                f"Monitoring complete: {results['at_risk_count']} at-risk, "
                f"{results['urgent_count']} urgent, {results['expired_count']} expired, "
                f"{results['active_packages']} total active"
            )

    except Exception as e:
        logger.error(f"Error in performance package monitoring: {e}")
        results["errors"].append(str(e))
        raise
    finally:
        await pool.close()

    return results


async def check_at_risk_packages(conn: asyncpg.Connection) -> List[Dict[str, Any]]:
    """
    Check for packages with < 14 days remaining that are not on track.

    "On track" means: (delivered / guaranteed) >= (time_elapsed / total_time)

    Returns:
        List of at-risk package dicts
    """
    try:
        # Find packages < 14 days from deadline, still active
        query = """
            SELECT
                cp.person_id,
                cp.package_details,
                p.email,
                p.full_name,
                (cp.package_details->>'deadline')::timestamptz as deadline,
                (cp.package_details->>'start_date')::timestamptz as start_date,
                (cp.package_details->>'placements_delivered')::int as delivered,
                (cp.package_details->>'placements_guaranteed')::int as guaranteed
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.performance_package_active = TRUE
            AND cp.payment_model = 'performance_package'
            AND (cp.package_details->>'status') = 'active'
            AND (cp.package_details->>'deadline')::timestamptz BETWEEN NOW() AND NOW() + INTERVAL '14 days'
        """

        packages = await conn.fetch(query)
        at_risk = []

        for pkg in packages:
            # Calculate if on track
            total_time = (pkg['deadline'] - pkg['start_date']).total_seconds()
            elapsed_time = (datetime.now(timezone.utc) - pkg['start_date']).total_seconds()
            time_progress = elapsed_time / total_time if total_time > 0 else 1.0

            delivery_progress = pkg['delivered'] / pkg['guaranteed'] if pkg['guaranteed'] > 0 else 0.0

            # At risk if delivery is behind time
            if delivery_progress < time_progress:
                days_remaining = (pkg['deadline'] - datetime.now(timezone.utc)).days
                at_risk.append(dict(pkg))

                # Send Slack alert
                from podcast_outreach.services.slack_notification_service import get_slack_service
                slack_service = get_slack_service()

                if slack_service:
                    await slack_service.send_alert(
                        f"⚠️ Performance Package At Risk\n\n"
                        f"**Client:** {pkg['email']}\n"
                        f"**Progress:** {pkg['delivered']}/{pkg['guaranteed']} scheduled placements\n"
                        f"**Days Remaining:** {days_remaining}\n"
                        f"**Status:** Behind schedule\n"
                        f"**Needs:** {pkg['guaranteed'] - pkg['delivered']} more placements in {days_remaining} days\n\n"
                        f"**Action:** Prioritize outreach for this client"
                    )

                logger.warning(
                    f"At-risk package: {pkg['email']} - "
                    f"{pkg['delivered']}/{pkg['guaranteed']} with {days_remaining} days left"
                )

        return at_risk

    except Exception as e:
        logger.error(f"Error checking at-risk packages: {e}")
        raise


async def check_urgent_packages(conn: asyncpg.Connection) -> List[Dict[str, Any]]:
    """
    Check for packages with < 7 days remaining that haven't met guarantee.

    These are URGENT - very likely won't meet guarantee.

    Returns:
        List of urgent package dicts
    """
    try:
        query = """
            SELECT
                cp.person_id,
                cp.package_details,
                p.email,
                p.full_name,
                (cp.package_details->>'deadline')::timestamptz as deadline,
                (cp.package_details->>'placements_delivered')::int as delivered,
                (cp.package_details->>'placements_guaranteed')::int as guaranteed
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.performance_package_active = TRUE
            AND cp.payment_model = 'performance_package'
            AND (cp.package_details->>'status') = 'active'
            AND (cp.package_details->>'deadline')::timestamptz BETWEEN NOW() AND NOW() + INTERVAL '7 days'
            AND (cp.package_details->>'placements_delivered')::int < (cp.package_details->>'placements_guaranteed')::int
        """

        packages = await conn.fetch(query)
        urgent = []

        for pkg in packages:
            days_remaining = (pkg['deadline'] - datetime.now(timezone.utc)).days
            shortfall = pkg['guaranteed'] - pkg['delivered']
            urgent.append(dict(pkg))

            # Send URGENT Slack alert
            from podcast_outreach.services.slack_notification_service import get_slack_service
            slack_service = get_slack_service()

            if slack_service:
                await slack_service.send_alert(
                    f"🚨 URGENT: Performance Package Deadline Approaching\n\n"
                    f"**Client:** {pkg['email']}\n"
                    f"**Progress:** {pkg['delivered']}/{pkg['guaranteed']} scheduled placements\n"
                    f"**Days Remaining:** {days_remaining}\n"
                    f"**Shortfall:** {shortfall} placements\n"
                    f"**Likely Outcome:** Partial refund eligible\n\n"
                    f"**URGENT ACTION NEEDED:** This package is very unlikely to meet guarantee"
                )

            logger.error(
                f"URGENT package: {pkg['email']} - "
                f"{pkg['delivered']}/{pkg['guaranteed']} with only {days_remaining} days left"
            )

        return urgent

    except Exception as e:
        logger.error(f"Error checking urgent packages: {e}")
        raise


async def auto_expire_past_deadline(conn: asyncpg.Connection) -> List[Dict[str, Any]]:
    """
    Automatically expire packages that have passed their deadline.

    Calculates refund eligibility:
    - delivered >= guaranteed: No refund (guarantee met)
    - delivered == 0: Full refund
    - 0 < delivered < guaranteed: Partial refund (prorated)

    Downgrades client to free plan.

    Returns:
        List of expired package dicts
    """
    try:
        query = """
            SELECT
                cp.person_id,
                cp.client_profile_id,
                cp.package_details,
                p.email,
                p.full_name,
                (cp.package_details->>'deadline')::timestamptz as deadline,
                (cp.package_details->>'placements_delivered')::int as delivered,
                (cp.package_details->>'placements_guaranteed')::int as guaranteed,
                (cp.package_details->>'amount_paid')::int as amount_paid
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.performance_package_active = TRUE
            AND cp.payment_model = 'performance_package'
            AND (cp.package_details->>'status') = 'active'
            AND (cp.package_details->>'deadline')::timestamptz < NOW()
        """

        packages = await conn.fetch(query)
        expired = []

        for pkg in packages:
            package_details = pkg['package_details']
            if isinstance(package_details, str):
                package_details = json.loads(package_details)

            delivered = pkg['delivered']
            guaranteed = pkg['guaranteed']
            amount_paid = pkg['amount_paid']

            # Calculate refund eligibility
            if delivered >= guaranteed:
                # Guarantee met - no refund
                refund_eligibility = 'none'
                refund_amount = 0
                status = 'completed'
            elif delivered == 0:
                # No placements - full refund
                refund_eligibility = 'full'
                refund_amount = amount_paid
                status = 'expired'
            else:
                # Partial delivery - prorated refund
                refund_eligibility = 'partial'
                undelivered = guaranteed - delivered
                refund_amount = int((undelivered / guaranteed) * amount_paid)
                status = 'expired'

            # Update package details
            package_details['status'] = status
            package_details['expired_at'] = datetime.now(timezone.utc).isoformat()
            package_details['refund_eligibility'] = refund_eligibility
            package_details['refund_amount_cents'] = refund_amount

            # Downgrade to free
            await conn.execute("""
                UPDATE client_profiles SET
                    plan_type = 'free',
                    payment_model = 'subscription',
                    performance_package_active = FALSE,
                    package_details = $1::jsonb,
                    weekly_match_allowance = 50,
                    updated_at = NOW()
                WHERE person_id = $2
            """, json.dumps(package_details), pkg['person_id'])

            expired.append(dict(pkg))

            # Send Slack notification
            from podcast_outreach.services.slack_notification_service import get_slack_service
            slack_service = get_slack_service()

            if slack_service:
                refund_display = f"${refund_amount/100:.2f}" if refund_amount > 0 else "None"
                await slack_service.send_alert(
                    f"⏰ Performance Package Expired\n\n"
                    f"**Client:** {pkg['email']}\n"
                    f"**Final Progress:** {delivered}/{guaranteed} scheduled placements\n"
                    f"**Deadline:** {pkg['deadline'].strftime('%Y-%m-%d')}\n"
                    f"**Refund Eligibility:** {refund_eligibility.upper()}\n"
                    f"**Refund Amount:** {refund_display}\n"
                    f"**Client Status:** Downgraded to free plan\n\n"
                    f"**Action:** Process refund if eligible"
                )

            logger.warning(
                f"Expired package: {pkg['email']} - "
                f"{delivered}/{guaranteed} delivered, {refund_eligibility} refund: ${refund_amount/100:.2f}"
            )

        return expired

    except Exception as e:
        logger.error(f"Error auto-expiring packages: {e}")
        raise


async def send_daily_summary(conn: asyncpg.Connection) -> None:
    """
    Send summary for clients with 3+ scheduled placements.

    Only sends when clients have reached 3 or more scheduled placements.
    """
    try:
        query = """
            SELECT
                p.email,
                p.person_id,
                (cp.package_details->>'placements_delivered')::int as delivered,
                (cp.package_details->>'placements_guaranteed')::int as guaranteed,
                (cp.package_details->>'deadline')::timestamptz as deadline,
                (cp.package_details->>'start_date')::timestamptz as start_date
            FROM client_profiles cp
            JOIN people p ON cp.person_id = p.person_id
            WHERE cp.performance_package_active = TRUE
            AND cp.payment_model = 'performance_package'
            AND (cp.package_details->>'status') = 'active'
            ORDER BY (cp.package_details->>'deadline')::timestamptz ASC
        """

        packages = await conn.fetch(query)

        # Filter packages: only include clients with 3+ scheduled placements
        eligible_packages = []
        for pkg in packages:
            scheduled_count = await conn.fetchval("""
                SELECT COUNT(*)
                FROM placements pl
                JOIN campaigns c ON pl.campaign_id = c.campaign_id
                WHERE c.person_id = $1
                AND pl.current_status = 'scheduled'
            """, pkg['person_id'])

            if scheduled_count >= 3:
                eligible_packages.append({**dict(pkg), 'scheduled_count': scheduled_count})

        packages = eligible_packages

        if not packages:
            logger.info("No clients with 3+ scheduled placements - skipping summary")
            return

        # Build summary message
        summary_lines = ["📊 Performance Package - 3+ Scheduled Placements\n"]

        for pkg in packages:
            days_remaining = (pkg['deadline'] - datetime.now(timezone.utc)).days
            progress_pct = int((pkg['delivered'] / pkg['guaranteed']) * 100) if pkg['guaranteed'] > 0 else 0

            # Calculate if on track
            total_time = (pkg['deadline'] - pkg['start_date']).total_seconds()
            elapsed_time = (datetime.now(timezone.utc) - pkg['start_date']).total_seconds()
            time_progress_pct = int((elapsed_time / total_time) * 100) if total_time > 0 else 100

            on_track = "✅" if progress_pct >= time_progress_pct else "⚠️"

            summary_lines.append(
                f"{on_track} **{pkg['email']}**: {pkg['delivered']}/{pkg['guaranteed']} delivered | "
                f"{pkg['scheduled_count']} scheduled | {days_remaining}d left"
            )

        summary_lines.append(f"\n**Clients with 3+ Scheduled:** {len(packages)}")

        message = "\n".join(summary_lines)

        # Send to Slack
        from podcast_outreach.services.slack_notification_service import get_slack_service
        slack_service = get_slack_service()

        if slack_service:
            await slack_service.send_message(message)

        logger.info(f"Sent daily summary for {len(packages)} active packages")

    except Exception as e:
        logger.error(f"Error sending daily summary: {e}")
        # Don't raise - this is non-critical


if __name__ == "__main__":
    """Allow running directly for testing"""
    import asyncio

    async def main():
        print("Running performance package monitoring...")
        results = await monitor_performance_packages()
        print(f"\nResults:")
        print(f"  Active packages: {results['active_packages']}")
        print(f"  At-risk: {results['at_risk_count']}")
        print(f"  Urgent: {results['urgent_count']}")
        print(f"  Expired: {results['expired_count']}")
        if results['errors']:
            print(f"  Errors: {len(results['errors'])}")
            for error in results['errors']:
                print(f"    - {error}")

    asyncio.run(main())
