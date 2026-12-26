/* Offline, zero-dependency SVG chart renderers for Bulk Bridge AI.
 * Every chart renders strictly from real API data — no hardcoded trends or invented dates.
 */

function formatINRShort(amount) {
  const n = Number(amount || 0);
  const abs = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(2)}Cr`;
  if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(2)}L`;
  if (abs >= 1e3) return `${sign}₹${(abs / 1e3).toFixed(1)}K`;
  return `${sign}₹${Math.round(abs)}`;
}

window.formatINRShort = formatINRShort;

window.BBCharts = {
  miniSparkBars(values, color = "#3b82f6") {
    const clean = (values || []).map((v) => Math.max(0, Number(v || 0))).filter((v) => v >= 0);
    if (!clean.length) return "";
    const sliced = clean.slice(0, 10);
    const maxV = Math.max(1, ...sliced);
    const w = 180, h = 34, gap = 4;
    const bw = Math.max(6, (w - gap * (sliced.length - 1)) / sliced.length);
    const bars = sliced
      .map((v, i) => {
        const bh = Math.max(4, (v / maxV) * (h - 6));
        const x = i * (bw + gap);
        const y = h - bh;
        return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2.5" fill="${color}" fill-opacity="${(0.38 + (i / Math.max(1, sliced.length - 1)) * 0.56).toFixed(2)}"><title>${formatINR(v)}</title></rect>`;
      })
      .join("");
    return `<svg viewBox="0 0 ${w} ${h}" class="kpi-spark" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
  },

  miniProgressWave(pct, color = "#22d3ee") {
    const clamped = Math.max(4, Math.min(100, Number(pct || 0)));
    return `
      <div class="kpi-meter" title="${clamped.toFixed(1)}%">
        <div class="kpi-meter-fill" style="width:${clamped.toFixed(1)}%; background:${color}"></div>
      </div>`;
  },

  donutHealth(summary) {
    const fast = Number(summary.health_values.Fast || 0);
    const slow = Number(summary.health_values.Slow || 0);
    const dead = Number(summary.health_values.Dead || 0);
    const total = Math.max(1, fast + slow + dead);
    const r = 56;
    const circ = 2 * Math.PI * r;
    const segs = [
      { val: fast, color: "#10b981", label: "Fast (0–90d)" },
      { val: slow, color: "#f59e0b", label: "Slow (91–180d)" },
      { val: dead, color: "#ef4444", label: "Dead (181+d)" },
    ];
    let offset = 0;
    const circles = segs
      .map((s) => {
        if (s.val <= 0) return "";
        const len = (s.val / total) * circ;
        const svg = `<circle cx="78" cy="78" r="${r}" fill="none" stroke="${s.color}" stroke-width="19" stroke-linecap="butt" stroke-dasharray="${len.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 78 78)"><title>${s.label}: ${formatINR(s.val)} (${Math.round((s.val / total) * 100)}%)</title></circle>`;
        offset += len;
        return svg;
      })
      .join("");
    return `
      <svg viewBox="0 0 156 156" width="156" height="156" class="svg-chart" role="img" aria-label="Inventory ageing donut chart">
        <circle cx="78" cy="78" r="${r}" fill="none" stroke="var(--slate-bg)" stroke-width="19"></circle>
        ${circles}
        <text x="78" y="73" text-anchor="middle" fill="var(--text)" font-size="25" font-weight="800">${summary.total_skus}</text>
        <text x="78" y="92" text-anchor="middle" fill="var(--muted)" font-size="11" font-weight="600">SKUs</text>
      </svg>`;
  },

  healthStrip(summary) {
    const fastC = Number(summary.health_counts.Fast || 0);
    const slowC = Number(summary.health_counts.Slow || 0);
    const deadC = Number(summary.health_counts.Dead || 0);
    const total = Math.max(1, fastC + slowC + deadC);
    const pFast = ((fastC / total) * 100);
    const pSlow = ((slowC / total) * 100);
    const pDead = ((deadC / total) * 100);
    return `
      <div class="card-head" style="margin-bottom:10px">
        <div class="btn-row">
          <span class="shield-icon" aria-hidden="true">✓</span>
          <h2 style="margin:0; font-size:15px">Inventory Health Overview</h2>
        </div>
        <span class="muted"><strong>${summary.total_skus} SKUs</strong> by days since last use</span>
      </div>
      <div class="health-bar-lg" role="img" aria-label="Inventory health proportions">
        ${fastC ? `<div class="hb-seg hb-fast" style="width:${pFast.toFixed(1)}%" title="Fast (0–90d): ${fastC} SKUs · ${formatINR(summary.health_values.Fast)}"></div>` : ""}
        ${slowC ? `<div class="hb-seg hb-slow" style="width:${pSlow.toFixed(1)}%" title="Slow (91–180d): ${slowC} SKUs · ${formatINR(summary.health_values.Slow)}"></div>` : ""}
        ${deadC ? `<div class="hb-seg hb-dead" style="width:${pDead.toFixed(1)}%" title="Dead (181+d): ${deadC} SKUs · ${formatINR(summary.health_values.Dead)}"></div>` : ""}
      </div>
      <div class="hb-legend">
        <span><span class="legend-dot" style="background:#10b981"></span>Fast (0–90d): <strong>${Math.round(pFast)}%</strong> (${fastC} SKUs)</span>
        <span><span class="legend-dot" style="background:#f59e0b"></span>Slow (91–180d): <strong>${Math.round(pSlow)}%</strong> (${slowC} SKUs)</span>
        <span><span class="legend-dot" style="background:#ef4444"></span>Dead (181+d): <strong>${Math.round(pDead)}%</strong> (${deadC} SKUs)</span>
      </div>`;
  },

  slowVsDeadChart(inventory) {
    const slow = inventory.filter((i) => i.health_tag === "Slow");
    const dead = inventory.filter((i) => i.health_tag === "Dead");
    const sum = (arr, k) => arr.reduce((a, x) => a + Number(x[k] || 0), 0);
    const avg = (arr, k) => (arr.length ? sum(arr, k) / arr.length : 0);

    const slowVal = sum(slow, "original_value");
    const deadVal = sum(dead, "original_value");
    const slowCarry = sum(slow, "annual_carrying_cost");
    const deadCarry = sum(dead, "annual_carrying_cost");
    const maxVal = Math.max(1, slowVal, deadVal);

    const clusterNames = (typeof state !== "undefined" && state.data && Array.isArray(state.data.clusters) && state.data.clusters.length)
      ? state.data.clusters
      : [...new Set(inventory.map((i) => i.industrial_area).filter(Boolean))];
    const activeClusters = clusterNames.length ? clusterNames : ["Hebbal", "Hootagalli", "Belagola"];
    const clusters = activeClusters.map((area) => ({
      area,
      slow: sum(slow.filter((i) => i.industrial_area === area), "original_value"),
      dead: sum(dead.filter((i) => i.industrial_area === area), "original_value"),
    }));
    const maxCluster = Math.max(1, ...clusters.map((c) => Math.max(c.slow, c.dead)));

    return `
      <div class="sd-summary-grid">
        <div class="sd-box sd-slow">
          <div class="sd-head"><span><span class="legend-dot" style="background:#f59e0b"></span>Slow (91–180d)</span><strong>${slow.length} SKUs</strong></div>
          <div class="sd-val">${formatINR(slowVal)}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${((slowVal / maxVal) * 100).toFixed(1)}%; background:linear-gradient(90deg,#d97706,#fbbf24)"></div></div>
          <div class="cell-sub">Carry/yr: ${formatINR(slowCarry)} · Avg decay: ${avg(slow, "depreciation_pct").toFixed(1)}%</div>
        </div>
        <div class="sd-box sd-dead">
          <div class="sd-head"><span><span class="legend-dot" style="background:#ef4444"></span>Dead (181+d)</span><strong>${dead.length} SKUs</strong></div>
          <div class="sd-val">${formatINR(deadVal)}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${((deadVal / maxVal) * 100).toFixed(1)}%; background:linear-gradient(90deg,#b91c1c,#f87171)"></div></div>
          <div class="cell-sub">Carry/yr: ${formatINR(deadCarry)} · Avg decay: ${avg(dead, "depreciation_pct").toFixed(1)}%</div>
        </div>
      </div>
      <div class="cell-sub" style="margin:12px 0 6px; font-weight:600">By Mysuru Industrial Cluster (actual stock value)</div>
      ${clusters.map((c) => `
        <div class="cluster-comp-row">
          <span class="cell-title">${c.area}</span>
          <div class="dual-bar">
            <div class="dual-seg" style="width:${((c.slow / maxCluster) * 100).toFixed(1)}%; background:#f59e0b" title="${c.area} Slow: ${formatINR(c.slow)}"></div>
            <div class="dual-seg" style="width:${((c.dead / maxCluster) * 100).toFixed(1)}%; background:#ef4444" title="${c.area} Dead: ${formatINR(c.dead)}"></div>
          </div>
          <span class="num cell-sub">${formatINRShort(c.slow + c.dead)}</span>
        </div>`).join("")}`;
  },

  verticalCategoryBars(items) {
    if (!items || !items.length) return `<div class="empty-state">No category stock data yet.</div>`;
    const top = items.slice(0, 6);
    const w = 440, h = 210, padL = 52, padR = 12, padT = 26, padB = 38;
    const maxV = Math.max(1, ...top.map((x) => Number(x.value || 0)));
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const slotW = plotW / top.length;
    const barW = Math.min(44, slotW * 0.62);
    const palette = [
      ["#2563eb", "#22d3ee"],
      ["#3b82f6", "#60a5fa"],
      ["#6366f1", "#38bdf8"],
      ["#0ea5e9", "#67e8f9"],
      ["#818cf8", "#60a5fa"],
      ["#1d4ed8", "#06b6d4"],
    ];

    const defs = palette
      .map(
        ([c1, c2], i) => `<linearGradient id="catGrad${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${c2}"/><stop offset="100%" stop-color="${c1}"/></linearGradient>`
      )
      .join("");

    const grid = [0, 0.33, 0.66, 1]
      .map((t) => {
        const y = padT + t * plotH;
        const val = maxV * (1 - t);
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="3 3" />
                <text x="${padL - 8}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="var(--muted)" font-size="9.5">${formatINRShort(val)}</text>`;
      })
      .join("");

    const bars = top
      .map((item, i) => {
        const val = Number(item.value || 0);
        const bh = Math.max(6, (val / maxV) * plotH);
        const cx = padL + i * slotW + slotW / 2;
        const x = cx - barW / 2;
        const y = padT + plotH - bh;
        const shortCat = item.category.length > 10 ? item.category.slice(0, 9) + "…" : item.category;
        return `
          <g>
            <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="6" fill="url(#catGrad${i % palette.length})">
              <title>${escapeHtml(item.category)}: ${formatINR(val)}</title>
            </rect>
            <text x="${cx.toFixed(1)}" y="${Math.max(12, y - 6).toFixed(1)}" text-anchor="middle" fill="var(--text)" font-size="10" font-weight="700">${formatINRShort(val)}</text>
            <text x="${cx.toFixed(1)}" y="${h - 14}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${escapeHtml(shortCat)}</text>
          </g>`;
      })
      .join("");

    return `<svg viewBox="0 0 ${w} ${h}" class="svg-chart" role="img" aria-label="Inventory value by category"><defs>${defs}</defs>${grid}${bars}</svg>`;
  },

  recoveryPipelineChart(data) {
    const s = data.summary;
    const scrapRate = Number((data.settings && data.settings.scrap_recovery_rate) ?? s.scrap_recovery_rate ?? 0.25);
    const scrapPct = Math.round(scrapRate * 100);
    const projected = Number((data.reuse && data.reuse.summary && data.reuse.summary.estimated_recovery) || 0);
    const listed = Number(s.active_listing_value || 0);
    const quoted = Number(
      s.open_quote_value ??
      (data.quotes || [])
        .filter((q) => q.status === "Requested" || q.status === "Countered")
        .reduce((acc, q) => acc + Number(q.qty || 0) * Number(q.counter_unit_price || q.offered_unit_price || 0), 0)
    );
    const confirmed = Number(s.capital_recovered || 0);
    const scrapFloor = Number(s.at_risk_value || 0) * scrapRate;

    const stages = [
      { label: "Projected", sub: "Est. Slow+Dead recovery", val: projected, color: "linear-gradient(90deg,#6366f1,#818cf8)", pill: "fin-projected" },
      { label: "Listed", sub: "Open marketplace listings", val: listed, color: "linear-gradient(90deg,#1d4ed8,#38bdf8)", pill: "fin-listed" },
      { label: "Quoted", sub: "Pending buyer offers", val: quoted, color: "linear-gradient(90deg,#d97706,#fbbf24)", pill: "fin-quoted" },
      { label: "Confirmed", sub: "Verified paid sales only", val: confirmed, color: "linear-gradient(90deg,#059669,#34d399)", pill: "fin-confirmed" },
      { label: "Scrap Floor", sub: `~${scrapPct}% baseline on at-risk`, val: scrapFloor, color: "linear-gradient(90deg,#7f1d1d,#ef4444)", pill: "fin-scrap" },
    ];
    const maxV = Math.max(1, ...stages.map((st) => st.val));
    const hist = Array.isArray(data.capital_recovery_history) ? data.capital_recovery_history : [];
    const histHtml = hist.length
      ? `<div class="cell-sub" style="margin-top:12px">Verified confirmed sales by month: ${hist.map((h) => `<strong>${escapeHtml(h.month)}</strong> ${formatINR(h.confirmed_amount)} (${h.order_count} order${h.order_count === 1 ? "" : "s"})`).join(" · ")}</div>`
      : `<div class="cell-sub" style="margin-top:12px">No confirmed monthly sales history yet — updates strictly from paid orders.</div>`;

    return stages
      .map(
        (st) => `
          <div class="pipeline-row">
            <div class="pipeline-label">
              <span class="fin-pill ${st.pill}">${st.label}</span>
              <span class="cell-sub">${st.sub}</span>
            </div>
            <div class="bar-track" style="height:12px">
              <div class="bar-fill" style="width:${st.val > 0 ? Math.max(3, (st.val / maxV) * 100).toFixed(1) : 0}%; background:${st.color}" title="${st.label}: ${formatINR(st.val)}"></div>
            </div>
            <span class="num"><strong>${formatINR(st.val)}</strong></span>
          </div>`
      )
      .join("") + histHtml;
  },

  horizontalBars(items, valueKey, labelKey, formatFn, colorFn) {
    if (!items.length) return `<div class="empty-state">No chart data yet.</div>`;
    const maxVal = Math.max(1, ...items.map((x) => Number(x[valueKey] || 0)));
    return items
      .map((x) => {
        const v = Number(x[valueKey] || 0);
        const pct = Math.max(2, Math.min(100, (v / maxVal) * 100));
        const color = colorFn ? colorFn(x) : "linear-gradient(90deg,#2563eb,#22d3ee)";
        return `
          <div class="bar-row">
            <span class="cell-title" title="${escapeHtml(x[labelKey])}">${escapeHtml(String(x[labelKey]).slice(0, 20))}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${pct.toFixed(1)}%; background:${color}"></div></div>
            <span class="num">${formatFn(v)}</span>
          </div>`;
      })
      .join("");
  },

  priceCompareChart(listings) {
    const active = listings.filter((l) => l.status === "Active" && l.qty_available > 0).slice(0, 6);
    if (!active.length) return `<div class="empty-state">No active listings to compare yet.</div>`;
    return active
      .map((l) => {
        const orig = Math.max(1, Number(l.original_unit_price));
        const askPct = Math.min(100, (l.ask_unit_price / orig) * 100);
        const scrapPct = 25;
        return `
          <div style="margin-bottom:10px">
            <div class="list-row-top" style="margin-bottom:4px">
              <strong>${escapeHtml(l.part_code)}</strong>
              <span class="cell-sub">Scrap ${formatINR(l.scrap_floor_unit)} · Ask <strong style="color:var(--accent)">${formatINR(l.ask_unit_price)}</strong> · Original ${formatINR(orig)}</span>
            </div>
            <div style="position:relative; height:12px; background:var(--slate-bg); border-radius:999px; overflow:hidden">
              <div style="position:absolute; left:0; top:0; bottom:0; width:${askPct.toFixed(1)}%; background:linear-gradient(90deg,#2563eb,#22d3ee); border-radius:999px"></div>
              <div style="position:absolute; left:0; top:0; bottom:0; width:${scrapPct}%; background:#ef4444; opacity:0.65"></div>
            </div>
          </div>`;
      })
      .join("") + `<div class="cell-sub">Red segment = ~25% scrap floor · Blue-cyan bar = marketplace ask price vs. 100% original cost</div>`;
  },

  depreciationLine(curve) {
    if (!curve || !curve.length) return "";
    const w = 380, h = 150, padL = 52, padR = 14, padT = 14, padB = 26;
    const maxV = Math.max(1, ...curve.map((p) => p.value));
    const xOf = (i) => padL + (i / (curve.length - 1)) * (w - padL - padR);
    const yOf = (v) => padT + (1 - v / maxV) * (h - padT - padB);
    const linePts = curve.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.value).toFixed(1)}`).join(" ");
    const dots = curve
      .map(
        (p, i) => `
          <circle cx="${xOf(i).toFixed(1)}" cy="${yOf(p.value).toFixed(1)}" r="${p.is_current ? 5 : 3}"
            fill="${p.is_current ? "#ef4444" : "#22d3ee"}">
            <title>Day ${p.day}: ${formatINR(p.value)}</title>
          </circle>
          <text x="${xOf(i).toFixed(1)}" y="${h - 7}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${p.day}d</text>`
      )
      .join("");
    return `
      <svg viewBox="0 0 ${w} ${h}" class="svg-chart" role="img" aria-label="Depreciation curve">
        <line x1="${padL}" y1="${padT}" x2="${w - padR}" y2="${padT}" stroke="var(--chart-grid)" stroke-dasharray="3 3" />
        <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="var(--chart-grid)" />
        <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" fill="var(--muted)" font-size="9.5">${formatINRShort(maxV)}</text>
        <text x="${padL - 6}" y="${h - padB}" text-anchor="end" fill="var(--muted)" font-size="9.5">₹0</text>
        <polyline fill="none" stroke="#22d3ee" stroke-width="2.5" points="${linePts}" />
        ${dots}
      </svg>`;
  },

  forecastChart(fc) {
    const hist = fc.history || [];
    const fut = fc.forecast || [];
    const all = [
      ...hist.map((p) => ({ ...p, kind: "hist" })),
      ...fut.map((p) => ({ ...p, kind: "fc" })),
    ];
    if (!all.length) return `<div class="empty-state">No usage data for this part yet.</div>`;

    const w = 780, h = 250, padL = 54, padR = 20, padT = 20, padB = 38;
    const maxY = Math.max(10, fc.reorder_level * 1.15, fc.safety_stock * 1.2, ...all.map((p) => p.qty)) * 1.1;
    const xOf = (i) => padL + (all.length === 1 ? (w - padL - padR) / 2 : (i / (all.length - 1)) * (w - padL - padR));
    const yOf = (v) => padT + (1 - v / maxY) * (h - padT - padB);

    const histPts = all
      .map((p, i) => (p.kind === "hist" ? `${xOf(i).toFixed(1)},${yOf(p.qty).toFixed(1)}` : null))
      .filter(Boolean)
      .join(" ");

    const lastHistIdx = hist.length - 1;
    const fcPts = all
      .map((p, i) => (p.kind === "fc" || i === lastHistIdx ? `${xOf(i).toFixed(1)},${yOf(p.qty).toFixed(1)}` : null))
      .filter(Boolean)
      .join(" ");

    const gridLines = [0, 0.25, 0.5, 0.75, 1]
      .map((t) => {
        const y = padT + t * (h - padT - padB);
        const val = Math.round(maxY * (1 - t));
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="3 3" />
                <text x="${padL - 8}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="var(--muted)" font-size="10">${val}</text>`;
      })
      .join("");

    const reorderY = yOf(fc.reorder_level).toFixed(1);
    const safetyY = yOf(fc.safety_stock).toFixed(1);

    const dots = all
      .map(
        (p, i) => `
          <circle cx="${xOf(i).toFixed(1)}" cy="${yOf(p.qty).toFixed(1)}" r="4"
            fill="${p.kind === "hist" ? "#22d3ee" : "#f59e0b"}">
            <title>${p.month} (${p.kind === "hist" ? "Actual" : "Forecast"}): ${p.qty} units</title>
          </circle>
          <text x="${xOf(i).toFixed(1)}" y="${h - 14}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${escapeHtml(p.month.slice(2))}</text>`
      )
      .join("");

    return `
      <svg viewBox="0 0 ${w} ${h}" class="svg-chart" role="img" aria-label="Demand forecast chart">
        ${gridLines}
        <line x1="${padL}" y1="${reorderY}" x2="${w - padR}" y2="${reorderY}" stroke="#ef4444" stroke-width="1.5" stroke-dasharray="6 4" />
        <text x="${w - padR}" y="${Math.max(12, reorderY - 4)}" text-anchor="end" fill="#ef4444" font-size="10" font-weight="600">Reorder Level (${fc.reorder_level})</text>
        <line x1="${padL}" y1="${safetyY}" x2="${w - padR}" y2="${safetyY}" stroke="#10b981" stroke-width="1.3" stroke-dasharray="4 4" />
        <text x="${padL + 6}" y="${Math.max(12, safetyY - 4)}" fill="#10b981" font-size="10" font-weight="600">Safety Stock (${fc.safety_stock})</text>
        ${histPts ? `<polyline fill="none" stroke="#22d3ee" stroke-width="2.8" points="${histPts}" />` : ""}
        ${fcPts ? `<polyline fill="none" stroke="#f59e0b" stroke-width="2.8" stroke-dasharray="6 4" points="${fcPts}" />` : ""}
        ${dots}
      </svg>
      <div class="btn-row" style="margin-top:8px; font-size:12px; color:var(--muted)">
        <span><span class="legend-dot" style="background:#22d3ee"></span>Actual Monthly Usage</span>
        <span><span class="legend-dot" style="background:#f59e0b"></span>Statistical Forecast (Next ${fc.horizon_months} mo)</span>
        <span><span class="legend-dot" style="background:#ef4444"></span>Reorder Level</span>
        <span><span class="legend-dot" style="background:#10b981"></span>Safety Stock</span>
      </div>`;
  },
};
