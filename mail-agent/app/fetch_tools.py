import base64
import logging
import os
import sys

from email import message_from_string
from email.header import decode_header, make_header
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)
from .backoff import is_retryable_http_error

logger = logging.getLogger(__name__)


# Error sanitization utility
def _sanitize_api_error(error: HttpError) -> str:
    """API 에러 메시지에서 민감한 정보를 제거합니다."""
    status_code = (
        getattr(error.resp, "status", None) if hasattr(error, "resp") else None
    )
    messages = {
        400: "요청 형식이 올바르지 않습니다.",
        401: "인증에 실패했습니다.",
        403: "해당 작업에 대한 권한이 없습니다.",
        404: "요청한 리소스를 찾을 수 없습니다.",
        429: "요청이 너무 많습니다. 잠시 후 다시 시도해주세요.",
    }
    if status_code in messages:
        return f"{messages[status_code]} (Error: {status_code})"
    if status_code and status_code >= 500:
        return f"서버 오류가 발생했습니다. (Error: {status_code})"
    return f"API 오류가 발생했습니다. (Error: {status_code})"


# Date validation utility
def _validate_date_format(date_str: str, param_name: str = "date") -> tuple[bool, str]:
    """
    날짜 형식을 검증합니다. YYYY/MM/DD 또는 YYYY-MM-DD 형식 지원.

    Returns:
        (is_valid, error_message_or_normalized_date)
    """
    import re
    from datetime import datetime

    if not date_str:
        return False, f"{param_name}이(가) 비어있습니다."

    # YYYY/MM/DD 또는 YYYY-MM-DD 패턴 확인
    pattern = r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$"
    match = re.match(pattern, date_str.strip())

    if not match:
        return (
            False,
            f"{param_name} 형식이 올바르지 않습니다. YYYY/MM/DD 또는 YYYY-MM-DD 형식을 사용해주세요.",
        )

    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))

    # 날짜 유효성 검증
    try:
        datetime(year, month, day)
    except ValueError:
        return False, f"{param_name}이(가) 유효하지 않습니다: {date_str}"

    # Gmail API용 형식으로 정규화 (YYYY/MM/DD)
    normalized = f"{year}/{month:02d}/{day:02d}"
    return True, normalized


try:
    from auth import get_delegated_credentials
except ModuleNotFoundError:
    # If auth.py lives under agent-starter instead of user-agent
    sys.path.append(
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    )
    from auth import get_delegated_credentials


@retry(
    # Retry up to 5 times
    stop=stop_after_attempt(5),
    # Exponential backoff starting at 1 second (max 60 seconds)
    wait=wait_exponential(multiplier=1, min=1, max=60),
    # Retry only on retryable HttpError status codes
    retry=retry_if_exception_type(HttpError)
    & retry_if_exception_type(lambda e: is_retryable_http_error(e)),
    reraise=True,  # Re-raise if retries still end in failure
)
def fetch_email_detail(user_email: str, email_id: str) -> dict:
    """
    Fetch raw email data by ID and extract headers and body.
    Used when detailed content (e.g., spam analysis) is needed.

    Args:
        user_email (str): user email address
        email_id (str): ID of the email to fetch

    Returns:
        dict: detailed data including headers, body, and raw text
    """
    scopes = ["https://www.googleapis.com/auth/gmail.readonly"]

    # Acquire credentials
    try:
        credentials = get_delegated_credentials(user_email=user_email, scopes=scopes)
    except NameError:
        return {"error": "Authentication module not found."}

    service = build("gmail", "v1", credentials=credentials)

    # Use format='raw' to fetch the full MIME message
    message = (
        service.users()
        .messages()
        .get(userId=user_email, id=email_id, format="raw")
        .execute()
    )

    raw_data = message.get("raw")
    if not raw_data:
        raise ValueError("Raw data not found.")

    # Base64 decode
    raw_text = base64.urlsafe_b64decode(raw_data).decode("utf-8", errors="ignore")

    # --- Core logic to split header and body text ---
    msg_parser = message_from_string(raw_text)

    # Extract full header text
    header_text = msg_parser.as_string(maxheaderlen=0)

    # Extract body (simplified multipart handling)
    body_text = ""
    if msg_parser.is_multipart():
        for part in msg_parser.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition"))

            if ctype == "text/plain" and "attachment" not in cdispo:
                try:
                    body_text = part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", errors="ignore"
                    )
                except (UnicodeDecodeError, AttributeError, TypeError) as e:
                    logger.warning(f"Email body decode failed: {e}")
                    body_text = part.get_payload(decode=False)
                break
    else:
        # Extract body when there is a single part
        try:
            body_text = msg_parser.get_payload(decode=True).decode(
                msg_parser.get_content_charset() or "utf-8", errors="ignore"
            )
        except (UnicodeDecodeError, AttributeError, TypeError) as e:
            logger.warning(f"Email body decode failed: {e}")
            body_text = msg_parser.get_payload(decode=False)

    # -----------------------------------------------

    return {
        "id": email_id,
        "threadId": message.get("threadId"),
        "Subject": str(
            make_header(decode_header(msg_parser.get("Subject", "No Subject")))
        ),
        "From": str(
            make_header(decode_header(msg_parser.get("From", "Sender info missing")))
        ),
        "Date": msg_parser.get("Date", "No date info"),
        "header_text": header_text,
        "body_text": body_text,
        "raw_email_text": raw_text,  # raw content for analysis tools
    }


