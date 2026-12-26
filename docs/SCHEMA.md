# Schema & API Contract — Bulk Bridge AI v2.1 (Dual SQLite + Supabase Postgres)

## Database Backends
- **Supabase Postgres (`efvmikhupguoppkparwh`, `ap-south-1` Mumbai):** enabled whenever `DATABASE_URL` is set (`psycopg[binary]>=3.2.0`, `prepare_threshold=None`, TLS `sslmode=require`). All 22 tables in `public` have RLS enabled with `anon`/`authenticated` privileges revoked (server-side backend access only).
- **Local SQLite (`bulk_bridge.db`):** automatic fallback when `DATABASE_URL` is unset or when tests pass an explicit `db_path`.

## Tables — 22 Normalized Tables
1. `inventory_items` — stock batches + `is_demo`, `purchase_date`, `last_used_date`, `stop_production_date`, `shelf_life_date`, `eol_date`, `unit_weight_grams`, `lead_time_days`, `min_buffer_days`, `radar_decision`, `reuse_notes`, `company_id`, `supplier_id`.
2. `marketplace_listings` — surplus listings + `is_demo`, `status` (`Active|Paused|Sold|Cancelled`), `updated_at`.
3. `marketplace_orders` — confirmed/tracked orders + `status` (`Requested|Confirmed|Dispatched|Delivered|Cancelled`), `order_type`, `stock_deducted`, `notes`, `is_demo`, `updated_at`.
4. `marketplace_quotes` — quote requests & counter-offers (`Requested|Countered|Accepted|Rejected|Cancelled`).
5. `suppliers` — supplier directory whose aggregates (`total_orders`, `on_time_orders`, `defect_rate_pct`, `avg_delay_days`) are strictly recomputed from `supplier_deliveries` via `recompute_supplier_aggregates()`.
6. `supplier_deliveries` — PO delivery logs linked via `po_id` and `part_code`.
7. `monthly_usage` — `(part_code, month, qty_used, is_demo, company_name)` history powering 3–6 mo statistical forecasts.
8. `change_events` — `Order Cancelled` / `Design Change` logs scoped by `company_name` and linked to `projects`.
9. `procurement_plans` — saved draft POs & surplus-first purchase plans scoped by `company_name`.
10. `action_states` — legacy global Action Center states (fallback for Demo view only).
11. `company_action_states` — `(company_name, action_key, status, updated_at)` isolated Action Center states per login.
12. `notifications` — unread/read event feed scoped by `company_name` (`'ALL'` visible to hub/shared).
13. `ai_chat_messages` — persisted Ask AI conversation scoped by `company_name`.
14. `users` — 5 unique Mysuru electronics manufacturers + 1 full-access Demo ID (`PBKDF2-SHA256`, random salt).
15. `sessions` — server-side opaque session tokens (`bb_session` `HttpOnly` cookie).
16. `companies` — master directory of all login manufacturers, partners, and buyers (eliminates orphan company names).
17. `parts_catalog` — master component metadata (`part_code`, `category`, `unit_weight_grams`, `default_unit_cost`, `lifecycle_status`, `stop_production_date`, `shelf_life_days`).
18. `projects` — project header records (`project_name`, `company_name`, `status`: `Active|Revised|Cancelled`).
19. `bom_items` — bill-of-materials links `(project_id, part_code, qty_per_unit, total_required_qty, status)`.
20. `purchase_orders` — historical and newly logged POs linked to `suppliers` and `supplier_deliveries`.
21. `stock_transactions` — immutable stock ledger (`PURCHASE`, `CONSUMPTION`, `LISTED`, `SALE`, `CANCEL_RESTORE`, `ADJUSTMENT`, `DELIVERY`). `SUM(qty_delta)` reconciles with `inventory_items.quantity`.
22. `app_settings` — DB-backed rates (`annual_carrying_rate` = `0.20`, `scrap_recovery_rate` = `0.25`).

## Key Security & Ownership Rules
- **All `/api/*` write and private read routes** enforce `Depends(require_user)` (`401` when unauthenticated).
- Cross-company writes return **`403 Forbidden`** (inventory, listings, quotes, orders, change events, radar decisions, procurement plans, bulk project listing).
- `buy_marketplace_listing` and `create_quote` force `buyer_company = user["company_name"]` for `role == "company"` and return **`400`** on self-buy or self-quote.
- `company_action_states`, `notifications`, `change_events`, `procurement_plans`, `monthly_usage`, `purchase_orders`, `stock_transactions`, and `ai_chat_messages` are company-scoped (`role == "demo"` sees full hub).

## Key REST Endpoints
- Auth: `GET /api/auth/demo-accounts`, `GET /api/auth/me`, `POST /api/auth/login`, `POST /api/auth/logout`
- Core: `GET /`, `GET /api/health`, `GET /api/bootstrap?horizon=3..6` (returns `settings`, `companies`, `clusters`, `capital_recovery_history`, `purchase_orders`, `stock_transactions`, plus all module arrays), `GET /api/search?q=...`
- Inventory: `POST /api/inventory`, `PUT /api/inventory/{id}`, `DELETE /api/inventory/{id}`, `POST /api/inventory/{id}/list`, `GET /api/inventory/export.csv`, `POST /api/inventory/import-csv`
- Marketplace: `POST /api/listings`, `PUT /api/listings/{id}`, `POST /api/marketplace/{id}/buy`, `POST /api/quotes`, `POST /api/quotes/{id}/counter`, `POST /api/quotes/{id}/respond`, `PATCH /api/orders/{id}/status`
- Cancellations: `POST /api/changes`, `POST /api/changes/{id}/resolve`, `POST /api/projects/list-all`
- Radar: `PATCH /api/inventory/{id}/radar-action`
- Suppliers: `POST /api/suppliers`, `PUT /api/suppliers/{id}`, `POST /api/suppliers/{id}/deliveries` (auto-creates linked PO & calls `recompute_supplier_aggregates`)
- Forecasting: `GET /api/forecasts?horizon=3..6`, `POST /api/usage`, `POST /api/usage/import-csv`
- Procurement: `POST /api/procurement/plans`, `PATCH /api/procurement/plans/{id}`
- Copilot & Ask AI: `POST /api/copilot/draft`, `POST /api/copilot/publish`, `GET /api/ai/chat`, `POST /api/ai/chat` (returns `data_sources`), `DELETE /api/ai/chat`
- Action Center & Notifications: `POST /api/actions/{action_key}/status`, `POST /api/notifications/read-all`
