from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_SAFE_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}


class IntegrationError(ValueError):
    """Raised when an integration call is not allowed or fails."""


@dataclass(frozen=True)
class Integration:
    name: str
    base_url: str
    allowed_methods: tuple[str, ...]
    allowed_paths: tuple[str, ...]
    description: str
    token_env: str = ""
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "


class IntegrationRegistry:
    """An allowlist of operator-approved HTTP integrations."""

    def __init__(self, integrations: dict[str, Integration]) -> None:
        self._integrations = integrations

    @classmethod
    def from_file(cls, path: str | Path) -> IntegrationRegistry:
        if not path:
            return cls({})
        source = Path(path).expanduser()
        if not source.exists():
            return cls({})
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Could not read integrations file %s: %s", source, exc)
            return cls({})
        items = data.get("integrations", data) if isinstance(data, dict) else {}
        if not isinstance(items, dict):
            logger.warning("Integrations file must contain an object.")
            return cls({})

        parsed: dict[str, Integration] = {}
        for name, raw in items.items():
            integration = _parse_integration(str(name), raw)
            if integration is not None:
                parsed[integration.name] = integration
        logger.info("Loaded %d approved integrations.", len(parsed))
        return cls(parsed)

    def names(self) -> list[str]:
        return sorted(self._integrations)

    def describe(self) -> str:
        lines = []
        for name in self.names():
            item = self._integrations[name]
            methods = ", ".join(item.allowed_methods)
            paths = ", ".join(item.allowed_paths)
            suffix = f" — {item.description}" if item.description else ""
            lines.append(f"- {name}: {methods} {paths}{suffix}")
        return "\n".join(lines)

    def call(
        self,
        name: str,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        timeout: float,
        max_response_bytes: int,
        max_body_bytes: int,
    ) -> str:
        integration = self._integrations.get(name)
        if integration is None:
            raise IntegrationError(f"Unknown integration {name!r}.")

        verb = method.strip().upper()
        if verb not in integration.allowed_methods:
            raise IntegrationError(f"{verb} is not allowed for integration {name!r}.")
        target = _validate_path(path)
        if not _path_allowed(target.split("?", 1)[0], integration.allowed_paths):
            raise IntegrationError(
                f"Path {target!r} is not allowed for integration {name!r}."
            )

        payload = None
        if body is not None:
            if not isinstance(body, dict):
                raise IntegrationError("The integration body must be a JSON object.")
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            if len(encoded) > max_body_bytes:
                raise IntegrationError("The integration body is too large.")
            if verb not in {"GET", "HEAD"}:
                payload = body

        headers = {
            "Accept": "application/json",
            "User-Agent": "JOSEPH-AI/0.12",
        }
        token = ""
        if integration.token_env:
            token = os.environ.get(integration.token_env, "")
            if not token:
                raise IntegrationError(
                    f"Integration {name!r} needs {integration.token_env} to be set."
                )
            headers[integration.auth_header] = f"{integration.auth_prefix}{token}"

        url = f"{integration.base_url.rstrip('/')}{target}"
        try:
            with (
                httpx.Client(
                    timeout=timeout,
                    follow_redirects=False,
                    trust_env=False,
                ) as client,
                client.stream(
                    verb,
                    url,
                    headers=headers,
                    json=payload,
                ) as response,
            ):
                chunks: list[bytes] = []
                total = 0
                truncated = False
                for chunk in response.iter_bytes():
                    remaining = max_response_bytes - total
                    if remaining <= 0:
                        truncated = True
                        break
                    if len(chunk) > remaining:
                        chunks.append(chunk[:remaining])
                        total += remaining
                        truncated = True
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                text = b"".join(chunks).decode("utf-8", "replace")
                if token:
                    text = text.replace(token, "[redacted]")
                status = response.status_code
                content_type = response.headers.get("content-type", "")
        except httpx.HTTPError as exc:
            raise IntegrationError(f"The integration request failed: {exc}") from exc

        output = (
            f"integration: {name}\n"
            f"status: {status}\n"
            f"content_type: {content_type or '(none)'}\n"
            "body:\n"
            f"{text or '(empty)'}"
        )
        if truncated:
            output += "\n[response truncated]"
        return output


def _parse_integration(name: str, raw: object) -> Integration | None:
    if not isinstance(raw, dict):
        logger.warning("Skipping integration %s: expected an object.", name)
        return None
    base_url = raw.get("base_url")
    if not isinstance(base_url, str):
        logger.warning("Skipping integration %s: missing base_url.", name)
        return None
    try:
        parsed_url = httpx.URL(base_url)
    except (TypeError, ValueError):
        logger.warning("Skipping integration %s: invalid base_url.", name)
        return None
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.host:
        logger.warning("Skipping integration %s: base_url must be HTTP(S).", name)
        return None
    if parsed_url.username or parsed_url.password:
        logger.warning(
            "Skipping integration %s: base_url must not embed credentials.", name
        )
        return None
    if parsed_url.query or parsed_url.fragment:
        logger.warning(
            "Skipping integration %s: base_url has a query or fragment.", name
        )
        return None

    methods = _string_tuple(raw.get("allowed_methods", ["GET"]))
    methods = tuple(
        method.upper() for method in methods if method.upper() in _SAFE_METHODS
    )
    if not methods:
        logger.warning("Skipping integration %s: no safe methods.", name)
        return None

    paths = _string_tuple(raw.get("allowed_paths", []))
    if not paths or any(not _valid_prefix(path) for path in paths):
        logger.warning("Skipping integration %s: invalid allowed_paths.", name)
        return None

    token_env = raw.get("token_env", "")
    auth_header = raw.get("auth_header", "Authorization")
    auth_prefix = raw.get("auth_prefix", "Bearer ")
    description = raw.get("description", "")
    if not all(
        isinstance(value, str)
        for value in (token_env, auth_header, auth_prefix, description)
    ):
        logger.warning("Skipping integration %s: invalid string fields.", name)
        return None

    return Integration(
        name=name,
        base_url=base_url.rstrip("/"),
        allowed_methods=methods,
        allowed_paths=paths,
        description=description,
        token_env=token_env,
        auth_header=auth_header,
        auth_prefix=auth_prefix,
    )


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(
        item.strip() for item in value if isinstance(item, str) and item.strip()
    )


def _valid_prefix(path: str) -> bool:
    return path.startswith("/") and ".." not in path and "//" not in path


def _validate_path(path: str) -> str:
    target = path.strip()
    if not target.startswith("/"):
        raise IntegrationError("Use a path that starts with '/'.")
    lowered = target.lower()
    if any(token in lowered for token in ("..", "%2e%2e", "\\", "#", "//")):
        raise IntegrationError("The integration path contains a forbidden sequence.")
    return target


def _path_allowed(path: str, allowed: tuple[str, ...]) -> bool:
    for prefix in allowed:
        clean = prefix.rstrip("/") or "/"
        if clean == "/" or path == clean or path.startswith(clean + "/"):
            return True
    return False
