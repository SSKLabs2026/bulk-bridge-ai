/* Recovery Copilot side panel: drafts reason, listing, and buyer message via backend API.
 * Never publishes automatically — user must explicitly click Publish.
 */

(function () {
  let activeDraft = null;
  let editing = false;

  const drawer = document.getElementById("copilot-drawer");
  const backdrop = document.getElementById("copilot-backdrop");
  const titleEl = document.getElementById("copilot-title");
  const bodyEl = document.getElementById("copilot-body");

  function closeCopilot() {
    drawer.classList.add("hidden");
    backdrop.classList.add("hidden");
    activeDraft = null;
    editing = false;
  }

  function renderCopilot() {
    if (!activeDraft) return;
    const d = activeDraft;
    const buyers = d.matching_buyers || [];
    const ro = editing ? "" : "readonly";
    const dis = editing ? "" : "disabled";
    const alreadyAllListed = d.remaining_unlisted_qty <= 0;

    titleEl.textContent = `${d.part_code} — ${d.health_tag} stock`;
    bodyEl.innerHTML = `
      <div class="list-row-top">
        <span class="badge ${d.source === "llm" ? "badge-info" : "badge-slate"}">${d.source === "llm" ? "LLM draft" : "Template text"}</span>
        ${d.is_demo ? `<span class="badge badge-demo">Demo data</span>` : ""}
      </div>
      <div class="copilot-note">${escapeHtml(d.note)}</div>

      <div class="why-box">
        <strong>Recommended action</strong><br />
        ${escapeHtml(d.recommended_action)}
      </div>

      <div class="copilot-section">
        <label>Why act now (2 sentences)</label>
        <div class="compare-box">${escapeHtml(d.reason)}</div>
      </div>

      <div class="kv-grid">
        <div class="kv"><div class="k">Original unit cost</div><div class="v">${formatINR(d.unit_cost)}</div></div>
        <div class="kv"><div class="k">Suggested discount</div><div class="v">${d.discount_pct}% off</div></div>
        <div class="kv">
          <div class="k">Suggested price (₹/u)</div>
          <input id="cp-price" type="number" min="1" step="0.01" value="${d.suggested_unit_price}" ${dis} style="width:100%; margin-top:4px" />
        </div>
        <div class="kv">
          <div class="k">Units to list</div>
          <input id="cp-qty" type="number" min="1" max="${Math.max(1, d.remaining_unlisted_qty)}" value="${d.qty_to_list}" ${dis} style="width:100%; margin-top:4px" />
        </div>
      </div>
      <div class="cell-sub">
        Total listing value: <strong id="cp-total">${formatINR(d.qty_to_list * d.suggested_unit_price)}</strong>
        ${d.stop_production_date ? ` · Stop-production: <strong>${escapeHtml(d.stop_production_date)}</strong>` : ""}
      </div>

      <div class="copilot-section">
        <label>Matching buyers (from marketplace data)</label>
        <div class="copilot-buyer-list">
          ${buyers.length
            ? buyers.map((b) => `<div class="copilot-buyer"><strong>${escapeHtml(b.company)}</strong><div class="cell-sub">${escapeHtml(b.reason)}</div></div>`).join("")
            : `<div class="cell-sub">No matching buyers found in existing records yet.</div>`}
        </div>
      </div>

      <div class="copilot-section">
        <label for="cp-listing">Draft marketplace listing</label>
        <textarea id="cp-listing" rows="4" ${ro}>${escapeHtml(d.draft_listing)}</textarea>
      </div>

      <div class="copilot-section">
        <label for="cp-message">Draft buyer message</label>
        <textarea id="cp-message" rows="4" ${ro}>${escapeHtml(d.draft_message)}</textarea>
      </div>

      <div class="copilot-note">Nothing is published until you click <strong>Publish</strong>. Capital recovered updates only when a sale is confirmed.</div>

      <div class="copilot-actions">
        <button type="button" class="btn btn-outline" id="cp-btn-edit">${editing ? "Done Editing" : "Edit"}</button>
        <button type="button" class="btn btn-primary" id="cp-btn-publish" ${alreadyAllListed ? "disabled" : ""}>
          ${alreadyAllListed ? "Already Listed" : "Publish"}
        </button>
      </div>
    `;

    const updateTotal = () => {
      const q = Math.max(0, Number(document.getElementById("cp-qty")?.value || 0));
      const p = Math.max(0, Number(document.getElementById("cp-price")?.value || 0));
      const el = document.getElementById("cp-total");
      if (el) el.textContent = formatINR(q * p);
    };
    document.getElementById("cp-qty")?.addEventListener("input", updateTotal);
    document.getElementById("cp-price")?.addEventListener("input", updateTotal);

    document.getElementById("cp-btn-edit").addEventListener("click", () => {
      // Save any edits before toggling readonly mode
      activeDraft.suggested_unit_price = Number(document.getElementById("cp-price").value || activeDraft.suggested_unit_price);
      activeDraft.qty_to_list = Number(document.getElementById("cp-qty").value || activeDraft.qty_to_list);
      activeDraft.draft_listing = document.getElementById("cp-listing").value;
      activeDraft.draft_message = document.getElementById("cp-message").value;
      editing = !editing;
      renderCopilot();
    });

    document.getElementById("cp-btn-publish").addEventListener("click", async () => {
      const qty = Number(document.getElementById("cp-qty").value || 0);
      const price = Number(document.getElementById("cp-price").value || 0);
      const text = document.getElementById("cp-listing").value.trim();
      if (qty <= 0 || price <= 0 || text.length < 5) {
        showToast("Enter a valid quantity, price, and listing text.", "error");
        return;
      }
      try {
        await fetchJson("/api/copilot/publish", {
          method: "POST",
          body: JSON.stringify({
            inventory_item_id: d.inventory_item_id,
            qty_to_list: qty,
            ask_unit_price: price,
            draft_listing: text,
            action_key: d.action_key || null,
          }),
        });
        closeCopilot();
        showToast(`Published ${d.part_code} (${qty} units) to Marketplace! Capital recovered updates once sold.`);
        await loadData();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  async function openCopilot(inventoryItemId, actionKey = null) {
    titleEl.textContent = "Preparing draft...";
    bodyEl.innerHTML = `<div class="empty-state">Calculating price, discount, and matching buyers...</div>`;
    drawer.classList.remove("hidden");
    backdrop.classList.remove("hidden");
    editing = false;
    try {
      activeDraft = await fetchJson("/api/copilot/draft", {
        method: "POST",
        body: JSON.stringify({ inventory_item_id: Number(inventoryItemId), action_key: actionKey }),
      });
      renderCopilot();
    } catch (err) {
      bodyEl.innerHTML = `<div class="why-box">${escapeHtml(err.message)}</div>`;
    }
  }

  document.getElementById("btn-close-copilot").addEventListener("click", closeCopilot);
  backdrop.addEventListener("click", closeCopilot);
  window.openCopilot = openCopilot;
  window.closeCopilot = closeCopilot;
})();
