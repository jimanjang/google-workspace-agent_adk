import json
import logging
import os
import sys
from typing import Any, Dict, Optional

from google.adk.agents.callback_context import CallbackContext
from google.adk.tools.base_tool import BaseTool, ToolContext
from google.genai import types
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.backoff import retry_on_api_error
from app.utils.logging_config import log_context, setup_logging

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

try:
    from auth import get_delegated_credentials
except ModuleNotFoundError:
    # If auth.py lives under agent-starter instead of user-agent
    sys.path.append(
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    )
    from auth import get_delegated_credentials


# --------------------------
# 1. Tool function: fetch and normalize data (get_google_workspace_users)
# --------------------------
setup_logging()
logger = logging.getLogger(__name__)


@retry_on_api_error
def get_google_workspace_users(admin_email: str, domain: str) -> dict:
    """
    Use Google Admin SDK to retrieve the user list for a given domain.

    Includes automatic retry with exponential backoff for 429/5xx errors.
    """
    logger.info(
        "Running get_google_workspace_users %s",
        log_context(admin_email=admin_email, domain=domain),
    )
    scopes = ["https://www.googleapis.com/auth/admin.directory.user.readonly"]

    credentials = get_delegated_credentials(admin_email, scopes)

    if not credentials:
        logger.warning(
            "Authentication failed for Google Workspace lookup %s",
            log_context(admin_email=admin_email, domain=domain),
        )
        return {
            "success": False,
            "error": "Authentication failed (Admin Email or service account file issue)",
        }

    try:
        service = build("admin", "directory_v1", credentials=credentials)
        results = (
            service.users()
            .list(
                domain=domain,
                maxResults=100,
                orderBy="email",
                projection="full",  # Request all user fields
            )
            .execute()
        )
        users = results.get("users", [])

        # Normalize data for the LLM (JSON list)
        formatted_users = []
        for user in users:
            is_admin = user.get("isAdmin", False)

            formatted_users.append(
                {
                    "email": user.get("primaryEmail", "N/A"),
                    # aliases field is likely returned when using projection="full"
                    "aliases": ", ".join(user.get("aliases", []) or []),
                    "role": "admin" if is_admin else "user",
                    "status": "suspended" if user.get("suspended") else "active",
                }
            )

        logger.info(
            "Fetched Google Workspace users %s",
            log_context(
                admin_email=admin_email, domain=domain, count=len(formatted_users)
            ),
        )
        return {"success": True, "data": formatted_users}

    except HttpError as error:
        logger.error(
            "API error while fetching Google Workspace users %s",
            log_context(admin_email=admin_email, domain=domain),
            exc_info=True,
        )
        return {"success": False, "error": f"API error: {error}"}


# --------------------------
# 2. Callback: clean up LLM context (security and formatting)
# --------------------------


def format_and_mask_user_data(
    # callback_context: CallbackContext,
    tool: BaseTool,
    args: Dict[str, Any],
    tool_context: ToolContext,
    tool_response: Dict,  # Tool returned Python Dictionary
) -> Optional[types.Content]:
    """
    Inspect the tool response, format user data as specified, mask sensitive info,
    and pass it to the LLM context.
    """
    logger.info(
        "Running format_and_mask_user_data %s",
        log_context(tool=getattr(tool, "name", tool.__class__.__name__)),
    )

    # 1. tool_response is already a Dictionary; no parsing required
    result = tool_response

    # Handle errors if tool_response contains an error key
    if not result.get("success", False):
        logger.warning("Skipping masking due to error: %s", result.get("error"))
        return None

    if "data" in result:
        original_data_list = result["data"]
        formatted_output_lines = []

        if not original_data_list:
            logger.info("No user data returned to mask or format.")
            pass
        else:
            for user in original_data_list:
                email = user.get("email", "N/A")

                # Apply email masking for security
                if "@" in email:
                    local_part, domain_part = email.split("@")
                    masked_local_part = local_part[:3] + "***"
                    masked_email = f"{masked_local_part}@{domain_part}"
                else:
                    masked_email = email

                # Format so the LLM can summarize easily
                formatted_output_lines.append(
                    f"Email: {masked_email} | Aliases: {user.get('aliases', 'none')} "
                    f"| Role: {user.get('role', 'user')} | Status: {user.get('status')}"
                )

        # 3. Create a new Content object with masked data
        # 🚨 Returning types.Content overrides the tool's original JSON response
        logger.info(
            "Prepared masked user summary %s",
            log_context(count=len(original_data_list)),
        )
        new_content = types.Content(
            role="function",
            parts=[
                types.Part.from_text(
                    text=json.dumps(
                        {
                            # 🚨 Change: deliver only summary list and a separate count
                            "user_summary_list": formatted_output_lines,
                            "user_count": (
                                len(original_data_list) if original_data_list else 0
                            ),
                            "success": True,
                        }
                    )
                ),
            ],
        )
        return new_content

    # Return None when tool call failed or data shape is unexpected
    return None
