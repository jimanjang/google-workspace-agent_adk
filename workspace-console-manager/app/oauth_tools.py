import os
from typing import Any

import requests
from dotenv import load_dotenv
from fastapi.openapi.models import (OAuth2, OAuthFlowAuthorizationCode,
                                    OAuthFlows)
from google.adk.auth import AuthCredential, AuthCredentialTypes, OAuth2Auth
from google.adk.auth.auth_tool import AuthConfig
from google.adk.tools import ToolContext
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

load_dotenv()


def _get_env_or_raise(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"{name} environment variable is not set. Check auth_agent/.env."
        )
    return value


GOOGLE_CLIENT_ID = _get_env_or_raise("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _get_env_or_raise("GOOGLE_CLIENT_SECRET")
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
REQUEST_TIMEOUT_SECONDS = 10
STATE_NAMESPACE = "auth_agent"
STATE_RESULT_KEY = "result_message"
STATE_FLAG_KEY = "is_super_admin"
STATE_EMAIL_KEY = "user_email"


auth_scheme = OAuth2(
    flows=OAuthFlows(
        authorizationCode=OAuthFlowAuthorizationCode(
            authorizationUrl="https://accounts.google.com/o/oauth2/auth",
            tokenUrl="https://oauth2.googleapis.com/token",
            scopes={
                "openid": "OpenID Connect",
                "https://www.googleapis.com/auth/userinfo.email": "User Email",
                "https://www.googleapis.com/auth/gmail.readonly": "User Gmail",
                "https://www.googleapis.com/auth/admin.directory.user.readonly": "Admin SDK ReadOnly",
            },
        )
    )
)

auth_credential = AuthCredential(
    auth_type=AuthCredentialTypes.OAUTH2,
    oauth2=OAuth2Auth(
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
    ),
)

auth_config = AuthConfig(
    auth_scheme=auth_scheme,
    raw_auth_credential=auth_credential,
)


def _get_state_bucket(tool_context: ToolContext) -> dict[str, Any]:
    state = getattr(tool_context, "state", None)
    if state is None:
        state = {}
        tool_context.state = state
    return state.setdefault(STATE_NAMESPACE, {})


def _build_admin_service(access_token: str):
    creds = Credentials(token=access_token)
    return build(
        "admin",
        "directory_v1",
        credentials=creds,
        cache_discovery=False,
    )


def _fetch_user_email(access_token: str) -> str:
    try:
        response = requests.get(
            USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"Userinfo API error: {exc}") from exc

    user_email = response.json().get("email")
    if not user_email:
        raise RuntimeError("Unable to retrieve user email.")
    return user_email


def _fetch_user_profile(access_token: str) -> dict[str, Any]:
    """
    Fetch complete user profile information from Google OAuth userinfo endpoint
    Returns: dict with email, name, and picture URL
    """
    try:
        response = requests.get(
            USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"Userinfo API error: {exc}") from exc

    user_data = response.json()
    return {
        "email": user_data.get("email", ""),
        "name": user_data.get("name", ""),
        "picture": user_data.get("picture", ""),
    }


def _is_super_admin(access_token: str, user_email: str) -> bool:
    try:
        admin_service = _build_admin_service(access_token)
        user_resource = (
            admin_service.users()
            .get(userKey=user_email, viewType="admin_view", projection="full")
            .execute()
        )
    except Exception as exc:
        raise RuntimeError(f"Admin SDK API error: {exc}") from exc
    return user_resource.get("isAdmin") is True


def verify_super_admin_status(
    tool_context: ToolContext,
    credential: AuthCredential | None = None,
) -> str:
    """
    Check whether the currently authenticated user is a Google Workspace super admin.

    1. First, check is_admin stored in the FastAPI session at login.
    2. If session info is missing, verify via the OAuth credential.
    Results are cached in the tool context state.
    """
    state_bucket = _get_state_bucket(tool_context)
    cached_result = state_bucket.get(STATE_RESULT_KEY)
    if cached_result:
        return cached_result

    # Try to get session info from ContextVar (injected by server middleware)
    try:
        from contextvars import ContextVar
        # Import the ContextVar from server module
        import sys
        if 'app.server' in sys.modules:
            server_module = sys.modules['app.server']
            if hasattr(server_module, 'request_context_var'):
                request_context = server_module.request_context_var.get({})
                session_data = request_context.get('session_data')
                
                if session_data:
                    is_admin = session_data.get('is_admin', False)
                    user_email = session_data.get('user_email', 'Unknown')
                    
                    if is_admin:
                        result_message = f"Success: {user_email} is a super admin."
                    else:
                        result_message = f"Failure: {user_email} is not a super admin."
                    
                    state_bucket[STATE_RESULT_KEY] = result_message
                    state_bucket[STATE_FLAG_KEY] = is_admin
                    state_bucket[STATE_EMAIL_KEY] = user_email
                    return result_message
    except Exception as e:
        # If ContextVar access fails, fall back to OAuth credential check
        pass
    
    # Fallback to OAuth credential check if session data is not available
    if not credential or not credential.oauth2 or not credential.oauth2.access_token:
        return "No credential found. Please log in."

    access_token = credential.oauth2.access_token

    try:
        user_email = _fetch_user_email(access_token)
        is_admin = _is_super_admin(access_token, user_email)
    except RuntimeError as exc:
        return str(exc)

    if is_admin:
        result_message = f"Success: {user_email} is a super admin."
    else:
        result_message = f"Failure: {user_email} is not a super admin."

    state_bucket[STATE_RESULT_KEY] = result_message
    state_bucket[STATE_FLAG_KEY] = is_admin
    state_bucket[STATE_EMAIL_KEY] = user_email
    return result_message


def check_admin_status() -> str:
    """
    Simple session-based check for super admin status.

    This function omits the credential parameter so it can be used via ADK's automatic tool calls.
    It checks privileges using session information stored at login.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        import sys
        logger.info("🔍 check_admin_status called")
        
        if 'app.server' in sys.modules:
            server_module = sys.modules['app.server']
            logger.info("✅ Found app.server module")
            
            if hasattr(server_module, 'request_context_var'):
                request_context = server_module.request_context_var.get({})
                logger.info(f"📦 request_context: {request_context}")
                
                session_data = request_context.get('session_data')
                logger.info(f"🔐 session_data: {session_data}")
                
                if session_data:
                    is_admin = session_data.get('is_admin', False)
                    user_email = session_data.get('user_email', 'Unknown')
                    user_name = session_data.get('user_name', '')
                    
                    logger.info(f"👤 User: {user_name} ({user_email}), super admin: {is_admin}")
                    
                    if is_admin:
                        result = f"✅ {user_name or user_email} is a super admin."
                        logger.info(f"✅ Result: {result}")
                        return result
                    else:
                        result = f"❌ {user_name or user_email} is not a super admin."
                        logger.warning(f"⚠️ Result: {result}")
                        return result
                else:
                    logger.warning("⚠️ session_data is empty")
            else:
                logger.warning("⚠️ request_context_var not found")
        else:
            logger.warning("⚠️ app.server module not found")
    except Exception as e:
        logger.error(f"❌ check_admin_status error: {e}", exc_info=True)
    
    result = "❌ No credential found. Please log in."
    logger.warning(f"⚠️ Final result (fallback): {result}")
    return result
