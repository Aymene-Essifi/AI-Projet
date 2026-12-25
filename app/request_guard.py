from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp


LOGGER = logging.getLogger("maintidoc.requests")
_AUTH_RATE_LIMITS = {
    "/auth/login": 10,
    "/auth/register": 5,
}


@dataclass
class _RateWindow:
    timestamps: deque[float]


class RequestGuardMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        *,
        max_request_bytes: int,
        rate_limit_requests: int,
        rate_limit_window_seconds: int,
    ) -> None:
        super().__init__(app)
        self._max_request_bytes = max_request_bytes
        self._rate_limit_requests = rate_limit_requests
        self._rate_limit_window_seconds = rate_limit_window_seconds
        self._windows: dict[tuple[str, str], _RateWindow] = {}

    def _is_limited(self, client_id: str, path: str, limit: int) -> bool:
        now = time.monotonic()
        cutoff = now - self._rate_limit_window_seconds
        key = (client_id, path)
        window = self._windows.setdefault(key, _RateWindow(deque()))
        while window.timestamps and window.timestamps[0] <= cutoff:
            window.timestamps.popleft()
        if len(window.timestamps) >= limit:
            return True
        window.timestamps.append(now)
        return False

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        started = time.monotonic()
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            if int(content_length) > self._max_request_bytes:
                LOGGER.warning(
                    "request_rejected",
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        "reason": "request_too_large",
                    },
                )
                return JSONResponse(
                    {"detail": "Request body exceeds the configured limit."},
                    status_code=413,
                )

        client_id = request.client.host if request.client else "unknown"
        path = request.url.path
        path_limit = min(
            self._rate_limit_requests,
            _AUTH_RATE_LIMITS.get(path, self._rate_limit_requests),
        )
        if self._is_limited(client_id, path, path_limit):
            LOGGER.warning(
                "request_rejected",
                extra={
                    "method": request.method,
                    "path": path,
                    "reason": "rate_limited",
                },
            )
            return JSONResponse(
                {"detail": "Too many requests. Retry later."},
                status_code=429,
                headers={"Retry-After": str(self._rate_limit_window_seconds)},
            )

        response = await call_next(request)
        LOGGER.info(
            "request_completed",
            extra={
                "method": request.method,
                "path": path,
                "status_code": response.status_code,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            },
        )
        return response
