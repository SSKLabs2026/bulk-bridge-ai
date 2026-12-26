# AGENTS.md — Bulk Bridge AI MVP

Shared context for OpenCode, Claude, Browser Gemini, and Antigravity. Read this + `docs/STATE.md` before changing code.

## Stack & Commands
- Python 3.13 + FastAPI + Uvicorn + SQLite + Jinja2 + vanilla HTML/CSS/JS (no Node build step, no CDN dependencies)
- Run server: `python app.py` → http://127.0.0.1:8000
- Run tests: `pytest -q`

## File Map
- `app.py` — FastAPI routes (`/` + `/api/*`) and Uvicorn entrypoint
- `db.py` — SQLite schema (`bulk_bridge.db`) and idempotent Mysore ESDM seed data
- `logic.py` — Deterministic formulas (Fast/Slow/Dead tags, depreciation, carry cost, sell-by date, supplier score)
- `templates/index.html` — Single-page dashboard shell with 5 tabs and 2 modals
- `static/styles.css` — Industrial teal light theme, responsive layout
- `static/app.js` — Client fetch/render/event logic (always escape dynamic strings via `escapeHtml`)
- `docs/SCHEMA.md` — SQLite tables and REST API contract
- `docs/STATE.md` — Current feature status and next step

## Working Rules
- Keep core math deterministic in `logic.py`; reserve LLM calls for later features (#1/#6/#8).
- Format all currency in Indian Rupees (`₹`) with `en-IN` grouping.
- Update `docs/STATE.md` and `docs/SCHEMA.md` after every working milestone.
- Work on one feature slice per fresh chat session.
