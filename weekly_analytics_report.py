"""
Weekly Analytics Report Script

Generates and sends a comprehensive weekly analytics report for paid_premium plan users
to the company owner via Slack every Monday at 9:00 AM CT.

Report includes:
- Aggregate metrics for all premium clients
- Per-campaign breakdown with individual performance metrics

Usage:
    python weekly_analytics_report.py
    venv/Scripts/python.exe weekly_analytics_report.py
"""

import os
import sys
import asyncio
import logging
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
from typing import Tuple, Dict, List, Any
from dotenv import load_dotenv

# Add project to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
load_dotenv()

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.database.queries import pitches as pitch_queries
from podcast_outreach.database.queries import placements as placement_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from slack_sdk.webhook import WebhookClient
from slack_sdk.errors import SlackApiError

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('weekly_analytics_report.log'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

# Chicago timezone
CT = ZoneInfo("America/Chicago")


def get_previous_week_range() -> Tuple[datetime, datetime]:
    """
    Calculate the date range for the previous full week (Sunday to Saturday).

    Returns:
        tuple: (start_date, end_date) for the previous week in CT timezone

    Example:
        If today is Monday, Oct 20, 2025 at 9:00 AM CT
        Returns: (Sunday, Oct 12, 2025 00:00:00 CT, Saturday, Oct 18, 2025 23:59:59 CT)
    """
    # Get current time in Chicago timezone
    now_ct = datetime.now(CT)

    # Find the most recent Saturday (end of previous week)
    # weekday(): Monday=0, Sunday=6
    # If today is Monday (0), days_since_saturday = 2
    days_since_saturday = (now_ct.weekday() + 2) % 7
    if days_since_saturday == 0:
        days_since_saturday = 7  # Ensure we go back to previous Saturday

    last_saturday = now_ct.date() - timedelta(days=days_since_saturday)

    # Start of week is 6 days before Saturday (previous Sunday)
    last_sunday = last_saturday - timedelta(days=6)

    # Convert to datetime with timezone (full day range)
    start_date = datetime.combine(last_sunday, time.min).replace(tzinfo=CT)
    end_date = datetime.combine(last_saturday, time.max).replace(tzinfo=CT)

    return start_date, end_date


async def fetch_placements_created(conn, start_date: datetime, end_date: datetime) -> int:
    """
    Count placements created during the week for premium users.

    Args:
        conn: Database connection
        start_date: Start of week (Sunday 00:00:00)
        end_date: End of week (Saturday 23:59:59)

    Returns:
        int: Number of placements created
    """
    query = """
        SELECT COUNT(DISTINCT p.placement_id)
        FROM placements p
        JOIN campaigns c ON p.campaign_id = c.campaign_id
        JOIN client_profiles cp ON c.person_id = cp.person_id
        WHERE cp.plan_type = $1
        AND p.created_at >= $2
        AND p.created_at <= $3
    """

    count = await conn.fetchval(query, 'paid_premium', start_date, end_date)
    return count or 0


async def fetch_positive_placements(conn, start_date: datetime, end_date: datetime) -> int:
    """
    Count placements that reached 'interested' status or above during the week.

    Args:
        conn: Database connection
        start_date: Start of week
        end_date: End of week

    Returns:
        int: Number of positive placements
    """
    query = """
        SELECT COUNT(DISTINCT sh.placement_id)
        FROM status_history sh
        JOIN placements p ON sh.placement_id = p.placement_id
        JOIN campaigns c ON p.campaign_id = c.campaign_id
        JOIN client_profiles cp ON c.person_id = cp.person_id
        WHERE cp.plan_type = $1
        AND sh.new_status IN ('interested', 'scheduling', 'scheduled', 'recorded', 'published', 'paid')
        AND sh.changed_at >= $2
        AND sh.changed_at <= $3
    """

    count = await conn.fetchval(query, 'paid_premium', start_date, end_date)
    return count or 0


async def fetch_campaign_breakdown(conn, start_date: datetime, end_date: datetime) -> List[Dict[str, Any]]:
    """
    Fetch per-campaign analytics for premium users with activity this week.

    Args:
        conn: Database connection
        start_date: Start of week
        end_date: End of week

    Returns:
        list: Campaign metrics sorted by booking rate
    """
    query = """
        WITH campaign_metrics AS (
            SELECT
                c.campaign_id,
                c.campaign_name,
                COALESCE(pe.full_name, pe.email) as client_name,
                pe.email as client_email,

                -- Unique outreach (sent pitches)
                COUNT(DISTINCT CASE WHEN pt.send_ts >= $1 AND pt.send_ts <= $2 THEN pg.match_id END) as unique_outreach,

                -- Placements created this week
                COUNT(DISTINCT CASE WHEN p.created_at >= $1 AND p.created_at <= $2 THEN p.placement_id END) as placements_created,

                -- Positive placements (reached interested or above)
                COUNT(DISTINCT CASE
                    WHEN sh.changed_at >= $1 AND sh.changed_at <= $2
                    AND sh.new_status IN ('interested', 'scheduling', 'scheduled', 'recorded', 'published', 'paid')
                    THEN sh.placement_id
                END) as positive_placements,

                -- Scheduled bookings
                COUNT(DISTINCT CASE
                    WHEN sh.changed_at >= $1 AND sh.changed_at <= $2
                    AND sh.new_status IN ('scheduled', 'recorded', 'published', 'paid')
                    THEN sh.placement_id
                END) as scheduled_bookings,

                -- Live episodes
                COUNT(DISTINCT CASE
                    WHEN sh.changed_at >= $1 AND sh.changed_at <= $2
                    AND sh.new_status IN ('published', 'paid')
                    THEN sh.placement_id
                END) as live_episodes

            FROM campaigns c
            JOIN client_profiles cp ON c.person_id = cp.person_id
            JOIN people pe ON c.person_id = pe.person_id
            LEFT JOIN pitches pt ON c.campaign_id = pt.campaign_id
            LEFT JOIN pitch_generations pg ON pt.pitch_gen_id = pg.pitch_gen_id
            LEFT JOIN placements p ON c.campaign_id = p.campaign_id
            LEFT JOIN status_history sh ON p.placement_id = sh.placement_id

            WHERE cp.plan_type = 'paid_premium'
            AND (c.end_date IS NULL OR c.end_date >= CURRENT_DATE)

            GROUP BY c.campaign_id, c.campaign_name, pe.full_name, pe.email
            HAVING COUNT(DISTINCT CASE WHEN pt.send_ts >= $1 AND pt.send_ts <= $2 THEN pg.match_id END) > 0
        )
        SELECT
            campaign_id,
            campaign_name,
            client_name,
            client_email,
            unique_outreach,
            placements_created,
            positive_placements,
            scheduled_bookings,
            live_episodes,
            CASE WHEN unique_outreach > 0
                THEN ROUND((scheduled_bookings::NUMERIC / unique_outreach * 100), 2)
                ELSE 0
            END as booking_rate,
            CASE WHEN unique_outreach > 0
                THEN ROUND((live_episodes::NUMERIC / unique_outreach * 100), 2)
                ELSE 0
            END as publish_rate
        FROM campaign_metrics
        ORDER BY booking_rate DESC, unique_outreach DESC
    """

    rows = await conn.fetch(query, start_date, end_date)

    campaigns = []
    for row in rows:
        campaigns.append({
            'campaign_id': str(row['campaign_id']),
            'campaign_name': row['campaign_name'],
            'client_name': row['client_name'],
            'client_email': row['client_email'],
            'unique_outreach': row['unique_outreach'],
            'placements_created': row['placements_created'],
            'positive_placements': row['positive_placements'],
            'scheduled_bookings': row['scheduled_bookings'],
            'live_episodes': row['live_episodes'],
            'booking_rate': float(row['booking_rate']),
            'publish_rate': float(row['publish_rate'])
        })

    return campaigns


async def fetch_weekly_analytics(start_date: datetime, end_date: datetime) -> Dict[str, Any]:
    """
    Fetch all analytics data for the previous week (aggregate + per-campaign).

    Args:
        start_date: Start of week
        end_date: End of week

    Returns:
        dict: Complete analytics data
    """
    logger.info(f"Fetching analytics from {start_date} to {end_date}")

    pool = await get_db_pool()

    async with pool.acquire() as conn:
        # Fetch aggregate metrics using exact date boundaries
        unique_outreach = await pitch_queries.count_unique_media_outreach(
            plan_type='paid_premium',
            start_date=start_date,
            end_date=end_date
        )

        outreach_with_followups = await pitch_queries.count_outreach_with_followups(
            plan_type='paid_premium',
            start_date=start_date,
            end_date=end_date
        )

        confirmed_bookings = await placement_queries.count_confirmed_bookings(
            plan_type='paid_premium',
            start_date=start_date,
            end_date=end_date
        )

        completed_placements = await placement_queries.count_completed_placements(
            plan_type='paid_premium',
            start_date=start_date,
            end_date=end_date
        )

        live_episodes = await placement_queries.count_live_episodes(
            plan_type='paid_premium',
            start_date=start_date,
            end_date=end_date
        )

        active_campaigns = await campaign_queries.count_active_campaigns(
            plan_type='paid_premium'
        )

        # Fetch custom metrics
        placements_created = await fetch_placements_created(conn, start_date, end_date)
        positive_placements = await fetch_positive_placements(conn, start_date, end_date)

        # Fetch per-campaign breakdown
        campaign_breakdown = await fetch_campaign_breakdown(conn, start_date, end_date)

    # Calculate success rates
    booking_rate = round((confirmed_bookings / unique_outreach * 100), 2) if unique_outreach > 0 else 0
    publish_rate = round((live_episodes / unique_outreach * 100), 2) if unique_outreach > 0 else 0

    analytics = {
        'aggregate': {
            'unique_outreach': unique_outreach,
            'placements_created': placements_created,
            'positive_placements': positive_placements,
            'confirmed_bookings': confirmed_bookings,
            'completed_placements': completed_placements,
            'live_episodes': live_episodes,
            'active_campaigns': active_campaigns,
            'outreach_with_followups': outreach_with_followups,
            'booking_rate': booking_rate,
            'publish_rate': publish_rate
        },
        'campaigns': campaign_breakdown
    }

    logger.info(f"Analytics fetched: {unique_outreach} outreach, {len(campaign_breakdown)} active campaigns")

    return analytics


def format_slack_message(data: Dict[str, Any], week_range: Tuple[datetime, datetime]) -> Dict[str, Any]:
    """
    Format analytics data into Slack blocks with campaign breakdown.

    Args:
        data: Analytics data with aggregate and campaign metrics
        week_range: Tuple of (start_date, end_date)

    Returns:
        dict: Slack message payload with blocks
    """
    start_date, end_date = week_range
    agg = data['aggregate']
    campaigns = data['campaigns']

    # Format date range
    date_range_str = f"{start_date.strftime('%A, %b %d')} - {end_date.strftime('%A, %b %d, %Y')}"

    # Build blocks
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "📊 Weekly Analytics Report - Premium Clients"
            }
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Report Period:* {date_range_str}"
            }
        },
        {
            "type": "divider"
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*📈 OVERALL METRICS - ALL PREMIUM CLIENTS*"
            }
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Total Outreach:*\n{agg['unique_outreach']}"},
                {"type": "mrkdwn", "text": f"*Placements Created:*\n{agg['placements_created']}"},
                {"type": "mrkdwn", "text": f"*Positive Placements:*\n{agg['positive_placements']}"},
                {"type": "mrkdwn", "text": f"*Scheduled Bookings:*\n{agg['confirmed_bookings']}"},
                {"type": "mrkdwn", "text": f"*Live Episodes:*\n{agg['live_episodes']}"},
                {"type": "mrkdwn", "text": f"*Active Campaigns:*\n{agg['active_campaigns']}"}
            ]
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Booking Rate:*\n{agg['booking_rate']}%"},
                {"type": "mrkdwn", "text": f"*Publish Rate:*\n{agg['publish_rate']}%"},
                {"type": "mrkdwn", "text": f"*Follow-ups Sent:*\n{agg['outreach_with_followups']}"}
            ]
        }
    ]

    # Add campaign breakdown section
    if campaigns:
        blocks.append({"type": "divider"})
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*🎯 CAMPAIGN BREAKDOWN* ({len(campaigns)} campaigns with activity)"
            }
        })

        for campaign in campaigns:
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Client:* {campaign['client_name']} | *Campaign:* {campaign['campaign_name']}\n"
                        f"*Outreach:* {campaign['unique_outreach']} | "
                        f"*Replies:* {campaign['placements_created']} | "
                        f"*Positive:* {campaign['positive_placements']} | "
                        f"*Bookings:* {campaign['scheduled_bookings']} | "
                        f"*Live:* {campaign['live_episodes']}\n"
                        f"*Rates:* 📊 Booking: {campaign['booking_rate']}% | "
                        f"📈 Publish: {campaign['publish_rate']}%"
                    )
                }
            })
            blocks.append({"type": "divider"})
    else:
        blocks.append({"type": "divider"})
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*🎯 CAMPAIGN BREAKDOWN*\n_No campaigns had activity this week_"
            }
        })

    # Add footer
    generated_at = datetime.now(CT).strftime('%A, %b %d, %Y at %I:%M %p CT')
    blocks.append({
        "type": "context",
        "elements": [
            {
                "type": "mrkdwn",
                "text": f"Generated on {generated_at} | Showing campaigns with activity this week, sorted by booking rate"
            }
        ]
    })

    return {"blocks": blocks}


