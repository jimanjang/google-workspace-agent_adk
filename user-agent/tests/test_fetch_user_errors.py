"""Tests for fetch_user.py error handling.

These tests verify that the fetch_users function properly handles
different HTTP error scenarios and returns appropriate error dicts.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from googleapiclient.errors import HttpError

# Import the function under test
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.fetch_user import fetch_users


class TestFetchUsersErrorHandling:
    """Test suite for fetch_users error handling."""

    @pytest.fixture
    def mock_admin_client(self):
        """Create a mock admin client."""
        with patch("app.fetch_user.build_admin_client") as mock_build:
            mock_service = MagicMock()
            mock_build.return_value = mock_service
            yield mock_service

    def _create_http_error(
        self, status_code: int, reason: str = "Test error"
    ) -> HttpError:
        """Helper to create HttpError with specific status code."""
        resp = Mock()
        resp.status = status_code
        return HttpError(resp, bytes(reason, "utf-8"), uri="https://test.com")

    def test_returns_error_dict_on_400_invalid_query(self, mock_admin_client):
        """400 error should return error dict with INVALID_QUERY code."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(400, "Invalid query syntax")
        )

        # Act
        result = fetch_users(
            admin_email="admin@test.com", domain="test.com", query="invalid:query"
        )

        # Assert
        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert result["code"] == "INVALID_QUERY"
        assert "쿼리 문법 오류" in result["message"]
        assert result["query"] == "invalid:query"

    def test_returns_error_dict_on_401_auth_error(self, mock_admin_client):
        """401 error should return error dict with AUTH_ERROR code."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(401, "Unauthorized")
        )

        # Act
        result = fetch_users(admin_email="admin@test.com", domain="test.com")

        # Assert
        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert result["code"] == "AUTH_ERROR"
        assert "인증 오류" in result["message"]

    def test_returns_error_dict_on_403_forbidden(self, mock_admin_client):
        """403 error should return error dict with AUTH_ERROR code."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(403, "Forbidden")
        )

        # Act
        result = fetch_users(admin_email="admin@test.com", domain="test.com")

        # Assert
        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert result["code"] == "AUTH_ERROR"

    def test_raises_on_429_rate_limit(self, mock_admin_client):
        """429 error should be re-raised for backoff decorator."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(429, "Rate limit exceeded")
        )

        # Act & Assert
        with pytest.raises(HttpError) as exc_info:
            fetch_users(admin_email="admin@test.com", domain="test.com")

        assert exc_info.value.resp.status == 429

    def test_raises_on_5xx_server_error(self, mock_admin_client):
        """5xx errors should be re-raised for retry logic."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(500, "Internal server error")
        )

        # Act & Assert
        with pytest.raises(HttpError) as exc_info:
            fetch_users(admin_email="admin@test.com", domain="test.com")

        assert exc_info.value.resp.status == 500

    def test_returns_users_list_on_success(self, mock_admin_client):
        """Successful call should return list of users."""
        # Arrange
        mock_users = [
            {"primaryEmail": "user1@test.com", "name": {"fullName": "User 1"}},
            {"primaryEmail": "user2@test.com", "name": {"fullName": "User 2"}},
        ]
        mock_admin_client.users().list.return_value.execute.return_value = {
            "users": mock_users
        }

        # Act
        result = fetch_users(admin_email="admin@test.com", domain="test.com")

        # Assert
        assert isinstance(result, list)
        assert len(result) == 2
        assert result[0]["primaryEmail"] == "user1@test.com"

    def test_returns_empty_list_when_no_users_found(self, mock_admin_client):
        """When no users match, should return empty list (not error)."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.return_value = {"users": []}

        # Act
        result = fetch_users(
            admin_email="admin@test.com",
            domain="test.com",
            query="email:nonexistent@test.com",
        )

        # Assert
        assert isinstance(result, list)
        assert len(result) == 0

    def test_returns_error_dict_on_unknown_error(self, mock_admin_client):
        """Unknown HTTP error should return error dict with API_ERROR code."""
        # Arrange
        mock_admin_client.users().list.return_value.execute.side_effect = (
            self._create_http_error(418, "I'm a teapot")
        )

        # Act
        result = fetch_users(admin_email="admin@test.com", domain="test.com")

        # Assert
        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert result["code"] == "API_ERROR"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
