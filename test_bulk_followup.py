#!/usr/bin/env python3
"""
Test the bulk follow-up generation endpoint
"""

import requests
import json

# Test configuration
BASE_URL = "http://localhost:8000"
CAMPAIGN_ID = "dbe2f2a9-bed7-4175-ad72-34f608bf7b4b"
SESSION_COOKIE = "eyJ1c2VybmFtZSI6ICJwYXNjaGFsQDNyZGJyYWluLmNvIiwgInJvbGUiOiAiYWRtaW4iLCAicGVyc29uX2lkIjogMzAsICJmdWxsX25hbWUiOiAiUEdMIEFkbWluaXN0cmF0b3IiLCAic3RyaXBlX2N1c3RvbWVyX2lkIjogbnVsbCwgInNlc3Npb25fY3JlYXRlZF9hdCI6ICIyMDI1LTA5LTI1VDE5OjQzOjMyLjgyMTU4NSswMDowMCIsICJsYXN0X2FjdGl2aXR5IjogIjIwMjUtMDktMjVUMjE6MTQ6NTMuNDg2NzcyKzAwOjAwIn0=.aNWwzQ.NuJ-tejfXpRlqLY9Q_WTPaK8eYw"

def test_bulk_followup():
    """Test bulk follow-up generation"""

    url = f"{BASE_URL}/pitches/campaign/{CAMPAIGN_ID}/generate-followups-bulk?pitch_type_filter=initial&limit=50"

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    cookies = {
        "pgl_session_id": SESSION_COOKIE
    }

    print(f"Testing endpoint: {url}")

    try:
        response = requests.post(
            url,
            headers=headers,
            cookies=cookies
        )

        print(f"\nResponse Status Code: {response.status_code}")

        if response.status_code == 202:
            result = response.json()
            print("Response:")
            print(json.dumps(result, indent=2))

            if result.get("results"):
                results = result["results"]
                print(f"\nSuccessful: {len(results.get('successful', []))}")
                print(f"Failed: {len(results.get('failed', []))}")
                print(f"Skipped: {len(results.get('skipped', []))}")
        else:
            print(f"Response: {response.text}")

    except Exception as e:
        print(f"Request failed: {str(e)}")

if __name__ == "__main__":
    test_bulk_followup()