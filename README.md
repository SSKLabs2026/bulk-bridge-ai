# Bulk Bridge AI

A web application helping electronics MSMEs in Mysuru (Hebbal, Hootagalli, Belagola) recover capital locked in surplus, slow-moving, dead, and EOL components.

## Tech Stack
- **Backend:** Python 3.13, FastAPI, Uvicorn, Pydantic
- **Database:** Dual-mode — **Supabase Postgres** (`psycopg[binary]`) when `DATABASE_URL` is set, or **local SQLite** (`bulk_bridge.db`) automatically when unset
- **Frontend:** Jinja2 + vanilla HTML/CSS/JS (dark navy/blue/cyan theme, zero Node build step, zero CDN dependencies)
- **AI Copy & Chat:** Backend-only LLM integration (`copilot.py`, defaults to `gemini-flash-lite-latest`) with full local SQLite rule-based fallback

## Modules
1. **Home** — Stuck Slow + Dead value, carrying cost (strictly on Slow + Dead stock), Recovery Pipeline (Projected / Listed / Quoted / Confirmed / Scrap Floor), Top 3 Actions with **Fix this**
2. **Inventory** — Stock Health (`Fast 0–90d`, `Slow 91–180d`, `Dead 181+d`), Cancellations & Design Changes, Reuse & E-Waste, Expiry & Stop-Production Radar, 7-column CSV upload/export
3. **Marketplace** — Surplus listings, price comparison vs. scrap floor, quotes & counter-offers, atomic direct buy, order status tracking (cancelling restores stock once)
4. **Suppliers** — Weighted reliability score (`60%` on-time, `25%` quality, `15%` delay) derived strictly from `supplier_deliveries`, PO logging, better-supplier suggestions
5. **Planning** — 3–6 month statistical demand forecasting, shortage & overstock alerts, surplus-first Procurement Advisor, full Action Center
6. **Ask AI** — Query-aware chat grounded in live DB slices across all 6 modules with explicit `actual` / `projected` / `quoted` / `confirmed` labels

## Quick Start (Local Setup)
```powershell
git clone https://github.com/SSKLabs2026/bulk-bridge-ai.git
cd bulk-bridge-ai
pip install -r requirements.txt
copy .env.example .env
python app.py
```
Open **http://127.0.0.1:8000**.

- Leave `DATABASE_URL` blank in `.env` for local development — `bulk_bridge.db` is created and seeded automatically with clearly marked `"Demo data"`.
- `GEMINI_API_KEY` is optional. Without it, Ask AI and Recovery Copilot fall back cleanly to local deterministic rules/templates.
- **Never commit `.env`, `backups/`, or `bulk_bridge.db`** (already listed in `.gitignore`).

## Demo & Company Logins
| Account | Email | Password | Cluster |
| :--- | :--- | :--- | :--- |
| Full Hub (Demo Judge) | `demo@bulkbridge.in` | `demo123` | All Clusters |
| Ananth EMS Pvt Ltd | `ananth@hebbal-ems.in` | `ananth123` | Hebbal |
| Kaveri Controls LLP | `kaveri@hootagalli-ctrl.in` | `kaveri123` | Hootagalli |
| Mysore AutoSense | `autosense@belagola.in` | `auto123` | Belagola |
| Chamundi Embedded | `chamundi@hootagalli.in` | `chamundi123` | Hootagalli |
| Belagola Drives | `drives@belagola.in` | `drives123` | Belagola |

## Team Workflow (Avoid Merge Conflicts)
Read `AGENTS.md`, `docs/STATE.md`, and `docs/SCHEMA.md` before changing code.

1. Always work on your own branch (never push directly to `main`):
   ```powershell
   git pull origin main
   git checkout -b yourname/short-feature
   ```
2. Run tests before pushing:
   ```powershell
   pytest -q
   ```
3. Push & open a **Pull Request** on GitHub for review:
   ```powershell
   git add .
   git commit -m "Describe your change"
   git push -u origin yourname/short-feature
   ```

### Suggested Module Ownership
- **Lead / Integration:** `app.py`, `db.py`, Supabase & Vercel deployment, PR reviews
- **UI & Charts:** `static/styles.css`, `static/charts.js`, `templates/index.html`
- **Core Logic & Features:** `logic.py`, `static/pages.js`, `tests/test_app.py`
- **AI & Copilot:** `copilot.py`, `static/ai_chat.js`, `static/copilot.js`

## Deployment (Supabase + Vercel)
- Configured via `vercel.json` (native FastAPI on Fluid Compute, region `bom1` Mumbai, colocated with Supabase `ap-south-1`).
- Set `DATABASE_URL` (Supabase Transaction Pooler URI, port `6543`) and `GEMINI_API_KEY` in Vercel **Project Settings → Environment Variables**.
- Check `GET /api/health` after deploying — `"database"` should return `"postgres"`.

## Key Rules
- Keep core math deterministic in `logic.py`; LLMs only write copy and answer grounded questions.
- Format all currency in INR (`₹`) with `en-IN` grouping.
- Escape all dynamic HTML strings with `escapeHtml()`.
- Update `docs/STATE.md` and `docs/SCHEMA.md` after every milestone.
