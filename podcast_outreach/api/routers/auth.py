# podcast_outreach/api/routers/auth.py

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request, BackgroundTasks, Form
from fastapi.security import OAuth2PasswordRequestForm
from typing import Dict, Any, Optional
import uuid
import secrets
import asyncio
from datetime import datetime, timedelta, timezone
import logging
import bcrypt

logger = logging.getLogger(__name__)

# Feature flag for registration control
# Set to False to temporarily disable new user registrations during incidents
ALLOW_SIGNUPS = True  # Public signups enabled with CAPTCHA and rate limiting protection

# Testing: Allow specific IPs to register even when ALLOW_SIGNUPS is False
TESTING_WHITELIST_IPS = [
    "127.0.0.1",    # localhost (IPv4)
    "::1",          # localhost (IPv6)
]

# Import dependencies for authentication
from podcast_outreach.api.dependencies import authenticate_user_details, prepare_session_data, get_current_user
from pydantic import BaseModel, EmailStr, Field
from podcast_outreach.database.queries import people as people_queries
from podcast_outreach.api.dependencies import hash_password
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from ...services.email_service import email_service
from ...database.queries import auth_queries
from ...database.queries import email_verification_queries
from ...database.queries import onboarding_queries
from ...config import FRONTEND_ORIGIN, FREE_PLAN_WEEKLY_DISCOVERY_LIMIT
from ...utils.pii_masking import mask_email, mask_user_id
from ...utils.notification_defaults import get_default_notification_settings
from ...utils.email_normalizer import normalize_email, is_disposable_email, validate_email_format
from ...utils.captcha_validator import verify_turnstile, is_captcha_required
from ..rate_limiter import limiter
import re

router = APIRouter(prefix="/auth", tags=["Authentication"])

class UserRegistration(BaseModel):
    full_name: str = Field(..., min_length=2)
    email: EmailStr
    password: str = Field(..., min_length=8)
    captcha_token: Optional[str] = Field(None, description="Cloudflare Turnstile CAPTCHA token")

    # Optional fields - ONLY needed when converting a prospect (from lead magnet signup)
    prospect_person_id: Optional[int] = Field(None, description="ONLY for lead magnet conversions: ID of existing prospect person to convert to client.")
    prospect_campaign_id: Optional[uuid.UUID] = Field(None, description="ONLY for lead magnet conversions: ID of existing prospect campaign to update.")

class ResendVerificationRequest(BaseModel):
    email: EmailStr

class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8)
    confirm_new_password: str = Field(..., min_length=8)

