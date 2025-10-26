# podcast_outreach/api/dependencies.py

import logging
import os
from typing import Dict, Optional, Any
from fastapi import Request, HTTPException, Depends, Security
from fastapi.security import APIKeyHeader
from passlib.context import CryptContext

# Database imports
from podcast_outreach.database.queries import people as people_queries
# from podcast_outreach.database.connection import get_db_pool # Only if not using lifespan for DB init

logger = logging.getLogger(__name__)

# Password Hashing Utility
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

# --- Authentication Logic ---
async def authenticate_user_details(email: str, password: str) -> Optional[Dict[str, Any]]:
    """
    Authenticate a user against the 'people' table using email and dashboard_password_hash.
    Returns user details (email, role, person_id, full_name) if successful.
    """
    if not email or not password:
        return None

    person_record = await people_queries.get_person_by_email_from_db(email)

    if not person_record:
        logger.debug(f"Authentication failed: User with email '{email}' not found.")
        return None

    stored_password_hash = person_record.get("dashboard_password_hash")
    if not stored_password_hash:
        logger.warning(f"Authentication failed: User with email '{email}' does not have a password hash set.")
        return None

    if not verify_password(password, stored_password_hash):
        logger.debug(f"Authentication failed: Invalid password for user with email '{email}'.")
        return None

    # Check if account is banned
    if person_record.get("is_banned"):
        ban_reason = person_record.get("ban_reason", "Account suspended")
        banned_at = person_record.get("banned_at")
        logger.warning(
            f"Authentication blocked: Banned user '{email}' attempted login. "
            f"Reason: {ban_reason}, Banned at: {banned_at}"
        )
        return {
            "error": "account_banned",
            "username": person_record["email"],
            "person_id": person_record["person_id"],
            "ban_reason": ban_reason,
            "banned_at": banned_at.isoformat() if banned_at else None
        }

    # Check email verification status for client users
    if person_record.get("role") == "client":
        email_verified = person_record.get("email_verified", False)
        if not email_verified:
            # Grace period for existing users (registered before Sept 1, 2025)
            from datetime import datetime, timezone
            created_at = person_record.get("created_at")
            grace_period_cutoff = datetime(2025, 9, 1, 0, 0, 0, tzinfo=timezone.utc)
            
            if created_at and created_at < grace_period_cutoff:
                # Allow login but with warning flag for existing users
                logger.info(f"Existing user '{email}' logging in without email verification (grace period)")
                return {
                    "username": person_record["email"],
                    "role": person_record.get("role"),
                    "person_id": person_record["person_id"],
                    "full_name": person_record.get("full_name"),
                    "stripe_customer_id": person_record.get("stripe_customer_id"),
                    "email_verification_warning": True,
                    "grace_period_user": True
                }
            else:
                # New users must verify email
                logger.warning(f"Authentication blocked: User with email '{email}' has not verified their email.")
                return {
                    "error": "email_not_verified",
                    "username": person_record["email"],
                    "person_id": person_record["person_id"]
                }
    
    logger.info(f"User with email '{email}' authenticated successfully.")
    return {
        "username": person_record["email"], # Using email as the session's username identifier
        "role": person_record.get("role"),
        "person_id": person_record["person_id"],
        "full_name": person_record.get("full_name"),
        "stripe_customer_id": person_record.get("stripe_customer_id")
    }

# --- Session Data Preparation ---
def prepare_session_data(user_details: Dict[str, Any]) -> Dict[str, Any]:
    """
    Prepares the data dictionary to be stored in the session by SessionMiddleware.
    Now includes timestamps for activity tracking.
    """
    from datetime import datetime, timezone
    current_time = datetime.now(timezone.utc).isoformat()
    
    return {
        "username": user_details["username"], # This will be the email
        "role": user_details.get("role"),
        "person_id": user_details.get("person_id"),
        "full_name": user_details.get("full_name"),
        "stripe_customer_id": user_details.get("stripe_customer_id"),
        "session_created_at": current_time,  # Track when session was created
        "last_activity": current_time  # Track last activity time
    }

