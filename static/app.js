/* Core state, UI utilities, Overview, Action Center, Inventory, Marketplace & Cancellations. */

const state = {
  data: null,
  activeTab: "overview",
  activeMktView: "listings",
  horizon: 6,
  selectedForecastPart: null,
  sortState: {
    inventory: { key: "days_idle", dir: "desc" },
    orders: { key: "id", dir: "desc" },
    radar: { key: "days_to_nearest_event", dir: "asc" },
    forecast: { key: "days_of_cover", dir: "asc" },
    procurement: { key: "est_savings", dir: "desc" },
  },
  activeBuyListing: null,
  confirmCallback: null,
};

const TAB_META = {
  overview: ["Home", "See money stuck in unused stock and fix the top 3 actions."],
  inventory: ["Inventory", "Stock health (Fast 0–90, Slow 91–180, Dead 181+), cancellations, reuse, and stop-production radar."],
  marketplace: ["Marketplace", "Compare prices, list surplus, handle quotes, and track confirmed orders."],
  suppliers: ["Suppliers", "Check delivery reliability, delay warnings, and better supplier options."],
  planning: ["Planning", "3–6 month demand forecasts, buy advice, and the full action list."],
  ai: ["Ask AI", "Talk about your inventory and get suggestions from live data."],
};

// Map legacy deep-link/shortcut tab names to the 5 simplified top-level pages + sub-tab
const LEGACY_TAB_MAP = {
  actions: ["planning", "actions"],
  forecasting: ["planning", "forecasting"],
  procurement: ["planning", "procurement"],
  cancellations: ["inventory", "cancellations"],
  reuse: ["inventory", "reuse"],
  radar: ["inventory", "radar"],
};

const WHY_EXPLANATIONS = {
  "health-overview": {
    kicker: "CALCULATED IN CODE",
    title: "Stock Health & Discount Rules",
    body: "Health is based on days since last use (not LLM): Fast 0–90 days, Slow 91–180 days, Dead 181+ days. Suggested discount: Slow 10%, Dead 25%, plus 10 percentage points if stop-production is within 60 days. Value drop = (days/365 × 20%) + lifecycle penalty.",
  },
  "marketplace-pricing": {
    kicker: "PRICE COMPARISON BASELINE",
    title: "Why Compare Against ~25% Scrap?",
    body: "Traditional liquidation and scrap dealers typically recover only ~25% of original component value in Mysore's HMLV market. Peer-to-peer surplus pricing uses suggested age/lifecycle discounts (5%–40%) so sellers recover more and local MSMEs buy below distributor retail.",
  },
  "radar-tiers": {
    kicker: "ALERT WINDOWS",
    title: "90 / 60 / 30-Day Advance Alerts",
    body: "Alerts evaluate the nearest of shelf_life_date or eol_date relative to today: Overdue (≤0d), 30 Days (1–30d), 60 Days (31–60d), 90 Days (61–90d). Decisions: 'Sell' when EOL, ≤30d, or Dead; 'Reuse' when Slow before expiry; 'Keep' otherwise.",
  },
  "supplier-formula": {
    kicker: "WEIGHTED SCORE FORMULA",
    title: "Supplier Reliability Score (0–100)",
    body: "Score = (On-Time % × 0.60) + (max(0, 100 − defect% × 8) × 0.25) + (max(0, 100 − avg_delay_days × 5) × 0.15). Low Risk ≥85, Moderate 68–84.9, Delay Risk <68. Logging a new PO delivery recalculates all averages live.",
  },
  "procurement-rules": {
    kicker: "SURPLUS-FIRST LOGIC",
    title: "Procurement Recommendation Rules",
    body: "Target stock = max(Reorder Level, 3-month statistical demand forecast). If on-hand stock falls short (and demand isn't falling without an imminent shortage), Bulk Bridge checks active Mysore Marketplace surplus FIRST before recommending a distributor PO.",
  },
  "reuse-rules": {
    kicker: "PLAYBOOK & E-WASTE FORMULA",
    title: "Estimated Recovery & E-Waste Avoided",
    body: "Alternative uses and B2B/B2C channels come from a deterministic category playbook. E-waste avoided (kg) = quantity × unit_weight_grams ÷ 1000 (using batch weight or documented category defaults: PCB 45g, Storage 18g, RF 11g, MCU 4.5g, Power IC 3g, Analog 2.2g, Sensor 2g).",
  },
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatINR(amount) {
  return "₹" + Math.round(Number(amount || 0)).toLocaleString("en-IN");
}

function demoTag(flag) {
  return flag ? `<span class="badge badge-demo" title="Sample demo record">Demo data</span>` : "";
}

function healthBadge(tag) {
  if (tag === "Fast") return `<span class="badge badge-green">Fast</span>`;
  if (tag === "Slow") return `<span class="badge badge-amber">Slow</span>`;
  return `<span class="badge badge-red">Dead</span>`;
}

function lifecycleBadge(status) {
  if (status === "EOL") return `<span class="badge badge-red">EOL</span>`;
  if (status === "NRND") return `<span class="badge badge-amber">NRND</span>`;
  return `<span class="badge badge-slate">Active</span>`;
}

function statusBadge(status) {
  const map = {
    Active: "badge-green", Delivered: "badge-green", Accepted: "badge-green",
    Confirmed: "badge-info", Dispatched: "badge-info", Countered: "badge-amber",
    Requested: "badge-amber", Paused: "badge-slate", Draft: "badge-slate",
    Approved: "badge-info", Ordered: "badge-green",
    Rejected: "badge-red", Cancelled: "badge-red", Sold: "badge-slate",
    Overdue: "badge-red", "30 Days": "badge-red", "60 Days": "badge-amber",
    "90 Days": "badge-info", "Lifecycle Watch": "badge-slate",
  };
  return `<span class="badge ${map[status] || "badge-slate"}">${escapeHtml(status)}</span>`;
}

function showToast(msg, type = "success") {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const icon = type === "error" ? "!" : type === "info" ? "i" : "✓";
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.innerHTML = `<span class="toast-icon">${icon}</span><span>${escapeHtml(msg)}</span><button class="toast-close" aria-label="Dismiss">×</button>`;
  el.querySelector(".toast-close").addEventListener("click", () => el.remove());
  stack.appendChild(el);
  while (stack.children.length > 4) stack.firstElementChild.remove();
  setTimeout(() => {
    el.style.transition = "opacity 0.2s ease, transform 0.2s ease";
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    setTimeout(() => el.remove(), 220);
  }, type === "error" ? 5200 : 3400);
}

let lastModalFocus = null;
function openModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el.classList.contains("hidden")) lastModalFocus = document.activeElement;
  el.classList.remove("hidden");
  const first = el.querySelector("input:not([type=hidden]):not(:disabled), select:not(:disabled), textarea:not(:disabled), button:not([data-close]):not(:disabled)");
  if (first) setTimeout(() => first.focus(), 20);
}
function closeModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.add("hidden");
  if (lastModalFocus && document.contains(lastModalFocus) && el.contains(document.activeElement)) {
    lastModalFocus.focus();
  }
}

function confirmAction(title, message, onConfirm) {
  document.getElementById("confirm-title").textContent = title;
  document.getElementById("confirm-message").textContent = message;
  state.confirmCallback = onConfirm;
  openModal("confirm-modal");
}

function openDrawer(kicker, title, html) {
  document.getElementById("drawer-kicker").textContent = kicker;
  document.getElementById("drawer-title").textContent = title;
  document.getElementById("drawer-body").innerHTML = html;
  document.getElementById("detail-drawer").classList.remove("hidden");
  document.getElementById("drawer-backdrop").classList.remove("hidden");
}

function closeDrawer() {
  document.getElementById("detail-drawer").classList.add("hidden");
  document.getElementById("drawer-backdrop").classList.add("hidden");
}

function openWhyDrawer(kicker, title, text) {
  openDrawer(kicker, title, `<div class="why-box"><strong>Why this?</strong><br /><br />${escapeHtml(text)}</div>`);
}

function sortRows(rows, tableKey) {
  const { key, dir } = state.sortState[tableKey] || {};
  if (!key) return rows;
  return [...rows].sort((a, b) => {
    const va = a[key] ?? "";
    const vb = b[key] ?? "";
    const cmp = typeof va === "number" && typeof vb === "number"
      ? va - vb
      : String(va).localeCompare(String(vb), undefined, { numeric: true });
    return dir === "asc" ? cmp : -cmp;
  });
}

function sortTh(tableKey, colKey, label, isNum = false) {
  const cur = state.sortState[tableKey] || {};
  const arrow = cur.key === colKey ? (cur.dir === "asc" ? " ▲" : " ▼") : "";
  return `<th class="sortable ${isNum ? "num" : ""}" data-sort-table="${tableKey}" data-sort-key="${colKey}">${label}${arrow}</th>`;
}