@router.post("/register", status_code=status.HTTP_201_CREATED, summary="Register New User or Convert Prospect")
@limiter.limit("3/minute")  # Strict rate limit for registration to prevent bot attacks
async def register_user(request: Request, response: Response, registration_data: UserRegistration):
    """
    Register a new user or convert an existing prospect to a client.

    Three scenarios:
    1. Auto-convert prospect (if existing user with role 'prospect' found)
    2. Manual prospect conversion (if prospect_person_id provided)
    3. New user registration (if no existing user found)
    """

    # Check if signups are enabled (with testing whitelist)
    client_ip = request.client.host if request.client else None
    if not ALLOW_SIGNUPS:
        # Allow whitelisted IPs for testing
        if client_ip not in TESTING_WHITELIST_IPS:
            logger.warning(f"Registration attempt blocked from {client_ip} - signups are temporarily disabled")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="New registrations are temporarily disabled. Please try again later."
            )
        else:
            logger.info(f"Registration allowed for whitelisted testing IP: {client_ip}")

    # Validate CAPTCHA if configured
    if is_captcha_required():
        if not registration_data.captcha_token:
            logger.warning("Registration attempt without CAPTCHA token")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CAPTCHA verification is required. Please complete the CAPTCHA."
            )

        # Get client IP for CAPTCHA validation
        client_ip = request.client.host if request.client else None
        await verify_turnstile(registration_data.captcha_token, remote_ip=client_ip)
        logger.info(f"CAPTCHA verified for registration from IP: {client_ip}")

    # Validate display name (block spam patterns)
    if re.search(r'https?://', registration_data.full_name, re.IGNORECASE):
        logger.warning(f"Registration blocked - display name contains URL: {registration_data.full_name[:50]}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Display name cannot contain URLs."
        )

    if re.search(r'bit\.ly|tinyurl|shorturl', registration_data.full_name, re.IGNORECASE):
        logger.warning(f"Registration blocked - display name contains URL shortener: {registration_data.full_name[:50]}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Display name cannot contain URL shorteners."
        )

    # Block excessive emoji spam (more than 3 emojis in name)
    emoji_pattern = re.compile("["
        u"\U0001F600-\U0001F64F"  # emoticons
        u"\U0001F300-\U0001F5FF"  # symbols & pictographs
        u"\U0001F680-\U0001F6FF"  # transport & map symbols
        u"\U0001F1E0-\U0001F1FF"  # flags
        u"\U00002702-\U000027B0"
        u"\U000024C2-\U0001F251"
        "]+", flags=re.UNICODE)

    emojis_in_name = emoji_pattern.findall(registration_data.full_name)
    if len(emojis_in_name) > 3:
        logger.warning(f"Registration blocked - excessive emojis in display name: {len(emojis_in_name)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Display name contains too many special characters."
        )

    # Normalize and validate email
    normalized_email = normalize_email(registration_data.email)

    # Check for disposable email addresses
    if is_disposable_email(normalized_email):
        logger.warning(f"Registration attempt with disposable email blocked: {mask_email(normalized_email)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Disposable email addresses are not allowed. Please use a permanent email address."
        )

    # Hash the password first
    hashed_password = hash_password(registration_data.password)

    # Check if user already exists (using normalized email)
    existing_user = await people_queries.get_person_by_email_from_db(normalized_email)
    
    if existing_user:
        # If user exists with non-prospect role - conflict
        if existing_user.get('role') != 'prospect':
            logger.warning(f"Registration attempt for existing {existing_user.get('role')} account: {mask_email(registration_data.email)}")
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Account already exists with this email address.")

        # If user exists and is a prospect - convert them to client
        elif existing_user.get('role') == 'prospect':
            logger.info(f"Auto-converting existing prospect {mask_user_id(existing_user['person_id'])} to client for email: {mask_email(normalized_email)}")
            
            person_update_data = {
                "full_name": registration_data.full_name,
                "dashboard_password_hash": hashed_password,
                "role": "client",
                "dashboard_username": normalized_email,
                "email": normalized_email  # Ensure email is also normalized
            }
            updated_person = await people_queries.update_person_in_db(existing_user['person_id'], person_update_data)
            if not updated_person:
                logger.error(f"Failed to update prospect person {existing_user['person_id']} to client.")
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not update user account.")

            # Find and update any associated prospect campaigns
            prospect_campaigns = await campaign_queries.get_all_campaigns_from_db(person_id=existing_user['person_id'])
            for campaign in prospect_campaigns:
                if campaign.get('campaign_type') == 'lead_magnet_prospect':
                    campaign_update_data = {"campaign_type": "targetted media campaign"}
                    updated_campaign = await campaign_queries.update_campaign(campaign['campaign_id'], campaign_update_data)
                    if updated_campaign:
                        logger.info(f"Updated campaign {campaign['campaign_id']} type to targetted media campaign")
            
            # Create client profile for auto-converted prospect
            await _ensure_client_profile_exists(updated_person['person_id'], updated_person['full_name'])
            
            logger.info(f"Prospect {updated_person['email']} (ID: {updated_person['person_id']}) auto-converted to client.")
            return {"message": "Account activated successfully. Please log in.", "user_id": updated_person["person_id"]}

    if registration_data.prospect_person_id:
        # --- Manual Prospect Conversion (with explicit IDs) --- 
        logger.info(f"Manual prospect conversion for prospect_person_id: {registration_data.prospect_person_id} for email: {registration_data.email}")
        prospect_person = await people_queries.get_person_by_id_from_db(registration_data.prospect_person_id)

        if not prospect_person:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prospect ID not found.")
        
        if prospect_person.get('email') != registration_data.email:
            logger.error(f"Email mismatch for prospect conversion. Prospect email: {prospect_person.get('email')}, Submitted email: {registration_data.email}")
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email does not match prospect record.")

        if prospect_person.get('role') != 'prospect':
            logger.warning(f"Attempt to convert non-prospect person (role: {prospect_person.get('role')}) with ID: {registration_data.prospect_person_id}")
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User record cannot be converted in this way.")

        person_update_data = {
            "full_name": registration_data.full_name,
            "dashboard_password_hash": hashed_password,
            "role": "client",
            "dashboard_username": normalized_email,
            "email": normalized_email
        }
        updated_person = await people_queries.update_person_in_db(registration_data.prospect_person_id, person_update_data)
        if not updated_person:
            logger.error(f"Failed to update prospect person {registration_data.prospect_person_id} to client.")
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not update user account.")

        # Update associated campaign type if provided
        if registration_data.prospect_campaign_id:
            campaign_update_data = {"campaign_type": "targetted media campaign"}
            updated_campaign = await campaign_queries.update_campaign(registration_data.prospect_campaign_id, campaign_update_data)
            if updated_campaign:
                logger.info(f"Prospect campaign {registration_data.prospect_campaign_id} type updated for converted client {updated_person['email']}.")
            else:
                logger.warning(f"Could not update prospect campaign type for {registration_data.prospect_campaign_id} during conversion.")
        
        # Create client profile for manually converted prospect
        await _ensure_client_profile_exists(updated_person['person_id'], updated_person['full_name'])
        
        logger.info(f"Prospect {updated_person['email']} (ID: {updated_person['person_id']}) manually converted to client.")
        return {"message": "Account activated successfully. Please log in.", "user_id": updated_person["person_id"]}

    else:
        # --- Standard New User Registration ---
        logger.info(f"Creating new user account for email: {mask_email(normalized_email)}")

        # CRITICAL: Generate verification token FIRST before creating account
        # This ensures we don't create accounts if email system is down
        verification_token = secrets.token_urlsafe(32)

        try:
            # Try to send verification email BEFORE creating the account
            email_sent = await email_service.send_verification_email(
                to_email=normalized_email,
                token=verification_token,
                full_name=registration_data.full_name
            )

            if not email_sent:
                logger.error(f"Failed to send verification email to {mask_email(normalized_email)} - ABORTING registration")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Could not send verification email. Please try again later or contact support if the problem persists."
                )

            logger.info(f"Verification email sent successfully to {mask_email(normalized_email)}")

        except HTTPException:
            raise  # Re-raise HTTP exceptions
        except Exception as e:
            logger.error(f"Email service error for {mask_email(normalized_email)}: {e} - ABORTING registration")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Email service unavailable. Please try again later."
            )

        # Only create account if email was sent successfully
        new_person_data = {
            "full_name": registration_data.full_name,
            "email": normalized_email,
            "dashboard_username": normalized_email,
            "dashboard_password_hash": hashed_password,
            "role": "client",
            "notification_settings": get_default_notification_settings("client"),
        }

        try:
            created_person = await people_queries.create_person_in_db(new_person_data)
            if not created_person:
                logger.error(f"Failed to create new client person record for email: {normalized_email}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Could not create user account."
                )

            # Store the verification token in database
            await email_verification_queries.create_verification_token(
                person_id=created_person['person_id'],
                client_ip=None,  # TODO: Get from request if needed
                expiry_hours=24,
                token=verification_token  # Use the pre-generated token
            )

            # Create a default campaign for new client
            default_campaign_data = {
                "campaign_id": uuid.uuid4(),
                "person_id": created_person['person_id'],
                "campaign_name": f"{created_person['full_name']}'s First Campaign",
                "campaign_type": "targetted media campaign"
            }
            created_campaign = await campaign_queries.create_campaign_in_db(default_campaign_data)
            logger.info(f"Default campaign created for new client {created_person['email']}.")

            # Create client profile for new user
            await _ensure_client_profile_exists(created_person['person_id'], created_person['full_name'])

            logger.info(f"New client registered: {mask_email(created_person['email'])} (ID: {mask_user_id(created_person['person_id'])})")
            return {
                "message": "Registration successful! Please check your email to verify your account.",
                "user_id": created_person["person_id"],
                "email_sent": True
            }

        except HTTPException:
            raise  # Re-raise HTTP exceptions
        except Exception as e:
            logger.error(f"Error creating account for {mask_email(normalized_email)}: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An error occurred during registration. Please try again."
            )

