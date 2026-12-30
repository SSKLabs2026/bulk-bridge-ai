/* Ask AI page: persistent inventory chat backed by live SQLite data + LLM/rule fallback. */

(function () {
  let messages = [];
  let loaded = false;

  function formatReplyHtml(text) {
    // Escape HTML first so user/LLM text can never inject markup
    const safe = escapeHtml(text || "");
    const lines = safe.split("\n").map((line) => {
      const formatted = line
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*(.+?)\*/g, "<em>$1</em>");
      if (formatted.trim().startsWith("- ")) {
        return `<div style="margin-left:10px">• ${formatted.trim().slice(2)}</div>`;
      }
      return formatted ? `<div>${formatted}</div>` : `<div style="height:6px"></div>`;
    });
    return lines.join("");
  }

  function buildRecommendedQuestions() {
    const inv = (state.data && state.data.inventory) || [];
    const riskyPart =
      inv.find((i) => i.health_tag === "Dead" || i.health_tag === "Slow") ||
      inv[0] ||
      null;
    const partCode = riskyPart ? riskyPart.part_code : "STM32F407VGT6";
    const clusters = (state.data && state.data.clusters) || [];
    const areaName =
      riskyPart && riskyPart.industrial_area
        ? riskyPart.industrial_area
        : clusters[0] || "Hebbal";

    return [
      { label: "What should I sell first?", prompt: "What should I sell first?" },
      { label: "Money stuck in slow & dead?", prompt: "How much money is stuck in slow and dead stock?" },
      { label: `About ${partCode}`, prompt: `Tell me about ${partCode}` },
      { label: `Show ${areaName} stock`, prompt: `Show ${areaName} stock` },
      { label: "Discount rules?", prompt: "How are discounts calculated?" },
      { label: "Any shortages soon?", prompt: "Which parts might run out soon?" },
      { label: "Late suppliers?", prompt: "Which supplier is causing delays?" },
      { label: "Quotes & confirmed sales", prompt: "Show open quotes and confirmed sales" },
      { label: "Cancelled / revised BOMs", prompt: "Which projects have cancelled or revised parts?" },
      { label: "Stock ledger audit", prompt: "Show stock transaction ledger" },
      { label: "How to reduce e-waste?", prompt: "How can I reduce e-waste?" },
    ];
  }

  function renderSuggestions() {
    const wrap = document.getElementById("ai-suggestions");
    if (!wrap) return;
    const prompts = buildRecommendedQuestions();
    wrap.innerHTML = prompts
      .map(
        (p) =>
          `<button type="button" class="pill" data-ai-prompt="${escapeHtml(p.prompt)}">${escapeHtml(p.label)}</button>`
      )
      .join("");
  }

  function renderAiSnapshot() {
    if (!state.data) return;
    const s = state.data.summary;
    const grid = document.getElementById("ai-snapshot-grid");
    if (!grid) return;
    grid.innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Slow + Dead Stuck</div><div class="kpi-value kpi-danger">${formatINR(s.at_risk_value)}</div><div class="kpi-sub">${s.health_counts.Slow} Slow · ${s.health_counts.Dead} Dead</div></div>
      <div class="kpi-card"><div class="kpi-label">Listed Value</div><div class="kpi-value kpi-accent">${formatINR(s.active_listing_value)}</div><div class="kpi-sub">${s.active_listings_count} active listings</div></div>
      <div class="kpi-card"><div class="kpi-label">Confirmed Recovered</div><div class="kpi-value kpi-good">${formatINR(s.capital_recovered)}</div><div class="kpi-sub">${s.pending_quotes_count} open quote(s)</div></div>
      <div class="kpi-card"><div class="kpi-label">Urgent Alerts</div><div class="kpi-value">${s.urgent_radar_count}</div><div class="kpi-sub">Stop-production / expiry ≤30d</div></div>
    `;

    const aiStatus = state.data.ai_status || {};
    const badge = document.getElementById("ai-mode-badge");
    if (badge) {
      badge.textContent = aiStatus.enabled ? `LLM: ${aiStatus.provider} (${aiStatus.model})` : "Rule-based mode (live DB)";
      badge.className = `badge ${aiStatus.enabled ? "badge-info" : "badge-slate"}`;
    }
    renderSuggestions();
  }

  function renderMessages() {
    const box = document.getElementById("ai-messages");
    if (!box) return;
    if (!messages.length) {
      const inv = (state.data && state.data.inventory) || [];
      const topPart = (inv.find((i) => i.health_tag !== "Fast") || inv[0] || {}).part_code || "STM32F407VGT6";
      const starters = [
        { tag: "Recovery", q: "What should I sell first?", hint: "Ranked by real rupee impact" },
        { tag: "Part Lookup", q: `Tell me about ${topPart}`, hint: "Health tag, discount & ledger" },
        { tag: "Suppliers", q: "Which supplier is causing delays?", hint: "Scores derived from PO deliveries" },
        { tag: "Audit", q: "Show stock transaction ledger", hint: "Reconciled movements & sales" },
      ];
      box.innerHTML = `
        <div class="ai-bubble assistant">
          <div>Hi! I can answer questions using your live inventory, marketplace, supplier, forecast, and stock ledger data.</div>
          <div class="ai-starter-grid">
            ${starters
              .map(
                (st) => `
                  <button type="button" class="ai-starter-card" data-ai-prompt="${escapeHtml(st.q)}">
                    <span class="ai-starter-tag">${escapeHtml(st.tag)}</span>
                    <strong>${escapeHtml(st.q)}</strong>
                    <span class="cell-sub">${escapeHtml(st.hint)}</span>
                  </button>`
              )
              .join("")}
          </div>
          <div class="ai-meta">Click any demo question above or type your own below.</div>
        </div>`;
      return;
    }

    box.innerHTML = messages.map((m) => {
      if (m.role === "user") {
        return `<div class="ai-bubble user">${escapeHtml(m.content).replace(/\n/g, "<br />")}</div>`;
      }
      const actionBtns = (m.actions || []).map((a) => {
        if (a.type === "fix" && a.inventory_item_id) {
          return `<button type="button" class="btn btn-primary btn-sm" data-fix-item="${a.inventory_item_id}" ${a.action_key ? `data-fix-key="${escapeHtml(a.action_key)}"` : ""}>${escapeHtml(a.label)}</button>`;
        }
        return `<button type="button" class="btn btn-outline btn-sm" data-jump="${escapeHtml(a.page)}" ${a.sub ? `data-sub="${escapeHtml(a.sub)}"` : ""}>${escapeHtml(a.label)}</button>`;
      }).join("");
      const sourceText = m.source === "llm" ? "LLM answer · verified live data" : "Rule-based answer · live data";
      const srcList = Array.isArray(m.data_sources) && m.data_sources.length ? ` · Sources: ${escapeHtml(m.data_sources.join(", "))}` : "";
      return `
        <div class="ai-bubble assistant">
          ${formatReplyHtml(m.content)}
          ${actionBtns ? `<div class="ai-actions">${actionBtns}</div>` : ""}
          <div class="ai-meta">${sourceText}${srcList}</div>
        </div>`;
    }).join("");
    box.scrollTop = box.scrollHeight;
  }

  async function loadAiChat() {
    renderAiSnapshot();
    try {
      const res = await fetchJson("/api/ai/chat");
      messages = res.messages || [];
      loaded = true;
      renderMessages();
    } catch (err) {
      if (!loaded) showToast(err.message, "error");
    }
  }

  async function sendMessage(text) {
    const clean = text.trim();
    if (!clean) return;
    const input = document.getElementById("ai-input");
    const btn = document.getElementById("ai-send-btn");
    messages.push({ role: "user", content: clean, actions: [] });
    renderMessages();
    input.value = "";
    btn.disabled = true;
    btn.textContent = "...";
    try {
      const res = await fetchJson("/api/ai/chat", {
        method: "POST",
        body: JSON.stringify({ message: clean }),
      });
      messages.push({
        role: "assistant",
        content: res.reply,
        source: res.source,
        actions: res.actions || [],
        data_sources: res.data_sources || [],
      });
      renderMessages();
    } catch (err) {
      messages.push({ role: "assistant", content: `Sorry, could not answer right now: ${err.message}`, source: "template", actions: [] });
      renderMessages();
    } finally {
      btn.disabled = false;
      btn.textContent = "Send";
      input.focus();
    }
  }

  document.getElementById("ai-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(document.getElementById("ai-input").value);
  });

  document.getElementById("ai-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(e.target.value);
    }
  });

  document.getElementById("tab-ai").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ai-prompt]");
    if (!btn) return;
    sendMessage(btn.dataset.aiPrompt);
  });

  document.getElementById("btn-ai-clear").addEventListener("click", () => {
    confirmAction("Clear AI Chat History?", "Delete saved conversation messages from the local database?", async () => {
      await fetchJson("/api/ai/chat", { method: "DELETE" });
      messages = [];
      renderMessages();
      showToast("Chat cleared.");
    });
  });

  window.loadAiChat = loadAiChat;
  window.renderAiSnapshot = renderAiSnapshot;
})();
