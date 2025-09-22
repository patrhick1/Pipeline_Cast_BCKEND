"""
Test script for Admin Nylas OAuth Flow
This demonstrates the complete flow for connecting an admin email account via Nylas
"""

import requests
import json
import webbrowser

# Configuration
BASE_URL = "http://localhost:8000"
SESSION_COOKIE = "pgl_session_id=eyJ1c2VybmFtZSI6ICJwYXNjaGFsQDNyZGJyYWluLmNvIiwgInJvbGUiOiAiYWRtaW4iLCAicGVyc29uX2lkIjogMzAsICJmdWxsX25hbWUiOiAiUEdMIEFkbWluaXN0cmF0b3IiLCAic3RyaXBlX2N1c3RvbWVyX2lkIjogbnVsbCwgInNlc3Npb25fY3JlYXRlZF9hdCI6ICIyMDI1LTA5LTIxVDAwOjQ5OjIyLjc5MjE3OCswMDowMCIsICJsYXN0X2FjdGl2aXR5IjogIjIwMjUtMDktMjFUMDA6NTk6MzUuNjgxNjgzKzAwOjAwIn0=.aM9N-A.A-lnh2SmQAxxVrTYWE67fIqR5XM"

print("=" * 70)
print("ADMIN NYLAS OAUTH FLOW TEST")
print("=" * 70)

# Step 1: Initialize OAuth flow
print("\n[1] Initiating Nylas OAuth flow for admin account...")
print("-" * 50)

url = f"{BASE_URL}/api/admin/sending-accounts/nylas/authorize"
headers = {
    "Cookie": SESSION_COOKIE,
    "Accept": "application/json"
}
params = {
    "provider": "google",  # Can be 'google', 'microsoft', etc.
    # "login_hint": "admin@example.com"  # Optional: pre-fill email
}

try:
    response = requests.get(url, headers=headers, params=params)
    response.raise_for_status()
    data = response.json()

    print(f"✓ Status Code: {response.status_code}")
    print(f"✓ Authorization URL received")
    print(f"✓ State token: {data['state'][:20]}...")

    auth_url = data['authorization_url']
    state = data['state']

    print("\n[2] OAuth URL Details:")
    print("-" * 50)
    print(f"Provider: Google")
    print(f"Redirect URI: {BASE_URL}/api/admin/sending-accounts/nylas/callback")
    print(f"Scopes: Gmail send and modify")

    print("\n[3] Next Steps:")
    print("-" * 50)
    print("1. Open the authorization URL in a browser")
    print("2. Sign in with the admin Google account")
    print("3. Grant permissions to the application")
    print("4. You'll be redirected to the callback URL with an authorization code")
    print("5. The callback will exchange the code for a grant_id")
    print("6. A new admin_sending_account will be created")

    print("\n[4] Authorization URL:")
    print("-" * 50)
    print(auth_url)

    # Optionally open in browser
    open_browser = input("\nDo you want to open the authorization URL in your browser? (y/n): ")
    if open_browser.lower() == 'y':
        webbrowser.open(auth_url)
        print("\n✓ Opened in browser. Please complete the authorization flow.")
        print("\nAfter authorization, the callback URL will:")
        print("- Exchange the code for a Nylas grant_id")
        print("- Create an admin_sending_account record")
        print("- Redirect to the admin dashboard with success/error message")

    print("\n[5] Expected Callback Response:")
    print("-" * 50)
    print("Success: Redirects to /admin/dashboard?new_account=<email>")
    print("Error (exists): Redirects to /admin/dashboard?error=account_exists")
    print("Error (failed): Redirects to /admin/dashboard?error=oauth_failed")

except requests.exceptions.RequestException as e:
    print(f"✗ Error: {e}")
    if hasattr(e, 'response') and e.response:
        print(f"Response: {e.response.text}")

print("\n" + "=" * 70)
print("TEST COMPLETE")
print("=" * 70)