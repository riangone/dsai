# AGENTS.md

## Critical Integration Fact

This app does **not** use the OpenAI SDK directly. It wraps calls through the `opencode` CLI:
- `app/services/opencode_client.py` starts a local `opencode serve` server on port 18080 at app startup
- All AI calls go through `httpx` to `http://127.0.0.1:18080/session/{id}/message`
- Model ID: `big-pickle`, Provider ID: `opencode`
- The server is started/stopped automatically via the FastAPI lifespan handler in `app/main.py:93-111`

## Path Prefix

FastAPI is mounted with `root_path="/dsai"` (`app/main.py:114-120`). Caddy strips `/dsai` before routing.
- Templates must use `{{ base_path }}` (set in `app/main.py:29`), never hardcoded paths
- `base_path` comes from `APP_BASE_PATH` env var (default `/dsai`, see `app/config.py:19`)

## Database

- SQLite (dev) or PostgreSQL (prod) via async SQLAlchemy, no Alembic migrations
- Tables created via `Base.metadata.create_all` in lifespan startup (`app/main.py:98-100`)
- Seed data (`seeds/vehicles.json`, stores in `app/main.py:75-79`) loaded at startup if tables empty
- SQLite is configured with WAL journal mode + NORMAL synchronous (`app/database.py:22-27`)

## Commands

```bash
# Service management (systemd)
sudo systemctl start dsai
sudo systemctl stop dsai
sudo systemctl restart dsai

# Local dev
uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload

# Inspect DB
python check_db.py
```

No test suite configured. No `pyproject.toml` — uses `requirements.txt`.

## Architecture Notes

- Session state (conversation + user profile) lives in `Session` DB row as JSON columns
- HTMX frontend: chat POSTs to `/api/chat`, AI returns `HX-Trigger: refreshCanvas` header to swap main panel
- AI has 4 function-calling tools: `update_profile`, `recommend_vehicles`, `simulate_payment`, `create_appointment`
- `recommend_vehicles` delegates to `app/services/recommendation.py` which scores all DB vehicles against stored profile
