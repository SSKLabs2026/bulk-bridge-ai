"""Bulk Bridge AI — FastAPI server powering all 8 ESDM inventory modules."""

import json
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(env_path: Path) -> None:
    """Minimal stdlib .env loader so API keys stay in a local gitignored file."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and val and key not in os.environ:
            os.environ[key] = val


_load_dotenv(BASE_DIR / ".env")

import secrets
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from copilot import answer_inventory_chat, generate_copilot_copy, llm_status
from db import DEMO_ACCOUNTS, get_connection, init_db, is_postgres, recompute_supplier_aggregates, verify_password
from logic import (
    ANNUAL_CARRYING_RATE,
    SCRAP_RECOVERY_RATE,
    analyze_project_cancellations,
    attach_supplier_alternatives,
    build_action_center,
    build_dashboard_summary,
    build_procurement_advisor,
    build_reuse_suggestions,
    compute_capital_recovery_history,
    compute_demand_forecast,
    compute_supplier_score,
    enrich_inventory_item,
    evaluate_radar,
    find_matching_buyers,
    format_inr,
    inventory_to_csv,
    parse_inventory_csv,
    parse_usage_csv,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Bulk Bridge AI", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# --- Request Models ---

class InventoryCreate(BaseModel):
    part_code: str = Field(..., min_length=2, max_length=60)
    part_name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(..., min_length=2, max_length=60)
    company: str = Field(default="Ananth EMS Pvt Ltd", min_length=2, max_length=100)
    industrial_area: Literal["Hebbal", "Hootagalli", "Belagola"] = "Hebbal"
    supplier_name: str = Field(default="Mouser India", min_length=2, max_length=100)
    project_name: str = Field(default="General Stock", min_length=1, max_length=100)
    quantity: int = Field(..., ge=0, le=10_000_000)
    unit_price: float = Field(..., gt=0)
    days_idle: int = Field(default=0, ge=0, le=3650)
    lifecycle_status: Literal["Active", "NRND", "EOL"] = "Active"
    purchase_date: str | None = None
    last_used_date: str | None = None
    stop_production_date: str | None = None
    shelf_life_date: str | None = None
    eol_date: str | None = None
    unit_weight_grams: float | None = Field(default=None, gt=0)
    lead_time_days: int = Field(default=14, ge=1, le=180)
    min_buffer_days: int = Field(default=30, ge=7, le=180)


class InventoryUpdate(BaseModel):
    part_name: str | None = Field(default=None, min_length=2, max_length=120)
    category: str | None = Field(default=None, min_length=2, max_length=60)
    company: str | None = Field(default=None, min_length=2, max_length=100)
    industrial_area: Literal["Hebbal", "Hootagalli", "Belagola"] | None = None
    supplier_name: str | None = Field(default=None, min_length=2, max_length=100)
    project_name: str | None = Field(default=None, min_length=1, max_length=100)
    quantity: int | None = Field(default=None, ge=0, le=10_000_000)
    unit_price: float | None = Field(default=None, gt=0)
    days_idle: int | None = Field(default=None, ge=0, le=3650)
    lifecycle_status: Literal["Active", "NRND", "EOL"] | None = None
    purchase_date: str | None = None
    last_used_date: str | None = None
    stop_production_date: str | None = None
    shelf_life_date: str | None = None
    eol_date: str | None = None
    radar_decision: Literal["", "Sell", "Reuse", "Keep"] | None = None
    reuse_notes: str | None = Field(default=None, max_length=300)
    lead_time_days: int | None = Field(default=None, ge=1, le=180)


class CopilotDraftRequest(BaseModel):
    inventory_item_id: int
    action_key: str | None = None


class CopilotPublishRequest(BaseModel):
    inventory_item_id: int
    qty_to_list: int = Field(..., ge=1)
    ask_unit_price: float = Field(..., gt=0)
    draft_listing: str = Field(..., min_length=5, max_length=600)
    action_key: str | None = None


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=1, max_length=120)


class AiChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


SESSION_COOKIE = "bb_session"


def _public_user(row) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "company_name": row["company_name"],
        "industrial_area": row["industrial_area"],
        "sector": row["sector"],
        "role": row["role"],
        "display_name": row["display_name"],
        "is_demo": bool(row["is_demo"]),
    }


def get_current_user(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        return _public_user(row) if row else None
    finally:
        conn.close()


def require_user(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in first.")
    return user


def _assert_company_owner(user: dict, company_name: str) -> None:
    if user["role"] == "company" and company_name.lower() != user["company_name"].lower():
        raise HTTPException(status_code=403, detail="This item belongs to another company account.")


class ListOnMarketRequest(BaseModel):
    discount_pct: int | None = Field(default=None, ge=0, le=80)
    qty_to_list: int | None = Field(default=None, ge=1)
    condition_note: str = Field(default="Unused surplus stock", max_length=500)


class ListingCreate(BaseModel):
    inventory_item_id: int | None = None
    part_code: str = Field(..., min_length=2, max_length=60)
    part_name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(..., min_length=2, max_length=60)
    seller_company: str = Field(..., min_length=2, max_length=100)
    industrial_area: Literal["Hebbal", "Hootagalli", "Belagola"] = "Hebbal"
    qty_available: int = Field(..., ge=1, le=10_000_000)
    original_unit_price: float = Field(..., gt=0)
    ask_unit_price: float = Field(..., gt=0)
    condition_note: str = Field(default="Unused surplus stock", max_length=500)


class ListingUpdate(BaseModel):
    qty_available: int | None = Field(default=None, ge=0, le=10_000_000)
    ask_unit_price: float | None = Field(default=None, gt=0)
    condition_note: str | None = Field(default=None, max_length=120)
    status: Literal["Active", "Paused", "Sold", "Cancelled"] | None = None


class BuyListingRequest(BaseModel):
    buyer_company: str = Field(..., min_length=2, max_length=100)
    qty: int = Field(..., ge=1)
    notes: str = Field(default="", max_length=200)


class QuoteCreate(BaseModel):
    listing_id: int
    buyer_company: str = Field(..., min_length=2, max_length=100)
    qty: int = Field(..., ge=1)
    offered_unit_price: float = Field(..., gt=0)
    message: str = Field(default="", max_length=240)


class QuoteCounter(BaseModel):
    counter_unit_price: float = Field(..., gt=0)
    message: str = Field(default="", max_length=240)


class QuoteRespond(BaseModel):
    action: Literal["accept", "reject", "cancel"]


class OrderStatusUpdate(BaseModel):
    status: Literal["Requested", "Confirmed", "Dispatched", "Delivered", "Cancelled"]
    notes: str | None = Field(default=None, max_length=200)


class CsvImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=5)
    dry_run: bool = False


class ChangeEventCreate(BaseModel):
    event_type: Literal["Order Cancelled", "Design Change"]
    project_name: str = Field(..., min_length=2, max_length=100)
    reason: str = Field(..., min_length=3, max_length=240)
    affected_part_codes: str = Field(default="", max_length=300)
    replacement_part_code: str = Field(default="", max_length=60)
    notes: str = Field(default="", max_length=300)


class RadarActionUpdate(BaseModel):
    decision: Literal["Sell", "Reuse", "Keep"]
    shelf_life_date: str | None = None
    eol_date: str | None = None


class SupplierCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    city: str = Field(..., min_length=2, max_length=80)
    categories: str = Field(default="Microcontroller,Sensor", max_length=200)
    lead_time_days: int = Field(default=10, ge=1, le=180)
    total_orders: int = Field(default=10, ge=1)
    on_time_orders: int = Field(default=9, ge=0)
    defect_rate_pct: float = Field(default=1.0, ge=0, le=100)
    avg_delay_days: float = Field(default=1.5, ge=0, le=120)
    contact_email: str = Field(default="", max_length=120)


class SupplierUpdate(BaseModel):
    city: str | None = Field(default=None, min_length=2, max_length=80)
    categories: str | None = Field(default=None, max_length=200)
    lead_time_days: int | None = Field(default=None, ge=1, le=180)
    contact_email: str | None = Field(default=None, max_length=120)


class DeliveryCreate(BaseModel):
    po_ref: str = Field(..., min_length=2, max_length=60)
    expected_date: str
    delivered_date: str
    qty_ordered: int = Field(..., ge=1)
    qty_defective: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=200)


class UsageUpsert(BaseModel):
    part_code: str = Field(..., min_length=2, max_length=60)
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    qty_used: int = Field(..., ge=0)


class ProcurementPlanCreate(BaseModel):
    part_code: str = Field(..., min_length=2, max_length=60)
    source_type: Literal["Marketplace Surplus", "Internal / Listed Surplus", "Supplier PO"]
    source_name: str = Field(..., min_length=2, max_length=120)
    qty: int = Field(..., ge=1)
    est_unit_price: float = Field(..., gt=0)
    est_savings: float = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=240)


class ProcurementPlanStatus(BaseModel):
    status: Literal["Draft", "Approved", "Ordered", "Cancelled"]


class ActionStatusPayload(BaseModel):
    status: Literal["open", "dismissed", "resolved"]


# --- Helpers ---

def _get_settings(conn) -> dict[str, float]:
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    raw = {r["key"]: r["value"] for r in rows}
    try:
        carrying = float(raw.get("annual_carrying_rate", ANNUAL_CARRYING_RATE))
    except ValueError:
        carrying = ANNUAL_CARRYING_RATE
    try:
        scrap = float(raw.get("scrap_recovery_rate", SCRAP_RECOVERY_RATE))
    except ValueError:
        scrap = SCRAP_RECOVERY_RATE
    return {
        "annual_carrying_rate": max(0.0, min(1.0, carrying)),
        "scrap_recovery_rate": max(0.0, min(1.0, scrap)),
    }


def _scope_name(user: dict | None) -> str:
    return user["company_name"] if (user and user.get("role") == "company") else "ALL"


def _assert_scoped_record_owner(user: dict, record_company: str | None) -> None:
    if user["role"] == "company":
        rec = (record_company or "ALL").strip()
        if rec == "ALL" or rec.lower() != user["company_name"].lower():
            raise HTTPException(status_code=403, detail="This record belongs to another company or hub scope.")


def _ensure_company_row(conn, name: str, area: str = "Hebbal", company_type: str = "partner") -> int | None:
    clean = (name or "").strip()
    if not clean:
        return None
    conn.execute(
        "INSERT OR IGNORE INTO companies (name, industrial_area, sector, company_type, is_demo) VALUES (?, ?, 'Electronics MSME', ?, 0)",
        (clean, area or "Hebbal", company_type),
    )
    row = conn.execute("SELECT id FROM companies WHERE name = ?", (clean,)).fetchone()
    return int(row["id"]) if row else None


def _ensure_supplier_id(conn, name: str) -> int | None:
    clean = (name or "").strip()
    if not clean:
        return None
    row = conn.execute("SELECT id FROM suppliers WHERE lower(name) = ?", (clean.lower(),)).fetchone()
    return int(row["id"]) if row else None


def _log_stock_tx(
    conn,
    inventory_item_id: int | None,
    part_code: str,
    company_name: str,
    tx_type: str,
    qty_delta: int,
    unit_price: float,
    ref_type: str,
    ref_id: str,
    notes: str = "",
    event_date: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO stock_transactions (
            inventory_item_id, part_code, company_name, tx_type, qty_delta,
            unit_price, total_value, ref_type, ref_id, event_date, notes, is_demo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            inventory_item_id,
            part_code.strip().upper(),
            company_name.strip(),
            tx_type,
            int(qty_delta),
            round(float(unit_price), 2),
            round(abs(int(qty_delta)) * float(unit_price), 2),
            ref_type,
            str(ref_id),
            (event_date or date.today().isoformat())[:10],
            notes.strip(),
        ),
    )


def _sync_catalog_and_project(conn, item: dict) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO parts_catalog (
            part_code, part_name, category, unit_weight_grams, default_unit_cost,
            lifecycle_status, stop_production_date, shelf_life_days, is_demo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 365, 0)
        """,
        (
            item["part_code"], item["part_name"], item["category"],
            float(item.get("unit_weight_grams") or 4.0), float(item["unit_price"]),
            item.get("lifecycle_status") or "Active",
            item.get("stop_production_date") or item.get("eol_date"),
        ),
    )
    proj_name = (item.get("project_name") or "General Stock").strip()
    conn.execute(
        "INSERT OR IGNORE INTO projects (project_name, company_name, status, is_demo) VALUES (?, ?, 'Active', 0)",
        (proj_name, item["company"]),
    )
    proj_row = conn.execute("SELECT id FROM projects WHERE project_name = ?", (proj_name,)).fetchone()
    if proj_row:
        conn.execute(
            """
            INSERT INTO bom_items (project_id, part_code, qty_per_unit, total_required_qty, status, is_demo)
            VALUES (?, ?, 1, ?, 'Active', 0)
            ON CONFLICT(project_id, part_code) DO UPDATE SET total_required_qty = excluded.total_required_qty
            """,
            (proj_row["id"], item["part_code"], int(item["quantity"])),
        )


