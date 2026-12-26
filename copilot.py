"""Backend-only Recovery Copilot writer.

All numbers (days unused, health tag, discount %, suggested price, matching buyers)
are calculated strictly in logic.py and passed into this module. The LLM only writes
plain-English copy (2-sentence reason, draft listing, draft buyer message). If no
API key is set or the call fails, deterministic template text is returned instead.
"""

import json
import os
from typing import Any

import httpx

from logic import format_inr


def _resolve_llm_config() -> tuple[str | None, str | None, str | None]:
    """Read provider, API key, and model strictly from environment variables."""
    provider = (os.getenv("LLM_PROVIDER") or "").strip().lower() or None
    key = os.getenv("LLM_API_KEY") or None

    if not key:
        if os.getenv("GEMINI_API_KEY"):
            key = os.getenv("GEMINI_API_KEY")
            provider = provider or "gemini"
        elif os.getenv("OPENAI_API_KEY"):
            key = os.getenv("OPENAI_API_KEY")
            provider = provider or "openai"
        elif os.getenv("ANTHROPIC_API_KEY"):
            key = os.getenv("ANTHROPIC_API_KEY")
            provider = provider or "anthropic"
    elif not provider:
        provider = "gemini"

    model = (os.getenv("LLM_MODEL") or "").strip() or None
    if provider == "gemini":
        model = model or "gemini-flash-lite-latest"
    elif provider == "openai":
        model = model or "gpt-4o-mini"
    elif provider == "anthropic":
        model = model or "claude-3-5-haiku-latest"

    return provider, key, model


def build_template_copy(facts: dict[str, Any]) -> dict[str, str]:
    """Safe, plain-English fallback copy using ONLY pre-calculated facts."""
    code = facts["part_code"]
    name = facts["part_name"]
    qty = facts["qty_to_list"]
    health = facts["health_tag"]
    days = facts["days_since_last_use"]
    unit_cost = format_inr(facts["unit_cost"])
    ask = format_inr(facts["suggested_unit_price"])
    disc = facts["discount_pct"]
    total = format_inr(facts["suggested_total_value"])
    area = facts["industrial_area"]
    seller = facts["company"]
    stop_date = facts.get("stop_production_date")
    buyers = facts.get("matching_buyers") or []
    first_buyer = buyers[0]["company"] if buyers else "team"

    stop_sentence = (
        f" Production for this part is scheduled to stop on {stop_date}, so selling early avoids bigger losses."
        if facts.get("stop_production_soon") and stop_date
        else f" Selling at {disc}% off ({ask}/unit) helps recover {total} instead of letting it sit idle."
    )
    reason = f"This {health.lower()} stock of {qty} {code} units has not been used for {days} days.{stop_sentence}"

    stop_line = f" Stop-production date: {stop_date}." if stop_date else ""
    draft_listing = (
        f"Unused surplus: {qty} units of {code} ({name}) available in {area}, Mysuru from {seller}. "
        f"Offered at {ask}/unit ({disc}% off original cost of {unit_cost}/unit) — total lot value {total}.{stop_line} "
        f"Ready for local pickup or dispatch after confirmation."
    )

    draft_message = (
        f"Hello {first_buyer}, we have {qty} unused units of {code} ({name}) ready at our {area}, Mysuru unit. "
        f"We are offering them at {ask}/unit ({disc}% off {unit_cost}/unit, total {total}). "
        f"Please reply if you would like to inspect the batch or request a quote."
    )

    return {"reason": reason, "draft_listing": draft_listing, "draft_message": draft_message}


def _build_prompt(facts: dict[str, Any]) -> str:
    safe_facts = {
        "part_code": facts["part_code"],
        "part_name": facts["part_name"],
        "qty_to_list": facts["qty_to_list"],
        "health_tag": facts["health_tag"],
        "days_since_last_use": facts["days_since_last_use"],
        "unit_cost_inr": format_inr(facts["unit_cost"]),
        "discount_pct": facts["discount_pct"],
        "suggested_unit_price_inr": format_inr(facts["suggested_unit_price"]),
        "suggested_total_value_inr": format_inr(facts["suggested_total_value"]),
        "stop_production_date": facts.get("stop_production_date"),
        "seller_company": facts["company"],
        "industrial_area": facts["industrial_area"],
        "matching_buyers": [b["company"] for b in (facts.get("matching_buyers") or [])],
        "recommended_action": facts["recommended_action"],
    }
    return (
        "You are writing short plain-English sales text for a small electronics manufacturer in Mysuru.\n"
        "STRICT RULES:\n"
        "- Use ONLY the supplied facts JSON below.\n"
        "- Do NOT invent prices, dates, quantities, discounts, certifications, or buyer names.\n"
        "- Return ONLY valid JSON with keys: reason, draft_listing, draft_message.\n"
        "- reason: exactly 2 plain-English sentences explaining why to act now.\n"
        "- draft_listing: 2-3 sentences for the marketplace listing.\n"
        "- draft_message: short polite message to the first matching buyer (or 'team' if none).\n\n"
        f"FACTS:\n{json.dumps(safe_facts, ensure_ascii=False)}"
    )


