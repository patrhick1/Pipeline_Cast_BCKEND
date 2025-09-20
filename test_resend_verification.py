#!/usr/bin/env python
import requests
import json

# Test the resend-verification endpoint
url = "http://localhost:8000/auth/resend-verification"
headers = {
    "Content-Type": "application/json",
}
data = {
    "email": "maryanne@podcastguestlaunch.com"
}

try:
    response = requests.post(url, headers=headers, json=data)
    print(f"Status Code: {response.status_code}")
    print(f"Response: {json.dumps(response.json(), indent=2)}")
except requests.exceptions.ConnectionError:
    print("Error: Could not connect to server at localhost:8000")
    print("Please make sure the FastAPI server is running")
except Exception as e:
    print(f"Error: {e}")