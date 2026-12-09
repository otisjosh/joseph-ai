from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.knowledge import chunk_text
from app.main import create_app
from tests.pdf_fixture import make_pdf
from tests.stub_provider import StubProvider


def upload(client: TestClient, name: str, text: str) -> dict:
    response = client.post("/api/documents", json={"name": name, "text": text})
    assert response.status_code == 201, response.text
    return response.json()


def upload_file(
    client: TestClient,
    name: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> dict:
    response = client.post(
        "/api/documents/upload", files={"file": (name, data, content_type)}
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_conversation(client: TestClient) -> str:
    response = client.post("/api/conversations", json={})
    assert response.status_code == 201
    return response.json()["id"]


def test_chunk_text_splits_on_paragraphs() -> None:
    text = "\n\n".join(["alpha " * 20] * 3)
    chunks = chunk_text(text, max_chars=180, overlap=20)
    assert len(chunks) >= 2
    assert all(len(chunk) <= 180 for chunk in chunks)


def test_chunk_text_windows_long_paragraph() -> None:
    chunks = chunk_text("x" * 1000, max_chars=300, overlap=50)
    assert len(chunks) >= 4
    assert all(len(chunk) <= 300 for chunk in chunks)


def test_document_lifecycle(client: TestClient) -> None:
    document = upload(
        client,
        "orion.md",
        "The Orion protocol uses quorum reads to tolerate partitions.",
    )
    assert document["chunk_count"] == 1
    assert document["provider"] == "local"
    assert document["model"] == "nomic-embed-text"

    listing = client.get("/api/documents").json()
    assert [item["name"] for item in listing["documents"]] == ["orion.md"]
    assert listing["max_bytes"] > 0

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404
    assert client.get("/api/documents").json()["documents"] == []


def test_blank_document_is_rejected(client: TestClient) -> None:
    response = client.post("/api/documents", json={"name": "blank.txt", "text": "   "})
    assert response.status_code == 400


def test_pdf_upload_extracts_text_and_retrieves(
    client: TestClient, stub: StubProvider
) -> None:
    pdf = make_pdf(
        "The Orion protocol uses quorum reads to tolerate network partitions."
    )
    document = upload_file(client, "orion.pdf", pdf, "application/pdf")
    assert document["name"] == "orion.pdf"
    assert document["chunk_count"] == 1

    conversation_id = create_conversation(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "How does the Orion protocol tolerate partitions?"},
    )
    assert response.status_code == 200
    assert response.json()["sources"][0]["name"] == "orion.pdf"

    system = stub.requests[-1]["messages"][0]["content"]
    assert "quorum reads" in system


def test_pdf_without_text_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/documents/upload",
        files={"file": ("blank.pdf", make_pdf(""), "application/pdf")},
    )
    assert response.status_code == 400
    assert "no extractable text" in response.json()["detail"]


def test_text_upload_via_multipart(client: TestClient) -> None:
    document = upload_file(
        client, "notes.txt", b"Plain text notes about the Orion protocol.", "text/plain"
    )
    assert document["chunk_count"] == 1
    assert document["name"] == "notes.txt"


def test_upload_size_limit(tmp_path: Path, stub: StubProvider) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "limited.db",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_max_upload_bytes=1024,
    )
    with TestClient(create_app(settings)) as limited:
        response = limited.post(
            "/api/documents/upload",
            files={"file": ("big.txt", b"x" * 2048, "text/plain")},
        )
    assert response.status_code == 413


def test_sources_are_persisted_on_messages(client: TestClient) -> None:
    upload(client, "orion.md", "The Orion protocol uses quorum reads.")
    conversation_id = create_conversation(client)

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "How does the Orion protocol read data?"},
    )
    assert response.status_code == 200

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assistant = conversation["messages"][-1]
    assert assistant["role"] == "assistant"
    assert assistant["sources"][0]["name"] == "orion.md"


def test_meta_reports_knowledge(client: TestClient) -> None:
    knowledge = client.get("/api/meta").json()["knowledge"]
    assert knowledge["enabled"] is True
    assert knowledge["documents"] == 0
    assert knowledge["embed_models"]["local"] == "nomic-embed-text"


def test_chat_retrieves_relevant_document(
    client: TestClient, stub: StubProvider
) -> None:
    upload(
        client,
        "orion.md",
        "The Orion protocol uses quorum reads to tolerate network partitions.",
    )
    conversation_id = create_conversation(client)

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "How does the Orion protocol read data?"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["sources"][0]["name"] == "orion.md"

    system = stub.requests[-1]["messages"][0]["content"]
    assert "[1] orion.md" in system
    assert "quorum reads" in system


def test_unrelated_question_skips_knowledge(
    client: TestClient, stub: StubProvider
) -> None:
    upload(client, "orion.md", "The Orion protocol uses quorum reads.")
    conversation_id = create_conversation(client)

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "What is the capital of France?"},
    )
    assert response.status_code == 200
    assert response.json()["sources"] == []
    system = stub.requests[-1]["messages"][0]["content"]
    assert "The excerpts below come from" not in system


def test_stream_emits_sources_event(client: TestClient) -> None:
    upload(client, "orion.md", "The Orion protocol uses quorum reads.")
    conversation_id = create_conversation(client)

    with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/messages/stream",
        json={"message": "Tell me about Orion protocol quorum reads."},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: sources" in body
    assert "orion.md" in body
    assert "event: done" in body

    conversation = client.get(f"/api/conversations/{conversation_id}").json()
    assert conversation["messages"][-1]["sources"][0]["name"] == "orion.md"


def test_embedding_failure_does_not_block_chat(
    client: TestClient, stub: StubProvider
) -> None:
    upload(client, "orion.md", "The Orion protocol uses quorum reads.")
    conversation_id = create_conversation(client)
    stub.fail_embeddings = True

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"message": "How does the Orion protocol read data?"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["sources"] == []
    assert payload["warning"].startswith("Knowledge search is unavailable")
