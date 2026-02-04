# shared/error_utils.py
"""
Error message sanitization utilities for production safety.

API 에러 메시지에서 민감한 정보(이메일, 토큰, 내부 경로 등)를 제거하고
사용자 친화적인 메시지로 변환합니다.
"""

import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def sanitize_error_message(
    error: Exception, context: str = "operation", include_status_code: bool = True
) -> str:
    """
    API 에러 메시지에서 민감한 정보를 제거하고 사용자 친화적 메시지로 변환합니다.

    Args:
        error: 원본 예외 객체
        context: 에러가 발생한 컨텍스트 (예: "fetching users", "sending email")
        include_status_code: HTTP 상태 코드 포함 여부

    Returns:
        정제된 에러 메시지
    """
    error_str = str(error)
    status_code = None

    # HttpError에서 상태 코드 추출
    if hasattr(error, "resp") and hasattr(error.resp, "status"):
        status_code = error.resp.status

    # 민감한 패턴 제거
    sanitized = _remove_sensitive_data(error_str)

    # 상태 코드별 사용자 친화적 메시지 생성
    user_message = _get_user_friendly_message(status_code, context)

    if include_status_code and status_code:
        return f"{user_message} (Error code: {status_code})"

    return user_message


def _remove_sensitive_data(message: str) -> str:
    """민감한 정보를 마스킹합니다."""
    patterns = [
        # 이메일 주소
        (r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "[email]"),
        # 파일 경로
        (r"/[a-zA-Z0-9/_.-]+\.(json|pem|key|crt)", "[file_path]"),
        # API 키/토큰 패턴
        (
            r'(api[_-]?key|token|secret|password|auth)[=:]\s*["\']?[a-zA-Z0-9_-]+["\']?',
            "[credential]",
        ),
        # Bearer 토큰
        (r"Bearer\s+[a-zA-Z0-9._-]+", "Bearer [token]"),
        # Google Cloud 프로젝트 ID
        (r"projects/[a-zA-Z0-9_-]+", "projects/[project_id]"),
        # IP 주소
        (r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b", "[ip_address]"),
    ]

    result = message
    for pattern, replacement in patterns:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)

    return result


def _get_user_friendly_message(status_code: Optional[int], context: str) -> str:
    """HTTP 상태 코드에 따른 사용자 친화적 메시지를 반환합니다."""
    messages = {
        400: f"요청 형식이 올바르지 않습니다. 입력값을 확인해주세요.",
        401: f"인증에 실패했습니다. 로그인 상태를 확인해주세요.",
        403: f"해당 작업에 대한 권한이 없습니다.",
        404: f"요청한 리소스를 찾을 수 없습니다.",
        429: f"요청이 너무 많습니다. 잠시 후 다시 시도해주세요.",
        500: f"서버 내부 오류가 발생했습니다. 잠시 후 다시 시도해주세요.",
        502: f"서버 연결에 실패했습니다. 잠시 후 다시 시도해주세요.",
        503: f"서비스가 일시적으로 사용 불가능합니다. 잠시 후 다시 시도해주세요.",
        504: f"서버 응답 시간이 초과되었습니다. 잠시 후 다시 시도해주세요.",
    }

    if status_code in messages:
        return messages[status_code]

    if status_code and status_code >= 500:
        return "서버 오류가 발생했습니다. 잠시 후 다시 시도해주세요."

    if status_code and status_code >= 400:
        return "요청을 처리할 수 없습니다. 입력값을 확인해주세요."

    return f"{context} 중 오류가 발생했습니다."


def log_and_sanitize(
    error: Exception, context: str, logger_instance: logging.Logger = None
) -> str:
    """
    에러를 로깅하고 정제된 메시지를 반환합니다.

    전체 에러 정보는 로그에 기록하고,
    사용자에게는 정제된 메시지만 반환합니다.

    Args:
        error: 원본 예외 객체
        context: 에러 컨텍스트
        logger_instance: 사용할 로거 (없으면 모듈 기본 로거 사용)

    Returns:
        정제된 사용자 친화적 에러 메시지
    """
    log = logger_instance or logger

    # 전체 에러 정보는 로그에 기록
    log.error(f"Error during {context}: {error}", exc_info=True)

    # 정제된 메시지 반환
    return sanitize_error_message(error, context)
