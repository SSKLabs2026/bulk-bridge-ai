"""Comprehensive tests covering updated rules, Copilot, Publish accounting, CSV, and all API flows."""

from datetime import date, timedelta
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

import app as app_module
import copilot
import db
from logic import (
    attach_supplier_alternatives,
    build_action_center,
    build_dashboard_summary,
    build_procurement_advisor,
    build_reuse_suggestions,
    classify_health,
    compute_demand_forecast,
    compute_supplier_score,
    enrich_inventory_item,
    evaluate_radar,
    find_matching_buyers,
    format_inr,
    inventory_to_csv,
    parse_inventory_csv,
    parse_usage_csv,
    suggested_discount_pct,
)


def test_format_inr():
    assert format_inr(1500000) == "₹15,00,000"
    assert format_inr(480) == "₹480"
    assert format_inr(-25000) == "-₹25,000"


def test_new_health_and_discount_rules():
    today = date(2026, 6, 1)
    assert classify_health(0) == "Fast"
    assert classify_health(90) == "Fast"
    assert classify_health(91) == "Slow"
    assert classify_health(180) == "Slow"
    assert classify_health(181) == "Dead"

    # Discounts: Slow 10%, Dead 25%, +10 points if stop-production within 60 days
    assert suggested_discount_pct(40, reference_date=today) == 0
    assert suggested_discount_pct(40, stop_production_date=(today + timedelta(days=45)).isoformat(), reference_date=today) == 10
    assert suggested_discount_pct(120, reference_date=today) == 10
    assert suggested_discount_pct(120, stop_production_date=(today + timedelta(days=60)).isoformat(), reference_date=today) == 20
    assert suggested_discount_pct(120, stop_production_date=(today + timedelta(days=61)).isoformat(), reference_date=today) == 10
    assert suggested_discount_pct(200, reference_date=today) == 25
    assert suggested_discount_pct(200, stop_production_date=(today + timedelta(days=15)).isoformat(), reference_date=today) == 35

    # last_used_date overrides days_idle
    item = enrich_inventory_item(
        {
            "id": 1, "part_code": "X1", "part_name": "Chip", "category": "Microcontroller",
            "quantity": 100, "unit_price": 1000.0, "days_idle": 10,
            "last_used_date": (today - timedelta(days=200)).isoformat(),
            "stop_production_date": (today + timedelta(days=30)).isoformat(),
            "lifecycle_status": "Active",
        },
        reference_date=today,
    )
    assert item["days_idle"] == 200
    assert item["health_tag"] == "Dead"
    assert item["suggested_discount_pct"] == 35
    assert item["suggested_unit_price"] == 650.0


def test_carrying_cost_and_confirmed_sales_only():
    fast = enrich_inventory_item({"id": 1, "quantity": 100, "unit_price": 100.0, "days_idle": 30, "lifecycle_status": "Active"})
    slow = enrich_inventory_item({"id": 2, "quantity": 100, "unit_price": 200.0, "days_idle": 120, "lifecycle_status": "Active"})
    dead = enrich_inventory_item({"id": 3, "quantity": 100, "unit_price": 300.0, "days_idle": 210, "lifecycle_status": "EOL"})

    orders = [
        {"qty": 10, "original_unit_price": 100.0, "unit_price": 80.0, "total_amount": 800.0, "status": "Requested"},
        {"qty": 10, "original_unit_price": 100.0, "unit_price": 80.0, "total_amount": 800.0, "status": "Confirmed"},
        {"qty": 10, "original_unit_price": 100.0, "unit_price": 80.0, "total_amount": 800.0, "status": "Cancelled"},
    ]
    summary = build_dashboard_summary([fast, slow, dead], [], orders)
    assert summary["at_risk_value"] == 50000.0
    assert summary["annual_carrying_cost"] == 10000.0
    assert summary["capital_recovered"] == 800.0  # Confirmed only — excludes Requested & Cancelled


