# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

CARiA (カーリア) is an AI-powered car purchase concierge web app. FastAPI backend with HTMX frontend (no SPA framework). AI conversations guide users through vehicle profiling → recommendations → loan simulation → test drive booking. UI and AI persona are Japanese-language.

Deployed at `ai.0101.click/dsai`, running on port 8002, behind a Caddy reverse proxy at path `/dsai`.

## Commands

```bash
# Start / stop / restart the service
bash start.sh
bash stop.sh
bash restart.sh

# Run locally (development)
uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload

# Inspect the SQLite database
python check_db.py
```

No test suite is currently configured.

## Architecture

### Request Flow

1. User visits `/` → session cookie set, main UI rendered via Jinja2
2. User selects a theme card or types in chat → HTMX `hx-post="/api/chat"` fires
3. `routers/chat.py` calls `services/ai_agent.py`, which calls the OpenAI API with function calling
4. Tool calls execute synchronously inside the agent and mutate the DB session
5. AI returns `HX-Trigger: refreshCanvas` header → HTMX GETs `/api/render/canvas` to swap the main panel
6. Canvas renders one of: welcome / vehicle cards / simulation results / appointment form

### Key Architectural Decisions

**Root path offset**: FastAPI is mounted with `root_path="/dsai"` and Caddy strips the `/dsai` prefix before routing. Templates use a `base_path` context variable for all HTMX endpoint hrefs — always use `{{ base_path }}` in templates, not hardcoded paths.

**Session state**: All conversation history and user profile live in the `Session` DB row (JSON columns). No external cache; the session cookie UUID is the lookup key.

**AI tools** (`ai_agent.py`): The agent has four function-calling tools — `update_profile`, `recommend_vehicles`, `simulate_payment`, `create_appointment`. `recommend_vehicles` delegates to `services/recommendation.py`, which scores all vehicles from the DB against the stored profile.

**DB startup**: Tables are created via SQLAlchemy metadata on app lifespan startup (not Alembic migrations). Seed data from `seeds/vehicles.json` is loaded at startup if the vehicles table is empty.

**OpenAI integration note**: `ai_agent.py` wraps calls through the `opencode` CLI rather than using the OpenAI SDK directly. Responses are wrapped in mock objects to maintain interface compatibility.

### Directory Map

```
app/
  main.py          # App init, lifespan, router registration
  config.py        # pydantic-settings environment config
  database.py      # Async SQLAlchemy engine + session factory
  models.py        # ORM: Vehicle, Session, Recommendation, Appointment, Store
  schemas.py       # Pydantic request/response schemas
  routers/         # One file per feature area (chat, sessions, vehicles, simulation, appointments)
  services/
    ai_agent.py    # OpenAI function-calling orchestration
    recommendation.py  # Vehicle scoring algorithm
  templates/       # Jinja2; base.html + index.html + partials/
seeds/vehicles.json  # ~50-60 vehicles seeded at startup
docs/dsai-design.md  # Full design spec (Japanese)
```

## Environment Variables

See `.env.example`. Required at runtime:
- `OPENAI_API_KEY`
- `DATABASE_URL` (defaults to SQLite `dsai.db`)
- `APP_BASE_PATH` = `/dsai`
- `SECRET_KEY`
- SMTP vars for appointment email notifications

## Vehicle Recommendation Scoring

`services/recommendation.py` scores every vehicle against the session profile:
- Use-case bonuses: キャンプ → 4WD (+30), cargo > 400L (+20); ファミリー → minivan (+30), cargo > 500L (+20); 通勤 → fuel efficiency > 15 (+20), price < 3M¥ (+20)
- Priority bonuses: matches on 荷室/燃費/4WD/価格/安全/デザイン fields
- Returns top 3 sorted by score
