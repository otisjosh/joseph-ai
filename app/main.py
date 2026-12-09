from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import providers
from app.config import Settings
from app.config import settings as default_settings
from app.instructions import JOSEPH_SYSTEM_PROMPT
from app.limits import (
    ConcurrencyLimitMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    RequestIDMiddleware,
    RequestSizeLimitMiddleware,
)
from app.memory import Conversation, ConversationStore, Message

STATIC_DIR = Path(__file__).parent / "static"
MAX_MESSAGE_CHARS = 12_000


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    provider: Literal["local", "cloud"] | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    provider: Literal["local", "cloud"] | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    assistant: str
    provider: str
    model: str
    message_id: int | None = None


class StatelessChatResponse(BaseModel):
    assistant: str
    provider: str
    model: str


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or default_settings
    store = ConversationStore(app_settings.joseph_database_path)
    store.initialize()
    store.purge_expired(app_settings.joseph_retention_days)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await asyncio.to_thread(store.purge_expired, app_settings.joseph_retention_days)
        purge_task = asyncio.create_task(
            _purge_loop(store, app_settings.joseph_retention_days)
        )
        try:
            yield
        finally:
            purge_task.cancel()
            with suppress(asyncio.CancelledError):
                await purge_task

    app = FastAPI(
        title=f"{app_settings.app_name} AI", version="0.2.0", lifespan=lifespan
    )
    app.state.settings = app_settings
    app.state.store = store

    app.add_middleware(
        RequestSizeLimitMiddleware, max_bytes=app_settings.joseph_max_request_bytes
    )
    app.add_middleware(
        ConcurrencyLimitMiddleware, limit=app_settings.joseph_max_concurrent_requests
    )
    app.add_middleware(
        RateLimitMiddleware,
        limiter=RateLimiter(app_settings.joseph_rate_limit_per_minute),
    )
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "name": app_settings.app_name, "version": app.version}

    @app.get("/api/meta")
    def meta() -> dict[str, object]:
        return {
            "app_name": app_settings.app_name,
            "default_provider": app_settings.joseph_default_provider,
            "cloud_configured": bool(app_settings.openai_api_key),
            "retention_days": app_settings.joseph_retention_days,
            "history_limit": app_settings.joseph_history_limit,
            "models": {
                "local": app_settings.ollama_model,
                "cloud": app_settings.openai_model,
            },
        }

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=404, detail="The web interface is not installed."
            )
        return FileResponse(index_file)

    @app.get("/api/conversations")
    def list_conversations() -> dict[str, object]:
        return {
            "conversations": [
                {
                    "id": summary.id,
                    "title": summary.title,
                    "provider": summary.provider,
                    "created_at": summary.created_at,
                    "updated_at": summary.updated_at,
                    "message_count": summary.message_count,
                    "last_message_at": summary.last_message_at,
                }
                for summary in store.list()
            ],
            "retention_days": app_settings.joseph_retention_days,
        }

    @app.post("/api/conversations", status_code=201)
    def create_conversation(payload: ConversationCreate) -> dict[str, object]:
        provider = payload.provider or app_settings.joseph_default_provider
        conversation = store.create(title=payload.title, provider=provider)
        return _conversation_dict(conversation)

    @app.get("/api/conversations/{conversation_id}")
    def get_conversation(conversation_id: str) -> dict[str, object]:
        conversation = _require_conversation(store, conversation_id)
        return _conversation_dict(conversation)

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str) -> None:
        if not store.delete(conversation_id):
            raise HTTPException(status_code=404, detail="Conversation not found.")

    @app.delete("/api/conversations")
    def delete_all_conversations() -> dict[str, int]:
        return {"deleted": store.clear()}

    @app.post(
        "/api/conversations/{conversation_id}/messages", response_model=ChatResponse
    )
    def send_message(conversation_id: str, payload: ChatRequest) -> ChatResponse:
        conversation = _require_conversation(store, conversation_id)
        provider = payload.provider or conversation.provider
        messages = _build_messages(
            store, conversation, payload.message, app_settings.joseph_history_limit
        )
        user_message = store.add_message(
            conversation.id, "user", payload.message, provider=provider
        )
        if user_message is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")

        try:
            completion = providers.complete(provider, messages, app_settings)
        except providers.ProviderNotConfigured as exc:
            store.delete_message(user_message.id)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except providers.ProviderFailure as exc:
            store.delete_message(user_message.id)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        assistant_message = store.add_message(
            conversation.id,
            "assistant",
            completion.content,
            provider=completion.provider,
            model=completion.model,
        )
        return ChatResponse(
            conversation_id=conversation.id,
            assistant=completion.content,
            provider=completion.provider,
            model=completion.model,
            message_id=assistant_message.id if assistant_message else None,
        )

    @app.post("/api/conversations/{conversation_id}/messages/stream")
    def stream_message(conversation_id: str, payload: ChatRequest) -> StreamingResponse:
        conversation = _require_conversation(store, conversation_id)
        provider = payload.provider or conversation.provider
        try:
            model = providers.resolve(provider, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        messages = _build_messages(
            store, conversation, payload.message, app_settings.joseph_history_limit
        )
        user_message = store.add_message(
            conversation.id, "user", payload.message, provider=provider
        )
        if user_message is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")

        def events() -> Iterator[str]:
            completed = False
            yield _sse(
                "meta", {"conversation_id": conversation.id, "provider": provider}
            )
            parts: list[str] = []
            try:
                for delta in providers.stream(provider, messages, app_settings):
                    parts.append(delta)
                    yield _sse("delta", {"delta": delta})
            except providers.ProviderError as exc:
                store.delete_message(user_message.id)
                yield _sse("error", {"detail": str(exc)})
                return
            except GeneratorExit:
                if not completed:
                    store.delete_message(user_message.id)
                raise

            content = "".join(parts)
            if not content:
                store.delete_message(user_message.id)
                yield _sse(
                    "error", {"detail": "The AI provider returned an empty response."}
                )
                return

            assistant_message = store.add_message(
                conversation.id, "assistant", content, provider=provider, model=model
            )
            completed = True
            yield _sse(
                "done",
                {
                    "conversation_id": conversation.id,
                    "message_id": assistant_message.id if assistant_message else None,
                    "provider": provider,
                    "model": model,
                },
            )

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/chat", response_model=StatelessChatResponse)
    def chat(payload: ChatRequest) -> StatelessChatResponse:
        provider = payload.provider or app_settings.joseph_default_provider
        messages = [
            {"role": "system", "content": JOSEPH_SYSTEM_PROMPT},
            {"role": "user", "content": payload.message},
        ]
        try:
            completion = providers.complete(provider, messages, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except providers.ProviderFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return StatelessChatResponse(
            assistant=completion.content,
            provider=completion.provider,
            model=completion.model,
        )

    return app


async def _purge_loop(store: ConversationStore, retention_days: int) -> None:
    while True:
        await asyncio.sleep(3600)
        await asyncio.to_thread(store.purge_expired, retention_days)


def _require_conversation(
    store: ConversationStore, conversation_id: str
) -> Conversation:
    conversation = store.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


def _build_messages(
    store: ConversationStore,
    conversation: Conversation,
    message: str,
    history_limit: int,
) -> list[dict[str, str]]:
    history = store.history(conversation.id, history_limit)
    messages = [{"role": "system", "content": JOSEPH_SYSTEM_PROMPT}]
    messages.extend({"role": item.role, "content": item.content} for item in history)
    messages.append({"role": "user", "content": message})
    return messages


def _conversation_dict(conversation: Conversation) -> dict[str, object]:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "provider": conversation.provider,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "messages": [_message_dict(message) for message in conversation.messages],
    }


def _message_dict(message: Message) -> dict[str, object]:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "provider": message.provider,
        "model": message.model,
        "created_at": message.created_at,
    }


def _sse(event: str | None, data: dict[str, object]) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
