from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.research import parse_queries
from tests.stub_provider import StubProvider


@pytest.fixture
def research_settings(tmp_path: Path, stub: StubProvider) -> Settings:
    return Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "research-test.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_search_provider="tavily",
        joseph_search_api_key="test-key",
        joseph_search_base_url=stub.root_url,
        joseph_academic_search_enabled=True,
        joseph_academic_base_url=stub.root_url,
    )


@pytest.fixture
def research_client(research_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(research_settings)) as test_client:
        yield test_client


def create_conversation(client: TestClient) -> str:
    response = client.post("/api/conversations", json={"provider": "local"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_document(client: TestClient) -> None:
    response = client.post(
        "/api/documents",
        json={
            "name": "orion.md",
            "text": "The Orion protocol uses quorum reads.",
        },
    )
    assert response.status_code == 201, response.text


def stream_research(
    client: TestClient, conversation_id: str, message: str
) -> tuple[list[str], list[str], list[dict]]:
    events: list[str] = []
    deltas: list[str] = []
    sources: list[dict] = []
    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/research",
        json={"message": message},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        event_name = "message"
        for line in response.iter_lines():
            if line == "":
                event_name = "message"
            elif line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append(event_name)
                if event_name == "delta":
                    deltas.append(payload["delta"])
                elif event_name == "sources":
                    sources = payload["sources"]
    return events, deltas, sources


def test_research_streams_steps_sources_and_persists(
    research_client: TestClient,
) -> None:
    add_document(research_client)
    conversation_id = create_conversation(research_client)

    events, deltas, sources = stream_research(
        research_client, conversation_id, "What is the Orion protocol?"
    )

    assert events[0] == "meta"
    assert "step" in events
    assert "sources" in events
    assert events[-1] == "done"
    assert "".join(deltas) == "Research brief: Orion uses quorum reads [1]."
    assert {source["kind"] for source in sources} == {"web", "paper", "note"}

    conversation = research_client.get(f"/api/conversations/{conversation_id}").json()
    assert [message["role"] for message in conversation["messages"]] == [
        "user",
        "assistant",
    ]
    assistant = conversation["messages"][1]
    assert assistant["content"] == "Research brief: Orion uses quorum reads [1]."
    assert {source["kind"] for source in assistant["sources"]} == {
        "web",
        "paper",
        "note",
    }


def test_research_falls_back_when_planning_fails(
    research_client: TestClient, stub: StubProvider
) -> None:
    stub.fail_plan = True
    conversation_id = create_conversation(research_client)

    response = research_client.post(
        f"/api/conversations/{conversation_id}/research",
        json={"message": "What is the Orion protocol?"},
    )

    assert response.status_code == 200
    assert "Using the question as the query" in response.text
    assert "event: done" in response.text
    conversation = research_client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"][1]["content"].startswith("Research brief:")


def test_research_survives_search_failures(
    research_client: TestClient, stub: StubProvider
) -> None:
    stub.fail_search = True
    conversation_id = create_conversation(research_client)

    response = research_client.post(
        f"/api/conversations/{conversation_id}/research",
        json={"message": "What is the Orion protocol?"},
    )

    assert response.status_code == 200
    assert "Web search failed" in response.text
    assert "event: done" in response.text
    conversation = research_client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"][1]["content"].startswith("Research brief:")


def test_research_reports_synthesis_errors(
    research_client: TestClient, stub: StubProvider
) -> None:
    stub.fail_next = True
    conversation_id = create_conversation(research_client)

    response = research_client.post(
        f"/api/conversations/{conversation_id}/research",
        json={"message": "What is the Orion protocol?"},
    )

    assert response.status_code == 200
    assert "event: error" in response.text
    conversation = research_client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"] == []


def test_research_requires_a_source(tmp_path: Path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "no-source.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_knowledge_enabled=False,
        joseph_academic_search_enabled=False,
        joseph_search_provider="none",
    )
    with TestClient(create_app(settings)) as client:
        conversation_id = create_conversation(client)
        response = client.post(
            f"/api/conversations/{conversation_id}/research",
            json={"message": "Anything"},
        )
    assert response.status_code == 400
    assert "web search" in response.json()["detail"].lower()


def test_research_can_be_disabled(tmp_path: Path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "disabled.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_research_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        conversation_id = create_conversation(client)
        response = client.post(
            f"/api/conversations/{conversation_id}/research",
            json={"message": "Anything"},
        )
        meta = client.get("/api/meta").json()
    assert response.status_code == 404
    assert meta["research"]["enabled"] is False


def test_parse_queries_handles_common_shapes() -> None:
    assert parse_queries('```json\n["a", "b", "a"]\n```', 3) == ["a", "b"]
    assert parse_queries('{"queries": ["x"]}', 3) == ["x"]
    assert parse_queries('["a", "b", "c", "d"]', 2) == ["a", "b"]


def test_parse_queries_rejects_non_lists() -> None:
    assert parse_queries("not json", 3) == []
    assert parse_queries('{"other": 1}', 3) == []