# The SESSIONS dictionary and create_session/validate_session that directly manipulated it
# are no longer needed here if SessionMiddleware is handling session storage.
# SESSIONS = {} # REMOVED
# def create_session(user_details: Dict[str, Any]) -> str: # REMOVED (or repurposed if SessionMiddleware needs it differently)
# def validate_session(session_id: str) -> Optional[Dict[str, Any]]: # REMOVED

# --- FastAPI Dependency Functions ---

def get_current_user(request: Request) -> Dict[str, Any]:
    """
    Dependency function to get the current user from the session
    populated by Starlette's SessionMiddleware.
    """
    logger.debug("--- ENTERING get_current_user ---")

    if hasattr(request, 'session'):
        logger.debug(f"request.session type: {type(request.session)}")
        logger.debug(f"request.session content: {dict(request.session) if request.session else 'None or Empty'}")
    else:
        logger.error("request.session attribute does NOT exist!")
        # If request.session doesn't even exist, that's a major middleware problem
        raise HTTPException(status_code=500, detail="Session middleware not working correctly - request.session missing")

    # SessionMiddleware populates request.session
    if not request.session or "username" not in request.session:
        logger.warning("Attempt to get current user without active session or username in session.")
        print("Attempt to get current user without active session or username in session. (print)")
        raise HTTPException(status_code=401, detail="Not authenticated")

    logger.debug("Session and username key exist. Proceeding to extract user_data.")

    try:
        user_data = {
            "username": request.session.get("username"),
            "role": request.session.get("role"),
            "person_id": request.session.get("person_id"),
            "full_name": request.session.get("full_name"),
            "stripe_customer_id": request.session.get("stripe_customer_id")
        }
        logger.debug(f"Current user retrieved from session: {user_data.get('username')}, Role: {user_data.get('role')}")
        logger.debug("--- EXITING get_current_user SUCCESSFULLY ---")
        return user_data
    except Exception as e:
        logger.error(f"--- ERROR INSIDE get_current_user when creating user_data ---: {e}", exc_info=True)
        # This will likely lead to a 500 if not caught by FastAPI's default error handling for dependencies
        raise HTTPException(status_code=500, detail=f"Error processing session data: {str(e)}")

def get_admin_user(request: Request) -> Dict[str, Any]:
    """
    Dependency function to ensure the current user has 'admin' role.
    """
    user = get_current_user(request) # This now gets data from request.session
    if user.get("role") != "admin":
        logger.warning(f"User '{user.get('username')}' with role '{user.get('role')}' attempted admin-only access.")
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return user

def get_admin_only_user(request: Request) -> Dict[str, Any]:
    """
    Dependency function to ensure the current user has ONLY 'admin' role.
    Unlike get_admin_user, this explicitly excludes staff users.
    Used for sensitive operations like AI cost analytics that should only be visible to admins.
    """
    user = get_current_user(request)
    if user.get("role") != "admin":
        logger.warning(f"User '{user.get('username')}' with role '{user.get('role')}' attempted admin-only access (staff excluded).")
        raise HTTPException(status_code=403, detail="Admin-only privileges required. This area is not accessible to staff.")
    return user

def get_staff_user(request: Request) -> Dict[str, Any]:
    """
    Dependency function to ensure the current user has 'staff' or 'admin' role.
    """
    user = get_current_user(request) # This now gets data from request.session
    if user.get("role") not in ["staff", "admin"]:
        logger.warning(f"User '{user.get('username')}' with role '{user.get('role')}' attempted staff/admin access.")
        raise HTTPException(status_code=403, detail="Staff or Admin privileges required")
    return user

API_KEY_NAME = "X-API-KEY"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

async def get_api_key(api_key: str = Security(api_key_header)):
    """Dependency to verify the API key in the request header."""
    expected_api_key = os.getenv("PGL_API_KEY")
    if not expected_api_key:
        raise HTTPException(status_code=500, detail="API key not configured on server.")

    if not api_key or api_key != expected_api_key:
        raise HTTPException(status_code=401, detail="Invalid or missing API Key")
    return api_key