function switchInvView(view) {
  document.querySelectorAll("[data-inv-view]").forEach((b) => b.classList.toggle("active", b.dataset.invView === view));
  document.querySelectorAll(".inv-subview").forEach((p) => p.classList.toggle("active", p.id === `inv-view-${view}`));
}

function switchPlanView(view) {
  document.querySelectorAll("[data-plan-view]").forEach((b) => b.classList.toggle("active", b.dataset.planView === view));
  document.querySelectorAll(".plan-subview").forEach((p) => p.classList.toggle("active", p.id === `plan-view-${view}`));
}

function switchTab(tab, updateHash = true, subView = null) {
  if (LEGACY_TAB_MAP[tab]) {
    const [parent, child] = LEGACY_TAB_MAP[tab];
    tab = parent;
    subView = subView || child;
  }
  if (!TAB_META[tab]) tab = "overview";
  state.activeTab = tab;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  if (tab === "inventory" && subView) switchInvView(subView);
  if (tab === "planning" && subView) switchPlanView(subView);
  if (tab === "marketplace" && subView) switchMktView(subView);
  if (tab === "ai" && typeof window.loadAiChat === "function") window.loadAiChat();
  const [title, sub] = TAB_META[tab];
  document.getElementById("page-title").textContent = title;
  document.getElementById("page-subtitle").textContent = sub;
  try { localStorage.setItem("bb_last_tab", tab); } catch (_) {}
  if (updateHash && location.hash !== `#${tab}`) history.pushState(null, "", `#${tab}`);
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebar-backdrop").classList.add("hidden");
  const fab = document.getElementById("fab-ai");
  if (fab) fab.classList.toggle("hidden", tab === "ai" || !state.user);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function initTabRouting() {
  const fromHash = location.hash.replace(/^#/, "");
  let initial = TAB_META[fromHash] ? fromHash : null;
  if (!initial) {
    try { initial = localStorage.getItem("bb_last_tab"); } catch (_) {}
  }
  switchTab(initial || "overview", false);
  window.addEventListener("popstate", () => {
    const tab = location.hash.replace(/^#/, "");
    switchTab(TAB_META[tab] ? tab : "overview", false);
  });
}

function switchMktView(view) {
  state.activeMktView = view;
  document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b.dataset.mktView === view));
  document.querySelectorAll(".mkt-subview").forEach((p) => p.classList.toggle("active", p.id === `mkt-view-${view}`));
}

async function fetchJson(url, options = {}) {
  const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `Request failed (${res.status})`);
  return body;
}

async function loadData() {
  const bar = document.getElementById("loading-bar");
  bar?.classList.remove("hidden");
  try {
    state.data = await fetchJson(`/api/bootstrap?horizon=${state.horizon}`);
    renderAll();
  } finally {
    bar?.classList.add("hidden");
  }
}

function getRates() {
  const s = (state.data && state.data.settings) || {};
  return {
    carryPct: Math.round(Number(s.annual_carrying_rate ?? 0.2) * 100),
    scrapPct: Math.round(Number(s.scrap_recovery_rate ?? 0.25) * 100),
    scrapRate: Number(s.scrap_recovery_rate ?? 0.25),
  };
}

function renderAll() {
  if (!state.data) return;
  const supList = document.getElementById("suppliers-datalist");
  if (supList) {
    supList.innerHTML = (state.data.suppliers || [])
      .map((s) => `<option value="${escapeHtml(s.name)}"></option>`)
      .join("");
  }
  renderNotifications();
  renderOverview();
  renderActionCenter();
  renderInventory();
  renderMarketplace();
  renderCancellations();
  if (typeof window.renderExtendedPages === "function") window.renderExtendedPages();
  if (typeof window.renderAiSnapshot === "function") window.renderAiSnapshot();
}

function renderNotifications() {
  const list = state.data.notifications || [];
  const unread = list.filter((n) => !n.is_read).length;
  const dot = document.getElementById("notif-dot");
  dot.textContent = unread;
  dot.classList.toggle("hidden", unread === 0);

  document.getElementById("notif-list").innerHTML = list.length
    ? list.map((n) => `
        <div class="notif-item ${n.is_read ? "" : "unread"}" data-notif-page="${escapeHtml(n.target_page)}">
          <div class="notif-title">${escapeHtml(n.title)}</div>
          <div class="notif-msg">${escapeHtml(n.message)}</div>
        </div>`).join("")
    : `<div class="empty-state">No notifications.</div>`;
}

