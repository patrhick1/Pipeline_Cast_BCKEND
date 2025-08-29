import requests
import json
from urllib.parse import unquote

# Create a session to maintain cookies
session = requests.Session()

# Base URL
base_url = "http://localhost:8000"

# Step 1: Get authentication token
print("Step 1: Getting authentication token...")
auth_data = {
    "username": unquote("testguest985%40mailinator.com"),  # testguest985@mailinator.com
    "password": unquote("Testpassword123%21")  # Testpassword123!
}

headers = {
    'Accept': '*/*',
    'Content-Type': 'application/x-www-form-urlencoded',
    'Origin': 'http://localhost:5173',
    'Referer': 'http://localhost:5173/',
}

try:
    # Get token - this should set a session cookie
    token_response = session.post(
        f"{base_url}/auth/token",
        data=auth_data,
        headers=headers
    )
    
    print(f"Token Status Code: {token_response.status_code}")
    
    if token_response.status_code == 200:
        token_data = token_response.json()
        print("Authentication successful!")
        print(f"Token response: {json.dumps(token_data, indent=2)}")
        print(f"Session cookies: {session.cookies.get_dict()}")
        
        # Step 2: Call the restart endpoint using the session cookie
        print("\nStep 2: Calling /restart endpoint...")
        campaign_id = "eae28dba-3ef0-40e9-83cc-cf6e8ebd96b8"
        restart_url = f"{base_url}/campaigns/{campaign_id}/chatbot/restart"
        
        # Use the session which should have the cookie
        restart_response = session.post(restart_url)
        print(f"Restart Status Code: {restart_response.status_code}")
        
        if restart_response.status_code == 200:
            print("Successfully restarted chatbot conversation!")
            print(f"Response: {json.dumps(restart_response.json(), indent=2)}")
        else:
            print(f"Restart failed with status: {restart_response.status_code}")
            try:
                print(f"Response: {json.dumps(restart_response.json(), indent=2)}")
            except:
                print(f"Response text: {restart_response.text[:500]}")
    else:
        print(f"Authentication failed with status: {token_response.status_code}")
        try:
            print(f"Response: {json.dumps(token_response.json(), indent=2)}")
        except:
            print(f"Response text: {token_response.text[:500]}")
            
except requests.exceptions.ConnectionError as e:
    print(f"Connection Error: {e}")
    print("Make sure the server is running on localhost:8000")
except Exception as e:
    print(f"Error: {e}")