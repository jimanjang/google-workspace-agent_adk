"""Common exception classes for A2A project.

This module provides domain-specific exceptions that enable:
1. Distinction between API errors and empty results
2. Proper error propagation from remote agents
3. User-friendly error messages
"""

from typing import Optional


class A2ABaseException(Exception):
    """Base exception for A2A project."""

    def __init__(self, message: str, code: str = "UNKNOWN_ERROR"):
        self.message = message
        self.code = code
        super().__init__(self.message)

    def to_dict(self) -> dict:
        """Convert exception to dict for JSON serialization."""
        return {
            "status": "error",
            "code": self.code,
            "message": self.message,
        }


class APIQueryError(A2ABaseException):
    """400 Bad Request - Invalid query syntax."""

    def __init__(self, message: str, query: Optional[str] = None):
        super().__init__(message, code="INVALID_QUERY")
        self.query = query

    def to_dict(self) -> dict:
        result = super().to_dict()
        if self.query:
            result["query"] = self.query
        return result


class APIAuthenticationError(A2ABaseException):
    """401/403 - Authentication or authorization failure."""

    def __init__(self, message: str = "인증 오류가 발생했습니다."):
        super().__init__(message, code="AUTH_ERROR")


class APIResourceNotFoundError(A2ABaseException):
    """404 - Resource not found."""

    def __init__(self, message: str = "요청한 리소스를 찾을 수 없습니다."):
        super().__init__(message, code="NOT_FOUND")


class APIRateLimitError(A2ABaseException):
    """429 - Rate limit exceeded."""

    def __init__(
        self, message: str = "API 요청 한도를 초과했습니다. 잠시 후 다시 시도해주세요."
    ):
        super().__init__(message, code="RATE_LIMIT")


class APIServerError(A2ABaseException):
    """5xx - Server error."""

    def __init__(self, message: str = "서버 오류가 발생했습니다."):
        super().__init__(message, code="SERVER_ERROR")


class RemoteAgentConnectionError(A2ABaseException):
    """Remote agent is unreachable or not responding."""

    def __init__(self, agent_name: str, original_error: Optional[str] = None):
        message = f"'{agent_name}' 에이전트에 연결할 수 없습니다. 에이전트가 실행 중인지 확인해주세요."
        super().__init__(message, code="AGENT_UNREACHABLE")
        self.agent_name = agent_name
        self.original_error = original_error

    def to_dict(self) -> dict:
        result = super().to_dict()
        result["agent_name"] = self.agent_name
        if self.original_error:
            result["original_error"] = self.original_error
        return result


class RemoteAgentTimeoutError(A2ABaseException):
    """Remote agent call timed out."""

    def __init__(self, agent_name: str, timeout_seconds: float = 30):
        message = f"'{agent_name}' 에이전트 응답 대기 시간이 초과되었습니다."
        super().__init__(message, code="AGENT_TIMEOUT")
        self.agent_name = agent_name
        self.timeout_seconds = timeout_seconds


class ValidationError(A2ABaseException):
    """Input validation failed."""

    def __init__(self, message: str, field: Optional[str] = None):
        super().__init__(message, code="VALIDATION_ERROR")
        self.field = field


def classify_http_error(http_error) -> A2ABaseException:
    """
    Classify HttpError into appropriate A2ABaseException.

    Args:
        http_error: googleapiclient.errors.HttpError instance

    Returns:
        Appropriate A2ABaseException subclass
    """
    status = http_error.resp.status
    reason = getattr(http_error, "reason", str(http_error))

    if status == 400:
        return APIQueryError(f"쿼리 문법 오류: {reason}")
    elif status in (401, 403):
        return APIAuthenticationError(f"인증 오류: {reason}")
    elif status == 404:
        return APIResourceNotFoundError(f"리소스를 찾을 수 없음: {reason}")
    elif status == 429:
        return APIRateLimitError()
    elif 500 <= status < 600:
        return APIServerError(f"서버 오류 ({status}): {reason}")
    else:
        return A2ABaseException(f"API 오류 ({status}): {reason}")
