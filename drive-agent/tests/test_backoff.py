"""
Tests for backoff/retry logic
Run with: uv run pytest tests/test_backoff.py -v
"""

from unittest.mock import MagicMock, patch
import pytest
from httplib2 import Response
from googleapiclient.errors import HttpError

from app.backoff import is_retryable_http_error, retry_on_api_error


# ----------------------------------------------------------------------
# Test fixtures
# ----------------------------------------------------------------------


def create_http_error(status_code: int, reason: str = "Error") -> HttpError:
    """Helper to create a mock HttpError with specified status code."""
    resp = Response({"status": status_code})
    return HttpError(resp=resp, content=b"Error content")


# ----------------------------------------------------------------------
# Tests for is_retryable_http_error
# ----------------------------------------------------------------------


class TestIsRetryableHttpError:
    """Tests for the is_retryable_http_error function."""

    def test_429_is_retryable(self):
        """429 (Too Many Requests) should be retryable."""
        error = create_http_error(429)
        assert is_retryable_http_error(error) is True

    def test_500_is_retryable(self):
        """500 (Internal Server Error) should be retryable."""
        error = create_http_error(500)
        assert is_retryable_http_error(error) is True

    def test_502_is_retryable(self):
        """502 (Bad Gateway) should be retryable."""
        error = create_http_error(502)
        assert is_retryable_http_error(error) is True

    def test_503_is_retryable(self):
        """503 (Service Unavailable) should be retryable."""
        error = create_http_error(503)
        assert is_retryable_http_error(error) is True

    def test_504_is_retryable(self):
        """504 (Gateway Timeout) should be retryable."""
        error = create_http_error(504)
        assert is_retryable_http_error(error) is True

    def test_400_is_not_retryable(self):
        """400 (Bad Request) should NOT be retryable."""
        error = create_http_error(400)
        assert is_retryable_http_error(error) is False

    def test_401_is_not_retryable(self):
        """401 (Unauthorized) should NOT be retryable."""
        error = create_http_error(401)
        assert is_retryable_http_error(error) is False

    def test_403_is_not_retryable(self):
        """403 (Forbidden) should NOT be retryable."""
        error = create_http_error(403)
        assert is_retryable_http_error(error) is False

    def test_404_is_not_retryable(self):
        """404 (Not Found) should NOT be retryable."""
        error = create_http_error(404)
        assert is_retryable_http_error(error) is False

    def test_non_http_error_is_not_retryable(self):
        """Non-HttpError exceptions should NOT be retryable."""
        assert is_retryable_http_error(ValueError("test")) is False
        assert is_retryable_http_error(RuntimeError("test")) is False
        assert is_retryable_http_error(Exception("test")) is False


# ----------------------------------------------------------------------
# Tests for retry_on_api_error decorator
# ----------------------------------------------------------------------


class TestRetryOnApiErrorDecorator:
    """Tests for the retry_on_api_error decorator."""

    def test_successful_call_no_retry(self):
        """Successful calls should not trigger retry."""
        mock_func = MagicMock(return_value="success")
        decorated = retry_on_api_error(mock_func)

        result = decorated()

        assert result == "success"
        assert mock_func.call_count == 1

    def test_retry_on_429_error(self):
        """Should retry on 429 error and eventually succeed."""
        mock_func = MagicMock(
            side_effect=[
                create_http_error(429),
                create_http_error(429),
                "success",
            ]
        )
        decorated = retry_on_api_error(mock_func)

        result = decorated()

        assert result == "success"
        assert mock_func.call_count == 3

    def test_retry_on_500_error(self):
        """Should retry on 500 error and eventually succeed."""
        mock_func = MagicMock(
            side_effect=[
                create_http_error(500),
                "success",
            ]
        )
        decorated = retry_on_api_error(mock_func)

        result = decorated()

        assert result == "success"
        assert mock_func.call_count == 2

    def test_no_retry_on_400_error(self):
        """Should NOT retry on 400 error (client error)."""
        error = create_http_error(400)
        mock_func = MagicMock(side_effect=error)
        decorated = retry_on_api_error(mock_func)

        with pytest.raises(HttpError) as exc_info:
            decorated()

        assert exc_info.value.resp.status == 400
        assert mock_func.call_count == 1

    def test_no_retry_on_403_error(self):
        """Should NOT retry on 403 error (forbidden)."""
        error = create_http_error(403)
        mock_func = MagicMock(side_effect=error)
        decorated = retry_on_api_error(mock_func)

        with pytest.raises(HttpError) as exc_info:
            decorated()

        assert exc_info.value.resp.status == 403
        assert mock_func.call_count == 1

    def test_raises_after_max_retries(self):
        """Should raise after exhausting all retries."""
        error = create_http_error(429)
        mock_func = MagicMock(side_effect=error)
        decorated = retry_on_api_error(mock_func)

        with pytest.raises(HttpError) as exc_info:
            decorated()

        assert exc_info.value.resp.status == 429
        # Should have tried 5 times (max retries)
        assert mock_func.call_count == 5

    def test_preserves_function_arguments(self):
        """Decorated function should receive correct arguments."""
        mock_func = MagicMock(return_value="success")
        decorated = retry_on_api_error(mock_func)

        result = decorated("arg1", "arg2", kwarg1="value1")

        assert result == "success"
        mock_func.assert_called_once_with("arg1", "arg2", kwarg1="value1")

    def test_preserves_function_metadata(self):
        """Decorated function should preserve original function's metadata."""

        def original_function():
            """Original docstring."""
            pass

        decorated = retry_on_api_error(original_function)

        assert decorated.__name__ == "original_function"
        assert decorated.__doc__ == "Original docstring."


# ----------------------------------------------------------------------
# Run tests directly
# ----------------------------------------------------------------------

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
