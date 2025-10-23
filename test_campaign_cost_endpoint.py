r"""
Test script for the campaign AI cost breakdown endpoint.

This script tests the new /ai-usage/campaign/{campaign_id} endpoint
to verify end-to-end cost tracking functionality.

Usage:
    venv\Scripts\python.exe test_campaign_cost_endpoint.py
"""

import requests
import json
from datetime import datetime, timedelta
from typing import Optional
import sys
import os

# Set UTF-8 encoding for Windows console
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# Try to import configuration from test_config.py
try:
    from test_config import (
        BASE_URL,
        TEST_CAMPAIGN_ID,
        START_DATE,
        END_DATE,
        ADMIN_EMAIL,
        ADMIN_PASSWORD
    )
    print("✅ Loaded configuration from test_config.py")
except ImportError:
    print("⚠️  No test_config.py found. Using default values.")
    print("Create test_config.py from test_config_example.py for custom configuration.\n")

    # Default configuration
    BASE_URL = "http://localhost:8000"
    TEST_CAMPAIGN_ID = None
    START_DATE = None
    END_DATE = None
    ADMIN_EMAIL = None
    ADMIN_PASSWORD = None

# API endpoint
API_ENDPOINT = "/ai-usage/campaign"


def login(email: str, password: str) -> requests.Session:
    """
    Login to get an authenticated session.

    Args:
        email: Admin email
        password: Admin password

    Returns:
        Authenticated requests.Session object
    """
    session = requests.Session()

    # The auth endpoint uses OAuth2 form data format
    login_url = f"{BASE_URL}/auth/token"
    login_data = {
        "username": email,  # OAuth2 uses 'username' field
        "password": password
    }

    print(f"🔐 Logging in as {email}...")
    # Use form data instead of JSON
    response = session.post(login_url, data=login_data)

    if response.status_code == 200:
        print("✅ Login successful!")
        return session
    else:
        print(f"❌ Login failed: {response.status_code}")
        print(f"Response: {response.text}")
        sys.exit(1)


