# PGL Weekly Dashboard Integration - Setup Guide

## Overview

This integration adds PGL Weekly Dashboard data from a Google Sheet to the existing Monday 9am CT weekly analytics report sent to Slack.

## What Was Added

### 1. New Service: `google_sheets_dashboard.py`
Location: `podcast_outreach/services/analytics/google_sheets_dashboard.py`

**Features:**
- Fetches data from specific rows in the Google Sheet
- Automatically matches the correct week column based on report date range
- Extracts metrics from:
  - Row 8: Total Lead Size
  - Row 9: Content Posted
  - Rows 11-17: Additional metrics
- Formats data for Slack display

### 2. Updated Service: `weekly_report_service.py`
Location: `podcast_outreach/services/analytics/weekly_report_service.py`

**Changes:**
- Integrated dashboard data fetching into `fetch_weekly_analytics()`
- Added dashboard section to Slack message formatting
- Dashboard appears AFTER campaign breakdown section
- Graceful degradation: report continues if Google Sheets is unavailable

### 3. Test Script
Location: `test_dashboard_integration.py`

**Purpose:**
- Verify Google Sheets API connectivity
- Test week column matching logic
- Validate data extraction
- Check Slack formatting
- Full integration test

## Setup Instructions

### Step 1: Share Google Sheet with Service Account

The Google Service Account needs read access to your spreadsheet.

1. **Find your service account email:**
   - Open your `GOOGLE_APPLICATION_CREDENTIALS` JSON file
   - Look for the `client_email` field
   - It will look like: `your-service-account@project-id.iam.gserviceaccount.com`