@retry(
    # Retry up to 5 times
    stop=stop_after_attempt(5),
    # Exponential backoff starting at 1 second (max 60 seconds)
    wait=wait_exponential(multiplier=1, min=1, max=60),
    # Retry only on retryable HttpError status codes
    retry=retry_if_exception_type(HttpError)
    & retry_if_exception_type(lambda e: is_retryable_http_error(e)),
    reraise=True,  # Re-raise if retries still end in failure
)
def list_emails(  # Use the provided function name
    user_email: str, start_date: str, end_date: str
) -> dict:
    """
    Use the Gmail API to fetch emails within a specific period,
    separating each email's headers and body. Includes retry logic.

    Args:
        email (str): user email to query ('me' or actual email).
        start_date (str): start date (YYYY/MM/DD).
        end_date (str): end date (YYYY/MM/DD).

    Returns:
        dict: list of retrieved email metadata and header/body text or an error message.
    """
    logger.info(f"[Tool] list_emails running (range: {start_date} ~ {end_date})")

    # 날짜 형식 검증
    is_valid, result = _validate_date_format(start_date, "start_date")
    if not is_valid:
        return {"success": False, "error": result}
    start_date = result  # 정규화된 날짜

    is_valid, result = _validate_date_format(end_date, "end_date")
    if not is_valid:
        return {"success": False, "error": result}
    end_date = result  # 정규화된 날짜

    scopes = [
        "https://www.googleapis.com/auth/gmail.readonly",
    ]

    # Acquire credentials (assumed external module)
    try:
        # Assume 'get_delegated_credentials' is defined externally
        credentials = get_delegated_credentials(user_email=user_email, scopes=scopes)
    except NameError:
        return {
            "success": False,
            "error": "Credential helper (get_delegated_credentials) not found.",
        }

    if not credentials:
        return {"success": False, "error": "Authentication failed"}

    try:
        service = build("gmail", "v1", credentials=credentials)

        # 1. Retrieve message ID list (no retry in this step)
        query_string = f"after:{start_date} before:{end_date}"
        logger.debug(f"[Query] {query_string}")

        results = (
            service.users().messages().list(userId=user_email, q=query_string).execute()
        )
        message_ids = results.get("messages", [])

        if not message_ids:
            return {
                "success": True,
                "data": [],
                "message": f"No emails match {query_string}.",
            }

        # 2. Fetch only metadata for each ID (could batch; doing per-call optimization)
        # Use format='metadata' for lightweight fetch
        email_data_results = []

        # Callback for batch requests
        def batch_callback(request_id, response, exception):
            if exception:
                logger.error(f"Batch request failed: {exception}")
                return

            payload = response.get("payload", {})
            headers = payload.get("headers", [])

            info = {"id": response.get("id")}
            for header in headers:
                if header["name"] in ["Subject", "From", "Date"]:
                    info[header["name"]] = header["value"]

            email_data_results.append(info)

        batch = service.new_batch_http_request(callback=batch_callback)

        for msg_info in message_ids:
            batch.add(
                service.users()
                .messages()
                .get(
                    userId=user_email,
                    id=msg_info["id"],
                    format="metadata",
                    metadataHeaders=["Subject", "From", "Date"],
                )
            )

        batch.execute()

        # 3. Return results
        return {"success": True, "data": email_data_results}

    except HttpError as error:
        # Handle errors occurring during message ID fetch
        logger.error(f"Gmail API error: {error}")
        return {"success": False, "error": _sanitize_api_error(error)}


