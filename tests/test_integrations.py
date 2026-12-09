from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.db import Database
from app.integrations import IntegrationError, IntegrationRegistry
from app.knowledge import KnowledgeStore
from app.tools import ToolContext, available_tool_names, execute
from tests.stub_provider import StubProvider


def _write_config(path: Path, stub: StubProvider, **overrides: object) -> Path:
    integration = {
        "base_url": stub.root_url,
        "token_env": "JOSEPH_TEST_TOKEN",
        "allowed_methods": ["GET"],
        "allowed_paths": ["/integration"],
    }
    integration.update(overrides)
    path.write_text(json.dumps({"integrations": {"stub": integration}}))
    return path


@pytest.fixture
def registry(tmp_path: Path, stub: StubProvider, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JOSEPH_TEST_TOKEN", "test-token")
    return IntegrationRegistry.from_file(
        _write_config(tmp_path / "integrations.json", stub)
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "integrations.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="none",
        joseph_rate_limit_per_minute=0,
    )


@pytest.fixture
def context(settings: Settings, registry: IntegrationRegistry) -> ToolContext:
    knowledge = KnowledgeStore(
        Database(url="", sqlite_path=settings.joseph_database_path)
    )
    knowledge.initialize()
    return ToolContext(
        knowledge,
        "local",
        settings,
        integrations=registry,
        agent=True,
    )


def test_loads_and_calls_get(registry: IntegrationRegistry) -> None:
    assert registry.names() == ["stub"]
    output = registry.call(
        "stub", "GET", "/integration/echo?q=1", None, 5, 20_000, 20_000
    )
    assert "status: 200" in output
    assert "Bearer [redacted]" in output
    assert "test-token" not in output
    assert '"method": "GET"' in output


def test_posts_json_body(tmp_path: Path, stub: StubProvider, monkeypatch) -> None:
    monkeypatch.setenv("JOSEPH_TEST_TOKEN", "test-token")
    path = _write_config(tmp_path / "integrations.json", stub, allowed_methods=["POST"])
    registry = IntegrationRegistry.from_file(path)
    output = registry.call(
        "stub",
        "POST",
        "/integration/echo",
        {"hello": "world"},
        5,
        20_000,
        20_000,
    )
    assert "status: 200" in output
    assert '"hello": "world"' in output


def test_rejects_unknown_method_and_path(registry: IntegrationRegistry) -> None:
    with pytest.raises(IntegrationError):
        registry.call("stub", "POST", "/integration/echo", None, 5, 20_000, 20_000)
    with pytest.raises(IntegrationError):
        registry.call("stub", "GET", "/admin", None, 5, 20_000, 20_000)
    with pytest.raises(IntegrationError):
        registry.call("stub", "GET", "/integration/../admin", None, 5, 20_000, 20_000)
    with pytest.raises(IntegrationError):
        registry.call("missing", "GET", "/integration/echo", None, 5, 20_000, 20_000)


def test_requires_token(
    tmp_path: Path, stub: StubProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("JOSEPH_TEST_TOKEN", raising=False)
    registry = IntegrationRegistry.from_file(_write_config(tmp_path / "i.json", stub))
    with pytest.raises(IntegrationError):
        registry.call("stub", "GET", "/integration/echo", None, 5, 20_000, 20_000)


def test_invalid_entries_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "invalid.json"
    path.write_text(
        json.dumps(
            {
                "integrations": {
                    "bad_scheme": {
                        "base_url": "ftp://example.com",
                        "allowed_paths": ["/"],
                    },
                    "no_paths": {"base_url": "https://example.com"},
                }
            }
        )
    )
    assert IntegrationRegistry.from_file(path).names() == []


def test_tool_calls_integration(context: ToolContext) -> None:
    names = available_tool_names(context.settings, context)
    assert "call_integration" in names
    output = execute(
        "call_integration",
        '{"name": "stub", "method": "GET", "path": "/integration/echo"}',
        context,
    )
    assert "status: 200" in output
    assert "Bearer [redacted]" in output
    assert "test-token" not in output


def test_tool_requires_agent_mode(context: ToolContext) -> None:
    disabled = ToolContext(
        context.knowledge,
        context.provider,
        context.settings,
        integrations=context.integrations,
        agent=False,
    )
    output = execute(
        "call_integration",
        '{"name": "stub", "method": "GET", "path": "/integration/echo"}',
        disabled,
    )
    assert output.startswith("Error:")
    assert "not enabled" in output
