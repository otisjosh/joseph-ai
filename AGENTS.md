# Repository guide

JOSEPH AI is a FastAPI application with a plain HTML/CSS/JS frontend. User
setup and configuration live in `README.md`.

## Commands

- Install: `pip install -r requirements-dev.txt`
- Test: `pytest`
- Lint and format: `ruff check app tests`, `ruff format app tests`
- Check the frontend: `for file in app/static/*.js; do node --check "$file"; done`
- Run: `uvicorn app.main:app --reload --port 8000`

Three PostgreSQL tests skip unless `JOSEPH_TEST_DATABASE_URL` points at a
disposable database whose name contains `test`:

```bash
JOSEPH_TEST_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/joseph_test pytest
```

OCR tests skip unless the `tesseract` binary is installed. Sandbox tests skip
unless `bubblewrap` works or Docker can reach the configured image; install
`bubblewrap` or run `docker pull python:3.12-slim`. CI installs
`tesseract-ocr` and `bubblewrap`, pulls the image, and runs a PostgreSQL service.

## Architecture

- `app/main.py` — routes, app factory, startup, and the static UI mount.
- `app/agent.py` — bounded tool loop for streaming and non-streaming chat.
- `app/providers.py` — OpenAI-compatible client for Ollama and OpenAI.
- `app/memory.py` — conversations and messages, scoped by browser owner.
- `app/preferences.py` — persisted memory policy (history depth, retention).
- `app/session.py` — anonymous `joseph_session` cookie and owner assignment.
- `app/access.py` — optional shared access-code gate and login/logout routes.
- `app/knowledge.py` — chunking, embeddings, retrieval, PDF extraction, and OCR.
- `app/db.py` — SQLite/PostgreSQL adapter; translates `?` placeholders for
  PostgreSQL and exposes `insert_id` for inserts.
- `app/tools.py` — read-only tools plus agent-mode tools; `app/search.py` — web
  and academic search.
- `app/workspace.py` — path-safe workspace files with size and symlink checks.
- `app/sandbox.py` — bubblewrap/Docker Python sandbox with no network and
  resource limits.
- `app/integrations.py` — operator-approved HTTP allowlist with server-side
  credentials.
- `app/research.py` — deep research workflow: query planning, source gathering,
  deduplication, and a cited brief streamed over SSE.
- `app/instructions.py` — system prompt and the live tool manifest.
- `tests/stub_provider.py` — local OpenAI-compatible HTTP server used by tests.
  Tests exercise real HTTP client paths; do not mock provider calls.

## Conventions

- Keep SQL portable between SQLite and PostgreSQL. Use `Database.insert_id`
  instead of `cursor.lastrowid` and avoid SQLite-only syntax outside the
  backend-specific schema strings.
- The default storage is SQLite at `JOSEPH_DATABASE_PATH`. Set
  `JOSEPH_DATABASE_URL` to switch both conversations and knowledge to
  PostgreSQL; tables are created on startup.
- OCR is bounded by `JOSEPH_OCR_MAX_PAGES`, `JOSEPH_OCR_DPI`, and
  `JOSEPH_OCR_LANGUAGE`. The upload and extracted-text limits still apply.
- Deep research is read-only. It plans queries with the model, searches web,
  academic, and knowledge sources, then streams a brief without tools. Keep the
  query, source, and context caps in place.
- Agent tools are only offered when a request sets `agent: true` and
  `JOSEPH_AGENT_ENABLED` is true. Normal chat must stay read-only.
- The workspace is the only writable area. Keep path resolution, symlink
  rejection, quotas, and per-file limits in place. Never point it at the app
  source, database, home directory, or repository root.
- Python execution fails closed. Do not replace the sandbox with a plain
  subprocess. Keep `--network none`/`--unshare-all`, read-only system mounts,
  dropped capabilities, and resource limits.
- Approved integrations are allowlists, not open proxies. Validate method and
  path, do not follow redirects, cap responses, and keep tokens server-side.
- The frontend is framework-free and lives in `app/static/`. It includes the
  workspace shell, login page, download/install page, PWA manifest, service
  worker, and icons. Keep the service worker network-first for app JS/CSS so a
  deploy does not leave stale UI.
- Every conversation and document API must use `_owner(request)` and pass it to
  storage. Do not add an owner-less conversation path.
- Keep `/health`, `/login`, `/download`, the manifest, the service worker, and
  `/static/` public in `app/access.py`; all other routes go through the gate.
- Admin routes must call `_require_admin`; prefer a configured
  `JOSEPH_ADMIN_TOKEN` over localhost-only access for hosted instances.
