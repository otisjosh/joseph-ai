"""A local OpenAI-compatible server so tests exercise the real HTTP client path."""

from __future__ import annotations

import json
import math
import re
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_EMBED_DIMENSIONS = 512


class StubProvider:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.fail_next = False
        self.fail_embeddings = False
        self.fail_tools = False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append(body)

                if outer.fail_next:
                    self._json(500, {"error": {"message": "stub failure"}})
                    return
                if outer.fail_tools and body.get("tools"):
                    self._json(400, {"error": {"message": "tools are not supported"}})
                    return
                if self.path == "/v1/embeddings":
                    self._embeddings(body)
                    return
                if self.path != "/v1/chat/completions":
                    self._json(404, {"error": {"message": "not found"}})
                    return

                messages = body.get("messages", [])
                last_user = next(
                    (
                        item["content"]
                        for item in reversed(messages)
                        if item["role"] == "user"
                    ),
                    "",
                )
                tool_messages = [
                    item for item in messages if item.get("role") == "tool"
                ]
                wants_tool = (
                    bool(body.get("tools"))
                    and not tool_messages
                    and "calculate" in last_user.lower()
                )
                if wants_tool:
                    if body.get("stream"):
                        self._tool_stream(body.get("model", "stub"))
                    else:
                        self._tool_completion(body.get("model", "stub"))
                    return

                if tool_messages:
                    content = f"Tool result: {tool_messages[-1].get('content', '')}"
                else:
                    content = f"Echo: {last_user}"
                if body.get("stream"):
                    self._stream(content, body.get("model", "stub"))
                else:
                    self._completion(content, body.get("model", "stub"))

            def _tool_completion(self, model: str) -> None:
                self._json(
                    200,
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_stub",
                                            "type": "function",
                                            "function": {
                                                "name": "calculate",
                                                "arguments": '{"expression": "2 + 2"}',
                                            },
                                        }
                                    ],
                                },
                                "finish_reason": "tool_calls",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 1,
                            "completion_tokens": 1,
                            "total_tokens": 2,
                        },
                    },
                )

            def _tool_stream(self, model: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()

                chunks = [
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_stub",
                                            "type": "function",
                                            "function": {
                                                "name": "calculate",
                                                "arguments": '{"expression":',
                                            },
                                        }
                                    ],
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "function": {"arguments": ' "2 + 2"}'},
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ],
                    },
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {},
                                "finish_reason": "tool_calls",
                            }
                        ],
                    },
                ]
                for chunk in chunks:
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

            def _embeddings(self, body: dict) -> None:
                if outer.fail_embeddings:
                    self._json(500, {"error": {"message": "stub embedding failure"}})
                    return
                raw = body.get("input", "")
                texts = [raw] if isinstance(raw, str) else list(raw)
                data = [
                    {
                        "object": "embedding",
                        "index": index,
                        "embedding": _vector(text),
                    }
                    for index, text in enumerate(texts)
                ]
                self._json(
                    200,
                    {
                        "object": "list",
                        "data": data,
                        "model": body.get("model", "stub-embed"),
                        "usage": {"prompt_tokens": 1, "total_tokens": 1},
                    },
                )

            def _completion(self, content: str, model: str) -> None:
                self._json(
                    200,
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": content},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 1,
                            "completion_tokens": 1,
                            "total_tokens": 2,
                        },
                    },
                )

            def _stream(self, content: str, model: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()

                pieces = ["Echo", ": ", content.removeprefix("Echo: ")]
                for piece in pieces:
                    chunk = {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": piece},
                                "finish_reason": None,
                            }
                        ],
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()

                final = {
                    "id": "chatcmpl-stub",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
                self.wfile.write(f"data: {json.dumps(final)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

            def _json(self, status: int, payload: dict) -> None:
                encoded = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/v1"

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _vector(text: str, dimensions: int = _EMBED_DIMENSIONS) -> list[float]:
    """Hashed bag-of-words embedding: shared words produce higher similarity."""
    vector = [0.0] * dimensions
    for token in re.findall(r"[a-z0-9]+", text.lower()):
        vector[zlib.crc32(token.encode()) % dimensions] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]
