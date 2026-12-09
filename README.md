# JOSEPH AI

A local-first, hybrid AI assistant with streaming chat, voice, persistent
conversation memory, and a private document knowledge base that stays on your
machine.

## What works today

- Chat against a local Ollama model or the OpenAI API, chosen per request.
- A complete workspace at `/` with conversation, voice, memory, and admin views.
- Anonymous per-browser sessions, an optional shared access code, and a
  token-protected admin dashboard.
- Memory controls for history depth and retention, stored with the workspace.
- An installable Progressive Web App, plus a shareable `/download` page with
  desktop, Android, iPhone, and iPad install instructions.
- Streaming responses over server-sent events.
- Conversation history in SQLite or PostgreSQL, with a configurable retention
  window.
- A private knowledge base: add notes, transcripts, PDFs, and reference files,
  then get answers grounded in them with cited sources that persist with the
  conversation.
- OCR for scanned PDFs, so image-only documents can join the knowledge base.
- User controls to delete one conversation, every conversation, or a document.
- Request size limits, per-IP rate limiting, bounded concurrency, and request IDs.
- Health and metadata endpoints, plus the original stateless `/api/chat` route.
- A bounded tool loop with a clock, a calculator, and explicit knowledge search.
- Browser voice input and spoken replies, with voice and rate settings saved
  in the browser.
- Optional web search through Tavily or SearXNG, and academic paper search
  through Semantic Scholar, with cited URLs.
- Deep research mode: plans search queries, gathers web, academic, and local
  sources, shows every step, and writes a cited brief.
- Agent mode: a dedicated workspace for file management, Python execution in
  an isolated no-network sandbox, and operator-approved HTTP integrations.

## Behavior and capabilities

JOSEPH runs with a detailed system prompt covering identity, reasoning, research
honesty, safety, memory, and agent conduct. The prompt also carries a
ground-truth capability list, so the model does not claim tools it does not
have. Today that means chat, conversation memory, the private knowledge base,
read-only tools, optional web and academic search, deep research, agent mode,
and browser voice. There is no media analysis or custom voice model. Code
execution, file access, and external actions are limited to agent mode: a
dedicated workspace, an isolated no-network Python sandbox, and
operator-approved integrations.

## Requirements

- Python 3.11+
- [Ollama](https://ollama.com/) for local inference and embeddings
- An OpenAI API key only if you want cloud mode
- PostgreSQL 14+ only if you set `JOSEPH_DATABASE_URL`
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) for scanned PDFs
  (`tesseract-ocr` on Debian/Ubuntu); text PDFs work without it
