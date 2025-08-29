import requests
import json

# Endpoint URL - chatbot router has prefix /campaigns/{campaign_id}/chatbot
campaign_id = "eae28dba-3ef0-40e9-83cc-cf6e8ebd96b8"
url = f"http://localhost:8000/campaigns/{campaign_id}/chatbot/restart"

# Headers with session cookie
headers = {
    "Content-Type": "application/json",
    "Cookie": "session=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoiZWFlMjhkYmEtM2VmMC00MGU5LTgzY2MtY2Y2ZThlYmQ5NmI4IiwiZXhwIjoxNzM1NzY1MzAwLjc4MTg2Nn0.QvVdMq9k7UZ5XxZ0IzBdxZ8zqlUdR1KF5vqoSN91UhE"
}

# No request body needed - campaign_id is in the URL path

# Make the POST request
try:
    response = requests.post(url, headers=headers)
    
    print(f"Status Code: {response.status_code}")
    print(f"Response Headers: {response.headers}")
    print(f"Response Body: {json.dumps(response.json(), indent=2)}")
    
    if response.status_code == 200:
        print("\nSuccessfully restarted chatbot conversation!")
    else:
        print(f"\nError: {response.status_code}")
        
except requests.exceptions.ConnectionError as e:
    print(f"Connection Error: {e}")
    print("Make sure the server is running on localhost:8000")
except Exception as e:
    print(f"Error: {e}")