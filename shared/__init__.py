"""
Shared utilities for A2A agents.

This module provides common functionality used across all agents:
- Exception handling and error classes
- Redis configuration for session management
"""

from shared.exceptions import (
    A2ABaseException,
    APIQueryError,
    APIAuthenticationError,
    APIResourceNotFoundError,
    APIRateLimitError,
    APIServerError,
    RemoteAgentConnectionError,
    RemoteAgentTimeoutError,
    ValidationError,
    classify_http_error,
)

from shared.redis_config import (
    get_redis_client,
    REDIS_URL,
    REDIS_PASSWORD,
    SESSION_TTL,
    WORKFLOW_TTL,
    reset_redis_client,
)

__all__ = [
    # Exceptions
    "A2ABaseException",
    "APIQueryError",
    "APIAuthenticationError",
    "APIResourceNotFoundError",
    "APIRateLimitError",
    "APIServerError",
    "RemoteAgentConnectionError",
    "RemoteAgentTimeoutError",
    "ValidationError",
    "classify_http_error",
    # Redis
    "get_redis_client",
    "REDIS_URL",
    "REDIS_PASSWORD",
    "SESSION_TTL",
    "WORKFLOW_TTL",
    "reset_redis_client",
]
