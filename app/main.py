from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import agent, providers, research
from app.config import Settings
from app.config import settings as default_settings
from app.db import Database
from app.instructions import agent_prompt, system_prompt
from app.integrations import IntegrationRegistry
from app.knowledge import (
    Document,
    KnowledgeStore,
    extract_text,
    ingest,
    retrieve,
)
from app.limits import (
    ConcurrencyLimitMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    RequestIDMiddleware,
    RequestSizeLimitMiddleware,
)
from app.memory import Conversation, ConversationStore, Message
from app.sandbox import Sandbox
from app.search import web_search_ready
from app.tools import ToolContext, available_tool_names
from app.workspace import Workspace

STATIC_DIR = Path(__file__).parent / "static"
MAX_MESSAGE_CHARS = 12_000


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    provider: Literal["local", "cloud"] | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    provider: Literal["local", "cloud"] | None = None
    agent: bool = False


class DocumentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)
    provider: Literal["local", "cloud"] | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    assistant: str
    provider: str
    model: str
    message_id: int | None = None
    sources: list[dict[str, object]] = []
    warning: str | None = None
    tools_used: list[str] = []


class StatelessChatResponse(BaseModel):
    assistant: str
    provider: str
    model: str
    sources: list[dict[str, object]] = []
    warning: str | None = None
    tools_used: list[str] = []


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or default_settings
    database = Database(
        url=app_settings.joseph_database_url,
        sqlite_path=app_settings.joseph_database_path,
    )
    store = ConversationStore(database)
    store.initialize()
    store.purge_expired(app_settings.joseph_retention_days)
    knowledge = KnowledgeStore(database)
    knowledge.initialize()
    workspace = Workspace(
        app_settings.joseph_workspace_dir,
        app_settings.joseph_workspace_max_bytes,
        app_settings.joseph_workspace_max_read_bytes,
        app_settings.joseph_workspace_max_write_bytes,
        allow_delete=app_settings.joseph_agent_allow_delete,
    )
    sandbox = Sandbox(app_settings)
    integrations = IntegrationRegistry.from_file(app_settings.joseph_integrations_file)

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
        title=f"{app_settings.app_name} AI", version="0.12.0", lifespan=lifespan
    )
    app.state.settings = app_settings
    app.state.store = store
    app.state.knowledge = knowledge
    app.state.workspace = workspace
    app.state.sandbox = sandbox
    app.state.integrations = integrations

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
            "storage": "postgresql" if database.is_postgres else "sqlite",
            "default_provider": app_settings.joseph_default_provider,
            "cloud_configured": bool(app_settings.openai_api_key),
            "retention_days": app_settings.joseph_retention_days,
            "history_limit": app_settings.joseph_history_limit,
            "models": {
                "local": app_settings.ollama_model,
                "cloud": app_settings.openai_model,
            },
            "tools": {
                "enabled": app_settings.joseph_tools_enabled,
                "names": available_tool_names(app_settings),
                "max_rounds": app_settings.joseph_max_tool_rounds,
            },
            "search": {
                "web_provider": app_settings.joseph_search_provider,
                "web_enabled": "web_search" in available_tool_names(app_settings),
                "academic_enabled": app_settings.joseph_academic_search_enabled,
            },
            "research": {
                "enabled": app_settings.joseph_research_enabled,
                "max_queries": app_settings.joseph_research_max_queries,
                "max_sources": app_settings.joseph_research_max_sources,
            },
            "agent": {
                "enabled": app_settings.joseph_agent_enabled
                and app_settings.joseph_tools_enabled,
                "sandbox": sandbox.backend(),
                "integrations": integrations.names(),
                "workspace": str(workspace.root),
                "max_rounds": app_settings.joseph_agent_max_tool_rounds,
                "delete_enabled": app_settings.joseph_agent_allow_delete,
            },
            "voice": {"input": "browser", "output": "browser"},
            "knowledge": {
                "enabled": app_settings.joseph_knowledge_enabled,
                "documents": len(knowledge.list()),
                "top_k": app_settings.joseph_knowledge_chunks,
                "min_score": app_settings.joseph_knowledge_min_score,
                "embed_models": {
                    "local": app_settings.ollama_embed_model,
                    "cloud": app_settings.openai_embed_model,
                },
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

    @app.get("/api/documents")
    def list_documents() -> dict[str, object]:
        return {
            "documents": [_document_dict(document) for document in knowledge.list()],
            "max_bytes": app_settings.joseph_max_document_bytes,
            "upload_max_bytes": app_settings.joseph_max_upload_bytes,
        }

    @app.post("/api/documents", status_code=201)
    def add_document(payload: DocumentCreate) -> dict[str, object]:
        size = len(payload.text.encode("utf-8"))
        if size > app_settings.joseph_max_document_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    "The document is larger than the"
                    f" {app_settings.joseph_max_document_bytes} byte limit."
                ),
            )
        provider = payload.provider or app_settings.joseph_default_provider
        try:
            document = ingest(
                knowledge, provider, app_settings, payload.name, payload.text
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except providers.ProviderFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return _document_dict(document)

    @app.post("/api/documents/upload", status_code=201)
    def upload_document(
        file: Annotated[UploadFile, File()],
        provider: Annotated[Literal["local", "cloud"] | None, Form()] = None,
    ) -> dict[str, object]:
        data = file.file.read()
        if len(data) > app_settings.joseph_max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    "The upload is larger than the"
                    f" {app_settings.joseph_max_upload_bytes} byte limit."
                ),
            )
        name = Path(file.filename or "document.txt").name
        try:
            text = extract_text(name, data, app_settings)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        size = len(text.encode("utf-8"))
        if size > app_settings.joseph_max_document_bytes:
            raise HTTPException(
                status_code=413,
                detail=(
                    "The extracted text is larger than the"
                    f" {app_settings.joseph_max_document_bytes} byte limit."
                ),
            )
        try:
            document = ingest(
                knowledge,
                provider or app_settings.joseph_default_provider,
                app_settings,
                name,
                text,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except providers.ProviderFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return _document_dict(document)

    @app.delete("/api/documents/{document_id}", status_code=204)
    def delete_document(document_id: int) -> None:
        if not knowledge.delete(document_id):
            raise HTTPException(status_code=404, detail="Document not found.")

    @app.delete("/api/documents")
    def delete_all_documents() -> dict[str, int]:
        return {"deleted": knowledge.clear()}

    @app.post(
        "/api/conversations/{conversation_id}/messages", response_model=ChatResponse
    )
    def send_message(conversation_id: str, payload: ChatRequest) -> ChatResponse:
        _require_agent_mode(app_settings, payload.agent)
        conversation = _require_conversation(store, conversation_id)
        provider = payload.provider or conversation.provider
        try:
            model = providers.resolve(provider, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        context = ToolContext(
            knowledge,
            provider,
            app_settings,
            workspace=workspace,
            sandbox=sandbox,
            integrations=integrations,
            agent=payload.agent,
        )
        retrieval = retrieve(knowledge, provider, payload.message, app_settings)
        messages = _build_messages(
            store,
            conversation,
            payload.message,
            app_settings.joseph_history_limit,
            base_prompt=_prompt_for(app_settings, context),
            knowledge_context=retrieval.context,
        )
        user_message = store.add_message(
            conversation.id, "user", payload.message, provider=provider
        )
        if user_message is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")

        try:
            content, tool_uses = agent.complete(
                provider, messages, app_settings, context
            )
        except providers.ProviderNotConfigured as exc:
            store.delete_message(user_message.id)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except providers.ProviderFailure as exc:
            store.delete_message(user_message.id)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        assistant_message = store.add_message(
            conversation.id,
            "assistant",
            content,
            provider=provider,
            model=model,
            sources=retrieval.sources or None,
        )
        return ChatResponse(
            conversation_id=conversation.id,
            assistant=content,
            provider=provider,
            model=model,
            message_id=assistant_message.id if assistant_message else None,
            sources=retrieval.sources,
            warning=retrieval.warning,
            tools_used=[use.name for use in tool_uses],
        )

    @app.post("/api/conversations/{conversation_id}/messages/stream")
    def stream_message(conversation_id: str, payload: ChatRequest) -> StreamingResponse:
        _require_agent_mode(app_settings, payload.agent)
        conversation = _require_conversation(store, conversation_id)
        provider = payload.provider or conversation.provider
        try:
            model = providers.resolve(provider, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        context = ToolContext(
            knowledge,
            provider,
            app_settings,
            workspace=workspace,
            sandbox=sandbox,
            integrations=integrations,
            agent=payload.agent,
        )
        retrieval = retrieve(knowledge, provider, payload.message, app_settings)
        messages = _build_messages(
            store,
            conversation,
            payload.message,
            app_settings.joseph_history_limit,
            base_prompt=_prompt_for(app_settings, context),
            knowledge_context=retrieval.context,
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
            if retrieval.sources or retrieval.warning:
                yield _sse(
                    "sources",
                    {"sources": retrieval.sources, "warning": retrieval.warning},
                )
            parts: list[str] = []
            try:
                for event in agent.stream(provider, messages, app_settings, context):
                    if event.kind == "delta":
                        delta = str(event.data["delta"])
                        parts.append(delta)
                        yield _sse("delta", {"delta": delta})
                    elif event.kind == "tool":
                        yield _sse(
                            "tool",
                            {
                                "name": event.data["name"],
                                "arguments": event.data["arguments"],
                            },
                        )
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
                conversation.id,
                "assistant",
                content,
                provider=provider,
                model=model,
                sources=retrieval.sources or None,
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

    @app.post("/api/conversations/{conversation_id}/research")
    def research_conversation(
        conversation_id: str, payload: ChatRequest
    ) -> StreamingResponse:
        if not app_settings.joseph_research_enabled:
            raise HTTPException(status_code=404, detail="Deep research is not enabled.")
        conversation = _require_conversation(store, conversation_id)
        provider = payload.provider or conversation.provider
        try:
            model = providers.resolve(provider, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not (
            web_search_ready(app_settings)
            or app_settings.joseph_academic_search_enabled
            or app_settings.joseph_knowledge_enabled
        ):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Deep research needs web search, academic search, or the"
                    " knowledge base."
                ),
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
            sources: list[dict[str, object]] = []
            try:
                for event in research.stream(
                    provider, payload.message, app_settings, knowledge
                ):
                    if event.kind == "step":
                        yield _sse("step", event.data)
                    elif event.kind == "sources":
                        raw = event.data.get("sources")
                        sources = raw if isinstance(raw, list) else []
                        yield _sse("sources", {"sources": sources})
                    elif event.kind == "delta":
                        delta = str(event.data.get("delta") or "")
                        if delta:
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
                conversation.id,
                "assistant",
                content,
                provider=provider,
                model=model,
                sources=sources or None,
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
        _require_agent_mode(app_settings, payload.agent)
        provider = payload.provider or app_settings.joseph_default_provider
        context = ToolContext(
            knowledge,
            provider,
            app_settings,
            workspace=workspace,
            sandbox=sandbox,
            integrations=integrations,
            agent=payload.agent,
        )
        retrieval = retrieve(knowledge, provider, payload.message, app_settings)
        prompt = _prompt_for(app_settings, context)
        if retrieval.context:
            prompt = f"{prompt}\n\n{retrieval.context}"
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": payload.message},
        ]
        try:
            model = providers.resolve(provider, app_settings)
        except providers.ProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        try:
            content, tool_uses = agent.complete(
                provider, messages, app_settings, context
            )
        except providers.ProviderFailure as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return StatelessChatResponse(
            assistant=content,
            provider=provider,
            model=model,
            sources=retrieval.sources,
            warning=retrieval.warning,
            tools_used=[use.name for use in tool_uses],
        )

    return app


def _require_agent_mode(settings: Settings, requested: bool) -> None:
    if requested and (
        not settings.joseph_agent_enabled or not settings.joseph_tools_enabled
    ):
        raise HTTPException(status_code=403, detail="Agent mode is not enabled.")


def _prompt_for(settings: Settings, context: ToolContext) -> str:
    prompt = system_prompt(available_tool_names(settings, context))
    if context.agent and settings.joseph_tools_enabled:
        backend = context.sandbox.backend() if context.sandbox else None
        names = context.integrations.names() if context.integrations else []
        prompt = f"{prompt}\n\n{agent_prompt(backend, names)}"
    return prompt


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
    base_prompt: str,
    knowledge_context: str | None = None,
) -> list[dict[str, str]]:
    history = store.history(conversation.id, history_limit)
    prompt = base_prompt
    if knowledge_context:
        prompt = f"{base_prompt}\n\n{knowledge_context}"
    messages = [{"role": "system", "content": prompt}]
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


def _document_dict(document: Document) -> dict[str, object]:
    return {
        "id": document.id,
        "name": document.name,
        "provider": document.provider,
        "model": document.model,
        "size": document.size,
        "chunk_count": document.chunk_count,
        "created_at": document.created_at,
    }


def _message_dict(message: Message) -> dict[str, object]:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "provider": message.provider,
        "model": message.model,
        "sources": message.sources or [],
        "created_at": message.created_at,
    }


def _sse(event: str | None, data: dict[str, object]) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