def _notify(conn, severity: str, title: str, message: str, target_page: str = "overview", company_name: str = "ALL") -> None:
    conn.execute(
        "INSERT INTO notifications (severity, title, message, target_page, is_read, company_name) VALUES (?, ?, ?, ?, 0, ?)",
        (severity, title, message, target_page, company_name or "ALL"),
    )


def _execute_sale(conn, listing_id: int, buyer_company: str, qty: int, unit_price: float, order_type: str, notes: str = "") -> dict:
    """Atomically deduct listing + linked inventory stock and log order + ledger + notification."""
    row = conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Listing not found")
    if row["status"] != "Active" or row["qty_available"] <= 0:
        raise HTTPException(status_code=400, detail="Listing is no longer active")
    if buyer_company.strip().lower() == row["seller_company"].strip().lower():
        raise HTTPException(status_code=400, detail="You cannot buy from your own company listing.")
    if qty > row["qty_available"]:
        raise HTTPException(status_code=400, detail=f"Only {row['qty_available']} units available in this listing")

    cur = conn.execute(
        """
        UPDATE marketplace_listings
        SET qty_available = qty_available - ?,
            status = CASE WHEN qty_available - ? = 0 THEN 'Sold' ELSE 'Active' END,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND status = 'Active' AND qty_available >= ?
        """,
        (qty, qty, listing_id, qty),
    )
    if cur.rowcount == 0:
        raise HTTPException(status_code=409, detail="Insufficient listing stock (concurrent update)")

    # Sync linked inventory batch quantity atomically
    if row["inventory_item_id"]:
        conn.execute(
            "UPDATE inventory_items SET quantity = MAX(0, quantity - ?) WHERE id = ?",
            (qty, row["inventory_item_id"]),
        )
        still_active = conn.execute(
            "SELECT COUNT(*) FROM marketplace_listings WHERE inventory_item_id = ? AND status = 'Active' AND qty_available > 0",
            (row["inventory_item_id"],),
        ).fetchone()[0]
        if still_active == 0:
            conn.execute("UPDATE inventory_items SET listed_on_market = 0 WHERE id = ?", (row["inventory_item_id"],))

    _ensure_company_row(conn, buyer_company, "Hebbal", "buyer")
    total = round(qty * unit_price, 2)
    ord_cur = conn.execute(
        """
        INSERT INTO marketplace_orders (
            listing_id, buyer_company, qty, unit_price, original_unit_price,
            total_amount, status, order_type, stock_deducted, is_demo, notes, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'Confirmed', ?, 1, 0, ?, CURRENT_TIMESTAMP)
        """,
        (listing_id, buyer_company.strip(), qty, unit_price, row["original_unit_price"], total, order_type, notes.strip()),
    )
    order_id = ord_cur.lastrowid
    _log_stock_tx(
        conn,
        row["inventory_item_id"],
        row["part_code"],
        row["seller_company"],
        "SALE",
        -qty,
        unit_price,
        "marketplace_order",
        str(order_id),
        f"Sold to {buyer_company.strip()} ({order_type})",
    )
    savings = max(0.0, qty * (row["original_unit_price"] - unit_price))
    _notify(
        conn,
        "success",
        f"Sale confirmed: {row['part_code']}",
        f"{buyer_company.strip()} bought {qty} u for {format_inr(total)} (buyer saved {format_inr(savings)}). Stock updated.",
        "marketplace",
        company_name=row["seller_company"],
    )
    if buyer_company.strip().lower() != row["seller_company"].strip().lower():
        _notify(
            conn,
            "success",
            f"Order confirmed: {row['part_code']}",
            f"Purchased {qty} u from {row['seller_company']} for {format_inr(total)}.",
            "marketplace",
            company_name=buyer_company.strip(),
        )
    return dict(conn.execute("SELECT * FROM marketplace_orders WHERE id = ?", (order_id,)).fetchone())


def _active_listed_map(conn) -> dict[int, int]:
    rows = conn.execute(
        """
        SELECT inventory_item_id, COALESCE(SUM(qty_available), 0) AS qty
        FROM marketplace_listings
        WHERE inventory_item_id IS NOT NULL AND status = 'Active' AND qty_available > 0
        GROUP BY inventory_item_id
        """
    ).fetchall()
    return {r["inventory_item_id"]: int(r["qty"]) for r in rows}