def test_campaign_cost_endpoint(
    campaign_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    session: Optional[requests.Session] = None
):
    """
    Test the campaign cost breakdown endpoint.

    Args:
        campaign_id: UUID of campaign to test
        start_date: Optional start date (YYYY-MM-DD)
        end_date: Optional end date (YYYY-MM-DD)
        session: Authenticated session (if None, will attempt unauthenticated request)
    """
    # Build URL
    url = f"{BASE_URL}{API_ENDPOINT}/{campaign_id}"

    # Build query parameters
    params = {}
    if start_date:
        params['start_date'] = start_date
    if end_date:
        params['end_date'] = end_date

    # Make request
    print(f"\n📊 Testing Campaign Cost Endpoint")
    print(f"URL: {url}")
    print(f"Params: {params if params else 'None'}")
    print("-" * 60)

    if session:
        response = session.get(url, params=params)
    else:
        response = requests.get(url, params=params)

    # Check response
    print(f"Status Code: {response.status_code}")

    if response.status_code == 200:
        print("✅ Request successful!\n")

        # Parse and display results
        data = response.json()

        print("=" * 60)
        print("CAMPAIGN COST BREAKDOWN")
        print("=" * 60)

        print(f"\n📋 Campaign ID: {data.get('campaign_id')}")
        print(f"💰 Total AI Cost: ${data.get('total_ai_cost', 0):.6f}")

        # Date range
        date_range = data.get('date_range', {})
        if date_range.get('start_date') or date_range.get('end_date'):
            print(f"📅 Date Range: {date_range.get('start_date', 'N/A')} to {date_range.get('end_date', 'N/A')}")

        # Cost breakdown by stage
        print("\n" + "=" * 60)
        print("COST BY STAGE")
        print("=" * 60)

        cost_breakdown = data.get('cost_breakdown', {})
        for stage, details in cost_breakdown.items():
            if details.get('total_cost', 0) > 0:
                print(f"\n🔹 {stage.upper()}")
                print(f"   Total Cost: ${details['total_cost']:.6f}")
                print(f"   Calls: {details['total_calls']}")
                print(f"   Tokens: {details['total_tokens']:,}")

                # Show workflows in this stage
                workflows = details.get('workflows', [])
                if workflows:
                    print(f"   Workflows:")
                    for workflow in workflows[:3]:  # Show top 3
                        print(f"      • {workflow['workflow']}: ${workflow['total_cost']:.6f} ({workflow['calls']} calls)")

        # Metrics
        print("\n" + "=" * 60)
        print("KEY METRICS")
        print("=" * 60)

        metrics = data.get('metrics', {})

        # Funnel Metrics
        print("\n" + "=" * 60)
        print("FUNNEL METRICS")
        print("=" * 60)

        funnel = metrics.get('funnel_metrics', {})
        print(f"\n🔍 Podcasts Discovered: {funnel.get('podcasts_discovered', 0)}")
        print(f"📊 With AI Activity: {funnel.get('podcasts_with_ai_activity', 0)}")
        print(f"📤 Pitches Sent: {funnel.get('pitches_sent', 0)}")
        print(f"💬 Responses Received: {funnel.get('responses_received', 0)}")
        print(f"✅ Placements Confirmed: {funnel.get('placements_confirmed', 0)}")

        # Calculate conversion rates
        discovered = funnel.get('podcasts_discovered', 0)
        sent = funnel.get('pitches_sent', 0)
        responses = funnel.get('responses_received', 0)
        placements = funnel.get('placements_confirmed', 0)

        if discovered > 0 and sent > 0:
            print(f"\n📈 Conversion Rates:")
            print(f"   • Discovery → Pitch: {(sent/discovered)*100:.1f}%")
            if sent > 0 and responses > 0:
                print(f"   • Pitch → Response: {(responses/sent)*100:.1f}%")
            if responses > 0 and placements > 0:
                print(f"   • Response → Placement: {(placements/responses)*100:.1f}%")

        # Cost Metrics
        print("\n" + "=" * 60)
        print("COST METRICS (Per Completed Podcast)")
        print("=" * 60)

        print(f"\n💵 Cost per Media (E2E): ${metrics.get('avg_cost_per_media_end_to_end', 0):.6f}")
        print(f"   (Average AI cost for one podcast that completed the journey)")

        print(f"\n💵 Cost per Pitch (generation only): ${metrics.get('avg_cost_per_pitch_generation_only', 0):.6f}")
        print(f"   (Just the pitch creation cost)")

        print(f"\n💵 Cost per Pitch (E2E): ${metrics.get('avg_cost_per_pitch_end_to_end', 0):.6f}")
        print(f"   (Total campaign cost / pitches sent)")

        # Funnel-Adjusted Costs
        print("\n" + "=" * 60)
        print("FUNNEL-ADJUSTED COSTS (TRUE ECONOMICS)")
        print("=" * 60)

        funnel_costs = metrics.get('funnel_adjusted_costs', {})
        print(f"\n💰 Cost per Response: ${funnel_costs.get('avg_cost_per_response', 0):.6f}")
        print(f"   (Includes ALL costs + drop-offs)")

        print(f"\n💰 Cost per Placement: ${funnel_costs.get('avg_cost_per_placement', 0):.6f}")
        print(f"   (TRUE cost per booking, accounting for entire funnel)")

        print(f"\n🔢 Total AI Calls: {metrics.get('total_ai_calls', 0):,}")
        print(f"🎯 Total Tokens Used: {metrics.get('total_tokens_used', 0):,}")

        # Workflow details
        print("\n" + "=" * 60)
        print("TOP WORKFLOWS BY COST")
        print("=" * 60)

        workflow_details = data.get('workflow_details', [])
        for i, workflow in enumerate(workflow_details[:5], 1):  # Top 5
            print(f"\n{i}. {workflow['workflow']}")
            print(f"   Cost: ${workflow['total_cost']:.6f}")
            print(f"   Calls: {workflow['calls']}")
            print(f"   Avg/call: ${workflow['avg_cost_per_call']:.6f}")
            print(f"   Avg time: {workflow['avg_execution_time']:.2f}s")

        # Save full response to file
        output_file = f"campaign_cost_breakdown_{campaign_id}.json"
        with open(output_file, 'w') as f:
            json.dump(data, f, indent=2)
        print(f"\n💾 Full response saved to: {output_file}")

    elif response.status_code == 401:
        print("❌ Authentication required")
        print("Please set ADMIN_EMAIL and ADMIN_PASSWORD in the script")
    elif response.status_code == 400:
        print("❌ Bad request")
        print(f"Error: {response.text}")
    elif response.status_code == 404:
        print("❌ Campaign not found or no data available")
        print(f"Response: {response.text}")
    elif response.status_code == 500:
        print("❌ Server error")
        print(f"Error: {response.text}")
    else:
        print(f"❌ Unexpected status code: {response.status_code}")
        print(f"Response: {response.text}")

    print("\n" + "=" * 60)


