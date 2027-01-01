/* SYNBAI Nexus · Deploy flow.
 * - "Deploy" from the genome detail archives the candidate and opens Code Export with it selected.
 * - Code Export shows the selected genome's real research summary and previews the generated .mq5.
 * Generation itself still goes through the existing /api/exports endpoints and plan quota.
 */
(() => {
  'use strict';
  const view = document.getElementById('view-export');
  if (!view) return;
  const $id = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const pct = v => (v === null || v === undefined || !isFinite(v)) ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`;
  const n2 = v => (v === null || v === undefined || !isFinite(v)) ? '—' : Number(v).toFixed(2);

  const style = document.createElement('style');
  style.textContent = `
#dpGenome{border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236;padding:14px;margin:0 0 14px;font-family:"JetBrains Mono",Consolas,monospace}
#dpGenome .dp-top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;align-items:flex-start}
#dpGenome .dp-name{font-family:Inter,Segoe UI,sans-serif;font-size:17px;font-weight:700}
#dpGenome .dp-sub{font-size:11px;color:var(--muted,#b4acd9);margin-top:3px}
#dpGenome .dp-big{font-size:30px;font-variant-numeric:tabular-nums}
#dpGenome .dp-big.pos{color:var(--green,#14F195)} #dpGenome .dp-big.neg{color:var(--red,#FF5C8A)}
#dpGenome .dp-kpis{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
#dpGenome .dp-kpi{border:1px solid #2f2760;border-radius:8px;padding:6px 10px;font-size:11px;color:var(--muted,#b4acd9)}
#dpGenome .dp-kpi b{color:var(--text,#ffffff);margin-left:6px}
#dpGenome .dp-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
#dpGenome .dp-chip{font-size:10px;border:1px solid #4a3d86;border-radius:6px;padding:2px 7px}
#dpPreview{margin-top:14px;border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#120d2e;overflow:hidden}
#dpPreview .dp-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;padding:8px 12px;border-bottom:1px solid #2f2760;font-family:Consolas,monospace;font-size:11px;color:var(--muted,#b4acd9)}
#dpPreview pre{margin:0;max-height:520px;overflow:auto;padding:12px 14px;font:12px/1.5 "JetBrains Mono",Consolas,monospace;color:#d6e2dc;white-space:pre}
#dpPreview .kw{color:#14F195} #dpPreview .cm{color:#5f7169} #dpPreview .in{color:#00C2FF}
`;
  document.head.appendChild(style);

  const card = document.createElement('div');
  card.id = 'dpGenome';
  card.innerHTML = '<div class="dp-sub">Select an archived strategy to see its research summary.</div>';
  const titleRow = view.querySelector('.title-row');
  (titleRow || view.firstElementChild)?.after(card);

  let strategies = [];
  async function loadStrategies() {
    try { strategies = (await api('/api/strategies')).items || []; } catch (_) { strategies = []; }
  }

  function renderGenome() {
    const id = $id('exportStrategy')?.value;
    const s = strategies.find(x => x.id === id);
    const p = s?.strategy;
    if (!p?.strategy) { card.innerHTML = '<div class="dp-sub">Archive a candidate from Results (or use DEPLOY on a genome) to export it here.</div>'; return; }
    const m = p.oos_metrics || {}, mc = p.monte_carlo || {};
    const params = Object.entries(p.strategy.params || {}).map(([k, v]) => `<span class="dp-chip">${esc(k)} ${esc(v)}</span>`).join('');
    card.innerHTML = `<div class="dp-top"><div><div class="dp-name">${esc(s.name)}</div>
        <div class="dp-sub">${esc(p.strategy.family)} · dataset ${esc(p.dataset || '—')} · run ${esc((p.run_id || '').slice(0, 12))} · rank #${esc(p.candidate_rank ?? '—')}</div>
        <div class="dp-chips">${params}</div></div>
      <div style="text-align:right"><div class="dp-big ${m.net_return_pct > 0 ? 'pos' : 'neg'}">${pct(m.net_return_pct)}</div><div class="dp-sub">OOS net return (research)</div></div></div>
      <div class="dp-kpis"><span class="dp-kpi">PF<b>${n2(m.profit_factor)}</b></span><span class="dp-kpi">Max DD<b>${n2(m.max_drawdown_pct)}%</b></span><span class="dp-kpi">Sharpe<b>${n2(m.sharpe_daily_annualized)}</b></span><span class="dp-kpi">Win rate<b>${n2(m.win_rate_pct)}%</b></span><span class="dp-kpi">OOS trades<b>${esc(m.trades ?? '—')}</b></span>${mc.available ? `<span class="dp-kpi">MC P5 return<b>${n2(mc.net_return_pct_percentiles?.['5'])}%</b></span>` : ''}</div>
      <div class="dp-sub" style="margin-top:8px">The exported EA starts with EnableLiveTrading=false. Compile it in MetaEditor and validate on a demo account; research results do not predict live results.</div>`;
  }

  function highlight(src) {
    // Display only: CRLF from the exporter would otherwise end up inside highlight spans.
    return esc(src.replace(/\r\n?/g, '\n'))
      .replace(/(\/\/[^\n]*)/g, '<span class="cm">$1</span>')
      .replace(/\b(input)\b/g, '<span class="in">$1</span>')
      .replace(/\b(int|double|bool|ulong|datetime|void|return|if|else|for|while|true|false|#property|#include)\b/g, '<span class="kw">$1</span>');
  }

  function authHeaders() {
    const h = {};
    try { if (typeof desktopGate !== 'undefined' && desktopGate && desktopSessionToken) h.Authorization = `Bearer ${desktopSessionToken}`; } catch (_) {}
    return h;
  }

  async function showPreview(downloadPath) {
    let panel = $id('dpPreview');
    if (!panel) { panel = document.createElement('div'); panel.id = 'dpPreview'; $id('exportStatus')?.after(panel); }
    panel.innerHTML = '<div class="dp-bar">Loading generated source…</div>';
    try {
      const url = typeof apiUrl === 'function' ? apiUrl(downloadPath) : downloadPath;
      const res = await fetch(url, {headers: authHeaders(), credentials: 'include', cache: 'no-store'});
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const src = await res.text();
      const lines = src.split('\n').length;
      panel.innerHTML = `<div class="dp-bar"><span>MQL5 source · ${lines} lines · uncompiled until MetaEditor confirms</span><span><button class="button secondary" type="button" data-dp="copy">COPY</button> <a class="button secondary" href="${esc(url)}">DOWNLOAD .MQ5</a></span></div><pre translate="no">${highlight(src)}</pre>`;
      panel.querySelector('[data-dp=copy]').addEventListener('click', async () => {
        try { await navigator.clipboard.writeText(src); if (typeof toast === 'function') toast('MQL5 source copied'); } catch (_) { if (typeof toast === 'function') toast('Copy failed; use Download'); }
      });
    } catch (e) {
      panel.innerHTML = `<div class="dp-bar">Could not load the source preview (${esc(e.message)}). Use the download link above.</div>`;
    }
  }

  // When the existing export handler writes its status with a download link, preview that source.
  const status = $id('exportStatus');
  if (status) new MutationObserver(() => {
    const a = [...status.querySelectorAll('a')].find(x => /download/i.test(x.textContent) && /\.mq5|download/i.test(x.getAttribute('href') || ''));
    if (a && a.dataset.dpSeen !== '1') { a.dataset.dpSeen = '1'; showPreview(new URL(a.href, location.href).pathname + new URL(a.href, location.href).search); }
  }).observe(status, {childList: true, subtree: true});

  $id('exportStrategy')?.addEventListener('change', renderGenome);
  const sel = $id('exportStrategy');
  if (sel) new MutationObserver(async () => { await loadStrategies(); renderGenome(); }).observe(sel, {childList: true});
  document.querySelector('#rail [data-view="export"]')?.addEventListener('click', async () => { await loadStrategies(); renderGenome(); });

  // Deploy from a genome: archive (or reuse) and open Code Export with it selected.
  let deploying = false;
  async function deploy(runId, rank) {
    if (deploying) return;
    deploying = true;
    const btns = [...document.querySelectorAll('[data-gd=export]')];
    btns.forEach(b => { b.disabled = true; b.dataset.label = b.textContent; b.textContent = 'PREPARING DEPLOY…'; });
    if (typeof toast === 'function') toast('Archiving genome and preparing Code Export…');
    try { await deployInner(runId, rank); } finally {
      deploying = false;
      btns.forEach(b => { b.disabled = false; if (b.dataset.label) b.textContent = b.dataset.label; });
    }
  }
  async function deployInner(runId, rank) {
    await loadStrategies();
    const match = () => strategies.find(s => s.strategy?.run_id === runId && Number(s.strategy?.candidate_rank) === Number(rank));
    if (!match() && typeof archiveRunCandidate === 'function') { await archiveRunCandidate(runId, rank); await loadStrategies(); }
    const s = match();
    if (typeof loadExportChoices === 'function') await loadExportChoices();
    if (typeof goto === 'function') goto('export');
    if (s && $id('exportStrategy')) { $id('exportStrategy').value = s.id; }
    renderGenome();
    if (!s && typeof toast === 'function') toast('Could not archive this genome; archive it from Results first.');
  }
  window.snDeploy = {deploy, renderGenome, showPreview};
})();
