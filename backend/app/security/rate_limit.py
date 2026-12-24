"""Thread-safe sliding-window rate limiter for BizPulse-AI endpoints."""

import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request

from backend.app.security.auth import get_current_user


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
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def enforce_login_rate_limit(request: Request) -> None:
    allowed, retry_after = login_limiter.allow(f"login:{_client_ip(request)}")
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Quá nhiều lần đăng nhập liên tiếp. Vui lòng thử lại sau.",
            headers={"Retry-After": str(retry_after)},
        )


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
