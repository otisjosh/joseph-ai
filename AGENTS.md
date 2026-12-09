# Repository guide

JOSEPH AI is a FastAPI application with a plain HTML/CSS/JS frontend. User
setup and configuration live in `README.md`.

## Commands

- Install: `pip install -r requirements-dev.txt`
- Test: `pytest`
- Lint and format: `ruff check app tests`, `ruff format app tests`
- Check the frontend: `node --check app/static/app.js`
- Run: `uvicorn app.main:app --reload --port 8000`

Three PostgreSQL tests skip unless `JOSEPH_TEST_DATABASE_URL` points at a
disposable database whose name contains `test`:

```bash
JOSEPH_TEST_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/joseph_test pytest
```

OCR tests skip unless the `tesseract` binary is installed. CI installs
`tesseract-ocr` and runs a PostgreSQL service.

## Architecture

- `app/main.py` — routes, app factory, startup, and the static UI mount.
- `app/agent.py` — bounded tool loop for streaming and non-streaming chat.
- `app/providers.py` — OpenAI-compatible client for Ollama and OpenAI.
- `app/memory.py` — conversations and messages.
- `app/knowledge.py` — chunking, embeddings, retrieval, PDF extraction, and OCR.
- `app/db.py` — SQLite/PostgreSQL adapter; translates `?` placeholders for
  PostgreSQL and exposes `insert_id` for inserts.
- `app/tools.py` — read-only tools; `app/search.py` — web and academic search.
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
- The frontend is framework-free and lives in `app/static/`.