async def _ensure_client_profile_exists(person_id: int, full_name: str):
    """
    Helper function to ensure a client profile exists for a person.
    Creates one with default settings if it doesn't exist.
    """
    try:
        # Check if profile already exists
        existing_profile = await client_profile_queries.get_client_profile_by_person_id(person_id)
        
        if not existing_profile:
            # Create default client profile with free plan
            # The create_client_profile function automatically sets weekly_match_allowance based on plan_type
            created_profile = await client_profile_queries.create_client_profile(person_id, plan_type='free')
            
            if created_profile:
                logger.info(f"Created client profile for {full_name} (person_id: {mask_user_id(person_id)}) with {created_profile.get('weekly_match_allowance')} weekly discoveries")
            else:
                logger.error(f"Failed to create client profile for {full_name} (person_id: {mask_user_id(person_id)})")
        else:
            logger.debug(f"Client profile already exists for {full_name} (person_id: {mask_user_id(person_id)})")
            
    except Exception as e:
        logger.error(f"Error ensuring client profile for person_id {person_id}: {e}")
        # Don't raise exception - client profile creation is not critical for registration

@router.post("/token", summary="Login - Get Session Token")
@limiter.limit("5/minute")  # Rate limit login attempts to prevent brute force
async def login_for_access_token(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends()
):
    """Standard login endpoint. Use email as username."""
    email = form_data.username
    password = form_data.password

    user_details = await authenticate_user_details(email, password)

    if not user_details:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check if account is banned
    if user_details.get("error") == "account_banned":
        ban_reason = user_details.get("ban_reason", "Your account has been suspended")
        logger.warning(f"Banned user login attempt: {mask_email(email)}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied. {ban_reason}. If you believe this is an error, please contact support.",
            headers={
                "X-Ban-Reason": ban_reason,
                "X-Banned-At": user_details.get("banned_at", ""),
                "X-Person-Id": str(user_details.get("person_id"))
            }
        )

    # Check if email verification is required
    if user_details.get("error") == "email_not_verified":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required. Please check your email and verify your account before logging in.",
            headers={"X-Verification-Required": "true", "X-Person-Id": str(user_details.get("person_id"))}
        )
    
    session_data = prepare_session_data(user_details)
    request.session.update(session_data)

    logger.info(f"User with email '{user_details['username']}' authenticated via /token.")
    
    response_data = {
        "message": "Login successful. Session initiated.",
        "role": user_details["role"],
        "person_id": user_details.get("person_id"),
        "full_name": user_details.get("full_name"),
        "email": user_details["username"]
    }
    
    # Add warning if user is in grace period
    if user_details.get("email_verification_warning"):
        response_data["email_verification_warning"] = True
        response_data["warning_message"] = "Please verify your email address to continue using all features. Check your inbox for a verification link."
        response_data["grace_period"] = True
    
    return response_data

