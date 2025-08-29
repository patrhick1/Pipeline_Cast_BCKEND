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
    "username": unquote("testguest985%40mailinator.com"),
    "password": unquote("Testpassword123%21")
}

headers = {
    'Accept': '*/*',
    'Content-Type': 'application/x-www-form-urlencoded',
    'Origin': 'http://localhost:5173',
    'Referer': 'http://localhost:5173/',
}

try:
    # Get token
    token_response = session.post(
        f"{base_url}/auth/token",
        data=auth_data,
        headers=headers
    )
    
    if token_response.status_code != 200:
        print(f"Authentication failed: {token_response.status_code}")
        exit(1)
    
    print("Authentication successful!")
    
    # Step 2: Restart conversation
    print("\nStep 2: Restarting conversation...")
    campaign_id = "eae28dba-3ef0-40e9-83cc-cf6e8ebd96b8"
    restart_url = f"{base_url}/campaigns/{campaign_id}/chatbot/restart"
    
    restart_response = session.post(restart_url)
    if restart_response.status_code != 200:
        print(f"Restart failed: {restart_response.status_code}")
        exit(1)
    
    restart_data = restart_response.json()
    conversation_id = restart_data['conversation_id']
    print(f"New conversation ID: {conversation_id}")
    print(f"Initial message: {restart_data['initial_message']}")
    
    # Step 3: Send email response
    print("\nStep 3: Sending email response...")
    message_url = f"{base_url}/campaigns/{campaign_id}/chatbot/message"
    
    email_message = {
        "conversation_id": conversation_id,
        "message": "my email is test@example.com"
    }
    
    message_response = session.post(message_url, json=email_message)
    if message_response.status_code != 200:
        print(f"Message failed: {message_response.status_code}")
        print(message_response.text)
        exit(1)
    
    response_data = message_response.json()
    print(f"\nFull response data:")
    print(json.dumps(response_data, indent=2))
    
    # Check what the bot is asking for next
    bot_response = response_data.get('bot_message', '').lower()
    print(f"\nBot response: {response_data.get('bot_message', '')}")
    if 'linkedin' in bot_response:
        print("\nSUCCESS! Bot is asking for LinkedIn after email!")
    elif 'name' in bot_response:
        print("\nISSUE: Bot is still asking for name instead of LinkedIn")
    else:
        print(f"\nBot is asking for something else")
        
except Exception as e:
    print(f"Error: {e}")