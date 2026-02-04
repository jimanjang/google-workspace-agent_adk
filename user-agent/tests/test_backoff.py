"""
Tests for backoff/retry logic
Run with: uv run pytest tests/test_backoff.py -v
"""

from unittest.mock import MagicMock
import pytest
from httplib2 import Response
from googleapiclient.errors import HttpError

from app.backoff import is_retryable_http_error, retry_on_api_error


def create_http_error(status_code: int) -> HttpError:
    """Helper to create a mock HttpError with specified status code."""
    resp = Response({"status": status_code})
    return HttpError(resp=resp, content=b"Error content")


class TestIsRetryableHttpError:
    """Tests for the is_retryable_http_error function."""

    def test_429_is_retryable(self):
        """429 (Too Many Requests) should be retryable."""
        assert is_retryable_http_error(create_http_error(429)) is True

    def test_5xx_is_retryable(self):
        """5xx errors should be retryable."""
        for status in [500, 502, 503, 504]:
            assert is_retryable_http_error(create_http_error(status)) is True

    def test_4xx_is_not_retryable(self):
        """4xx errors (except 429) should NOT be retryable."""
        for status in [400, 401, 403, 404]:
            assert is_retryable_http_error(create_http_error(status)) is False

    def test_non_http_error_is_not_retryable(self):
        """Non-HttpError exceptions should NOT be retryable."""
        assert is_retryable_http_error(ValueError("test")) is False


class TestRetryOnApiErrorDecorator:
    """Tests for the retry_on_api_error decorator."""

    def test_successful_call_no_retry(self):
        """Successful calls should not trigger retry."""
        mock_func = MagicMock(return_value="success")
        decorated = retry_on_api_error(mock_func)

        result = decorated()

        assert result == "success"
        assert mock_func.call_count == 1

    def test_retry_on_429_then_success(self):
        """Should retry on 429 and eventually succeed."""
        mock_func = MagicMock(side_effect=[create_http_error(429), "success"])
        decorated = retry_on_api_error(mock_func)

        result = decorated()

        assert result == "success"
        assert mock_func.call_count == 2

    def test_no_retry_on_400(self):
        """Should NOT retry on 400 error."""
        mock_func = MagicMock(side_effect=create_http_error(400))
        decorated = retry_on_api_error(mock_func)

        with pytest.raises(HttpError):
            decorated()

        assert mock_func.call_count == 1

    def test_raises_after_max_retries(self):
        """Should raise after exhausting all retries."""
        mock_func = MagicMock(side_effect=create_http_error(429))
        decorated = retry_on_api_error(mock_func)

        with pytest.raises(HttpError):
            decorated()

        assert mock_func.call_count == 5  # max retries


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
