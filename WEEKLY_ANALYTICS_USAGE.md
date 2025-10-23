# Weekly Analytics Report - Usage Guide

## Overview

The weekly analytics report script (`weekly_analytics_report.py`) automatically generates and sends comprehensive analytics for all paid_premium plan users to the company owner via Slack every Monday at 9:00 AM CT.

## Features

### Aggregate Metrics (All Premium Clients)
- Total Unique Outreach
- Placements Created (Host Replies)
- Positive Placements (Interested status or above)
- Scheduled Bookings
- Live Episodes
- Active Campaigns
- Outreach with Follow-ups
- Booking Rate
- Publish Rate

### Per-Campaign Breakdown
For each campaign with activity during the week:
- Client Name
- Campaign Name
- Unique Outreach
- Placements Created
- Positive Placements
- Scheduled Bookings
- Live Episodes
- Campaign-specific Booking Rate
- Campaign-specific Publish Rate

Campaigns are sorted by booking rate (highest first).

## Setup

### 1. Environment Variables

Add the following to your `.env` file:

```env
# Analytics Slack Webhook (separate from payment notifications)
ANALYTICS_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/ANALYTICS/WEBHOOK
```

**To create a Slack webhook:**
1. Go to https://api.slack.com/messaging/webhooks
2. Create a new webhook for your desired channel
3. Copy the webhook URL to your `.env` file

### 2. Dependencies

The script uses existing dependencies. Ensure you have:
```bash
pip install slack-sdk asyncpg python-dotenv
```

All dependencies should already be in `requirements.txt`.

### 3. Python Version

Requires Python 3.9+ for `zoneinfo` support (timezone handling).

## Usage

### Manual Execution

To test or run the report manually:

```bash
# Using venv
venv/Scripts/python.exe weekly_analytics_report.py

# Or directly
python weekly_analytics_report.py
```

### Automated Scheduling

The script is designed to run every Monday at 9:00 AM CT. You have several options:

#### Option 1: APScheduler (Recommended for development)

Add to your main application or create a separate scheduler service:

```python
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from zoneinfo import ZoneInfo
from weekly_analytics_report import run_weekly_report

scheduler = AsyncIOScheduler()

scheduler.add_job(
    run_weekly_report,
    trigger=CronTrigger(
        day_of_week='mon',
        hour=9,
        minute=0,
        timezone=ZoneInfo('America/Chicago')
    ),
    id='weekly_analytics_report',
    name='Weekly Analytics Report for Premium Clients'
)

scheduler.start()
```

#### Option 2: System Cron (Linux/Unix)

Add to your crontab:

```cron
# Every Monday at 9:00 AM CT (14:00 UTC during DST, 15:00 UTC standard time)
# Adjust based on current DST status
0 14 * * 1 cd /path/to/project && /path/to/venv/bin/python weekly_analytics_report.py

# Or use a timezone-aware cron alternative
```

#### Option 3: Render Cron Jobs (Production)

If deploying on Render, add to your `render.yaml`:

```yaml
services:
  - type: cron
    name: weekly-analytics-report
    env: python
    schedule: "0 14 * * 1"  # Every Monday at 9 AM CT (14:00 UTC during DST)
    buildCommand: "pip install -r requirements.txt"
    startCommand: "venv/Scripts/python.exe weekly_analytics_report.py"
    envVars:
      - key: ANALYTICS_SLACK_WEBHOOK_URL
        sync: false
      - fromGroup: podcast-backend-env
```

## Report Details

### Report Period

- **Frequency**: Weekly (every Monday)
- **Time**: 9:00 AM Central Time (Chicago)
- **Coverage**: Previous full week (Sunday to Saturday)

**Example:**
- If run on Monday, October 20, 2025
- Report covers: Sunday, October 12 - Saturday, October 18, 2025

### Filter Scope

- Only includes `paid_premium` plan users
- Only shows campaigns with at least 1 outreach activity during the week
- Only includes active campaigns (not ended)

## Logging

The script creates a log file: `weekly_analytics_report.log`

Log entries include:
- Report generation start/completion
- Date range being processed
- Number of campaigns found
- Slack send status
- Any errors encountered

