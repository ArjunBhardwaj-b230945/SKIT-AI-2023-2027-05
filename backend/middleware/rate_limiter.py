from collections import defaultdict, deque
from datetime import datetime, timezone
import os
from threading import Lock
import time

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


class SlidingWindowRateLimiter:
    """
    Thread-safe sliding-window rate limiter keyed by client identifier and route prefix.
    Protects authentication and AI endpoints against burst abuse while exposing
    standard X-RateLimit-* and Retry-After headers.
    """

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self._lock = Lock()
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int, int]:
        """
        Evaluate whether `key` is within the sliding-window budget.
        Returns (allowed, remaining, retry_after_seconds).
        """
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                oldest = bucket[0]
                retry_after = max(1, int(self.window_seconds - (now - oldest)) + 1)
                return False, 0, retry_after

            bucket.append(now)
            remaining = max(0, self.max_requests - len(bucket))
            return True, remaining, 0

    def reset(self) -> None:
        """Clear all rate-limiter buckets (used between automated tests)."""
        with self._lock:
            self._buckets.clear()

    def configure(self, max_requests: int, window_seconds: int) -> None:
        """Dynamically adjust rate-limit thresholds."""
        with self._lock:
            self.max_requests = max(1, max_requests)
            self.window_seconds = max(1, window_seconds)
            self._buckets.clear()


PROTECTED_RATE_PREFIXES = ("/auth/login", "/auth/signup", "/chat")

rate_limiter = SlidingWindowRateLimiter(
    max_requests=int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "120")),
    window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Middleware enforcing sliding-window rate limits on authentication and AI endpoints.
    Controlled via RATE_LIMIT_ENABLED env flag (defaults to 'true').
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        enabled = os.getenv("RATE_LIMIT_ENABLED", "true").strip().lower() not in {"0", "false", "no"}
        path = request.url.path

        if not enabled or not any(path.startswith(prefix) for prefix in PROTECTED_RATE_PREFIXES):
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        bucket_key = f"{client_host}:{path}"
        allowed, remaining, retry_after = rate_limiter.check(bucket_key)

        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "success": False,
                    "code": status.HTTP_429_TOO_MANY_REQUESTS,
                    "error": "RateLimitExceeded",
                    "detail": f"Rate limit exceeded for {path}. Try again in {retry_after}s.",
                    "request_id": getattr(request.state, "request_id", None),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(rate_limiter.max_requests),
                    "X-RateLimit-Remaining": "0",
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(rate_limiter.max_requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
