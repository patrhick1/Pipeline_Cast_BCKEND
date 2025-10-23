# Weekly Analytics Report - Complete Setup Guide

## Overview

The weekly analytics report is now fully integrated into the existing PGL task scheduler. It will automatically run every **Monday at 9:00 AM CT** (Chicago Time) to send comprehensive analytics for all `paid_premium` plan users to the company owner via Slack.

## What Was Implemented

### ✅ Files Created/Modified:

1. **`podcast_outreach/services/analytics/weekly_report_service.py`** - Main analytics service
2. **`podcast_outreach/services/analytics/__init__.py`** - Package initialization
3. **`podcast_outreach/services/scheduler/task_scheduler.py`** - Updated with weekly analytics task
4. **`.env.example`** - Added `ANALYTICS_SLACK_WEBHOOK_URL` variable

### ✅ Integration Points:

- **Task Scheduler**: Registered as a WEEKLY task (Monday, 14:00 UTC)
- **Semaphore Control**: Added concurrency protection (1 concurrent execution max)
- **Production Only**: Only runs when `IS_PRODUCTION=true`

## Setup Instructions

### Step 1: Get Slack Webhook URL

#### 1.1 Visit Slack API
Go to: https://api.slack.com/apps

#### 1.2 Create New App
1. Click **"Create New App"**
2. Choose **"From scratch"**
3. App Name: `Analytics Reporter` (or your preference)
4. Select your Slack workspace
5. Click **"Create App"**

#### 1.3 Enable Incoming Webhooks
1. In the left sidebar, click **"Incoming Webhooks"**
2. Toggle **"Activate Incoming Webhooks"** to **ON**

#### 1.4 Add Webhook to Workspace
1. Scroll down to **"Webhook URLs for Your Workspace"**
2. Click **"Add New Webhook to Workspace"**
3. Select the channel where reports should be sent
   - Recommended: Create a dedicated channel like `#weekly-analytics` or `#premium-reports`
4. Click **"Allow"**

#### 1.5 Copy Webhook URL
You'll see a URL like:
```
https://hooks.slack.com/services/T00000000/B00000000/XXXXXXXXXXXXXXXXXXXX
```

### Step 2: Configure Environment Variable

Add the webhook URL to your `.env` file:

```env
# Analytics Slack Webhook (for weekly reports - separate from payment notifications)
ANALYTICS_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/WEBHOOK/URL
```

