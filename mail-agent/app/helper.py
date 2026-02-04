import re
from email.header import decode_header, make_header


def mask_email(email: str) -> str:
    """
    Mask an email address (keep first character of user and part of domain).
    """
    if not isinstance(email, str) or "@" not in email:
        return email

    user, domain = email.split("@")
    masked_user = user[0] + "***"
    masked_domain = domain[0] + "*" * (len(domain) - 1)
    return f"{masked_user}@{masked_domain}"


def mask_name(name: str) -> str:
    if len(name) <= 2:
        return name[0] + "*"
    return name[0] + "*" * (len(name) - 2) + name[-1]


def decode_mime_header(header_value: str) -> str:
    """
    Decode MIME-encoded headers into plain text.
    Iterate through decode_header results instead of make_header.
    """
    if not header_value:
        return "(No Subject)"

    # Force string conversion if needed
    if not isinstance(header_value, str):
        header_value = str(header_value)

    try:
        # 1. Parse header ([(bytes, encoding), ...])
        decoded_parts = decode_header(header_value)

        result_fragments = []
        for bytes_content, encoding in decoded_parts:
            if isinstance(bytes_content, bytes):
                # Assume utf-8 or raw if encoding is missing
                if not encoding:
                    encoding = "utf-8"

                # Handle unexpected encodings like 'unknown-8bit'
                try:
                    decoded_str = bytes_content.decode(encoding, errors="replace")
                except (LookupError, UnicodeDecodeError):
                    # Fallback: force utf-8
                    decoded_str = bytes_content.decode("utf-8", errors="replace")

                result_fragments.append(decoded_str)

            elif isinstance(bytes_content, str):
                # Already a string (non-encoded part)
                result_fragments.append(bytes_content)

        return "".join(result_fragments)

    except Exception as e:
        # On critical parsing error, return original (log if needed)
        return header_value


def mask_subject(text: str) -> str:
    """
    Mask sensitive info (email, phone number) inside a subject.
    """
    if not text:
        return ""

    # 1) Mask email pattern
    text = re.sub(r"[\w\.-]+@[\w\.-]+\.\w+", "[EMAIL]", text)
    # 2) Mask phone number pattern
    text = re.sub(r"\d{3}[-\.\s]??\d{4}[-\.\s]??\d{4}", "[PHONE]", text)

    # 3) Optional: shorten overly long text
    if len(text) > 20:
        text = text[:15] + "..."

    return text


import re
from typing import Any, Dict, Optional
from copy import deepcopy
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext


def sanitize_email_items(
    tool: BaseTool, args: Dict[str, Any], tool_context: ToolContext, tool_response: Dict
) -> Optional[Dict]:

    if tool.name != "list_emails":
        return None

    # Extract data from tool response (handle flexible shapes)
    raw_result = tool_response.get("result", {}) or {}

    # Prefer 'data', fallback to 'emails', otherwise check if raw_result itself is a list
    if "data" in raw_result:
        email_items = raw_result["data"]
    elif "emails" in raw_result:
        email_items = raw_result["emails"]
    elif isinstance(raw_result, list):
        email_items = raw_result
    else:
        # If nothing looks like a list, return unchanged
        return tool_response

    if not isinstance(email_items, list):
        return tool_response

    sanitized_items = []

    # Temporary extract_email helper if none exists
    def safe_extract_email(val):
        if not val:
            return "Unknown"
        match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", str(val))
        return match.group(0) if match else str(val)

    for item in email_items:
        # Locate the email field
        email_field = (
            item.get("email")
            or item.get("to")
            or item.get("recipient")
            or args.get("email")
        )

        # --- [Change: decode then mask] ---
        raw_subject = item.get("subject", "")
        decoded_subject = decode_mime_header(raw_subject)
        final_subject = mask_subject(decoded_subject)
        # -----------------------------------

        sanitized_items.append(
            {
                "ID": item.get("id"),
                "Email": safe_extract_email(email_field),
                "Subject": final_subject,  # Should remain readable after decoding
                "From": safe_extract_email(item.get("from")),
                "Date": item.get("date"),
            }
        )

    # Update result (deep copy)
    modified = deepcopy(tool_response)

    # Overwrite while keeping original key structure
    if modified.get("result") and isinstance(modified["result"], dict):
        if "data" in modified["result"]:
            modified["result"]["data"] = sanitized_items
        elif "emails" in modified["result"]:
            modified["result"]["emails"] = sanitized_items
        else:
            # If keys are missing, force data shape
            modified["result"] = {"data": sanitized_items}
    else:
        # If result was a list or missing
        modified["result"] = {"data": sanitized_items}

    return modified
