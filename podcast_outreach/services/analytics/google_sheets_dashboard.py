"""
Google Sheets Dashboard Data Fetcher

Fetches weekly dashboard metrics from a Google Sheet to include in the
weekly analytics report sent every Monday at 9:00 AM CT.
"""

import os
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from zoneinfo import ZoneInfo

from podcast_outreach.integrations.google_sheets import GoogleSheetsService

logger = logging.getLogger(__name__)

# Chicago timezone for consistency with weekly report
CT = ZoneInfo("America/Chicago")

# Spreadsheet configuration
SPREADSHEET_ID = os.getenv('PIPELINECAST_DASHBOARD_SPREADSHEET_ID', '18m8y0KA6c3NM5mhpHH2wIKhnwBOsWlP8fQi6_sSp5_Y')
SHEET_NAME = 'Sales Dashboard'  # The sheet containing weekly metrics


def get_monday_date_string(start_date: datetime) -> List[str]:
    """
    Generate Monday date string to match "Week Starting" row in the Google Sheet.

    The sheet's "Week Starting" row (row 3) contains Monday dates.
    Analytics week starts on Sunday, so we add 1 day to get the Monday.

    Args:
        start_date: The Sunday that starts the analytics week

    Returns:
        list: Possible date formats for the Monday (e.g., ["10/6/25", "10/06/25", "10/6/2025"])
    """
    # Add 1 day to get Monday
    monday_date = start_date + timedelta(days=1)

    # Generate various date formats the sheet might use
    # Common format in sheet: "9/1/25", "10/6/25" (no leading zeros, 2-digit year)
    formats = []

    # Format 1: M/D/YY (most common in the sheet)
    if os.name == 'nt':
        formats.append(monday_date.strftime('%#m/%#d/%y'))
    else:
        formats.append(monday_date.strftime('%-m/%-d/%y'))

    # Format 2: MM/DD/YY (with leading zeros)
    formats.append(monday_date.strftime('%m/%d/%y'))

    # Format 3: M/D/YYYY (4-digit year)
    if os.name == 'nt':
        formats.append(monday_date.strftime('%#m/%#d/%Y'))
    else:
        formats.append(monday_date.strftime('%-m/%-d/%Y'))

    # Format 4: MM/DD/YYYY
    formats.append(monday_date.strftime('%m/%d/%Y'))

    return formats


def find_week_column(week_starting_row: List[str], target_dates: List[str]) -> Optional[int]:
    """
    Find the column index for the specified week by matching the "Week Starting" date.

    Args:
        week_starting_row: Row 3 from the sheet containing Monday dates
        target_dates: List of possible date format strings to match

    Returns:
        int: Column index (0-based) or None if not found
    """
    for idx, cell in enumerate(week_starting_row):
        cell_str = str(cell).strip()
        for target in target_dates:
            if cell_str == target:
                logger.info(f"Found week column at index {idx}: '{cell}' matches '{target}'")
                return idx

    logger.warning(f"Could not find week column matching any of: {target_dates}")
    logger.info(f"Available dates in Week Starting row: {week_starting_row}")
    return None


