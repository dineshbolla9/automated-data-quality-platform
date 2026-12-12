"""Sliding-window rate limiting.

The store is in-process: correct for a single API process. Running several
processes or hosts needs a shared store (e.g. Redis) behind the same interface;
this is recorded as a production prerequisite in docs/saas/SECURITY.md.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from starlette.requests import Request
from starlette.responses import JSONResponse


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> float:
        """Record a hit. Returns 0 if allowed, else the seconds until a slot frees up."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(q[0] + window - now, 0.001)
            q.append(now)
            return 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_ip(request: Request, trusted_proxy: bool) -> str:
    if trusted_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def too_many(retry_after: float) -> JSONResponse:
    return JSONResponse(
        {"detail": "Too many requests. Please wait and try again."},
        status_code=429,
        headers={"Retry-After": str(int(retry_after) + 1)},
    )
