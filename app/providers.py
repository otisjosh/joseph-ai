from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from openai import OpenAI, OpenAIError

from app.config import Settings

Message = dict[str, str]


class ProviderError(Exception):
    """Base class for provider problems that are safe to report to clients."""


class ProviderNotConfigured(ProviderError):
    pass


class ProviderFailure(ProviderError):
    pass


@dataclass(frozen=True)
class Completion:
    content: str
    provider: str
    model: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolCompletion:
    content: str
    tool_calls: list[ToolCall]
    provider: str
    model: str


def _client(provider: str, settings: Settings) -> tuple[OpenAI, str]:
    timeout = settings.joseph_request_timeout_seconds
    if provider == "local":
        return (
            OpenAI(
                base_url=settings.ollama_base_url,
                api_key="ollama",
                timeout=timeout,
                max_retries=1,
            ),
            settings.ollama_model,
        )
    if provider == "cloud":
        if not settings.openai_api_key:
            raise ProviderNotConfigured(
                "Cloud mode is not configured. Add OPENAI_API_KEY to the server .env file."
            )
        return (
            OpenAI(
                api_key=settings.openai_api_key,
                timeout=timeout,
                max_retries=1,
            ),
            settings.openai_model,
        )
    raise ProviderNotConfigured(f"Unsupported provider: {provider}")


def resolve(provider: str, settings: Settings) -> str:
    """Return the model name, raising ProviderNotConfigured when unavailable."""
    _, model = _client(provider, settings)
    return model


def embedding_model(provider: str, settings: Settings) -> str:
    if provider == "local":
        return settings.ollama_embed_model
    if provider == "cloud":
        return settings.openai_embed_model
    raise ProviderNotConfigured(f"Unsupported provider: {provider}")


def _embedding_client(provider: str, settings: Settings) -> tuple[OpenAI, str]:
    timeout = settings.joseph_request_timeout_seconds
    if provider == "local":
        return (
            OpenAI(
                base_url=settings.ollama_base_url,
                api_key="ollama",
                timeout=timeout,
                max_retries=1,
            ),
            settings.ollama_embed_model,
        )
    if provider == "cloud":
        if not settings.openai_api_key:
            raise ProviderNotConfigured(
                "Cloud mode is not configured. Add OPENAI_API_KEY to the server .env file."
            )
        return (
            OpenAI(
                api_key=settings.openai_api_key,
                timeout=timeout,
                max_retries=1,
            ),
            settings.openai_embed_model,
        )
    raise ProviderNotConfigured(f"Unsupported provider: {provider}")


def embed(provider: str, texts: Sequence[str], settings: Settings) -> list[list[float]]:
    """Embed texts with the provider's embedding model."""
    client, model = _embedding_client(provider, settings)
    try:
        result = client.embeddings.create(model=model, input=list(texts))
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} embedding provider could not process the text."
        ) from exc
    ordered = sorted(result.data, key=lambda item: item.index)
    return [list(item.embedding) for item in ordered]


def complete(
    provider: str, messages: Sequence[Message], settings: Settings
) -> Completion:
    client, model = _client(provider, settings)
    try:
        result = client.chat.completions.create(model=model, messages=list(messages))
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} AI provider could not complete the request."
        ) from exc
    content = result.choices[0].message.content or ""
    return Completion(content=content, provider=provider, model=model)


def complete_with_tools(
    provider: str,
    messages: Sequence[Message],
    tools: Sequence[dict[str, object]],
    settings: Settings,
) -> ToolCompletion:
    client, model = _client(provider, settings)
    try:
        result = client.chat.completions.create(
            model=model,
            messages=list(messages),
            tools=list(tools),
            tool_choice="auto",
        )
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} AI provider could not complete the request."
        ) from exc
    message = result.choices[0].message
    calls = [
        ToolCall(
            id=call.id,
            name=call.function.name,
            arguments=call.function.arguments or "{}",
        )
        for call in (message.tool_calls or [])
        if call.function
    ]
    return ToolCompletion(
        content=message.content or "",
        tool_calls=calls,
        provider=provider,
        model=model,
    )


def open_stream(
    provider: str,
    messages: Sequence[Message],
    settings: Settings,
    tools: Sequence[dict[str, object]] | None = None,
) -> Iterator[Any]:
    client, model = _client(provider, settings)
    options: dict[str, Any] = {
        "model": model,
        "messages": list(messages),
        "stream": True,
    }
    if tools:
        options["tools"] = list(tools)
        options["tool_choice"] = "auto"
    try:
        return client.chat.completions.create(**options)
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} AI provider could not start the request."
        ) from exc


def iter_stream(stream: Iterable[Any]) -> Iterator[Any]:
    try:
        yield from stream
    except OpenAIError as exc:
        raise ProviderFailure(
            "The AI provider stopped before finishing the response."
        ) from exc


def stream(
    provider: str, messages: Sequence[Message], settings: Settings
) -> Iterator[str]:
    client, model = _client(provider, settings)
    try:
        response = client.chat.completions.create(
            model=model, messages=list(messages), stream=True
        )
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} AI provider could not start the request."
        ) from exc

    try:
        for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except OpenAIError as exc:
        raise ProviderFailure(
            f"The {provider} AI provider stopped before finishing the response."
        ) from exc
    finally:
        response.close()
