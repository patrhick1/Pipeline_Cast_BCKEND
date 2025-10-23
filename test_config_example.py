"""
Configuration file for test_campaign_cost_endpoint.py

Copy this file to test_config.py and fill in your actual values.
"""

# API Configuration
BASE_URL = "http://localhost:8000"

# Test Campaign ID (UUID format)
# Find a campaign_id by running: SELECT campaign_id FROM campaigns LIMIT 5;
TEST_CAMPAIGN_ID = "your-campaign-uuid-here"  # Example: "123e4567-e89b-12d3-a456-426614174000"

# Optional: Date filters for testing
START_DATE = None  # Example: "2025-01-01"
END_DATE = None    # Example: "2025-01-31"

# Admin credentials for authentication
# Required for accessing the /ai-usage/campaign endpoint
ADMIN_EMAIL = "your-admin-email@example.com"
ADMIN_PASSWORD = "your-admin-password"