function renderOverview() {
  const { summary, orders, quotes, inventory, listings, category_breakdown, actions, reuse, ai_status } = state.data;

  const topActions = (state.data.top_actions || actions.filter((a) => a.status === "open").slice(0, 3));
  const topTask = topActions[0];
  const userName = (state.user && state.user.display_name) ? state.user.display_name.split(" (")[0] : "Team";
  const today = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const totalVal = Math.max(1, Number(summary.total_value || 0));
  const atRiskPct = Math.round((Number(summary.at_risk_value || 0) / totalVal) * 100);
  const { carryPct, scrapPct } = getRates();
  const openQuotesVal = Number(summary.open_quote_value ?? 0);

  const welcomeEl = document.getElementById("welcome-bar");
  if (welcomeEl) {
    const aiLabel = ai_status && ai_status.enabled ? `LLM Online (${ai_status.model})` : "System Operational";
    welcomeEl.innerHTML = `
      <div>
        <h2 class="welcome-title">Welcome back, ${escapeHtml(userName)}!</h2>
        <p class="welcome-sub">Here's what's happening with your inventory today · ${escapeHtml(today)}</p>
      </div>
      <div class="btn-row">
        <span class="sys-status-pill" title="Live SQLite data connected"><span class="status-dot"></span>${escapeHtml(aiLabel)}</span>
        <button class="btn btn-outline btn-sm" data-open-command="1">Quick actions <kbd>Ctrl K</kbd></button>
      </div>`;
  }

  document.getElementById("focus-strip").innerHTML = topTask
    ? `
      <div class="focus-strip-main">
        <div class="priority-icon-wrap" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>
        </div>
        <div>
          <div class="focus-kicker">PRIORITY ALERT</div>
          <div class="focus-title">${escapeHtml(topTask.title)}</div>
          <div class="focus-sub">${escapeHtml(topTask.detail)} · Estimated impact ${formatINR(topTask.rupee_impact)}</div>
        </div>
      </div>
      <div class="focus-actions">
        <span class="prio-badge ${topTask.severity === "critical" ? "prio-critical" : "prio-high"}">${topTask.severity === "critical" ? "Critical" : "High"}</span>
        ${topTask.inventory_item_id
          ? `<button class="btn btn-primary btn-sm" data-fix-item="${topTask.inventory_item_id}" data-fix-key="${escapeHtml(topTask.action_key)}">Fix this →</button>`
          : `<button class="btn btn-primary btn-sm" data-jump="${escapeHtml(topTask.target_page)}">Review →</button>`}
      </div>`
    : `
      <div class="focus-strip-main">
        <div class="focus-icon" aria-hidden="true">✓</div>
        <div>
          <div class="focus-kicker">ALL CLEAR</div>
          <div class="focus-title">No critical alerts open</div>
          <div class="focus-sub">Your inventory is up to date across active projects.</div>
        </div>
      </div>`;

  // Real arrays for sparkbars — zero invented trends
  const invVals = inventory.map((i) => i.original_value);
  const atRiskVals = inventory.filter((i) => i.health_tag !== "Fast").map((i) => i.original_value);
  const listingVals = listings.filter((l) => l.status === "Active").map((l) => l.listing_value);
  const confirmedVals = orders
    .filter((o) => o.status === "Confirmed" || o.status === "Dispatched" || o.status === "Delivered")
    .map((o) => o.total_amount);

  document.getElementById("kpi-grid").innerHTML = `
    <div class="kpi-card kpi-blue clickable" data-jump="inventory" title="Click to inspect all ${summary.total_skus} stock batches (${formatINR(summary.total_value)})">
      <div class="kpi-top">
        <span class="kpi-icon kpi-icon-blue" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"></path><path d="m3.3 7 8.7 5 8.7-5"></path></svg>
        </span>
        <span class="badge badge-slate">${summary.total_skus} SKUs</span>
      </div>
      <div class="kpi-label" style="margin-top:8px">Total Stock Value</div>
      <div class="kpi-value">${formatINRShort(summary.total_value)}</div>
      <div class="kpi-sub">${formatINR(summary.total_value)} · ${summary.obsolescence_risk_count} NRND/EOL</div>
      ${BBCharts.miniSparkBars(invVals, "#3b82f6")}
    </div>

    <div class="kpi-card kpi-amber clickable" data-jump="inventory" title="Slow + Dead stock only. Carrying cost calculated at ${carryPct}%/yr strictly on this amount.">
      <div class="kpi-top">
        <span class="kpi-icon kpi-icon-amber" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line></svg>
        </span>
        <button class="why-btn" data-why-carrying="1">Why this?</button>
      </div>
      <div class="kpi-label" style="margin-top:8px">Slow + Dead Stock <span class="fin-pill fin-projected">At Risk</span></div>
      <div class="kpi-value kpi-amber-text">${formatINRShort(summary.at_risk_value)}</div>
      <div class="kpi-sub">${atRiskPct}% of total · ${formatINR(summary.annual_carrying_cost)}/yr carry</div>
      ${BBCharts.miniSparkBars(atRiskVals.length ? atRiskVals : [0], "#f59e0b")}
    </div>

    <div class="kpi-card kpi-green clickable" data-jump="marketplace" data-sub="orders" title="Includes Confirmed, Dispatched, and Delivered sales only — never unpublished or listed stock.">
      <div class="kpi-top">
        <span class="kpi-icon kpi-icon-green" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>
        </span>
        <span class="fin-pill fin-confirmed">Confirmed</span>
      </div>
      <div class="kpi-label" style="margin-top:8px">Capital Recovered</div>
      <div class="kpi-value kpi-good">${formatINRShort(summary.capital_recovered)}</div>
      <div class="kpi-sub">${formatINR(summary.capital_recovered)} · +${formatINR(summary.extra_over_scrap)} vs scrap</div>
      ${BBCharts.miniSparkBars(confirmedVals.length ? confirmedVals : [0], "#10b981")}
    </div>

    <div class="kpi-card kpi-cyan clickable" data-jump="marketplace" title="Active open listings on Marketplace (${summary.active_listings_count}). Updates on Publish; not yet confirmed revenue.">
      <div class="kpi-top">
        <span class="kpi-icon kpi-icon-cyan" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="9" cy="21" r="1"></circle><circle cx="20" cy="21" r="1"></circle><path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6"></path></svg>
        </span>
        <span class="fin-pill fin-listed">Listed</span>
      </div>
      <div class="kpi-label" style="margin-top:8px">Marketplace Value</div>
      <div class="kpi-value kpi-cyan-text">${formatINRShort(summary.active_listing_value)}</div>
      <div class="kpi-sub">${summary.active_listings_count} listings · ${summary.pending_quotes_count} quotes (${formatINRShort(openQuotesVal)})</div>
      ${BBCharts.miniSparkBars(listingVals.length ? listingVals : [0], "#22d3ee")}
    </div>
  `;

  const stripEl = document.getElementById("overview-health-strip");
  if (stripEl) stripEl.innerHTML = BBCharts.healthStrip(summary);

  document.getElementById("overview-health-chart").innerHTML = `
    ${BBCharts.donutHealth(summary)}
    <div class="legend-stack">
      ${[["Fast (0–90d)", "Fast", "#10b981"], ["Slow (91–180d)", "Slow", "#f59e0b"], ["Dead (181+d)", "Dead", "#ef4444"]].map(([lbl, key, col]) => {
        const pct = Math.round(((summary.health_values[key] || 0) / totalVal) * 100);
        return `
          <div class="legend-item">
            <div class="legend-title"><span class="legend-dot" style="background:${col}"></span>${lbl} · ${pct}%</div>
            <div class="legend-val">${formatINR(summary.health_values[key])} <span class="cell-sub">(${summary.health_counts[key]} SKUs)</span></div>
          </div>`;
      }).join("")}
    </div>`;

  const sdEl = document.getElementById("overview-slow-dead-chart");
  if (sdEl) sdEl.innerHTML = BBCharts.slowVsDeadChart(inventory);

  document.getElementById("overview-category-chart").innerHTML = BBCharts.verticalCategoryBars(category_breakdown);

  const recEl = document.getElementById("overview-recovery-chart");
  if (recEl) recEl.innerHTML = BBCharts.recoveryPipelineChart(state.data);

  document.getElementById("overview-actions-list").innerHTML = topActions.length
    ? topActions.map((a, idx) => {
        const tier = idx === 0 || a.severity === "critical" ? "critical" : idx === 1 ? "high" : "medium";
        const tierLabel = tier === "critical" ? "Critical" : tier === "high" ? "High" : "Medium";
        const impactTag = a.action_type === "review_quote"
          ? "Quoted value"
          : a.action_type === "review_supplier"
            ? "Value at risk"
            : a.action_type === "plan_purchase"
              ? "Reorder exposure"
              : "Projected recovery";
        const iconSvg = a.action_type === "review_supplier"
          ? `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M16 16h3l2 3H3l2-3h3"></path><rect x="2" y="5" width="14" height="10" rx="2"></rect><circle cx="7" cy="17.5" r="2"></circle></svg>`
          : a.action_type === "review_quote"
            ? `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>`
            : `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"></path><path d="M12 22V12"></path></svg>`;
        return `
          <div class="rec-action-card rec-${tier}">
            <div class="rec-left">
              <div class="rec-icon-box rec-icon-${tier}">${iconSvg}</div>
              <div>
                <div class="rec-title-row">
                  <span class="rec-num">${idx + 1}</span>
                  <strong>${escapeHtml(a.title)}</strong>
                </div>
                <div class="rec-desc">${escapeHtml(a.detail)}</div>
                <button class="why-btn" data-why-action="${escapeHtml(a.action_key)}">Why this?</button>
              </div>
            </div>
            <div class="rec-right">
              <div class="rec-impact-block">
                <span class="prio-badge prio-${tier}">${tierLabel}</span>
                <div class="rec-impact-val">${formatINR(a.rupee_impact)}</div>
                <div class="rec-impact-sub">${impactTag}</div>
              </div>
              ${a.inventory_item_id
                ? `<button class="btn btn-primary btn-sm" data-fix-item="${a.inventory_item_id}" data-fix-key="${escapeHtml(a.action_key)}">Fix this →</button>`
                : `<button class="btn btn-primary btn-sm" data-jump="${escapeHtml(a.target_page)}" ${a.target_page === "marketplace" ? 'data-sub="quotes"' : ""}>Review →</button>`}
            </div>
          </div>`;
      }).join("")
    : `<div class="empty-state">All top actions are completed!</div>`;

  const projList = state.data.projects || [];
  const spotProj = projList.find((p) => (p.events || []).length > 0) || projList[0] || null;
  const spotTitle = document.getElementById("spotlight-title");
  const spotBadge = document.getElementById("spotlight-badge");
  const spotDesc = document.getElementById("spotlight-desc");
  if (spotProj && spotTitle && spotBadge && spotDesc) {
    const hasEvent = (spotProj.events || []).length > 0;
    const evInfo = hasEvent ? spotProj.events[0] : null;
    spotTitle.textContent = spotProj.project_name;
    spotBadge.textContent = evInfo ? (evInfo.is_demo ? "Demo data" : evInfo.event_type) : (spotProj.parts.some((p) => p.is_demo) ? "Demo data" : "Live data");
    spotDesc.textContent = evInfo
      ? `${evInfo.event_type}: ${evInfo.reason}. Recover more by listing unused stock to nearby Mysuru makers instead of taking a ~${scrapPct}% scrap payout.`
      : `${spotProj.parts_count} tracked component batch(es) worth ${formatINR(spotProj.total_value)}. List surplus directly to Mysuru peers instead of a ~${scrapPct}% scrap payout.`;
  }
  document.getElementById("spotlight-stats").innerHTML = `
    <div class="mini-stat"><div class="k">Project Stock</div><div class="v">${formatINR(spotProj ? spotProj.total_value : 0)}</div></div>
    <div class="mini-stat"><div class="k">Projected vs Scrap</div><div class="v">${formatINR(spotProj ? spotProj.extra_preserved : 0)}</div></div>
    <div class="mini-stat"><div class="k">E-Waste Avoided</div><div class="v">${reuse.summary.ewaste_avoided_kg} kg</div></div>
  `;

  document.getElementById("orders-count-label").textContent = `${orders.length} order${orders.length === 1 ? "" : "s"}`;
  document.getElementById("overview-orders-wrap").innerHTML = orders.length
    ? `<table><thead><tr><th>Order</th><th>Part</th><th>Buyer → Seller</th><th class="num">Qty</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>
        ${orders.slice(0, 6).map((o) => `
          <tr>
            <td>#${o.id}${demoTag(o.is_demo)}</td>
            <td><div class="cell-title">${escapeHtml(o.part_code)}</div><div class="cell-sub">${escapeHtml(o.part_name)}</div></td>
            <td>${escapeHtml(o.buyer_company)} <span class="cell-sub">← ${escapeHtml(o.seller_company)}</span></td>
            <td class="num">${o.qty.toLocaleString("en-IN")}</td>
            <td class="num"><strong>${formatINR(o.total_amount)}</strong></td>
            <td>${statusBadge(o.status)}</td>
          </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No orders yet.</div>`;
}

function renderActionCenter() {
  const sf = document.getElementById("action-status-filter").value;
  const cf = document.getElementById("action-cat-filter").value;
  const all = state.data.actions;
  const open = all.filter((a) => a.status === "open");
  const totalImpact = open.reduce((s, a) => s + a.rupee_impact, 0);

  document.getElementById("actions-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Open Urgent Tasks</div><div class="kpi-value">${open.length}</div><div class="kpi-sub">Sorted by rupee impact</div></div>
    <div class="kpi-card"><div class="kpi-label">Total Impact at Stake</div><div class="kpi-value kpi-accent">${formatINR(totalImpact)}</div><div class="kpi-sub">Combined recovery &amp; shortage exposure</div></div>
    <div class="kpi-card"><div class="kpi-label">Critical Tasks</div><div class="kpi-value kpi-danger">${open.filter((a) => a.severity === "critical").length}</div><div class="kpi-sub">EOL, dead stock, or stock-out</div></div>
    <div class="kpi-card"><div class="kpi-label">Resolved / Dismissed</div><div class="kpi-value">${all.length - open.length}</div><div class="kpi-sub">Saved in SQLite</div></div>
  `;

  const rows = all.filter((a) => {
    if (sf === "open" && a.status !== "open") return false;
    if (sf === "resolved" && a.status === "open") return false;
    if (cf !== "ALL" && a.category !== cf) return false;
    return true;
  });
  document.getElementById("action-result-count").textContent = `${rows.length} task${rows.length === 1 ? "" : "s"}`;

  document.getElementById("action-center-list").innerHTML = rows.length
    ? rows.map((a) => `
        <div class="list-row">
          <div class="list-row-top">
            <div>
              ${statusBadge(a.severity === "critical" ? "Overdue" : "Countered")}
              <strong>${escapeHtml(a.title)}</strong>
              <span class="badge badge-slate">${escapeHtml(a.category)}</span>
            </div>
            <span class="action-impact">${formatINR(a.rupee_impact)}</span>
          </div>
          <div class="action-row">
            <span class="cell-sub">${escapeHtml(a.detail)}</span>
            <div class="btn-row">
              <button class="why-btn" data-why-action="${escapeHtml(a.action_key)}">Why this?</button>
              ${a.inventory_item_id
                ? `<button class="btn btn-primary btn-sm" data-fix-item="${a.inventory_item_id}" data-fix-key="${escapeHtml(a.action_key)}">Fix this</button>`
                : `<button class="btn btn-primary btn-sm" data-jump="${escapeHtml(a.target_page)}">${escapeHtml(a.cta_label)}</button>`}
              ${a.status === "open"
                ? `<button class="btn btn-outline btn-sm" data-action-set="${escapeHtml(a.action_key)}" data-status="resolved">Mark Done</button>
                   <button class="btn btn-outline btn-sm" data-action-set="${escapeHtml(a.action_key)}" data-status="dismissed">Dismiss</button>`
                : `<button class="btn btn-outline btn-sm" data-action-set="${escapeHtml(a.action_key)}" data-status="open">Reopen</button>`}
            </div>
          </div>
        </div>`).join("")
    : `<div class="empty-state">No tasks match the current filter.</div>`;
}

