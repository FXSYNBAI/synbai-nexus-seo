/* SYNBAI Nexus · Results / Genomes enhancements.
 * Adds genome IDs, validation-gate verdicts, Validation equity sparklines and a
 * "passed only" filter to the Validation databank, plus the robustness verdict panel.
 * All values come from the run result produced by the engine.
 */
(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
.gx-toolbar{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;margin:10px 0 8px;font-size:12px;color:var(--muted,#b4acd9)}
.gx-toolbar label{display:flex;gap:7px;align-items:center;cursor:pointer;color:var(--text,#ffffff)}
.gx-toolbar b{color:var(--text,#ffffff)}
.gx-id{font-family:"JetBrains Mono",Consolas,monospace;font-size:11px;letter-spacing:.04em;color:var(--amber,#C9A7FF);white-space:nowrap}
.gx-gate{display:inline-block;padding:2px 7px;border-radius:6px;font-size:10px;font-weight:700;letter-spacing:.06em;font-family:Consolas,monospace}
.gx-gate.pass{background:#14F19522;color:var(--green,#14F195);border:1px solid #14F19555}
.gx-gate.fail{background:#FF5C8A18;color:var(--red,#FF5C8A);border:1px solid #FF5C8A55}
.gx-gate.na{color:var(--muted,#b4acd9);border:1px solid #4a3d86}
.gx-spark{display:block}
@keyframes gxTrIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
#candidateBankRows tr.gx-in{animation:gxTrIn .45s cubic-bezier(.2,.8,.2,1) both;animation-delay:var(--tri,0ms)}
#candidateBankRows tr{transition:background .18s,box-shadow .18s}
#candidateBankRows tr:hover{background:linear-gradient(90deg,rgba(153,69,255,.18),rgba(0,194,255,.07));box-shadow:inset 3px 0 0 #9945FF}
.gx-stats{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 4px}
.gx-stat{flex:1 1 130px;border:1px solid #3a2f6e;border-radius:10px;padding:8px 12px;background:linear-gradient(150deg,rgba(153,69,255,.16),rgba(18,13,46,.9));animation:gxTrIn .5s both;transition:border-color .2s,box-shadow .2s}
.gx-stat:hover{border-color:#9945FF;box-shadow:0 0 16px rgba(153,69,255,.3)}
.gx-stat small{display:block;font-size:9px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9)}
.gx-stat b{display:block;font-size:20px;font-weight:600;margin-top:2px;font-variant-numeric:tabular-nums;font-family:Consolas,monospace;color:#fff}
.gx-stat b.pos{color:#14F195}.gx-stat b.neg{color:#FF5C8A}
@media (prefers-reduced-motion:reduce){#candidateBankRows tr.gx-in,.gx-stat{animation:none}}
.gx-robust{margin-bottom:14px}
.gx-robust table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
.gx-robust td{padding:6px 6px;border-bottom:1px solid #2f2760;vertical-align:top}
.gx-robust td:first-child{width:58px}
.gx-robust .gx-val{color:var(--muted,#b4acd9);font-family:Consolas,monospace;font-size:11px}
.gx-verdict{font-size:16px;font-weight:700;margin:4px 0}
.gx-verdict.pass{color:var(--green,#14F195)} .gx-verdict.fail{color:var(--red,#FF5C8A)}
`;
  document.head.appendChild(style);

  const ui = {passedOnly: false};
  const escHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const fmtVal = v => Array.isArray(v) ? (v.length ? v.join('; ') : 'none') : typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : String(v ?? '—');

  function bankEntries() {
    try { return Array.isArray(candidateBankUi?.bank) ? candidateBankUi.bank : []; } catch (_) { return []; }
  }

  function spark(eq, delay = 0) {
    if (!Array.isArray(eq) || eq.length < 2) return '<span class="gx-gate na">—</span>';
    if (window.snGx) return `<span class="gx-spark-wrap" title="Validation cumulative return ${eq[eq.length - 1].toFixed(1)}%" style="display:block;width:110px">${window.snGx.sparkSvg(eq, 110, 28, {delay})}</span>`;
    const w = 96, h = 26, lo = Math.min(0, ...eq), hi = Math.max(0, ...eq), span = (hi - lo) || 1;
    const pts = eq.map((v, i) => `${(i / (eq.length - 1) * w).toFixed(1)},${(h - 2 - (v - lo) / span * (h - 4)).toFixed(1)}`).join(' ');
    const zero = (h - 2 - (0 - lo) / span * (h - 4)).toFixed(1);
    const color = eq[eq.length - 1] >= 0 ? 'var(--green,#14F195)' : 'var(--red,#FF5C8A)';
    return `<svg class="gx-spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Validation cumulative return ${eq[eq.length - 1].toFixed(1)}%"><line x1="0" y1="${zero}" x2="${w}" y2="${zero}" stroke="#4a3d86" stroke-dasharray="2 3"/><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.4"/></svg>`;
  }

  function gateBadge(c) {
    if (!c || typeof c.passed_all_validation_gates !== 'boolean') return '<span class="gx-gate na" title="Gate data is available for runs created with this version">—</span>';
    const failed = (c.validation_gates || []).filter(g => !g.passed).map(g => `${g.label}: ${fmtVal(g.value)} (threshold ${fmtVal(g.threshold)})`);
    return c.passed_all_validation_gates
      ? '<span class="gx-gate pass" title="Passed all Validation gates">PASS</span>'
      : `<span class="gx-gate fail" title="${escHtml(failed.join('\n'))}">FAIL</span>`;
  }

  function rankFromRow(tr) {
    const btn = tr.querySelector('button[onclick*="selectRunCandidate"]');
    const m = btn && /,\s*(\d+)\s*\)/.exec(btn.getAttribute('onclick') || '');
    return m ? Number(m[1]) : null;
  }

  function enhanceTable() {
    const body = document.getElementById('candidateBankRows');
    if (!body) return;
    const table = body.closest('table');
    const headRow = table?.querySelector('thead tr');
    if (headRow && !headRow.querySelector('.gx-h') && headRow.children[1]) {
      headRow.children[1].insertAdjacentHTML('afterend', '<th class="gx-h">Genome</th><th class="gx-h">Gates</th><th class="gx-h">Validation curve</th>');
    }
    const entries = bankEntries();
    const byRank = new Map(entries.map(c => [Number(c.rank), c]));
    for (const tr of body.querySelectorAll('tr')) {
      if (tr.querySelector('.gx-c') || !tr.children[1]) continue;
      const c = byRank.get(rankFromRow(tr));
      const idx = [...body.children].indexOf(tr);
      tr.style.setProperty('--tri', `${Math.min(idx, 20) * 35}ms`); tr.classList.add('gx-in');
      tr.children[1].insertAdjacentHTML('afterend',
        `<td class="gx-c"><span class="gx-id">${escHtml(c?.genome_id || '—')}</span></td><td class="gx-c">${gateBadge(c)}</td><td class="gx-c">${spark(window.snGx ? window.snGx.stitchEquity(c?.is_equity, c?.oos_equity) : c?.oos_equity, Math.min(idx, 20) * 35 + 150)}</td>`);
      tr.dataset.gxPassed = c && c.passed_all_validation_gates === true ? '1' : '0';
    }
    applyFilter();
    ensureToolbar(table, entries);
  }

  function applyFilter() {
    const body = document.getElementById('candidateBankRows');
    if (!body) return;
    for (const tr of body.querySelectorAll('tr')) tr.style.display = ui.passedOnly && tr.dataset.gxPassed !== '1' ? 'none' : '';
  }

  function ensureToolbar(table, entries) {
    const wrap = table?.closest('.table-wrap');
    if (!wrap) return;
    const withGates = entries.filter(c => typeof c.passed_all_validation_gates === 'boolean');
    const passed = withGates.filter(c => c.passed_all_validation_gates).length;
    let bar = wrap.previousElementSibling?.classList.contains('gx-toolbar') ? wrap.previousElementSibling : null;
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'gx-toolbar';
      wrap.before(bar);
    }
    bar.innerHTML = withGates.length
      ? `<span><b>${passed}</b> of <b>${withGates.length}</b> databank systems passed the Validation gates</span><label><input type="checkbox" id="gxPassedOnly" ${ui.passedOnly ? 'checked' : ''}> Show only systems that passed</label><span>Hover FAIL to see which gate failed.</span>`
      : '<span>This run was created before validation gates existed; re-run it to see gate verdicts.</span>';
    bar.querySelector('#gxPassedOnly')?.addEventListener('change', ev => { ui.passedOnly = ev.target.checked; applyFilter(); });
    statsStrip(bar, entries);
  }

  // Count-up summary tiles built only from the databank values the run returned.
  function statsStrip(bar, entries) {
    const gx = window.snGx;
    if (!gx || !entries.length) return;
    const sig = entries.map(c => c.genome_id).join('|');
    let strip = bar.previousElementSibling?.classList.contains('gx-stats') ? bar.previousElementSibling : null;
    if (strip && strip.dataset.sig === sig) return;   // keep the tiles (and their animation) stable across re-renders
    strip?.remove();
    const rets = entries.map(c => Number(c.oos_metrics?.net_return_pct)).filter(isFinite);
    const dds = entries.map(c => Math.abs(Number(c.oos_metrics?.max_drawdown_pct))).filter(isFinite);
    const posN = rets.filter(v => v > 0).length;
    const best = rets.length ? Math.max(...rets) : null;
    const tile = (label, html, cls, i) => `<div class="gx-stat" style="animation-delay:${i * 80}ms"><small>${label}</small><b class="${cls || ''}">${html}</b></div>`;
    strip = document.createElement('div');
    strip.className = 'gx-stats'; strip.dataset.sig = sig;
    strip.innerHTML = tile('Genomes in databank', gx.cu(entries.length, {dec: 0}), '', 0)
      + tile('Best Validation return', best === null ? '—' : gx.cu(best, {dec: 1, suf: '%', plus: true}), best > 0 ? 'pos' : 'neg', 1)
      + tile('Net positive', rets.length ? `${gx.cu(posN, {dec: 0})} / ${rets.length}` : '—', '', 2)
      + tile('Lowest drawdown', dds.length ? gx.cu(Math.min(...dds), {dec: 2, suf: '%'}) : '—', '', 3);
    bar.before(strip);
    gx.runCountUps(strip);
  }

  function robustnessPanel(r) {
    const host = document.getElementById('resultSummary');
    if (!host) return;
    host.querySelector('#gxRobust')?.remove();
    // Prefer the full genome workspace (charts + positives/failing); the plain gate table is the fallback.
    if (window.snGenomeDetail && r?.selected_strategy) { window.snGenomeDetail.render(r); return; }
    const rb = r?.robustness;
    if (!rb || !Array.isArray(rb.checks)) return;
    const vs = r.validation_summary || {};
    const rank = r.candidate_rank || 1;
    const sel = r.selected_strategy || {};
    const rows = rb.checks.map(c => `<tr><td><span class="gx-gate ${c.passed ? 'pass' : 'fail'}">${c.passed ? 'PASS' : 'FAIL'}</span></td><td>${escHtml(c.label)}<div class="gx-val">${escHtml(fmtVal(c.value))} · threshold ${escHtml(fmtVal(c.threshold))}</div></td></tr>`).join('');
    const card = document.createElement('article');
    card.className = 'card gx-robust';
    card.id = 'gxRobust';
    card.innerHTML = `<div class="card-head"><span>Validation gates · databank rank #${Number(rank)}</span><span class="badge">${escHtml(sel.family || '')}</span></div>
      <div class="gx-verdict ${rb.passed ? 'pass' : 'fail'}">${rb.passed ? 'Passed every validation gate' : 'Did not pass every validation gate'}</div>
      ${vs.bank_size ? `<div class="hint">${Number(vs.bank_passed_all_validation_gates || 0)} of ${Number(vs.bank_size)} databank systems passed the Validation gates${vs.prop_rule_rejected_candidates ? ` · ${Number(vs.prop_rule_rejected_candidates)} excluded by prop rules` : ''}.</div>` : ''}
      <table>${rows}</table>
      <div class="footer-note">${escHtml(rb.note || 'Gates use historical simulations only.')}</div>`;
    host.prepend(card);
  }

  // Wrap the existing renderers (global function bindings) so enhancements re-apply after every render.
  try {
    const origRender = renderResult;
    renderResult = function (r) { const out = origRender.apply(this, arguments); try { robustnessPanel(r); enhanceTable(); } catch (e) { console.warn('Results enhancements skipped', e); } return out; };
  } catch (e) { console.warn('renderResult not found', e); }
  try {
    const origTable = renderCandidateBankTable;
    renderCandidateBankTable = function () { const out = origTable.apply(this, arguments); try { enhanceTable(); } catch (e) { console.warn('Databank enhancements skipped', e); } return out; };
  } catch (e) { console.warn('renderCandidateBankTable not found', e); }

  window.snResultsGenomes = {enhanceTable, robustnessPanel};
})();
