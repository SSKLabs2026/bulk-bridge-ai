/* Command palette: instant navigation, quick actions, urgent tasks & part lookup. */

(function () {
  const modal = document.getElementById("command-modal");
  const input = document.getElementById("command-input");
  const results = document.getElementById("command-results");
  let items = [];
  let activeIndex = 0;
  let opener = null;

  function allCommands() {
    const list = [];
    Object.entries(TAB_META).forEach(([tab, [title, sub]]) => {
      list.push({ group: "Navigate", icon: "→", title, sub, run: () => switchTab(tab) });
    });
    list.push(
      { group: "Navigate", icon: "→", title: "Cancellations & Changes", sub: "Inventory sub-tab", run: () => switchTab("inventory", true, "cancellations") },
      { group: "Navigate", icon: "→", title: "Reuse & E-Waste", sub: "Inventory sub-tab", run: () => switchTab("inventory", true, "reuse") },
      { group: "Navigate", icon: "→", title: "Expiry & Stop-Production Radar", sub: "Inventory sub-tab", run: () => switchTab("inventory", true, "radar") },
      { group: "Navigate", icon: "→", title: "Demand Forecasting", sub: "Planning sub-tab", run: () => switchTab("planning", true, "forecasting") },
      { group: "Navigate", icon: "→", title: "Procurement Advisor", sub: "Planning sub-tab", run: () => switchTab("planning", true, "procurement") },
      { group: "Navigate", icon: "→", title: "All Actions", sub: "Planning sub-tab", run: () => switchTab("planning", true, "actions") }
    );

    list.push(
      { group: "Quick Actions", icon: "+", title: "Add Stock Batch", sub: "Create a new inventory batch", run: () => openInventoryModal() },
      { group: "Quick Actions", icon: "+", title: "Create Marketplace Listing", sub: "Publish surplus for Mysore buyers", run: () => openListingModal() },
      { group: "Quick Actions", icon: "⇪", title: "Import Inventory CSV", sub: "Validate and bulk-add batches", run: () => openModal("csv-modal") },
      { group: "Quick Actions", icon: "↥", title: "Import Monthly Usage CSV", sub: "Update demand forecasts", run: () => { switchTab("forecasting"); openModal("usage-csv-modal"); } },
      { group: "Quick Actions", icon: "+", title: "Log Monthly Usage", sub: "Record units consumed for a part", run: () => { document.getElementById("btn-open-usage").click(); } },
      { group: "Quick Actions", icon: "◐", title: "Toggle Light / Dark Theme", sub: "Switch interface appearance", run: () => document.getElementById("btn-theme").click() },
      { group: "Quick Actions", icon: "✓", title: "Mark All Notifications Read", sub: "Clear notification badge", run: async () => { await fetchJson("/api/notifications/read-all", { method: "POST" }); await loadData(); showToast("Notifications marked read."); } },
      { group: "Quick Actions", icon: "↻", title: "Refresh Dashboard Data", sub: "Reload live SQLite state", run: () => loadData() },
      { group: "Quick Actions", icon: "?", title: "Show Keyboard Shortcuts", sub: "View all hotkeys", run: () => openModal("help-modal") }
    );

    const data = state.data;
    if (data) {
      (data.actions || []).filter((a) => a.status === "open").forEach((a) => {
        list.push({
          group: "Urgent Actions",
          icon: "⚡",
          title: a.title,
          sub: `${a.category} · ${formatINR(a.rupee_impact)} · ${a.cta_label}`,
          run: () => a.inventory_item_id ? window.openCopilot?.(a.inventory_item_id, a.action_key) : switchTab(a.target_page),
        });
      });
      (data.inventory || []).forEach((i) => {
        list.push({
          group: "Inventory Parts",
          icon: "▣",
          title: `${i.part_code} — ${i.part_name}`,
          sub: `${i.company} · ${i.industrial_area} · ${i.health_tag} · ${i.days_idle}d idle`,
          run: () => { switchTab("inventory"); openInventoryDetailDrawer(i.id); },
        });
      });
    }
    return list;
  }

  function score(item, q) {
    if (!q) return item.group === "Navigate" ? 10 : item.group === "Quick Actions" ? 8 : 5;
    const hay = `${item.group} ${item.title} ${item.sub}`.toLowerCase();
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.every((t) => hay.includes(t))) return 0;
    let s = item.title.toLowerCase().includes(q.toLowerCase()) ? 10 : 2;
    if (item.group === "Navigate") s += 4;
    if (item.group === "Quick Actions") s += 3;
    if (item.group === "Urgent Actions") s += 2;
    return s;
  }

  function highlight(text, q) {
    const safe = escapeHtml(text);
    const terms = String(q || "").trim().split(/\s+/).filter(Boolean)
      .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!terms.length) return safe;
    try {
      return safe.replace(new RegExp(`(${terms.join("|")})`, "gi"), "<mark>$1</mark>");
    } catch (_) {
      return safe;
    }
  }

  function setActive(idx) {
    if (!items.length) return;
    activeIndex = (idx + items.length) % items.length;
    results.querySelectorAll(".command-item").forEach((el, i) => el.classList.toggle("active", i === activeIndex));
    results.querySelector(".command-item.active")?.scrollIntoView({ block: "nearest" });
  }

  function render() {
    const q = input.value.trim();
    items = allCommands()
      .map((c) => ({ c, s: score(c, q) }))
      .filter((x) => x.s > 0)
      .sort((a, b) => b.s - a.s)
      .map((x) => x.c)
      .slice(0, 40);
    activeIndex = 0;

    if (!items.length) {
      results.innerHTML = `<div class="empty-state">No commands or parts match "${escapeHtml(q)}".</div>`;
      return;
    }
    let html = "";
    let lastGroup = null;
    items.forEach((it, idx) => {
      if (it.group !== lastGroup) {
        html += `<div class="command-group-label">${escapeHtml(it.group)}</div>`;
        lastGroup = it.group;
      }
      html += `
        <button class="command-item ${idx === 0 ? "active" : ""}" role="option" data-cmd-index="${idx}">
          <span class="command-item-icon" aria-hidden="true">${it.icon}</span>
          <span>
            <div class="command-item-title">${highlight(it.title, q)}</div>
            ${it.sub ? `<div class="command-item-sub">${highlight(it.sub, q)}</div>` : ""}
          </span>
          <span class="command-item-arrow" aria-hidden="true">↵</span>
        </button>`;
    });
    results.innerHTML = html;
  }

  function open() {
    opener = document.activeElement;
    input.value = "";
    render();
    modal.classList.remove("hidden");
    setTimeout(() => input.focus(), 20);
  }

  function close() {
    modal.classList.add("hidden");
    if (opener && document.contains(opener)) opener.focus();
  }

  function execute(idx) {
    const it = items[idx];
    if (!it) return;
    close();
    try { it.run(); } catch (err) { showToast(err.message, "error"); }
  }

  input.addEventListener("input", render);
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive(activeIndex + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive(activeIndex - 1); }
    else if (e.key === "Enter") { e.preventDefault(); execute(activeIndex); }
  });
  results.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cmd-index]");
    if (btn) execute(Number(btn.dataset.cmdIndex));
  });
  results.addEventListener("mousemove", (e) => {
    const btn = e.target.closest("[data-cmd-index]");
    if (btn) setActive(Number(btn.dataset.cmdIndex));
  });
  modal.addEventListener("click", (e) => {
    if (e.target === modal) close();
  });

  window.openCommandPalette = open;
  window.closeCommandPalette = close;
})();