function renderInventory() {
  const { summary, inventory } = state.data;
  const { carryPct } = getRates();
  document.getElementById("inv-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Original Value</div><div class="kpi-value">${formatINR(summary.total_value)}</div><div class="kpi-sub">${summary.total_skus} batches</div></div>
    <div class="kpi-card"><div class="kpi-label">Slow + Dead Carrying Cost</div><div class="kpi-value kpi-danger">${formatINR(summary.annual_carrying_cost)}/yr</div><div class="kpi-sub">${carryPct}% on Slow + Dead stock only</div></div>
    <div class="kpi-card"><div class="kpi-label">Current Depreciated Value</div><div class="kpi-value">${formatINR(inventory.reduce((s, i) => s + i.current_value, 0))}</div><div class="kpi-sub">After ageing &amp; lifecycle decay</div></div>
    <div class="kpi-card"><div class="kpi-label">Dead Stock Batches</div><div class="kpi-value kpi-danger">${summary.health_counts.Dead}</div><div class="kpi-sub">Sell before further loss</div></div>
  `;

  const q = document.getElementById("inv-search").value.trim().toLowerCase();
  const hf = document.getElementById("inv-health-filter").value;
  const af = document.getElementById("inv-area-filter").value;

  document.querySelectorAll("[data-inv-pill]").forEach((p) => p.classList.toggle("active", p.dataset.invPill === hf));
  document.getElementById("inv-result-count").textContent = `Showing ${inventory.length} batches`;
  document.getElementById("btn-inv-clear").classList.toggle("hidden", !(q || hf !== "ALL" || af !== "ALL"));

  const filtered = inventory.filter((i) => {
    if (hf !== "ALL" && i.health_tag !== hf) return false;
    if (af !== "ALL" && i.industrial_area !== af) return false;
    if (q && !`${i.part_code} ${i.part_name} ${i.company} ${i.project_name}`.toLowerCase().includes(q)) return false;
    return true;
  });
  const rows = sortRows(filtered, "inventory");
  if (filtered.length !== inventory.length) {
    document.getElementById("inv-result-count").textContent = `Showing ${filtered.length} of ${inventory.length} batches`;
  }

  document.getElementById("inventory-table-wrap").innerHTML = rows.length
    ? `<table><thead><tr>
        ${sortTh("inventory", "part_code", "Part / Project")}
        ${sortTh("inventory", "industrial_area", "Cluster & Owner")}
        ${sortTh("inventory", "health_tag", "Health")}
        ${sortTh("inventory", "days_idle", "Idle", true)}
        ${sortTh("inventory", "quantity", "Qty", true)}
        ${sortTh("inventory", "current_value", "Current Value", true)}
        ${sortTh("inventory", "annual_carrying_cost", "Carry/Yr", true)}
        ${sortTh("inventory", "sell_by_date", "Sell By / Disc.")}
        <th>Actions</th>
      </tr></thead><tbody>
      ${rows.map((i) => `
        <tr>
          <td>
            <div class="cell-title">${escapeHtml(i.part_code)}${demoTag(i.is_demo)}</div>
            <div class="cell-sub">${escapeHtml(i.part_name)} · ${escapeHtml(i.project_name)}</div>
          </td>
          <td><div>${escapeHtml(i.industrial_area)}</div><div class="cell-sub">${escapeHtml(i.company)}</div></td>
          <td>${healthBadge(i.health_tag)} ${lifecycleBadge(i.lifecycle_status)}</td>
          <td class="num">${i.days_idle}d</td>
          <td class="num">${i.quantity.toLocaleString("en-IN")}<div class="cell-sub">${i.active_listed_qty} listed</div></td>
          <td class="num"><strong>${formatINR(i.current_value)}</strong><div class="cell-sub">-${i.depreciation_pct}%</div></td>
          <td class="num">${formatINR(i.annual_carrying_cost)}</td>
          <td><div>${escapeHtml(i.sell_by_date)}</div><div class="cell-sub">-${i.suggested_discount_pct}% (${formatINR(i.suggested_unit_price)}/u)</div></td>
          <td>
            <div class="btn-row">
              <button class="btn btn-outline btn-sm" data-inv-detail="${i.id}">Details</button>
              ${i.remaining_unlisted_qty > 0 ? `<button class="btn btn-primary btn-sm" data-fix-item="${i.id}">Fix this</button>` : `<span class="badge badge-slate">All Listed</span>`}
              <button class="btn btn-outline btn-sm" data-inv-edit="${i.id}">Edit</button>
              <button class="btn btn-danger btn-sm" data-inv-del="${i.id}">Del</button>
            </div>
          </td>
        </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No inventory batches match your filters.</div>`;
}

function renderMarketplace() {
  const { summary, listings, quotes, orders } = state.data;
  document.getElementById("mkt-kpi-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Active Listings</div><div class="kpi-value">${summary.active_listings_count}</div><div class="kpi-sub">${formatINR(summary.active_listing_value)} available</div></div>
    <div class="kpi-card"><div class="kpi-label">Open Quotes</div><div class="kpi-value kpi-accent">${summary.pending_quotes_count}</div><div class="kpi-sub">Requests &amp; counter-offers</div></div>
    <div class="kpi-card"><div class="kpi-label">Recovered Capital</div><div class="kpi-value kpi-good">${formatINR(summary.capital_recovered)}</div><div class="kpi-sub">Excludes cancelled orders</div></div>
    <div class="kpi-card"><div class="kpi-label">Buyer Savings</div><div class="kpi-value">${formatINR(summary.buyer_savings)}</div><div class="kpi-sub">vs. original distributor retail</div></div>
  `;

  document.getElementById("marketplace-compare-chart").innerHTML = BBCharts.priceCompareChart(listings);

  const q = document.getElementById("mkt-search").value.trim().toLowerCase();
  const af = document.getElementById("mkt-area-filter").value;
  const sf = document.getElementById("mkt-status-filter").value;

  const rows = listings.filter((l) => {
    if (sf === "Active" && (l.status !== "Active" || l.qty_available <= 0)) return false;
    if (af !== "ALL" && l.industrial_area !== af) return false;
    if (q && !`${l.part_code} ${l.part_name} ${l.seller_company} ${l.category}`.toLowerCase().includes(q)) return false;
    return true;
  });

  document.getElementById("marketplace-grid").innerHTML = rows.length
    ? rows.map((l) => {
        const disabled = l.status !== "Active" || l.qty_available <= 0;
        return `
          <article class="market-card">
            <div class="market-top">
              <div>
                <div class="market-title">${escapeHtml(l.part_code)}${demoTag(l.is_demo)}</div>
                <div class="market-meta">${escapeHtml(l.part_name)}</div>
              </div>
              <div>${statusBadge(l.status)} ${!disabled ? `<span class="badge badge-green">-${l.discount_pct}%</span>` : ""}</div>
            </div>
            <div class="market-meta">${escapeHtml(l.seller_company)} · <strong>${escapeHtml(l.industrial_area)}</strong> · ${escapeHtml(l.category)}</div>
            <div class="price-row">
              <span class="price-main">${formatINR(l.ask_unit_price)}/u</span>
              <span class="price-orig">${formatINR(l.original_unit_price)}</span>
            </div>
            <div class="compare-box">
              ${escapeHtml(l.condition_note)}<br />
              Beats ~${getRates().scrapPct}% scrap (${formatINR(l.scrap_floor_unit)}/u) by <strong>${formatINR(l.gain_over_scrap)}</strong>
            </div>
            <div class="market-footer">
              <span class="muted"><strong>${l.qty_available.toLocaleString("en-IN")}</strong> units left</span>
              <div class="btn-row">
                <button class="btn btn-outline btn-sm" data-edit-listing="${l.id}" ${l.is_own_listing || state.user?.role === "demo" ? "" : "disabled"}>Edit</button>
                <button class="btn btn-outline btn-sm" data-quote-id="${l.id}" ${disabled || l.is_own_listing ? "disabled" : ""}>Quote</button>
                <button class="btn btn-primary btn-sm" data-buy-id="${l.id}" ${disabled || l.is_own_listing ? "disabled" : ""}>${l.is_own_listing ? "Your Listing" : "Buy"}</button>
              </div>
            </div>
          </article>`;
      }).join("")
    : `<div class="card empty-state">No surplus listings match your filters.</div>`;

  document.getElementById("quotes-table-wrap").innerHTML = quotes.length
    ? `<table><thead><tr><th>ID</th><th>Part</th><th>Buyer</th><th class="num">Qty</th><th class="num">Offer</th><th class="num">Counter</th><th>Status</th><th>Actions</th></tr></thead><tbody>
        ${quotes.map((qt) => `
          <tr>
            <td>#${qt.id}${demoTag(qt.is_demo)}</td>
            <td><div class="cell-title">${escapeHtml(qt.part_code)}</div><div class="cell-sub">${escapeHtml(qt.message || "")}</div></td>
            <td>${escapeHtml(qt.buyer_company)}</td>
            <td class="num">${qt.qty.toLocaleString("en-IN")}</td>
            <td class="num">${formatINR(qt.offered_unit_price)}</td>
            <td class="num">${qt.counter_unit_price ? `<strong>${formatINR(qt.counter_unit_price)}</strong>` : "—"}</td>
            <td>${statusBadge(qt.status)}</td>
            <td>
              ${qt.status === "Requested" || qt.status === "Countered"
                ? `<div class="btn-row">
                     <button class="btn btn-primary btn-sm" data-quote-accept="${qt.id}">Accept</button>
                     <button class="btn btn-outline btn-sm" data-quote-counter="${qt.id}">Counter</button>
                     <button class="btn btn-danger btn-sm" data-quote-reject="${qt.id}">Reject</button>
                   </div>`
                : `<span class="cell-sub">Closed</span>`}
            </td>
          </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No quotes yet — click Quote on any active listing.</div>`;

  const sortedOrders = sortRows(orders, "orders");
  document.getElementById("orders-table-wrap").innerHTML = sortedOrders.length
    ? `<table><thead><tr>
        ${sortTh("orders", "id", "Order")}
        ${sortTh("orders", "part_code", "Part")}
        <th>Buyer → Seller</th>
        <th>Type</th>
        ${sortTh("orders", "qty", "Qty", true)}
        ${sortTh("orders", "total_amount", "Total", true)}
        <th>Tracking Status</th>
      </tr></thead><tbody>
      ${sortedOrders.map((o) => `
        <tr>
          <td>#${o.id}${demoTag(o.is_demo)}</td>
          <td><div class="cell-title">${escapeHtml(o.part_code)}</div><div class="cell-sub">${escapeHtml(o.notes || "")}</div></td>
          <td>${escapeHtml(o.buyer_company)} <span class="cell-sub">← ${escapeHtml(o.seller_company)}</span></td>
          <td><span class="badge badge-slate">${escapeHtml(o.order_type || "Direct Buy")}</span></td>
          <td class="num">${o.qty.toLocaleString("en-IN")}</td>
          <td class="num"><strong>${formatINR(o.total_amount)}</strong></td>
          <td>
            <select data-order-status="${o.id}">
              ${["Requested", "Confirmed", "Dispatched", "Delivered", "Cancelled"].map((st) => `<option value="${st}" ${o.status === st ? "selected" : ""}>${st}</option>`).join("")}
            </select>
          </td>
        </tr>`).join("")}
      </tbody></table>`
    : `<div class="empty-state">No orders placed yet.</div>`;
}

function renderCancellations() {
  const select = document.getElementById("project-select");
  const projects = state.data.projects;
  const prev = select.value;
  select.innerHTML = projects.map((p) => `<option value="${escapeHtml(p.project_name)}">${escapeHtml(p.project_name)} (${p.parts_count} SKUs)</option>`).join("");
  if (prev && projects.some((p) => p.project_name === prev)) select.value = prev;
  else {
    const flagged = projects.find((p) => (p.events || []).length > 0);
    if (flagged) select.value = flagged.project_name;
    else if (projects[0]) select.value = projects[0].project_name;
  }

  const changeProjSel = document.getElementById("change-project-select");
  changeProjSel.innerHTML = select.innerHTML;
  changeProjSel.value = select.value;

  const project = projects.find((p) => p.project_name === select.value) || projects[0];
  if (!project) return;

  const btnAll = document.getElementById("btn-list-project");
  btnAll.disabled = project.unlisted_count === 0;
  btnAll.textContent = project.unlisted_count === 0 ? "All Surplus Listed" : `List ${project.unlisted_count} Unlisted Part${project.unlisted_count === 1 ? "" : "s"}`;

  document.getElementById("project-summary-grid").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Affected Locked Value</div><div class="kpi-value">${formatINR(project.total_value)}</div><div class="kpi-sub">${project.parts_count} BOM batch(es)</div></div>
    <div class="kpi-card"><div class="kpi-label">Scrap Floor (~${getRates().scrapPct}%)</div><div class="kpi-value kpi-danger">${formatINR(project.scrap_total)}</div><div class="kpi-sub">Traditional liquidation baseline</div></div>
    <div class="kpi-card"><div class="kpi-label">Est. Peer Recovery</div><div class="kpi-value kpi-accent">${formatINR(project.peer_recovery_total)}</div><div class="kpi-sub">Using suggested discounts</div></div>
    <div class="kpi-card"><div class="kpi-label">Extra Value Preserved</div><div class="kpi-value kpi-good">${formatINR(project.extra_preserved)}</div><div class="kpi-sub">${project.unlisted_count} batch(es) still have unlisted stock</div></div>
  `;

  document.getElementById("project-events-list").innerHTML = (project.events || []).map((ev) => `
    <div class="list-row">
      <div class="list-row-top">
        <div>${statusBadge(ev.status === "Open" ? "Countered" : "Delivered")} <strong>${escapeHtml(ev.event_type)}</strong>${demoTag(ev.is_demo)} — ${escapeHtml(ev.reason)}</div>
        ${ev.status === "Open" ? `<button class="btn btn-outline btn-sm" data-resolve-change="${ev.id}">Mark Resolved</button>` : ""}
      </div>
      <div class="cell-sub">${ev.replacement_part_code ? `Replacement: ${escapeHtml(ev.replacement_part_code)} · ` : ""}${escapeHtml(ev.notes || "")}</div>
    </div>`).join("");

  document.getElementById("project-parts-wrap").innerHTML = `
    <table><thead><tr>
      <th>Part</th><th>Health</th><th>Suggested Action &amp; Uses</th><th>Potential Mysore Buyers</th><th class="num">Unlisted Qty</th><th class="num">Est. Recovery</th><th></th>
    </tr></thead><tbody>
      ${project.parts.map((p) => `
        <tr>
          <td><div class="cell-title">${escapeHtml(p.part_code)}</div><div class="cell-sub">${escapeHtml(p.part_name)}</div></td>
          <td>${healthBadge(p.health_tag)} ${lifecycleBadge(p.lifecycle_status)}</td>
          <td><div><strong>${escapeHtml(p.suggested_action)}</strong></div><div class="cell-sub">${escapeHtml((p.alt_applications || []).join("; "))}</div></td>
          <td class="cell-sub">${escapeHtml((p.potential_buyers || []).join(", ") || "Open Mysore marketplace")}</td>
          <td class="num">${p.remaining_unlisted_qty.toLocaleString("en-IN")} / ${p.quantity.toLocaleString("en-IN")}</td>
          <td class="num"><strong>${formatINR(p.peer_recovery_value)}</strong><div class="cell-sub">vs ${formatINR(p.scrap_floor_value)} scrap</div></td>
          <td><button class="why-btn" data-why-project-part="${p.id}">Why this?</button></td>
        </tr>`).join("")}
    </tbody></table>`;
}

// --- Modals helpers ---

function openInventoryModal(item = null) {
  const form = document.getElementById("add-form");
  form.reset();
  form.edit_id.value = item ? item.id : "";
  document.getElementById("add-modal-title").textContent = item ? `Edit ${item.part_code}` : "Add Stock Batch";
  document.getElementById("add-submit-btn").textContent = item ? "Save Changes" : "Save Batch";
  form.part_code.disabled = Boolean(item);
  if (item) {
    ["part_code", "part_name", "category", "industrial_area", "company", "project_name", "supplier_name", "lifecycle_status", "quantity", "unit_price", "days_idle", "lead_time_days", "purchase_date", "last_used_date", "stop_production_date", "shelf_life_date", "eol_date"].forEach((k) => {
      if (form[k] !== undefined && item[k] !== null && item[k] !== undefined) form[k].value = item[k];
    });
  } else {
    const firstProj = (state.data && state.data.projects && state.data.projects[0]) ? state.data.projects[0].project_name : "General Stock";
    const firstSup = (state.data && state.data.suppliers && state.data.suppliers[0]) ? state.data.suppliers[0].name : "";
    if (state.user && state.user.role === "company") {
      form.company.value = state.user.company_name;
      form.company.readOnly = true;
      if (["Hebbal", "Hootagalli", "Belagola"].includes(state.user.industrial_area)) form.industrial_area.value = state.user.industrial_area;
    } else {
      form.company.readOnly = false;
      const firstComp = (state.data && state.data.companies || []).find((c) => c.company_type === "manufacturer");
      form.company.value = firstComp ? firstComp.name : "";
    }
    form.project_name.value = firstProj;
    form.supplier_name.value = firstSup;
  }
  openModal("add-modal");
}

function openListingModal(listing = null) {
  const form = document.getElementById("listing-form");
  form.reset();
  form.edit_id.value = listing ? listing.id : "";
  document.getElementById("listing-modal-title").textContent = listing ? `Edit Listing #${listing.id}` : "Create Marketplace Listing";
  ["part_code", "part_name", "category", "seller_company", "industrial_area", "original_unit_price"].forEach((k) => {
    form[k].disabled = Boolean(listing);
  });
  if (listing) {
    ["part_code", "part_name", "category", "industrial_area", "seller_company", "qty_available", "original_unit_price", "ask_unit_price", "status", "condition_note"].forEach((k) => {
      if (form[k] !== undefined && listing[k] !== null) form[k].value = listing[k];
    });
  } else if (state.user && state.user.role === "company") {
    form.seller_company.value = state.user.company_name;
    form.seller_company.readOnly = true;
    if (["Hebbal", "Hootagalli", "Belagola"].includes(state.user.industrial_area)) form.industrial_area.value = state.user.industrial_area;
  } else {
    form.seller_company.readOnly = false;
    const firstComp = (state.data && state.data.companies || []).find((c) => c.company_type === "manufacturer");
    form.seller_company.value = firstComp ? firstComp.name : "";
  }
  openModal("listing-modal");
}

function openBuyOrQuoteModal(listingId, mode) {
  const listing = state.data.listings.find((l) => l.id === Number(listingId));
  if (!listing) return;
  state.activeBuyListing = listing;
  const form = document.getElementById("buy-form");
  form.reset();
  form.listing_id.value = listing.id;
  form.mode.value = mode;
  if (state.user && state.user.role === "company") {
    form.buyer_company.value = state.user.company_name;
    form.buyer_company.readOnly = true;
  } else {
    form.buyer_company.readOnly = false;
  }
  form.qty.max = listing.qty_available;
  form.qty.value = Math.min(100, listing.qty_available);
  document.getElementById("buy-modal-title").textContent = mode === "quote" ? "Request Custom Quote" : "Direct Buy Surplus";
  document.getElementById("buy-submit-btn").textContent = mode === "quote" ? "Send Quote Request" : "Confirm Purchase";
  document.getElementById("quote-price-wrap").classList.toggle("hidden", mode !== "quote");
  form.offered_unit_price.required = mode === "quote";
  form.offered_unit_price.value = Math.round(listing.ask_unit_price * 0.92);
  document.getElementById("buy-listing-summary").innerHTML = `
    <strong>${escapeHtml(listing.part_code)}</strong> — ${escapeHtml(listing.part_name)}<br />
    Seller: ${escapeHtml(listing.seller_company)} (${escapeHtml(listing.industrial_area)}) · Ask: <strong>${formatINR(listing.ask_unit_price)}/u</strong> · ${listing.qty_available} u left
  `;
  updateBuyPreview();
  openModal("buy-modal");
}

function updateBuyPreview() {
  const l = state.activeBuyListing;
  if (!l) return;
  const form = document.getElementById("buy-form");
  const qty = Math.max(0, Number(form.qty.value || 0));
  const unit = form.mode.value === "quote" ? Number(form.offered_unit_price.value || l.ask_unit_price) : l.ask_unit_price;
  const total = qty * unit;
  const saved = Math.max(0, qty * (l.original_unit_price - unit));
  document.getElementById("buy-total-preview").textContent = `Total: ${formatINR(total)} (Buyer saves ${formatINR(saved)} vs retail)`;
}

function openInventoryDetailDrawer(itemId) {
  const item = state.data.inventory.find((i) => i.id === Number(itemId));
  if (!item) return;
  openDrawer("INVENTORY BATCH", `${item.part_code}`, `
    <div>${healthBadge(item.health_tag)} ${lifecycleBadge(item.lifecycle_status)} ${demoTag(item.is_demo)}</div>
    <div class="cell-sub">${escapeHtml(item.part_name)} · ${escapeHtml(item.company)} (${escapeHtml(item.industrial_area)})</div>
    <div class="kv-grid">
      <div class="kv"><div class="k">On Hand / Unlisted</div><div class="v">${item.quantity} / ${item.remaining_unlisted_qty}</div></div>
      <div class="kv"><div class="k">Days Idle</div><div class="v">${item.days_idle} days</div></div>
      <div class="kv"><div class="k">Original Value</div><div class="v">${formatINR(item.original_value)}</div></div>
      <div class="kv"><div class="k">Current Value</div><div class="v">${formatINR(item.current_value)} (-${item.depreciation_pct}%)</div></div>
      <div class="kv"><div class="k">Carrying Cost / Yr</div><div class="v">${formatINR(item.annual_carrying_cost)}</div></div>
      <div class="kv"><div class="k">Sell By / Discount</div><div class="v">${escapeHtml(item.sell_by_date)} (-${item.suggested_discount_pct}%)</div></div>
    </div>
    <div>
      <div class="cell-title" style="margin-bottom:6px">Value Depreciation Curve (0–180 days)</div>
      ${BBCharts.depreciationLine(item.depreciation_curve)}
    </div>
    <div class="why-box"><strong>Why this?</strong><br />${escapeHtml(item.why)}</div>
  `);
}

// --- Theme initialization (defaults to Navy Dark Blue) ---
(function initTheme() {
  const saved = localStorage.getItem("bb_theme_v2") || "dark";
  document.documentElement.setAttribute("data-theme", saved);
  document.getElementById("theme-icon").textContent = saved === "dark" ? "☀" : "☾";
})();

// --- Global event bindings ---
document.getElementById("btn-theme").addEventListener("click", () => {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("bb_theme_v2", next);
  document.getElementById("theme-icon").textContent = next === "dark" ? "☀" : "☾";
});

// Quick health filter pills, clear filters & command entry points
document.getElementById("inv-health-pills").addEventListener("click", (e) => {
  const pill = e.target.closest("[data-inv-pill]");
  if (!pill) return;
  document.getElementById("inv-health-filter").value = pill.dataset.invPill;
  renderInventory();
});
document.getElementById("btn-inv-clear").addEventListener("click", () => {
  document.getElementById("inv-search").value = "";
  document.getElementById("inv-health-filter").value = "ALL";
  document.getElementById("inv-area-filter").value = "ALL";
  renderInventory();
});
document.getElementById("btn-command").addEventListener("click", () => window.openCommandPalette?.());
document.getElementById("btn-help").addEventListener("click", () => openModal("help-modal"));
document.body.addEventListener("click", (e) => {
  if (e.target.closest("[data-open-command]")) window.openCommandPalette?.();
});

// Global keyboard shortcuts
let gPending = false;
let gTimer = null;
const G_JUMPS = { o: "overview", a: "actions", i: "inventory", m: "marketplace", c: "cancellations", u: "reuse", r: "radar", s: "suppliers", f: "forecasting", p: "procurement" };
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    window.openCommandPalette?.();
    return;
  }
  if (e.key === "Escape") {
    if (!document.getElementById("command-modal").classList.contains("hidden")) {
      window.closeCommandPalette?.();
      return;
    }
    const open = document.querySelectorAll(".modal:not(.hidden)");
    if (open.length) { closeModal(open[open.length - 1].id); return; }
    window.closeCopilot?.();
    closeDrawer();
    document.getElementById("notif-popover").classList.add("hidden");
    document.getElementById("global-search-results").classList.add("hidden");
    return;
  }
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable;
  if (typing || e.ctrlKey || e.metaKey || e.altKey || document.querySelector(".modal:not(.hidden)")) return;
  if (e.key === "/") { e.preventDefault(); document.getElementById("global-search").focus(); return; }
  if (e.key === "?") { e.preventDefault(); openModal("help-modal"); return; }
  if (e.key.toLowerCase() === "g") {
    gPending = true;
    clearTimeout(gTimer);
    gTimer = setTimeout(() => { gPending = false; }, 1200);
    return;
  }
  if (gPending) {
    const tab = G_JUMPS[e.key.toLowerCase()];
    gPending = false;
    if (tab) { e.preventDefault(); switchTab(tab); }
  }
});

if (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) {
  document.getElementById("command-kbd").textContent = "⌘ K";
  document.getElementById("help-kbd").textContent = "⌘";
}

document.getElementById("btn-menu").addEventListener("click", () => {
  document.getElementById("sidebar").classList.add("open");
  document.getElementById("sidebar-backdrop").classList.remove("hidden");
});
["btn-close-sidebar", "sidebar-backdrop"].forEach((id) =>
  document.getElementById(id).addEventListener("click", () => {
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.add("hidden");
  })
);

document.getElementById("btn-close-drawer").addEventListener("click", closeDrawer);
document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);
document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => closeModal(b.dataset.close)));
document.getElementById("btn-confirm-ok").addEventListener("click", async () => {
  closeModal("confirm-modal");
  if (state.confirmCallback) {
    const fn = state.confirmCallback;
    state.confirmCallback = null;
    await fn();
  }
});

