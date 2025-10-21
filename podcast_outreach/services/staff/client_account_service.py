# podcast_outreach/services/staff/client_account_service.py
"""
Service for managing client account creation and management.
Extracted from create_client_account.py for reuse in API endpoints.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Tuple
from passlib.context import CryptContext

from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.utils.notification_defaults import get_default_notification_settings

logger = logging.getLogger(__name__)

# Password hashing context
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Default password for new client accounts
DEFAULT_CLIENT_PASSWORD = "Welcome123!"

# Plan types and their match limits
PLAN_CONFIGS = {
    "free": {"limit": 50, "name": "Free Plan"},
    "paid_basic": {"limit": 200, "name": "Paid Basic Plan"},
    "paid_premium": {"limit": 500, "name": "Paid Premium Plan"}
}


class ClientAccountService:
    """Service for creating and managing client accounts."""

    @staticmethod
    async def create_client_account(
        email: str,
        full_name: str,
        plan_type: str = "free",
        company_name: Optional[str] = None,
        password: Optional[str] = None,
        create_campaign: bool = False,
        campaign_name: Optional[str] = None,
        campaign_bio: Optional[str] = None
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Create a client account with provided details.

        Args:
            email: Client email address
            full_name: Client full name
            plan_type: Subscription plan type (free, paid_basic, paid_premium)
            company_name: Optional company name
            password: Optional custom password (uses default if not provided)
            create_campaign: Whether to create an initial campaign
            campaign_name: Name for the campaign if creating one
            campaign_bio: Bio/description for the campaign

        Returns:
            Tuple of (success: bool, result: dict with details or error)
        """
        try:
            # Validate plan type
            if plan_type not in PLAN_CONFIGS:
                return False, {"error": f"Invalid plan type: {plan_type}"}

            selected_plan = PLAN_CONFIGS[plan_type]

            # Use default password if not provided
            actual_password = password if password else DEFAULT_CLIENT_PASSWORD
            default_password_used = password is None

            # Validate password length
            if len(actual_password) < 8:
                return False, {"error": "Password must be at least 8 characters"}

            # Check if user already exists
            existing_user = await people_queries.get_person_by_email_from_db(email)

            if existing_user:
                # User exists - check if we should update their role
                if existing_user.get('role') == 'client':
                    return False, {
                        "error": f"User with email {email} already exists as a client",
                        "person_id": existing_user['person_id']
                    }

                # Update existing user to client role
                logger.info(f"Updating existing user {email} (role: {existing_user.get('role')}) to client role")
                update_data = {
                    "role": "client",
                    "dashboard_password_hash": pwd_context.hash(actual_password),
                    "dashboard_username": email,
                    "email_verified": True,
                    "email_verified_at": datetime.now(timezone.utc),
                    "onboarding_completed": True
                }
                updated_person = await people_queries.update_person_in_db(
                    existing_user['person_id'],
                    update_data
                )

                if not updated_person:
                    return False, {"error": "Failed to update user role"}

                # Ensure client profile exists
                client_profile = await ClientAccountService._ensure_client_profile(
                    updated_person['person_id'],
                    plan_type
                )

                result = {
                    "person_id": updated_person['person_id'],
                    "email": email,
                    "full_name": updated_person.get('full_name'),
                    "plan_type": plan_type,
                    "plan_name": selected_plan['name'],
                    "client_profile_id": client_profile['client_profile_id'] if client_profile else None,
                    "updated_existing": True,
                    "default_password_used": default_password_used
                }

                # Create campaign if requested
                if create_campaign:
                    campaign_id = await ClientAccountService._create_initial_campaign(
                        updated_person['person_id'],
                        full_name,
                        campaign_name,
                        campaign_bio,
                        company_name
                    )
                    result["campaign_id"] = campaign_id

                return True, result

            # Create new client user
            hashed_password = pwd_context.hash(actual_password)

            person_data = {
                "full_name": full_name,
                "email": email,
                "dashboard_username": email,
                "dashboard_password_hash": hashed_password,
                "role": "client",
                "email_verified": True,  # Skip email verification for manually created accounts
                "email_verified_at": datetime.now(timezone.utc),
                "onboarding_completed": True,
                "notification_settings": get_default_notification_settings("client")
            }

            # Insert into database
            new_person = await people_queries.create_person_in_db(person_data)

            if not new_person:
                return False, {"error": "Failed to create client account in database"}

            logger.info(f"Successfully created client account for {email} (ID: {new_person['person_id']})")

            # Create client profile
            client_profile = await ClientAccountService._ensure_client_profile(
                new_person['person_id'],
                plan_type
            )

            result = {
                "person_id": new_person['person_id'],
                "email": email,
                "full_name": full_name,
                "plan_type": plan_type,
                "plan_name": selected_plan['name'],
                "weekly_match_limit": selected_plan['limit'],
                "client_profile_id": client_profile['client_profile_id'] if client_profile else None,
                "updated_existing": False,
                "default_password_used": default_password_used
            }

            # Create campaign if requested
            if create_campaign:
                campaign_id = await ClientAccountService._create_initial_campaign(
                    new_person['person_id'],
                    full_name,
                    campaign_name,
                    campaign_bio,
                    company_name
                )
                result["campaign_id"] = campaign_id

            return True, result

        except Exception as e:
            logger.error(f"Error creating client account: {e}", exc_info=True)
            return False, {"error": str(e)}

    @staticmethod
    async def _ensure_client_profile(person_id: int, plan_type: str) -> Optional[Dict[str, Any]]:
        """Create or update client profile with appropriate plan settings."""
        try:
            # Check if profile exists
            existing_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)

            if existing_profile:
                # Update existing profile's plan type
                updated = await client_profile_queries.update_client_plan_type(person_id, plan_type)
                if updated:
                    return await client_profile_queries.get_client_profile_by_person_id(person_id)
                return existing_profile
            else:
                # Create new profile with notifications disabled for manually created accounts
                new_profile = await client_profile_queries.create_client_profile(
                    person_id,
                    plan_type,
                    match_notification_enabled=False
                )
                return new_profile

        except Exception as e:
            logger.error(f"Error ensuring client profile for person {person_id}: {e}", exc_info=True)
            return None

    @staticmethod
    async def _create_initial_campaign(
        person_id: int,
        client_name: str,
        campaign_name: Optional[str] = None,
        campaign_bio: Optional[str] = None,
        company_name: Optional[str] = None
    ) -> Optional[str]:
        """Create an initial campaign for the new client."""
        try:
            # Use provided campaign name or generate one
            actual_campaign_name = campaign_name if campaign_name else f"{client_name}'s Campaign"

            campaign_data = {
                "campaign_id": str(uuid.uuid4()),
                "person_id": person_id,
                "campaign_name": actual_campaign_name,
                "campaign_type": "targetted media campaign",
                "auto_discovery_enabled": True,
                "auto_discovery_status": "pending"
            }

            # Do NOT set campaign_bio - leave it null so it can be generated from questionnaire

            new_campaign = await campaign_queries.create_campaign_in_db(campaign_data)

            if new_campaign:
                logger.info(f"Created campaign '{actual_campaign_name}' for person {person_id}")
                # Convert UUID to string for API response
                return str(new_campaign['campaign_id'])
            else:
                logger.warning(f"Failed to create campaign for person {person_id}")
                return None

        except Exception as e:
            logger.error(f"Error creating initial campaign: {e}", exc_info=True)
            return None

    @staticmethod
    async def get_all_clients(include_inactive: bool = False) -> list:
        """Get all client accounts with basic details."""
        try:
            # Get all people with client role
            all_people = await people_queries.get_all_people_from_db(skip=0, limit=10000)

            # Filter for clients only
            clients = [
                person for person in all_people
                if person.get('role') == 'client'
            ]

            # Enrich with client profile data
            enriched_clients = []
            for client in clients:
                try:
                    profile = await client_profile_queries.get_client_profile_by_person_id(
                        client['person_id']
                    )

                    enriched_client = {
                        "person_id": client['person_id'],
                        "email": client.get('email'),
                        "full_name": client.get('full_name'),
                        "plan_type": profile.get('plan_type') if profile else None,
                        "created_at": client.get('created_at').isoformat() if client.get('created_at') else None,
                        "is_active": True  # Can be enhanced with actual status logic
                    }
                    enriched_clients.append(enriched_client)
                except Exception as e:
                    logger.warning(f"Error enriching client {client['person_id']}: {e}")
                    continue

            return enriched_clients

        except Exception as e:
            logger.error(f"Error getting all clients: {e}", exc_info=True)
            return []
