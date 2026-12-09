from __future__ import annotations

import hashlib
import hmac
from urllib.parse import quote

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

ACCESS_COOKIE = "joseph_access"
_PUBLIC_PREFIXES = ("/static/", "/icons/")
_PUBLIC_PATHS = {
    "/health",
    "/login",
    "/download",
    "/api/login",
    "/manifest.webmanifest",
    "/sw.js",
    "/favicon.ico",
    "/favicon.svg",
}


def access_cookie_value(password: str) -> str:
    return hmac.new(
        password.encode("utf-8"), b"joseph-access", hashlib.sha256
    ).hexdigest()


def access_cookie_matches(cookie: str, password: str) -> bool:
    if not cookie or not password:
        return False
    return hmac.compare_digest(cookie, access_cookie_value(password))


class AccessGateMiddleware(BaseHTTPMiddleware):
    """Optional shared access code for a hosted instance."""

    def __init__(self, app, password: str) -> None:
        super().__init__(app)
        self.password = password

    async def dispatch(self, request: Request, call_next):
        if not self.password or request.method == "OPTIONS":
            return await call_next(request)
        path = request.url.path
        if path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES):
            return await call_next(request)
        if access_cookie_matches(request.cookies.get(ACCESS_COOKIE, ""), self.password):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Access code required."}, status_code=401)
        next_path = quote(request.url.path or "/", safe="/")
        return RedirectResponse(f"/login?next={next_path}", status_code=303)