def _fetch_all_data(horizon: int = 6, user: dict | None = None):
    conn = get_connection()
    try:
        company_scope = user["company_name"] if (user and user.get("role") == "company") else None
        scope = _scope_name(user)
        settings = _get_settings(conn)
        carrying_rate = settings["annual_carrying_rate"]
        scrap_rate = settings["scrap_recovery_rate"]
        listed_map = _active_listed_map(conn)

        all_inv_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM inventory_items ORDER BY days_idle DESC, id DESC").fetchall()
        ]
        all_inventory = [
            enrich_inventory_item(
                row,
                active_listed_qty=listed_map.get(row["id"], 0),
                carrying_rate=carrying_rate,
                scrap_rate=scrap_rate,
            )
            for row in all_inv_rows
        ]
        inventory = (
            [i for i in all_inventory if i["company"].lower() == company_scope.lower()]
            if company_scope
            else all_inventory
        )
        company_part_codes = {i["part_code"] for i in inventory}

        listings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM marketplace_listings ORDER BY CASE WHEN status='Active' THEN 0 WHEN status='Paused' THEN 1 ELSE 2 END, id DESC"
            ).fetchall()
        ]
        for row in listings:
            discount = round((1.0 - row["ask_unit_price"] / row["original_unit_price"]) * 100, 1)
            row["discount_pct"] = max(0.0, discount)
            row["listing_value"] = round(row["qty_available"] * row["ask_unit_price"], 2)
            row["scrap_floor_unit"] = round(row["original_unit_price"] * scrap_rate, 2)
            row["gain_over_scrap"] = round(max(0.0, (row["ask_unit_price"] - row["scrap_floor_unit"]) * row["qty_available"]), 2)
            row["is_own_listing"] = bool(company_scope and row["seller_company"].lower() == company_scope.lower())

        all_orders = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.*, l.part_code, l.part_name, l.seller_company, l.industrial_area
                FROM marketplace_orders o
                JOIN marketplace_listings l ON l.id = o.listing_id
                ORDER BY o.id DESC
                """
            ).fetchall()
        ]
        orders = (
            [o for o in all_orders if company_scope.lower() in (o["buyer_company"].lower(), o["seller_company"].lower())]
            if company_scope
            else all_orders
        )

        all_quotes = [
            dict(r)
            for r in conn.execute(
                """
                SELECT q.*, l.part_code, l.part_name, l.seller_company, l.ask_unit_price, l.original_unit_price, l.qty_available
                FROM marketplace_quotes q
                JOIN marketplace_listings l ON l.id = q.listing_id
                ORDER BY CASE WHEN q.status IN ('Requested','Countered') THEN 0 ELSE 1 END, q.id DESC
                """
            ).fetchall()
        ]
        quotes = (
            [q for q in all_quotes if company_scope.lower() in (q["buyer_company"].lower(), q["seller_company"].lower())]
            if company_scope
            else all_quotes
        )

        deliv_by_sup: dict[int, list[dict]] = {}
        for d in conn.execute("SELECT * FROM supplier_deliveries ORDER BY delivered_date DESC, id DESC").fetchall():
            deliv_by_sup.setdefault(d["supplier_id"], []).append(dict(d))

        suppliers = attach_supplier_alternatives(
            [
                compute_supplier_score(dict(r), deliveries=deliv_by_sup.get(r["id"], [])[:6])
                for r in conn.execute("SELECT * FROM suppliers ORDER BY name ASC").fetchall()
            ]
        )

        all_usage_rows = [dict(r) for r in conn.execute("SELECT * FROM monthly_usage ORDER BY month ASC").fetchall()]
        usage_by_part: dict[str, list[dict]] = {}
        for u in all_usage_rows:
            u_comp = (u.get("company_name") or "ALL").strip()
            if company_scope and u_comp != "ALL" and u_comp.lower() != company_scope.lower() and u["part_code"] not in company_part_codes:
                continue
            usage_by_part.setdefault(u["part_code"], []).append(u)

        forecasts = [
            compute_demand_forecast(item, usage_by_part.get(item["part_code"], []), horizon_months=horizon)
            for item in inventory
        ]

        if company_scope:
            change_events = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM change_events WHERE lower(company_name) = ? OR company_name = 'ALL' ORDER BY id DESC",
                    (company_scope.lower(),),
                ).fetchall()
            ]
            procurement_plans = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM procurement_plans WHERE lower(company_name) = ? OR company_name = 'ALL' ORDER BY id DESC",
                    (company_scope.lower(),),
                ).fetchall()
            ]
            purchase_orders = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT po.*, s.name AS supplier_name
                    FROM purchase_orders po
                    JOIN suppliers s ON s.id = po.supplier_id
                    WHERE lower(po.company_name) = ?
                    ORDER BY po.expected_date DESC, po.id DESC LIMIT 50
                    """,
                    (company_scope.lower(),),
                ).fetchall()
            ]
            stock_transactions = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM stock_transactions WHERE lower(company_name) = ? ORDER BY event_date DESC, id DESC LIMIT 50",
                    (company_scope.lower(),),
                ).fetchall()
            ]
            notifications = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notifications WHERE lower(company_name) = ? OR company_name = 'ALL' ORDER BY id DESC LIMIT 30",
                    (company_scope.lower(),),
                ).fetchall()
            ]
            action_states = {
                r["action_key"]: r["status"]
                for r in conn.execute(
                    "SELECT action_key, status FROM company_action_states WHERE lower(company_name) = ?",
                    (company_scope.lower(),),
                ).fetchall()
            }
        else:
            change_events = [dict(r) for r in conn.execute("SELECT * FROM change_events ORDER BY id DESC").fetchall()]
            procurement_plans = [dict(r) for r in conn.execute("SELECT * FROM procurement_plans ORDER BY id DESC").fetchall()]
            purchase_orders = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT po.*, s.name AS supplier_name
                    FROM purchase_orders po
                    JOIN suppliers s ON s.id = po.supplier_id
                    ORDER BY po.expected_date DESC, po.id DESC LIMIT 60
                    """
                ).fetchall()
            ]
            stock_transactions = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM stock_transactions ORDER BY event_date DESC, id DESC LIMIT 60"
                ).fetchall()
            ]
            notifications = [dict(r) for r in conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 30").fetchall()]
            action_states = {r["action_key"]: r["status"] for r in conn.execute("SELECT action_key, status FROM action_states").fetchall()}
            action_states.update(
                {
                    r["action_key"]: r["status"]
                    for r in conn.execute("SELECT action_key, status FROM company_action_states WHERE company_name = 'ALL'").fetchall()
                }
            )

        companies = [
            dict(r)
            for r in conn.execute("SELECT id, name, industrial_area, sector, company_type, has_login, is_demo FROM companies ORDER BY name ASC").fetchall()
        ]
        clusters = sorted({i["industrial_area"] for i in all_inventory if i.get("industrial_area")}) or ["Hebbal", "Hootagalli", "Belagola"]

        projects = analyze_project_cancellations(inventory, listings, change_events)
        radar_items = evaluate_radar(inventory)
        procurement = build_procurement_advisor(inventory, forecasts, listings, suppliers)
        reuse = build_reuse_suggestions(inventory, scrap_rate=scrap_rate)
        actions = build_action_center(inventory, radar_items, forecasts, quotes, suppliers, action_states, scrap_rate=scrap_rate)
        summary = build_dashboard_summary(
            inventory,
            listings,
            orders,
            quotes=quotes,
            radar_items=radar_items,
            reuse_summary=reuse["summary"],
            carrying_rate=carrying_rate,
            scrap_rate=scrap_rate,
        )
        capital_recovery_history = compute_capital_recovery_history(orders, stock_transactions)

        # Category breakdown for Overview chart
        cat_totals: dict[str, float] = {}
        for item in inventory:
            cat_totals[item["category"]] = round(cat_totals.get(item["category"], 0.0) + item["original_value"], 2)
        category_breakdown = [
            {"category": k, "value": v}
            for k, v in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True)
        ]

        return {
            "user": user,
            "settings": settings,
            "companies": companies,
            "clusters": clusters,
            "summary": summary,
            "category_breakdown": category_breakdown,
            "capital_recovery_history": capital_recovery_history,
            "inventory": inventory,
            "all_inventory_ref": all_inventory,
            "listings": listings,
            "orders": orders,
            "all_orders_ref": all_orders,
            "quotes": quotes,
            "all_quotes_ref": all_quotes,
            "suppliers": suppliers,
            "purchase_orders": purchase_orders,
            "stock_transactions": stock_transactions,
            "projects": projects,
            "change_events": change_events,
            "radar_items": radar_items,
            "forecasts": forecasts,
            "procurement": procurement,
            "procurement_plans": procurement_plans,
            "reuse": reuse,
            "actions": actions,
            "top_actions": [a for a in actions if a["status"] == "open"][:3],
            "ai_status": llm_status(),
            "notifications": notifications,
        }
    finally:
        conn.close()


# --- Core Routes ---

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")


@app.get("/api/health")
def api_health():
    return {
        "status": "ok",
        "app": "Bulk Bridge AI",
        "version": "2.0.0",
        "database": "postgres" if is_postgres() else "sqlite",
    }


# --- Auth Routes (5 unique Mysuru manufacturers + 1 Demo ID) ---

@app.get("/api/auth/demo-accounts")
def api_demo_accounts():
    """Return public demo company labels + emails for the login screen (no password hashes)."""
    return {
        "accounts": [
            {
                "email": email,
                "hint_password": raw_pw,
                "company_name": company,
                "industrial_area": area,
                "sector": sector,
                "role": role,
                "display_name": display,
            }
            for email, raw_pw, company, area, sector, role, display in DEMO_ACCOUNTS
        ]
    }


@app.get("/api/auth/me")
def api_auth_me(request: Request):
    user = get_current_user(request)
    if not user:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": user}


@app.post("/api/auth/login")
def api_auth_login(payload: LoginRequest, request: Request, response: Response):
    email = payload.email.strip().lower()
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE lower(email) = ?", (email,)).fetchone()
        if not row or not verify_password(payload.password, row["salt"], row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, row["id"]))
        conn.commit()
        is_https = os.getenv("VERCEL") == "1" or request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            secure=is_https,
            samesite="lax",
            path="/",
            max_age=60 * 60 * 24 * 7,
        )
        return {"user": _public_user(row)}
    finally:
        conn.close()


@app.post("/api/auth/logout")
def api_auth_logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        conn = get_connection()
        try:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
        finally:
            conn.close()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"logged_out": True}


@app.get("/api/bootstrap")
def api_bootstrap(horizon: int = Query(default=6, ge=3, le=6), user: dict = Depends(require_user)):
    data = _fetch_all_data(horizon=horizon, user=user)
    data.pop("all_inventory_ref", None)
    data.pop("all_orders_ref", None)
    data.pop("all_quotes_ref", None)
    return data


@app.get("/api/search")
def api_search(q: str = Query(default="", min_length=1), user: dict = Depends(require_user)):
    needle = q.strip().lower()
    data = _fetch_all_data(user=user)
    matches = []
    for i in data["inventory"]:
        if needle in f"{i['part_code']} {i['part_name']} {i['company']} {i['project_name']} {i['category']}".lower():
            matches.append({"type": "Inventory", "page": "inventory", "title": i["part_code"], "subtitle": f"{i['part_name']} · {i['health_tag']} · {format_inr(i['original_value'])}", "id": i["id"]})
    for l in data["listings"]:
        if needle in f"{l['part_code']} {l['part_name']} {l['seller_company']} {l['industrial_area']}".lower():
            matches.append({"type": "Listing", "page": "marketplace", "title": l["part_code"], "subtitle": f"{l['seller_company']} ({l['industrial_area']}) · {l['qty_available']} u @ {format_inr(l['ask_unit_price'])}", "id": l["id"]})
    for s in data["suppliers"]:
        if needle in f"{s['name']} {s['city']} {s.get('categories','')}".lower():
            matches.append({"type": "Supplier", "page": "suppliers", "title": s["name"], "subtitle": f"{s['city']} · Score {s['reliability_score']}/100", "id": s["id"]})
    for p in data["projects"]:
        if needle in p["project_name"].lower():
            matches.append({"type": "Project", "page": "cancellations", "title": p["project_name"], "subtitle": f"{p['parts_count']} SKUs · {format_inr(p['total_value'])}", "id": p["project_name"]})
    return {"query": q, "results": matches[:20]}


# --- Inventory Health (#5) ---

@app.post("/api/inventory", status_code=201)
def create_inventory_item(payload: InventoryCreate, user: dict = Depends(require_user)):
    company = user["company_name"] if user["role"] == "company" else payload.company.strip()
    area = user["industrial_area"] if user["role"] == "company" and user["industrial_area"] in ("Hebbal", "Hootagalli", "Belagola") else payload.industrial_area
    conn = get_connection()
    try:
        settings = _get_settings(conn)
        company_id = _ensure_company_row(conn, company, area, "manufacturer")
        supplier_id = _ensure_supplier_id(conn, payload.supplier_name)
        cur = conn.execute(
            """
            INSERT INTO inventory_items (
                part_code, part_name, category, company, industrial_area,
                supplier_name, project_name, quantity, unit_price, days_idle,
                lifecycle_status, listed_on_market, is_demo,
                purchase_date, last_used_date, stop_production_date,
                shelf_life_date, eol_date, unit_weight_grams, lead_time_days, min_buffer_days,
                company_id, supplier_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.part_code.strip().upper(),
                payload.part_name.strip(),
                payload.category.strip(),
                company,
                area,
                payload.supplier_name.strip(),
                payload.project_name.strip(),
                payload.quantity,
                payload.unit_price,
                payload.days_idle,
                payload.lifecycle_status,
                payload.purchase_date or None,
                payload.last_used_date or None,
                payload.stop_production_date or None,
                payload.shelf_life_date or None,
                payload.eol_date or payload.stop_production_date or None,
                payload.unit_weight_grams,
                payload.lead_time_days,
                payload.min_buffer_days,
                company_id,
                supplier_id,
            ),
        )
        item_id = cur.lastrowid
        row = dict(conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone())
        _sync_catalog_and_project(conn, row)
        if payload.quantity > 0:
            _log_stock_tx(
                conn, item_id, row["part_code"], company, "PURCHASE",
                payload.quantity, payload.unit_price, "inventory_create", str(item_id),
                f"Initial stock entry ({payload.supplier_name.strip()})",
                event_date=payload.purchase_date or date.today().isoformat(),
            )
        conn.commit()
        return enrich_inventory_item(
            row,
            carrying_rate=settings["annual_carrying_rate"],
            scrap_rate=settings["scrap_recovery_rate"],
        )
    finally:
        conn.close()