def test_new_seven_column_csv_and_export_roundtrip():
    today = date(2026, 6, 1)
    csv_text = (
        "part_number,quantity,unit_cost,purchase_date,last_used_date,supplier,stop_production_date\n"
        "ATMEGA328P,250,180,2025-08-01,2025-11-15,Mouser India,2026-07-01\n"
        "LM358N,500,25,2026-01-10,2026-05-20,Deccan Microtech,\n"
    )
    rows, errors = parse_inventory_csv(csv_text, reference_date=today)
    assert not errors
    assert len(rows) == 2
    assert rows[0]["part_code"] == "ATMEGA328P"
    assert rows[0]["days_idle"] == 198
    assert rows[0]["stop_production_date"] == "2026-07-01"
    assert rows[1]["stop_production_date"] is None

    # Bad row reported cleanly
    bad_rows, bad_errors = parse_inventory_csv(
        "part_number,quantity,unit_cost,purchase_date,last_used_date,supplier\nBAD,-5,10,bad-date,2026-05-01,Mouser\n"
    )
    assert not bad_rows and len(bad_errors) == 1

    # Export -> re-import roundtrip works
    enriched = enrich_inventory_item({**rows[0], "id": 1}, reference_date=today)
    re_rows, re_errs = parse_inventory_csv(inventory_to_csv([enriched]), reference_date=today)
    assert not re_errs and re_rows[0]["part_code"] == "ATMEGA328P"

    usage_rows, u_errs = parse_usage_csv("part_code,month,qty_used\nESP32,2026-11,250\n")
    assert not u_errs and usage_rows[0]["qty_used"] == 250


