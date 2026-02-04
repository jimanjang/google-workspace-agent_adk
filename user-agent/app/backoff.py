"""Retry utilities for Google API calls with exponential backoff."""

import logging
from functools import wraps
from typing import Callable, TypeVar

from googleapiclient.errors import HttpError
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable)


def is_retryable_http_error(exception: BaseException) -> bool:
    """Check if an HttpError contains a retryable status code (429 or 5xx)."""
    if isinstance(exception, HttpError):
        status = exception.resp.status
        # Retry on 429 (Too Many Requests) and 5xx (Server Errors)
        if status == 429 or 500 <= status < 600:
            logger.warning(
                f"Retryable HTTP error detected: {status} - {exception.reason}"
            )
            return True
    return False


def retry_on_api_error(func: F) -> F:
    """
    Decorator that adds retry logic for Google API calls.

    Retries up to 5 times with exponential backoff (1s to 60s)
    on 429 (rate limit) or 5xx (server error) responses.
    """

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=60),
        retry=retry_if_exception(is_retryable_http_error),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    @wraps(func)
    def wrapper(*args, **kwargs):
        return func(*args, **kwargs)

    return wrapper  # type: ignore
