import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.config import CORS_ORIGINS  # noqa: E402
from backend.app.security.rate_limit import (  # noqa: E402
    SlidingWindowRateLimiter,
    chat_limiter,
    enforce_login_rate_limit,
    login_limiter,
)


class _DummyClient:
    host = "127.0.0.1"


class _DummyRequest:
    def __init__(self, host: str = "127.0.0.1") -> None:
        self.headers: dict[str, str] = {}
        self.client = _DummyClient()
        self.client.host = host


def test_sliding_window_rate_limiter_allows_then_blocks_and_recovers():
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=10)
    assert limiter.allow("u1", now=0.0) == (True, 0)
    assert limiter.allow("u1", now=1.0) == (True, 0)
    assert limiter.allow("u1", now=2.0) == (True, 0)

    allowed, retry_after = limiter.allow("u1", now=3.0)
    assert allowed is False
    assert retry_after >= 1

    # Different key is independent
    assert limiter.allow("u2", now=3.0) == (True, 0)

    # After window expires, u1 can proceed again
    assert limiter.allow("u1", now=11.0) == (True, 0)


def test_enforce_login_rate_limit_raises_429():
    login_limiter.reset()
    req = _DummyRequest("10.0.0.99")
    for _ in range(10):
        enforce_login_rate_limit(req)
    with pytest.raises(HTTPException) as exc_info:
        enforce_login_rate_limit(req)
    assert exc_info.value.status_code == 429
    assert "Retry-After" in exc_info.value.headers
    login_limiter.reset()


def test_chat_limiter_default_limits():
    chat_limiter.reset()
    assert chat_limiter.max_requests == 20
    assert chat_limiter.window_seconds == 60
    assert login_limiter.max_requests == 10
    assert login_limiter.window_seconds == 60


def test_cors_origins_disallows_wildcard():
    assert len(CORS_ORIGINS) >= 1
    assert "*" not in CORS_ORIGINS
