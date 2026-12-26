/* Multi-company login gate & account switcher (5 Mysuru industries + 1 Demo ID). */

(function () {
  const gate = document.getElementById("auth-gate");
  const form = document.getElementById("login-form");
  const emailInput = document.getElementById("login-email");
  const pwInput = document.getElementById("login-password");
  const errBox = document.getElementById("login-error");
  const grid = document.getElementById("demo-accounts-grid");

  function renderUserBadge(user) {
    const box = document.getElementById("sidebar-user-box");
    const comp = document.getElementById("sidebar-user-company");
    const meta = document.getElementById("sidebar-user-meta");
    const avatar = document.getElementById("sidebar-user-avatar");
    const fab = document.getElementById("fab-ai");
    if (!user) {
      box.classList.add("hidden");
      fab?.classList.add("hidden");
      return;
    }
    comp.textContent = user.company_name;
    meta.textContent = `${user.display_name} · ${user.industrial_area}`;
    if (avatar) {
      const parts = String(user.company_name || "BB").split(/\s+/).filter(Boolean);
      avatar.textContent = parts.slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    }
    box.classList.remove("hidden");
    fab?.classList.toggle("hidden", state.activeTab === "ai");
  }

  async function loadDemoAccounts() {
    try {
      const res = await fetchJson("/api/auth/demo-accounts");
      grid.innerHTML = (res.accounts || []).map((a) => `
        <button type="button" class="demo-acct-card ${a.role === "demo" ? "is-hub" : ""}" data-fill-email="${escapeHtml(a.email)}" data-fill-pw="${escapeHtml(a.hint_password)}">
          <div class="demo-acct-name">${escapeHtml(a.company_name)}</div>
          <div class="demo-acct-meta">${escapeHtml(a.industrial_area)} · ${escapeHtml(a.sector)}</div>
          <div class="demo-acct-creds">${escapeHtml(a.email)} / ${escapeHtml(a.hint_password)}</div>
        </button>`).join("");
    } catch (_) {}
  }

  function showGate() {
    gate.classList.remove("hidden");
    renderUserBadge(null);
    loadDemoAccounts();
  }

  function hideGate() {
    gate.classList.add("hidden");
    errBox.classList.add("hidden");
  }

  async function checkSessionAndBoot() {
    try {
      const me = await fetchJson("/api/auth/me");
      if (!me.authenticated) {
        showGate();
        return;
      }
      state.user = me.user;
      renderUserBadge(me.user);
      hideGate();
      await loadData();
      if (state.activeTab === "ai" && typeof window.loadAiChat === "function") {
        window.loadAiChat();
      }
    } catch (_) {
      showGate();
    }
  }

  grid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-fill-email]");
    if (!btn) return;
    emailInput.value = btn.dataset.fillEmail;
    pwInput.value = btn.dataset.fillPw;
    errBox.classList.add("hidden");
    pwInput.focus();
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    errBox.classList.add("hidden");
    const submitBtn = document.getElementById("btn-login-submit");
    submitBtn.disabled = true;
    submitBtn.textContent = "Signing in...";
    try {
      const res = await fetchJson("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: emailInput.value.trim(), password: pwInput.value }),
      });
      state.user = res.user;
      renderUserBadge(res.user);
      hideGate();
      state.selectedForecastPart = null;
      await loadData();
      if (state.activeTab === "ai" && typeof window.loadAiChat === "function") {
        window.loadAiChat();
      }
      showToast(`Signed in as ${res.user.company_name}`);
    } catch (err) {
      errBox.textContent = err.message || "Login failed.";
      errBox.classList.remove("hidden");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Sign In";
    }
  });

  document.getElementById("btn-logout").addEventListener("click", async () => {
    await fetchJson("/api/auth/logout", { method: "POST" });
    state.user = null;
    state.data = null;
    form.reset();
    showGate();
    showToast("Signed out — choose another industry account.");
  });

  window.checkSessionAndBoot = checkSessionAndBoot;
  checkSessionAndBoot();
})();