// Notifications popover
document.getElementById("btn-notifications").addEventListener("click", (e) => {
  e.stopPropagation();
  document.getElementById("notif-popover").classList.toggle("hidden");
});
document.getElementById("btn-read-all").addEventListener("click", async () => {
  await fetchJson("/api/notifications/read-all", { method: "POST" });
  await loadData();
});
document.getElementById("notif-list").addEventListener("click", (e) => {
  const item = e.target.closest("[data-notif-page]");
  if (!item) return;
  document.getElementById("notif-popover").classList.add("hidden");
  switchTab(item.dataset.notifPage);
});

// Global search
let searchTimer = null;
document.getElementById("global-search").addEventListener("input", (e) => {
  const q = e.target.value.trim();
  const box = document.getElementById("global-search-results");
  clearTimeout(searchTimer);
  if (!q) { box.classList.add("hidden"); return; }
  searchTimer = setTimeout(async () => {
    try {
      const res = await fetchJson(`/api/search?q=${encodeURIComponent(q)}`);
      box.innerHTML = res.results.length
        ? res.results.map((r) => `
            <button class="search-hit" data-hit-page="${escapeHtml(r.page)}" data-hit-type="${escapeHtml(r.type)}" data-hit-id="${escapeHtml(r.id)}">
              <div class="search-hit-top"><span>${escapeHtml(r.title)}</span><span class="badge badge-slate">${escapeHtml(r.type)}</span></div>
              <div class="search-hit-sub">${escapeHtml(r.subtitle)}</div>
            </button>`).join("")
        : `<div class="empty-state">No matches for "${escapeHtml(q)}".</div>`;
      box.classList.remove("hidden");
    } catch (_) {}
  }, 180);
});