@router.post("/request-password-reset", status_code=status.HTTP_202_ACCEPTED, summary="Request Password Reset (Forgot Password)")
@limiter.limit("3/15minutes")  # Prevent password reset abuse
async def request_password_reset(request: Request, response: Response, email: EmailStr = Form(...)):
    """Request password reset for user who forgot their password"""
    try:
        # Check if user exists
        user = await people_queries.get_person_by_email_from_db(email)
        
        if user:
            # Generate secure reset token
            reset_token = secrets.token_urlsafe(32)
            
            # Get client IP for logging
            client_ip = request.client.host if request.client else None
            
            # Store token in database
            token_created = await auth_queries.create_password_reset_token(
                person_id=user['person_id'],
                token=reset_token,
                client_ip=client_ip
            )
            
            if token_created:
                # Send password reset email
                email_sent = await email_service.send_password_reset_email(email, reset_token)
                
                if not email_sent:
                    logger.error(f"Failed to send password reset email to {email}")
                    # Don't reveal email sending failure to user for security
            else:
                logger.error(f"Failed to create password reset token for {email}")
        
        # Always return success message for security (don't reveal if email exists)
        return {
            "message": "If an account with this email exists, a password reset link has been sent to your email address."
        }
        
    except Exception as e:
        logger.error(f"Error in password reset request: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while processing your request"
        )

