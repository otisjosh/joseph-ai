from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from app import providers
from app.config import Settings
from app.tools import ToolContext, available_tool_specs, execute


@dataclass(frozen=True)
class AgentEvent:
    kind: str
    data: dict[str, object]


@dataclass(frozen=True)
class ToolUse:
    name: str
    arguments: str
    result: str


def complete(
    provider: str,
    messages: list[dict[str, str]],
    settings: Settings,
    context: ToolContext,
) -> tuple[str, list[ToolUse]]:
    """Run the tool loop and return the final answer plus the tools used."""
    if not settings.joseph_tools_enabled:
        completion = providers.complete(provider, messages, settings)
        return completion.content, []

    specs = available_tool_specs(settings, context)
    working: list[dict[str, object]] = list(messages)
    uses: list[ToolUse] = []
    rounds = (
        settings.joseph_agent_max_tool_rounds
        if context.agent
        else settings.joseph_max_tool_rounds
    )
    for round_index in range(rounds):
        try:
            completion = providers.complete_with_tools(
                provider, working, specs, settings
            )
        except providers.ProviderFailure:
            if round_index > 0:
                raise
            plain = providers.complete(provider, working, settings)
            return plain.content, []

        if not completion.tool_calls:
            return completion.content, uses

        working.append(_assistant_message(completion.content, completion.tool_calls))
        for call in completion.tool_calls:
            result = execute(call.name, call.arguments, context)
            uses.append(ToolUse(call.name, call.arguments, result))
            working.append({"role": "tool", "tool_call_id": call.id, "content": result})

    plain = providers.complete(provider, working, settings)
    return plain.content, uses


def stream(
    provider: str,
    messages: list[dict[str, str]],
    settings: Settings,
    context: ToolContext,
) -> Iterator[AgentEvent]:
    """Stream the answer, executing tool calls between model rounds."""
    if not settings.joseph_tools_enabled:
        yield from _stream_plain(provider, messages, settings)
        return

    specs = available_tool_specs(settings, context)
    working: list[dict[str, object]] = list(messages)
    rounds = (
        settings.joseph_agent_max_tool_rounds
        if context.agent
        else settings.joseph_max_tool_rounds
    )
    for round_index in range(rounds):
        calls: dict[int, dict[str, str]] = {}
        content_parts: list[str] = []
        try:
            chunks = providers.open_stream(provider, working, settings, specs)
        except providers.ProviderFailure:
            if round_index > 0:
                raise
            chunks = providers.open_stream(provider, working, settings, None)

        try:
            for chunk in providers.iter_stream(chunks):
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    content_parts.append(delta.content)
                    yield AgentEvent("delta", {"delta": delta.content})
                for call in delta.tool_calls or []:
                    entry = calls.setdefault(
                        call.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if call.id:
                        entry["id"] = call.id
                    if call.function:
                        if call.function.name:
                            entry["name"] += call.function.name
                        if call.function.arguments:
                            entry["arguments"] += call.function.arguments
        finally:
            close = getattr(chunks, "close", None)
            if close is not None:
                close()

        if not calls:
            return

        ordered = [calls[index] for index in sorted(calls)]
        if any(not call["name"] for call in ordered):
            return
        tool_calls = [
            providers.ToolCall(
                id=call["id"] or f"call_{index}",
                name=call["name"],
                arguments=call["arguments"] or "{}",
            )
            for index, call in enumerate(ordered)
        ]
        working.append(_assistant_message("".join(content_parts), tool_calls))
        for call in tool_calls:
            result = execute(call.name, call.arguments, context)
            yield AgentEvent("tool", {"name": call.name, "arguments": call.arguments})
            working.append({"role": "tool", "tool_call_id": call.id, "content": result})

    yield from _stream_plain(provider, working, settings)


def _stream_plain(
    provider: str, messages: list[dict[str, object]], settings: Settings
) -> Iterator[AgentEvent]:
    deltas = providers.stream(provider, messages, settings)
    try:
        for delta in deltas:
            yield AgentEvent("delta", {"delta": delta})
    finally:
        deltas.close()


def _assistant_message(
    content: str, calls: list[providers.ToolCall]
) -> dict[str, object]:
    return {
        "role": "assistant",
        "content": content or None,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in calls
        ],
    }
