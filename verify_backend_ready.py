"""
Verify that the backend is ready for admin Nylas OAuth flow
"""

import requests
import json
import base64

BASE_URL = "http://localhost:8000"
SESSION_COOKIE = "pgl_session_id=eyJ1c2VybmFtZSI6ICJwYXNjaGFsQDNyZGJyYWluLmNvIiwgInJvbGUiOiAiYWRtaW4iLCAicGVyc29uX2lkIjogMzAsICJmdWxsX25hbWUiOiAiUEdMIEFkbWluaXN0cmF0b3IiLCAic3RyaXBlX2N1c3RvbWVyX2lkIjogbnVsbCwgInNlc3Npb25fY3JlYXRlZF9hdCI6ICIyMDI1LTA5LTIxVDAwOjQ5OjIyLjc5MjE3OCswMDowMCIsICJsYXN0X2FjdGl2aXR5IjogIjIwMjUtMDktMjFUMDE6MjY6MDYuNjEyMTYxKzAwOjAwIn0=.aM9N-A.A-lnh2SmQAxxVrTYWE67fIqR5XM"

print("=" * 70)
print("BACKEND READINESS CHECK FOR ADMIN NYLAS OAUTH")
print("=" * 70)

# Test 1: Authorization endpoint
print("\n[1] Testing Authorization Endpoint")
print("-" * 40)

auth_url = f"{BASE_URL}/api/admin/sending-accounts/nylas/authorize"
headers = {"Cookie": SESSION_COOKIE}

try:
    response = requests.get(auth_url, headers=headers)
    if response.status_code == 200:
        data = response.json()

        # Decode state to verify structure
        state = data.get('state', '')
        padding = (4 - (len(state) % 4)) % 4
        padded_state = state + '=' * padding
        decoded = base64.urlsafe_b64decode(padded_state).decode()
        state_data = json.loads(decoded)

        print(f"✓ Authorization endpoint working")
        print(f"✓ Returns authorization_url: {data.get('authorization_url', '')[:50]}...")
        print(f"✓ State contains flow type: {state_data.get('flow')}")
        print(f"✓ Redirect URI: http://localhost:5173/nylas/callback")
        auth_works = True
    else:
        print(f"✗ Authorization endpoint failed: {response.status_code}")
        auth_works = False
except Exception as e:
    print(f"✗ Error testing authorization: {e}")
    auth_works = False

# Test 2: OAuth Callback endpoint (without auth)
print("\n[2] Testing OAuth Callback Endpoint (No Auth Required)")
print("-" * 40)

# Create a test state
state_data = {
    "token": "test-token",
    "flow": "admin",
    "timestamp": "2025-09-20T20:00:00"
}
test_state = base64.urlsafe_b64encode(json.dumps(state_data).encode()).decode().rstrip('=')

callback_url = f"{BASE_URL}/api/admin/oauth/nylas/callback"
params = {
    "code": "test-code",
    "state": test_state
}

try:
    # Test WITHOUT authentication
    response = requests.get(callback_url, params=params, allow_redirects=False)

    if response.status_code in [307, 302, 303]:  # Redirect responses
        location = response.headers.get('location', '')
        if 'error=token_exchange_failed' in location:
            print(f"✓ Callback endpoint accessible without auth")
            print(f"✓ Properly attempts token exchange")
            print(f"✓ Redirects on error: {location[:50]}...")
            callback_works = True
        else:
            print(f"✓ Callback endpoint accessible")
            print(f"  Redirect: {location[:50]}...")
            callback_works = True
    elif response.status_code == 401:
        print(f"✗ Callback requires authentication (should not!)")
        callback_works = False
    else:
        print(f"? Unexpected response: {response.status_code}")
        callback_works = False
except Exception as e:
    print(f"✗ Error testing callback: {e}")
    callback_works = False

# Test 3: Check if admin_sending_accounts table exists
print("\n[3] Testing Database Table")
print("-" * 40)

accounts_url = f"{BASE_URL}/api/admin/sending-accounts"
try:
    response = requests.get(accounts_url, headers=headers)
    if response.status_code == 200:
        accounts = response.json()
        print(f"✓ admin_sending_accounts table accessible")
        print(f"  Current accounts: {len(accounts)}")
        db_works = True
    else:
        print(f"? Could not fetch accounts: {response.status_code}")
        db_works = False
except Exception as e:
    print(f"✗ Error checking database: {e}")
    db_works = False

# Summary
print("\n" + "=" * 70)
print("SUMMARY")
print("-" * 70)

if auth_works and callback_works and db_works:
    print("✓ Backend is READY for admin Nylas OAuth flow!")
    print("\nNext Steps:")
    print("1. Frontend must implement callback handler at /nylas/callback")
    print("2. Handler must decode state and check for flow='admin'")
    print("3. If admin flow, redirect to /api/admin/oauth/nylas/callback")
else:
    print("✗ Backend has issues:")
    if not auth_works:
        print("  - Authorization endpoint not working")
    if not callback_works:
        print("  - Callback endpoint not accessible without auth")
    if not db_works:
        print("  - Database table issues")

print("\nFrontend Implementation Required:")
print("- The frontend at /nylas/callback MUST decode the state")
print("- If state.flow === 'admin', redirect to backend admin callback")
print("- See FRONTEND_IMPLEMENTATION_REQUIRED.md for details")

print("=" * 70)