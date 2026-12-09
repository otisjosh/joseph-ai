from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.stub_provider import StubProvider


def create_conversation(client: TestClient, provider: str = "local") -> str:
    response = client.post("/api/conversations", json={"provider": provider})
    assert response.status_code == 201
    return response.json()["id"]


def test_health_and_meta(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.headers["x-request-id"]

    meta = client.get("/api/meta").json()
    assert meta["app_name"] == "JOSEPH"
    assert meta["cloud_configured"] is False
    assert meta["models"]["local"] == "qwen2.5:14b"


def test_index_serves_the_interface(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "JOSEPH" in response.text
    assert "/static/app.js" in response.text


def test_conversation_lifecycle(client: TestClient) -> None:
    conversation_id = create_conversation(client)

    listed = client.get("/api/conversations").json()
    assert listed["retention_days"] == 30
    assert len(listed["conversations"]) == 1
    assert listed["conversations"][0]["id"] == conversation_id
    assert listed["conversations"][0]["message_count"] == 0

    fetched = client.get(f"/api/conversations/{conversation_id}").json()
    assert fetched["title"] == "New conversation"
    assert fetched["messages"] == []

    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 204
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404
    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 404


def test_chat_persists_messages_and_sends_history(
    client: TestClient, stub: StubProvider
) -> None:
    conversation_id = create_conversation(client)

    first = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "First question"},
    )
    assert first.status_code == 200
    assert first.json()["assistant"] == "Echo: First question"
    assert first.json()["provider"] == "local"

    second = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Second question"},
    )
    assert second.status_code == 200

    sent = stub.requests[-1]["messages"]
    assert sent[0]["role"] == "system"
    assert [message["role"] for message in sent] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert sent[1]["content"] == "First question"
    assert sent[2]["content"] == "Echo: First question"
    assert sent[3]["content"] == "Second question"

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert [message["role"] for message in conversation["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert conversation["title"] == "First question"


def test_cloud_mode_without_a_key_returns_503_and_rolls_back(
    client: TestClient,
) -> None:
    conversation_id = create_conversation(client, provider="cloud")

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Hello cloud"},
    )
    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"] == []


def test_provider_failure_returns_502_and_rolls_back(
    client: TestClient, stub: StubProvider
) -> None:
    conversation_id = create_conversation(client)
    stub.fail_next = True

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "Will fail"},
    )
    assert response.status_code == 502
    assert "could not complete" in response.json()["detail"]

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"] == []


def test_streaming_endpoint(client: TestClient) -> None:
    conversation_id = create_conversation(client)

    deltas: list[str] = []
    events: list[str] = []
    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/messages/stream",
        json={"message": "Stream this"},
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
                if event_name in {"message", "delta"} and "delta" in payload:
                    deltas.append(payload["delta"])
                if event_name == "done":
                    assert payload["provider"] == "local"
                    assert payload["message_id"] is not None

    assert "".join(deltas) == "Echo: Stream this"
    assert events[0] == "meta"
    assert events[-1] == "done"

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert [message["role"] for message in conversation["messages"]] == [
        "user",
        "assistant",
    ]
    assert conversation["messages"][1]["content"] == "Echo: Stream this"


def test_streaming_reports_provider_errors(
    client: TestClient, stub: StubProvider
) -> None:
    conversation_id = create_conversation(client)
    stub.fail_next = True

    body = ""
    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/messages/stream",
        json={"message": "Will fail"},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: error" in body
    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"] == []


def test_stateless_chat_endpoint(client: TestClient) -> None:
    response = client.post("/api/chat", json={"message": "Introduce yourself"})
    assert response.status_code == 200
    assert response.json() == {
        "assistant": "Echo: Introduce yourself",
        "provider": "local",
        "model": "qwen2.5:14b",
        "sources": [],
        "warning": None,
        "tools_used": [],
    }


def test_message_validation(client: TestClient) -> None:
    conversation_id = create_conversation(client)

    assert (
        client.post(
            f"/api/conversations/{conversation_id}/messages", json={"message": ""}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/conversations/{conversation_id}/messages",
            json={"message": "x" * 12_001},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/conversations/{conversation_id}/messages",
            json={"message": "hi", "provider": "somewhere-else"},
        ).status_code
        == 422
    )


def test_request_body_limit(tmp_path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "body-limit.db",
        ollama_base_url=stub.base_url,
        joseph_max_request_bytes=2048,
        joseph_rate_limit_per_minute=0,
    )
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/conversations", content=b"x" * 4096)
        assert response.status_code == 413


def test_rate_limit(tmp_path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "rate-limit.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=2,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/meta").status_code == 200
        assert client.get("/api/meta").status_code == 200
        limited = client.get("/api/meta")
        assert limited.status_code == 429
        assert limited.headers["retry-after"]


def test_clear_all_conversations(client: TestClient) -> None:
    create_conversation(client)
    create_conversation(client)
    assert len(client.get("/api/conversations").json()["conversations"]) == 2

    response = client.delete("/api/conversations")
    assert response.status_code == 200
    assert response.json() == {"deleted": 2}
    assert client.get("/api/conversations").json()["conversations"] == []


def test_unknown_conversation_returns_404(client: TestClient) -> None:
    assert client.get("/api/conversations/missing").status_code == 404
    assert (
        client.post(
            "/api/conversations/missing/messages", json={"message": "hi"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/conversations/missing/messages/stream", json={"message": "hi"}
        ).status_code
        == 404
    )


def test_streaming_cloud_without_a_key_returns_503(client: TestClient) -> None:
    conversation_id = create_conversation(client, provider="cloud")

    response = client.post(
        f"/api/conversations/{conversation_id}/messages/stream",
        json={"message": "Hello cloud"},
    )
    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"] == []