async def fetch_dashboard_data(start_date: datetime, end_date: datetime) -> Optional[Dict[str, Any]]:
    """
    Fetch dashboard metrics from Google Sheet for the specified week.

    The sheet uses Monday-Sunday weeks, while analytics uses Sunday-Saturday.
    They share overlapping days (Mon-Sat), so we match by finding the Monday
    that equals analytics start_date (Sunday) + 1 day.

    Args:
        start_date: Start of the analytics week (Sunday)
        end_date: End of the analytics week (Saturday)

    Returns:
        dict: Dashboard data or None if unavailable
    """
    try:
        logger.info(f"Fetching dashboard data for analytics week: {start_date.date()} to {end_date.date()}")

        # Initialize Google Sheets service
        sheets_service = GoogleSheetsService()

        # Read the entire sheet (first 20 rows should cover all metrics)
        range_name = f"{SHEET_NAME}!A1:Z20"
        data = sheets_service.read_sheet(SPREADSHEET_ID, range_name)

        if not data or len(data) < 4:
            logger.error("No data or insufficient rows returned from Google Sheet")
            return None

        # Row 3 (index 2) contains "Week Starting" dates (Mondays)
        week_starting_row = data[2] if len(data) > 2 else []

        # Find the column for our week by matching the Monday date
        target_dates = get_monday_date_string(start_date)
        week_column_idx = find_week_column(week_starting_row, target_dates)

        if week_column_idx is None:
            logger.error(f"Could not find column for week starting Monday {(start_date + timedelta(days=1)).date()}")
            logger.info(f"Target dates tried: {target_dates}")
            logger.info(f"Available Week Starting dates: {week_starting_row[:15]}")
            return None

        logger.info(f"Found matching column at index {week_column_idx}")

        # Get week label from row 1 for display
        week_label = data[0][week_column_idx] if len(data[0]) > week_column_idx else f"Week {week_column_idx}"

        # Extract metrics from specified rows
        metrics = {}

        # Row 8: Total Lead List Size (index 7 in 0-based)
        if len(data) > 7:
            row_label = data[7][0] if len(data[7]) > 0 else "Total Lead List Size"
            row_value = data[7][week_column_idx] if len(data[7]) > week_column_idx else "N/A"
            metrics['total_lead_size'] = {
                'label': str(row_label).strip(),
                'value': str(row_value).strip()
            }

        # Row 9: Content Posted (index 8 in 0-based)
        if len(data) > 8:
            row_label = data[8][0] if len(data[8]) > 0 else "Content Posted"
            row_value = data[8][week_column_idx] if len(data[8]) > week_column_idx else "N/A"
            metrics['content_posted'] = {
                'label': str(row_label).strip(),
                'value': str(row_value).strip()
            }

        # Rows 11-17 (indices 10-16 in 0-based): LinkedIn metrics
        # Row 11: Connects sent
        # Row 12: Connected
        # Row 13: Total replies
        # Row 14: Positive replies
        # Row 15: Meetings booked
        # Row 16: Post Meeting Pipeline
        # Row 17: Sales
        metrics['additional_metrics'] = []
        for row_idx in range(10, 17):  # 10-16 inclusive (rows 11-17)
            if len(data) > row_idx:
                row_label = data[row_idx][0] if len(data[row_idx]) > 0 else f"Metric {row_idx + 1}"
                row_value = data[row_idx][week_column_idx] if len(data[row_idx]) > week_column_idx else "N/A"

                # Only include if there's a meaningful label
                if row_label and str(row_label).strip():
                    metrics['additional_metrics'].append({
                        'label': str(row_label).strip(),
                        'value': str(row_value).strip()
                    })

        logger.info(f"Successfully fetched dashboard metrics from column {week_column_idx}")

        return {
            'week_label': str(week_label).strip(),
            'week_starting': week_starting_row[week_column_idx] if week_column_idx < len(week_starting_row) else "",
            'metrics': metrics
        }

    except FileNotFoundError:
        logger.error("Google Application Credentials file not found")
        return None
    except Exception as e:
        logger.exception(f"Error fetching dashboard data from Google Sheets: {e}")
        return None


def format_dashboard_for_slack(dashboard_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Format dashboard data into Slack blocks.

    Args:
        dashboard_data: Dashboard data from fetch_dashboard_data()

    Returns:
        list: Slack blocks for the dashboard section
    """
    if not dashboard_data:
        return []

    metrics = dashboard_data.get('metrics', {})
    week_label = dashboard_data.get('week_label', 'Current Week')

    blocks = [
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*📊 PIPELINE CAST WEEKLY DASHBOARD* - {week_label}"
            }
        }
    ]

    # Add key metrics (Total Lead Size and Content Posted)
    fields = []

    if 'total_lead_size' in metrics:
        metric = metrics['total_lead_size']
        fields.append({
            "type": "mrkdwn",
            "text": f"*{metric['label']}:*\n{metric['value']}"
        })

    if 'content_posted' in metrics:
        metric = metrics['content_posted']
        fields.append({
            "type": "mrkdwn",
            "text": f"*{metric['label']}:*\n{metric['value']}"
        })

    # Add additional metrics
    for metric in metrics.get('additional_metrics', []):
        fields.append({
            "type": "mrkdwn",
            "text": f"*{metric['label']}:*\n{metric['value']}"
        })

    # Add fields in groups (Slack allows max 10 fields per section)
    if fields:
        # Split into chunks of 10
        for i in range(0, len(fields), 10):
            blocks.append({
                "type": "section",
                "fields": fields[i:i+10]
            })

    return blocks
