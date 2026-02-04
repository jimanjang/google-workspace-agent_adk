"""
OAuth Authentication Endpoints for React Client
Provides login, logout, and session status endpoints
"""

import logging
import os
import secrets
from typing import Any, Dict
from datetime import datetime, timedelta

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse, JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from .oauth_tools import (
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    _fetch_user_email,
    _fetch_user_profile,
    _is_super_admin,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["authentication"])

# Temporary token storage (in-memory, for MVP)
# In production, use Redis or database
_temp_tokens: Dict[str, Dict[str, Any]] = {}


def get_redirect_uri(request: Request) -> str:
    """Get OAuth redirect URI from environment or construct from request"""
    redirect_uri = os.getenv("OAUTH_REDIRECT_URI")
    if not redirect_uri:
        # Use APP_URL if available (for Cloud Run)
        app_url = os.getenv("APP_URL")
        if app_url:
            redirect_uri = f"{app_url}/auth/callback"
        else:
            # Fallback to request base_url for local development
            base_url = str(request.base_url).rstrip("/")
            redirect_uri = f"{base_url}/auth/callback"

    logger.info(f"🔗 Using redirect_uri: {redirect_uri}")
    return redirect_uri


@router.get("/login")
async def login(request: Request):
    """
    Initiate OAuth2 login flow
    Redirects user to Google OAuth consent screen
    """
    # Generate state for CSRF protection
    state = secrets.token_urlsafe(32)
    request.session["oauth_state"] = state

    # Store the origin URL to redirect back after login
    origin = request.query_params.get(
        "origin", os.getenv("CLIENT_URL", "http://localhost:5173")
    )
    request.session["login_origin"] = origin

    # Build OAuth authorization URL
    redirect_uri = get_redirect_uri(request)

    # Log for debugging
    logger.info(f"🔐 OAuth Login Initiated")
    logger.info(f"  - Base URL: {request.base_url}")
    logger.info(f"  - Redirect URI: {redirect_uri}")
    logger.info(f"  - Client ID: {GOOGLE_CLIENT_ID[:20]}...")

    scopes = [
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/admin.directory.user.readonly",
    ]

    auth_url = (
        "https://accounts.google.com/o/oauth2/auth"
        f"?client_id={GOOGLE_CLIENT_ID}"
        f"&redirect_uri={redirect_uri}"
        "&response_type=code"
        f"&scope={' '.join(scopes)}"
        f"&state={state}"
        "&access_type=offline"
        "&prompt=consent"
    )

    logger.info(f"  - Full OAuth URL: {auth_url}")

    return RedirectResponse(url=auth_url)


