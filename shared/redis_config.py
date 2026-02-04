# shared/redis_config.py
"""
Shared Redis Configuration for GCP Memorystore

Supports both local Docker Redis (no auth) and GCP Memorystore (with AUTH).
All agents should import this module for consistent Redis connection handling.

Environment Variables:
    REDIS_URL: Full Redis URL (default: redis://localhost:6379/0)
    REDIS_PASSWORD: Optional password for AUTH (alternative to URL-embedded password)
    USE_MEMORY_FALLBACK: If "true", use in-memory cache when Redis is unavailable

Usage:
    from shared.redis_config import get_redis_client, REDIS_URL

URL Format with AUTH:
    redis://:password@host:port/db

Example:
    # Local development
    REDIS_URL=redis://localhost:6379/0

    # Production with AUTH
    REDIS_URL=redis://:mypassword@10.0.0.1:6379/0
"""

import os
import logging
from typing import Optional, Any, Union
import redis

logger = logging.getLogger("redis_config")

# =============================================================================
# Redis Configuration
# =============================================================================
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
REDIS_PASSWORD = os.getenv(
    "REDIS_PASSWORD", None
)  # Alternative to URL-embedded password
SESSION_TTL = int(os.getenv("SESSION_TTL", "3600"))  # Default: 1 hour
WORKFLOW_TTL = int(os.getenv("WORKFLOW_TTL", "7200"))  # Default: 2 hours
USE_MEMORY_FALLBACK = os.getenv("USE_MEMORY_FALLBACK", "true").lower() == "true"
REDIS_COOLDOWN_SECONDS = int(
    os.getenv("REDIS_COOLDOWN_SECONDS", "60")
)  # Circuit breaker cooldown

# Redis client singleton
_redis_client: Optional[redis.Redis] = None
_fallback_client: Optional["InMemoryFallbackClient"] = None
_last_connection_failure: Optional[float] = (
    None  # Timestamp of last failure (circuit breaker)
)


# =============================================================================
# In-Memory Fallback Client (for local development without Redis)
# =============================================================================
class InMemoryFallbackClient:
    """
    Redis-like in-memory client for local development when Redis is unavailable.
    Provides basic get/set/delete operations with TTL support (simplified).
    """

    def __init__(self):
        self._store: dict = {}
        self._expiry: dict = {}  # Store expiry times
        logger.warning(
            "⚠️ Using in-memory fallback cache. Data will be lost on restart."
        )

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> Optional[str]:
        import time

        # Check expiry
        if key in self._expiry and time.time() > self._expiry[key]:
            del self._store[key]
            del self._expiry[key]
            return None
        return self._store.get(key)

    def set(self, key: str, value: str, ex: int = None) -> bool:
        import time

        self._store[key] = value
        if ex:
            self._expiry[key] = time.time() + ex
        return True

    def setex(self, key: str, ttl: int, value: str) -> bool:
        return self.set(key, value, ex=ttl)

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self._store:
                del self._store[key]
                self._expiry.pop(key, None)
                count += 1
        return count

    def keys(self, pattern: str = "*") -> list:
        import fnmatch

        return [k for k in self._store.keys() if fnmatch.fnmatch(k, pattern)]

    def scan_iter(self, match: str = "*", count: int = 100):
        return iter(self.keys(match))

    def scan(self, cursor: int, match: str = "*", count: int = 100):
        keys = self.keys(match)
        return (0, keys)  # Return 0 as cursor to indicate completion

    def expire(self, key: str, ttl: int) -> bool:
        import time

        if key in self._store:
            self._expiry[key] = time.time() + ttl
            return True
        return False

    def lpush(self, key: str, *values) -> int:
        if key not in self._store:
            self._store[key] = []
        for v in values:
            self._store[key].insert(0, v)
        return len(self._store[key])

    def lrange(self, key: str, start: int, end: int) -> list:
        if key not in self._store:
            return []
        return self._store[key][start : end + 1]


