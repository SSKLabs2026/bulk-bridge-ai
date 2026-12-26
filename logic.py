"""Deterministic rules, statistics, and recommendations for Bulk Bridge AI.

Every formula stays transparent and local in Python (zero LLM calls). Every
recommendation returns a `why` explanation so users know the exact rule used.
"""

import csv
import io
from datetime import date, timedelta
from typing import Any

ANNUAL_CARRYING_RATE = 0.20  # Midpoint of 15%–25% cited in the problem statement
SCRAP_RECOVERY_RATE = 0.25   # Typical low-recovery scrap/liquidation baseline

CATEGORY_WEIGHT_GRAMS = {
    "Microcontroller": 4.5,
    "Sensor": 2.0,
    "RF & Wireless": 11.0,
    "PCB": 45.0,
    "Power IC": 3.0,
    "Analog IC": 2.2,
    "Storage": 18.0,
    "Connector": 5.5,
    "Passive": 0.6,
}

REUSE_PLAYBOOK = {
    "Microcontroller": {
        "applications": [
            "Industrial PLC / RS-485 gateway controllers",
            "Engineering college embedded lab kits & final-year projects",
            "EV battery monitor & motor control prototypes",
        ],
        "channels": ["Mysore EMS Peers (B2B)", "Engineering Labs & Makerspaces (B2C)", "Refurbishment Brokers"],
        "resale_factor": 0.72,
    },
    "RF & Wireless": {
        "applications": [
            "Fleet GPS / cold-chain asset trackers",
            "Solar pump remote telemetry nodes",
            "Smart agriculture weather stations",
        ],
        "channels": ["IoT Hardware Startups (B2B)", "Mysore EMS Peers (B2B)", "Prototype Kits (B2C)"],
        "resale_factor": 0.78,
    },
    "Sensor": {
        "applications": [
            "HVAC & cleanroom environmental loggers",
            "Agri-tech soil/ambient monitoring kits",
            "Robotics & drone training kits",
        ],
        "channels": ["Mysore EMS Peers (B2B)", "STEM / Robotics Kits (B2C)", "Campus Research Labs"],
        "resale_factor": 0.80,
    },
    "PCB": {
        "applications": [
            "Repurpose bare boards as SMT test/reflow training panels",
            "Sell matched enclosure kits for Rev B maintenance spares",
            "Copper recovery via certified e-waste recycler (last resort)",
        ],
        "channels": ["Maintenance Spare Buyers (B2B)", "SMT Training Centers", "Certified E-Waste Recycler"],
        "resale_factor": 0.42,
    },
    "Power IC": {
        "applications": [
            "LED driver & power supply repair batches",
            "Solar charge controller sub-assemblies",
            "Benchtop DC-DC converter modules",
        ],
        "channels": ["Repair & Service MSMEs (B2B)", "Component Traders (B2B)", "Hobbyist Packs (B2C)"],
        "resale_factor": 0.82,
    },
    "Analog IC": {
        "applications": [
            "Battery test jigs & QA instrumentation",
            "Weighing scale & industrial load-cell boards",
            "Smart energy metering front-ends",
        ],
        "channels": ["Test Equipment Makers (B2B)", "Mysore EMS Peers (B2B)", "University Labs"],
        "resale_factor": 0.78,
    },
    "Storage": {
        "applications": [
            "Edge vision camera & kiosk upgrades",
            "Industrial HMI / CNC data logging drives",
            "Refurbished embedded Linux dev kits",
        ],
        "channels": ["IT Refurbishers & OEMs (B2B)", "Local Vision Integrators (B2B)", "Direct Resale (B2C)"],
        "resale_factor": 0.75,
    },
}

DEFAULT_REUSE = {
    "applications": ["Cross-project spare pool", "Service & repair maintenance stock", "Academic prototyping kits"],
    "channels": ["Mysore EMS Peers (B2B)", "Authorized Surplus Broker", "Engineering Labs (B2C)"],
    "resale_factor": 0.65,
}


def format_inr(amount: float) -> str:
    """Format a numeric amount using Indian Rupee digit grouping (e.g. ₹15,00,000)."""
    rounded = round(amount)
    negative = rounded < 0
    s = str(abs(rounded))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted = ",".join(groups) + "," + last3
    else:
        formatted = s
    prefix = "-₹" if negative else "₹"
    return f"{prefix}{formatted}"


def classify_health(days_idle: int, lifecycle_status: str = "Active") -> str:
    """Tag stock by days since last use: Fast 0-90, Slow 91-180, Dead 181+."""
    if days_idle >= 181:
        return "Dead"
    if days_idle >= 91:
        return "Slow"
    return "Fast"


def days_since_last_use(item: dict[str, Any], reference_date: date | None = None) -> int:
    """Compute idle days from last_used_date when available, else fallback to days_idle."""
    today = reference_date or date.today()
    last_used = _parse_iso_date(item.get("last_used_date"))
    if last_used is not None:
        return max(0, (today - last_used).days)
    return max(0, int(item.get("days_idle") or 0))


def is_stop_production_soon(
    stop_production_date: str | None,
    eol_date: str | None = None,
    reference_date: date | None = None,
) -> tuple[bool, int | None]:
    """Check if stop-production (or EOL fallback) date is within 60 days (including past)."""
    today = reference_date or date.today()
    target = _parse_iso_date(stop_production_date) or _parse_iso_date(eol_date)
    if target is None:
        return False, None
    days_left = (target - today).days
    return days_left <= 60, days_left


def suggested_discount_pct(
    days_idle: int,
    lifecycle_status: str = "Active",
    stop_production_date: str | None = None,
    eol_date: str | None = None,
    reference_date: date | None = None,
) -> int:
    """Suggest discount %: Slow 10%, Dead 25%, +10 points if stop-production is within 60 days."""
    health = classify_health(days_idle, lifecycle_status)
    base = 25 if health == "Dead" else (10 if health == "Slow" else 0)
    soon, _ = is_stop_production_soon(stop_production_date, eol_date, reference_date)
    bonus = 10 if soon else 0
    return min(80, base + bonus)


def sell_by_date(days_idle: int, reference_date: date | None = None) -> str:
    """Estimate recommended sell-by date based on remaining window to 180 idle days."""
    today = reference_date or date.today()
    days_remaining = max(7, 180 - days_idle)
    return (today + timedelta(days=days_remaining)).isoformat()