@router.post("/reset-password", summary="Reset Password with Token")
async def reset_password_with_token(
    token: str = Form(...),
    new_password: str = Form(..., min_length=8)
):
    """Reset user password using a valid reset token"""
    try:
        # Validate token and get person_id
        person_id = await auth_queries.validate_and_use_reset_token(token)
        
        if not person_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired reset token"
            )
        
        # Hash the new password
        hashed_password = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Update user's password
        updated = await people_queries.update_person_password_hash(person_id, hashed_password)
        
        if not updated:
            logger.error(f"Failed to update password for person_id: {person_id}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update password"
            )
        
        logger.info(f"Password successfully reset for person_id: {person_id}")
        return {"message": "Password reset successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in password reset: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while resetting your password"
        )

@router.post("/change-password", summary="Change Password (Authenticated User)")
@limiter.limit("5/15minutes")  # Rate limit to prevent password brute forcing
async def change_password(
    request: Request,
    response: Response,
    password_data: ChangePasswordRequest,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Change password for the currently authenticated user.
    Requires current password verification.
    """
    try:
        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not authenticated"
            )

        # Verify new password matches confirmation
        if password_data.new_password != password_data.confirm_new_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password and confirmation do not match"
            )

        # Fetch user record to verify current password
        person = await people_queries.get_person_by_id_from_db(person_id)
        if not person:
            logger.error(f"Person not found for password change: {person_id}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )

        stored_password_hash = person.get("dashboard_password_hash")
        if not stored_password_hash:
            logger.error(f"No password hash found for person_id: {person_id}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password change not available for this account"
            )

        # Verify current password using the verify_password function from dependencies
        from podcast_outreach.api.dependencies import verify_password
        if not verify_password(password_data.current_password, stored_password_hash):
            logger.warning(f"Failed password change attempt for person_id {person_id}: incorrect current password")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect"
            )

        # Hash the new password using hash_password from dependencies (for consistency)
        new_hashed_password = hash_password(password_data.new_password)

        # Update the password
        updated = await people_queries.update_person_password_hash(person_id, new_hashed_password)

        if not updated:
            logger.error(f"Failed to update password for person_id: {person_id}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update password"
            )

        logger.info(f"Password successfully changed for person_id: {person_id} ({mask_email(person.get('email', ''))})")
        return {
            "message": "Password changed successfully",
            "success": True
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error changing password: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while changing your password"
        )

@router.post("/logout", summary="Logout User")
async def logout_api(request: Request, response: Response):
    """Logout the current user by clearing their session."""
    username = request.session.get("username", "Unknown user")
    request.session.clear()
    logger.info(f"User {username} logged out via /auth/logout.")
    return {"message": "Successfully logged out"}

@router.post("/verify-email", summary="Verify Email with Token")
async def verify_email_with_token(
    background_tasks: BackgroundTasks,
    token: str = Form(..., min_length=32)
):
    """Verify user's email address using the token from verification email"""
    try:
        # Validate and use the token
        person_id = await email_verification_queries.validate_and_use_token(token)
        
        if not person_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired verification token"
            )
        
        # Get user info for welcome email
        person = await people_queries.get_person_by_id_from_db(person_id)
        if not person:
            logger.error(f"Person not found after email verification: {person_id}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="User not found"
            )
        
        # Get user's first campaign for the onboarding email
        campaigns = await campaign_queries.get_all_campaigns_from_db(person_id=person_id)
        first_campaign = campaigns[0] if campaigns else None
        
        # Send onboarding invitation email in background
        if first_campaign:
            # Create onboarding token
            onboarding_token = await onboarding_queries.create_onboarding_token(
                person_id=person_id,
                campaign_id=first_campaign['campaign_id'],
                created_by='system',
                client_ip=None,  # Could get from request if needed
                expiry_days=7
            )
            
            if onboarding_token:
                background_tasks.add_task(
                    email_service.send_onboarding_invitation_email,
                    to_email=person['email'],
                    full_name=person['full_name'],
                    token=onboarding_token,
                    campaign_name=first_campaign['campaign_name'],
                    created_by='system'
                )
                logger.info(f"Onboarding invitation email queued for {person['email']}")
            else:
                logger.error(f"Failed to create onboarding token for {person['email']}")
        
        logger.info(f"Email verified successfully for {person['email']} (ID: {person_id})")
        
        return {
            "message": "Email verified successfully! Welcome to PGL.",
            "email_verified": True
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error verifying email: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while verifying your email"
        )