def get_redis_client() -> Optional[redis.Redis]:
    """
    Get or create Redis client singleton with automatic reconnection.

    Supports both:
    - URL-embedded password: redis://:password@host:port/db
    - Separate REDIS_PASSWORD env var (useful for Secret Manager)

    Features:
    - Connection health check (ping)
    - Automatic reconnection on connection loss
    - Exponential backoff retry (max 3 attempts)

    Returns:
        Redis client if connected, None otherwise
    """
    global _redis_client, _last_connection_failure
    import time

    # === Circuit Breaker: Check cooldown period ===
    if _last_connection_failure is not None:
        elapsed = time.time() - _last_connection_failure
        if elapsed < REDIS_COOLDOWN_SECONDS:
            # Still in cooldown period - return fallback immediately without retrying
            return _get_fallback_client()
        else:
            # Cooldown expired - allow retry
            logger.info(
                f"🔄 Redis cooldown expired ({int(elapsed)}s elapsed), retrying connection..."
            )
            _last_connection_failure = None

    # Check existing connection health
    if _redis_client is not None:
        try:
            _redis_client.ping()
            return _redis_client
        except (redis.ConnectionError, redis.TimeoutError) as e:
            logger.warning(f"⚠️ Redis connection lost, attempting reconnect: {e}")
            _redis_client = None

    # Build connection kwargs
    connection_kwargs = {
        "decode_responses": True,
        "socket_timeout": 5,
        "socket_connect_timeout": 5,
    }

    # If REDIS_PASSWORD is set separately, add it to connection
    if REDIS_PASSWORD:
        connection_kwargs["password"] = REDIS_PASSWORD
        logger.info(f"🔐 Using REDIS_PASSWORD environment variable for authentication")

    # Retry logic with exponential backoff
    max_retries = 3
    for attempt in range(max_retries):
        try:
            _redis_client = redis.from_url(REDIS_URL, **connection_kwargs)
            _redis_client.ping()

            # Log connection success (mask password in URL if present)
            safe_url = _mask_password_in_url(REDIS_URL)
            logger.info(f"✅ Redis connected: {safe_url}")
            return _redis_client

        except redis.AuthenticationError as e:
            logger.error(f"❌ Redis authentication failed: {e}")
            logger.error("   Check REDIS_PASSWORD or URL password is correct")
            _last_connection_failure = time.time()  # Trigger circuit breaker
            return _get_fallback_client()  # Don't retry auth errors
        except redis.ConnectionError as e:
            if attempt < max_retries - 1:
                wait_time = 2**attempt  # 1, 2, 4 seconds
                logger.warning(
                    f"⚠️ Redis connection attempt {attempt + 1}/{max_retries} failed, "
                    f"retrying in {wait_time}s: {e}"
                )
                time.sleep(wait_time)
            else:
                logger.error(
                    f"❌ Redis connection failed after {max_retries} attempts: {e}"
                )
                logger.error(f"   URL: {_mask_password_in_url(REDIS_URL)}")
                logger.info(
                    f"⏸️ Circuit breaker activated: no retries for {REDIS_COOLDOWN_SECONDS}s"
                )
                _last_connection_failure = time.time()  # Trigger circuit breaker
                return _get_fallback_client()
        except Exception as e:
            logger.error(f"❌ Redis error: {e}")
            _last_connection_failure = time.time()  # Trigger circuit breaker
            return _get_fallback_client()

    _last_connection_failure = time.time()  # Safety: trigger circuit breaker
    return _get_fallback_client()


def _get_fallback_client():
    """Return in-memory fallback client if enabled, otherwise None."""
    global _fallback_client
    if USE_MEMORY_FALLBACK:
        if _fallback_client is None:
            _fallback_client = InMemoryFallbackClient()
        return _fallback_client
    return None


def _mask_password_in_url(url: str) -> str:
    """Mask password in Redis URL for safe logging."""
    if ":@" in url or "://:@" in url:
        # URL contains password
        import re

        return re.sub(r"://:[^@]+@", "://***@", url)
    return url


def reset_redis_client():
    """Reset the Redis client singleton (useful for testing)."""
    global _redis_client
    if _redis_client:
        try:
            _redis_client.close()
        except Exception:
            pass
    _redis_client = None