2. **Share the spreadsheet:**
   - Open your Google Sheet: https://docs.google.com/spreadsheets/d/18m8y0KA6c3NM5mhpHH2wIKhnwBOsWlP8fQi6_sSp5_Y/edit
   - Click the "Share" button (top right)
   - Add the service account email
   - Set permission to "Viewer" (read-only)
   - Uncheck "Notify people" (service accounts don't need notifications)
   - Click "Share"

### Step 2: Configure Environment Variables

Add to your `.env` file:

```env
# Google Sheets Configuration
GOOGLE_APPLICATION_CREDENTIALS=path/to/your/service-account-key.json
PGL_DASHBOARD_SPREADSHEET_ID=18m8y0KA6c3NM5mhpHH2wIKhnwBOsWlP8fQi6_sSp5_Y
```

**Notes:**
- `GOOGLE_APPLICATION_CREDENTIALS` should already be set if you're using Google Sheets elsewhere
- `PGL_DASHBOARD_SPREADSHEET_ID` is optional (defaults to the ID shown above)

### Step 3: Verify Sheet Structure

The code expects your Google Sheet to be organized as follows:

**Column Layout:**
- Column A: Metric labels/names
- Columns B+: Week data (e.g., "Week of Oct 12", "10/12/2025", etc.)

**Row Layout:**
- Row 1: Header row with week labels
- Row 8: Total Lead Size
- Row 9: Content Posted
- Rows 11-17: Additional metrics

**Week Label Formats Supported:**
The code automatically matches these formats:
- "Week of Oct 12"
- "10/12/2025"
- "Week of 10/12"
- "Oct 12"

### Step 4: Test the Integration

Run the test script:

```bash
cd "C:\Users\ebube\Documents\PodcastGuestLaunch_BackEnd"
venv/Scripts/python.exe test_dashboard_integration.py
```

**Expected Output:**
All 5 tests should pass:
- [PASS] Google Sheets Connection
- [PASS] Week Label Generation
- [PASS] Dashboard Data Fetch
- [PASS] Slack Formatting
- [PASS] Full Integration

If tests fail, check:
1. Service account has access to the sheet
2. Environment variables are set correctly
3. Sheet structure matches expected format
4. Week column exists for the test date range

## How It Works

### Automatic Scheduling

The dashboard data is automatically included in the existing weekly analytics report:
- **When:** Every Monday at 9:00 AM CT (14:00 UTC)
- **Trigger:** Task scheduler (`task_scheduler.py` line 214-221)
- **Service:** `weekly_report_service.generate_weekly_report()`

### Week Matching Logic

1. Report determines the previous week range (Sunday to Saturday)
2. Generates possible week label formats from the Sunday date
3. Searches the Google Sheet header row for matching column
4. Extracts data from that column for the specified rows

### Slack Message Structure

The report now includes:
1. **Header:** Weekly Analytics Report title and date range
2. **Overall Metrics:** Aggregate data for all premium clients
3. **Campaign Breakdown:** Per-campaign metrics with activity
4. **PGL Weekly Dashboard:** ← NEW SECTION
   - Total Lead Size
   - Content Posted
   - Additional metrics (rows 11-17)
5. **Footer:** Generated timestamp

### Error Handling

The integration is designed to be non-disruptive:
- If Google Sheets is unavailable, the report continues without dashboard data
- Errors are logged but don't block the main analytics report
- Slack webhook receives the report even if dashboard fetch fails

## Troubleshooting

### Error: "The caller does not have permission"

**Cause:** Service account doesn't have access to the spreadsheet

**Fix:**
1. Share the spreadsheet with your service account email
2. Set permission to "Viewer"
3. Run the test script to verify

### Error: "Could not find week column"

**Cause:** Week label in sheet doesn't match expected formats

**Fix:**
1. Check your sheet's header row (row 1)
2. Ensure week columns use one of these formats:
   - "Week of Oct 12"
   - "10/12/2025"
   - "Week of 10/12"
   - "Oct 12"
3. Or update `get_week_label()` in `google_sheets_dashboard.py` to include your format

### Dashboard not appearing in Slack

**Check:**
1. Review logs for errors: `weekly_analytics_report.log`
2. Run test script to verify data fetching
3. Ensure `PGL_DASHBOARD_SPREADSHEET_ID` is correct
4. Verify service account has access

### Wrong data displayed

**Check:**
1. Verify row numbers in sheet match code expectations:
   - Row 8 = Total Lead Size
   - Row 9 = Content Posted
   - Rows 11-17 = Additional metrics
2. Check that week column is correctly identified
3. Run test script to see what data is being fetched

## Modifying the Integration

### Change which rows are extracted

Edit `fetch_dashboard_data()` in `google_sheets_dashboard.py`:

```python
# Example: Add row 10
if len(data) > 9:
    row_label = data[9][0] if len(data[9]) > 0 else "Row 10 Metric"
    row_value = data[9][week_column_idx] if len(data[9]) > week_column_idx else "N/A"
    metrics['row_10_metric'] = {
        'label': str(row_label).strip(),
        'value': str(row_value).strip()
    }
```

### Change sheet name

If your data is not in "Sheet1", update the `SHEET_NAME` constant:

```python
SHEET_NAME = 'YourSheetName'  # Default: 'Sheet1'
```

### Change formatting in Slack

Edit `format_dashboard_for_slack()` in `google_sheets_dashboard.py` to modify how the data appears in Slack.

## Maintenance

### Weekly Operation

No manual intervention needed. The system automatically:
1. Runs every Monday at 9:00 AM CT
2. Calculates previous week date range
3. Fetches matching column from Google Sheet
4. Includes data in Slack report

### Monitoring

Check logs for issues:
```bash
# View recent logs
tail -f weekly_analytics_report.log

# Check for dashboard errors
grep "dashboard" weekly_analytics_report.log
```

### Updates

If you change the Google Sheet structure:
1. Update row numbers in `fetch_dashboard_data()`
2. Run test script to verify changes
3. Update this documentation

## Support

For issues:
1. Run test script to diagnose: `python test_dashboard_integration.py`
2. Check logs: `weekly_analytics_report.log`
3. Verify environment variables are set
4. Ensure service account has sheet access

## Summary

**Files Created:**
- `podcast_outreach/services/analytics/google_sheets_dashboard.py`
- `test_dashboard_integration.py`
- `PGL_DASHBOARD_SETUP.md` (this file)

**Files Modified:**
- `podcast_outreach/services/analytics/weekly_report_service.py`
- `.env.example`

**Environment Variables Added:**
- `PGL_DASHBOARD_SPREADSHEET_ID` (optional, has default)

**Scheduled Task:**
- Runs automatically every Monday 9am CT
- No changes to scheduler needed (already configured)

**Next Steps:**
1. Share Google Sheet with service account
2. Set environment variables
3. Run test script to verify
4. Wait for next Monday or manually trigger report to see results
