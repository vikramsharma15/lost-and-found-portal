// Live notifications: polls the server and pops a toast when something new is posted.
(function () {
  const badge = document.getElementById("bell-badge");
  const toasts = document.getElementById("toasts");
  const KEY = "lf_last_notif_id";
  const ICONS = {
    lost: "bi-exclamation-circle-fill text-danger",
    found: "bi-check-circle-fill text-success",
    claim: "bi-hand-index-thumb-fill text-warning",
    returned: "bi-arrow-return-left text-primary",
    info: "bi-megaphone-fill text-secondary",
  };

  function lastSeen() {
    try { return parseInt(sessionStorage.getItem(KEY) || "-1", 10); } catch (e) { return -1; }
  }
  function setSeen(v) {
    try { sessionStorage.setItem(KEY, String(v)); } catch (e) {}
  }

  function setBadge(n) {
    if (!badge) return;
    badge.textContent = n > 99 ? "99+" : n;
    badge.classList.toggle("d-none", n <= 0);
  }

  function showToast(n) {
    const el = document.createElement("div");
    el.className = "toast align-items-center";
    el.setAttribute("role", "alert");
    const icon = ICONS[n.kind] || ICONS.info;
    el.innerHTML =
      '<div class="d-flex"><div class="toast-body">' +
      '<i class="bi ' + icon + ' me-2"></i>' +
      '<a class="stretched-link text-decoration-none text-body"></a></div>' +
      '<button type="button" class="btn-close me-2 m-auto" data-bs-dismiss="toast"></button></div>';
    const a = el.querySelector("a");
    a.textContent = n.message;           // textContent: never inject HTML
    a.href = n.url;
    el.classList.add("position-relative");
    toasts.appendChild(el);
    const t = new bootstrap.Toast(el, { delay: 7000 });
    el.addEventListener("hidden.bs.toast", () => el.remove());
    t.show();
  }

  async function poll() {
    try {
      let after = lastSeen();
      const r = await fetch(window.NOTIF.pollUrl + "?after=" + Math.max(after, 0), {
        headers: { Accept: "application/json" }, credentials: "same-origin",
      });
      if (!r.ok) return;
      const d = await r.json();
      setBadge(d.unread);
      if (after < 0) {
        // first poll of this browser tab: don't flood with old unread items
        setSeen(d.last_id || 0);
        return;
      }
      d.latest.forEach(showToast);
      if (d.last_id > after) setSeen(d.last_id);
    } catch (e) { /* offline or server restarting: try again next tick */ }
  }

  poll();
  setInterval(poll, 8000);
})();