def _parse_iso_date(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        return None


def compute_depreciation_curve(
    original_value: float,
    days_idle: int,
    lifecycle_status: str,
    carrying_rate: float = ANNUAL_CARRYING_RATE,
) -> list[dict[str, Any]]:
    """Generate projected value points across 0..180 idle days for SVG charts."""
    points = []
    lifecycle_penalty = 0.08 if lifecycle_status == "NRND" else (0.18 if lifecycle_status == "EOL" else 0.0)
    for d in (0, 30, 60, 90, 120, 150, 180):
        ratio = min(0.55, (d / 365.0) * carrying_rate + lifecycle_penalty)
        points.append({"day": d, "value": round(original_value * (1.0 - ratio), 2), "is_current": False})
    closest = min(points, key=lambda p: abs(p["day"] - days_idle))
    closest["is_current"] = True
    return points


def enrich_inventory_item(
    item: dict[str, Any],
    reference_date: date | None = None,
    active_listed_qty: int = 0,
    carrying_rate: float = ANNUAL_CARRYING_RATE,
    scrap_rate: float = SCRAP_RECOVERY_RATE,
) -> dict[str, Any]:
    """Attach derived Inventory Health & Depreciation metrics + 'Why this?' text."""
    qty = int(item["quantity"])
    unit_price = float(item["unit_price"])
    days_idle = days_since_last_use(item, reference_date)
    lifecycle = item.get("lifecycle_status", "Active")
    category = item.get("category", "Microcontroller")
    stop_date = item.get("stop_production_date") or item.get("eol_date")
    stop_soon, stop_days_left = is_stop_production_soon(item.get("stop_production_date"), item.get("eol_date"), reference_date)

    original_value = qty * unit_price
    health_tag = classify_health(days_idle, lifecycle)
    discount_pct = suggested_discount_pct(
        days_idle, lifecycle, item.get("stop_production_date"), item.get("eol_date"), reference_date
    )

    lifecycle_penalty = 0.08 if lifecycle == "NRND" else (0.18 if lifecycle == "EOL" else 0.0)
    depreciation_ratio = min(0.55, (days_idle / 365.0) * carrying_rate + lifecycle_penalty)
    current_value = round(original_value * (1.0 - depreciation_ratio), 2)
    annual_carrying_cost = round(original_value * carrying_rate, 2)
    suggested_unit_price = round(unit_price * (1.0 - discount_pct / 100.0), 2)
    scrap_floor_value = round(original_value * scrap_rate, 2)
    peer_recovery_value = round(suggested_unit_price * qty, 2)
    unit_wt = float(item.get("unit_weight_grams") or CATEGORY_WEIGHT_GRAMS.get(category, 4.0))
    total_weight_kg = round((qty * unit_wt) / 1000.0, 2)
    active_listed_int = int(active_listed_qty)
    remaining_unlisted_qty = max(0, qty - active_listed_int)
    carrying_pct = round(carrying_rate * 100)

    bonus_note = (
        f" + 10% because stop-production ({stop_date}) is within 60 days ({stop_days_left}d left)"
        if stop_soon and stop_date
        else ""
    )
    why = (
        f"Rule-based tag: {health_tag} ({days_idle} days since last use; Fast 0–90, Slow 91–180, Dead 181+). "
        f"Suggested discount: {discount_pct}% ({'Dead 25%' if health_tag == 'Dead' else 'Slow 10%' if health_tag == 'Slow' else 'Fast 0%'}{bonus_note}). "
        f"Value drop = ({days_idle}/365 × {carrying_pct}%) + {round(lifecycle_penalty * 100)}% lifecycle factor = {round(depreciation_ratio * 100, 1)}%."
    )

    return {
        **item,
        "days_idle": days_idle,
        "health_tag": health_tag,
        "listed_on_market": active_listed_int > 0,
        "original_value": round(original_value, 2),
        "current_value": current_value,
        "value_lost": round(original_value - current_value, 2),
        "depreciation_pct": round(depreciation_ratio * 100, 1),
        "annual_carrying_cost": annual_carrying_cost,
        "suggested_discount_pct": discount_pct,
        "suggested_unit_price": suggested_unit_price,
        "stop_production_soon": stop_soon,
        "stop_production_days_left": stop_days_left,
        "scrap_floor_value": scrap_floor_value,
        "peer_recovery_value": peer_recovery_value,
        "sell_by_date": sell_by_date(days_idle, reference_date),
        "unit_weight_grams": unit_wt,
        "total_weight_kg": total_weight_kg,
        "active_listed_qty": active_listed_int,
        "remaining_unlisted_qty": remaining_unlisted_qty,
        "depreciation_curve": compute_depreciation_curve(original_value, days_idle, lifecycle, carrying_rate),
        "why": why,
    }


def compute_supplier_score(supplier: dict[str, Any], deliveries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Compute a transparent 0–100 supplier reliability score (weighted rule)."""
    total_orders = max(1, int(supplier["total_orders"]))
    on_time_orders = min(total_orders, max(0, int(supplier["on_time_orders"])))
    defect_rate_pct = max(0.0, float(supplier["defect_rate_pct"]))
    avg_delay_days = max(0.0, float(supplier["avg_delay_days"]))

    on_time_rate = (on_time_orders / total_orders) * 100.0
    quality_component = max(0.0, 100.0 - defect_rate_pct * 8.0)
    delay_component = max(0.0, 100.0 - avg_delay_days * 5.0)

    score = round(
        min(100.0, max(0.0, on_time_rate * 0.60 + quality_component * 0.25 + delay_component * 0.15)),
        1,
    )

    if score >= 85:
        risk_level = "Low Risk"
        delay_warning = "Low delay probability (<10% historical slip)."
    elif score >= 68:
        risk_level = "Moderate"
        delay_warning = f"Watch buffer: average delay is {avg_delay_days:.1f} days."
    else:
        risk_level = "Delay Risk"
        delay_warning = f"High delay risk: {round(100 - on_time_rate, 1)}% late deliveries, avg {avg_delay_days:.1f}d slip."

    why = (
        f"Weighted score = (On-Time {on_time_rate:.1f}% × 0.60) + "
        f"(Quality {quality_component:.1f} × 0.25) + (Delay {delay_component:.1f} × 0.15) = {score}/100. "
        f"Quality = max(0, 100 − defect {defect_rate_pct:.1f}% × 8). Delay = max(0, 100 − avg {avg_delay_days:.1f}d × 5)."
    )

    return {
        **supplier,
        "on_time_rate": round(on_time_rate, 1),
        "reliability_score": score,
        "risk_level": risk_level,
        "delay_warning": delay_warning,
        "formula_breakdown": {
            "on_time_pts": round(on_time_rate * 0.60, 1),
            "quality_pts": round(quality_component * 0.25, 1),
            "delay_pts": round(delay_component * 0.15, 1),
        },
        "recent_deliveries": deliveries or [],
        "why": why,
    }


def attach_supplier_alternatives(suppliers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Suggest better-scoring suppliers sharing categories (or overall top score)."""
    ranked = sorted(suppliers, key=lambda s: s["reliability_score"], reverse=True)
    for sup in ranked:
        my_cats = {c.strip() for c in str(sup.get("categories", "")).split(",") if c.strip()}
        better = []
        for cand in ranked:
            if cand["id"] == sup["id"] or cand["reliability_score"] <= sup["reliability_score"]:
                continue
            cand_cats = {c.strip() for c in str(cand.get("categories", "")).split(",") if c.strip()}
            overlap = my_cats & cand_cats
            if overlap or sup["risk_level"] == "Delay Risk":
                better.append(
                    {
                        "id": cand["id"],
                        "name": cand["name"],
                        "city": cand["city"],
                        "score": cand["reliability_score"],
                        "score_gain": round(cand["reliability_score"] - sup["reliability_score"], 1),
                        "shared_categories": sorted(overlap),
                    }
                )
        sup["suggested_alternatives"] = better[:2]
    return ranked


def evaluate_radar(inventory: list[dict[str, Any]], reference_date: date | None = None) -> list[dict[str, Any]]:
    """Build 90/60/30-day shelf-life and EOL radar alerts with Sell/Reuse/Keep advice."""
    today = reference_date or date.today()
    alerts = []

    for item in inventory:
        if item["quantity"] <= 0:
            continue
        shelf_d = _parse_iso_date(item.get("shelf_life_date"))
        eol_d = _parse_iso_date(item.get("eol_date"))
        shelf_days = (shelf_d - today).days if shelf_d else None
        eol_days = (eol_d - today).days if eol_d else None

        candidates = [d for d in (shelf_days, eol_days) if d is not None]
        min_days = min(candidates) if candidates else None
        lifecycle = item.get("lifecycle_status", "Active")

        tier = None
        severity = "info"
        if min_days is not None and min_days <= 0:
            tier = "Overdue"
            severity = "critical"
        elif min_days is not None and min_days <= 30:
            tier = "30 Days"
            severity = "critical"
        elif min_days is not None and min_days <= 60:
            tier = "60 Days"
            severity = "warning"
        elif min_days is not None and min_days <= 90:
            tier = "90 Days"
            severity = "info"
        elif lifecycle in ("EOL", "NRND") or item["days_idle"] >= 90:
            tier = "Lifecycle Watch"
            severity = "warning" if lifecycle == "EOL" else "info"

        if tier is None:
            continue

        if lifecycle == "EOL" or (min_days is not None and min_days <= 30) or item["health_tag"] == "Dead":
            recommendation = "Sell"
            reason = "Past/near EOL or ≤30 days to expiry/dead threshold — list immediately at discount before value hits scrap floor."
        elif item["health_tag"] == "Slow" and lifecycle != "EOL":
            recommendation = "Reuse"
            reason = "Still usable before expiry — check sister projects or alternative Mysore applications first, else list surplus."
        else:
            recommendation = "Keep"
            reason = "Healthy active stock outside urgent expiry window — monitor at the next 60-day checkpoint."

        trigger_bits = []
        if eol_days is not None:
            trigger_bits.append(f"EOL in {eol_days}d ({item['eol_date']})" if eol_days > 0 else f"EOL passed {abs(eol_days)}d ago ({item['eol_date']})")
        if shelf_days is not None:
            trigger_bits.append(f"Shelf life in {shelf_days}d ({item['shelf_life_date']})" if shelf_days > 0 else f"Shelf life expired {abs(shelf_days)}d ago")
        if not trigger_bits:
            trigger_bits.append(f"Idle {item['days_idle']}d · {lifecycle}")

        alerts.append(
            {
                **item,
                "alert_tier": tier,
                "severity": severity,
                "days_to_nearest_event": min_days,
                "shelf_days_left": shelf_days,
                "eol_days_left": eol_days,
                "recommendation": recommendation,
                "trigger_summary": " · ".join(trigger_bits),
                "why": f"Rule-based radar ({tier}): {' ; '.join(trigger_bits)}. Decision '{recommendation}': {reason}",
            }
        )

    tier_rank = {"Overdue": 0, "30 Days": 1, "60 Days": 2, "90 Days": 3, "Lifecycle Watch": 4}
    alerts.sort(key=lambda a: (tier_rank.get(a["alert_tier"], 9), a["days_to_nearest_event"] if a["days_to_nearest_event"] is not None else 999, -a["original_value"]))
    return alerts


def _add_months(year: int, month: int, offset: int) -> str:
    idx = (year * 12 + (month - 1)) + offset
    return f"{idx // 12:04d}-{(idx % 12) + 1:02d}"


def compute_demand_forecast(
    item: dict[str, Any],
    usage_rows: list[dict[str, Any]],
    horizon_months: int = 6,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Statistical forecast using weighted moving average + dampened linear trend."""
    today = reference_date or date.today()
    horizon = max(3, min(6, int(horizon_months)))
    sorted_rows = sorted(usage_rows, key=lambda r: r["month"])
    values = [max(0, int(r["qty_used"])) for r in sorted_rows]

    if not values:
        avg_monthly = max(1.0, item["quantity"] / 6.0)
        slope = 0.0
        history = []
        method = "No usage history yet — fallback estimate (qty / 6 months)."
    else:
        history = [{"month": r["month"], "qty": int(r["qty_used"])} for r in sorted_rows[-12:]]
        recent = values[-3:]
        weights = list(range(1, len(recent) + 1))
        avg_monthly = sum(v * w for v, w in zip(recent, weights)) / sum(weights)

        if len(values) >= 2:
            n = len(values)
            xs = list(range(n))
            mean_x = sum(xs) / n
            mean_y = sum(values) / n
            denom = sum((x - mean_x) ** 2 for x in xs) or 1.0
            raw_slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values)) / denom
            slope = raw_slope * 0.55
        else:
            slope = 0.0
        method = "Statistical rule: 3-month weighted moving average + 0.55× dampened linear trend (not AI)."

    last_month_str = history[-1]["month"] if history else f"{today.year:04d}-{today.month:02d}"
    ly, lm = int(last_month_str[:4]), int(last_month_str[5:7])

    forecast = []
    for step in range(1, horizon + 1):
        proj = max(0, round(avg_monthly + slope * step))
        forecast.append({"month": _add_months(ly, lm, step), "qty": proj})

    next_monthly = forecast[0]["qty"] if forecast else round(avg_monthly)
    daily_demand = max(0.0, avg_monthly / 30.0)
    lead_time = max(1, int(item.get("lead_time_days") or 14))
    buffer_days = max(7, int(item.get("min_buffer_days") or 30))

    if len(values) >= 2:
        mean_all = sum(values) / len(values)
        var = sum((v - mean_all) ** 2 for v in values) / len(values)
        std_monthly = var ** 0.5
        safety_stock = max(0, round((std_monthly / 30.0) * (lead_time ** 0.5) * 1.65))
    else:
        safety_stock = round(daily_demand * 10)

    reorder_level = round(daily_demand * lead_time + safety_stock)
    qty_on_hand = int(item["quantity"])

    if daily_demand <= 0.05:
        days_of_cover = 999
        stockout_date = None
    else:
        days_of_cover = round(qty_on_hand / daily_demand)
        stockout_date = (today + timedelta(days=days_of_cover)).isoformat() if days_of_cover <= 540 else None

    if len(values) >= 3 and values[0] > 0:
        trend_pct = round(((values[-1] - values[0]) / max(1, values[0])) * 100, 1)
    elif slope > 1:
        trend_pct = 10.0
    elif slope < -1:
        trend_pct = -10.0
    else:
        trend_pct = 0.0

    if trend_pct >= 12:
        trend_label = "Rising"
    elif trend_pct <= -12:
        trend_label = "Falling"
    else:
        trend_label = "Stable"

    overstock_flag = days_of_cover > 150 or (trend_label == "Falling" and qty_on_hand > max(reorder_level * 2, 1))
    shortage_soon = stockout_date is not None and days_of_cover <= lead_time + buffer_days

    why = (
        f"{method} Weighted avg = {avg_monthly:.1f}/mo, trend = {trend_pct:+.1f}% ({trend_label}). "
        f"Safety stock = {safety_stock} units (lead time {lead_time}d, 1.65 service factor). "
        f"Reorder level = ({daily_demand:.1f}/d × {lead_time}d) + {safety_stock} = {reorder_level} units. "
        f"Cover = {qty_on_hand} ÷ {daily_demand:.1f}/d ≈ {days_of_cover if days_of_cover < 999 else '∞'} days."
    )

    return {
        "part_code": item["part_code"],
        "part_name": item["part_name"],
        "category": item["category"],
        "company": item["company"],
        "industrial_area": item["industrial_area"],
        "quantity": qty_on_hand,
        "unit_price": item["unit_price"],
        "lifecycle_status": item["lifecycle_status"],
        "lead_time_days": lead_time,
        "horizon_months": horizon,
        "history": history,
        "forecast": forecast,
        "avg_monthly_demand": round(avg_monthly, 1),
        "next_month_forecast": next_monthly,
        "total_horizon_demand": sum(f["qty"] for f in forecast),
        "trend_pct": trend_pct,
        "trend_label": trend_label,
        "safety_stock": safety_stock,
        "reorder_level": reorder_level,
        "days_of_cover": days_of_cover,
        "stockout_date": stockout_date,
        "shortage_soon": shortage_soon,
        "overstock_flag": overstock_flag,
        "why": why,
    }


def build_procurement_advisor(
    inventory: list[dict[str, Any]],
    forecasts: list[dict[str, Any]],
    listings: list[dict[str, Any]],
    suppliers: list[dict[str, Any]],
    reference_date: date | None = None,
) -> list[dict[str, Any]]:
    """Recommend what to buy, when, and how much — checking marketplace surplus FIRST."""
    today = reference_date or date.today()
    fc_map = {f["part_code"]: f for f in forecasts}
    sup_by_name = {s["name"]: s for s in suppliers}
    ranked_sups = sorted(suppliers, key=lambda s: s["reliability_score"], reverse=True)

    recommendations = []
    for item in inventory:
        fc = fc_map.get(item["part_code"])
        if not fc:
            continue
        qty_on_hand = int(item["quantity"])
        three_mo_need = sum(p["qty"] for p in fc["forecast"][:3])
        target_stock = max(fc["reorder_level"], round(three_mo_need))
        recommended_qty = max(0, target_stock - qty_on_hand)

        surplus_options = [
            {
                "listing_id": l["id"],
                "seller_company": l["seller_company"],
                "industrial_area": l["industrial_area"],
                "qty_available": l["qty_available"],
                "ask_unit_price": l["ask_unit_price"],
                "original_unit_price": l["original_unit_price"],
                "unit_savings": round(max(0.0, item["unit_price"] - l["ask_unit_price"]), 2),
                "is_own_company": l["seller_company"].lower() == item["company"].lower(),
            }
            for l in listings
            if l["part_code"] == item["part_code"] and l["status"] == "Active" and l["qty_available"] > 0
        ]
        surplus_options.sort(key=lambda o: (o["is_own_company"], o["ask_unit_price"]))

        current_sup = sup_by_name.get(item.get("supplier_name", ""))
        cat_candidates = [s for s in ranked_sups if item["category"] in str(s.get("categories", ""))] or ranked_sups
        best_sup = cat_candidates[0] if cat_candidates else current_sup

        warnings = []
        if fc["overstock_flag"]:
            warnings.append("Overstock: more than 150 days of cover on hand.")
        if fc["trend_label"] == "Falling":
            warnings.append(f"Falling demand ({fc['trend_pct']:+.1f}%): avoid new bulk POs.")
        if item["lifecycle_status"] in ("NRND", "EOL"):
            warnings.append(f"Lifecycle {item['lifecycle_status']}: plan redesign or last-time buy only.")
        if current_sup and current_sup["risk_level"] == "Delay Risk":
            warnings.append(f"Supplier {current_sup['name']} is Delay Risk ({current_sup['reliability_score']}/100).")

        if recommended_qty <= 0 or (fc["trend_label"] == "Falling" and not fc["shortage_soon"]):
            action = "Hold / Do Not Buy"
            buy_when = "Review next month"
            source_type = "None"
            est_unit_price = item["unit_price"]
            est_savings = 0.0
            recommended_qty = 0
        else:
            if fc["stockout_date"] and fc["days_of_cover"] <= fc["lead_time_days"] + 15:
                buy_when = "Order Immediately"
            elif fc["days_of_cover"] <= fc["lead_time_days"] + 45:
                buy_when = (today + timedelta(days=max(1, fc["days_of_cover"] - fc["lead_time_days"] - 7))).isoformat()
            else:
                buy_when = (today + timedelta(days=30)).isoformat()

            if surplus_options and not surplus_options[0]["is_own_company"]:
                top_s = surplus_options[0]
                action = "Buy Marketplace Surplus First"
                source_type = "Marketplace Surplus"
                est_unit_price = top_s["ask_unit_price"]
                covered = min(recommended_qty, top_s["qty_available"])
                est_savings = round(covered * max(0.0, item["unit_price"] - top_s["ask_unit_price"]), 2)
            elif surplus_options:
                top_s = surplus_options[0]
                action = "Use Existing Surplus / Reallocate"
                source_type = "Internal / Listed Surplus"
                est_unit_price = top_s["ask_unit_price"]
                est_savings = round(min(recommended_qty, top_s["qty_available"]) * item["unit_price"] * 0.15, 2)
            else:
                action = "Order from Recommended Supplier"
                source_type = "Supplier PO"
                est_unit_price = item["unit_price"]
                est_savings = 0.0

        why = (
            f"Target (3-mo forecast {round(three_mo_need)} vs. reorder {fc['reorder_level']}) = {target_stock} units; "
            f"on hand = {qty_on_hand}. Gap = {max(0, target_stock - qty_on_hand)}. "
            f"Checked active Mysore marketplace listings first ({len(surplus_options)} match). "
            + (" ".join(warnings) if warnings else "No demand or supplier risk flags.")
        )

        recommendations.append(
            {
                "part_code": item["part_code"],
                "part_name": item["part_name"],
                "category": item["category"],
                "company": item["company"],
                "current_stock": qty_on_hand,
                "reorder_level": fc["reorder_level"],
                "days_of_cover": fc["days_of_cover"],
                "stockout_date": fc["stockout_date"],
                "trend_label": fc["trend_label"],
                "action": action,
                "source_type": source_type,
                "buy_when": buy_when,
                "recommended_qty": recommended_qty,
                "est_unit_price": est_unit_price,
                "est_total_cost": round(recommended_qty * est_unit_price, 2),
                "est_savings": est_savings,
                "surplus_options": surplus_options,
                "current_supplier": current_sup["name"] if current_sup else item.get("supplier_name", ""),
                "current_supplier_score": current_sup["reliability_score"] if current_sup else None,
                "recommended_supplier": best_sup["name"] if best_sup else "",
                "recommended_supplier_score": best_sup["reliability_score"] if best_sup else None,
                "warnings": warnings,
                "why": why,
            }
        )

    recommendations.sort(
        key=lambda r: (
            0 if r["recommended_qty"] > 0 and r["buy_when"] == "Order Immediately" else 1 if r["recommended_qty"] > 0 else 2,
            -r["est_savings"],
            r["days_of_cover"],
        )
    )
    return recommendations


def build_reuse_suggestions(
    inventory: list[dict[str, Any]],
    scrap_rate: float = SCRAP_RECOVERY_RATE,
) -> dict[str, Any]:
    """Rule-based alternative uses, resale channels, recovery ₹, and e-waste avoided (kg)."""
    suggestions = []
    total_recovery = 0.0
    total_extra_over_scrap = 0.0
    total_ewaste_kg = 0.0

    eligible = [i for i in inventory if i["quantity"] > 0 and (i["health_tag"] != "Fast" or i["lifecycle_status"] != "Active")]
    for item in eligible:
        pb = REUSE_PLAYBOOK.get(item["category"], DEFAULT_REUSE)
        est_recovery = round(item["original_value"] * pb["resale_factor"], 2)
        scrap_val = item["scrap_floor_value"]
        extra = round(max(0.0, est_recovery - scrap_val), 2)
        ewaste_kg = item["total_weight_kg"]

        total_recovery += est_recovery
        total_extra_over_scrap += extra
        total_ewaste_kg += ewaste_kg

        why = (
            f"Category playbook '{item['category']}' uses {round(pb['resale_factor'] * 100)}% peer resale factor "
            f"vs. {round(scrap_rate * 100)}% scrap floor ({format_inr(scrap_val)}). "
            f"E-waste avoided = {item['quantity']} units × {item['unit_weight_grams']}g = {ewaste_kg} kg."
        )

        suggestions.append(
            {
                "id": item["id"],
                "part_code": item["part_code"],
                "part_name": item["part_name"],
                "category": item["category"],
                "company": item.get("company", ""),
                "industrial_area": item.get("industrial_area", ""),
                "health_tag": item["health_tag"],
                "lifecycle_status": item["lifecycle_status"],
                "quantity": item["quantity"],
                "original_value": item["original_value"],
                "scrap_floor_value": scrap_val,
                "estimated_recovery": est_recovery,
                "extra_over_scrap": extra,
                "ewaste_avoided_kg": ewaste_kg,
                "applications": pb["applications"],
                "channels": pb["channels"],
                "listed_on_market": bool(item.get("listed_on_market", 0)),
                "remaining_unlisted_qty": item["remaining_unlisted_qty"],
                "why": why,
            }
        )

    suggestions.sort(key=lambda s: s["extra_over_scrap"], reverse=True)
    return {
        "items": suggestions,
        "summary": {
            "total_skus": len(suggestions),
            "estimated_recovery": round(total_recovery, 2),
            "extra_over_scrap": round(total_extra_over_scrap, 2),
            "ewaste_avoided_kg": round(total_ewaste_kg, 2),
        },
    }


def analyze_project_cancellations(
    inventory: list[dict[str, Any]],
    listings: list[dict[str, Any]],
    change_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Group inventory into project BOMs with alternative-use and local-buyer hints."""
    active_buyer_cats: dict[str, set[str]] = {}
    for row in inventory:
        active_buyer_cats.setdefault(row["category"], set()).add(f"{row['company']} ({row['industrial_area']})")

    projects: dict[str, dict[str, Any]] = {}
    for item in inventory:
        name = item["project_name"]
        entry = projects.setdefault(
            name,
            {
                "project_name": name,
                "parts_count": 0,
                "total_value": 0.0,
                "unlisted_value": 0.0,
                "scrap_total": 0.0,
                "peer_recovery_total": 0.0,
                "unlisted_count": 0,
                "parts": [],
            },
        )
        pb = REUSE_PLAYBOOK.get(item["category"], DEFAULT_REUSE)
        other_companies = [
            c for c in sorted(active_buyer_cats.get(item["category"], set()))
            if not c.startswith(item["company"])
        ]
        sister_projects = sorted(
            {
                r["project_name"]
                for r in inventory
                if r["company"] == item["company"]
                and r["project_name"] != name
                and (r["part_code"] == item["part_code"] or r["category"] == item["category"])
            }
        )
        suggested_action = (
            "Urgent B2B clearance / teardown"
            if item["lifecycle_status"] == "EOL"
            else ("Reuse in " + sister_projects[0] if sister_projects else ("List on Mysore Marketplace" if item["health_tag"] != "Fast" else "Keep / allocate to sister line"))
        )

        entry["parts_count"] += 1
        entry["total_value"] = round(entry["total_value"] + item["original_value"], 2)
        entry["scrap_total"] = round(entry["scrap_total"] + item["scrap_floor_value"], 2)
        entry["peer_recovery_total"] = round(entry["peer_recovery_total"] + item["peer_recovery_value"], 2)
        if item["remaining_unlisted_qty"] > 0:
            entry["unlisted_count"] += 1
            entry["unlisted_value"] = round(entry["unlisted_value"] + item["remaining_unlisted_qty"] * item["unit_price"], 2)

        entry["parts"].append(
            {
                **item,
                "suggested_action": suggested_action,
                "alt_applications": pb["applications"][:2],
                "potential_buyers": other_companies[:2],
                "sister_projects": sister_projects,
                "why": (
                    f"Matched by category '{item['category']}' across Mysore units "
                    f"({', '.join(other_companies[:2]) or 'no other unit stocked yet'}). "
                    f"Suggested recovery uses -{item['suggested_discount_pct']}% discount vs. 25% scrap floor."
                ),
            }
        )

    events_by_proj: dict[str, list[dict[str, Any]]] = {}
    for ev in change_events:
        events_by_proj.setdefault(ev["project_name"], []).append(ev)

    result = list(projects.values())
    for p in result:
        p["events"] = events_by_proj.get(p["project_name"], [])
        p["extra_preserved"] = round(max(0.0, p["peer_recovery_total"] - p["scrap_total"]), 2)
    result.sort(key=lambda p: (0 if p["events"] else 1, -p["total_value"]))
    return result


def find_matching_buyers(
    item: dict[str, Any],
    inventory: list[dict[str, Any]],
    listings: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Find real matching buyers ONLY from existing marketplace/order/quote/inventory data."""
    matches: dict[str, dict[str, Any]] = {}
    seller = str(item.get("company", "")).strip().lower()
    code = str(item.get("part_code", "")).upper()
    cat = str(item.get("category", "")).lower()

    for q in quotes:
        name = str(q.get("buyer_company", "")).strip()
        if not name or name.lower() == seller:
            continue
        q_code = str(q.get("part_code", "")).upper()
        if q_code == code:
            matches[name.lower()] = {
                "company": name,
                "reason": f"Requested quote for {q_code} ({q['qty']} units)",
                "priority": 1,
            }

    for o in orders:
        if o.get("status") == "Cancelled":
            continue
        name = str(o.get("buyer_company", "")).strip()
        if not name or name.lower() == seller:
            continue
        o_code = str(o.get("part_code", "")).upper()
        if o_code == code and name.lower() not in matches:
            matches[name.lower()] = {
                "company": name,
                "reason": f"Previously bought {o_code} ({o['qty']} units)",
                "priority": 2,
            }

    for other in inventory:
        name = str(other.get("company", "")).strip()
        if not name or name.lower() == seller or name.lower() in matches:
            continue
        if str(other.get("part_code", "")).upper() == code:
            matches[name.lower()] = {
                "company": name,
                "reason": f"Uses exact part {code} in {other.get('industrial_area', 'Mysuru')}",
                "priority": 3,
            }
        elif str(other.get("category", "")).lower() == cat:
            matches[name.lower()] = {
                "company": name,
                "reason": f"Buys {other['category']} parts in {other.get('industrial_area', 'Mysuru')}",
                "priority": 4,
            }

    result = sorted(matches.values(), key=lambda m: (m["priority"], m["company"]))
    return result[:5]


def build_action_center(
    inventory: list[dict[str, Any]],
    radar_items: list[dict[str, Any]],
    forecasts: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    suppliers: list[dict[str, Any]],
    action_states: dict[str, str],
    scrap_rate: float = SCRAP_RECOVERY_RATE,
) -> list[dict[str, Any]]:
    """Aggregate urgent tasks across every page, ranked descending by ₹ impact."""
    actions: list[dict[str, Any]] = []

    for r in radar_items:
        if r["alert_tier"] in ("Overdue", "30 Days", "60 Days") and r["recommendation"] == "Sell":
            key = f"radar:{r['id']}"
            actions.append(
                {
                    "action_key": key,
                    "inventory_item_id": r["id"],
                    "part_code": r["part_code"],
                    "action_type": "list_surplus",
                    "category": "Expiry Radar",
                    "severity": r["severity"],
                    "title": f"{r['alert_tier']}: sell {r['part_code']} before value drops",
                    "detail": f"{r['trigger_summary']} · Suggested: Sell",
                    "rupee_impact": round(max(0.0, r["peer_recovery_value"] - r["scrap_floor_value"]), 2),
                    "target_page": "inventory",
                    "cta_label": "Fix this",
                    "why": r["why"],
                    "status": action_states.get(key, "open"),
                }
            )

    radar_item_ids = {a["inventory_item_id"] for a in actions if a.get("inventory_item_id") and a["status"] == "open"}
    for item in inventory:
        if item["health_tag"] in ("Slow", "Dead") and item["remaining_unlisted_qty"] > 0 and item["id"] not in radar_item_ids:
            key = f"surplus-list:{item['id']}"
            impact = round(item["remaining_unlisted_qty"] * (item["suggested_unit_price"] - item["unit_price"] * scrap_rate), 2)
            actions.append(
                {
                    "action_key": key,
                    "inventory_item_id": item["id"],
                    "part_code": item["part_code"],
                    "action_type": "list_surplus",
                    "category": "Inventory",
                    "severity": "critical" if item["health_tag"] == "Dead" else "warning",
                    "title": f"Sell {item['health_tag'].lower()} stock: {item['part_code']} ({item['remaining_unlisted_qty']} units)",
                    "detail": f"{item['days_idle']} days unused · Sell at -{item['suggested_discount_pct']}% ({format_inr(item['suggested_unit_price'])}/u)",
                    "rupee_impact": max(0.0, impact),
                    "target_page": "inventory",
                    "cta_label": "Fix this",
                    "why": item["why"],
                    "status": action_states.get(key, "open"),
                }
            )

    for q in quotes:
        if q["status"] in ("Requested", "Countered"):
            key = f"quote:{q['id']}"
            price = q["counter_unit_price"] or q["offered_unit_price"]
            actions.append(
                {
                    "action_key": key,
                    "inventory_item_id": None,
                    "quote_id": q["id"],
                    "part_code": q["part_code"],
                    "action_type": "review_quote",
                    "category": "Marketplace",
                    "severity": "warning",
                    "title": f"Reply to quote: {q['part_code']} from {q['buyer_company']}",
                    "detail": f"{q['qty']} units at {format_inr(price)}/u ({q['status']})",
                    "rupee_impact": round(q["qty"] * price, 2),
                    "target_page": "marketplace",
                    "cta_label": "Review Quote",
                    "why": f"Open quote value = {q['qty']} × {format_inr(price)} = {format_inr(q['qty'] * price)}.",
                    "status": action_states.get(key, "open"),
                }
            )

    for fc in forecasts:
        if fc["shortage_soon"] and fc["quantity"] >= 0:
            key = f"stockout:{fc['part_code']}"
            gap = max(0, fc["reorder_level"] - fc["quantity"])
            actions.append(
                {
                    "action_key": key,
                    "inventory_item_id": None,
                    "part_code": fc["part_code"],
                    "action_type": "plan_purchase",
                    "category": "Planning",
                    "severity": "critical" if fc["days_of_cover"] <= fc["lead_time_days"] else "warning",
                    "title": f"Low stock warning: {fc['part_code']} ({fc['days_of_cover']} days left)",
                    "detail": f"May run out {fc['stockout_date'] or 'soon'} · Reorder at {fc['reorder_level']} units",
                    "rupee_impact": round(max(gap, fc["next_month_forecast"]) * fc["unit_price"], 2),
                    "target_page": "planning",
                    "cta_label": "Plan Purchase",
                    "why": fc["why"],
                    "status": action_states.get(key, "open"),
                }
            )

    for s in suppliers:
        if s["risk_level"] == "Delay Risk":
            key = f"supplier:{s['id']}"
            affected_val = sum(i["original_value"] for i in inventory if i.get("supplier_name") == s["name"])
            actions.append(
                {
                    "action_key": key,
                    "inventory_item_id": None,
                    "part_code": "",
                    "action_type": "review_supplier",
                    "category": "Suppliers",
                    "severity": "warning",
                    "title": f"Check late supplier: {s['name']} ({s['reliability_score']}/100)",
                    "detail": s["delay_warning"],
                    "rupee_impact": round(affected_val * 0.15, 2),
                    "target_page": "suppliers",
                    "cta_label": "Compare Suppliers",
                    "why": s["why"],
                    "status": action_states.get(key, "open"),
                }
            )

    actions.sort(key=lambda a: (0 if a["status"] == "open" else 1, -a["rupee_impact"]))
    return actions


def compute_capital_recovery_history(
    orders: list[dict[str, Any]],
    transactions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate real monthly confirmed capital recovery from DB orders (never invents dates)."""
    by_month: dict[str, dict[str, Any]] = {}
    for row in orders:
        if row.get("status", "Confirmed") not in ("Confirmed", "Dispatched", "Delivered"):
            continue
        raw_date = str(row.get("created_at") or "")[:7]
        if len(raw_date) != 7 or raw_date[4] != "-":
            continue
        entry = by_month.setdefault(raw_date, {"month": raw_date, "confirmed_amount": 0.0, "order_count": 0})
        entry["confirmed_amount"] = round(entry["confirmed_amount"] + float(row.get("total_amount") or 0.0), 2)
        entry["order_count"] += 1

    # Also cross-check confirmed SALE transactions count if supplied
    if transactions:
        tx_months: dict[str, int] = {}
        for tx in transactions:
            if tx.get("tx_type") == "SALE":
                m = str(tx.get("event_date") or "")[:7]
                if len(m) == 7 and m[4] == "-":
                    tx_months[m] = tx_months.get(m, 0) + 1
        for m, entry in by_month.items():
            entry["sale_tx_count"] = tx_months.get(m, entry["order_count"])

    return [by_month[m] for m in sorted(by_month.keys())]


def build_dashboard_summary(
    inventory: list[dict[str, Any]],
    listings: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    quotes: list[dict[str, Any]] | None = None,
    radar_items: list[dict[str, Any]] | None = None,
    reuse_summary: dict[str, Any] | None = None,
    carrying_rate: float = ANNUAL_CARRYING_RATE,
    scrap_rate: float = SCRAP_RECOVERY_RATE,
) -> dict[str, Any]:
    """Aggregate dashboard KPIs with carrying cost calculated on Slow + Dead stock ONLY."""
    total_value = sum(item["original_value"] for item in inventory)
    total_carrying_cost = sum(item["annual_carrying_cost"] for item in inventory)

    by_health = {"Fast": 0.0, "Slow": 0.0, "Dead": 0.0}
    counts = {"Fast": 0, "Slow": 0, "Dead": 0}
    at_risk_carrying_cost = 0.0
    obsolescence_risk_count = 0

    for item in inventory:
        tag = item["health_tag"]
        by_health[tag] += item["original_value"]
        counts[tag] += 1
        if tag in ("Slow", "Dead"):
            at_risk_carrying_cost += item["annual_carrying_cost"]
        if item.get("lifecycle_status") in ("NRND", "EOL"):
            obsolescence_risk_count += 1

    at_risk_value = by_health["Slow"] + by_health["Dead"]
    active_listings = [row for row in listings if row["status"] == "Active" and row["qty_available"] > 0]
    active_listing_value = sum(row["qty_available"] * row["ask_unit_price"] for row in active_listings)

    # Only confirmed/dispatched/delivered sales count as capital recovered (never listings or Requested orders)
    confirmed_orders = [row for row in orders if row.get("status", "Confirmed") in ("Confirmed", "Dispatched", "Delivered")]
    capital_recovered = sum(row["total_amount"] for row in confirmed_orders)
    scrap_baseline_recovered = sum(row["qty"] * row["original_unit_price"] * scrap_rate for row in confirmed_orders)
    buyer_savings = sum(max(0.0, row["qty"] * (row["original_unit_price"] - row["unit_price"])) for row in confirmed_orders)
    pending_quotes = sum(1 for q in (quotes or []) if q.get("status") in ("Requested", "Countered"))
    open_quote_value = sum(
        float(q["qty"]) * float(q["counter_unit_price"] or q["offered_unit_price"])
        for q in (quotes or [])
        if q.get("status") in ("Requested", "Countered")
    )
    urgent_radar = sum(1 for r in (radar_items or []) if r.get("alert_tier") in ("Overdue", "30 Days"))
    carrying_pct = round(carrying_rate * 100)

    return {
        "total_skus": len(inventory),
        "total_value": round(total_value, 2),
        "at_risk_value": round(at_risk_value, 2),
        # Carrying cost strictly reflects Slow + Dead stock ONLY
        "annual_carrying_cost": round(at_risk_carrying_cost, 2),
        "total_carrying_cost": round(total_carrying_cost, 2),
        "annual_carrying_rate": carrying_rate,
        "scrap_recovery_rate": scrap_rate,
        "why_carrying_cost": (
            f"{carrying_pct}% annual carrying rate applied strictly to Slow ({format_inr(by_health['Slow'])}) + "
            f"Dead ({format_inr(by_health['Dead'])}) stock = {format_inr(at_risk_carrying_cost)}/yr "
            f"(excludes Fast stock carrying cost of {format_inr(total_carrying_cost - at_risk_carrying_cost)}/yr)."
        ),
        "active_listings_count": len(active_listings),
        "active_listing_value": round(active_listing_value, 2),
        "open_quote_value": round(open_quote_value, 2),
        "capital_recovered": round(capital_recovered, 2),
        "extra_over_scrap": round(max(0.0, capital_recovered - scrap_baseline_recovered), 2),
        "buyer_savings": round(buyer_savings, 2),
        "obsolescence_risk_count": obsolescence_risk_count,
        "urgent_radar_count": urgent_radar,
        "pending_quotes_count": pending_quotes,
        "ewaste_avoided_kg": (reuse_summary or {}).get("ewaste_avoided_kg", 0.0),
        "health_values": {k: round(v, 2) for k, v in by_health.items()},
        "health_counts": counts,
    }


def inventory_to_csv(items: list[dict[str, Any]]) -> str:
    """Serialize enriched inventory items to CSV (supports new & legacy columns)."""
    buf = io.StringIO()
    cols = [
        "part_number", "quantity", "unit_cost", "purchase_date", "last_used_date",
        "supplier", "stop_production_date", "part_name", "category", "company",
        "industrial_area", "project_name", "health_tag", "suggested_discount_pct",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in items:
        writer.writerow(
            {
                **row,
                "part_number": row.get("part_code", ""),
                "unit_cost": row.get("unit_price", ""),
                "supplier": row.get("supplier_name", ""),
                "stop_production_date": row.get("stop_production_date") or row.get("eol_date") or "",
            }
        )
    return buf.getvalue()


def _guess_category(part_number: str) -> str:
    upper = part_number.upper()
    if any(k in upper for k in ("STM32", "ESP32", "PIC", "ATMEGA", "NRF52", "MCU")):
        return "Microcontroller"
    if any(k in upper for k in ("BME", "MPU", "DHT", "SENS")):
        return "Sensor"
    if any(k in upper for k in ("QUECTEL", "LORA", "WIFI", "RF", "SIM800")):
        return "RF & Wireless"
    if "PCB" in upper:
        return "PCB"
    if any(k in upper for k in ("LM2596", "TPS", "LDO", "REG")):
        return "Power IC"
    if any(k in upper for k in ("ADS", "ADC", "DAC", "OPA")):
        return "Analog IC"
    if any(k in upper for k in ("SSD", "EMMC", "FLASH")):
        return "Storage"
    return "Microcontroller"


def parse_inventory_csv(csv_text: str, reference_date: date | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse and validate inventory CSV.

    Preferred schema:
      part_number, quantity, unit_cost, purchase_date, last_used_date, supplier, stop_production_date (optional)
    Also accepts legacy part_code/unit_price/supplier_name headers cleanly.
    """
    today = reference_date or date.today()
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        return [], ["CSV appears empty or missing header row."]
    headers = {h.strip() for h in reader.fieldnames if h}

    is_new_schema = "part_number" in headers or "unit_cost" in headers or "last_used_date" in headers
    if is_new_schema:
        required = {"part_number", "quantity", "unit_cost", "purchase_date", "last_used_date", "supplier"}
    else:
        required = {"part_code", "part_name", "category", "quantity", "unit_price"}

    missing = sorted(required - headers)
    if missing:
        return [], [f"Missing required columns: {', '.join(missing)}"]

    valid_areas = {"Hebbal", "Hootagalli", "Belagola"}
    valid_lifecycle = {"Active", "NRND", "EOL"}
    parsed: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, raw in enumerate(reader, start=2):
        # Trim whitespace from keys and values
        row = {str(k).strip(): str(v).strip() if v is not None else "" for k, v in raw.items() if k}
        try:
            code = (row.get("part_number") or row.get("part_code") or "").upper()
            if not code:
                raise ValueError("part_number is required")
            qty = int(float(row.get("quantity") or 0))
            price = float(row.get("unit_cost") or row.get("unit_price") or 0)
            if qty <= 0 or price <= 0:
                raise ValueError("quantity and unit_cost must be greater than 0")

            purchase_str = row.get("purchase_date") or None
            last_used_str = row.get("last_used_date") or None
            stop_str = row.get("stop_production_date") or row.get("eol_date") or None

            if is_new_schema:
                p_date = _parse_iso_date(purchase_str)
                l_date = _parse_iso_date(last_used_str)
                if p_date is None or l_date is None:
                    raise ValueError("purchase_date and last_used_date must be YYYY-MM-DD")
                idle = max(0, (today - l_date).days)
            else:
                idle = int(float(row.get("days_idle") or 0))
                if idle < 0:
                    raise ValueError("days_idle must be >= 0")

            if stop_str and _parse_iso_date(stop_str) is None:
                raise ValueError("stop_production_date must be YYYY-MM-DD when provided")

            area = row.get("industrial_area") or "Hebbal"
            if area not in valid_areas:
                area = "Hebbal"

            lifecycle = row.get("lifecycle_status") or "Active"
            if stop_str:
                stop_d = _parse_iso_date(stop_str)
                if stop_d and (stop_d - today).days <= 0:
                    lifecycle = "EOL"
                elif stop_d and (stop_d - today).days <= 60 and lifecycle == "Active":
                    lifecycle = "NRND"
            if lifecycle not in valid_lifecycle:
                lifecycle = "Active"

            supplier = row.get("supplier") or row.get("supplier_name") or "Mouser India"
            if not supplier:
                raise ValueError("supplier is required")

            parsed.append(
                {
                    "part_code": code,
                    "part_name": row.get("part_name") or code,
                    "category": row.get("category") or _guess_category(code),
                    "company": row.get("company") or "Ananth EMS Pvt Ltd",
                    "industrial_area": area,
                    "supplier_name": supplier,
                    "project_name": row.get("project_name") or "CSV Upload",
                    "quantity": qty,
                    "unit_price": round(price, 2),
                    "days_idle": idle,
                    "lifecycle_status": lifecycle,
                    "purchase_date": purchase_str,
                    "last_used_date": last_used_str,
                    "stop_production_date": stop_str,
                    "shelf_life_date": row.get("shelf_life_date") or None,
                    "eol_date": stop_str or row.get("eol_date") or None,
                }
            )
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")

    return parsed, errors


def parse_usage_csv(csv_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse monthly usage CSV (`part_code,month,qty_used`)."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        return [], ["CSV appears empty."]
    headers = {h.strip() for h in reader.fieldnames if h}
    missing = sorted({"part_code", "month", "qty_used"} - headers)
    if missing:
        return [], [f"Missing required columns: {', '.join(missing)}"]

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, raw in enumerate(reader, start=2):
        try:
            code = str(raw.get("part_code", "")).strip().upper()
            mo = str(raw.get("month", "")).strip()[:7]
            qty = int(float(raw.get("qty_used", 0)))
            if len(mo) != 7 or mo[4] != "-" or not code or qty < 0:
                raise ValueError("expected part_code, YYYY-MM month, and qty_used >= 0")
            rows.append({"part_code": code, "month": mo, "qty_used": qty})
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")
    return rows, errors
