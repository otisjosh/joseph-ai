from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.tools import ToolContext, available_tool_names, execute
from tests.stub_provider import StubProvider


def context(client: TestClient) -> ToolContext:
    return ToolContext(
        knowledge=client.app.state.knowledge,
        provider="local",
        settings=client.app.state.settings,
    )


def create_conversation(client: TestClient) -> str:
    response = client.post("/api/conversations", json={})
    assert response.status_code == 201
    return response.json()["id"]


def test_calculate_evaluates_arithmetic(client: TestClient) -> None:
    result = execute("calculate", '{"expression": "2 + 3 * 4"}', context(client))
    assert result == "14"


def test_calculate_supports_functions_and_constants(client: TestClient) -> None:
    result = execute(
        "calculate", '{"expression": "round(sqrt(16) * pi, 2)"}', context(client)
    )
    assert result == "12.57"


def test_calculate_rejects_unsafe_expressions(client: TestClient) -> None:
    result = execute(
        "calculate", '{"expression": "__import__(\\"os\\")"}', context(client)
    )
    assert result.startswith("Error:")


def test_calculate_rejects_huge_exponents(client: TestClient) -> None:
    result = execute("calculate", '{"expression": "9 ** 9 ** 9"}', context(client))
    assert result.startswith("Error:")


def test_current_time_returns_iso_timestamp(client: TestClient) -> None:
    result = execute("current_time", "{}", context(client))
    stamp, _, zone = result.partition(" (")
    assert zone == "UTC)"
    assert datetime.fromisoformat(stamp).utcoffset().total_seconds() == 0


def test_search_knowledge_reads_the_store(client: TestClient) -> None:
    upload = client.post(
        "/api/documents",
        json={
            "name": "orion.md",
            "text": "The Orion protocol uses quorum reads to tolerate partitions.",
        },
    )
    assert upload.status_code == 201

    result = execute(
        "search_knowledge",
        '{"query": "How does the Orion protocol tolerate partitions?"}',
        context(client),
    )
    assert "quorum reads" in result
    assert "[1] orion.md" in result


def test_tool_chat_executes_a_tool(client: TestClient) -> None:
    conversation_id = create_conversation(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Please calculate 2 + 2"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["assistant"] == "Tool result: 4"
    assert payload["tools_used"] == ["calculate"]


def test_stream_executes_a_tool(client: TestClient) -> None:
    conversation_id = create_conversation(client)
    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/messages/stream",
        json={"message": "Please calculate 2 + 2"},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: tool" in body
    assert '"name": "calculate"' in body
    assert "Tool result: 4" in body
    assert "event: done" in body


def test_tools_fall_back_when_unsupported(
    client: TestClient, stub: StubProvider
) -> None:
    stub.fail_tools = True
    response = client.post("/api/chat", json={"message": "Please calculate 2 + 2"})
    assert response.status_code == 200
    assert response.json()["tools_used"] == []
    assert response.json()["assistant"] == "Echo: Please calculate 2 + 2"


def test_tools_can_be_disabled(tmp_path: Path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "no-tools.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_tools_enabled=False,
    )
    with TestClient(create_app(settings)) as limited:
        response = limited.post("/api/chat", json={"message": "Please calculate 2 + 2"})

    assert response.status_code == 200
    assert response.json()["tools_used"] == []
    assert "tools" not in stub.requests[-1]


def test_meta_lists_tools(client: TestClient) -> None:
    tools = client.get("/api/meta").json()["tools"]
    assert tools["enabled"] is True
    assert tools["names"] == available_tool_names(client.app.state.settings)


def test_meta_reports_voice(client: TestClient) -> None:
    voice = client.get("/api/meta").json()["voice"]
    assert voice == {"input": "browser", "output": "browser"}