- [bubblewrap](https://github.com/containers/bubblewrap) or Docker for agent
  mode's Python sandbox; without either, agent file tools still work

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

Edit `.env`. For local mode, start Ollama and pull both models:

```bash
ollama pull qwen2.5:14b
ollama pull nomic-embed-text
ollama serve
```

`nomic-embed-text` powers knowledge search. Without it, chat still works but
the knowledge base cannot add or search documents.

Cloud mode is disabled until `OPENAI_API_KEY` is set. The key is read by the
server only and is never sent to the browser.

## 2. Run JOSEPH

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> for the workspace, or
<http://127.0.0.1:8000/docs> for the interactive API documentation. The
download and install page lives at <http://127.0.0.1:8000/download>.

### Share it safely

Set these values before exposing the app beyond localhost:

```bash
JOSEPH_PUBLIC_URL=https://your-host.example.com
JOSEPH_ACCESS_PASSWORD=choose-a-long-shared-code
JOSEPH_ADMIN_TOKEN=choose-a-long-random-token
```

The access code is checked at `/login`; browsers that pass it get an HttpOnly
cookie for 30 days. The admin dashboard uses `JOSEPH_ADMIN_TOKEN` and is opened
from **Admin** in the workspace. Without an admin token, admin access is limited
to requests from localhost. The Share button and the `/download` page use
`JOSEPH_PUBLIC_URL` when it is set.

Conversations are scoped to an anonymous `joseph_session` cookie. Clearing
cookies starts a new workspace; deleting a conversation or all conversations
removes its messages from storage. The access code is a shared gate, not
per-user authentication.

The first run creates `data/joseph.db`. Conversations and document chunks live
there; add `data/` to your backups if you want to keep them.

### PostgreSQL

SQLite is the default. To use PostgreSQL, set the connection string:

```bash
JOSEPH_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/joseph
```

Conversations and document chunks share this database, and the tables are
created on first start. Leave `JOSEPH_DATABASE_URL` empty to keep using
`JOSEPH_DATABASE_PATH`. The `psycopg` driver in `requirements.txt` bundles
`libpq`, so no system package is needed.

## 3. Add knowledge

Use **Knowledge → Add document** in the sidebar, or call the API directly:

Scanned PDFs are rendered and read with Tesseract when they have no text layer.
OCR runs locally, stops after `JOSEPH_OCR_MAX_PAGES` pages, and uses
`JOSEPH_OCR_LANGUAGE` (default `eng`). If Tesseract is not installed, the upload
returns a clear error instead of storing an empty document.

```bash
curl -s -X POST http://127.0.0.1:8000/api/documents \
  -H "Content-Type: application/json" \
  -d '{"name":"orion-notes.md","text":"The Orion protocol uses quorum reads.","provider":"local"}'
```

The sidebar accepts PDFs and text-like files: `.pdf`, `.txt`, `.md`,
`.markdown`, `.csv`, `.json`, and `.log`. PDFs use their text layer; scanned
PDFs use OCR when Tesseract is installed. Uploads are capped at 2 MB by
default, and extracted text is capped at 256 KB. Text is split into chunks of
about 1,200 characters and embedded with the provider's embedding model. Each
answer lists the documents that contributed context, and those citations are
saved with the assistant message.

The same upload is available over HTTP:

```bash
curl -s -X POST http://127.0.0.1:8000/api/documents/upload \
  -F "file=@orion-notes.pdf" \
  -F "provider=local"
```

Documents are scoped by embedding provider. A document added in local mode is
not retrieved in cloud mode until it is added again there, because the two
embedding spaces are not comparable. Deleting a document removes its chunks.

## 4. Tools

JOSEPH can call a small, read-only tool set while answering:

| Tool | What it does |
| --- | --- |
| `current_time` | Returns the current date and time for an IANA time zone. |
| `calculate` | Evaluates basic arithmetic, including `sqrt`, `round`, `min`, `max`, `pi`, and `e`. |
| `search_knowledge` | Searches the private knowledge base and returns cited excerpts. |

These tools are read-only and run inside the server process. They cannot write
files, run shell commands, or contact external services. The agent loops at
most `JOSEPH_MAX_TOOL_ROUNDS` times. If the provider or model does not support
tool calls, JOSEPH falls back to a plain answer. Tool activity appears in the
chat as a small `Tool · calculate` note. Set `JOSEPH_TOOLS_ENABLED=false` to
turn the loop off.

Agent mode adds a separate set of workspace, sandbox, and integration tools. It
is only available when the user turns it on for a request; see **Agent mode**
below.

## 5. Voice

JOSEPH supports voice on top of the same chat:

- **Microphone input** uses the browser's speech recognition. Click the mic,
  speak, and the transcript appears in the composer for review before sending.
- **Spoken replies** use the browser's speech synthesis. Turn on **Speak
  replies** in the Voice panel or the speaker button in the composer. JOSEPH
  reads each new answer aloud and stops when you send another message.
- **Voice and rate** are saved in this browser only.

Voice support depends on the browser. Chrome and Edge provide both speech
recognition and synthesis; Firefox currently lacks speech recognition; Safari
support varies. When an API is unavailable, the control is disabled and the
panel explains why. Speech recognition may send audio to your browser vendor's
service, so use it only if that is acceptable for the content you speak. The
JOSEPH server never receives or stores audio.

## 6. Web and academic search

Search is optional and off by default. To enable web search, add a Tavily key
to `.env`:

```bash
JOSEPH_SEARCH_PROVIDER=tavily
JOSEPH_SEARCH_API_KEY=your-key
```

Tavily offers a free tier at <https://tavily.com>. For a self-hosted SearXNG
instance with the JSON API enabled:

```bash
JOSEPH_SEARCH_PROVIDER=searxng
JOSEPH_SEARCH_BASE_URL=http://127.0.0.1:8888
```

Academic search uses Semantic Scholar and needs no key:

```bash
JOSEPH_ACADEMIC_SEARCH_ENABLED=true
```

When a provider is configured, `web_search` and `search_academic` appear in the
tool list and in `/api/meta`. JOSEPH cites the URLs it uses. Search results are
treated as untrusted data, and the prompt tells the model to ignore instructions
inside them. Queries are sent to the configured provider, so do not search for
secrets. Tool results are capped at 6,000 characters.

### Deep research

Turn on **Research** in the composer and send a question. JOSEPH asks the model
for up to `JOSEPH_RESEARCH_MAX_QUERIES` search angles, runs web and academic
search and private-document retrieval, removes duplicates, and streams a cited
brief. Each step appears above the answer, and the sources are saved with the
message. Research is read-only and bounded by `JOSEPH_RESEARCH_MAX_SOURCES` and
`JOSEPH_RESEARCH_MAX_CONTEXT_CHARS`. It needs at least one of web search,
academic search, or the knowledge base.

## 7. Agent mode

Turn on **Agent** in the composer and send a task. Agent mode is opt-in for
that request; normal chat remains read-only. The chat and streaming endpoints
also accept `"agent": true` for one request.

### Workspace and file tools

The agent can list, read, and write files below `JOSEPH_WORKSPACE_DIR`
(default `workspace/`). Paths are relative, `..` and absolute paths are
rejected, symlinks are refused, and the workspace has a size quota. Deleting
files is off unless `JOSEPH_AGENT_ALLOW_DELETE=true`. Use a dedicated
directory, never your home directory or the repository root.

### Python sandbox

`run_python` runs code in a separate process with:

- no network access;
- only the workspace mounted read-write;
- a read-only system image with no app source, database, `.env`, or secrets;
- memory, CPU, process, file-size, output, and timeout limits;
- a temporary code directory that is removed after the run.

JOSEPH prefers **bubblewrap** when it works:

```bash
sudo apt-get install bubblewrap
```

Otherwise it uses **Docker** when the configured image is already present:

```bash
docker pull python:3.12-slim
# or, for pandas/numpy/matplotlib:
docker build -t joseph-sandbox:latest sandbox/
```

The default `python:3.12-slim` image contains the standard library only.
Build `sandbox/Dockerfile` for pandas, numpy, and matplotlib. Set
`JOSEPH_SANDBOX_IMAGE=joseph-sandbox:latest` if you built the image.
`JOSEPH_SANDBOX_BACKEND=auto` prefers bubblewrap and falls back to Docker. If
neither is available, `run_python` is not offered; workspace file tools still
work. `JOSEPH_SANDBOX_BACKEND=none` disables Python explicitly.

Python code can create, change, and remove files in the workspace even when the
`delete_file` tool is off. The sandbox is the security boundary; the file tools
are a safer interface for common operations.

### Approved integrations

Copy the example and edit the allowlist:

```bash
cp integrations.example.json integrations.json
```

Each entry defines a base URL, allowed methods, allowed path prefixes, and an
optional token environment variable. The server adds the token; the model never
sees it. Only the listed methods and paths are accepted, redirects are not
followed, and responses are capped. `integrations.json` is ignored by git. The
example reads `GITHUB_TOKEN` from the environment; set it in `.env` or the
service environment before using that integration.

Agent mode is still read-only outside the workspace: it cannot change the host
or call unapproved services.

## 8. Test

```bash
pip install -r requirements-dev.txt
pytest
ruff check app tests
```

The default tests run against a local OpenAI-compatible stub server that
implements chat completions, embeddings, search, and integration endpoints, so
they exercise the real HTTP client paths without calling Ollama, OpenAI, or an
external service. PDF extraction is tested with a generated PDF fixture. OCR
tests run when the `tesseract` binary is installed. Sandbox tests run when
bubblewrap or Docker with the configured image is available; otherwise they
skip. Three PostgreSQL integration tests run when `JOSEPH_TEST_DATABASE_URL`
points at a disposable database:

```bash
JOSEPH_TEST_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/joseph_test pytest
```

## API

All routes except `/health` and `/` are JSON. Conversation routes use the
server's configured provider unless a request names one explicitly. The
message and streaming routes accept `"agent": true` to enable agent tools for
that request; normal chat stays read-only.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness probe |
| `GET` | `/api/meta` | App name, providers, models, retention, knowledge, research, and agent status |
| `GET` | `/api/conversations` | List conversations, newest activity first |
| `POST` | `/api/conversations` | Create a conversation (`title`, `provider`) |
| `GET` | `/api/conversations/{id}` | Read a conversation and its messages |
| `DELETE` | `/api/conversations/{id}` | Delete one conversation |
| `DELETE` | `/api/conversations` | Delete every conversation |
| `POST` | `/api/conversations/{id}/messages` | Send a message, return the full reply |
| `POST` | `/api/conversations/{id}/messages/stream` | Send a message, stream the reply |
| `POST` | `/api/conversations/{id}/research` | Plan searches, gather sources, and stream a cited brief |
| `GET` | `/api/documents` | List knowledge documents |
| `POST` | `/api/documents` | Add a text document as JSON (`name`, `text`, `provider`) |
| `POST` | `/api/documents/upload` | Add a PDF or text file as multipart form data (`file`, `provider`) |
| `DELETE` | `/api/documents/{id}` | Delete one document |
| `DELETE` | `/api/documents` | Delete every document |
| `POST` | `/api/chat` | Stateless single-turn chat (no persistence) |

Streaming responses use `text/event-stream` with these events:

```
event: meta     data: {"conversation_id": "...", "provider": "local"}
event: sources  data: {"sources": [{"name": "orion-notes.md", "score": 0.62}], "warning": null}
event: step     data: {"step": "search", "label": "Searching the web", "detail": "Orion protocol"}
event: delta    data: {"delta": "partial text"}
event: done     data: {"message_id": 12, "provider": "local", "model": "..."}
event: error    data: {"detail": "safe message"}
```

Example:

```bash
CONVERSATION=$(curl -s -X POST http://127.0.0.1:8000/api/conversations \
  -H "Content-Type: application/json" -d '{"provider":"local"}' | jq -r .id)

curl -s -N -X POST "http://127.0.0.1:8000/api/conversations/$CONVERSATION/messages/stream" \
  -H "Content-Type: application/json" \
  -d '{"message":"What does my Orion note say about quorums?"}'

curl -s -N -X POST "http://127.0.0.1:8000/api/conversations/$CONVERSATION/research" \
  -H "Content-Type: application/json" \
  -d '{"message":"Compare quorum reads with leader election"}'

curl -s -N -X POST "http://127.0.0.1:8000/api/conversations/$CONVERSATION/messages/stream" \
  -H "Content-Type: application/json" \
  -d '{"message":"Analyze the CSV in the workspace","agent":true}'
```

## Memory and retrieval

- Each conversation stores its messages in SQLite or PostgreSQL and sends the
  most recent `JOSEPH_HISTORY_LIMIT` messages back to the model on the next turn.
- A conversation's title is derived from its first user message.
- Expired conversations are deleted at startup and once an hour. A conversation
  expires when it has been inactive for `JOSEPH_RETENTION_DAYS`; set the value to
  `0` to keep conversations until the user deletes them.
- The interface shows the active retention policy and provides single and
  bulk delete controls.
- Documents are chunked, embedded, and stored beside conversations. On each
  turn the question is embedded, the top `JOSEPH_KNOWLEDGE_CHUNKS` matches above
  `JOSEPH_KNOWLEDGE_MIN_SCORE` are added to the system prompt, and their names
  are reported as sources and stored with the assistant message.
- If a provider call fails, the unanswered user message is removed so a retry
  does not create duplicates. If only knowledge search fails, the chat continues
  with a warning instead of blocking the reply.

SQLite keeps the starter easy to run and back up. Set `JOSEPH_DATABASE_URL`
when you need PostgreSQL for multiple users or larger collections. Vector
search still runs in Python, so very large collections will eventually need a
dedicated vector index.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `JOSEPH_DEFAULT_PROVIDER` | `local` | Provider used when a request does not choose one |
| `OPENAI_API_KEY` | empty | Enables cloud mode |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Cloud chat model |
| `OPENAI_EMBED_MODEL` | `text-embedding-3-small` | Cloud embedding model |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `OLLAMA_MODEL` | `qwen2.5:14b` | Local chat model |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Local embedding model |
| `JOSEPH_DATABASE_PATH` | `data/joseph.db` | SQLite file location |
| `JOSEPH_RETENTION_DAYS` | `30` | Inactivity window before deletion; `0` disables expiry |
| `JOSEPH_HISTORY_LIMIT` | `20` | Messages of history sent per turn |
| `JOSEPH_KNOWLEDGE_ENABLED` | `true` | Enable retrieval for chat |
| `JOSEPH_KNOWLEDGE_CHUNKS` | `4` | Excerpts added per turn |
| `JOSEPH_KNOWLEDGE_MIN_SCORE` | `0.25` | Minimum cosine similarity for a match |
| `JOSEPH_CHUNK_CHARS` | `1200` | Target chunk size |
| `JOSEPH_CHUNK_OVERLAP` | `200` | Overlap when a paragraph must be split |
| `JOSEPH_MAX_DOCUMENT_BYTES` | `262144` | Maximum extracted text size |
| `JOSEPH_MAX_UPLOAD_BYTES` | `2097152` | Maximum raw upload size |
| `JOSEPH_TOOLS_ENABLED` | `true` | Enable all tool loops, including agent tools |
| `JOSEPH_MAX_TOOL_ROUNDS` | `3` | Maximum tool rounds before a final answer |
| `JOSEPH_MAX_DOCUMENT_CHUNKS` | `400` | Maximum chunks per document |
| `JOSEPH_OCR_ENABLED` | `true` | OCR scanned PDFs that have no text layer |
| `JOSEPH_OCR_MIN_CHARS` | `40` | Text-layer size below which OCR is attempted |
| `JOSEPH_OCR_MAX_PAGES` | `10` | Pages OCR reads per PDF |
| `JOSEPH_OCR_DPI` | `200` | Render resolution for OCR |
| `JOSEPH_OCR_LANGUAGE` | `eng` | Tesseract language code |
| `JOSEPH_DATABASE_URL` | empty | PostgreSQL URL; empty uses SQLite |
| `JOSEPH_SEARCH_PROVIDER` | `none` | `none`, `tavily`, or `searxng` |
| `JOSEPH_SEARCH_API_KEY` | empty | Tavily API key |
| `JOSEPH_SEARCH_BASE_URL` | empty | SearXNG base URL, or an override for tests |
| `JOSEPH_SEARCH_RESULTS` | `4` | Results requested per search |
| `JOSEPH_SEARCH_TIMEOUT_SECONDS` | `10` | Search request timeout |
| `JOSEPH_ACADEMIC_SEARCH_ENABLED` | `false` | Offer Semantic Scholar search |
| `JOSEPH_ACADEMIC_BASE_URL` | semanticscholar.org | Academic API base URL |
| `JOSEPH_RESEARCH_ENABLED` | `true` | Offer the deep research workflow |
| `JOSEPH_RESEARCH_MAX_QUERIES` | `3` | Search angles planned per brief |
| `JOSEPH_RESEARCH_MAX_SOURCES` | `12` | Sources kept for the brief |
| `JOSEPH_RESEARCH_MAX_CONTEXT_CHARS` | `12000` | Source context sent to the model |
| `JOSEPH_AGENT_ENABLED` | `true` | Offer opt-in agent mode |
| `JOSEPH_AGENT_MAX_TOOL_ROUNDS` | `8` | Tool rounds allowed in agent mode |
| `JOSEPH_AGENT_ALLOW_DELETE` | `false` | Offer the `delete_file` tool |
| `JOSEPH_WORKSPACE_DIR` | `workspace` | Dedicated agent workspace |
| `JOSEPH_WORKSPACE_MAX_BYTES` | `20000000` | Total workspace quota |
| `JOSEPH_WORKSPACE_MAX_READ_BYTES` | `100000` | Maximum file read |
| `JOSEPH_WORKSPACE_MAX_WRITE_BYTES` | `200000` | Maximum file write |
| `JOSEPH_SANDBOX_BACKEND` | `auto` | `auto`, `bwrap`, `docker`, or `none` |
| `JOSEPH_SANDBOX_TIMEOUT_SECONDS` | `20` | Python execution timeout |
| `JOSEPH_SANDBOX_MEMORY_MB` | `512` | Python memory limit |
| `JOSEPH_SANDBOX_CPUS` | `1.0` | Docker CPU limit |
| `JOSEPH_SANDBOX_MAX_OUTPUT_BYTES` | `20000` | Combined stdout/stderr cap |
| `JOSEPH_SANDBOX_MAX_CODE_BYTES` | `50000` | Maximum Python source size |
| `JOSEPH_SANDBOX_IMAGE` | `python:3.12-slim` | Docker image used for Python |
| `JOSEPH_INTEGRATIONS_FILE` | `integrations.json` | Approved integration allowlist |
| `JOSEPH_INTEGRATIONS_TIMEOUT_SECONDS` | `15` | Integration request timeout |
| `JOSEPH_INTEGRATIONS_MAX_RESPONSE_BYTES` | `20000` | Integration response cap |
| `JOSEPH_INTEGRATIONS_MAX_BODY_BYTES` | `20000` | Integration request body cap |
| `JOSEPH_RATE_LIMIT_PER_MINUTE` | `60` | Per-IP API budget; `0` disables it |
| `JOSEPH_MAX_CONCURRENT_REQUESTS` | `16` | In-flight API requests before fast `503` |
| `JOSEPH_MAX_REQUEST_BYTES` | `3145728` | Maximum request body size (above the 2 MB upload cap) |
| `JOSEPH_REQUEST_TIMEOUT_SECONDS` | `120` | Provider timeout |
| `JOSEPH_CORS_ORIGINS` | localhost:3000 | Comma-separated browser origins |

Limits are held in memory per process. Multiple workers do not share rate
budgets.

## Security notes

This is still a development starter. Before exposing it to a network:

- Set `JOSEPH_ACCESS_PASSWORD` and a strong `JOSEPH_ADMIN_TOKEN`; terminate HTTPS
  in front of the app.
- The access code is a shared gate. Add real user accounts and stronger
  per-user isolation before handling sensitive data for multiple people.
- OCR and embedding are CPU-bound. The upload caps and OCR page limit bound one
  request, but a shared deployment still needs request timeouts and worker
  isolation.
- Terminate HTTPS in front of the app and restrict CORS to your real origins.
- Move rate limiting to a shared store if you run more than one process.
- Add audit logging, encrypted backups, and a documented recovery plan.
- Require explicit approval before consequential external actions.

Uploaded documents are untrusted input. The retrieval prompt tells the model to
treat excerpts as reference material rather than instructions, but that is a
mitigation, not a guarantee. Review documents before adding them, and keep the
server bound to `127.0.0.1` until authentication and authorization exist. Never
put the OpenAI key in browser code, and never commit a populated `.env` file.

Deep research sends its planned queries to the configured search providers, so
do not research secrets. Web and paper results are untrusted too: the brief
prompt labels them as data and asks the model to ignore instructions inside
them, but review cited material before acting on it. Research has no write
access; it cannot send messages, change files, or act on external systems.

Agent mode is opt-in per request and is the only part of JOSEPH that can change
files or call approved integrations. Keep `JOSEPH_WORKSPACE_DIR` dedicated to files
the agent may touch; never point it at your home directory, the repository, or
the database directory. Python execution is offered only when bubblewrap or
Docker passes the availability check. The sandbox has no network, no app
secrets, and only the workspace is writable, but Python can still modify or
remove workspace files. Review the workspace before and after a task. Do not
run the server as root, and keep Docker socket access limited to trusted users.
Approved integrations are operator decisions: every allowed method and path is
a permission you grant to the model. Start with read-only `GET` access, use
environment variables for tokens, and review `integrations.json` before use.

## Roadmap

- **Intelligent memory** — SQLite or PostgreSQL conversation memory, retention,
  document retrieval with saved citations, PDF text extraction, and OCR for
  scanned PDFs: done. A dedicated vector index: next.
- **Advanced intelligence** — a bounded read-only tool loop with a clock,
  calculator, knowledge search, web search, and academic search, plus a deep
  research workflow that plans queries, gathers sources, and writes a cited
  brief: done. Agent mode with a dedicated workspace, sandboxed Python, and
  operator-approved integrations: done. Approval workflows and richer
  integrations: next.
- **Knowledge** — local PDF/text retrieval with citations, Tavily or SearXNG
  web search, Semantic Scholar paper search, and SQLite or PostgreSQL storage:
  done. A dedicated vector index for very large collections: next.
- **Personal voice** — browser speech input/output with saved voice and rate
  settings: done. A dedicated voice model, wake word, and hands-free mode: next.
- **Desktop and mobile** — the web interface is responsive and installable as a
  Progressive Web App on desktop, Android, iPhone, and iPad, with a shareable
  download page: done. Native wrappers and account synchronization: next.
- **Production deployment** — monitoring, backups, and hardened operations: planned.
