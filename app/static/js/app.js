/**
 * Shared client utilities: authenticated API client, authorized image loader,
 * notification polling (paused when tab hidden), Reduce Motion toggle, and toast alerts.
 */
(function () {
  function escapeHtml(value) {
    const div = document.createElement("div");
    div.textContent = value == null ? "" : String(value);
    return div.innerHTML;
  }

  function showToast(message, variant = "info") {
    const stack = document.getElementById("toast-stack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast ${variant}`;
    el.setAttribute("role", "status");
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 4200);
  }

  async function apiFetch(url, options = {}) {
    const token = window.FindingAuth ? await window.FindingAuth.getIdToken() : null;
    const headers = Object.assign({}, options.headers || {});
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    if (!(options.body instanceof FormData) && !headers["Content-Type"] && options.method && options.method !== "GET") {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, Object.assign({}, options, { headers }));
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await res.json();
    }
    if (!res.ok) {
      const msg = (data && data.error) || `Request failed (${res.status})`;
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  async function loadAuthorizedImage(imgElement, reportId) {
    if (!imgElement || !reportId) return;
    try {
      const token = window.FindingAuth ? await window.FindingAuth.getIdToken() : null;
      if (!token) return;
      const res = await fetch(`/api/images/${encodeURIComponent(reportId)}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      imgElement.src = objUrl;
      imgElement.dataset.loaded = "1";
    } catch (_e) {
      // Leave fallback icon visible
    }
  }

  // Notification Polling (pauses automatically when browser tab is inactive)
  let pollTimer = null;
  async function refreshUnreadBadge() {
    if (document.hidden) return;
    const badge = document.getElementById("nav-notif-badge");
    if (!badge || !window.FindingAuth) return;
    const token = await window.FindingAuth.getIdToken();
    if (!token) return;
    try {
      const data = await apiFetch("/api/notifications");
      const count = data.unread_count || 0;
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.classList.toggle("visible", count > 0);
    } catch (_e) {
      // Ignore transient poll errors
    }
  }

  function startNotificationPolling() {
    refreshUnreadBadge();
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (!document.hidden) refreshUnreadBadge();
    }, 20000);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshUnreadBadge();
  });

  // Reduce Motion Toggle
  function initReduceMotionToggle() {
    const btn = document.getElementById("reduce-motion-btn");
    const saved = localStorage.getItem("findingit_reduce_motion") === "1";
    if (saved) document.documentElement.classList.add("reduce-motion");
    if (btn) {
      btn.setAttribute("aria-pressed", saved ? "true" : "false");
      btn.addEventListener("click", () => {
        const next = !document.documentElement.classList.contains("reduce-motion");
        document.documentElement.classList.toggle("reduce-motion", next);
        localStorage.setItem("findingit_reduce_motion", next ? "1" : "0");
        btn.setAttribute("aria-pressed", next ? "true" : "false");
        showToast(next ? "Animations reduced." : "Animations enabled.", "info");
      });
    }
  }

  function initMobileNav() {
    const toggle = document.getElementById("mobile-menu-btn");
    const nav = document.getElementById("primary-nav-links");
    if (toggle && nav) {
      toggle.addEventListener("click", () => {
        const open = nav.classList.toggle("open");
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
  }

  function renderAuthWarningIfNeeded(containerId) {
    const box = document.getElementById(containerId);
    if (!box || !window.FindingAuth) return;
    window.FindingAuth.initFirebase().then((state) => {
      if (!state.configured || !state.user) {
        box.innerHTML = `
          <div class="auth-banner">
            <div>
              <strong>Anonymous Session Required:</strong>
              ${escapeHtml(state.error || "Configure Firebase Web SDK environment variables (FIREBASE_API_KEY, FIREBASE_AUTH_DOMAIN, FIREBASE_PROJECT_ID) to enable live database actions.")}
            </div>
            <a href="/auth" class="btn btn-sm btn-obsidian">Session Settings</a>
          </div>
        `;
      }
    });
  }

  window.FindingApp = {
    escapeHtml,
    showToast,
    apiFetch,
    loadAuthorizedImage,
    refreshUnreadBadge,
    renderAuthWarningIfNeeded,
  };

  document.addEventListener("DOMContentLoaded", () => {
    initReduceMotionToggle();
    initMobileNav();
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
    window.addEventListener("findingit:auth-ready", startNotificationPolling);
  });
})();
