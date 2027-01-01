/* SYNBAI Nexus · Discrete Free Trial countdown badge.
 * Shows a small "time left" indicator (like SQX145-style trial timers) only while the
 * account is on the 15-day Free Trial. Starter/Pro/Lifetime accounts never see it.
 * The remaining time is read once from /api/account/status (already computed locally/offline
 * by the server from the trial start date) and then ticks down client-side every second —
 * no repeated network polling.
 */
(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
#snTrialTimer{position:fixed;top:10px;right:16px;z-index:9999;font-family:"JetBrains Mono",Consolas,monospace;
  font-size:11px;letter-spacing:.04em;color:#ffffff;background:#1b1640;border:1px solid #4a3d86;
  border-radius:999px;padding:5px 12px;display:flex;align-items:center;gap:7px;box-shadow:0 2px 10px #00000055;
  pointer-events:none;user-select:none;opacity:.92}
#snTrialTimer b{color:var(--amber,#C9A7FF);font-weight:700}
#snTrialTimer.sn-warn b{color:var(--red,#FF5C8A)}
@media(max-width:700px){#snTrialTimer{top:auto;bottom:10px;right:10px}}
`;
  document.head.appendChild(style);

  let remaining = null;
  let el = null;

  function fmt(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const d = Math.floor(seconds / 86400);
    const h = Math.floor((seconds % 86400) / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    if (d > 0) return `${d}d ${String(h).padStart(2, '0')}h ${String(m).padStart(2, '0')}m`;
    return `${String(h).padStart(2, '0')}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`;
  }

  function ensureEl() {
    if (el) return el;
    el = document.createElement('div');
    el.id = 'snTrialTimer';
    document.body.appendChild(el);
    return el;
  }

  function render() {
    if (remaining === null) return;
    const node = ensureEl();
    node.classList.toggle('sn-warn', remaining < 86400);
    node.innerHTML = `Free Trial · <b>${fmt(remaining)}</b> left`;
  }

  function tick() {
    if (remaining === null) return;
    remaining = Math.max(0, remaining - 1);
    render();
    if (remaining <= 0 && el) { el.innerHTML = 'Free Trial · <b>expired</b> — upgrade to continue'; el.classList.add('sn-warn'); }
  }

  async function init() {
    try {
      const resp = await fetch('/api/auth/me', {credentials: 'include'});
      if (!resp.ok) return;
      const data = await resp.json();
      const ent = data.entitlement || {};
      if (ent.status !== 'trial' || typeof ent.access_seconds_remaining !== 'number') {
        if (el) el.remove();
        return;
      }
      remaining = ent.access_seconds_remaining;
      render();
    } catch (_) { /* offline or not signed in yet: no timer, no noise */ }
  }

  init();
  setInterval(tick, 1000);
  // Re-sync (not re-poll aggressively) whenever the tab regains focus, in case the plan changed.
  window.addEventListener('focus', init);
  window.snTrialTimer = {refresh: init};
})();
