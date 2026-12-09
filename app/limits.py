from __future__ import annotations

import asyncio
import threading
import time
import uuid

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RateLimiter:
    """In-memory fixed-window limiter, keyed by client address."""

    def __init__(
        self, limit: int, window_seconds: float = 60.0, max_clients: int = 10_000
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, int]] = {}

    def allow(self, key: str) -> tuple[bool, float]:
        if self.limit <= 0:
            return True, 0.0
        now = time.monotonic()
        with self._lock:
            window_start, count = self._entries.get(key, (now, 0))
            if now - window_start >= self.window_seconds:
                window_start, count = now, 0
            count += 1
            self._entries[key] = (window_start, count)
            if len(self._entries) > self.max_clients:
                self._evict(now)
            if count > self.limit:
                return False, max(0.0, self.window_seconds - (now - window_start))
            return True, 0.0

    def _evict(self, now: float) -> None:
        expired = [
            key
            for key, (start, _) in self._entries.items()
            if now - start >= self.window_seconds
        ]
        for key in expired:
            del self._entries[key]
        if len(self._entries) <= self.max_clients:
            return
        overflow = len(self._entries) - self.max_clients
        oldest = sorted(self._entries.items(), key=lambda item: item[1][0])[:overflow]
        for key, _ in oldest:
            del self._entries[key]


class RequestSizeLimitMiddleware:
    """Rejects oversized bodies, including chunked uploads without a length header."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    await _reject(
                        scope, receive, send, 413, "Request body is too large."
                    )
                    return
            except ValueError:
                await _reject(
                    scope, receive, send, 400, "Invalid Content-Length header."
                )
                return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not response_started:
                await _reject(scope, receive, send, 413, "Request body is too large.")


class RateLimitMiddleware:
    def __init__(
        self, app: ASGIApp, limiter: RateLimiter, protected_prefix: str = "/api/"
    ) -> None:
        self.app = app
        self.limiter = limiter
        self.protected_prefix = protected_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") == "OPTIONS"
            or not scope.get("path", "").startswith(self.protected_prefix)
        ):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        key = client[0] if client else "unknown"
        allowed, retry_after = self.limiter.allow(key)
        if not allowed:
            await _reject(
                scope,
                receive,
                send,
                429,
                "Too many requests. Try again shortly.",
                headers={"Retry-After": str(max(1, int(retry_after)))},
            )
            return
        await self.app(scope, receive, send)


class ConcurrencyLimitMiddleware:
    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app = app
        self.limit = limit
        self._semaphore = asyncio.Semaphore(limit)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=0.05)
        except TimeoutError:
            await _reject(
                scope, receive, send, 503, "The server is busy. Try again shortly."
            )
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self._semaphore.release()


class RequestIDMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_id)


class _BodyTooLarge(Exception):
    pass


async def _reject(
    scope: Scope,
    receive: Receive,
    send: Send,
    status: int,
    detail: str,
    headers: dict[str, str] | None = None,
) -> None:
    response = JSONResponse({"detail": detail}, status_code=status, headers=headers)
    await response(scope, receive, send)