@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED, summary="Resend Email Verification")
async def resend_verification_email(
    request: Request,
    response: Response,
    data: ResendVerificationRequest
):
    """Resend email verification link to user"""
    try:
        # Get user by email
        user = await people_queries.get_person_by_email_from_db(data.email)
        
        if not user:
            # Don't reveal if email exists
            return {
                "message": "If an account exists with this email, a new verification link has been sent."
            }
        
        # Check if already verified
        verification_status = await email_verification_queries.get_verification_status(user['person_id'])
        if verification_status.get("email_verified"):
            return {
                "message": "Email is already verified.",
                "email_verified": True
            }
        
        # Invalidate any existing tokens
        await email_verification_queries.invalidate_all_tokens_for_person(user['person_id'])
        
        # Create new verification token
        client_ip = request.client.host if request.client else None
        verification_token = await email_verification_queries.create_verification_token(
            person_id=user['person_id'],
            client_ip=client_ip,
            expiry_hours=24
        )
        
        if verification_token:
            # Send verification email
            email_sent = await email_service.send_verification_email(
                to_email=user['email'],
                token=verification_token,
                full_name=user['full_name']
            )
            
            if email_sent:
                logger.info(f"Verification email resent to {data.email}")
            else:
                logger.error(f"Failed to resend verification email to {data.email}")
        
        # Always return success for security
        return {
            "message": "If an account exists with this email, a new verification link has been sent."
        }
        
    except Exception as e:
        logger.error(f"Error resending verification email: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while processing your request"
        )

@router.post("/validate-onboarding-token", summary="Validate Onboarding Token")
async def validate_onboarding_token(
    request: Request,
    response: Response,
    token: str = Form(..., min_length=32),
    create_session: bool = Form(default=False)
):
    """
    Validate an onboarding token and return user/campaign info.
    Frontend uses this to verify the token and get necessary data for onboarding.
    If create_session=true, also creates a session for the user.
    """
    try:
        # Validate the token
        token_data = await onboarding_queries.validate_onboarding_token(token)
        
        if not token_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired onboarding token"
            )
        
        logger.info(f"Onboarding token validated for {token_data['email']}")
        
        # Create session if requested
        if create_session:
            # Get full user details
            person = await people_queries.get_person_by_id_from_db(token_data["person_id"])
            if person:
                # Create session data
                session_data = {
                    "username": person["email"],
                    "role": person.get("role", "client"),
                    "person_id": person["person_id"],
                    "full_name": person.get("full_name")
                }
                request.session.update(session_data)
                logger.info(f"Session created for {person['email']} via onboarding token")
        
        return {
            "valid": True,
            "person_id": token_data["person_id"],
            "campaign_id": token_data["campaign_id"],
            "email": token_data["email"],
            "full_name": token_data["full_name"],
            "email_verified": token_data["email_verified"],
            "session_created": create_session
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error validating onboarding token: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while validating the token"
        )

