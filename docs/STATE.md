# Project State — Bulk Bridge AI

Last updated: v2.0 (Data Intelligence, Normalized Schema, Ledger & Route Security)

## Feature Status
- [x] **Backup** — Pre-change snapshot saved to `backups/pre_di_backup_20261226/` (`.env` excluded).
- [x] **Normalized 22-Table Schema (`db.py`)** — Additive migrations preserve all existing rows; added `companies`, `parts_catalog`, `projects`, `bom_items`, `purchase_orders`, `stock_transactions`, `app_settings`, `company_action_states`, plus foreign-key and scoping columns.
- [x] **Data Integrity & Reconciliations** — Zero orphan companies; `suppliers` scores derive strictly from `supplier_deliveries` (`recompute_supplier_aggregates`); `stock_transactions` `SUM(qty_delta)` reconciles with `inventory_items.quantity` across create/edit/list/sale/cancel; carrying cost (`annual_carrying_rate` from `app_settings`) applies strictly to Slow + Dead stock.
- [x] **Route Security & Multi-Company Isolation (`app.py`)** — All 17 previously unguarded routes now require `Depends(require_user)` (`401`) and enforce ownership checks (`403`); direct buy and quote routes force `buyer_company` for company logins and block self-buy/self-quote (`400`).
- [x] **Dynamic UI Wiring (`templates/index.html`, `static/app.js`, `static/charts.js`, `static/pages.js`)** — Dark navy/blue/cyan UI preserved intact; dynamic rates from `app_settings`, dynamic Spotlight card, dynamic cluster comparison, real monthly confirmed sales history, supplier `<datalist>`, and company-defaulted modal inputs.
- [x] **Query-Aware Ask AI (`copilot.py`)** — `retrieve_relevant_context()` selects relevant DB slices across all 6 modules (`inventory_items`, `stock_transactions`, `marketplace_listings`, `marketplace_orders`, `marketplace_quotes`, `suppliers`, `supplier_deliveries`, `purchase_orders`, `projects`, `change_events`, `monthly_usage`, `procurement_plans`, `reuse_playbook`, `radar_alerts`), labels `actual` / `projected` / `quoted` / `confirmed` financials explicitly, and returns `data_sources`.
- [x] **Recovery Copilot, CSV Upload & Logins** — Backend LLM (`gemini-flash-lite-latest` via gitignored `.env`) with template fallback; 5 unique Mysuru manufacturers + 1 full-access Demo ID (`demo@bulkbridge.in`). Sample rows labeled `"Demo data"`.

## Optional Env Vars for LLM Copy
- `LLM_API_KEY` (or `GEMINI_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`)
- `LLM_PROVIDER` (`gemini` | `openai` | `anthropic`, auto-detected when omitted)
- `LLM_MODEL` (optional override; Gemini defaults to `gemini-flash-lite-latest`)
