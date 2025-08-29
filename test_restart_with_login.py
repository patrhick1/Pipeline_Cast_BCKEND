import requests
import json

# Create a session to maintain cookies across requests
session = requests.Session()

# Base URL
base_url = "http://localhost:8000"

# Step 1: Login to get a session cookie
print("Step 1: Logging in...")
login_data = {
    "username": "test@example.com",  # Replace with actual email
    "password": "test123"  # Replace with actual password
}

try:
    login_response = session.post(f"{base_url}/login", data=login_data, allow_redirects=False)
    print(f"Login Status Code: {login_response.status_code}")
    
    if login_response.status_code in [303, 302]:
        print("Login successful - received redirect")
        print(f"Session cookies: {session.cookies.get_dict()}")
    else:
        print(f"Login failed with status: {login_response.status_code}")
        if login_response.text:
            print(f"Response: {login_response.text[:500]}")
        
    # Step 2: Call the restart endpoint
    print("\nStep 2: Calling /restart endpoint...")
    campaign_id = "eae28dba-3ef0-40e9-83cc-cf6e8ebd96b8"
    restart_url = f"{base_url}/campaigns/{campaign_id}/chatbot/restart"
    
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
            
except requests.exceptions.ConnectionError as e:
    print(f"Connection Error: {e}")
    print("Make sure the server is running on localhost:8000")
except Exception as e:
    print(f"Error: {e}")