def test_without_campaign_id():
    """Test that endpoint properly requires campaign_id."""
    print("\n🧪 Testing endpoint without campaign_id...")

    # This should fail - testing error handling
    url = f"{BASE_URL}{API_ENDPOINT}/"
    response = requests.get(url)

    print(f"Status Code: {response.status_code}")
    if response.status_code == 404:
        print("✅ Correctly rejects request without campaign_id")
    else:
        print(f"⚠️  Unexpected response: {response.text}")


def test_with_invalid_campaign_id(session: Optional[requests.Session] = None):
    """Test endpoint with invalid UUID format."""
    print("\n🧪 Testing endpoint with invalid campaign_id...")

    invalid_id = "not-a-valid-uuid"
    url = f"{BASE_URL}{API_ENDPOINT}/{invalid_id}"

    if session:
        response = session.get(url)
    else:
        response = requests.get(url)

    print(f"Status Code: {response.status_code}")
    if response.status_code == 400:
        print("✅ Correctly rejects invalid UUID format")
        print(f"Error message: {response.json().get('detail', 'N/A')}")
    elif response.status_code == 401:
        print("⚠️  Got 401 (authentication required) - need session for this test")
    else:
        print(f"⚠️  Unexpected response: {response.text}")


def test_with_date_filters(campaign_id: str, session: Optional[requests.Session] = None):
    """Test endpoint with date range filters."""
    print("\n🧪 Testing endpoint with date filters...")

    # Test with last 30 days
    end_date = datetime.now().date()
    start_date = end_date - timedelta(days=30)

    test_campaign_cost_endpoint(
        campaign_id=campaign_id,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        session=session
    )


def get_sample_campaign_id_from_db():
    """
    Helper to fetch a sample campaign_id from the database.
    Requires database access.
    """
    try:
        import os
        from dotenv import load_dotenv
        import asyncio
        import sys

        # Add project root to path
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

        load_dotenv()

        from podcast_outreach.database.queries import campaigns as campaign_queries

        async def fetch_campaign():
            campaigns = await campaign_queries.get_all_campaigns_from_db(limit=1)
            if campaigns:
                return str(campaigns[0]['campaign_id'])
            return None

        campaign_id = asyncio.run(fetch_campaign())
        if campaign_id:
            print(f"✅ Found sample campaign: {campaign_id}")
            return campaign_id
        else:
            print("⚠️  No campaigns found in database")
            return None

    except Exception as e:
        print(f"⚠️  Could not fetch campaign from database: {e}")
        return None


def main():
    """Main test runner."""
    print("=" * 60)
    print("CAMPAIGN AI COST ENDPOINT TEST SUITE")
    print("=" * 60)

    # Get campaign_id
    campaign_id = TEST_CAMPAIGN_ID
    if not campaign_id:
        print("\n⚠️  No TEST_CAMPAIGN_ID set. Attempting to fetch from database...")
        campaign_id = get_sample_campaign_id_from_db()

    if not campaign_id:
        print("\n❌ No campaign_id available for testing.")
        print("Please set TEST_CAMPAIGN_ID in the script or ensure database has campaigns.")
        print("\nYou can find campaign IDs by running:")
        print("  SELECT campaign_id FROM campaigns LIMIT 5;")
        sys.exit(1)

    # Login if credentials provided
    session = None
    if ADMIN_EMAIL and ADMIN_PASSWORD:
        session = login(ADMIN_EMAIL, ADMIN_PASSWORD)
    else:
        print("\n⚠️  No admin credentials set. Testing without authentication...")
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD for authenticated tests.")

    # Run tests
    print("\n" + "=" * 60)
    print("TEST 1: Basic Campaign Cost Query")
    print("=" * 60)
    test_campaign_cost_endpoint(campaign_id, session=session)

    if START_DATE or END_DATE:
        print("\n" + "=" * 60)
        print("TEST 2: Campaign Cost with Date Filters")
        print("=" * 60)
        test_campaign_cost_endpoint(
            campaign_id,
            start_date=START_DATE,
            end_date=END_DATE,
            session=session
        )

    print("\n" + "=" * 60)
    print("TEST 3: Error Handling Tests")
    print("=" * 60)
    test_without_campaign_id()
    test_with_invalid_campaign_id(session=session)

    print("\n" + "=" * 60)
    print("✅ ALL TESTS COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    main()
