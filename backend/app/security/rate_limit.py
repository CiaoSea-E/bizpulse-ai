"""Thread-safe sliding-window rate limiter for BizPulse-AI endpoints."""

import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request

from backend.app.core.config import TRUSTED_PROXY_HOPS
from backend.app.security.auth import get_current_user

MAX_TRACKED_KEYS = 10_000


class SlidingWindowRateLimiter:
    """Simple in-memory sliding-window limiter keyed by IP or user identifier."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Check whether key may proceed; return (allowed, retry_after_seconds)."""
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            if len(self._hits) >= MAX_TRACKED_KEYS:
                for stale in [k for k, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
                    del self._hits[stale]
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (ts - bucket[0])) + 1)
                return False, retry_after
            bucket.append(ts)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)
chat_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)


def _client_ip(request: Request) -> str:
    """Client IP; X-Forwarded-For is only read as far as our own trusted proxies wrote it."""
    if TRUSTED_PROXY_HOPS > 0:
        hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        if len(hops) >= TRUSTED_PROXY_HOPS:
            return hops[-TRUSTED_PROXY_HOPS]
    return request.client.host if request.client else "unknown"


def _enforce_login_key(key: str) -> None:
    allowed, retry_after = login_limiter.allow(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Quá nhiều lần đăng nhập liên tiếp. Vui lòng thử lại sau.",
            headers={"Retry-After": str(retry_after)},
        )


def enforce_login_rate_limit(request: Request) -> None:
    _enforce_login_key(f"login:{_client_ip(request)}")


def enforce_account_login_rate_limit(email: str) -> None:
    """Limit attempts per account so rotating IP addresses does not help guess one password."""
    _enforce_login_key(f"login-email:{email.strip().lower()[:254]}")


def enforce_chat_rate_limit(
    request: Request,
    user: dict[str, str] = Depends(get_current_user),
) -> None:
    key = f"chat:{user.get('email') or _client_ip(request)}"
    allowed, retry_after = chat_limiter.allow(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Bạn đã vượt quá giới hạn tần suất câu hỏi (20 lượt/phút). Vui lòng đợi ít giây.",
            headers={"Retry-After": str(retry_after)},
        )
