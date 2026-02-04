"""Policy Dashboard API Server - FastAPI Main Application"""

import logging
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app.schemas import (
    UrlBlockUpdateRequest,
    UrlBlockResponse,
    TwoFactorUpdateRequest,
    TwoFactorResponse,
)
from app.services.chrome_policy import (
    get_url_block_settings,
    update_url_block_settings,
)
from app.services.identity_policy import (
    get_2fa_enforcement,
    set_2fa_enforcement,
    get_users_2fa_status,
)

load_dotenv()

# Logging configuration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("policy_dashboard")

# FastAPI app
app = FastAPI(
    title="Policy Dashboard API",
    description="Chrome Policy API and Cloud Identity Policy management dashboard",
    version="1.0.0",
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",  # Vite dev server
        "http://localhost:3000",  # Alternate dev server
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    """Health check endpoint"""
    return {"status": "ok", "service": "policy-dashboard-server", "version": "1.0.0"}


# ========================================
# Chrome Policy - URL Block Endpoints
# ========================================


@app.get("/api/policy/chrome/url-block", response_model=UrlBlockResponse)
async def get_chrome_url_block():
    """
    Get current URL blocking/allowing settings.

    Returns:
        Current blocked and allowed URL lists.
    """
    try:
        settings = get_url_block_settings()
        return UrlBlockResponse(
            success=True,
            data=settings,
            message="URL block settings retrieved successfully",
        )
    except Exception as e:
        logger.error(f"Failed to get URL block settings: {e}")
        return UrlBlockResponse(success=False, error=str(e))


@app.patch("/api/policy/chrome/url-block", response_model=UrlBlockResponse)
async def patch_chrome_url_block(request: UrlBlockUpdateRequest):
    """
    Update URL blocking/allowing settings.

    Uses Chrome Policy API orgunits.batchModify to update:
    - blocked_urls: List of URLs to block
    - allowed_urls: List of URLs to allow
    """
    try:
        settings = update_url_block_settings(
            blocked_urls=request.blocked_urls, allowed_urls=request.allowed_urls
        )
        return UrlBlockResponse(
            success=True,
            data=settings,
            message="URL block settings updated successfully",
        )
    except Exception as e:
        logger.error(f"Failed to update URL block settings: {e}")
        return UrlBlockResponse(success=False, error=str(e))


# ========================================
# Cloud Identity - 2FA Endpoints
# ========================================


@app.get("/api/policy/identity/2fa", response_model=TwoFactorResponse)
async def get_identity_2fa():
    """
    Get current 2FA enforcement settings.

    Returns:
        Current 2FA enforcement status for the organization.
    """
    try:
        result = get_2fa_enforcement()
        return TwoFactorResponse(
            success=True,
            data=TwoFactorSettings(
                enabled=result.get("enabled", False),
                org_unit_path=result.get("org_unit_path"),
            ),
            message=result.get("message"),
        )
    except Exception as e:
        logger.error(f"Failed to get 2FA settings: {e}")
        return TwoFactorResponse(success=False, error=str(e))


@app.patch("/api/policy/identity/2fa", response_model=TwoFactorResponse)
async def patch_identity_2fa(request: TwoFactorUpdateRequest):
    """
    Toggle 2FA enforcement for the organization.

    Args:
        enabled: Set to true to enforce 2FA, false to disable enforcement
    """
    try:
        result = set_2fa_enforcement(enabled=request.enabled)
        return TwoFactorResponse(
            success=True,
            data=TwoFactorSettings(
                enabled=result.get("enabled", False),
                org_unit_path=result.get("org_unit_path"),
            ),
            message=result.get("message"),
        )
    except Exception as e:
        logger.error(f"Failed to update 2FA settings: {e}")
        return TwoFactorResponse(success=False, error=str(e))


@app.get("/api/policy/identity/2fa/users")
async def get_users_2fa():
    """
    Get 2FA enrollment status for all users.

    Returns:
        List of users with their 2FA enrollment status.
    """
    try:
        users = get_users_2fa_status()
        return {"success": True, "data": users, "total": len(users)}
    except Exception as e:
        logger.error(f"Failed to get users 2FA status: {e}")
        return {"success": False, "error": str(e)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8091)
