# podcast_outreach/api/session_middleware.py

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from podcast_outreach.logging_config import get_logger
from podcast_outreach.utils.pii_masking import mask_email

logger = get_logger(__name__)

# Session timeout configuration
SESSION_INACTIVITY_TIMEOUT_HOURS = 2  # 2 hours of inactivity before logout
SESSION_ABSOLUTE_TIMEOUT_DAYS = 14  # Maximum session duration regardless of activity

# Paths that don't require session activity tracking
EXEMPT_PATHS = [
    "/docs",
    "/redoc",
    "/openapi.json",
    "/static",
    "/favicon.ico",
    "/api-status",
    "/health",
    "/webhooks",
]

def is_path_exempt(path: str) -> bool:
    """Check if a path is exempt from session activity tracking."""
    if not isinstance(path, str):
        return False
    for exempt_path in EXEMPT_PATHS:
        if path == exempt_path or path.startswith(exempt_path + "/"):
            return True
    return False

class SessionInactivityMiddleware(BaseHTTPMiddleware):
    """
    Middleware that tracks user activity and enforces session timeout after inactivity.
    
    This middleware:
    1. Tracks the last activity timestamp for authenticated sessions
    2. Expires sessions that have been inactive for too long
    3. Updates the last activity timestamp on each valid request
    """
    
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        
        # Skip activity tracking for exempt paths
        if is_path_exempt(path):
            return await call_next(request)
        
        # Check if user has an active session
        if hasattr(request, 'session') and request.session:
            username = request.session.get("username")
            
            if username:
                current_time = datetime.now(timezone.utc)
                last_activity_str = request.session.get("last_activity")
                session_created_str = request.session.get("session_created_at")
                
                # Check for session creation time (absolute timeout)
                if session_created_str:
                    try:
                        session_created = datetime.fromisoformat(session_created_str)
                        session_age = current_time - session_created
                        
                        # Check if session has exceeded absolute timeout
                        if session_age > timedelta(days=SESSION_ABSOLUTE_TIMEOUT_DAYS):
                            logger.warning(
                                f"Session for user '{mask_email(username)}' exceeded absolute timeout "
                                f"({SESSION_ABSOLUTE_TIMEOUT_DAYS} days). Clearing session."
                            )
                            request.session.clear()
                            return JSONResponse(
                                status_code=401,
                                content={
                                    "detail": "Session expired. Please log in again.",
                                    "error_code": "SESSION_EXPIRED_ABSOLUTE"
                                }
                            )
                    except (ValueError, TypeError) as e:
                        logger.error(f"Error parsing session_created_at: {e}")
                
                # Check for inactivity timeout
                if last_activity_str:
                    try:
                        last_activity = datetime.fromisoformat(last_activity_str)
                        time_since_activity = current_time - last_activity
                        
                        # Check if session has been inactive too long
                        if time_since_activity > timedelta(hours=SESSION_INACTIVITY_TIMEOUT_HOURS):
                            logger.info(
                                f"Session for user '{mask_email(username)}' expired due to inactivity "
                                f"({SESSION_INACTIVITY_TIMEOUT_HOURS} hours)"
                            )
                            request.session.clear()
                            return JSONResponse(
                                status_code=401,
                                content={
                                    "detail": f"Session expired due to {SESSION_INACTIVITY_TIMEOUT_HOURS} hours of inactivity. Please log in again.",
                                    "error_code": "SESSION_EXPIRED_INACTIVITY"
                                }
                            )
                    except (ValueError, TypeError) as e:
                        logger.error(f"Error parsing last_activity timestamp: {e}")
                        # If we can't parse the timestamp, treat it as a new session
                        request.session["last_activity"] = current_time.isoformat()
                else:
                    # First activity for this session, set the timestamp
                    request.session["last_activity"] = current_time.isoformat()
                    if not session_created_str:
                        request.session["session_created_at"] = current_time.isoformat()
                
                # Update last activity timestamp for valid, active sessions
                # We do this before calling the endpoint to ensure it's always updated
                request.session["last_activity"] = current_time.isoformat()
                
                # Log activity tracking (debug level to avoid noise, with PII masking)
                logger.debug(f"Updated last_activity for user '{mask_email(username)}'")
        
        # Proceed with the request
        response = await call_next(request)
        
        # Add session info headers for client awareness (optional)
        if hasattr(request, 'session') and request.session and request.session.get("username"):
            last_activity = request.session.get("last_activity")
            if last_activity:
                response.headers["X-Session-Last-Activity"] = last_activity
                response.headers["X-Session-Timeout-Hours"] = str(SESSION_INACTIVITY_TIMEOUT_HOURS)
        
        return response

def get_session_time_remaining(session: dict) -> Optional[timedelta]:
    """
    Calculate the time remaining before session expires due to inactivity.
    
    Args:
        session: The session dictionary
        
    Returns:
        timedelta representing time remaining, or None if session is invalid
    """
    if not session or not session.get("username"):
        return None
    
    last_activity_str = session.get("last_activity")
    if not last_activity_str:
        return timedelta(hours=SESSION_INACTIVITY_TIMEOUT_HOURS)
    
    try:
        last_activity = datetime.fromisoformat(last_activity_str)
        current_time = datetime.now(timezone.utc)
        time_since_activity = current_time - last_activity
        timeout_duration = timedelta(hours=SESSION_INACTIVITY_TIMEOUT_HOURS)
        
        if time_since_activity >= timeout_duration:
            return timedelta(0)  # Session has expired
        
        return timeout_duration - time_since_activity
    except (ValueError, TypeError):
        return None

def is_session_active(session: dict) -> bool:
    """
    Check if a session is still active based on inactivity timeout.
    
    Args:
        session: The session dictionary
        
    Returns:
        True if session is active, False if expired or invalid
    """
    time_remaining = get_session_time_remaining(session)
    return time_remaining is not None and time_remaining > timedelta(0)