@router.post("/complete-onboarding", summary="Mark Onboarding as Completed")
async def complete_onboarding(
    token: str = Form(..., min_length=32),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Mark onboarding as completed for the current user.
    Called when user finishes the onboarding flow.
    Only available for client users - admin and staff cannot use onboarding.
    """
    try:
        # Check user role - only clients can complete onboarding
        user_role = current_user.get("role")
        if user_role in ["admin", "staff"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin and staff users cannot use the onboarding system. Onboarding is for clients only."
            )

        person_id = current_user.get("person_id")
        
        if not person_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not authenticated"
            )
        
        # Mark onboarding as completed
        success = await onboarding_queries.mark_onboarding_completed(person_id, token)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to complete onboarding"
            )
        
        logger.info(f"Onboarding completed for user {current_user.get('username')}")
        
        return {
            "message": "Onboarding completed successfully!",
            "onboarding_completed": True
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error completing onboarding: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while completing onboarding"
        )

@router.get("/me", response_model=Dict[str, Any], summary="Get Current User Info")
async def read_users_me(request: Request, current_user: Dict[str, Any] = Depends(get_current_user)):
    """Get information about the currently authenticated user including profile and banner images."""
    person_id = current_user.get("person_id")
    if not person_id:
        raise HTTPException(status_code=401, detail="User not authenticated.")
    
    # Fetch full user profile from database to get image URLs
    person = await people_queries.get_person_by_id_from_db(person_id)
    if not person:
        raise HTTPException(status_code=404, detail="User profile not found.")

    # Check if account is banned (even with active session)
    if person.get("is_banned"):
        ban_reason = person.get("ban_reason", "Your account has been suspended")
        logger.warning(f"Banned user accessing /me endpoint: {mask_email(person.get('email'))}")
        # Clear their session
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied. {ban_reason}. If you believe this is an error, please contact support.",
            headers={
                "X-Ban-Reason": ban_reason,
                "X-Session-Cleared": "true"
            }
        )

    # Get email verification status
    verification_status = await email_verification_queries.get_verification_status(person_id)
    
    # Get onboarding status
    onboarding_status = await onboarding_queries.get_onboarding_status(person_id)
    
    # Check if user has campaign with necessary data
    campaigns = await campaign_queries.get_all_campaigns_from_db(person_id=person_id)
    needs_onboarding = True
    has_campaign_data = False
    
    if campaigns:
        # Check if any campaign has keywords and ideal podcast description
        for campaign in campaigns:
            if (campaign.get('campaign_keywords') and 
                len(campaign['campaign_keywords']) > 0 and 
                campaign.get('ideal_podcast_description')):
                has_campaign_data = True
                needs_onboarding = False
                break
    
    # Calculate grace period end date for email verification
    grace_period_end_date = None
    if not verification_status.get("email_verified") and person.get("created_at"):
        from datetime import datetime, timezone, timedelta
        created_at = person.get("created_at")
        grace_cutoff = datetime(2025, 9, 1, 0, 0, 0, tzinfo=timezone.utc)
        
        # If user was created before Sept 1, 2025, they have grace period
        if created_at < grace_cutoff:
            # Grace period ends Sept 30, 2025
            grace_period_end_date = "2025-09-30"
    
    # Check if user has an active onboarding token
    active_onboarding_token = await onboarding_queries.get_active_onboarding_token(person_id)
    has_onboarding_token = active_onboarding_token is not None
    
    # Combine session data with profile data
    user_info = {
        **current_user,  # Include session data (username, role, person_id, full_name)
        "profile_image_url": person.get("profile_image_url"),
        "profile_banner_url": person.get("profile_banner_url"),
        "bio": person.get("bio"),
        "website": person.get("website"),
        "location": person.get("location"),
        "timezone": person.get("timezone"),
        "linkedin_profile_url": person.get("linkedin_profile_url"),
        "twitter_profile_url": person.get("twitter_profile_url"),
        "instagram_profile_url": person.get("instagram_profile_url"),
        "tiktok_profile_url": person.get("tiktok_profile_url"),
        "notification_settings": person.get("notification_settings"),
        "privacy_settings": person.get("privacy_settings"),
        
        # Email verification status
        "email_verified": verification_status.get("email_verified"),
        "email_verified_at": verification_status.get("email_verified_at"),
        "email_verification_required": not verification_status.get("email_verified"),
        "grace_period_end_date": grace_period_end_date,
        
        # Onboarding status
        "onboarding_completed": onboarding_status.get("onboarding_completed"),
        "onboarding_completed_at": onboarding_status.get("onboarding_completed_at"),
        "needs_onboarding": needs_onboarding,
        "has_campaign_data": has_campaign_data,
        "has_onboarding_token": has_onboarding_token,
        
        # Combined status flags for frontend
        "show_verification_banner": not verification_status.get("email_verified"),
        "show_onboarding_button": needs_onboarding and not has_campaign_data,
        
        # Session timeout information
        "session_created_at": request.session.get("session_created_at"),
        "last_activity": request.session.get("last_activity"),
        "session_timeout_hours": 2  # Inactivity timeout in hours
    }
    
    # Calculate time remaining before session expires
    from podcast_outreach.api.session_middleware import get_session_time_remaining
    time_remaining = get_session_time_remaining(request.session)
    if time_remaining:
        user_info["session_time_remaining_minutes"] = int(time_remaining.total_seconds() / 60)
    
    return user_info

@router.post("/request-onboarding", summary="Request Onboarding Link")
async def request_onboarding(
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Request an onboarding link for the current user.
    Creates a new token if none exists or if the existing one is expired.
    Only available for client users - admin and staff cannot use onboarding.
    """
    try:
        # Check user role - only clients can request onboarding
        user_role = current_user.get("role")
        if user_role in ["admin", "staff"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin and staff users cannot use the onboarding system. Onboarding is for clients only."
            )

        person_id = current_user.get("person_id")
        if not person_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not authenticated"
            )
        
        # Get user's first campaign
        campaigns = await campaign_queries.get_all_campaigns_from_db(person_id=person_id)
        if not campaigns:
            # Create a default campaign if none exists
            import uuid
            campaign_data = {
                "campaign_id": uuid.uuid4(),
                "person_id": person_id,
                "campaign_name": f"{current_user.get('full_name', 'User')}'s Campaign",
                "campaign_type": "targetted media campaign"
            }
            created_campaign = await campaign_queries.create_campaign_in_db(campaign_data)
            if not created_campaign:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create campaign"
                )
            campaign_id = created_campaign['campaign_id']
        else:
            campaign_id = campaigns[0]['campaign_id']
        
        # Check for existing active token
        active_token = await onboarding_queries.get_active_onboarding_token(person_id)
        
        if active_token:
            token = active_token['token']
            logger.info(f"Using existing onboarding token for person_id: {person_id}")
        else:
            # Invalidate any old tokens
            await onboarding_queries.invalidate_all_onboarding_tokens(person_id)
            
            # Create new token
            token = await onboarding_queries.create_onboarding_token(
                person_id=person_id,
                campaign_id=campaign_id,
                created_by='user_request'
            )
            
            if not token:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create onboarding token"
                )
            
            logger.info(f"Created new onboarding token for person_id: {person_id}")
        
        # Build onboarding URL
        onboarding_url = f"{FRONTEND_ORIGIN}/onboarding?token={token}"
        
        return {
            "onboarding_url": onboarding_url,
            "token": token,
            "campaign_id": str(campaign_id),
            "message": "Onboarding link generated successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error requesting onboarding: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while creating onboarding link"
        )