document.getElementById("global-search-results").addEventListener("click", (e) => {
  const hit = e.target.closest("[data-hit-page]");
  if (!hit) return;
  document.getElementById("global-search-results").classList.add("hidden");
  switchTab(hit.dataset.hitPage);
  if (hit.dataset.hitType === "Inventory") openInventoryDetailDrawer(hit.dataset.hitId);
});

document.addEventListener("click", (e) => {
  if (!e.target.closest(".notif-wrap")) document.getElementById("notif-popover").classList.add("hidden");
  if (!e.target.closest(".global-search-wrap")) document.getElementById("global-search-results").classList.add("hidden");
});

// Delegated clicks for nav, jumps, sorting, "Why this?", and core actions
document.body.addEventListener("click", async (e) => {
  const whyKey = e.target.closest("[data-why-key]");
  if (whyKey) {
    const info = WHY_EXPLANATIONS[whyKey.dataset.whyKey];
    if (info) openWhyDrawer(info.kicker, info.title, info.body);
    return;
  }

  if (e.target.closest("[data-why-carrying]")) {
    openWhyDrawer("FIXED FORMULA", "Carrying Cost (Slow + Dead Only)", state.data.summary.why_carrying_cost);
    return;
  }

  const fixBtn = e.target.closest("[data-fix-item]");
  if (fixBtn) {
    window.openCopilot?.(fixBtn.dataset.fixItem, fixBtn.dataset.fixKey || null);
    return;
  }

  const nav = e.target.closest(".nav-item");
  if (nav) { switchTab(nav.dataset.tab); return; }

  const jump = e.target.closest("[data-jump]");
  if (jump) { switchTab(jump.dataset.jump, true, jump.dataset.sub || null); return; }

  const subtab = e.target.closest(".subtab");
  if (subtab) {
    if (subtab.dataset.mktView) switchMktView(subtab.dataset.mktView);
    if (subtab.dataset.invView) switchInvView(subtab.dataset.invView);
    if (subtab.dataset.planView) switchPlanView(subtab.dataset.planView);
    return;
  }

  const sth = e.target.closest("[data-sort-table]");
  if (sth) {
    const t = sth.dataset.sortTable, k = sth.dataset.sortKey;
    const cur = state.sortState[t] || {};
    state.sortState[t] = { key: k, dir: cur.key === k && cur.dir === "asc" ? "desc" : "asc" };
    renderAll();
    return;
  }

  const whyAct = e.target.closest("[data-why-action]");
  if (whyAct) {
    const a = state.data.actions.find((x) => x.action_key === whyAct.dataset.whyAction);
    if (a) openWhyDrawer(a.category.toUpperCase(), a.title, a.why);
    return;
  }

  const actSet = e.target.closest("[data-action-set]");
  if (actSet) {
    await fetchJson(`/api/actions/${encodeURIComponent(actSet.dataset.actionSet)}/status`, {
      method: "POST", body: JSON.stringify({ status: actSet.dataset.status }),
    });
    showToast(`Task updated (${actSet.dataset.status}).`);
    await loadData();
    return;
  }

  const invDetail = e.target.closest("[data-inv-detail]");
  if (invDetail) { openInventoryDetailDrawer(invDetail.dataset.invDetail); return; }

  const invEdit = e.target.closest("[data-inv-edit]");
  if (invEdit) {
    const item = state.data.inventory.find((i) => i.id === Number(invEdit.dataset.invEdit));
    if (item) openInventoryModal(item);
    return;
  }

  const invDel = e.target.closest("[data-inv-del]");
  if (invDel) {
    const item = state.data.inventory.find((i) => i.id === Number(invDel.dataset.invDel));
    if (!item) return;
    confirmAction("Delete Stock Batch?", `Remove ${item.part_code} (${item.quantity} units) from inventory?`, async () => {
      await fetchJson(`/api/inventory/${item.id}`, { method: "DELETE" });
      showToast(`Deleted ${item.part_code}.`);
      await loadData();
    });
    return;
  }

  const listBtn = e.target.closest("[data-list-id]");
  if (listBtn) {
    try {
      await fetchJson(`/api/inventory/${listBtn.dataset.listId}/list`, { method: "POST", body: JSON.stringify({}) });
      showToast("Listed unlisted surplus on Smart Marketplace!");
      await loadData();
    } catch (err) { showToast(err.message, "error"); }
    return;
  }

  const editLst = e.target.closest("[data-edit-listing]");
  if (editLst) {
    const l = state.data.listings.find((x) => x.id === Number(editLst.dataset.editListing));
    if (l) openListingModal(l);
    return;
  }

  const buyBtn = e.target.closest("[data-buy-id]");
  if (buyBtn) { openBuyOrQuoteModal(buyBtn.dataset.buyId, "buy"); return; }

  const quoteBtn = e.target.closest("[data-quote-id]");
  if (quoteBtn) { openBuyOrQuoteModal(quoteBtn.dataset.quoteId, "quote"); return; }

  const qAccept = e.target.closest("[data-quote-accept]");
  if (qAccept) {
    confirmAction("Accept Quote & Place Order?", "This will deduct stock from both the marketplace listing and linked inventory.", async () => {
      try {
        await fetchJson(`/api/quotes/${qAccept.dataset.quoteAccept}/respond`, { method: "POST", body: JSON.stringify({ action: "accept" }) });
        showToast("Quote accepted! Order created and stock synced.");
        await loadData();
      } catch (err) { showToast(err.message, "error"); }
    });
    return;
  }

  const qReject = e.target.closest("[data-quote-reject]");
  if (qReject) {
    await fetchJson(`/api/quotes/${qReject.dataset.quoteReject}/respond`, { method: "POST", body: JSON.stringify({ action: "reject" }) });
    showToast("Quote rejected.");
    await loadData();
    return;
  }

  const qCounter = e.target.closest("[data-quote-counter]");
  if (qCounter) {
    const qt = state.data.quotes.find((x) => x.id === Number(qCounter.dataset.quoteCounter));
    if (!qt) return;
    const f = document.getElementById("counter-form");
    f.quote_id.value = qt.id;
    f.counter_unit_price.value = Math.round((qt.offered_unit_price + qt.ask_unit_price) / 2);
    document.getElementById("counter-summary").innerHTML = `<strong>${escapeHtml(qt.part_code)}</strong> · Buyer offer: ${formatINR(qt.offered_unit_price)}/u · Ask: ${formatINR(qt.ask_unit_price)}/u`;
    openModal("counter-modal");
    return;
  }

  const resEv = e.target.closest("[data-resolve-change]");
  if (resEv) {
    await fetchJson(`/api/changes/${resEv.dataset.resolveChange}/resolve`, { method: "POST" });
    showToast("Change event marked resolved.");
    await loadData();
    return;
  }

  const whyProj = e.target.closest("[data-why-project-part]");
  if (whyProj) {
    for (const p of state.data.projects) {
      const part = p.parts.find((x) => x.id === Number(whyProj.dataset.whyProjectPart));
      if (part) { openWhyDrawer("BOM IMPACT ANALYSIS", part.part_code, part.why); break; }
    }
  }
});

