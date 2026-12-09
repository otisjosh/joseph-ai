from __future__ import annotations

import ast
import json
import math
import operator
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import Settings
from app.knowledge import KnowledgeStore, retrieve

TOOL_SPECS: list[dict[str, object]] = [
    {
        "type": "function",
        "function": {
            "name": "current_time",
            "description": (
                "Return the current date and time. Use this for questions about"
                " today, dates, or a specific time zone."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "timezone": {
                        "type": "string",
                        "description": (
                            "IANA time zone such as Europe/London or America/New_York."
                            " Defaults to UTC."
                        ),
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": (
                "Evaluate a basic arithmetic expression. Supports +, -, *, /, //,"
                " %, **, parentheses, abs, round, min, max, sqrt, pi, and e."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "The arithmetic expression to evaluate.",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": (
                "Search the user's private knowledge base for relevant excerpts."
                " Use this when the answer may depend on the user's documents."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "What to look for in the knowledge base.",
                    }
                },
                "required": ["query"],
            },
        },
    },
]

TOOL_NAMES = [str(spec["function"]["name"]) for spec in TOOL_SPECS]

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


@dataclass(frozen=True)
class ToolContext:
    knowledge: KnowledgeStore
    provider: str
    settings: Settings


def execute(name: str, arguments: str, context: ToolContext) -> str:
    """Run a tool and return a string safe to send back to the model."""
    try:
        payload = json.loads(arguments or "{}")
    except ValueError:
        return "Error: arguments must be a JSON object."
    if not isinstance(payload, dict):
        return "Error: arguments must be a JSON object."

    try:
        if name == "current_time":
            return _current_time(str(payload.get("timezone") or "UTC"))
        if name == "calculate":
            return _calculate(str(payload.get("expression") or ""))
        if name == "search_knowledge":
            return _search_knowledge(str(payload.get("query") or ""), context)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        return f"Error: {exc}"
    except Exception:  # noqa: BLE001 - tool failures must not break the chat
        return f"Error: the {name} tool failed."
    return f"Error: unknown tool {name!r}."


def _current_time(timezone: str) -> str:
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown time zone: {timezone}") from exc
    now = datetime.now(zone)
    return f"{now.isoformat(timespec='seconds')} ({timezone})"


def _calculate(expression: str) -> str:
    expression = expression.strip()
    if not expression:
        raise ValueError("Provide an arithmetic expression.")
    if len(expression) > 200:
        raise ValueError("The expression is too long.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("The expression could not be parsed.") from exc
    result = _evaluate(tree.body)
    if not math.isfinite(result):
        raise ValueError("The result is not a finite number.")
    if abs(result) > 1e12:
        raise ValueError("The result is too large.")
    return f"{result:.12g}"


def _evaluate(node: ast.AST) -> int | float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("The exponent is too large.")
        return float(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return float(_UNARY_OPS[type(node.op)](_evaluate(node.operand)))
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCTIONS
        and not node.keywords
    ):
        return float(_FUNCTIONS[node.func.id](*[_evaluate(arg) for arg in node.args]))
    raise ValueError("Only basic arithmetic is supported.")


def _search_knowledge(query: str, context: ToolContext) -> str:
    query = query.strip()
    if not query:
        raise ValueError("Provide a search query.")
    retrieval = retrieve(context.knowledge, context.provider, query, context.settings)
    if retrieval.warning:
        return retrieval.warning
    if not retrieval.context:
        return "No matching excerpts were found in the knowledge base."
    return retrieval.context
