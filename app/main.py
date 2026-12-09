from __future__ import annotations

import asyncio
import hmac
import json
import os
import platform
import shutil
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import agent, providers, research
from app.access import (
    ACCESS_COOKIE,
    AccessGateMiddleware,
    access_cookie_value,
)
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
from app.preferences import PreferenceStore
from app.sandbox import Sandbox
from app.search import web_search_ready
from app.session import SessionMiddleware
from app.tools import ToolContext, available_tool_names
from app.workspace import Workspace, WorkspaceError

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


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class MemoryUpdate(BaseModel):
    history_limit: int | None = Field(default=None, ge=1, le=100)
    retention_days: int | None = Field(default=None, ge=0, le=3650)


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
    preferences = PreferenceStore(database)
    preferences.initialize()
    startup_memory = preferences.memory(app_settings)
    store.purge_expired(startup_memory.retention_days)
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
        memory = await asyncio.to_thread(preferences.memory, app_settings)
        await asyncio.to_thread(store.purge_expired, memory.retention_days)
        purge_task = asyncio.create_task(_purge_loop(store, preferences, app_settings))
        try:
            yield
        finally:
            purge_task.cancel()
            with suppress(asyncio.CancelledError):
                await purge_task

    app = FastAPI(
        title=f"{app_settings.app_name} AI", version="0.14.0", lifespan=lifespan
    )
    app.state.settings = app_settings
    app.state.store = store
    app.state.preferences = preferences
    app.state.started_at = time.monotonic()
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
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Admin-Token"],
    )
    app.add_middleware(SessionMiddleware)
    app.add_middleware(
        AccessGateMiddleware, password=app_settings.joseph_access_password
    )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "name": app_settings.app_name, "version": app.version}

    @app.get("/api/meta")
    def meta() -> dict[str, object]:
        memory = preferences.memory(app_settings)
        return {
            "app_name": app_settings.app_name,
            "app_version": app.version,
            "public_url": app_settings.joseph_public_url,
            "storage": "postgresql" if database.is_postgres else "sqlite",
            "default_provider": app_settings.joseph_default_provider,
            "cloud_configured": bool(app_settings.openai_api_key),
            "retention_days": memory.retention_days,
            "history_limit": memory.history_limit,
            "access": {
                "required": bool(app_settings.joseph_access_password),
            },
            "admin": {
                "configured": bool(app_settings.joseph_admin_token),
                "local_only": not bool(app_settings.joseph_admin_token),
            },
            "install": {
                "manifest": "/manifest.webmanifest",
                "service_worker": "/sw.js",
            },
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

    @app.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        login_file = STATIC_DIR / "login.html"
        if not login_file.is_file():
            return RedirectResponse("/")
        return FileResponse(login_file)

    @app.get("/download", include_in_schema=False)
    def download_page() -> FileResponse:
        path = STATIC_DIR / "download.html"
        if not path.is_file():
            return RedirectResponse("/")
        return FileResponse(path)

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest() -> FileResponse:
        path = STATIC_DIR / "manifest.webmanifest"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Manifest not found.")
        return FileResponse(path, media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        path = STATIC_DIR / "sw.js"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Service worker not found.")
        return FileResponse(
            path,
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
        )

    @app.post("/api/login")
    def login(payload: LoginRequest, request: Request, response: Response) -> dict:
        password = app_settings.joseph_access_password
        if password and not hmac.compare_digest(payload.password, password):
            raise HTTPException(
                status_code=401, detail="That access code is not valid."
            )
        if password:
            response.set_cookie(
                ACCESS_COOKIE,
                access_cookie_value(password),
                max_age=30 * 24 * 60 * 60,
                httponly=True,
                samesite="lax",
                secure=request.url.scheme == "https",
            )
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response) -> dict:
        response.delete_cookie(ACCESS_COOKIE)
        return {"ok": True}

    @app.get("/api/conversations")
    def list_conversations(request: Request) -> dict[str, object]:
        owner = _owner(request)
        memory = preferences.memory(app_settings)
        return {
            "conversations": [
                _summary_dict(summary) for summary in store.list(owner=owner)
            ],
            "retention_days": memory.retention_days,
        }

    @app.post("/api/conversations", status_code=201)
    def create_conversation(
        payload: ConversationCreate, request: Request
    ) -> dict[str, object]:
        provider = payload.provider or app_settings.joseph_default_provider
        conversation = store.create(
            title=payload.title, provider=provider, owner=_owner(request)
        )
        return _conversation_dict(conversation)

    @app.get("/api/conversations/{conversation_id}")
    def get_conversation(conversation_id: str, request: Request) -> dict[str, object]:
        conversation = _require_conversation(store, conversation_id, _owner(request))
        return _conversation_dict(conversation)

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str, request: Request) -> None:
        if not store.delete(conversation_id, _owner(request)):
            raise HTTPException(status_code=404, detail="Conversation not found.")

    @app.delete("/api/conversations")
    def delete_all_conversations(request: Request) -> dict[str, int]:
        return {"deleted": store.clear(_owner(request))}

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
    def send_message(
        conversation_id: str, payload: ChatRequest, request: Request
    ) -> ChatResponse:
        _require_agent_mode(app_settings, payload.agent)
        owner = _owner(request)
        conversation = _require_conversation(store, conversation_id, owner)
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
        memory = preferences.memory(app_settings)
        messages = _build_messages(
            store,
            conversation,
            payload.message,
            memory.history_limit,
            base_prompt=_prompt_for(app_settings, context),
            knowledge_context=retrieval.context,
            owner=owner,
        )
        user_message = store.add_message(
            conversation.id, "user", payload.message, provider=provider, owner=owner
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
            owner=owner,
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
    def stream_message(
        conversation_id: str, payload: ChatRequest, request: Request
    ) -> StreamingResponse:
        _require_agent_mode(app_settings, payload.agent)
        owner = _owner(request)
        conversation = _require_conversation(store, conversation_id, owner)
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
        memory = preferences.memory(app_settings)
        messages = _build_messages(
            store,
            conversation,
            payload.message,
            memory.history_limit,
            base_prompt=_prompt_for(app_settings, context),
            knowledge_context=retrieval.context,
            owner=owner,
        )
        user_message = store.add_message(
            conversation.id, "user", payload.message, provider=provider, owner=owner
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
                owner=owner,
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
        conversation_id: str, payload: ChatRequest, request: Request
    ) -> StreamingResponse:
        if not app_settings.joseph_research_enabled:
            raise HTTPException(status_code=404, detail="Deep research is not enabled.")
        owner = _owner(request)
        conversation = _require_conversation(store, conversation_id, owner)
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
            conversation.id, "user", payload.message, provider=provider, owner=owner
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
                owner=owner,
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

    @app.get("/api/memory")
    def memory(request: Request) -> dict[str, object]:
        return _memory_payload(
            app_settings, preferences, store, knowledge, _owner(request)
        )

    @app.patch("/api/memory")
    def update_memory(payload: MemoryUpdate, request: Request) -> dict[str, object]:
        try:
            memory = preferences.set_memory(
                app_settings,
                history_limit=payload.history_limit,
                retention_days=payload.retention_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.purge_expired(memory.retention_days)
        return _memory_payload(
            app_settings, preferences, store, knowledge, _owner(request)
        )

    @app.delete("/api/memory")
    def clear_memory(request: Request) -> dict[str, int]:
        return {"deleted": store.clear(_owner(request))}

    @app.get("/api/admin/overview")
    def admin_overview(request: Request) -> dict[str, object]:
        _require_admin(app_settings, request)
        return _admin_payload(
            app,
            app_settings,
            store,
            knowledge,
            workspace,
            sandbox,
            integrations,
            preferences,
        )

    @app.delete("/api/admin/conversations")
    def admin_clear_conversations(request: Request) -> dict[str, int]:
        _require_admin(app_settings, request)
        return {"deleted": store.clear_all()}

    @app.delete("/api/admin/documents")
    def admin_clear_documents(request: Request) -> dict[str, int]:
        _require_admin(app_settings, request)
        return {"deleted": knowledge.clear()}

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


async def _purge_loop(
    store: ConversationStore,
    preferences: PreferenceStore,
    settings: Settings,
) -> None:
    while True:
        await asyncio.sleep(3600)
        memory = await asyncio.to_thread(preferences.memory, settings)
        await asyncio.to_thread(store.purge_expired, memory.retention_days)


def _owner(request: Request) -> str:
    return getattr(request.state, "session_id", "local")


def _require_admin(settings: Settings, request: Request) -> None:
    token = settings.joseph_admin_token.strip()
    if token:
        provided = request.headers.get("X-Admin-Token", "")
        if not hmac.compare_digest(provided, token):
            raise HTTPException(status_code=401, detail="Admin token is invalid.")
        return
    if settings.joseph_access_password:
        raise HTTPException(
            status_code=403,
            detail="Set JOSEPH_ADMIN_TOKEN to use the admin dashboard on a hosted instance.",
        )
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(
            status_code=403,
            detail="Admin is available only on this machine.",
        )


def _require_conversation(
    store: ConversationStore, conversation_id: str, owner: str = "local"
) -> Conversation:
    conversation = store.get(conversation_id, owner)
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
    owner: str = "local",
) -> list[dict[str, str]]:
    history = store.history(conversation.id, history_limit, owner)
    prompt = base_prompt
    if knowledge_context:
        prompt = f"{base_prompt}\n\n{knowledge_context}"
    messages = [{"role": "system", "content": prompt}]
    messages.extend({"role": item.role, "content": item.content} for item in history)
    messages.append({"role": "user", "content": message})
    return messages


def _summary_dict(summary) -> dict[str, object]:
    return {
        "id": summary.id,
        "title": summary.title,
        "provider": summary.provider,
        "created_at": summary.created_at,
        "updated_at": summary.updated_at,
        "message_count": summary.message_count,
        "last_message_at": summary.last_message_at,
    }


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


def _database_bytes(settings: Settings) -> int:
    if settings.joseph_database_url:
        return 0
    try:
        return settings.joseph_database_path.stat().st_size
    except OSError:
        return 0


def _knowledge_stats(knowledge: KnowledgeStore) -> dict[str, int]:
    documents = knowledge.list()
    return {
        "documents": len(documents),
        "chunks": sum(document.chunk_count for document in documents),
        "bytes": sum(document.size for document in documents),
    }


def _memory_payload(
    settings: Settings,
    preferences: PreferenceStore,
    store: ConversationStore,
    knowledge: KnowledgeStore,
    owner: str,
) -> dict[str, object]:
    memory = preferences.memory(settings)
    stats = store.stats(owner)
    return {
        "settings": memory.as_dict(),
        "retention_days": memory.retention_days,
        "history_limit": memory.history_limit,
        "stats": {
            **stats,
            "database_bytes": _database_bytes(settings),
            "storage": "postgresql" if settings.joseph_database_url else "sqlite",
        },
        "knowledge": _knowledge_stats(knowledge),
        "limits": {
            "history_limit": {"min": 1, "max": 100},
            "retention_days": {"min": 0, "max": 3650},
        },
    }


def _admin_payload(
    app: FastAPI,
    settings: Settings,
    store: ConversationStore,
    knowledge: KnowledgeStore,
    workspace: Workspace,
    sandbox: Sandbox,
    integrations: IntegrationRegistry,
    preferences: PreferenceStore,
) -> dict[str, object]:
    stats = store.stats(None)
    documents = knowledge.list()
    memory = preferences.memory(settings)
    workspace_bytes = 0
    workspace_files = 0
    workspace_error = None
    try:
        workspace.ensure()
        workspace_bytes = workspace.size()
        for _dirpath, _dirnames, filenames in os.walk(
            workspace.root, followlinks=False
        ):
            workspace_files += len(filenames)
        disk = shutil.disk_usage(str(workspace.root))
        disk_total = disk.total
        disk_free = disk.free
    except (OSError, WorkspaceError) as exc:
        workspace_error = str(exc)
        disk_total = 0
        disk_free = 0
    load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    started_at = getattr(app.state, "started_at", time.monotonic())
    return {
        "app": {
            "name": settings.app_name,
            "version": app.version,
            "public_url": settings.joseph_public_url,
            "uptime_seconds": max(0.0, time.monotonic() - started_at),
        },
        "storage": {
            "backend": "postgresql" if settings.joseph_database_url else "sqlite",
            "database_bytes": _database_bytes(settings),
            **stats,
        },
        "knowledge": _knowledge_stats(knowledge),
        "workspace": {
            "path": str(workspace.root),
            "bytes": workspace_bytes,
            "files": workspace_files,
            "max_bytes": workspace.max_bytes,
            "error": workspace_error,
        },
        "providers": {
            "default": settings.joseph_default_provider,
            "local_model": settings.ollama_model,
            "cloud_model": settings.openai_model,
            "cloud_configured": bool(settings.openai_api_key),
        },
        "capabilities": {
            "tools": settings.joseph_tools_enabled,
            "tool_names": available_tool_names(settings),
            "agent": settings.joseph_agent_enabled,
            "sandbox": sandbox.backend(),
            "integrations": integrations.names(),
            "search": settings.joseph_search_provider,
            "web_search": web_search_ready(settings),
            "academic_search": settings.joseph_academic_search_enabled,
            "research": settings.joseph_research_enabled,
            "knowledge": settings.joseph_knowledge_enabled,
            "voice": "browser",
        },
        "memory": memory.as_dict(),
        "access": {"required": bool(settings.joseph_access_password)},
        "admin": {"configured": bool(settings.joseph_admin_token)},
        "system": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "load_1m": load[0],
            "disk_total_bytes": disk_total,
            "disk_free_bytes": disk_free,
        },
        "recent_conversations": [
            _summary_dict(summary) for summary in store.list_all(8)
        ],
        "recent_documents": [_document_dict(document) for document in documents[:8]],
    }


def _sse(event: str | None, data: dict[str, object]) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
