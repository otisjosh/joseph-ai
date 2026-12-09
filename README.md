# JOSEPH AI

A local-first, hybrid AI assistant with a FastAPI backend, streaming chat, and
persistent conversation memory that stays on your machine.

## What works today

- Chat against a local Ollama model or the OpenAI API, chosen per request.
- A responsive web interface at `/` with an archive of saved conversations.
- Streaming responses over server-sent events.
- SQLite-backed conversation history with a configurable retention window.
- User controls to delete one conversation or every conversation.
- Request size limits, per-IP rate limiting, bounded concurrency, and request IDs.
- Health and metadata endpoints, plus the original stateless `/api/chat` route.

## Requirements

- Python 3.11+
- [Ollama](https://ollama.com/) for local inference
- An OpenAI API key only if you want cloud mode

## 1. Configure

```bash
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`. For local mode, start Ollama and pull the configured model:

```bash
ollama pull qwen2.5:14b
ollama serve
```

Cloud mode is disabled until `OPENAI_API_KEY` is set. The key is read by the
server only and is never sent to the browser.

## 2. Run JOSEPH

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> for the chat interface, or
<http://127.0.0.1:8000/docs> for the interactive API documentation.

The first run creates `data/joseph.db`. Conversation history is written there;
add `data/` to your backups if you want to keep it.

## 3. Test

```bash
pip install -r requirements-dev.txt
pytest
ruff check app tests
```

The tests run against a local OpenAI-compatible stub server, so they exercise
the real HTTP client path without calling Ollama or OpenAI.

## API

All routes except `/health` and `/` are JSON. Conversation routes use the
server's configured provider unless a request names one explicitly.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness probe |
| `GET` | `/api/meta` | App name, provider availability, model names, retention |
| `GET` | `/api/conversations` | List conversations, newest activity first |
| `POST` | `/api/conversations` | Create a conversation (`title`, `provider`) |
| `GET` | `/api/conversations/{id}` | Read a conversation and its messages |
| `DELETE` | `/api/conversations/{id}` | Delete one conversation |
| `DELETE` | `/api/conversations` | Delete every conversation |
| `POST` | `/api/conversations/{id}/messages` | Send a message, return the full reply |
| `POST` | `/api/conversations/{id}/messages/stream` | Send a message, stream the reply |
| `POST` | `/api/chat` | Stateless single-turn chat (no persistence) |

Streaming responses use `text/event-stream` with these events:

```
event: meta    data: {"conversation_id": "...", "provider": "local"}
event: delta   data: {"delta": "partial text"}
event: done    data: {"message_id": 12, "provider": "local", "model": "..."}
event: error   data: {"detail": "safe message"}
```

Example:

```bash
CONVERSATION=$(curl -s -X POST http://127.0.0.1:8000/api/conversations \
  -H "Content-Type: application/json" -d '{"provider":"local"}' | jq -r .id)

curl -s -N -X POST "http://127.0.0.1:8000/api/conversations/$CONVERSATION/messages/stream" \
  -H "Content-Type: application/json" \
  -d '{"message":"Introduce yourself and explain what you can do."}'
```

## Memory and retention

- Each conversation stores its messages in SQLite and sends the most recent
  `JOSEPH_HISTORY_LIMIT` messages back to the model on the next turn.
- A conversation's title is derived from its first user message.
- Expired conversations are deleted at startup and once an hour. A conversation
  expires when it has been inactive for `JOSEPH_RETENTION_DAYS`; set the value to
  `0` to keep conversations until the user deletes them.
- The interface shows the active retention policy and provides single and
  bulk delete controls.
- If a provider call fails, the unanswered user message is removed so a retry
  does not create duplicates.

SQLite keeps the starter easy to run and back up. PostgreSQL, document
retrieval, and a personal knowledge base are the next step for multi-user or
larger deployments.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `JOSEPH_DEFAULT_PROVIDER` | `local` | Provider used when a request does not choose one |
| `OPENAI_API_KEY` | empty | Enables cloud mode |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Cloud model name |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `OLLAMA_MODEL` | `qwen2.5:14b` | Local model name |
| `JOSEPH_DATABASE_PATH` | `data/joseph.db` | SQLite file location |
| `JOSEPH_RETENTION_DAYS` | `30` | Inactivity window before deletion; `0` disables expiry |
| `JOSEPH_HISTORY_LIMIT` | `20` | Messages of history sent per turn |
| `JOSEPH_RATE_LIMIT_PER_MINUTE` | `60` | Per-IP API budget; `0` disables it |
| `JOSEPH_MAX_CONCURRENT_REQUESTS` | `16` | In-flight API requests before fast `503` |
| `JOSEPH_MAX_REQUEST_BYTES` | `65536` | Maximum request body size |
| `JOSEPH_REQUEST_TIMEOUT_SECONDS` | `120` | Provider timeout |
| `JOSEPH_CORS_ORIGINS` | localhost:3000 | Comma-separated browser origins |

Limits are held in memory per process. Multiple workers do not share rate
budgets.

## Security notes

This is still a development starter. Before exposing it to a network:

- Add user authentication and per-user data isolation.
- Terminate HTTPS in front of the app and restrict CORS to your real origins.
- Move rate limiting to a shared store if you run more than one process.
- Add audit logging, encrypted backups, and a documented recovery plan.
- Require explicit approval before consequential external actions.

Keep the server bound to `127.0.0.1` until those controls exist. Never put the
OpenAI key in browser code, and never commit a populated `.env` file.

## Roadmap

- **Intelligent memory** — SQLite conversation memory and retention: done.
  PostgreSQL, document retrieval, and a personal knowledge base: next.
- **Advanced intelligence** — agent orchestration, research, specialist agents,
  and permissioned tool execution: planned.
- **Personal voice** — speech input/output and an authorized voice profile: planned.
- **Desktop and mobile** — the web interface is responsive; native apps,
  authentication, and synchronization: planned.
- **Production deployment** — monitoring, backups, and hardened operations: planned.