// Filters & forms
document.getElementById("btn-open-add").addEventListener("click", () => openInventoryModal());
document.getElementById("btn-open-listing").addEventListener("click", () => openListingModal());
document.getElementById("btn-open-csv-import").addEventListener("click", () => openModal("csv-modal"));
document.getElementById("btn-open-change").addEventListener("click", () => openModal("change-modal"));

["action-status-filter", "action-cat-filter"].forEach((id) => document.getElementById(id).addEventListener("change", renderActionCenter));
["inv-search", "inv-health-filter", "inv-area-filter"].forEach((id) => document.getElementById(id).addEventListener("input", renderInventory));
["mkt-search", "mkt-area-filter", "mkt-status-filter"].forEach((id) => document.getElementById(id).addEventListener("input", renderMarketplace));
document.getElementById("project-select").addEventListener("change", renderCancellations);

document.getElementById("buy-form").qty.addEventListener("input", updateBuyPreview);
document.getElementById("buy-form").offered_unit_price.addEventListener("input", updateBuyPreview);

document.getElementById("orders-table-wrap").addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-order-status]");
  if (!sel) return;
  try {
    await fetchJson(`/api/orders/${sel.dataset.orderStatus}/status`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
    showToast(`Order #${sel.dataset.orderStatus} marked ${sel.value}.`);
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const editId = f.edit_id.value;
  const fd = new FormData(f);
  const payload = Object.fromEntries(fd.entries());
  delete payload.edit_id;
  payload.quantity = Number(payload.quantity);
  payload.unit_price = Number(payload.unit_price);
  payload.days_idle = Number(payload.days_idle);
  payload.lead_time_days = Number(payload.lead_time_days || 14);
  if (!payload.purchase_date) payload.purchase_date = null;
  if (!payload.last_used_date) payload.last_used_date = null;
  if (!payload.stop_production_date) payload.stop_production_date = null;
  if (!payload.shelf_life_date) payload.shelf_life_date = null;
  if (!payload.eol_date) payload.eol_date = null;
  try {
    if (editId) {
      await fetchJson(`/api/inventory/${editId}`, { method: "PUT", body: JSON.stringify(payload) });
      showToast("Batch updated!");
    } else {
      await fetchJson("/api/inventory", { method: "POST", body: JSON.stringify(payload) });
      showToast("Stock batch added!");
    }
    closeModal("add-modal");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("listing-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const editId = f.edit_id.value;
  const payload = {
    part_code: f.part_code.value, part_name: f.part_name.value, category: f.category.value,
    seller_company: f.seller_company.value, industrial_area: f.industrial_area.value,
    qty_available: Number(f.qty_available.value), original_unit_price: Number(f.original_unit_price.value),
    ask_unit_price: Number(f.ask_unit_price.value), status: f.status.value, condition_note: f.condition_note.value,
  };
  try {
    if (editId) {
      await fetchJson(`/api/listings/${editId}`, { method: "PUT", body: JSON.stringify({ qty_available: payload.qty_available, ask_unit_price: payload.ask_unit_price, status: payload.status, condition_note: payload.condition_note }) });
      showToast("Listing updated!");
    } else {
      await fetchJson("/api/listings", { method: "POST", body: JSON.stringify(payload) });
      showToast("Listing created!");
    }
    closeModal("listing-modal");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("buy-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const listingId = f.listing_id.value;
  try {
    if (f.mode.value === "quote") {
      await fetchJson("/api/quotes", {
        method: "POST",
        body: JSON.stringify({ listing_id: Number(listingId), buyer_company: f.buyer_company.value, qty: Number(f.qty.value), offered_unit_price: Number(f.offered_unit_price.value), message: f.notes.value }),
      });
      showToast("Quote request sent!");
      switchMktView("quotes");
    } else {
      await fetchJson(`/api/marketplace/${listingId}/buy`, {
        method: "POST",
        body: JSON.stringify({ buyer_company: f.buyer_company.value, qty: Number(f.qty.value), notes: f.notes.value }),
      });
      showToast("Order placed — inventory & dashboard KPIs updated!");
    }
    closeModal("buy-modal");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("counter-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await fetchJson(`/api/quotes/${f.quote_id.value}/counter`, { method: "POST", body: JSON.stringify({ counter_unit_price: Number(f.counter_unit_price.value), message: f.message.value }) });
    closeModal("counter-modal");
    showToast("Counter-offer sent!");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("change-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await fetchJson("/api/changes", { method: "POST", body: JSON.stringify(Object.fromEntries(fd.entries())) });
    closeModal("change-modal");
    e.target.reset();
    showToast("Event logged! Review affected BOM below.");
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("btn-list-project").addEventListener("click", () => {
  const projectName = document.getElementById("project-select").value;
  confirmAction("List All Unlisted Surplus?", `Publish remaining unlisted stock from "${projectName}" to Smart Marketplace using suggested discounts?`, async () => {
    const res = await fetchJson("/api/projects/list-all", { method: "POST", body: JSON.stringify({ project_name: projectName }) });
    showToast(`Listed ${res.listed_count} surplus part(s)!`);
    await loadData();
    switchTab("marketplace");
  });
});

// CSV Import (Inventory)
document.getElementById("csv-file-input").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => { document.getElementById("csv-textarea").value = reader.result; };
  reader.readAsText(file);
});

document.getElementById("btn-csv-preview").addEventListener("click", async () => {
  const text = document.getElementById("csv-textarea").value.trim();
  const box = document.getElementById("csv-preview-box");
  try {
    const res = await fetchJson("/api/inventory/import-csv", { method: "POST", body: JSON.stringify({ csv_text: text, dry_run: true }) });
    box.innerHTML = `<strong>${res.valid_count} valid row(s)</strong>${res.errors.length ? ` · <span style="color:var(--dead-fg)">${escapeHtml(res.errors.join("; "))}</span>` : ""}`;
    box.classList.remove("hidden");
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("btn-csv-commit").addEventListener("click", async () => {
  const text = document.getElementById("csv-textarea").value.trim();
  try {
    const res = await fetchJson("/api/inventory/import-csv", { method: "POST", body: JSON.stringify({ csv_text: text, dry_run: false }) });
    closeModal("csv-modal");
    document.getElementById("csv-preview-box").classList.add("hidden");
    showToast(`Imported ${res.imported_count} batch(es)!`);
    await loadData();
  } catch (err) { showToast(err.message, "error"); }
});

document.getElementById("fab-ai")?.addEventListener("click", () => switchTab("ai"));
initTabRouting();
// Boot is triggered by static/auth.js after confirming session cookie
