/* Extended feature pages: Radar, Suppliers, Forecasting, Procurement Advisor & Reuse Suggestions. */

window.renderExtendedPages = function () {
  renderRadarPage();
  renderSuppliersPage();
  renderForecastingPage();
  renderProcurementPage();
  renderReusePage();
};

function renderRadarPage() {
  const items = state.data.radar_items || [];
  const tierFilter = document.getElementById("radar-tier-filter").value;
  const recFilter = document.getElementById("radar-rec-filter").value;

  const count = (t) => items.filter((r) => r.alert_tier === t).length;
  document.getElementById("radar-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Overdue / ≤30 Days</div><div class="kpi-value kpi-danger">${count("Overdue") + count("30 Days")}</div><div class="kpi-sub">Immediate sell/reuse action</div></div>
    <div class="kpi-card"><div class="kpi-label">31–60 Day Window</div><div class="kpi-value">${count("60 Days")}</div><div class="kpi-sub">Plan redistribution</div></div>
    <div class="kpi-card"><div class="kpi-label">61–90 Day Window</div><div class="kpi-value kpi-accent">${count("90 Days")}</div><div class="kpi-sub">Early awareness alert</div></div>
    <div class="kpi-card"><div class="kpi-label">Total Value on Radar</div><div class="kpi-value">${formatINR(items.reduce((s, r) => s + r.original_value, 0))}</div><div class="kpi-sub">${items.length} tracked batches</div></div>
  `;

  const filtered = items.filter((r) => {
    if (tierFilter !== "ALL" && r.alert_tier !== tierFilter) return false;
    if (recFilter !== "ALL" && r.recommendation !== recFilter) return false;
    return true;
  });
  const rows = sortRows(filtered, "radar");

  document.getElementById("radar-table-wrap").innerHTML = rows.length
    ? `<table><thead><tr>
        ${sortTh("radar", "part_code", "Part")}
        ${sortTh("radar", "alert_tier", "Alert Window")}
        ${sortTh("radar", "days_to_nearest_event", "Days Left", true)}
        <th>Trigger Dates</th>
        ${sortTh("radar", "original_value", "Value", true)}
        <th>Suggested</th>
        <th>Decision &amp; Action</th>
      </tr></thead><tbody>
      ${rows.map((r) => `
        <tr>
          <td><div class="cell-title">${escapeHtml(r.part_code)}${demoTag(r.is_demo)}</div><div class="cell-sub">${escapeHtml(r.part_name)} · ${lifecycleBadge(r.lifecycle_status)}</div></td>
          <td>${statusBadge(r.alert_tier)}</td>
          <td class="num">${r.days_to_nearest_event !== null ? `${r.days_to_nearest_event}d` : "—"}</td>
          <td class="cell-sub">${escapeHtml(r.trigger_summary)}</td>
          <td class="num"><strong>${formatINR(r.original_value)}</strong></td>
          <td><span class="badge ${r.recommendation === "Sell" ? "badge-red" : r.recommendation === "Reuse" ? "badge-amber" : "badge-green"}">${escapeHtml(r.recommendation)}</span></td>
          <td>
            <div class="btn-row">
              <select data-radar-decision="${r.id}">
                ${["Sell", "Reuse", "Keep"].map((opt) => `<option value="${opt}" ${(r.radar_decision || r.recommendation) === opt ? "selected" : ""}>${opt}</option>`).join("")}
              </select>
              ${r.remaining_unlisted_qty > 0 && (r.radar_decision || r.recommendation) === "Sell" ? `<button class="btn btn-primary btn-sm" data-list-id="${r.id}">List</button>` : ""}
              <button class="why-btn" data-why-radar="${r.id}">Why this?</button>
            </div>
          </td>
        </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No radar alerts match your filter.</div>`;
}

function renderSuppliersPage() {
  const sups = state.data.suppliers || [];
  const lowRisk = sups.filter((s) => s.risk_level === "Low Risk").length;
  const delayRisk = sups.filter((s) => s.risk_level === "Delay Risk").length;
  const avgScore = sups.length ? (sups.reduce((a, s) => a + s.reliability_score, 0) / sups.length).toFixed(1) : "0";

  document.getElementById("sup-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Suppliers Tracked</div><div class="kpi-value">${sups.length}</div><div class="kpi-sub">Regional &amp; national distributors</div></div>
    <div class="kpi-card"><div class="kpi-label">Average Score</div><div class="kpi-value kpi-accent">${avgScore}/100</div><div class="kpi-sub">60% On-Time · 25% Quality · 15% Delay</div></div>
    <div class="kpi-card"><div class="kpi-label">Low Risk</div><div class="kpi-value kpi-good">${lowRisk}</div><div class="kpi-sub">Score ≥ 85</div></div>
    <div class="kpi-card"><div class="kpi-label">Delay Risk</div><div class="kpi-value kpi-danger">${delayRisk}</div><div class="kpi-sub">Score &lt; 68 — review alternatives</div></div>
  `;

  document.getElementById("supplier-bars-chart").innerHTML = BBCharts.horizontalBars(
    sups, "reliability_score", "name",
    (v) => `${v}/100`,
    (s) => (s.reliability_score >= 85 ? "#16a34a" : s.reliability_score >= 68 ? "#d97706" : "#dc2626")
  );

  document.getElementById("supplier-cards-grid").innerHTML = sups.map((s) => {
    const color = s.reliability_score >= 85 ? "#16a34a" : s.reliability_score >= 68 ? "#d97706" : "#dc2626";
    const badge = s.reliability_score >= 85 ? "badge-green" : s.reliability_score >= 68 ? "badge-amber" : "badge-red";
    const alts = s.suggested_alternatives || [];
    return `
      <article class="supplier-card">
        <div class="market-top">
          <div>
            <div class="market-title">${escapeHtml(s.name)}${demoTag(s.is_demo)}</div>
            <div class="market-meta">${escapeHtml(s.city)} · Lead ${s.lead_time_days}d</div>
          </div>
          <span class="badge ${badge}">${s.reliability_score}/100 · ${escapeHtml(s.risk_level)}</span>
        </div>
        <div class="score-track"><div class="score-fill" style="width:${s.reliability_score}%; background:${color}"></div></div>
        <div class="kv-grid">
          <div class="kv"><div class="k">On-Time Rate</div><div class="v">${s.on_time_rate}% (${s.on_time_orders}/${s.total_orders})</div></div>
          <div class="kv"><div class="k">Defects / Avg Delay</div><div class="v">${s.defect_rate_pct}% / ${s.avg_delay_days}d</div></div>
        </div>
        <div class="cell-sub">${escapeHtml(s.delay_warning)}</div>
        ${alts.length ? `<div class="compare-box">Better alternatives: ${alts.map((a) => `<strong>${escapeHtml(a.name)}</strong> (${a.score}/100, +${a.score_gain})`).join(", ")}</div>` : ""}
        <div class="market-footer">
          <button class="why-btn" data-why-supplier="${s.id}">Why this?</button>
          <button class="btn btn-outline btn-sm" data-log-delivery="${s.id}">+ Log PO Delivery</button>
        </div>
      </article>`;
  }).join("");
}

function renderForecastingPage() {
  const fcs = state.data.forecasts || [];
  const shortage = fcs.filter((f) => f.shortage_soon).length;
  const overstock = fcs.filter((f) => f.overstock_flag).length;
  const rising = fcs.filter((f) => f.trend_label === "Rising").length;

  document.getElementById("fc-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Shortage Alerts</div><div class="kpi-value kpi-danger">${shortage}</div><div class="kpi-sub">Cover ≤ lead time + buffer</div></div>
    <div class="kpi-card"><div class="kpi-label">Overstock Warnings</div><div class="kpi-value">${overstock}</div><div class="kpi-sub">&gt;150 days of cover or falling</div></div>
    <div class="kpi-card"><div class="kpi-label">Rising Demand SKUs</div><div class="kpi-value kpi-good">${rising}</div><div class="kpi-sub">Trend ≥ +12%</div></div>
    <div class="kpi-card"><div class="kpi-label">Forecast Horizon</div><div class="kpi-value kpi-accent">${state.horizon} mo</div><div class="kpi-sub">Weighted avg + trend (statistical)</div></div>
  `;

  const sel = document.getElementById("fc-part-select");
  const prev = state.selectedForecastPart || sel.value;
  sel.innerHTML = fcs.map((f) => `<option value="${escapeHtml(f.part_code)}">${escapeHtml(f.part_code)} — ${escapeHtml(f.part_name)}</option>`).join("");
  if (prev && fcs.some((f) => f.part_code === prev)) sel.value = prev;
  else if (fcs.some((f) => f.part_code === "ESP32-WROOM-32E")) sel.value = "ESP32-WROOM-32E";
  state.selectedForecastPart = sel.value;

  document.getElementById("usage-part-select").innerHTML = sel.innerHTML;
  document.getElementById("usage-part-select").value = sel.value;

  const activeFc = fcs.find((f) => f.part_code === sel.value) || fcs[0];
  if (activeFc) {
    document.getElementById("fc-chart-header").innerHTML = `
      <div>
        <h2>${escapeHtml(activeFc.part_code)} — ${activeFc.trend_label} (${activeFc.trend_pct >= 0 ? "+" : ""}${activeFc.trend_pct}%)</h2>
        <span class="muted">On hand: ${activeFc.quantity} u · Expected stock-out: <strong>${activeFc.stockout_date || ">18 months"}</strong> · Safety stock: ${activeFc.safety_stock} u · Reorder level: ${activeFc.reorder_level} u</span>
      </div>
      <button class="why-btn" data-why-fc="${escapeHtml(activeFc.part_code)}">Why this?</button>
    `;
    document.getElementById("fc-chart-container").innerHTML = BBCharts.forecastChart(activeFc);
  }

  const rows = sortRows(fcs, "forecast");
  document.getElementById("fc-table-wrap").innerHTML = `
    <table><thead><tr>
      ${sortTh("forecast", "part_code", "Part")}
      ${sortTh("forecast", "quantity", "On Hand", true)}
      ${sortTh("forecast", "avg_monthly_demand", "Avg/Mo", true)}
      ${sortTh("forecast", "trend_pct", "Trend", true)}
      ${sortTh("forecast", "safety_stock", "Safety Stock", true)}
      ${sortTh("forecast", "reorder_level", "Reorder Level", true)}
      ${sortTh("forecast", "days_of_cover", "Stock-Out / Cover", true)}
      <th></th>
    </tr></thead><tbody>
    ${rows.map((f) => `
      <tr>
        <td><div class="cell-title">${escapeHtml(f.part_code)}</div><div class="cell-sub">${escapeHtml(f.part_name)}</div></td>
        <td class="num">${f.quantity.toLocaleString("en-IN")}</td>
        <td class="num">${f.avg_monthly_demand}</td>
        <td class="num"><span class="badge ${f.trend_label === "Rising" ? "badge-green" : f.trend_label === "Falling" ? "badge-amber" : "badge-slate"}">${f.trend_label} ${f.trend_pct >= 0 ? "+" : ""}${f.trend_pct}%</span></td>
        <td class="num">${f.safety_stock}</td>
        <td class="num"><strong>${f.reorder_level}</strong></td>
        <td class="num">${f.shortage_soon ? `<span class="badge badge-red">${escapeHtml(f.stockout_date || "Soon")} (${f.days_of_cover}d)</span>` : f.overstock_flag ? `<span class="badge badge-amber">Overstock (${f.days_of_cover >= 999 ? "∞" : f.days_of_cover + "d"})</span>` : `${f.stockout_date || ">18m"} (${f.days_of_cover}d)`}</td>
        <td><button class="why-btn" data-why-fc="${escapeHtml(f.part_code)}">Why this?</button></td>
      </tr>`).join("")}
    </tbody></table>`;
}

function renderProcurementPage() {
  const recs = state.data.procurement || [];
  const plans = state.data.procurement_plans || [];
  const toBuy = recs.filter((r) => r.recommended_qty > 0);
  const surplusFirst = toBuy.filter((r) => r.source_type.includes("Surplus")).length;
  const totalSavings = toBuy.reduce((s, r) => s + r.est_savings, 0);

  document.getElementById("proc-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">SKUs to Buy</div><div class="kpi-value">${toBuy.length}</div><div class="kpi-sub">${recs.length - toBuy.length} on Hold / Overstock</div></div>
    <div class="kpi-card"><div class="kpi-label">Surplus Matches First</div><div class="kpi-value kpi-accent">${surplusFirst}</div><div class="kpi-sub">Found in Mysore Marketplace</div></div>
    <div class="kpi-card"><div class="kpi-label">Est. Procurement Savings</div><div class="kpi-value kpi-good">${formatINR(totalSavings)}</div><div class="kpi-sub">vs. distributor retail PO</div></div>
    <div class="kpi-card"><div class="kpi-label">Saved Draft Plans</div><div class="kpi-value">${plans.length}</div><div class="kpi-sub">Persisted in SQLite</div></div>
  `;

  const rows = sortRows(recs, "procurement");
  document.getElementById("proc-table-wrap").innerHTML = `
    <table><thead><tr>
      ${sortTh("procurement", "part_code", "Part")}
      ${sortTh("procurement", "current_stock", "Stock / Reorder", true)}
      <th>Recommendation</th>
      ${sortTh("procurement", "recommended_qty", "Buy Qty", true)}
      <th>When</th>
      ${sortTh("procurement", "est_savings", "Est. Savings", true)}
      <th>Warnings</th>
      <th>Action</th>
    </tr></thead><tbody>
    ${rows.map((r) => `
      <tr>
        <td><div class="cell-title">${escapeHtml(r.part_code)}</div><div class="cell-sub">${escapeHtml(r.recommended_supplier || r.current_supplier)}</div></td>
        <td class="num">${r.current_stock} / ${r.reorder_level}</td>
        <td><span class="badge ${r.source_type === "Marketplace Surplus" ? "badge-green" : r.recommended_qty > 0 ? "badge-info" : "badge-slate"}">${escapeHtml(r.action)}</span></td>
        <td class="num"><strong>${r.recommended_qty}</strong></td>
        <td>${escapeHtml(r.buy_when)}</td>
        <td class="num">${r.est_savings > 0 ? `<strong class="kpi-good">${formatINR(r.est_savings)}</strong>` : "—"}</td>
        <td class="cell-sub">${r.warnings.length ? escapeHtml(r.warnings[0]) : "OK"}</td>
        <td>
          <div class="btn-row">
            ${r.recommended_qty > 0 ? `<button class="btn btn-primary btn-sm" data-create-plan="${escapeHtml(r.part_code)}">Draft Plan</button>` : ""}
            <button class="why-btn" data-why-proc="${escapeHtml(r.part_code)}">Why this?</button>
          </div>
        </td>
      </tr>`).join("")}
    </tbody></table>`;

  document.getElementById("proc-plans-count").textContent = `${plans.length} plan(s)`;
  document.getElementById("proc-plans-wrap").innerHTML = plans.length
    ? `<table><thead><tr><th>ID</th><th>Part</th><th>Source</th><th class="num">Qty</th><th class="num">Total Cost</th><th class="num">Est. Savings</th><th>Status</th></tr></thead><tbody>
        ${plans.map((p) => `
          <tr>
            <td>#${p.id}</td>
            <td><strong>${escapeHtml(p.part_code)}</strong></td>
            <td>${escapeHtml(p.source_type)}<div class="cell-sub">${escapeHtml(p.source_name)}</div></td>
            <td class="num">${p.qty}</td>
            <td class="num">${formatINR(p.total_cost)}</td>
            <td class="num">${formatINR(p.est_savings)}</td>
            <td><select data-plan-status="${p.id}">${["Draft", "Approved", "Ordered", "Cancelled"].map((st) => `<option ${p.status === st ? "selected" : ""}>${st}</option>`).join("")}</select></td>
          </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No draft plans yet — click Draft Plan on any buy recommendation above.</div>`;
}

function renderReusePage() {
  const { items, summary } = state.data.reuse;
  const scrapPct = Math.round(Number((state.data.settings && state.data.settings.scrap_recovery_rate) ?? 0.25) * 100);
  document.getElementById("reuse-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Eligible Surplus SKUs</div><div class="kpi-value">${summary.total_skus}</div><div class="kpi-sub">Slow, Dead, NRND, or EOL</div></div>
    <div class="kpi-card"><div class="kpi-label">Est. Money Recovered</div><div class="kpi-value kpi-accent">${formatINR(summary.estimated_recovery)}</div><div class="kpi-sub">Category playbook estimate</div></div>
    <div class="kpi-card"><div class="kpi-label">Extra vs. Scrap Floor</div><div class="kpi-value kpi-good">${formatINR(summary.extra_over_scrap)}</div><div class="kpi-sub">Saved over ~${scrapPct}% liquidation</div></div>
    <div class="kpi-card"><div class="kpi-label">E-Waste Avoided</div><div class="kpi-value kpi-good">${summary.ewaste_avoided_kg} kg</div><div class="kpi-sub">Documented weight estimate</div></div>
  `;

  document.getElementById("reuse-cards-grid").innerHTML = items.length
    ? items.map((x) => `
        <article class="reuse-card">
          <div class="market-top">
            <div>
              <div class="market-title">${escapeHtml(x.part_code)}</div>
              <div class="market-meta">${escapeHtml(x.part_name)} · ${escapeHtml(x.industrial_area)}</div>
            </div>
            <div>${healthBadge(x.health_tag)} ${lifecycleBadge(x.lifecycle_status)}</div>
          </div>
          <div class="kv-grid">
            <div class="kv"><div class="k">Est. Recovery</div><div class="v">${formatINR(x.estimated_recovery)}</div></div>
            <div class="kv"><div class="k">E-Waste Avoided</div><div class="v">${x.ewaste_avoided_kg} kg</div></div>
          </div>
          <div class="cell-sub"><strong>Alternative uses:</strong> ${escapeHtml(x.applications.join(" · "))}</div>
          <div class="tag-list">${x.channels.map((c) => `<span class="tag-chip">${escapeHtml(c)}</span>`).join("")}</div>
          <div class="market-footer">
            <button class="why-btn" data-why-reuse="${x.id}">Why this?</button>
            ${x.remaining_unlisted_qty > 0 ? `<button class="btn btn-primary btn-sm" data-list-id="${x.id}">List Surplus</button>` : `<span class="badge badge-green">Listed</span>`}
          </div>
        </article>`).join("")
    : `<div class="empty-state">No Slow/Dead/NRND/EOL components right now.</div>`;
}

// --- Extended page events ---
["radar-tier-filter", "radar-rec-filter"].forEach((id) =>
  document.getElementById(id).addEventListener("change", renderRadarPage)
);
document.getElementById("radar-table-wrap").addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-radar-decision]");
  if (!sel) return;
  await fetchJson(`/api/inventory/${sel.dataset.radarDecision}/radar-action`, { method: "PATCH", body: JSON.stringify({ decision: sel.value }) });
  showToast(`Saved decision: ${sel.value}.`);
  await loadData();
});

document.getElementById("btn-open-supplier").addEventListener("click", () => openModal("supplier-modal"));
document.getElementById("supplier-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const p = Object.fromEntries(fd.entries());
  p.lead_time_days = Number(p.lead_time_days);
  p.total_orders = Number(p.total_orders);
  p.on_time_orders = Number(p.on_time_orders);
  p.defect_rate_pct = Number(p.defect_rate_pct);
  p.avg_delay_days = Number(p.avg_delay_days);
  try {
    await fetchJson("/api/suppliers", { method: "POST", body: JSON.stringify(p) });
    closeModal("supplier-modal");
    e.target.reset();
    showToast("Supplier added and scored!");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("delivery-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await fetchJson(`/api/suppliers/${f.supplier_id.value}/deliveries`, {
      method: "POST",
      body: JSON.stringify({
        po_ref: f.po_ref.value, expected_date: f.expected_date.value, delivered_date: f.delivered_date.value,
        qty_ordered: Number(f.qty_ordered.value), qty_defective: Number(f.qty_defective.value), notes: f.notes.value,
      }),
    });
    closeModal("delivery-modal");
    showToast("PO delivery recorded — supplier score recalculated!");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("fc-part-select").addEventListener("change", (e) => {
  state.selectedForecastPart = e.target.value;
  renderForecastingPage();
});
document.getElementById("fc-horizon-select").addEventListener("change", async (e) => {
  state.horizon = Number(e.target.value);
  await loadData();
});
document.getElementById("btn-open-usage").addEventListener("click", () => {
  const f = document.getElementById("usage-form");
  const now = new Date();
  f.month.value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  openModal("usage-modal");
});
document.getElementById("btn-open-usage-csv").addEventListener("click", () => openModal("usage-csv-modal"));

document.getElementById("usage-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await fetchJson("/api/usage", { method: "POST", body: JSON.stringify({ part_code: f.part_code.value, month: f.month.value, qty_used: Number(f.qty_used.value) }) });
    closeModal("usage-modal");
    showToast("Monthly usage saved — forecast updated!");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("btn-usage-csv-commit").addEventListener("click", async () => {
  try {
    const res = await fetchJson("/api/usage/import-csv", { method: "POST", body: JSON.stringify({ csv_text: document.getElementById("usage-csv-text").value, dry_run: false }) });
    closeModal("usage-csv-modal");
    showToast(`Imported ${res.imported_count} usage rows — forecasts updated!`);
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("proc-plans-wrap").addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-plan-status]");
  if (!sel) return;
  await fetchJson(`/api/procurement/plans/${sel.dataset.planStatus}`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
  showToast(`Plan #${sel.dataset.planStatus} marked ${sel.value}.`);
  await loadData();
});

document.body.addEventListener("click", async (e) => {
  const whyR = e.target.closest("[data-why-radar]");
  if (whyR) {
    const r = state.data.radar_items.find((x) => x.id === Number(whyR.dataset.whyRadar));
    if (r) openWhyDrawer("RADAR ALERT", r.part_code, r.why);
    return;
  }
  const whyS = e.target.closest("[data-why-supplier]");
  if (whyS) {
    const s = state.data.suppliers.find((x) => x.id === Number(whyS.dataset.whySupplier));
    if (s) openWhyDrawer("SUPPLIER SCORE BREAKDOWN", s.name, s.why);
    return;
  }
  const logDel = e.target.closest("[data-log-delivery]");
  if (logDel) {
    const s = state.data.suppliers.find((x) => x.id === Number(logDel.dataset.logDelivery));
    if (!s) return;
    const f = document.getElementById("delivery-form");
    f.reset();
    f.supplier_id.value = s.id;
    const today = new Date().toISOString().slice(0, 10);
    f.expected_date.value = today;
    f.delivered_date.value = today;
    document.getElementById("delivery-modal-title").textContent = `Log Delivery — ${s.name}`;
    openModal("delivery-modal");
    return;
  }
  const whyF = e.target.closest("[data-why-fc]");
  if (whyF) {
    const fc = state.data.forecasts.find((x) => x.part_code === whyF.dataset.whyFc);
    if (fc) openWhyDrawer("STATISTICAL FORECAST", fc.part_code, fc.why);
    return;
  }
  const whyP = e.target.closest("[data-why-proc]");
  if (whyP) {
    const pr = state.data.procurement.find((x) => x.part_code === whyP.dataset.whyProc);
    if (pr) openWhyDrawer("PROCUREMENT RULE", pr.part_code, pr.why);
    return;
  }
  const whyRe = e.target.closest("[data-why-reuse]");
  if (whyRe) {
    const rx = state.data.reuse.items.find((x) => x.id === Number(whyRe.dataset.whyReuse));
    if (rx) openWhyDrawer("REUSE & E-WASTE", rx.part_code, rx.why);
    return;
  }
  const planBtn = e.target.closest("[data-create-plan]");
  if (planBtn) {
    const r = state.data.procurement.find((x) => x.part_code === planBtn.dataset.createPlan);
    if (!r) return;
    const srcName = r.surplus_options.length ? `${r.surplus_options[0].seller_company} (${r.surplus_options[0].industrial_area})` : (r.recommended_supplier || r.current_supplier);
    await fetchJson("/api/procurement/plans", {
      method: "POST",
      body: JSON.stringify({
        part_code: r.part_code, source_type: r.source_type === "None" ? "Supplier PO" : r.source_type,
        source_name: srcName, qty: r.recommended_qty, est_unit_price: r.est_unit_price,
        est_savings: r.est_savings, notes: `Timing: ${r.buy_when}`,
      }),
    });
    showToast(`Draft plan saved for ${r.part_code}!`);
    await loadData();
  }
});