async def send_to_slack(payload: Dict[str, Any]) -> bool:
    """
    Send formatted message to Slack webhook.

    Args:
        payload: Slack message payload with blocks

    Returns:
        bool: True if sent successfully, False otherwise
    """
    webhook_url = os.getenv('ANALYTICS_SLACK_WEBHOOK_URL')

    if not webhook_url:
        logger.error("ANALYTICS_SLACK_WEBHOOK_URL not configured in environment variables")
        return False

    try:
        client = WebhookClient(webhook_url)
        response = client.send(**payload)

        if response.status_code == 200:
            logger.info("Weekly analytics report sent to Slack successfully")
            return True
        else:
            logger.error(f"Failed to send Slack notification: {response.status_code}")
            return False

    except SlackApiError as e:
        logger.error(f"Slack API error: {e.response['error']}")
        return False
    except Exception as e:
        logger.error(f"Error sending Slack notification: {str(e)}")
        return False


async def send_error_notification(error: Exception):
    """Send a simple error alert to Slack if main report fails."""
    webhook_url = os.getenv('ANALYTICS_SLACK_WEBHOOK_URL')

    if not webhook_url:
        return

    try:
        client = WebhookClient(webhook_url)
        client.send(text=f"⚠️ Weekly analytics report failed: {str(error)}")
    except Exception as e:
        logger.error(f"Failed to send error notification: {str(e)}")


