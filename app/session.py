from __future__ import annotations

import re
import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

SESSION_COOKIE = "joseph_session"
_SESSION_RE = re.compile(r"^[a-f0-9]{32}$")
_ONE_YEAR = 365 * 24 * 60 * 60


class SessionMiddleware(BaseHTTPMiddleware):
    """Give each browser an anonymous, stable owner id for conversations."""

    async def dispatch(self, request: Request, call_next):
        existing = request.cookies.get(SESSION_COOKIE, "")
        new_session = not bool(_SESSION_RE.fullmatch(existing))
        session_id = secrets.token_hex(16) if new_session else existing
        request.state.session_id = session_id
        response = await call_next(request)
        if new_session:
            response.set_cookie(
                SESSION_COOKIE,
                session_id,
                max_age=_ONE_YEAR,
                httponly=True,
                samesite="lax",
                secure=request.url.scheme == "https",
            )
        return response