Example log output:
```
2025-10-20 09:00:00 - __main__ - INFO - ============================================================
2025-10-20 09:00:01 - __main__ - INFO - Starting weekly analytics report generation...
2025-10-20 09:00:01 - __main__ - INFO - Report period: 2025-10-12 00:00:00-05:00 to 2025-10-18 23:59:59-05:00
2025-10-20 09:00:02 - __main__ - INFO - Fetching analytics from 2025-10-12 to 2025-10-18
2025-10-20 09:00:03 - __main__ - INFO - Analytics fetched: 125 outreach, 8 active campaigns
2025-10-20 09:00:04 - __main__ - INFO - Weekly analytics report sent to Slack successfully
2025-10-20 09:00:04 - __main__ - INFO - ============================================================
```

## Error Handling

The script includes comprehensive error handling:

1. **Data Validation**: Validates all metrics before sending
2. **Slack Failures**: Logs errors and sends error notification to Slack
3. **Database Issues**: Retries and logs connection problems
4. **Missing Configuration**: Alerts if `ANALYTICS_SLACK_WEBHOOK_URL` is missing

If the report fails, an error notification is sent to Slack:
```
⚠️ Weekly analytics report failed: [error message]
```

## Troubleshooting

### No report received

1. Check if `ANALYTICS_SLACK_WEBHOOK_URL` is set in `.env`
2. Verify webhook URL is valid (test with curl)
3. Check `weekly_analytics_report.log` for errors
4. Ensure database connection is working

### Wrong date range

1. Verify server timezone is set correctly
2. Check system time (especially in Docker containers)
3. The script uses `America/Chicago` timezone explicitly

### Missing campaigns

Campaigns are only included if they have:
- `plan_type = 'paid_premium'` in `client_profiles` table
- At least 1 pitch sent during the reporting week
- Active status (end_date is NULL or >= today)

### Database query timeout

If you have very large datasets, you may need to:
1. Add database indexes on commonly queried columns
2. Optimize the campaign breakdown query
3. Increase query timeout limits

## Database Queries

The script uses a combination of:
- **Existing query functions** from `database/queries/` modules
- **Custom queries** for placements created and campaign breakdown

Key tables accessed:
- `campaigns`
- `client_profiles`
- `people`
- `pitches`
- `pitch_generations`
- `placements`
- `status_history`

## Testing

### Test with sample webhook

Before full deployment, test the Slack integration:

```python
# Test snippet
from slack_sdk.webhook import WebhookClient

webhook = WebhookClient("YOUR_WEBHOOK_URL")
response = webhook.send(text="Test message from analytics script")
print(response.status_code)  # Should be 200
```

### Dry run (no Slack send)

You can modify the script to skip Slack sending for testing:

```python
# In run_weekly_report(), comment out:
# success = await send_to_slack(slack_payload)

# And add:
print(json.dumps(slack_payload, indent=2))
```

## Maintenance

### Updating metrics

To add new metrics:
1. Add query in `fetch_weekly_analytics()`
2. Include in `analytics['aggregate']` dict
3. Update `format_slack_message()` to display new metric
4. Update validation in `validate_weekly_data()`

### Changing report frequency

To change from weekly to daily/monthly:
1. Update `get_previous_week_range()` function
2. Adjust scheduler cron expression
3. Update report title in Slack message

## Security

- Webhook URL is stored in `.env` (not committed to git)
- No sensitive data is logged
- PII (emails, names) is only sent to authorized Slack channel
- Database queries use parameterized queries (SQL injection safe)

## Support

For issues or questions:
1. Check logs: `weekly_analytics_report.log`
2. Review plan document: `WEEKLY_ANALYTICS_REPORT_PLAN.md`
3. Verify environment variables are set
4. Test database connectivity

---

## Quick Reference

| Item | Value |
|------|-------|
| **Script** | `weekly_analytics_report.py` |
| **Schedule** | Every Monday at 9:00 AM CT |
| **Report Period** | Previous Sunday-Saturday |
| **Filter** | `plan_type = 'paid_premium'` |
| **Log File** | `weekly_analytics_report.log` |
| **Env Var** | `ANALYTICS_SLACK_WEBHOOK_URL` |
| **Python Version** | 3.9+ |
| **Timezone** | America/Chicago (CT) |