def _extract_json_block(text: str) -> dict[str, str] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(line for line in lines if not line.strip().startswith("```")).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not all(isinstance(parsed.get(k), str) and parsed[k].strip() for k in ("reason", "draft_listing", "draft_message")):
        return None
    return {
        "reason": parsed["reason"].strip(),
        "draft_listing": parsed["draft_listing"].strip(),
        "draft_message": parsed["draft_message"].strip(),
    }


def llm_status() -> dict[str, Any]:
    """Expose safe status metadata without ever returning an API key."""
    provider, api_key, model = _resolve_llm_config()
    if api_key and provider:
        return {"enabled": True, "provider": provider, "model": model, "source": "llm"}
    return {"enabled": False, "provider": None, "model": None, "source": "template"}


def _call_llm_raw(prompt: str, max_tokens: int = 500) -> tuple[str, str, str]:
    """Call configured backend LLM provider using env vars only."""
    provider, api_key, model = _resolve_llm_config()
    if not api_key or not provider:
        raise RuntimeError("No LLM API key configured")

    with httpx.Client(timeout=25.0) as client:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            resp = client.post(
                url,
                params={"key": api_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"], provider, str(model)
        if provider == "openai":
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.25},
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"], provider, str(model)
        if provider == "anthropic":
            resp = client.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                json={"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]},
            )
            resp.raise_for_status()
            return resp.json()["content"][0]["text"], provider, str(model)
        raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")


def generate_copilot_copy(facts: dict[str, Any]) -> dict[str, Any]:
    """Generate reason, listing, and buyer message via backend LLM or template fallback."""
    provider, api_key, _model = _resolve_llm_config()
    if not api_key or not provider:
        copy = build_template_copy(facts)
        return {**copy, "source": "template", "note": "Template text (set LLM_API_KEY to enable LLM writing)."}

    try:
        raw_text, used_provider, used_model = _call_llm_raw(_build_prompt(facts), max_tokens=450)
        parsed = _extract_json_block(raw_text)
        if not parsed:
            raise ValueError("LLM response was not valid JSON with required keys")
        return {**parsed, "source": "llm", "note": f"Written by {used_provider} ({used_model}) using verified app numbers."}
    except Exception:
        copy = build_template_copy(facts)
        return {**copy, "source": "template", "note": "LLM call failed — showing template text."}


def retrieve_relevant_context(message: str, data: dict[str, Any]) -> dict[str, Any]:
    """Query-aware retrieval across all 6 Bulk Bridge modules with explicit financial tags."""
    s = data["summary"]
    q = _normalize_query(message or "")
    words = set(q.split())
    user = data.get("user") or {}
    sources: list[str] = ["inventory_items", "app_settings"]
    reuse_sum = (data.get("reuse") or {}).get("summary") or {}

    ctx: dict[str, Any] = {
        "account_scope": user.get("company_name") or "All Mysuru Companies",
        "account_role": user.get("role") or "demo",
        "settings": {
            "annual_carrying_rate_pct": round(float(s.get("annual_carrying_rate", 0.2)) * 100),
            "scrap_recovery_rate_pct": round(float(s.get("scrap_recovery_rate", 0.25)) * 100),
        },
        "financials_by_stage": {
            "actual_total_stock_value_inr": format_inr(s["total_value"]),
            "actual_slow_plus_dead_value_inr": format_inr(s["at_risk_value"]),
            "actual_annual_carrying_cost_slow_dead_inr": format_inr(s["annual_carrying_cost"]),
            "projected_reuse_recovery_inr": format_inr(reuse_sum.get("estimated_recovery", 0)),
            "listed_on_marketplace_open_inr": format_inr(s["active_listing_value"]),
            "quoted_pending_buyer_offers_inr": format_inr(s.get("open_quote_value", 0)),
            "confirmed_capital_recovered_inr": format_inr(s["capital_recovered"]),
            "confirmed_buyer_savings_inr": format_inr(s.get("buyer_savings", 0)),
            "ewaste_avoided_kg_projected": s.get("ewaste_avoided_kg", 0),
        },
        "counts": {
            "total_skus": s["total_skus"],
            "health_counts": s["health_counts"],
            "active_listings": s["active_listings_count"],
            "pending_quotes": s["pending_quotes_count"],
            "urgent_radar": s["urgent_radar_count"],
        },
        "top_actions": [
            {
                "title": a["title"],
                "category": a["category"],
                "detail": a["detail"],
                "impact_inr": format_inr(a["rupee_impact"]),
                "status": a["status"],
            }
            for a in (data.get("top_actions") or [])
        ],
    }

    matched_item = _find_mentioned_item(message or "", data.get("inventory") or [])
    matched_area = next((a for a in ("hebbal", "hootagalli", "belagola") if a in q), None)
    broad = not q or any(k in q for k in ("summary", "overview", "status", "report", "all", "sell first", "priority", "urgent", "stuck", "dead", "slow", "fast", "hi", "hello", "what can you do"))

    want_market = broad or any(k in q for k in ("market", "list", "listing", "order", "sale", "sold", "buyer", "quote", "peer", "offer", "recover", "price", "discount"))
    want_suppliers = broad or any(k in q for k in ("supplier", "vendor", "delay", "late", "defect", "reliable", "delivery", "deliveries", "po", "purchase order"))
    want_projects = any(k in q for k in ("cancel", "design change", "project", "bom", "revision", "revised", "gateway"))
    want_planning = broad or any(k in q for k in ("forecast", "short", "run out", "stockout", "stock-out", "reorder", "buy", "procure", "plan", "demand", "overstock"))
    want_reuse = any(k in q for k in ("waste", "ewaste", "e-waste", "reuse", "sustain", "channel", "resale", "scrap", "recycle"))
    want_radar = broad or any(k in q for k in ("expir", "eol", "stop", "obsolet", "radar", "shelf"))
    want_ledger = any(k in q for k in ("transaction", "ledger", "history", "movement", "audit", "adjust", "log")) or bool(matched_item)

    inv_pool = data.get("inventory") or []
    if matched_item:
        inv_slice = [matched_item]
    elif matched_area:
        inv_slice = [i for i in inv_pool if (i.get("industrial_area") or "").lower() == matched_area]
    else:
        inv_slice = inv_pool[:12]

    ctx["inventory_items"] = [
        {
            "part_code": i["part_code"],
            "part_name": i["part_name"],
            "category": i["category"],
            "health": i["health_tag"],
            "days_since_last_use": i["days_idle"],
            "qty_actual": i["quantity"],
            "unlisted_qty": i["remaining_unlisted_qty"],
            "unit_cost_actual_inr": format_inr(i["unit_price"]),
            "discount_pct_rule": i["suggested_discount_pct"],
            "suggested_price_projected_inr": format_inr(i["suggested_unit_price"]),
            "stock_value_actual_inr": format_inr(i["original_value"]),
            "stop_production_date": i.get("stop_production_date") or i.get("eol_date"),
            "supplier": i["supplier_name"],
            "company": i["company"],
            "area": i["industrial_area"],
            "project": i.get("project_name"),
        }
        for i in inv_slice
    ]

    if want_market:
        sources.extend(["marketplace_listings", "marketplace_orders", "marketplace_quotes"])
        listings = data.get("listings") or []
        if matched_item:
            listings = [l for l in listings if l["part_code"] == matched_item["part_code"]] or listings[:6]
        ctx["marketplace_listings_open"] = [
            {
                "id": l["id"],
                "part_code": l["part_code"],
                "seller": l["seller_company"],
                "area": l["industrial_area"],
                "qty": l["qty_available"],
                "ask_inr": format_inr(l["ask_unit_price"]),
                "orig_inr": format_inr(l["original_unit_price"]),
                "discount_pct": l.get("discount_pct"),
                "status": l["status"],
                "is_own_listing": bool(l.get("is_own_listing")),
            }
            for l in listings[:10]
        ]
        ctx["marketplace_orders_confirmed"] = [
            {
                "id": o["id"],
                "part_code": o["part_code"],
                "buyer": o["buyer_company"],
                "seller": o["seller_company"],
                "qty": o["qty"],
                "confirmed_total_inr": format_inr(o["total_amount"]),
                "status": o["status"],
                "date": str(o.get("created_at") or "")[:10],
            }
            for o in (data.get("orders") or [])[:10]
        ]
        ctx["marketplace_quotes_quoted"] = [
            {
                "id": qt["id"],
                "part_code": qt["part_code"],
                "buyer": qt["buyer_company"],
                "qty": qt["qty"],
                "status": qt["status"],
                "quoted_unit_inr": format_inr(qt["counter_unit_price"] or qt["offered_unit_price"]),
            }
            for qt in (data.get("quotes") or [])[:10]
        ]

    if want_suppliers:
        sources.extend(["suppliers", "supplier_deliveries", "purchase_orders"])
        ctx["suppliers"] = [
            {
                "name": sup["name"],
                "city": sup["city"],
                "score": sup["reliability_score"],
                "risk": sup["risk_level"],
                "on_time_orders": f"{sup['on_time_orders']}/{sup['total_orders']}",
                "on_time_pct": sup["on_time_rate"],
                "defect_rate_pct": sup["defect_rate_pct"],
                "avg_delay_days": sup["avg_delay_days"],
                "recent_deliveries": [
                    {
                        "po_ref": d["po_ref"],
                        "delay_days": d["delay_days"],
                        "qty_ordered": d["qty_ordered"],
                        "qty_defective": d["qty_defective"],
                        "delivered_date": d["delivered_date"],
                    }
                    for d in (sup.get("recent_deliveries") or [])[:3]
                ],
            }
            for sup in (data.get("suppliers") or [])
        ]
        po_rows = data.get("purchase_orders") or []
        if matched_item:
            po_rows = [p for p in po_rows if p["part_code"] == matched_item["part_code"]] or po_rows[:8]
        ctx["purchase_orders"] = [
            {
                "po_ref": p["po_ref"],
                "supplier": p.get("supplier_name"),
                "part_code": p["part_code"],
                "qty": p["qty_ordered"],
                "status": p["status"],
                "expected_date": p["expected_date"],
            }
            for p in po_rows[:10]
        ]

    if want_projects:
        sources.extend(["projects", "change_events"])
        ctx["projects"] = [
            {
                "project_name": p["project_name"],
                "parts_count": p["parts_count"],
                "actual_total_value_inr": format_inr(p["total_value"]),
                "projected_recovery_inr": format_inr(p["peer_recovery_total"]),
                "unlisted_count": p["unlisted_count"],
                "events": [{"type": e["event_type"], "reason": e["reason"], "status": e["status"]} for e in (p.get("events") or [])],
            }
            for p in (data.get("projects") or [])[:8]
        ]
        ctx["change_events"] = [
            {
                "event_type": ev["event_type"],
                "project_name": ev["project_name"],
                "reason": ev["reason"],
                "affected_part_codes": ev["affected_part_codes"],
                "replacement": ev["replacement_part_code"],
                "status": ev["status"],
            }
            for ev in (data.get("change_events") or [])[:8]
        ]

    if want_planning:
        sources.extend(["monthly_usage", "procurement_plans"])
        fcs = data.get("forecasts") or []
        if matched_item:
            fcs = [f for f in fcs if f["part_code"] == matched_item["part_code"]]
        elif not ("forecast" in words or "demand" in words):
            fcs = [f for f in fcs if f.get("shortage_soon") or f.get("overstock_flag")] or fcs[:6]
        ctx["forecasts_statistical"] = [
            {
                "part_code": f["part_code"],
                "avg_monthly": f["avg_monthly_demand"],
                "trend": f"{f['trend_label']} ({f['trend_pct']:+.1f}%)",
                "days_of_cover": f["days_of_cover"],
                "stockout_date_projected": f["stockout_date"],
                "reorder_level": f["reorder_level"],
                "safety_stock": f["safety_stock"],
                "shortage_soon": bool(f.get("shortage_soon")),
            }
            for f in fcs[:8]
        ]
        ctx["procurement_recommendations"] = [
            {
                "part_code": r["part_code"],
                "action": r["action"],
                "source_type": r["source_type"],
                "qty": r["recommended_qty"],
                "buy_when": r["buy_when"],
                "projected_savings_inr": format_inr(r["est_savings"]),
            }
            for r in (data.get("procurement") or [])[:8]
            if r["recommended_qty"] > 0 or matched_item
        ]
        ctx["saved_procurement_plans"] = [
            {"id": p["id"], "part_code": p["part_code"], "source_type": p["source_type"], "qty": p["qty"], "status": p["status"], "total_inr": format_inr(p["total_cost"])}
            for p in (data.get("procurement_plans") or [])[:6]
        ]

    if want_reuse:
        sources.append("reuse_playbook")
        reuse_items = (data.get("reuse") or {}).get("items") or []
        if matched_item:
            reuse_items = [x for x in reuse_items if x["part_code"] == matched_item["part_code"]] or reuse_items[:6]
        ctx["reuse_and_ewaste"] = [
            {
                "part_code": x["part_code"],
                "projected_recovery_inr": format_inr(x["estimated_recovery"]),
                "extra_over_scrap_inr": format_inr(x["extra_over_scrap"]),
                "ewaste_avoided_kg": x["ewaste_avoided_kg"],
                "applications": x["applications"],
                "channels": x["channels"],
            }
            for x in reuse_items[:6]
        ]

    if want_radar:
        sources.append("radar_alerts")
        ctx["radar_alerts"] = [
            {
                "part_code": r["part_code"],
                "alert_tier": r["alert_tier"],
                "trigger": r["trigger_summary"],
                "recommendation": r["recommendation"],
            }
            for r in (data.get("radar_items") or [])[:8]
        ]

    if want_ledger:
        sources.append("stock_transactions")
        txs = data.get("stock_transactions") or []
        if matched_item:
            txs = [t for t in txs if t["part_code"] == matched_item["part_code"]]
        ctx["stock_transactions_ledger"] = [
            {
                "event_date": t["event_date"],
                "part_code": t["part_code"],
                "tx_type": t["tx_type"],
                "qty_delta": t["qty_delta"],
                "ref": f"{t['ref_type']}:{t['ref_id']}",
                "notes": t["notes"],
            }
            for t in txs[:12]
        ]

    # Deduplicate while preserving order
    dedup_sources = list(dict.fromkeys(sources))
    return {"context": ctx, "data_sources": dedup_sources}


def build_inventory_chat_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    """Compact verified snapshot of live inventory data fed to the Ask AI chat."""
    return retrieve_relevant_context("", data)["context"]


def _find_mentioned_item(message: str, inventory: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = message.lower()
    for item in inventory:
        code = item["part_code"].lower()
        prefix = code.split("-")[0]
        if code in needle or (len(prefix) >= 4 and prefix in needle) or item["part_name"].lower() in needle:
            return item
    return None


_SHORTHAND_MAP = {
    "u": "you", "ur": "your", "r": "are", "wat": "what", "wht": "what",
    "abt": "about", "hw": "how", "pls": "please", "plz": "please",
    "qty": "quantity", "amt": "amount", "wch": "which", "whch": "which",
    "shld": "should", "hv": "have", "knw": "know", "msg": "message",
    "info": "about", "im": "i am", "dont": "don't", "cant": "can't",
}


def _normalize_query(text: str) -> str:
    """Normalize common chat shorthand so 'what can u do' matches naturally."""
    cleaned = text.strip().lower()
    for ch in ("?", "!", ".", ",", ";", ":", '"', "'", "(", ")"):
        cleaned = cleaned.replace(ch, " ")
    tokens = [_SHORTHAND_MAP.get(tok, tok) for tok in cleaned.split() if tok]
    return " ".join(tokens)


def local_inventory_chat_reply(message: str, data: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Deterministic plain-English answers using ONLY verified SQLite numbers."""
    raw = message.strip()
    q = _normalize_query(raw)
    words = set(q.split())
    s = data["summary"]
    actions: list[dict[str, Any]] = []

    # 0a. Greetings & small talk
    if q in ("hi", "hii", "hiii", "hello", "hey", "heyy", "namaste", "good morning", "good afternoon", "good evening", "yo", "sup"):
        return (
            f"Hi! I am your Bulk Bridge inventory assistant. You currently have **{s['total_skus']} parts** tracked "
            f"with **{format_inr(s['at_risk_value'])}** stuck in Slow + Dead stock.\n\n"
            "Ask me anything like **\"What should I sell first?\"**, **\"Any late suppliers?\"**, or **\"What can you do?\"**.",
            [{"type": "jump", "label": "Open Home", "page": "overview"}],
        )

    if any(k in q for k in ("how are you", "how is it going")):
        return (
            f"Ready to help! Right now **{format_inr(s['at_risk_value'])}** is stuck in Slow + Dead stock "
            f"and **{len(data.get('top_actions') or [])}** urgent actions are on Home. What would you like to check?",
            [{"type": "jump", "label": "Open Home", "page": "overview"}],
        )

    # 0b. Capabilities / Help (matches 'what can u do', 'what u can do', 'wat can you do', 'help', etc.)
    if (
        any(k in q for k in ("what can you do", "what you can do", "what do you do", "how do you work", "help", "feature", "capabilities", "menu", "who are you"))
        or ("what" in words and "you" in words and "do" in words)
    ):
        return (
            "I answer questions directly from your live SQLite inventory database — no numbers are guessed:\n"
            "- **Sell priorities:** Ask *\"What should I sell first?\"*\n"
            "- **Slow & Dead stock:** Ask *\"How much money is stuck?\"* or *\"Show dead stock\"*\n"
            "- **Pricing & discounts:** Ask *\"How are discounts calculated?\"*\n"
            "- **Shortages & buying:** Ask *\"Which parts may run out?\"* or *\"What should I buy?\"*\n"
            "- **Suppliers & delays:** Ask *\"Which supplier is causing delays?\"*\n"
            "- **Cluster or part lookup:** Ask *\"Show Hebbal stock\"*, *\"Show PCBs\"*, or *\"Tell me about STM32F407VGT6\"*\n"
            "- **Quotes, orders & e-waste:** Ask *\"Open quotes\"* or *\"How can I reduce e-waste?\"*\n\n"
            "Note: Set `LLM_API_KEY` (or `GEMINI_API_KEY`) to enable free-form LLM conversation.",
            [
                {"type": "jump", "label": "Open Inventory", "page": "inventory"},
                {"type": "jump", "label": "Open Marketplace", "page": "marketplace"},
            ],
        )

    # 0c. Thanks / closing
    if q in ("thanks", "thank you", "thx", "ty", "ok", "okay", "cool", "great", "nice", "got it", "bye"):
        return (
            "You're welcome! Let me know if you want to check a specific part code, supplier score, or discount rule.",
            [],
        )

    # 1. Specific part lookup
    matched = _find_mentioned_item(message, data["inventory"])
    if matched:
        stop = matched.get("stop_production_date") or matched.get("eol_date")
        stop_txt = f" Stop-production date: {stop}." if stop else ""
        fc = next((f for f in data["forecasts"] if f["part_code"] == matched["part_code"]), None)
        fc_txt = f" Forecast trend: {fc['trend_label']} ({fc['days_of_cover']} days of cover)." if fc else ""
        if matched["remaining_unlisted_qty"] > 0 and matched["health_tag"] in ("Slow", "Dead"):
            advice = f"Recommended: list {matched['remaining_unlisted_qty']} unlisted units at {matched['suggested_discount_pct']}% off ({format_inr(matched['suggested_unit_price'])}/u)."
            actions.append({"type": "fix", "label": f"Fix {matched['part_code']}", "inventory_item_id": matched["id"]})
        elif matched["remaining_unlisted_qty"] == 0:
            advice = "All available units are already listed — watch Marketplace quotes."
            actions.append({"type": "jump", "label": "Open Marketplace", "page": "marketplace"})
        else:
            advice = "Fast-moving stock — keep on hand and monitor reorder levels."
            actions.append({"type": "jump", "label": "Open Forecasting", "page": "planning", "sub": "forecasting"})
        reply = (
            f"{matched['part_code']} ({matched['part_name']}) is tagged **{matched['health_tag']}** "
            f"({matched['days_idle']} days since last use). You have {matched['quantity']} units "
            f"worth {format_inr(matched['original_value'])} at {format_inr(matched['unit_price'])}/u.{stop_txt}{fc_txt}\n\n"
            f"Suggestion: {advice}"
        )
        return reply, actions

    # 1b. Industrial area cluster lookup (Hebbal / Hootagalli / Belagola)
    for area in ("hebbal", "hootagalli", "belagola"):
        if area in q:
            rows = [i for i in data["inventory"] if i["industrial_area"].lower() == area]
            total = sum(i["original_value"] for i in rows)
            stuck = sum(i["original_value"] for i in rows if i["health_tag"] in ("Slow", "Dead"))
            lines = [f"- **{i['part_code']}** ({i['health_tag']}, {i['quantity']} u) — {format_inr(i['original_value'])}" for i in rows[:5]]
            return (
                f"**{area.title()}** cluster holds **{len(rows)} parts** worth **{format_inr(total)}** "
                f"(**{format_inr(stuck)}** in Slow + Dead stock):\n" + "\n".join(lines),
                [{"type": "jump", "label": "Open Inventory", "page": "inventory", "sub": "health"}],
            )

    # 1c. Category lookup (PCB, sensor, microcontroller, RF, power, analog, storage)
    cat_aliases = {
        "pcb": "PCB",
        "sensor": "Sensor",
        "microcontroller": "Microcontroller",
        "mcu": "Microcontroller",
        "wireless": "RF & Wireless",
        "rf": "RF & Wireless",
        "power": "Power IC",
        "analog": "Analog IC",
        "storage": "Storage",
        "ssd": "Storage",
    }
    for alias, cat_name in cat_aliases.items():
        if alias in words or f"{alias}s" in words:
            rows = [i for i in data["inventory"] if i["category"] == cat_name]
            if rows:
                total = sum(i["original_value"] for i in rows)
                lines = [f"- **{i['part_code']}** ({i['health_tag']}, {i['days_idle']}d unused): {i['quantity']} u · {format_inr(i['original_value'])}" for i in rows]
                return f"**{cat_name}** stock — **{len(rows)} part(s)** worth **{format_inr(total)}**:\n" + "\n".join(lines), [
                    {"type": "jump", "label": "Open Inventory", "page": "inventory", "sub": "health"}
                ]

    # 2. Sell first / urgent / priority / fix
    if any(k in q for k in ("sell first", "priority", "urgent", "top", "recover", "what should i do", "suggest", "recommend", "action")):
        top = data.get("top_actions") or []
        if not top:
            return "Everything urgent is cleared right now! Your stock looks up to date.", [{"type": "jump", "label": "Open Home", "page": "overview"}]
        lines = [f"- **{a['title']}** — est. impact {format_inr(a['rupee_impact'])}" for a in top]
        for a in top:
            if a.get("inventory_item_id"):
                actions.append({"type": "fix", "label": f"Fix {a['part_code']}", "inventory_item_id": a["inventory_item_id"], "action_key": a["action_key"]})
        actions.append({"type": "jump", "label": "Open All Actions", "page": "planning", "sub": "actions"})
        return "Here are your top priorities ranked by rupee impact:\n" + "\n".join(lines) + "\n\nClick a button below to open the Recovery Copilot with a draft listing.", actions

    # 2b. Discount & pricing rules
    if any(k in q for k in ("discount", "price", "pricing", "how much should")):
        examples = [i for i in data["inventory"] if i["suggested_discount_pct"] > 0][:3]
        lines = [f"- **{i['part_code']}** ({i['health_tag']}): {i['suggested_discount_pct']}% off → **{format_inr(i['suggested_unit_price'])}/u** (cost {format_inr(i['unit_price'])})" for i in examples]
        return (
            "Suggested discounts are calculated in Python code (never by the LLM):\n"
            "- **Fast (0–90 days):** 0% base\n"
            "- **Slow (91–180 days):** 10% base\n"
            "- **Dead (181+ days):** 25% base\n"
            "- **Stop-production bonus:** +10 points if stop-production is within 60 days\n\n"
            "Live examples:\n" + "\n".join(lines),
            [{"type": "jump", "label": "Open Inventory", "page": "inventory", "sub": "health"}],
        )

    carry_pct = round(float(s.get("annual_carrying_rate", 0.2)) * 100)
    # 3. Dead / slow / stuck money / carrying cost
    if any(k in q for k in ("dead", "slow", "stuck", "carrying", "holding", "idle", "money", "loss")):
        risky = sorted(
            [i for i in data["inventory"] if i["health_tag"] in ("Dead", "Slow")],
            key=lambda i: i["original_value"],
            reverse=True,
        )[:4]
        lines = [
            f"- **{i['part_code']}** ({i['health_tag']}, {i['days_idle']}d unused): {format_inr(i['original_value'])}, suggested -{i['suggested_discount_pct']}% ({format_inr(i['suggested_unit_price'])}/u)"
            for i in risky
        ]
        for i in risky:
            if i["remaining_unlisted_qty"] > 0:
                actions.append({"type": "fix", "label": f"Fix {i['part_code']}", "inventory_item_id": i["id"]})
                if len(actions) >= 2:
                    break
        actions.append({"type": "jump", "label": "Open Inventory", "page": "inventory", "sub": "health"})
        return (
            f"You have **{format_inr(s['at_risk_value'])}** stuck in Slow + Dead stock "
            f"({s['health_counts']['Slow']} Slow, {s['health_counts']['Dead']} Dead). "
            f"Yearly holding cost on that at-risk stock is **{format_inr(s['annual_carrying_cost'])}** ({carry_pct}% rate).\n"
            + "\n".join(lines),
            actions,
        )

    # 3b. Fast / healthy stock
    if any(k in q for k in ("fast", "healthy", "moving", "good stock")):
        fast_items = [i for i in data["inventory"] if i["health_tag"] == "Fast"]
        lines = [f"- **{i['part_code']}** ({i['days_idle']}d since use): {i['quantity']} u · {format_inr(i['original_value'])}" for i in fast_items[:5]]
        return (
            f"You have **{len(fast_items)} Fast-moving parts** (used within 0–90 days), worth **{format_inr(s['health_values']['Fast'])}**:\n"
            + "\n".join(lines),
            [{"type": "jump", "label": "Open Inventory", "page": "inventory", "sub": "health"}],
        )

    # 4. Shortage / run out / reorder / forecast / buy
    if any(k in q for k in ("short", "run out", "stock-out", "stockout", "forecast", "reorder", "buy", "procure", "low stock")):
        low = [f for f in data["forecasts"] if f.get("shortage_soon")]
        recs = [r for r in data["procurement"] if r["recommended_qty"] > 0][:3]
        if not low and not recs:
            return "No parts are flagged for an imminent shortage right now. You can adjust the 3–6 month forecast in Planning.", [{"type": "jump", "label": "Open Forecasting", "page": "planning", "sub": "forecasting"}]
        lines = [f"- **{f['part_code']}**: ~{f['days_of_cover']} days left (stock-out {f['stockout_date'] or 'soon'}, reorder at {f['reorder_level']} u)" for f in low[:4]]
        if recs:
            lines.append("")
            lines.append("Buy advisor (checks Marketplace surplus first):")
            for r in recs:
                lines.append(f"- **{r['part_code']}**: {r['recommended_qty']} u via {r['action']}" + (f" (saves {format_inr(r['est_savings'])})" if r["est_savings"] > 0 else ""))
        return "Here is your shortage and buying outlook:\n" + "\n".join(lines), [
            {"type": "jump", "label": "Open Forecasting", "page": "planning", "sub": "forecasting"},
            {"type": "jump", "label": "Open Procurement", "page": "planning", "sub": "procurement"},
        ]

    # 5. Suppliers / delays
    if any(k in q for k in ("supplier", "delay", "late", "defect", "reliable", "vendor")):
        risky = [sup for sup in data["suppliers"] if sup["risk_level"] != "Low Risk"]
        best = data["suppliers"][0] if data["suppliers"] else None
        lines = [f"- **{sup['name']}**: {sup['reliability_score']}/100 ({sup['risk_level']}, avg delay {sup['avg_delay_days']}d, defects {sup['defect_rate_pct']}%)" for sup in data["suppliers"][:5]]
        tip = f"\n\nBest alternative right now: **{best['name']}** ({best['reliability_score']}/100)." if best else ""
        if risky:
            tip += f" Watch **{', '.join(r['name'] for r in risky)}** for delays."
        return "Current supplier reliability scores (60% on-time, 25% quality, 15% delay):\n" + "\n".join(lines) + tip, [
            {"type": "jump", "label": "Open Suppliers", "page": "suppliers"}
        ]

    # 6. Expiry / stop-production / EOL
    if any(k in q for k in ("expir", "eol", "stop", "obsolet", "radar", "shelf")):
        radar = data["radar_items"][:4]
        if not radar:
            return "No parts are currently flagged on the Expiry & Stop-Production Radar.", [{"type": "jump", "label": "Open Radar", "page": "inventory", "sub": "radar"}]
        lines = [f"- **{r['part_code']}** ({r['alert_tier']}): {r['trigger_summary']} → Suggested: **{r['recommendation']}**" for r in radar]
        return "Upcoming stop-production and shelf-life alerts:\n" + "\n".join(lines), [{"type": "jump", "label": "Open Radar", "page": "inventory", "sub": "radar"}]

    # 7. E-waste / reuse / sustainability
    if any(k in q for k in ("waste", "ewaste", "e-waste", "reuse", "sustain", "channel", "resale")):
        rs = data["reuse"]["summary"]
        top_r = data["reuse"]["items"][:3]
        lines = [f"- **{x['part_code']}**: est. recovery {format_inr(x['estimated_recovery'])}, {x['ewaste_avoided_kg']} kg e-waste avoided" for x in top_r]
        return (
            f"Reusing or reselling slow/dead stock can avoid **{rs['ewaste_avoided_kg']} kg** of e-waste "
            f"and recover an estimated **{format_inr(rs['estimated_recovery'])}** ({format_inr(rs['extra_over_scrap'])} above scrap).\n"
            + "\n".join(lines),
            [{"type": "jump", "label": "Open Reuse & E-Waste", "page": "inventory", "sub": "reuse"}],
        )

    # 8. Cancelled orders / design changes / projects
    if any(k in q for k in ("cancel", "design change", "project", "bom", "gateway")):
        projs = data["projects"][:3]
        lines = [f"- **{p['project_name']}** ({p['parts_count']} parts): {format_inr(p['total_value'])} value · {p['unlisted_count']} unlisted" for p in projs]
        return "Top project BOMs right now:\n" + "\n".join(lines), [
            {"type": "jump", "label": "Open Cancellations", "page": "inventory", "sub": "cancellations"}
        ]

    # 8b. Stock transaction ledger / audit history
    if any(k in q for k in ("ledger", "transaction", "movement", "audit", "stock history")):
        txs = (data.get("stock_transactions") or [])[:6]
        if not txs:
            return "No stock transactions are logged for this account yet.", [{"type": "jump", "label": "Open Inventory", "page": "inventory"}]
        lines = [f"- **{t['event_date']}** · {t['part_code']} · `{t['tx_type']}` ({t['qty_delta']:+d} u) — {t['notes']}" for t in txs]
        return "Latest reconciled stock ledger entries:\n" + "\n".join(lines), [{"type": "jump", "label": "Open Inventory", "page": "inventory"}]

    # 9. Quotes / marketplace / sales
    if any(k in q for k in ("quote", "market", "order", "sale", "sold", "buyer", "list")):
        open_q = [qt for qt in data["quotes"] if qt["status"] in ("Requested", "Countered")]
        lines = [f"- **{qt['part_code']}** from {qt['buyer_company']}: {qt['qty']} u @ {format_inr(qt['counter_unit_price'] or qt['offered_unit_price'])}/u ({qt['status']})" for qt in open_q[:4]]
        q_block = ("\nOpen quotes waiting for reply:\n" + "\n".join(lines)) if lines else "\nNo open quotes right now."
        return (
            f"Listed on Marketplace: **{format_inr(s['active_listing_value'])}** across {s['active_listings_count']} listings. "
            f"Confirmed recovered capital: **{format_inr(s['capital_recovered'])}**."
            + q_block,
            [{"type": "jump", "label": "Open Marketplace", "page": "marketplace", "sub": "quotes"}],
        )

    # 10. Explicit summary / totals / report
    if any(k in q for k in ("summary", "total", "overview", "status", "report", "stats", "all stock", "inventory")):
        return (
            f"Inventory snapshot: **{s['total_skus']} parts** worth **{format_inr(s['total_value'])}** "
            f"({s['health_counts']['Fast']} Fast, {s['health_counts']['Slow']} Slow, {s['health_counts']['Dead']} Dead).\n"
            f"- Money stuck (Slow + Dead): **{format_inr(s['at_risk_value'])}**\n"
            f"- Holding cost / year: **{format_inr(s['annual_carrying_cost'])}**\n"
            f"- Listed on Marketplace: **{format_inr(s['active_listing_value'])}**\n"
            f"- Confirmed recovered capital: **{format_inr(s['capital_recovered'])}**",
            [{"type": "jump", "label": "Open Home", "page": "overview"}, {"type": "jump", "label": "Open Inventory", "page": "inventory"}],
        )

    # Honest fallback when running in local rule-based mode (no LLM key configured)
    return (
        f"I didn't match \"{raw}\" to a local rule yet — this chat is running in offline rule-based mode because no LLM API key (`LLM_API_KEY` or `GEMINI_API_KEY`) is set.\n\n"
        "Try one of these exact topics:\n"
        "- **\"What should I sell first?\"**\n"
        "- **\"How are discounts calculated?\"**\n"
        "- **\"Show Hebbal stock\"** or **\"Show PCBs\"**\n"
        "- **\"Any late suppliers?\"**\n"
        "- **\"Tell me about STM32F407VGT6\"**",
        [{"type": "jump", "label": "Open Home", "page": "overview"}, {"type": "jump", "label": "Open Inventory", "page": "inventory"}],
    )


def answer_inventory_chat(
    message: str,
    data: dict[str, Any],
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Answer user questions using query-aware DB retrieval + LLM or rule-based fallback."""
    retrieved = retrieve_relevant_context(message, data)
    sources = retrieved["data_sources"]
    fallback_text, quick_actions = local_inventory_chat_reply(message, data)
    provider, api_key, _model = _resolve_llm_config()
    if not api_key or not provider:
        return {
            "reply": fallback_text,
            "source": "template",
            "note": f"Rule-based reply from live SQLite ({len(sources)} sources consulted; set LLM_API_KEY for full LLM chat).",
            "actions": quick_actions,
            "data_sources": sources,
        }

    recent_turns = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in (history or [])[-6:]
    )
    prompt = (
        "You are Bulk Bridge's helpful inventory assistant for a small electronics manufacturer in Mysuru.\n"
        "STRICT RULES:\n"
        "- Answer in plain English, concise bullet points when helpful.\n"
        "- Use ONLY the verified DATABASE CONTEXT JSON below. Do NOT invent prices, quantities, dates, discounts, or buyer names.\n"
        "- Always distinguish ACTUAL stock values, PROJECTED estimates/forecasts, QUOTED offers, and CONFIRMED paid sales.\n"
        "- Never claim you published or changed anything — tell the user to click Publish or Fix this.\n\n"
        f"DATABASE CONTEXT (sources: {', '.join(sources)}):\n{json.dumps(retrieved['context'], ensure_ascii=False)}\n\n"
        f"RECENT CHAT:\n{recent_turns}\n\n"
        f"USER QUESTION: {message}"
    )
    try:
        reply_text, used_provider, used_model = _call_llm_raw(prompt, max_tokens=550)
        return {
            "reply": reply_text.strip(),
            "source": "llm",
            "note": f"Answered by {used_provider} ({used_model}) using {len(sources)} live DB sources.",
            "actions": quick_actions,
            "data_sources": sources,
        }
    except Exception:
        return {
            "reply": fallback_text,
            "source": "template",
            "note": "LLM call failed — answered using live SQLite rules.",
            "actions": quick_actions,
            "data_sources": sources,
        }