@app.put("/api/inventory/{item_id}")
def update_inventory_item(item_id: int, payload: InventoryUpdate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        settings = _get_settings(conn)
        row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Inventory batch not found")
        _assert_company_owner(user, row["company"])
        updates = payload.model_dump(exclude_unset=True)
        if user["role"] == "company":
            updates.pop("company", None)
        if not updates:
            return enrich_inventory_item(
                dict(row),
                active_listed_qty=_active_listed_map(conn).get(item_id, 0),
                carrying_rate=settings["annual_carrying_rate"],
                scrap_rate=settings["scrap_recovery_rate"],
            )
        if "company" in updates:
            updates["company_id"] = _ensure_company_row(conn, str(updates["company"]), updates.get("industrial_area") or row["industrial_area"])
        if "supplier_name" in updates:
            updates["supplier_id"] = _ensure_supplier_id(conn, str(updates["supplier_name"]))
        old_qty = int(row["quantity"])
        cols = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(f"UPDATE inventory_items SET {cols} WHERE id = ?", [*updates.values(), item_id])
        updated = dict(conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone())
        if "quantity" in updates and int(updated["quantity"]) != old_qty:
            delta = int(updated["quantity"]) - old_qty
            _log_stock_tx(
                conn, item_id, updated["part_code"], updated["company"], "ADJUSTMENT",
                delta, updated["unit_price"], "inventory_update", str(item_id),
                f"Manual quantity edit ({old_qty} → {updated['quantity']})",
            )
        _sync_catalog_and_project(conn, updated)
        conn.commit()
        listed_map = _active_listed_map(conn)
        return enrich_inventory_item(
            updated,
            active_listed_qty=listed_map.get(item_id, 0),
            carrying_rate=settings["annual_carrying_rate"],
            scrap_rate=settings["scrap_recovery_rate"],
        )
    finally:
        conn.close()


@app.delete("/api/inventory/{item_id}")
def delete_inventory_item(item_id: int, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT id, part_code, company FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Inventory batch not found")
        _assert_company_owner(user, row["company"])
        conn.execute("DELETE FROM inventory_items WHERE id = ?", (item_id,))
        conn.commit()
        return {"deleted": True, "id": item_id, "part_code": row["part_code"]}
    finally:
        conn.close()


@app.get("/api/inventory/export.csv")
def export_inventory_csv(user: dict = Depends(require_user)):
    data = _fetch_all_data(user=user)
    csv_data = inventory_to_csv(data["inventory"])
    return PlainTextResponse(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="bulk_bridge_inventory.csv"'},
    )


@app.post("/api/inventory/import-csv")
def import_inventory_csv(payload: CsvImportRequest, user: dict = Depends(require_user)):
    rows, errors = parse_inventory_csv(payload.csv_text)
    if payload.dry_run:
        return {"dry_run": True, "valid_count": len(rows), "preview": rows[:10], "errors": errors}
    if not rows:
        raise HTTPException(status_code=400, detail=errors[0] if errors else "No valid rows found")
    forced_company = user["company_name"] if user["role"] == "company" else None
    forced_area = user["industrial_area"] if user["role"] == "company" and user["industrial_area"] in ("Hebbal", "Hootagalli", "Belagola") else None
    conn = get_connection()
    try:
        for r in rows:
            target_company = forced_company or r["company"]
            target_area = forced_area or r["industrial_area"]
            company_id = _ensure_company_row(conn, target_company, target_area, "manufacturer")
            supplier_id = _ensure_supplier_id(conn, r["supplier_name"])
            cur = conn.execute(
                """
                INSERT INTO inventory_items (
                    part_code, part_name, category, company, industrial_area,
                    supplier_name, project_name, quantity, unit_price, days_idle,
                    lifecycle_status, listed_on_market, is_demo,
                    purchase_date, last_used_date, stop_production_date,
                    shelf_life_date, eol_date, company_id, supplier_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["part_code"], r["part_name"], r["category"], target_company,
                    target_area, r["supplier_name"], r["project_name"],
                    r["quantity"], r["unit_price"], r["days_idle"],
                    r["lifecycle_status"], r.get("purchase_date"), r.get("last_used_date"),
                    r.get("stop_production_date"), r.get("shelf_life_date"), r.get("eol_date"),
                    company_id, supplier_id,
                ),
            )
            item_id = cur.lastrowid
            _sync_catalog_and_project(conn, {**r, "company": target_company})
            _log_stock_tx(
                conn, item_id, r["part_code"], target_company, "PURCHASE",
                r["quantity"], r["unit_price"], "csv_import", str(item_id),
                "Imported via CSV upload",
                event_date=r.get("purchase_date") or date.today().isoformat(),
            )
        _notify(
            conn, "info", "CSV upload complete",
            f"Added {len(rows)} component batch(es) to Inventory.",
            "inventory",
            company_name=forced_company or "ALL",
        )
        conn.commit()
        return {"imported_count": len(rows), "errors": errors}
    finally:
        conn.close()


# --- Recovery Copilot (Draft via LLM or template; Publish ONLY on user click) ---

@app.post("/api/copilot/draft")
def copilot_draft(payload: CopilotDraftRequest, user: dict = Depends(require_user)):
    data = _fetch_all_data(user=user)
    item = next((i for i in data["inventory"] if i["id"] == payload.inventory_item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Inventory batch not found for this account")

    qty_to_list = item["remaining_unlisted_qty"] if item["remaining_unlisted_qty"] > 0 else item["quantity"]
    # Match buyers against the whole Mysuru hub (never invent companies!)
    matching_buyers = find_matching_buyers(
        item,
        data["all_inventory_ref"],
        data["listings"],
        data["all_orders_ref"],
        data["all_quotes_ref"],
    )
    stop_date = item.get("stop_production_date") or item.get("eol_date")
    recommended_action = (
        f"List {qty_to_list} units on Marketplace at {item['suggested_discount_pct']}% off ({format_inr(item['suggested_unit_price'])}/unit)"
        if item["remaining_unlisted_qty"] > 0
        else f"Already listed — reply to buyers or adjust price around {format_inr(item['suggested_unit_price'])}/unit"
    )

    facts = {
        "inventory_item_id": item["id"],
        "action_key": payload.action_key,
        "part_code": item["part_code"],
        "part_name": item["part_name"],
        "company": item["company"],
        "industrial_area": item["industrial_area"],
        "health_tag": item["health_tag"],
        "days_since_last_use": item["days_idle"],
        "qty_to_list": qty_to_list,
        "remaining_unlisted_qty": item["remaining_unlisted_qty"],
        "unit_cost": item["unit_price"],
        "discount_pct": item["suggested_discount_pct"],
        "suggested_unit_price": item["suggested_unit_price"],
        "suggested_total_value": round(qty_to_list * item["suggested_unit_price"], 2),
        "stop_production_date": stop_date,
        "stop_production_soon": item["stop_production_soon"],
        "matching_buyers": matching_buyers,
        "recommended_action": recommended_action,
        "is_demo": bool(item.get("is_demo")),
    }
    copy = generate_copilot_copy(facts)
    return {**facts, **copy}


@app.post("/api/copilot/publish", status_code=201)
def copilot_publish(payload: CopilotPublishRequest, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        settings = _get_settings(conn)
        row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (payload.inventory_item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Inventory batch not found")
        _assert_company_owner(user, row["company"])
        already = _active_listed_map(conn).get(payload.inventory_item_id, 0)
        enriched = enrich_inventory_item(
            dict(row),
            active_listed_qty=already,
            carrying_rate=settings["annual_carrying_rate"],
            scrap_rate=settings["scrap_recovery_rate"],
        )
        if payload.qty_to_list > enriched["remaining_unlisted_qty"]:
            raise HTTPException(
                status_code=400,
                detail=f"Only {enriched['remaining_unlisted_qty']} unlisted unit(s) available (already listed: {already})",
            )

        cur = conn.execute(
            """
            INSERT INTO marketplace_listings (
                inventory_item_id, part_code, part_name, category,
                seller_company, industrial_area, qty_available,
                original_unit_price, ask_unit_price, condition_note, status, is_demo, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0, CURRENT_TIMESTAMP)
            """,
            (
                enriched["id"], enriched["part_code"], enriched["part_name"], enriched["category"],
                enriched["company"], enriched["industrial_area"], payload.qty_to_list,
                enriched["unit_price"], round(payload.ask_unit_price, 2),
                payload.draft_listing.strip()[:500],
            ),
        )
        listing_id = cur.lastrowid
        conn.execute("UPDATE inventory_items SET listed_on_market = 1 WHERE id = ?", (enriched["id"],))
        _log_stock_tx(
            conn, enriched["id"], enriched["part_code"], enriched["company"], "LISTED",
            0, round(payload.ask_unit_price, 2), "marketplace_listing", str(listing_id),
            f"Listed {payload.qty_to_list} u via Recovery Copilot",
        )
        if payload.action_key:
            scope = _scope_name(user)
            conn.execute(
                """
                INSERT INTO company_action_states (company_name, action_key, status, updated_at)
                VALUES (?, ?, 'resolved', CURRENT_TIMESTAMP)
                ON CONFLICT(company_name, action_key) DO UPDATE SET status = 'resolved', updated_at = CURRENT_TIMESTAMP
                """,
                (scope, payload.action_key),
            )
            if scope == "ALL":
                conn.execute(
                    """
                    INSERT INTO action_states (action_key, status, updated_at)
                    VALUES (?, 'resolved', CURRENT_TIMESTAMP)
                    ON CONFLICT(action_key) DO UPDATE SET status = 'resolved', updated_at = CURRENT_TIMESTAMP
                    """,
                    (payload.action_key,),
                )
        listing_total = round(payload.qty_to_list * payload.ask_unit_price, 2)
        _notify(
            conn, "success", f"Listed {enriched['part_code']}",
            f"Published {payload.qty_to_list} units worth {format_inr(listing_total)}. Capital recovered updates once sold.",
            "marketplace",
            company_name=enriched["company"],
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.post("/api/inventory/{item_id}/list", status_code=201)
def list_inventory_on_market(item_id: int, payload: ListOnMarketRequest, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        settings = _get_settings(conn)
        row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Inventory batch not found")
        _assert_company_owner(user, row["company"])
        listed_map = _active_listed_map(conn)
        already = listed_map.get(item_id, 0)
        enriched = enrich_inventory_item(
            dict(row),
            active_listed_qty=already,
            carrying_rate=settings["annual_carrying_rate"],
            scrap_rate=settings["scrap_recovery_rate"],
        )
        available = enriched["remaining_unlisted_qty"]
        if available <= 0:
            raise HTTPException(status_code=400, detail="All available stock for this batch is already listed")

        qty_to_list = payload.qty_to_list or available
        if qty_to_list > available:
            raise HTTPException(status_code=400, detail=f"Only {available} unlisted unit(s) remaining (already listed: {already})")

        discount = payload.discount_pct if payload.discount_pct is not None else enriched["suggested_discount_pct"]
        ask_price = round(enriched["unit_price"] * (1.0 - discount / 100.0), 2)

        cur = conn.execute(
            """
            INSERT INTO marketplace_listings (
                inventory_item_id, part_code, part_name, category,
                seller_company, industrial_area, qty_available,
                original_unit_price, ask_unit_price, condition_note, status, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0)
            """,
            (
                enriched["id"], enriched["part_code"], enriched["part_name"], enriched["category"],
                enriched["company"], enriched["industrial_area"], qty_to_list,
                enriched["unit_price"], ask_price, payload.condition_note.strip() or "Unused surplus stock",
            ),
        )
        listing_id = cur.lastrowid
        conn.execute("UPDATE inventory_items SET listed_on_market = 1 WHERE id = ?", (item_id,))
        _log_stock_tx(
            conn, enriched["id"], enriched["part_code"], enriched["company"], "LISTED",
            0, ask_price, "marketplace_listing", str(listing_id),
            f"Listed {qty_to_list} u on marketplace ({discount}% off)",
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone())
    finally:
        conn.close()


# --- Smart Marketplace (#2) ---

@app.post("/api/listings", status_code=201)
def create_listing(payload: ListingCreate, user: dict = Depends(require_user)):
    seller = user["company_name"] if user["role"] == "company" else payload.seller_company.strip()
    area = user["industrial_area"] if user["role"] == "company" and user["industrial_area"] in ("Hebbal", "Hootagalli", "Belagola") else payload.industrial_area
    conn = get_connection()
    try:
        _ensure_company_row(conn, seller, area, "manufacturer")
        if payload.inventory_item_id is not None:
            inv = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (payload.inventory_item_id,)).fetchone()
            if not inv:
                raise HTTPException(status_code=404, detail="Linked inventory item not found")
            _assert_company_owner(user, inv["company"])
            already = _active_listed_map(conn).get(payload.inventory_item_id, 0)
            if payload.qty_available > inv["quantity"] - already:
                raise HTTPException(status_code=400, detail=f"Only {max(0, inv['quantity'] - already)} unlisted units available")
            conn.execute("UPDATE inventory_items SET listed_on_market = 1 WHERE id = ?", (payload.inventory_item_id,))

        cur = conn.execute(
            """
            INSERT INTO marketplace_listings (
                inventory_item_id, part_code, part_name, category,
                seller_company, industrial_area, qty_available,
                original_unit_price, ask_unit_price, condition_note, status, is_demo, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0, CURRENT_TIMESTAMP)
            """,
            (
                payload.inventory_item_id, payload.part_code.strip().upper(), payload.part_name.strip(),
                payload.category.strip(), seller, area,
                payload.qty_available, payload.original_unit_price, payload.ask_unit_price,
                payload.condition_note.strip(),
            ),
        )
        listing_id = cur.lastrowid
        _log_stock_tx(
            conn, payload.inventory_item_id, payload.part_code.strip().upper(), seller, "LISTED",
            0, payload.ask_unit_price, "marketplace_listing", str(listing_id),
            f"Created listing for {payload.qty_available} u",
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone())
    finally:
        conn.close()


@app.put("/api/listings/{listing_id}")
def update_listing(listing_id: int, payload: ListingUpdate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Listing not found")
        _assert_company_owner(user, row["seller_company"])
        updates = payload.model_dump(exclude_unset=True)
        if "qty_available" in updates and row["inventory_item_id"]:
            inv = conn.execute("SELECT quantity FROM inventory_items WHERE id = ?", (row["inventory_item_id"],)).fetchone()
            other_listed = conn.execute(
                "SELECT COALESCE(SUM(qty_available),0) FROM marketplace_listings WHERE inventory_item_id = ? AND id != ? AND status = 'Active'",
                (row["inventory_item_id"], listing_id),
            ).fetchone()[0]
            if inv and updates["qty_available"] > inv["quantity"] - other_listed:
                raise HTTPException(status_code=400, detail=f"Exceeds available inventory ({max(0, inv['quantity'] - other_listed)} max)")
        if not updates:
            return dict(row)
        cols = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(f"UPDATE marketplace_listings SET {cols}, updated_at = CURRENT_TIMESTAMP WHERE id = ?", [*updates.values(), listing_id])
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone())
    finally:
        conn.close()


@app.post("/api/marketplace/{listing_id}/buy", status_code=201)
def buy_marketplace_listing(listing_id: int, payload: BuyListingRequest, user: dict = Depends(require_user)):
    buyer = user["company_name"] if user["role"] == "company" else payload.buyer_company.strip()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT ask_unit_price, seller_company FROM marketplace_listings WHERE id = ?", (listing_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Listing not found")
        if buyer.lower() == row["seller_company"].strip().lower():
            raise HTTPException(status_code=400, detail="You cannot buy from your own company listing.")
        order = _execute_sale(conn, listing_id, buyer, payload.qty, float(row["ask_unit_price"]), "Direct Buy", payload.notes)
        conn.commit()
        return order
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.post("/api/quotes", status_code=201)
def create_quote(payload: QuoteCreate, user: dict = Depends(require_user)):
    buyer = user["company_name"] if user["role"] == "company" else payload.buyer_company.strip()
    conn = get_connection()
    try:
        listing = conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (payload.listing_id,)).fetchone()
        if not listing or listing["status"] != "Active":
            raise HTTPException(status_code=400, detail="Listing is not open for quotes")
        if buyer.lower() == listing["seller_company"].strip().lower():
            raise HTTPException(status_code=400, detail="You cannot request a quote on your own company listing.")
        if payload.qty > listing["qty_available"]:
            raise HTTPException(status_code=400, detail=f"Requested quantity exceeds {listing['qty_available']} available units")
        _ensure_company_row(conn, buyer, "Hebbal", "buyer")
        cur = conn.execute(
            """
            INSERT INTO marketplace_quotes (
                listing_id, buyer_company, qty, offered_unit_price, status, message, is_demo
            ) VALUES (?, ?, ?, ?, 'Requested', ?, 0)
            """,
            (payload.listing_id, buyer, payload.qty, payload.offered_unit_price, payload.message.strip()),
        )
        _notify(
            conn, "info", f"New quote on {listing['part_code']}",
            f"{buyer} offered {format_inr(payload.offered_unit_price)}/u for {payload.qty} u.",
            "marketplace",
            company_name=listing["seller_company"],
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_quotes WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


@app.post("/api/quotes/{quote_id}/counter")
def counter_quote(quote_id: int, payload: QuoteCounter, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        q = conn.execute(
            """
            SELECT q.*, l.seller_company, l.part_code
            FROM marketplace_quotes q
            JOIN marketplace_listings l ON l.id = q.listing_id
            WHERE q.id = ?
            """,
            (quote_id,),
        ).fetchone()
        if not q:
            raise HTTPException(status_code=404, detail="Quote not found")
        _assert_company_owner(user, q["seller_company"])
        if q["status"] not in ("Requested", "Countered"):
            raise HTTPException(status_code=400, detail="Quote is already closed")
        conn.execute(
            """
            UPDATE marketplace_quotes
            SET counter_unit_price = ?, status = 'Countered', message = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (payload.counter_unit_price, payload.message.strip() or q["message"], quote_id),
        )
        _notify(
            conn, "info", f"Counter-offer on {q['part_code']}",
            f"{q['seller_company']} countered at {format_inr(payload.counter_unit_price)}/u.",
            "marketplace",
            company_name=q["buyer_company"],
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_quotes WHERE id = ?", (quote_id,)).fetchone())
    finally:
        conn.close()


@app.post("/api/quotes/{quote_id}/respond")
def respond_quote(quote_id: int, payload: QuoteRespond, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        q = conn.execute(
            """
            SELECT q.*, l.seller_company
            FROM marketplace_quotes q
            JOIN marketplace_listings l ON l.id = q.listing_id
            WHERE q.id = ?
            """,
            (quote_id,),
        ).fetchone()
        if not q:
            raise HTTPException(status_code=404, detail="Quote not found")
        if payload.action in ("accept", "reject"):
            _assert_company_owner(user, q["seller_company"])
        else:
            _assert_company_owner(user, q["buyer_company"])
        if q["status"] not in ("Requested", "Countered"):
            raise HTTPException(status_code=400, detail="Quote is already closed")

        if payload.action == "accept":
            agreed_price = float(q["counter_unit_price"] or q["offered_unit_price"])
            order = _execute_sale(conn, q["listing_id"], q["buyer_company"], int(q["qty"]), agreed_price, "Quote Accepted", f"From quote #{quote_id}")
            conn.execute("UPDATE marketplace_quotes SET status = 'Accepted', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (quote_id,))
            conn.commit()
            return {"status": "Accepted", "order": order}

        new_status = "Rejected" if payload.action == "reject" else "Cancelled"
        conn.execute("UPDATE marketplace_quotes SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, quote_id))
        conn.commit()
        return {"status": new_status, "quote_id": quote_id}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.patch("/api/orders/{order_id}/status")
def update_order_status(order_id: int, payload: OrderStatusUpdate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            """
            SELECT o.*, l.seller_company, l.part_code, l.inventory_item_id
            FROM marketplace_orders o
            JOIN marketplace_listings l ON l.id = o.listing_id
            WHERE o.id = ?
            """,
            (order_id,),
        ).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")
        if user["role"] == "company" and user["company_name"].lower() not in (order["buyer_company"].lower(), order["seller_company"].lower()):
            raise HTTPException(status_code=403, detail="This order belongs to other companies.")

        # Restore stock safely once when cancelling a deducted order
        if payload.status == "Cancelled" and order["stock_deducted"] == 1:
            listing = conn.execute("SELECT * FROM marketplace_listings WHERE id = ?", (order["listing_id"],)).fetchone()
            if listing:
                conn.execute(
                    "UPDATE marketplace_listings SET qty_available = qty_available + ?, status = 'Active', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (order["qty"], listing["id"]),
                )
                if listing["inventory_item_id"]:
                    conn.execute(
                        "UPDATE inventory_items SET quantity = quantity + ?, listed_on_market = 1 WHERE id = ?",
                        (order["qty"], listing["inventory_item_id"]),
                    )
                _log_stock_tx(
                    conn, listing["inventory_item_id"], listing["part_code"], listing["seller_company"],
                    "CANCEL_RESTORE", int(order["qty"]), float(order["unit_price"]),
                    "marketplace_order", str(order_id), f"Order #{order_id} cancelled — stock restored",
                )
            conn.execute("UPDATE marketplace_orders SET stock_deducted = 0 WHERE id = ?", (order_id,))

        conn.execute(
            "UPDATE marketplace_orders SET status = ?, notes = COALESCE(?, notes), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (payload.status, payload.notes, order_id),
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM marketplace_orders WHERE id = ?", (order_id,)).fetchone())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --- Order Cancellation & Design Change (#3) ---

@app.post("/api/changes", status_code=201)
def create_change_event(payload: ChangeEventCreate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        proj = payload.project_name.strip()
        if user["role"] == "company":
            comp_name = user["company_name"]
        else:
            proj_row = conn.execute("SELECT company_name FROM projects WHERE project_name = ?", (proj,)).fetchone()
            comp_name = proj_row["company_name"] if proj_row else "ALL"
        cur = conn.execute(
            """
            INSERT INTO change_events (
                event_type, project_name, reason, affected_part_codes,
                replacement_part_code, notes, status, is_demo, company_name
            ) VALUES (?, ?, ?, ?, ?, ?, 'Open', 0, ?)
            """,
            (
                payload.event_type, proj, payload.reason.strip(),
                payload.affected_part_codes.strip().upper(), payload.replacement_part_code.strip().upper(),
                payload.notes.strip(), comp_name,
            ),
        )
        new_status = "Cancelled" if payload.event_type == "Order Cancelled" else "Revised"
        conn.execute("UPDATE projects SET status = ? WHERE project_name = ?", (new_status, proj))
        _notify(
            conn, "warning", f"{payload.event_type}: {proj}",
            payload.reason.strip(), "cancellations",
            company_name=comp_name,
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM change_events WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


@app.post("/api/changes/{event_id}/resolve")
def resolve_change_event(event_id: int, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM change_events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Change event not found")
        _assert_scoped_record_owner(user, row["company_name"])
        conn.execute("UPDATE change_events SET status = 'Resolved' WHERE id = ?", (event_id,))
        conn.commit()
        return {"resolved": True, "id": event_id}
    finally:
        conn.close()


@app.post("/api/projects/list-all")
def list_project_surplus(payload: dict, user: dict = Depends(require_user)):
    project_name = str(payload.get("project_name", "")).strip()
    if not project_name:
        raise HTTPException(status_code=400, detail="project_name is required")

    conn = get_connection()
    listed_count = 0
    try:
        settings = _get_settings(conn)
        listed_map = _active_listed_map(conn)
        if user["role"] == "company":
            rows = conn.execute(
                "SELECT * FROM inventory_items WHERE project_name = ? AND lower(company) = ? AND quantity > 0",
                (project_name, user["company_name"].lower()),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM inventory_items WHERE project_name = ? AND quantity > 0",
                (project_name,),
            ).fetchall()
        for row in rows:
            already = listed_map.get(row["id"], 0)
            enriched = enrich_inventory_item(
                dict(row),
                active_listed_qty=already,
                carrying_rate=settings["annual_carrying_rate"],
                scrap_rate=settings["scrap_recovery_rate"],
            )
            remaining = enriched["remaining_unlisted_qty"]
            if remaining <= 0:
                continue
            cur = conn.execute(
                """
                INSERT INTO marketplace_listings (
                    inventory_item_id, part_code, part_name, category,
                    seller_company, industrial_area, qty_available,
                    original_unit_price, ask_unit_price, condition_note, status, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0)
                """,
                (
                    enriched["id"], enriched["part_code"], enriched["part_name"], enriched["category"],
                    enriched["company"], enriched["industrial_area"], remaining,
                    enriched["unit_price"], enriched["suggested_unit_price"],
                    f"Cancelled/revised project surplus: {project_name}",
                ),
            )
            conn.execute("UPDATE inventory_items SET listed_on_market = 1 WHERE id = ?", (enriched["id"],))
            _log_stock_tx(
                conn, enriched["id"], enriched["part_code"], enriched["company"], "LISTED",
                0, enriched["suggested_unit_price"], "marketplace_listing", str(cur.lastrowid),
                f"Bulk-listed {remaining} u from project {project_name}",
            )
            listed_count += 1
        if listed_count > 0:
            _notify(
                conn, "success", f"Listed {listed_count} surplus part(s)",
                f"From project {project_name} onto Mysore Marketplace.", "marketplace",
                company_name=_scope_name(user),
            )
        conn.commit()
        return {"project_name": project_name, "listed_count": listed_count}
    finally:
        conn.close()


# --- Expiry & Obsolescence Radar (#4) ---

@app.patch("/api/inventory/{item_id}/radar-action")
def update_radar_action(item_id: int, payload: RadarActionUpdate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT id, part_code, company FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Inventory batch not found")
        _assert_company_owner(user, row["company"])
        conn.execute(
            """
            UPDATE inventory_items
            SET radar_decision = ?,
                shelf_life_date = COALESCE(?, shelf_life_date),
                eol_date = COALESCE(?, eol_date)
            WHERE id = ?
            """,
            (payload.decision, payload.shelf_life_date, payload.eol_date, item_id),
        )
        conn.commit()
        return {"id": item_id, "part_code": row["part_code"], "decision": payload.decision}
    finally:
        conn.close()


# --- Supplier Reliability (#7) ---

@app.post("/api/suppliers", status_code=201)
def create_supplier(payload: SupplierCreate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        on_time = min(payload.on_time_orders, payload.total_orders)
        cur = conn.execute(
            """
            INSERT INTO suppliers (
                name, city, categories, lead_time_days, total_orders, on_time_orders,
                defect_rate_pct, avg_delay_days, contact_email, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                payload.name.strip(), payload.city.strip(), payload.categories.strip(),
                payload.lead_time_days, payload.total_orders, on_time,
                payload.defect_rate_pct, payload.avg_delay_days, payload.contact_email.strip(),
            ),
        )
        conn.commit()
        return compute_supplier_score(dict(conn.execute("SELECT * FROM suppliers WHERE id = ?", (cur.lastrowid,)).fetchone()))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not add supplier: {exc}")
    finally:
        conn.close()


@app.put("/api/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, payload: SupplierUpdate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Supplier not found")
        updates = payload.model_dump(exclude_unset=True)
        if updates:
            cols = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(f"UPDATE suppliers SET {cols} WHERE id = ?", [*updates.values(), supplier_id])
            conn.commit()
        return compute_supplier_score(dict(conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()))
    finally:
        conn.close()


@app.post("/api/suppliers/{supplier_id}/deliveries", status_code=201)
def log_supplier_delivery(supplier_id: int, payload: DeliveryCreate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        sup = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise HTTPException(status_code=404, detail="Supplier not found")
        exp_d = date.fromisoformat(payload.expected_date[:10])
        del_d = date.fromisoformat(payload.delivered_date[:10])
        delay_days = max(0, (del_d - exp_d).days)
        defective = min(payload.qty_defective, payload.qty_ordered)
        po_ref = payload.po_ref.strip()

        po_row = conn.execute("SELECT id, part_code FROM purchase_orders WHERE po_ref = ?", (po_ref,)).fetchone()
        if not po_row:
            sample_item = conn.execute(
                "SELECT part_code, unit_price, company FROM inventory_items WHERE supplier_name = ? LIMIT 1",
                (sup["name"],),
            ).fetchone()
            part_code = sample_item["part_code"] if sample_item else "GENERAL-PART"
            unit_cost = float(sample_item["unit_price"]) if sample_item else 100.0
            po_company = user["company_name"] if user["role"] == "company" else (sample_item["company"] if sample_item else "All Mysuru Companies")
            po_cur = conn.execute(
                """
                INSERT INTO purchase_orders (
                    po_ref, supplier_id, company_name, part_code, qty_ordered,
                    unit_cost, order_date, expected_date, status, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    po_ref, supplier_id, po_company, part_code, payload.qty_ordered,
                    unit_cost, exp_d.isoformat(), exp_d.isoformat(),
                    "Delayed" if delay_days > 0 else "Delivered",
                ),
            )
            po_id = po_cur.lastrowid
        else:
            po_id = po_row["id"]
            part_code = po_row["part_code"]
            conn.execute(
                "UPDATE purchase_orders SET status = ? WHERE id = ?",
                ("Delayed" if delay_days > 0 else "Delivered", po_id),
            )

        conn.execute(
            """
            INSERT INTO supplier_deliveries (
                supplier_id, po_id, part_code, po_ref, expected_date, delivered_date,
                delay_days, qty_ordered, qty_defective, notes, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (supplier_id, po_id, part_code, po_ref, exp_d.isoformat(), del_d.isoformat(), delay_days, payload.qty_ordered, defective, payload.notes.strip()),
        )

        # Derive supplier aggregate metrics strictly from supplier_deliveries (never drifting rolling average)
        recompute_supplier_aggregates(conn, supplier_id)
        conn.commit()
        updated = dict(conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone())
        delivs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM supplier_deliveries WHERE supplier_id = ? ORDER BY delivered_date DESC, id DESC LIMIT 6",
                (supplier_id,),
            ).fetchall()
        ]
        return compute_supplier_score(updated, deliveries=delivs)
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must use YYYY-MM-DD format")
    finally:
        conn.close()


# --- Demand Forecasting (#1) ---

@app.get("/api/forecasts")
def get_forecasts(horizon: int = Query(default=6, ge=3, le=6), user: dict = Depends(require_user)):
    return {"horizon": horizon, "forecasts": _fetch_all_data(horizon=horizon, user=user)["forecasts"]}


@app.post("/api/usage", status_code=201)
def upsert_usage(payload: UsageUpsert, user: dict = Depends(require_user)):
    code = payload.part_code.strip().upper()
    conn = get_connection()
    try:
        comp = _scope_name(user)
        if comp == "ALL":
            inv_row = conn.execute("SELECT company FROM inventory_items WHERE part_code = ? LIMIT 1", (code,)).fetchone()
            comp = inv_row["company"] if inv_row else "ALL"
        conn.execute(
            """
            INSERT INTO monthly_usage (part_code, month, qty_used, is_demo, company_name)
            VALUES (?, ?, ?, 0, ?)
            ON CONFLICT(part_code, month) DO UPDATE SET qty_used = excluded.qty_used, is_demo = 0, company_name = excluded.company_name
            """,
            (code, payload.month, payload.qty_used, comp),
        )
        conn.commit()
        return {"saved": True, "part_code": code, "month": payload.month, "qty_used": payload.qty_used, "company_name": comp}
    finally:
        conn.close()


@app.post("/api/usage/import-csv")
def import_usage_csv(payload: CsvImportRequest, user: dict = Depends(require_user)):
    rows, errors = parse_usage_csv(payload.csv_text)
    if payload.dry_run:
        return {"dry_run": True, "valid_count": len(rows), "preview": rows[:10], "errors": errors}
    if not rows:
        raise HTTPException(status_code=400, detail=errors[0] if errors else "No valid usage rows")
    comp = _scope_name(user)
    conn = get_connection()
    try:
        for r in rows:
            row_comp = comp
            if row_comp == "ALL":
                inv_row = conn.execute("SELECT company FROM inventory_items WHERE part_code = ? LIMIT 1", (r["part_code"],)).fetchone()
                row_comp = inv_row["company"] if inv_row else "ALL"
            conn.execute(
                """
                INSERT INTO monthly_usage (part_code, month, qty_used, is_demo, company_name)
                VALUES (?, ?, ?, 0, ?)
                ON CONFLICT(part_code, month) DO UPDATE SET qty_used = excluded.qty_used, is_demo = 0, company_name = excluded.company_name
                """,
                (r["part_code"], r["month"], r["qty_used"], row_comp),
            )
        conn.commit()
        return {"imported_count": len(rows), "errors": errors}
    finally:
        conn.close()


# --- Procurement Advisor (#8) ---

@app.post("/api/procurement/plans", status_code=201)
def create_procurement_plan(payload: ProcurementPlanCreate, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        comp = _scope_name(user)
        total = round(payload.qty * payload.est_unit_price, 2)
        cur = conn.execute(
            """
            INSERT INTO procurement_plans (
                part_code, source_type, source_name, qty, est_unit_price,
                total_cost, est_savings, status, notes, company_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Draft', ?, ?)
            """,
            (
                payload.part_code.strip().upper(), payload.source_type, payload.source_name.strip(),
                payload.qty, payload.est_unit_price, total, payload.est_savings, payload.notes.strip(), comp,
            ),
        )
        _notify(
            conn, "info", f"Draft plan: {payload.part_code.strip().upper()}",
            f"{payload.qty} u via {payload.source_type} ({payload.source_name.strip()}).",
            "procurement",
            company_name=comp,
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM procurement_plans WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


@app.patch("/api/procurement/plans/{plan_id}")
def update_procurement_plan(plan_id: int, payload: ProcurementPlanStatus, user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM procurement_plans WHERE id = ?", (plan_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Plan not found")
        _assert_scoped_record_owner(user, row["company_name"])
        conn.execute("UPDATE procurement_plans SET status = ? WHERE id = ?", (payload.status, plan_id))
        conn.commit()
        return dict(conn.execute("SELECT * FROM procurement_plans WHERE id = ?", (plan_id,)).fetchone())
    finally:
        conn.close()


# --- Action Center & Notifications ---

@app.post("/api/actions/{action_key:path}/status")
def set_action_status(action_key: str, payload: ActionStatusPayload, user: dict = Depends(require_user)):
    scope = _scope_name(user)
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO company_action_states (company_name, action_key, status, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(company_name, action_key) DO UPDATE SET status = excluded.status, updated_at = CURRENT_TIMESTAMP
            """,
            (scope, action_key, payload.status),
        )
        if scope == "ALL":
            conn.execute(
                """
                INSERT INTO action_states (action_key, status, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(action_key) DO UPDATE SET status = excluded.status, updated_at = CURRENT_TIMESTAMP
                """,
                (action_key, payload.status),
            )
        conn.commit()
        return {"action_key": action_key, "status": payload.status, "company_name": scope}
    finally:
        conn.close()


@app.post("/api/notifications/read-all")
def mark_notifications_read(user: dict = Depends(require_user)):
    conn = get_connection()
    try:
        if user["role"] == "company":
            conn.execute(
                "UPDATE notifications SET is_read = 1 WHERE lower(company_name) = ? OR company_name = 'ALL'",
                (user["company_name"].lower(),),
            )
        else:
            conn.execute("UPDATE notifications SET is_read = 1")
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# --- Ask AI Inventory Chat (Grounded in live SQLite data; persists history) ---

@app.get("/api/ai/chat")
def get_ai_chat_history(user: dict = Depends(require_user)):
    scope = user["company_name"] if user["role"] == "company" else "ALL"
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, role, content, source, actions_json, created_at FROM ai_chat_messages WHERE company_name = ? ORDER BY id ASC LIMIT 100",
            (scope,),
        ).fetchall()
        messages = []
        for r in rows:
            try:
                acts = json.loads(r["actions_json"] or "[]")
            except json.JSONDecodeError:
                acts = []
            messages.append(
                {"id": r["id"], "role": r["role"], "content": r["content"], "source": r["source"], "actions": acts, "created_at": r["created_at"]}
            )
        return {"status": llm_status(), "messages": messages}
    finally:
        conn.close()


@app.post("/api/ai/chat")
def post_ai_chat(payload: AiChatRequest, user: dict = Depends(require_user)):
    user_msg = payload.message.strip()
    if not user_msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    scope = user["company_name"] if user["role"] == "company" else "ALL"

    data = _fetch_all_data(user=user)
    conn = get_connection()
    try:
        hist_rows = conn.execute(
            "SELECT role, content FROM ai_chat_messages WHERE company_name = ? ORDER BY id DESC LIMIT 6",
            (scope,),
        ).fetchall()
        history = [dict(r) for r in reversed(hist_rows)]
    finally:
        conn.close()

    result = answer_inventory_chat(user_msg, data, history=history)

    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO ai_chat_messages (role, content, source, actions_json, company_name) VALUES ('user', ?, 'user', '[]', ?)",
            (user_msg, scope),
        )
        cur = conn.execute(
            "INSERT INTO ai_chat_messages (role, content, source, actions_json, company_name) VALUES ('assistant', ?, ?, ?, ?)",
            (result["reply"], result["source"], json.dumps(result["actions"]), scope),
        )
        conn.commit()
        return {"id": cur.lastrowid, **result}
    finally:
        conn.close()


@app.delete("/api/ai/chat")
def clear_ai_chat(user: dict = Depends(require_user)):
    scope = user["company_name"] if user["role"] == "company" else "ALL"
    conn = get_connection()
    try:
        conn.execute("DELETE FROM ai_chat_messages WHERE company_name = ?", (scope,))
        conn.commit()
        return {"cleared": True}
    finally:
        conn.close()


if __name__ == "__main__":
    import uvicorn

    init_db()
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