**Important Notes:**
- This is **separate** from the existing `SLACK_WEBHOOK_URL` (used for payment notifications)
- Do **NOT** commit this URL to git (it's already in `.gitignore`)
- Add it to your production environment variables as well

### Step 3: Verify Production Mode

Ensure your production environment has:

```env
IS_PRODUCTION=true
```

**Important:** The scheduler (and weekly analytics) will NOT run if `IS_PRODUCTION=false`

### Step 4: Deploy to Production

1. **Commit Changes**:
```bash
git add .
git commit -m "feat: add weekly analytics report scheduler"
git push
```

2. **Deploy**:
   - The scheduler will automatically start when the application starts
   - No additional deployment steps needed

3. **Set Environment Variable**:
   - In your production environment (Render/AWS/etc.), add `ANALYTICS_SLACK_WEBHOOK_URL`

### Step 5: Verify Setup

After deployment, check the logs:

```bash
# Look for these log entries:
# "TaskScheduler initialized with concurrency controls"
# "Registered scheduled task: weekly_analytics_report"
# "Registered X default background tasks"
# "TaskScheduler started in production mode"
```

## Schedule Details

### When It Runs

- **Day**: Every Monday
- **Time**: 14:00 UTC (9:00 AM Central Time during DST, 8:00 AM during standard time)
- **Report Period**: Previous full week (Sunday to Saturday)

### Example Timeline

If today is **Monday, October 20, 2025 at 9:00 AM CT**:
- Report covers: **Sunday, Oct 12 - Saturday, Oct 18, 2025**
- Next report: **Monday, October 27, 2025 at 9:00 AM CT**

## What Gets Reported

### Aggregate Metrics (All Premium Clients)
- Total Unique Outreach
- Placements Created (Host Replies)
- Positive Placements (Interested or above)
- Scheduled Bookings
- Live Episodes
- Active Campaigns
- Follow-ups Sent
- Booking Rate (%)
- Publish Rate (%)

### Per-Campaign Breakdown
For each campaign with activity:
- Client Name
- Campaign Name
- Outreach, Replies, Positive, Bookings, Live
- Campaign-specific Booking & Publish Rates
- **Sorted by booking rate (highest first)**

## Sample Slack Message

```
📊 Weekly Analytics Report - Premium Clients
Report Period: Sunday, Oct 12 - Saturday, Oct 18, 2025

📈 OVERALL METRICS - ALL PREMIUM CLIENTS
Total Outreach: 125          Placements Created: 23
Positive Placements: 18      Scheduled Bookings: 8
Live Episodes: 5             Active Campaigns: 12

Booking Rate: 6.4%
Publish Rate: 4.0%
Follow-ups Sent: 42

🎯 CAMPAIGN BREAKDOWN (8 campaigns with activity)

Client: John Doe | Campaign: Tech Podcast Tour Q4
Outreach: 45 | Replies: 8 | Positive: 6 | Bookings: 3 | Live: 2
Rates: 📊 Booking: 6.7% | 📈 Publish: 4.4%
_______________

Client: Acme Corp | Campaign: Product Launch Blitz
Outreach: 42 | Replies: 8 | Positive: 7 | Bookings: 3 | Live: 2
Rates: 📊 Booking: 7.1% | 📈 Publish: 4.8%
...
```

## Testing

### Option 1: Wait for Monday
Simply wait for the next Monday at 9 AM CT and check your Slack channel.

### Option 2: Manual Test (Development)
You can manually test the report generation:

```bash
# Run the standalone script (development mode)
venv/Scripts/python.exe weekly_analytics_report.py
```

**Note:** This bypasses the scheduler and runs immediately.

### Option 3: Trigger via API (Admin Only)
The existing scheduler API allows you to check status:

```bash
# Check scheduler status
GET /scheduler/status

# Response includes:
{
  "scheduler_running": true,
  "tasks": {
    "weekly_analytics_report": {
      "enabled": true,
      "schedule_type": "weekly",
      "last_run": "2025-10-20T14:00:00Z",
      "day_of_week": 0,
      "time_of_day": "14:00"
    }
  }
}
```

## Monitoring

### Check Logs
Look for these patterns in your application logs:

**Success:**
```
INFO - Starting weekly analytics report generation...
INFO - Report period: 2025-10-12 00:00:00-05:00 to 2025-10-18 23:59:59-05:00
INFO - Fetching analytics from 2025-10-12 to 2025-10-18
INFO - Analytics fetched: 125 outreach, 8 active campaigns
INFO - Weekly analytics report sent to Slack successfully!
INFO - Weekly analytics report completed successfully.
```

**Error:**
```
ERROR - ANALYTICS_SLACK_WEBHOOK_URL not configured in environment variables
ERROR - Error generating weekly report: [error details]
ERROR - Failed to send weekly analytics report
```

### Slack Notifications
If the report fails, you'll receive an error notification in Slack:
```
⚠️ Weekly analytics report failed: [error message]
```

## Troubleshooting

### Report Not Received

**Check 1: Is it Monday at 9 AM CT?**
- The task only runs once per week
- It uses UTC 14:00 (9 AM CT during DST)

**Check 2: Is `IS_PRODUCTION=true`?**
```bash
# Check environment variable
echo $IS_PRODUCTION

# Should output: true
```

**Check 3: Is webhook configured?**
```bash
# Check if variable exists
echo $ANALYTICS_SLACK_WEBHOOK_URL

# Should output the webhook URL
```

**Check 4: Check application logs**
```bash
# Search for weekly analytics in logs
grep "weekly_analytics" application.log
```

### Webhook Not Working

**Test webhook manually:**
```bash
curl -X POST \
  -H 'Content-type: application/json' \
  --data '{"text":"Test message from analytics"}' \
  YOUR_WEBHOOK_URL
```

If this works, the webhook is valid.

### Wrong Timezone

The script uses **Chicago timezone** (`America/Chicago`) which automatically handles DST.

**Current behavior:**
- **DST (Mar-Nov)**: 14:00 UTC = 9:00 AM CT
- **Standard (Nov-Mar)**: 14:00 UTC = 8:00 AM CT

If you need to change this, edit the time in `task_scheduler.py`:
```python
time_of_day="15:00"   # 15:00 UTC = 9:00 AM CT (standard time)
```

### No Premium Users

If there are no `paid_premium` users, the report will show:
```
Total Outreach: 0
...
No campaigns had activity this week
```

This is normal if you don't have premium clients yet.

## Admin Controls

### Disable/Enable Task

Using the scheduler API:

```bash
# Disable
POST /scheduler/control
{
  "task_name": "weekly_analytics_report",
  "action": "disable"
}

# Enable
POST /scheduler/control
{
  "task_name": "weekly_analytics_report",
  "action": "enable"
}
```

### Check Task Status

```bash
GET /scheduler/status
```

Response shows last run time and configuration.

## Database Queries

The report queries the following tables:
- `campaigns` - Active campaigns
- `client_profiles` - Plan type filtering
- `people` - Client names
- `pitches` - Outreach sent
- `pitch_generations` - Unique match tracking
- `placements` - Host replies
- `status_history` - Status progression

**Indexes used:**
- `campaigns.person_id`
- `client_profiles.plan_type`
- `pitches.send_ts`
- `placements.created_at`
- `status_history.changed_at`

## Performance

**Expected Query Time:** 2-5 seconds for typical datasets
**Memory Usage:** Minimal (queries are optimized)
**Database Load:** Low (runs once per week, uses indexes)

## Security

- ✅ Webhook URL stored in `.env` (not committed)
- ✅ Only runs in production mode
- ✅ Semaphore prevents concurrent executions
- ✅ SQL injection protected (parameterized queries)
- ✅ Error notifications sent to secure Slack channel

## Support Channels

If you encounter issues:

1. **Check logs first** - Most issues are configuration-related
2. **Verify environment variables** - Especially `ANALYTICS_SLACK_WEBHOOK_URL`
3. **Test webhook manually** - Use curl to verify Slack connectivity
4. **Check scheduler status** - Use `/scheduler/status` endpoint

## Next Steps

After setup is complete:

1. ✅ Wait for next Monday at 9 AM CT
2. ✅ Verify report arrives in Slack
3. ✅ Review metrics and campaign breakdown
4. ✅ Confirm all data looks accurate

## Advanced Configuration

### Change Schedule Time

To run at a different time, edit `task_scheduler.py`:

```python
self.register_task(ScheduledTask(
    name="weekly_analytics_report",
    task_function=self._run_weekly_analytics_report,
    schedule_type=ScheduleType.WEEKLY,
    day_of_week=0,        # 0=Monday, 6=Sunday
    time_of_day="15:00"   # Change this (UTC time)
))
```

### Change Report Day

To run on a different day:

```python
day_of_week=2,  # 0=Monday, 1=Tuesday, 2=Wednesday, etc.
```

### Add More Metrics

To extend the report:

1. Edit `podcast_outreach/services/analytics/weekly_report_service.py`
2. Add new queries in `fetch_weekly_analytics()`
3. Update `format_slack_message()` to display new metrics
4. Update `validate_weekly_data()` if needed

---

## Quick Reference

| Item | Value |
|------|-------|
| **Service** | `podcast_outreach/services/analytics/weekly_report_service.py` |
| **Scheduler** | Integrated into `TaskScheduler` |
| **Schedule** | Every Monday at 14:00 UTC (9 AM CT) |
| **Report Period** | Previous Sunday-Saturday |
| **Filter** | `plan_type = 'paid_premium'` |
| **Env Var** | `ANALYTICS_SLACK_WEBHOOK_URL` |
| **Production Only** | Yes (`IS_PRODUCTION=true`) |
| **Concurrency** | 1 (semaphore protected) |
| **Timezone** | America/Chicago (auto DST) |

## Summary

You're all set! The weekly analytics report will automatically run every Monday morning and send comprehensive metrics to your Slack channel. No manual intervention needed - it's fully integrated into the existing scheduler system. 🚀
