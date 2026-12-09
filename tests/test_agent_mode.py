from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.tools import ToolContext, available_tool_names, execute
from tests.stub_provider import StubProvider


def _conversation(client: TestClient) -> str:
    response = client.post("/api/conversations", json={"provider": "local"})
    assert response.status_code == 201
    return response.json()["id"]


def test_meta_reports_agent(client: TestClient, settings: Settings) -> None:
    meta = client.get("/api/meta").json()["agent"]
    assert meta["enabled"] is True
    assert meta["sandbox"] is None
    assert meta["integrations"] == []
    assert meta["workspace"] == str(settings.joseph_workspace_dir.resolve())


def test_agent_tools_are_limited_to_agent_mode(
    settings: Settings,
) -> None:
    app = create_app(settings)
    context = ToolContext(
        app.state.knowledge,
        "local",
        settings,
        workspace=app.state.workspace,
        sandbox=app.state.sandbox,
        integrations=app.state.integrations,
        agent=False,
    )
    assert "write_file" not in available_tool_names(settings, context)

    agent_context = replace(context, agent=True)
    names = available_tool_names(settings, agent_context)
    assert {"list_files", "read_file", "write_file"} <= set(names)
    assert "run_python" not in names
    assert "delete_file" not in names


def test_agent_writes_a_file(client: TestClient, settings: Settings) -> None:
    conversation = _conversation(client)
    response = client.post(
        f"/api/conversations/{conversation}/messages",
        json={"message": "Please write a file", "agent": True},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["tools_used"] == ["write_file"]
    assert payload["assistant"].startswith("Tool result:")
    assert (settings.joseph_workspace_dir / "notes.txt").read_text() == (
        "hello from the agent"
    )


def test_agent_mode_is_not_used_without_the_flag(
    client: TestClient, settings: Settings
) -> None:
    conversation = _conversation(client)
    response = client.post(
        f"/api/conversations/{conversation}/messages",
        json={"message": "Please write a file"},
    )
    assert response.status_code == 200
    assert response.json()["tools_used"] == []
    assert not (settings.joseph_workspace_dir / "notes.txt").exists()


def test_agent_stream_emits_tool_events(client: TestClient, settings: Settings) -> None:
    conversation = _conversation(client)
    with client.stream(
        "POST",
        f"/api/conversations/{conversation}/messages/stream",
        json={"message": "Please write a file", "agent": True},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "event: tool" in body
    assert "write_file" in body
    assert "event: done" in body
    assert (settings.joseph_workspace_dir / "notes.txt").read_text() == (
        "hello from the agent"
    )


def test_agent_prompt_is_injected(
    client: TestClient, settings: Settings, stub: StubProvider
) -> None:
    conversation = _conversation(client)
    client.post(
        f"/api/conversations/{conversation}/messages",
        json={"message": "Please write a file", "agent": True},
    )
    systems = [
        str(item.get("content"))
        for body in stub.requests
        for item in body.get("messages", [])
        if item.get("role") == "system"
    ]
    assert any("## AGENT MODE" in system for system in systems)
    assert any("dedicated workspace" in system for system in systems)


def test_delete_file_requires_the_setting(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "delete.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="none",
        joseph_agent_allow_delete=True,
        joseph_rate_limit_per_minute=0,
    )
    app = create_app(settings)
    context = ToolContext(
        app.state.knowledge,
        "local",
        settings,
        workspace=app.state.workspace,
        sandbox=app.state.sandbox,
        integrations=app.state.integrations,
        agent=True,
    )
    names = available_tool_names(settings, context)
    assert "delete_file" in names
    assert "Wrote" in execute(
        "write_file", '{"path": "delete-me.txt", "content": "x"}', context
    )
    assert "Deleted" in execute("delete_file", '{"path": "delete-me.txt"}', context)
    assert not (settings.joseph_workspace_dir / "delete-me.txt").exists()


def test_agent_mode_can_be_disabled(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "disabled.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="none",
        joseph_agent_enabled=False,
        joseph_rate_limit_per_minute=0,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/meta").json()["agent"]["enabled"] is False
        response = client.post("/api/chat", json={"message": "hi", "agent": True})
        assert response.status_code == 403


def test_agent_runs_python_when_a_sandbox_is_available(
    tmp_path: Path, stub: StubProvider
) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "python.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="auto",
        joseph_sandbox_timeout_seconds=10,
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
    )
    app = create_app(settings)
    if app.state.sandbox.backend() is None:
        pytest.skip("No Python sandbox backend is available.")
    with TestClient(app) as client:
        conversation = _conversation(client)
        response = client.post(
            f"/api/conversations/{conversation}/messages",
            json={"message": "Please run python", "agent": True},
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["tools_used"] == ["run_python"]
    assert "42" in payload["assistant"]