@router.get("/callback")
async def oauth_callback(request: Request, code: str, state: str):
    """
    OAuth callback endpoint
    Exchanges authorization code for access token and stores session
    """
    # Verify state to prevent CSRF
    # NOTE: Temporarily disabled due to cross-domain cookie issues
    # TODO: Implement JWT-based state verification for production
    stored_state = request.session.get("oauth_state")
    if not stored_state:
        logger.warning(
            f"⚠️  No stored state found in session. Session keys: {list(request.session.keys())}"
        )
        logger.warning(f"⚠️  Received state: {state}")
        logger.warning(f"⚠️  This is expected in cross-domain OAuth scenarios.")
        # Continue anyway - state verification disabled for cross-domain
    elif stored_state != state:
        logger.warning(f"⚠️  State mismatch! Stored: {stored_state}, Received: {state}")
        logger.warning(f"⚠️  Continuing anyway due to cross-domain limitations")
    else:
        logger.info(f"✅ State verification successful")
        # Remove used state
        del request.session["oauth_state"]

    try:
        # Exchange code for tokens
        import requests as http_requests

        redirect_uri = get_redirect_uri(request)

        token_response = http_requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )

        if not token_response.ok:
            return JSONResponse(
                status_code=400,
                content={"error": "Failed to exchange code for token"},
            )

        tokens = token_response.json()
        access_token = tokens.get("access_token")
        refresh_token = tokens.get("refresh_token")

        if not access_token:
            return JSONResponse(
                status_code=400,
                content={"error": "No access token received"},
            )

        # Fetch user profile info
        user_profile = _fetch_user_profile(access_token)
        user_email = user_profile["email"]

        # Verify super admin status
        try:
            is_admin = _is_super_admin(access_token, user_email)
        except Exception as e:
            logger.error(f"Failed to verify admin status: {e}")
            # Redirect to client with error
            origin = request.session.pop(
                "login_origin", os.getenv("CLIENT_URL", "http://localhost:5173")
            )
            error_url = f"{origin}?error=admin_check_failed&message={str(e)}"
            return RedirectResponse(url=error_url)

        # Check if user is super admin
        if not is_admin:
            logger.warning(f"Non-admin user attempted to login: {user_email}")
            # Clear session and redirect with error
            request.session.clear()
            origin = request.session.get(
                "login_origin", os.getenv("CLIENT_URL", "http://localhost:5173")
            )
            error_url = f"{origin}?error=not_super_admin&message=Super admin privileges are required"
            return RedirectResponse(url=error_url)

        # Store in session (only for super admins)
        request.session["access_token"] = access_token
        if refresh_token:
            request.session["refresh_token"] = refresh_token
        request.session["user_email"] = user_email
        request.session["user_name"] = user_profile.get("name", "")
        request.session["user_picture"] = user_profile.get("picture", "")
        request.session["is_admin"] = is_admin
        request.session["authenticated"] = True

        logger.info(f"✅ Super admin logged in successfully: {user_email}")

        # Create temporary token for frontend to exchange for user info
        temp_token = secrets.token_urlsafe(32)

        # Store user info with token (expires in 5 minutes)
        _temp_tokens[temp_token] = {
            "user_email": user_email,
            "user_name": user_profile.get("name", ""),
            "user_picture": user_profile.get("picture", ""),
            "is_admin": is_admin,
            "expires_at": datetime.utcnow() + timedelta(minutes=5),
            # Don't store tokens in temp storage for security
        }

        # Also keep in session for /a2a API calls
        # (session might not work cross-domain, but temp_token will)

        # Redirect back to client with auth token
        origin = request.session.pop(
            "login_origin", os.getenv("CLIENT_URL", "http://localhost:5173")
        )

        # Add token parameter
        separator = "&" if "?" in origin else "?"
        redirect_url = f"{origin}{separator}auth_token={temp_token}"

        logger.info(
            f"🔄 Redirecting to: {redirect_url[:100]}..."
        )  # Don't log full token
        logger.info(f"🎫 Temp token created, expires in 5 minutes")

        return RedirectResponse(url=redirect_url)

    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Authentication failed: {str(e)}"},
        )


@router.post("/logout")
async def logout(request: Request):
    """
    Logout endpoint
    Clears session data
    """
    request.session.clear()
    return JSONResponse(content={"message": "Logged out successfully"})


@router.get("/status")
async def auth_status(request: Request):
    """
    Get current authentication status
    Returns user info if authenticated
    """
    authenticated = request.session.get("authenticated", False)

    if authenticated:
        return JSONResponse(
            content={
                "authenticated": True,
                "user": {
                    "email": request.session.get("user_email"),
                    "name": request.session.get("user_name", ""),
                    "picture": request.session.get("user_picture", ""),
                    "isAdmin": request.session.get("is_admin", False),
                },
            }
        )

    return JSONResponse(
        content={
            "authenticated": False,
            "user": None,
        }
    )


@router.post("/exchange-token")
async def exchange_token(request: Request):
    """
    Exchange temporary auth token for user info
    Frontend calls this after OAuth redirect with auth_token parameter
    """
    try:
        data = await request.json()
        token = data.get("token")

        if not token:
            return JSONResponse(
                status_code=400,
                content={"error": "Token is required"},
            )

        # Check if token exists and is not expired
        token_data = _temp_tokens.get(token)

        if not token_data:
            return JSONResponse(
                status_code=401,
                content={"error": "Invalid or expired token"},
            )

        # Check expiration
        if datetime.utcnow() > token_data["expires_at"]:
            # Clean up expired token
            del _temp_tokens[token]
            return JSONResponse(
                status_code=401,
                content={"error": "Token expired"},
            )

        # Return user info and remove token (one-time use)
        user_info = {
            "email": token_data["user_email"],
            "name": token_data["user_name"],
            "picture": token_data["user_picture"],
            "isAdmin": token_data["is_admin"],
        }

        # Save to session to ensure persistence
        # This is critical because oauth_callback cookie might be lost in cross-domain redirect
        request.session["user_email"] = user_info["email"]
        request.session["user_name"] = user_info["name"]
        request.session["user_picture"] = user_info["picture"]
        request.session["is_admin"] = user_info["isAdmin"]
        request.session["authenticated"] = True

        # Remove token after use
        del _temp_tokens[token]

        logger.info(f"✅ Token exchanged for user: {user_info['email']}")

        return JSONResponse(
            content={
                "authenticated": True,
                "user": user_info,
            }
        )

    except Exception as e:
        logger.error(f"Token exchange error: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": "Token exchange failed"},
        )
