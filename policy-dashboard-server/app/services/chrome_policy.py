"""Chrome Policy API Service - URL Blocking Management"""

import logging
from typing import Optional

from googleapiclient.errors import HttpError

from app.auth import build_chrome_policy_client, get_customer_id, get_org_unit_id
from app.backoff import retry_on_api_error
from app.schemas import UrlBlockResponse

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Chrome Policy schema names for URL blocking
URL_BLOCKLIST_SCHEMA = "chrome.users.UrlBlocking"


@retry_on_api_error
def get_url_block_settings(org_unit_id: Optional[str] = None) -> UrlBlockResponse:
    """
    Retrieve current URL blocking/allowing settings from Chrome Policy API.

    Includes automatic retry with exponential backoff for 429/5xx errors.

    Args:
        org_unit_id: Target OU ID (optional, uses env default)

    Returns:
        UrlBlockResponse with blocked and allowed URLs
    """
    logger.info("📋 Fetching URL block settings from Chrome Policy API")

    try:
        service = build_chrome_policy_client()
        customer_id = get_customer_id()
        target_org_unit = org_unit_id or get_org_unit_id()

        # Build the policy target key
        policy_target_key = {
            "targetResource": (
                f"orgunits/{target_org_unit}" if target_org_unit else f"orgunits/"
            )
        }

        # Resolve policy values for URL blocking
        request_body = {
            "policySchemaFilter": URL_BLOCKLIST_SCHEMA,
            "policyTargetKey": policy_target_key,
        }

        result = (
            service.customers()
            .policies()
            .resolve(customer=f"customers/{customer_id}", body=request_body)
            .execute()
        )

        blocked_urls = []
        allowed_urls = []

        # Parse the resolved policies
        resolved_policies = result.get("resolvedPolicies", [])
        for policy in resolved_policies:
            policy_value = policy.get("value", {}).get("value", {})

            # Extract URL lists from policy value
            if "urlBlocklist" in policy_value:
                blocked_urls = policy_value.get("urlBlocklist", [])
            if "urlAllowlist" in policy_value:
                allowed_urls = policy_value.get("urlAllowlist", [])

        logger.info(
            f"✅ Retrieved {len(blocked_urls)} blocked URLs and {len(allowed_urls)} allowed URLs"
        )

        return UrlBlockResponse(
            blocked_urls=blocked_urls,
            allowed_urls=allowed_urls,
            org_unit_id=target_org_unit,
        )

    except HttpError as e:
        logger.error(f"❌ Chrome Policy API error: {e}")
        raise
    except Exception as e:
        logger.error(f"❌ Unexpected error fetching URL block settings: {e}")
        raise


@retry_on_api_error
def update_url_block_settings(
    blocked_urls: Optional[list[str]] = None,
    allowed_urls: Optional[list[str]] = None,
    org_unit_id: Optional[str] = None,
) -> UrlBlockResponse:
    """
    Update URL blocking/allowing settings via Chrome Policy API.
    Uses orgunits.batchModify for efficient updates.

    Includes automatic retry with exponential backoff for 429/5xx errors.

    Args:
        blocked_urls: List of URLs to block
        allowed_urls: List of URLs to allow
        org_unit_id: Target OU ID (optional)

    Returns:
        Updated UrlBlockSettings
    """
    logger.info("🔧 Updating URL block settings via Chrome Policy API")
    logger.info(f"   📛 Blocked URLs: {len(blocked_urls or [])} items")
    logger.info(f"   ✅ Allowed URLs: {len(allowed_urls or [])} items")

    try:
        service = build_chrome_policy_client()
        customer_id = get_customer_id()
        target_org_unit = org_unit_id or get_org_unit_id()

        # Build the policy target key
        policy_target_key = {
            "targetResource": (
                f"orgunits/{target_org_unit}" if target_org_unit else f"orgunits/"
            )
        }

        # Build modification requests
        modify_requests = []

        if blocked_urls is not None:
            modify_requests.append(
                {
                    "policyTargetKey": policy_target_key,
                    "policyValue": {
                        "policySchema": f"chrome.users.{URL_BLOCKLIST_SCHEMA}",
                        "value": {"urlBlocklist": blocked_urls},
                    },
                    "updateMask": "urlBlocklist",
                }
            )

        if allowed_urls is not None:
            modify_requests.append(
                {
                    "policyTargetKey": policy_target_key,
                    "policyValue": {
                        "policySchema": f"chrome.users.{URL_BLOCKLIST_SCHEMA}",
                        "value": {"urlAllowlist": allowed_urls},
                    },
                    "updateMask": "urlAllowlist",
                }
            )

        if modify_requests:
            # Execute batchModify
            service.customers().policies().orgunits().batchModify(
                customer=f"customers/{customer_id}", body={"requests": modify_requests}
            ).execute()

            logger.info("✅ URL block settings updated successfully")

        # Return current settings after update
        return get_url_block_settings(org_unit_id)

    except HttpError as e:
        logger.error(f"❌ Chrome Policy API error during update: {e}")
        raise
    except Exception as e:
        logger.error(f"❌ Unexpected error updating URL block settings: {e}")
        raise