def test_copilot_template_fallback_and_no_invented_buyers(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    buyers = find_matching_buyers(
        {"part_code": "STM32F407", "company": "Ananth EMS", "category": "Microcontroller"},
        inventory=[{"part_code": "OTHER", "company": "Kaveri Controls", "category": "Microcontroller", "industrial_area": "Hootagalli"}],
        listings=[],
        orders=[{"part_code": "STM32F407", "buyer_company": "Hebbal Labs", "qty": 50, "status": "Confirmed"}],
        quotes=[{"part_code": "STM32F407", "buyer_company": "Mysore Robotics", "qty": 100, "status": "Requested"}],
    )
    assert [b["company"] for b in buyers] == ["Mysore Robotics", "Hebbal Labs", "Kaveri Controls"]

    facts = {
        "part_code": "STM32F407", "part_name": "ARM MCU", "qty_to_list": 100, "health_tag": "Dead",
        "days_since_last_use": 210, "unit_cost": 500.0, "discount_pct": 35, "suggested_unit_price": 325.0,
        "suggested_total_value": 32500.0, "stop_production_date": "2026-07-01", "stop_production_soon": True,
        "company": "Ananth EMS", "industrial_area": "Hebbal", "matching_buyers": buyers,
        "recommended_action": "List 100 units at 35% off",
    }
    copy = copilot.generate_copilot_copy(facts)
    assert copy["source"] == "template"
    assert "325" in copy["draft_listing"]
    assert "Mysore Robotics" in copy["draft_message"]


def test_radar_suppliers_forecast_procurement_reuse_actions():
    today = date(2026, 6, 1)
    items = [
        enrich_inventory_item({"id": 1, "part_code": "OVER", "part_name": "A", "category": "PCB", "quantity": 10, "unit_price": 100, "days_idle": 200, "lifecycle_status": "EOL", "eol_date": (today - timedelta(days=5)).isoformat()}, reference_date=today),
        enrich_inventory_item({"id": 2, "part_code": "D30", "part_name": "B", "category": "Sensor", "quantity": 10, "unit_price": 100, "days_idle": 20, "lifecycle_status": "Active", "shelf_life_date": (today + timedelta(days=20)).isoformat()}, reference_date=today),
        enrich_inventory_item({"id": 3, "part_code": "D60", "part_name": "C", "category": "Sensor", "quantity": 10, "unit_price": 100, "days_idle": 110, "lifecycle_status": "Active", "shelf_life_date": (today + timedelta(days=45)).isoformat()}, reference_date=today),
        enrich_inventory_item({"id": 4, "part_code": "D90", "part_name": "D", "category": "Sensor", "quantity": 10, "unit_price": 100, "days_idle": 10, "lifecycle_status": "Active", "shelf_life_date": (today + timedelta(days=80)).isoformat()}, reference_date=today),
    ]
    alerts = evaluate_radar(items, reference_date=today)
    assert {a["part_code"]: a["alert_tier"] for a in alerts} == {"OVER": "Overdue", "D30": "30 Days", "D60": "60 Days", "D90": "90 Days"}
    assert {a["part_code"]: a["recommendation"] for a in alerts} == {"OVER": "Sell", "D30": "Sell", "D60": "Reuse", "D90": "Keep"}

    good = compute_supplier_score({"id": 1, "name": "TopSup", "city": "Mysore", "categories": "MCU", "total_orders": 20, "on_time_orders": 20, "defect_rate_pct": 0.0, "avg_delay_days": 0.0})
    bad = compute_supplier_score({"id": 2, "name": "SlowSup", "city": "Chennai", "categories": "MCU", "total_orders": 20, "on_time_orders": 8, "defect_rate_pct": 5.0, "avg_delay_days": 10.0})
    ranked = attach_supplier_alternatives([bad, good])
    assert next(s for s in ranked if s["id"] == 2)["suggested_alternatives"][0]["name"] == "TopSup"

    esp = enrich_inventory_item({"id": 10, "part_code": "ESP32", "part_name": "WiFi MCU", "category": "Microcontroller", "company": "Alpha EMS", "industrial_area": "Hebbal", "supplier_name": "SlowSup", "quantity": 100, "unit_price": 300.0, "days_idle": 15, "lifecycle_status": "Active", "lead_time_days": 14, "min_buffer_days": 30}, reference_date=today)
    usage = [{"month": f"2026-0{m}", "qty_used": q} for m, q in [(1, 80), (2, 100), (3, 120), (4, 140), (5, 160)]]
    fc = compute_demand_forecast(esp, usage, horizon_months=4, reference_date=today)
    assert len(fc["forecast"]) == 4 and fc["shortage_soon"] is True
    recs = build_procurement_advisor([esp], [fc], [{"id": 9, "part_code": "ESP32", "seller_company": "Peer", "industrial_area": "Hootagalli", "qty_available": 200, "ask_unit_price": 220.0, "original_unit_price": 300.0, "status": "Active"}], [bad], reference_date=today)
    assert recs[0]["action"] == "Buy Marketplace Surplus First"
    reuse = build_reuse_suggestions([esp, items[0]])
    assert reuse["summary"]["ewaste_avoided_kg"] > 0
    actions = build_action_center([items[0]], [], [fc], [], [bad], {})
    assert [a["rupee_impact"] for a in actions] == sorted([a["rupee_impact"] for a in actions], reverse=True)


def test_migration_preserves_existing_rows(tmp_path: Path):
    legacy = tmp_path / "legacy.db"
    c = sqlite3.connect(str(legacy))
    c.executescript("""
        CREATE TABLE inventory_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, part_code TEXT, part_name TEXT, category TEXT,
            company TEXT, industrial_area TEXT, supplier_name TEXT, project_name TEXT,
            quantity INTEGER, unit_price REAL, days_idle INTEGER, lifecycle_status TEXT,
            listed_on_market INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO inventory_items (part_code, part_name, category, company, industrial_area, supplier_name, project_name, quantity, unit_price, days_idle, lifecycle_status, listed_on_market)
        VALUES ('KEEP-ME', 'User Saved Part', 'Sensor', 'My Co', 'Hebbal', 'Mouser India', 'Proj X', 77, 250.0, 20, 'Active', 0);
        CREATE TABLE marketplace_listings (id INTEGER PRIMARY KEY AUTOINCREMENT, inventory_item_id INTEGER, part_code TEXT, part_name TEXT, category TEXT, seller_company TEXT, industrial_area TEXT, qty_available INTEGER, original_unit_price REAL, ask_unit_price REAL, condition_note TEXT, status TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE marketplace_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER, buyer_company TEXT, qty INTEGER, unit_price REAL, original_unit_price REAL, total_amount REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE suppliers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, city TEXT, total_orders INTEGER, on_time_orders INTEGER, defect_rate_pct REAL, avg_delay_days REAL);
    """)
    c.commit()
    c.close()

    db.init_db(legacy)
    c2 = sqlite3.connect(str(legacy))
    row = c2.execute("SELECT part_code, quantity FROM inventory_items WHERE part_code='KEEP-ME'").fetchone()
    cols = {r[1] for r in c2.execute("PRAGMA table_info(inventory_items)").fetchall()}
    c2.close()
    assert row == ("KEEP-ME", 77)
    assert {"purchase_date", "last_used_date", "stop_production_date"} <= cols


def test_copilot_publish_updates_listed_not_recovered(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_copilot.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    db.init_db(test_db)

    with TestClient(app_module.app) as client:
        # Unauthenticated bootstrap must return 401
        assert client.get("/api/bootstrap").status_code == 401
        # Sign in as full-access Demo ID for end-to-end hub flow
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200

        html = client.get("/").text
        assert "/static/copilot.js" in html
        assert "/static/auth.js" in html
        for label in ("Home", "Inventory", "Marketplace", "Suppliers", "Planning"):
            assert f"<span>{label}</span>" in html
        assert 'id="fab-ai"' in html

        before = client.get("/api/bootstrap").json()
        assert len(before["top_actions"]) == 3
        listed_before = before["summary"]["active_listing_value"]
        recovered_before = before["summary"]["capital_recovered"]

        # Create unlisted Dead stock via NEW 7-column CSV schema
        old_used = (date.today() - timedelta(days=220)).isoformat()
        stop_soon = (date.today() + timedelta(days=30)).isoformat()
        imp = client.post(
            "/api/inventory/import-csv",
            json={"csv_text": f"part_number,quantity,unit_cost,purchase_date,last_used_date,supplier,stop_production_date\nNEWDEAD,100,1000,2025-05-01,{old_used},Mouser India,{stop_soon}", "dry_run": False},
        )
        assert imp.status_code == 200 and imp.json()["imported_count"] == 1

        mid = client.get("/api/bootstrap").json()
        item = next(i for i in mid["inventory"] if i["part_code"] == "NEWDEAD")
        assert item["health_tag"] == "Dead"
        assert item["suggested_discount_pct"] == 35  # 25% Dead + 10% stop within 60 days

        # Copilot draft must NOT publish anything
        draft = client.post("/api/copilot/draft", json={"inventory_item_id": item["id"]})
        assert draft.status_code == 200
        d = draft.json()
        assert d["source"] == "template"
        assert d["suggested_unit_price"] == 650.0
        assert client.get("/api/bootstrap").json()["summary"]["active_listing_value"] == listed_before

        # Publish increases listed value, leaves capital_recovered UNCHANGED!
        pub = client.post(
            "/api/copilot/publish",
            json={"inventory_item_id": item["id"], "qty_to_list": 60, "ask_unit_price": 650.0, "draft_listing": d["draft_listing"]},
        )
        assert pub.status_code == 201
        listing_id = pub.json()["id"]

        after_pub = client.get("/api/bootstrap").json()
        assert after_pub["summary"]["active_listing_value"] == listed_before + 60 * 650.0
        assert after_pub["summary"]["capital_recovered"] == recovered_before

        # Confirmed sale finally increases capital_recovered AND deducts stock!
        sale = client.post(f"/api/marketplace/{listing_id}/buy", json={"buyer_company": "Mysuru Lab", "qty": 20})
        assert sale.status_code == 201
        after_sale = client.get("/api/bootstrap").json()
        assert after_sale["summary"]["capital_recovered"] == recovered_before + 20 * 650.0
        assert next(i for i in after_sale["inventory"] if i["id"] == item["id"])["quantity"] == 80

        # Oversell still blocked
        assert client.post(f"/api/marketplace/{listing_id}/buy", json={"buyer_company": "Big Buyer", "qty": 999}).status_code == 400

        # Cancelling order restores stock & drops capital_recovered back
        ord_id = sale.json()["id"]
        assert client.patch(f"/api/orders/{ord_id}/status", json={"status": "Cancelled"}).status_code == 200
        after_cancel = client.get("/api/bootstrap").json()
        assert after_cancel["summary"]["capital_recovered"] == recovered_before
        assert next(i for i in after_cancel["inventory"] if i["id"] == item["id"])["quantity"] == 100


def test_ai_chat_persists_and_uses_live_data(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_ai_chat.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db.init_db(test_db)

    with TestClient(app_module.app) as client:
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        html = client.get("/").text
        assert "<span>Ask AI</span>" in html
        assert "/static/ai_chat.js" in html

        r_hi = client.post("/api/ai/chat", json={"message": "hi"})
        r_cap = client.post("/api/ai/chat", json={"message": "what can u do"})
        r_cap2 = client.post("/api/ai/chat", json={"message": "wat u can do?"})
        assert r_hi.status_code == 200 and r_cap.status_code == 200 and r_cap2.status_code == 200
        assert r_hi.json()["reply"] != r_cap.json()["reply"]
        assert "Sell priorities" in r_cap.json()["reply"]
        assert "Sell priorities" in r_cap2.json()["reply"]

        r_area = client.post("/api/ai/chat", json={"message": "Show Hebbal stock"})
        assert "Hebbal" in r_area.json()["reply"]

        r_disc = client.post("/api/ai/chat", json={"message": "How are discounts calculated?"})
        assert "25%" in r_disc.json()["reply"]

        r1 = client.post("/api/ai/chat", json={"message": "What should I sell first?"})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["source"] == "template"
        assert "PCB-SMGW-4L-R2" in b1["reply"]
        assert any(a["type"] == "fix" for a in b1["actions"])

        r2 = client.post("/api/ai/chat", json={"message": "Tell me about STM32F407VGT6"})
        assert r2.status_code == 200
        assert "STM32F407VGT6" in r2.json()["reply"]
        assert "Slow" in r2.json()["reply"]

        r3 = client.post("/api/ai/chat", json={"message": "Which supplier is causing delays?"})
        assert r3.status_code == 200
        assert "GlobalSemi Direct" in r3.json()["reply"]

        hist = client.get("/api/ai/chat").json()
        assert len(hist["messages"]) == 16  # 8 user + 8 assistant

        assert client.delete("/api/ai/chat").status_code == 200
        assert client.get("/api/ai/chat").json()["messages"] == []


def test_five_unique_company_logins_and_demo_isolation(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_auth.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    db.init_db(test_db)

    creds = [
        ("ananth@hebbal-ems.in", "ananth123", "Ananth EMS Pvt Ltd"),
        ("kaveri@hootagalli-ctrl.in", "kaveri123", "Kaveri Controls LLP"),
        ("autosense@belagola.in", "auto123", "Mysore AutoSense"),
        ("chamundi@hootagalli.in", "chamundi123", "Chamundi Embedded"),
        ("drives@belagola.in", "drives123", "Belagola Drives"),
    ]
    seen_values = set()

    with TestClient(app_module.app) as client:
        assert client.get("/api/bootstrap").status_code == 401
        assert client.post("/api/auth/login", json={"email": "ananth@hebbal-ems.in", "password": "wrong"}).status_code == 401
        assert len(client.get("/api/auth/demo-accounts").json()["accounts"]) == 6

        for email, pw, expected_company in creds:
            res = client.post("/api/auth/login", json={"email": email, "password": pw})
            assert res.status_code == 200
            assert res.json()["user"]["company_name"] == expected_company

            boot = client.get("/api/bootstrap").json()
            assert boot["inventory"], f"{expected_company} should have inventory"
            assert all(i["company"] == expected_company for i in boot["inventory"])
            seen_values.add(boot["summary"]["total_value"])
            # Each company still sees peer Mysuru marketplace listings
            assert len(boot["listings"]) >= 4

            # Private Ask AI chat per company
            client.post("/api/ai/chat", json={"message": "hi"})
            assert len(client.get("/api/ai/chat").json()["messages"]) == 2
            client.post("/api/auth/logout")

        # All 5 companies have distinct stock totals
        assert len(seen_values) == 5

        # Demo ID sees all companies combined
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        demo_boot = client.get("/api/bootstrap").json()
        assert demo_boot["summary"]["total_skus"] == 10


def test_all_17_routes_require_auth(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_sec401.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    db.init_db(test_db)

    checks = [
        ("PUT", "/api/listings/1", {"ask_unit_price": 400}),
        ("POST", "/api/quotes/1/counter", {"counter_unit_price": 1000}),
        ("POST", "/api/quotes/1/respond", {"action": "accept"}),
        ("PATCH", "/api/orders/1/status", {"status": "Delivered"}),
        ("POST", "/api/changes", {"event_type": "Order Cancelled", "project_name": "P", "reason": "Test"}),
        ("POST", "/api/changes/1/resolve", None),
        ("POST", "/api/projects/list-all", {"project_name": "P"}),
        ("PATCH", "/api/inventory/1/radar-action", {"decision": "Keep"}),
        ("POST", "/api/suppliers", {"name": "NewSup", "city": "Mysuru"}),
        ("PUT", "/api/suppliers/1", {"city": "Bengaluru"}),
        ("POST", "/api/suppliers/1/deliveries", {"po_ref": "PO-1", "expected_date": "2026-06-01", "delivered_date": "2026-06-02", "qty_ordered": 10}),
        ("POST", "/api/usage", {"part_code": "STM32F407VGT6", "month": "2026-12", "qty_used": 10}),
        ("POST", "/api/usage/import-csv", {"csv_text": "part_code,month,qty_used\nX,2026-12,5"}),
        ("POST", "/api/procurement/plans", {"part_code": "X", "source_type": "Supplier PO", "source_name": "S", "qty": 10, "est_unit_price": 100}),
        ("PATCH", "/api/procurement/plans/1", {"status": "Approved"}),
        ("POST", "/api/actions/radar:1/status", {"status": "dismissed"}),
        ("POST", "/api/notifications/read-all", None),
    ]
    with TestClient(app_module.app) as client:
        for method, path, body in checks:
            resp = client.request(method, path, json=body) if body is not None else client.request(method, path)
            assert resp.status_code == 401, f"Expected 401 on {method} {path}, got {resp.status_code}"


def test_ownership_isolation_self_buy_and_forced_buyer(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_ownership.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    db.init_db(test_db)

    with TestClient(app_module.app) as client:
        # Sign in as Demo briefly to read real IDs
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        demo_boot = client.get("/api/bootstrap").json()
        ananth_listing = next(l for l in demo_boot["listings"] if l["seller_company"] == "Ananth EMS Pvt Ltd")
        peer_listing = next(l for l in demo_boot["listings"] if l["seller_company"] == "Belagola Drives")
        peer_item = next(i for i in demo_boot["inventory"] if i["company"] == "Belagola Drives")
        client.post("/api/auth/logout")

        # Sign in as Kaveri Controls LLP and create a scoped change event + procurement plan
        assert client.post("/api/auth/login", json={"email": "kaveri@hootagalli-ctrl.in", "password": "kaveri123"}).status_code == 200
        ev_id = client.post("/api/changes", json={"event_type": "Design Change", "project_name": "Industrial Telemetry Node", "reason": "Rev update"}).json()["id"]
        plan_id = client.post("/api/procurement/plans", json={"part_code": "ESP32-WROOM-32E", "source_type": "Supplier PO", "source_name": "Element14 ESDM", "qty": 50, "est_unit_price": 310}).json()["id"]
        client.post("/api/auth/logout")

        # Sign in as Ananth EMS Pvt Ltd
        assert client.post("/api/auth/login", json={"email": "ananth@hebbal-ems.in", "password": "ananth123"}).status_code == 200

        # Self-buy and self-quote blocked (400)
        assert client.post(f"/api/marketplace/{ananth_listing['id']}/buy", json={"buyer_company": "Spoof Co", "qty": 1}).status_code == 400
        assert client.post("/api/quotes", json={"listing_id": ananth_listing["id"], "buyer_company": "Spoof Co", "qty": 1, "offered_unit_price": 400}).status_code == 400

        # Cross-company writes blocked (403)
        assert client.put(f"/api/listings/{peer_listing['id']}", json={"ask_unit_price": 100}).status_code == 403
        assert client.patch(f"/api/inventory/{peer_item['id']}/radar-action", json={"decision": "Sell"}).status_code == 403
        assert client.post(f"/api/changes/{ev_id}/resolve").status_code == 403
        assert client.patch(f"/api/procurement/plans/{plan_id}", json={"status": "Approved"}).status_code == 403

        # Project bulk-list ignores other companies' parts
        res_list = client.post("/api/projects/list-all", json={"project_name": peer_item["project_name"]})
        assert res_list.status_code == 200 and res_list.json()["listed_count"] == 0

        # Buying peer listing forces buyer_company = signed-in company (ignores spoof!)
        order = client.post(f"/api/marketplace/{peer_listing['id']}/buy", json={"buyer_company": "Spoofed Buyer", "qty": 5})
        assert order.status_code == 201
        assert order.json()["buyer_company"] == "Ananth EMS Pvt Ltd"

        # Quote forces buyer_company, blocks seller-only accept, allows buyer cancel
        qt = client.post("/api/quotes", json={"listing_id": peer_listing["id"], "buyer_company": "Spoofed Buyer", "qty": 5, "offered_unit_price": 280})
        assert qt.status_code == 201
        assert qt.json()["buyer_company"] == "Ananth EMS Pvt Ltd"
        qid = qt.json()["id"]
        assert client.post(f"/api/quotes/{qid}/respond", json={"action": "accept"}).status_code == 403
        assert client.post(f"/api/quotes/{qid}/counter", json={"counter_unit_price": 290}).status_code == 403
        assert client.post(f"/api/quotes/{qid}/respond", json={"action": "cancel"}).status_code == 200

        # Company-scoped action state isolation
        ananth_boot = client.get("/api/bootstrap").json()
        ak = ananth_boot["actions"][0]["action_key"]
        assert client.post(f"/api/actions/{ak}/status", json={"status": "dismissed"}).json()["company_name"] == "Ananth EMS Pvt Ltd"
        ananth_after = client.get("/api/bootstrap").json()
        assert next(a for a in ananth_after["actions"] if a["action_key"] == ak)["status"] == "dismissed"
        client.post("/api/auth/logout")

        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        demo_after = client.get("/api/bootstrap").json()
        assert next(a for a in demo_after["actions"] if a["action_key"] == ak)["status"] == "open"


def test_normalized_integrity_supplier_and_ledger_reconciliation(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_integrity.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    db.init_db(test_db)

    def assert_reconciled(conn: sqlite3.Connection):
        # Zero orphan companies across tables
        comp_names = {r[0] for r in conn.execute("SELECT name FROM companies").fetchall()}
        for sql in (
            "SELECT DISTINCT company FROM inventory_items",
            "SELECT DISTINCT seller_company FROM marketplace_listings",
            "SELECT DISTINCT buyer_company FROM marketplace_orders",
            "SELECT DISTINCT buyer_company FROM marketplace_quotes",
            "SELECT DISTINCT company_name FROM users WHERE role='company'",
        ):
            orphans = {r[0] for r in conn.execute(sql).fetchall()} - comp_names
            assert not orphans, f"Orphan companies in {sql}: {orphans}"

        # Suppliers table matches supplier_deliveries exactly
        for sup in conn.execute("SELECT id, total_orders, on_time_orders, defect_rate_pct, avg_delay_days FROM suppliers").fetchall():
            drows = conn.execute("SELECT delay_days, qty_ordered, qty_defective FROM supplier_deliveries WHERE supplier_id = ?", (sup[0],)).fetchall()
            n = len(drows)
            on_time = sum(1 for d in drows if float(d[0]) <= 0)
            tot_q = sum(int(d[1]) for d in drows) or 1
            def_pct = round(sum(int(d[2]) for d in drows) / tot_q * 100.0, 2)
            avg_d = round(sum(max(0.0, float(d[0])) for d in drows) / n, 2)
            assert (sup[1], sup[2], round(sup[3], 2), round(sup[4], 2)) == (n, on_time, def_pct, avg_d)

        # Ledger SUM(qty_delta) equals inventory_items.quantity for every item
        for item in conn.execute("SELECT id, part_code, quantity FROM inventory_items").fetchall():
            tx_sum = conn.execute("SELECT COALESCE(SUM(qty_delta), 0) FROM stock_transactions WHERE inventory_item_id = ?", (item[0],)).fetchone()[0]
            assert tx_sum == item[2], f"Ledger mismatch for {item[1]}: tx={tx_sum}, inv={item[2]}"

    conn = sqlite3.connect(str(test_db))
    assert_reconciled(conn)
    conn.close()

    with TestClient(app_module.app) as client:
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        boot = client.get("/api/bootstrap").json()
        assert {"settings", "companies", "clusters", "capital_recovery_history", "purchase_orders", "stock_transactions"} <= set(boot.keys())
        assert boot["settings"]["annual_carrying_rate"] == 0.2
        assert boot["settings"]["scrap_recovery_rate"] == 0.25
        assert len(boot["capital_recovery_history"]) >= 1

        # Create item -> edit qty -> publish -> buy -> cancel -> log delivery
        created = client.post(
            "/api/inventory",
            json={"part_code": "LEDGER-IC", "part_name": "Ledger Test IC", "category": "Sensor", "quantity": 100, "unit_price": 200, "days_idle": 190},
        ).json()
        assert client.put(f"/api/inventory/{created['id']}", json={"quantity": 120}).status_code == 200
        lst = client.post("/api/copilot/publish", json={"inventory_item_id": created["id"], "qty_to_list": 50, "ask_unit_price": 150, "draft_listing": "Test listing text"}).json()
        ord_res = client.post(f"/api/marketplace/{lst['id']}/buy", json={"buyer_company": "Mysore Robotics Lab", "qty": 20}).json()
        assert client.patch(f"/api/orders/{ord_res['id']}/status", json={"status": "Cancelled"}).status_code == 200

        sup_id = boot["suppliers"][0]["id"]
        deliv = client.post(
            f"/api/suppliers/{sup_id}/deliveries",
            json={
                "po_ref": "PO-LIVE-999",
                "expected_date": (date.today() - timedelta(days=4)).isoformat(),
                "delivered_date": date.today().isoformat(),
                "qty_ordered": 100,
                "qty_defective": 2,
            },
        )
        assert deliv.status_code == 201
        assert deliv.json()["recent_deliveries"][0]["po_ref"] == "PO-LIVE-999"

    conn2 = sqlite3.connect(str(test_db))
    assert_reconciled(conn2)
    po_exists = conn2.execute("SELECT 1 FROM purchase_orders WHERE po_ref='PO-LIVE-999'").fetchone()
    assert po_exists is not None
    conn2.close()


def test_copilot_query_aware_retrieval_all_modules(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_retrieval.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    db.init_db(test_db)

    with TestClient(app_module.app) as client:
        assert client.post("/api/auth/login", json={"email": "demo@bulkbridge.in", "password": "demo123"}).status_code == 200
        boot = client.get("/api/bootstrap").json()

        r_mkt = copilot.retrieve_relevant_context("Show recent confirmed orders and peer listings", boot)
        assert {"marketplace_listings", "marketplace_orders", "marketplace_quotes"} <= set(r_mkt["data_sources"])
        assert "marketplace_orders_confirmed" in r_mkt["context"]

        r_sup = copilot.retrieve_relevant_context("Which PO deliveries were delayed?", boot)
        assert {"suppliers", "supplier_deliveries", "purchase_orders"} <= set(r_sup["data_sources"])
        assert r_sup["context"]["purchase_orders"]

        r_proj = copilot.retrieve_relevant_context("What cancelled project events exist?", boot)
        assert {"projects", "change_events"} <= set(r_proj["data_sources"])
        assert r_proj["context"]["change_events"]

        r_tx = copilot.retrieve_relevant_context("Show stock transaction ledger for STM32F407VGT6", boot)
        assert "stock_transactions" in r_tx["data_sources"]
        assert all(t["part_code"] == "STM32F407VGT6" for t in r_tx["context"]["stock_transactions_ledger"])

        r_reuse = copilot.retrieve_relevant_context("How much e-waste can we avoid?", boot)
        assert "reuse_playbook" in r_reuse["data_sources"]
        assert r_reuse["context"]["reuse_and_ewaste"]

        chat = client.post("/api/ai/chat", json={"message": "Show stock transaction ledger"})
        assert chat.status_code == 200
        assert "stock_transactions" in chat.json()["data_sources"]


def test_postgres_sql_translator_and_hybrid_row():
    sql, ret = db._translate_sql_for_pg("INSERT INTO inventory_items (part_code, notes) VALUES (?, 'why?')")
    assert sql == "INSERT INTO inventory_items (part_code, notes) VALUES (%s, 'why?') RETURNING id"
    assert ret is True

    sql_sess, ret_sess = db._translate_sql_for_pg("INSERT INTO sessions (token, user_id) VALUES (?, ?)")
    assert sql_sess == "INSERT INTO sessions (token, user_id) VALUES (%s, %s)"
    assert ret_sess is False

    sql_ign, ret_ign = db._translate_sql_for_pg("INSERT OR IGNORE INTO companies (name) VALUES (?)")
    assert sql_ign == "INSERT INTO companies (name) VALUES (%s) ON CONFLICT DO NOTHING"
    assert ret_ign is False

    sql_max, ret_max = db._translate_sql_for_pg("UPDATE inventory_items SET quantity = MAX(0, quantity - ?) WHERE id = ?")
    assert sql_max == "UPDATE inventory_items SET quantity = GREATEST(0, quantity - %s) WHERE id = %s"
    assert ret_max is False

    sql_beg, ret_beg = db._translate_sql_for_pg("BEGIN IMMEDIATE")
    assert sql_beg == "" and ret_beg is False

    row = db._HybridRow([("id", 7), ("name", "Ananth")])
    assert row[0] == 7 and row[1] == "Ananth"
    assert row["id"] == 7 and row["name"] == "Ananth"
    assert dict(row) == {"id": 7, "name": "Ananth"}
