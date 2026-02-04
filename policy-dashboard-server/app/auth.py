"""Google API Authentication Module"""

import os
import json
from google.oauth2 import service_account
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv()


def get_delegated_credentials(scopes: list[str]):
    """
    Return delegated credentials using a service account with admin privileges.
    Supports both JSON string (Cloud Run) and file path (local) configurations.
    """
    admin_email = os.getenv("ADMIN_EMAIL")
    if not admin_email:
        raise ValueError("ADMIN_EMAIL environment variable must be set")

    # Option 1: JSON string (Cloud Run)
    service_account_json = os.getenv("SERVICE_ACCOUNT_JSON")
    if service_account_json:
        service_account_info = json.loads(service_account_json)
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info, scopes=scopes
        )
    else:
        # Option 2: File path (local development)
        service_account_file_path = os.getenv("SERVICE_ACCOUNT_FILE")
        if service_account_file_path and os.path.exists(service_account_file_path):
            credentials = service_account.Credentials.from_service_account_file(
                service_account_file_path, scopes=scopes
            )
        else:
            raise ValueError(
                "SERVICE_ACCOUNT_JSON or SERVICE_ACCOUNT_FILE environment variable must be set"
            )

    delegated_credentials = credentials.with_subject(admin_email)
    return delegated_credentials


def build_chrome_policy_client():
    """Build Chrome Policy API client"""
    scopes = ["https://www.googleapis.com/auth/chrome.management.policy"]
    credentials = get_delegated_credentials(scopes)
    return build("chromepolicy", "v1", credentials=credentials)


def build_admin_sdk_client():
    """Build Admin SDK Directory API client for 2FA settings"""
    scopes = [
        "https://www.googleapis.com/auth/admin.directory.user.security",
        "https://www.googleapis.com/auth/admin.directory.user",
    ]
    credentials = get_delegated_credentials(scopes)
    return build("admin", "directory_v1", credentials=credentials)


def get_customer_id() -> str:
    """Get Google Workspace Customer ID from environment"""
    customer_id = os.getenv("CUSTOMER_ID")
    if not customer_id:
        raise ValueError("CUSTOMER_ID environment variable must be set")
    return customer_id


def get_org_unit_id() -> str:
    """Get target Organizational Unit ID (optional, defaults to root)"""
    return os.getenv("ORG_UNIT_ID", "")