async def validate_weekly_data(data: Dict[str, Any]) -> bool:
    """
    Validate analytics data before sending.

    Checks:
    - All required metrics present
    - No negative values
    - Success rates within 0-100%

    Args:
        data: Analytics data dictionary

    Returns:
        bool: True if valid, False otherwise
    """
    agg = data.get('aggregate', {})

    required_keys = [
        'unique_outreach', 'placements_created', 'positive_placements',
        'confirmed_bookings', 'live_episodes', 'active_campaigns'
    ]

    for key in required_keys:
        if key not in agg:
            logger.error(f"Missing required metric: {key}")
            return False
        if agg[key] < 0:
            logger.error(f"Negative value for {key}: {agg[key]}")
            return False

    # Validate success rates
    if not (0 <= agg.get('booking_rate', 0) <= 100):
        logger.error(f"Invalid booking_rate: {agg.get('booking_rate')}")
        return False

    if not (0 <= agg.get('publish_rate', 0) <= 100):
        logger.error(f"Invalid publish_rate: {agg.get('publish_rate')}")
        return False

    return True


async def run_weekly_report():
    """Main function to generate and send weekly report."""
    try:
        logger.info("="*60)
        logger.info("Starting weekly analytics report generation...")
        logger.info("="*60)

        # Get date range for previous week
        week_range = get_previous_week_range()
        start_date, end_date = week_range
        logger.info(f"Report period: {start_date} to {end_date}")

        # Fetch analytics data
        analytics_data = await fetch_weekly_analytics(start_date, end_date)

        # Validate data
        if not await validate_weekly_data(analytics_data):
            logger.error("Analytics data validation failed")
            await send_error_notification(Exception("Data validation failed"))
            return

        # Format Slack message
        slack_payload = format_slack_message(analytics_data, week_range)

        # Send to Slack
        success = await send_to_slack(slack_payload)

        if success:
            logger.info("="*60)
            logger.info("Weekly analytics report sent successfully!")
            logger.info("="*60)
        else:
            logger.error("="*60)
            logger.error("Failed to send weekly analytics report")
            logger.error("="*60)

    except Exception as e:
        logger.exception(f"Error generating weekly report: {e}")
        await send_error_notification(e)
        raise


def main():
    """Entry point for manual execution or scheduler."""
    asyncio.run(run_weekly_report())


if __name__ == '__main__':
    main()