def get_unread_messages(admin_email: str) -> list[dict]:
    """Fetch unread emails."""
    credentials = get_delegated_credentials(
        admin_email=admin_email,
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
    )

    service = build("gmail", "v1", credentials=credentials)

    # Gmail search query: is:unread (fetch unread mail)
    query = "is:unread"

    results = (
        service.users().messages().list(userId="me", q=query, maxResults=50).execute()
    )

    messages = results.get("messages", [])

    logger.info(f"Unread messages found: {len(messages)}")

    unread_data = []

    for msg in messages:
        msg_id = msg["id"]
        message = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=msg_id,
                format="metadata",
                metadataHeaders=["Subject", "From", "Date"],
            )
            .execute()
        )

        payload = message.get("payload", {})
        headers = payload.get("headers", [])

        info = {"id": msg_id}

        for header in headers:
            if header["name"] in ["Subject", "From", "Date"]:
                info[header["name"]] = header["value"]

        unread_data.append(info)

    return unread_data


def get_unread_email_yesterday(user_email: str) -> dict:
    """
    Retrieve the list of unread emails received yesterday.

    Args:
        user_email (str): user email address to query

    Returns:
        dict: retrieved email list (success flag and data)
    """
    from datetime import datetime, timedelta, time

    # Date calculations (UTC)
    today = datetime.utcnow().date()
    yesterday = today - timedelta(days=1)

    # Compute start (00:00:00) and end (23:59:59) of yesterday
    start_dt = datetime.combine(yesterday, time.min)
    end_dt = datetime.combine(yesterday, time.max)

    start_ts = int(start_dt.timestamp())
    end_ts = int(end_dt.timestamp())

    logger.info(
        f"[Tool] get_unread_email_yesterday running (range: {start_dt} ~ {end_dt})"
    )

    # Build query with timestamps (after/before accepts epoch seconds)
    query_string = f"after:{start_ts} before:{end_ts} is:unread"
    logger.debug(f"[Query] {query_string}")

    scopes = ["https://www.googleapis.com/auth/gmail.readonly"]

    try:
        credentials = get_delegated_credentials(user_email=user_email, scopes=scopes)
    except NameError:
        return {
            "success": False,
            "error": "Credential helper (get_delegated_credentials) not found.",
        }

    if not credentials:
        return {"success": False, "error": "Authentication failed"}

    try:
        service = build("gmail", "v1", credentials=credentials)

        # 1. Retrieve message ID list
        results = (
            service.users().messages().list(userId=user_email, q=query_string).execute()
        )
        message_ids = results.get("messages", [])

        if not message_ids:
            return {
                "success": True,
                "data": [],
                "message": "No unread emails from yesterday.",
            }

        # 2. Fetch detailed info (Batch)
        email_data_results = []

        def batch_callback(request_id, response, exception):
            if exception:
                logger.error(f"Batch request failed: {exception}")
                return

            payload = response.get("payload", {})
            headers = payload.get("headers", [])

            info = {"id": response.get("id")}
            # Extract and decode Subject, From, Date
            for header in headers:
                if header["name"] == "Subject":
                    info["Subject"] = str(make_header(decode_header(header["value"])))
                elif header["name"] == "From":
                    info["From"] = str(make_header(decode_header(header["value"])))
                elif header["name"] == "Date":
                    info["Date"] = header["value"]

            email_data_results.append(info)

        batch = service.new_batch_http_request(callback=batch_callback)

        for msg_info in message_ids:
            batch.add(
                service.users()
                .messages()
                .get(
                    userId=user_email,
                    id=msg_info["id"],
                    format="metadata",
                    metadataHeaders=["Subject", "From", "Date"],
                )
            )

        batch.execute()

        return {"success": True, "data": email_data_results}

    except HttpError as error:
        logger.error(f"Gmail API error: {error}")
        return {"success": False, "error": _sanitize_api_error(error)}
