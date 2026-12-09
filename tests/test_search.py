from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.tools import ToolContext, available_tool_names, execute
from tests.stub_provider import StubProvider


@pytest.fixture
def search_settings(tmp_path: Path, stub: StubProvider) -> Settings:
    return Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "search-test.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_search_provider="tavily",
        joseph_search_api_key="test-key",
        joseph_search_base_url=stub.root_url,
        joseph_academic_search_enabled=True,
        joseph_academic_base_url=stub.root_url,
    )


@pytest.fixture
def search_client(search_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(search_settings)) as test_client:
        yield test_client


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


def test_meta_lists_configured_search_tools(search_client: TestClient) -> None:
    meta = search_client.get("/api/meta").json()
    assert "web_search" in meta["tools"]["names"]
    assert "search_academic" in meta["tools"]["names"]
    assert meta["search"] == {
        "web_provider": "tavily",
        "web_enabled": True,
        "academic_enabled": True,
    }


def test_web_search_tool_returns_urls_and_snippets(
    search_client: TestClient, stub: StubProvider
) -> None:
    result = execute(
        "web_search", '{"query": "Orion protocol"}', context(search_client)
    )
    assert "https://example.com/orion" in result
    assert "quorum reads" in result
    assert stub.search_requests == 1


def test_academic_search_tool_returns_paper_metadata(
    search_client: TestClient, stub: StubProvider
) -> None:
    result = execute(
        "search_academic", '{"query": "quorum reads"}', context(search_client)
    )
    assert "https://example.org/paper" in result
    assert "A. Researcher (2024)" in result
    assert stub.academic_requests == 1


def test_web_search_needs_an_api_key(settings: Settings) -> None:
    settings = settings.model_copy(
        update={"joseph_search_provider": "tavily", "joseph_search_api_key": ""}
    )
    assert "web_search" not in available_tool_names(settings)


def test_search_failure_is_returned_as_a_tool_error(
    search_client: TestClient, stub: StubProvider
) -> None:
    stub.fail_search = True
    result = execute(
        "web_search", '{"query": "Orion protocol"}', context(search_client)
    )
    assert result.startswith("Error:")
    assert "503" in result


def test_chat_uses_web_search(search_client: TestClient, stub: StubProvider) -> None:
    conversation_id = create_conversation(search_client)
    response = search_client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Please search the web for the Orion protocol"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["tools_used"] == ["web_search"]
    assert "example.com/orion" in data["assistant"]
    assert stub.search_requests == 1


def test_chat_uses_academic_search(
    search_client: TestClient, stub: StubProvider
) -> None:
    conversation_id = create_conversation(search_client)
    response = search_client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Find academic papers on quorum reads"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["tools_used"] == ["search_academic"]
    assert "example.org/paper" in data["assistant"]
    assert stub.academic_requests == 1
