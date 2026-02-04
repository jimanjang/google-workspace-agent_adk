"""Pydantic schemas for Policy Dashboard API"""

from typing import Optional
from pydantic import BaseModel, Field


# ========================================
# Chrome Policy - URL Block Settings
# ========================================


class UrlBlockSettings(BaseModel):
    """URL blocking/allowing settings"""

    blocked_urls: list[str] = Field(
        default_factory=list, description="List of blocked URLs"
    )
    allowed_urls: list[str] = Field(
        default_factory=list, description="List of allowed URLs"
    )
    org_unit_id: Optional[str] = Field(
        None, description="Target Organizational Unit ID"
    )


class UrlBlockUpdateRequest(BaseModel):
    """Request to update URL blocking settings"""

    blocked_urls: Optional[list[str]] = Field(None, description="URLs to block")
    allowed_urls: Optional[list[str]] = Field(None, description="URLs to allow")


class UrlBlockResponse(BaseModel):
    """Response for URL block settings"""

    success: bool
    data: Optional[UrlBlockSettings] = None
    message: Optional[str] = None
    error: Optional[str] = None


# ========================================
# Cloud Identity - 2FA Settings
# ========================================


class TwoFactorSettings(BaseModel):
    """Two-factor authentication settings"""

    enabled: bool = Field(..., description="Whether 2FA is enforced")
    org_unit_path: Optional[str] = Field(None, description="Organizational Unit path")


class TwoFactorUpdateRequest(BaseModel):
    """Request to update 2FA enforcement"""

    enabled: bool = Field(..., description="Enable or disable 2FA enforcement")


class TwoFactorResponse(BaseModel):
    """Response for 2FA settings"""

    success: bool
    data: Optional[TwoFactorSettings] = None
    message: Optional[str] = None
    error: Optional[str] = None


# ========================================
# Policy Dashboard Overview
# ========================================


class ChromePolicySection(BaseModel):
    """Chrome Policy section for dashboard"""

    url_block: UrlBlockSettings


class IdentityPolicySection(BaseModel):
    """Cloud Identity Policy section for dashboard"""

    two_factor: TwoFactorSettings


class PolicyDashboardOverview(BaseModel):
    """Full policy dashboard overview"""

    chrome: Optional[ChromePolicySection] = None
    identity: Optional[IdentityPolicySection] = None
