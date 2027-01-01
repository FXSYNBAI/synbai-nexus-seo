/* SYNBAI Nexus · Home dashboard.
 * Real data only: completed runs, their databanks, validation verdicts and archived strategies.
 */
(() => {
  'use strict';
  const view = document.getElementById('view-overview');
  if (!view) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const pct = (v, d = 2) => (v === null || v === undefined || !isFinite(v)) ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(d)}%`;
  const MAX_RUNS = 6;

  const style = document.createElement('style');
  style.textContent = `
#hmDash{display:grid;gap:14px;margin:14px 0 18px;font-family:"JetBrains Mono",Consolas,ui-monospace,monospace}
#hmDash .hm-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
#hmDash .hm-kpi{border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236;padding:12px 14px}
#hmDash .hm-kpi small{display:block;font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9)}
#hmDash .hm-kpi b{display:block;font-size:30px;font-weight:500;margin-top:4px;color:var(--amber,#C9A7FF);font-variant-numeric:tabular-nums}
#hmDash .hm-kpi span{font-size:11px;color:var(--muted,#b4acd9)}
#hmDash .hm-cols{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:14px}
@media(max-width:1100px){#hmDash .hm-cols{grid-template-columns:1fr}}
#hmDash .hm-panel{border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236;padding:12px 14px}
#hmDash .hm-label{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9);margin:0 0 8px;display:flex;justify-content:space-between;gap:8px}
#hmDash .hm-row{display:grid;grid-template-columns:minmax(0,1fr) 140px 74px;gap:10px;align-items:center;width:100%;padding:8px 6px;border:0;border-bottom:1px dashed #2f2760;background:transparent;color:var(--text,#ffffff);font:inherit;font-size:11px;text-align:left;cursor:pointer;border-radius:6px}
#hmDash .hm-row:hover{background:rgba(153,69,255,.14)}
#hmDash .hm-row small{display:block;color:var(--muted,#b4acd9);font-size:10px;margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#hmDash .hm-ret{text-align:right;font-variant-numeric:tabular-nums}
#hmDash .pos{color:var(--green,#14F195)} #hmDash .neg{color:var(--red,#FF5C8A)}
#hmDash .hm-tag{display:inline-block;font-size:9px;padding:1px 5px;border-radius:4px;margin-left:6px;vertical-align:middle;border:1px solid #4a3d86;color:var(--muted,#b4acd9)}
#hmDash .hm-tag.pass{color:var(--green,#14F195);border-color:#14F19555} #hmDash .hm-tag.fail{color:var(--red,#FF5C8A);border-color:#FF5C8A55}
#hmDash .hm-actions{display:flex;flex-wrap:wrap;gap:8px}
#hmDash .hm-empty{font-size:11px;color:var(--muted,#b4acd9);padding:10px 4px}
`;
  document.head.appendChild(style);

  const dash = document.createElement('div');
  dash.id = 'hmDash';
  dash.innerHTML = '<div class="hm-empty">Loading your research…</div>';
  const anchor = view.querySelector('.grid.stats') || view.querySelector('.title-row');
  anchor?.after(dash);

  function spark(eq, w = 140, h = 26) {
    if (!Array.isArray(eq) || eq.length < 2) return '';
    const lo = Math.min(0, ...eq), hi = Math.max(0, ...eq), span = (hi - lo) || 1;
    const pts = eq.map((v, i) => `${(i / (eq.length - 1) * w).toFixed(1)},${(h - 2 - (v - lo) / span * (h - 4)).toFixed(1)}`).join(' ');
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${eq[eq.length - 1] >= 0 ? 'var(--green,#14F195)' : 'var(--red,#FF5C8A)'}" stroke-width="1.3"/></svg>`;
  }

  let loading = false;
  async function load() {
    if (loading || typeof api !== 'function') return;
    loading = true;
    try {
      const runs = (await api('/api/runs')).items || [];
      const completed = runs.filter(r => r.status === 'completed');
      let archived = 0;
      try { archived = ((await api('/api/strategies')).items || []).length; } catch (_) {}
      const details = [];
      for (const r of completed.slice(0, MAX_RUNS)) {
        try { details.push(await api(`/api/runs/${encodeURIComponent(r.id)}`)); } catch (_) {}
      }
      render(runs, completed, details.filter(d => d && d.status === 'completed'), archived);
    } catch (e) {
      dash.innerHTML = `<div class="hm-empty">Could not load research summary: ${esc(e.message)}</div>`;
    } finally { loading = false; }
  }

  function render(runs, completed, details, archived) {
    const genomes = details.flatMap(d => (d.candidate_leaderboard_oos || []).map(c => ({...c, run: d})));
    const withGates = genomes.filter(g => typeof g.passed_oos_gates === 'boolean');
    const passedSel = details.filter(d => d.robustness?.passed).length;
    const active = runs.filter(r => ['queued', 'running', 'paused'].includes(r.status));
    const top = genomes.filter(g => g.passed_oos_gates !== false)
      .sort((a, b) => Number(b.oos_metrics?.net_return_pct ?? -1e9) - Number(a.oos_metrics?.net_return_pct ?? -1e9)).slice(0, 6);

    // The legacy "Completed runs" stat counted every run (failed/cancelled too); keep it truthful.
    const legacyCount = document.getElementById('runCount');
    if (legacyCount) legacyCount.textContent = completed.length;
    const kpi = (label, value, sub) => `<div class="hm-kpi"><small>${label}</small><b>${value}</b><span>${sub}</span></div>`;
    const runRows = details.length ? details.map(d => {
      const sel = d.selected_strategy || {}, m = d.oos_metrics || {}, best = (d.candidate_leaderboard_oos || [])[0] || {};
      const verdict = d.robustness ? `<span class="hm-tag ${d.robustness.passed ? 'pass' : 'fail'}">${d.robustness.passed ? 'PASSED' : 'NOT PASSED'}</span>` : '';
      return `<button type="button" class="hm-row" data-run="${esc(d.run_id)}"><span>${esc(sel.family || '—')}${verdict}<small>${esc(d.dataset?.symbols?.[0] || '')} ${esc(d.dataset?.timeframe || '')} · ${esc((d.created_at_utc || '').replace('T', ' ').slice(0, 16))} UTC · ${Number(d.run?.candidate_count || 0).toLocaleString()} candidates</small></span><span>${spark(best.oos_equity)}</span><span class="hm-ret ${m.net_return_pct > 0 ? 'pos' : 'neg'}">${pct(m.net_return_pct, 1)}</span></button>`;
    }).join('') : '<div class="hm-empty">No completed runs yet. Start a search to build your first databank.</div>';
    const topRows = top.length ? top.map(g => `<button type="button" class="hm-row" data-run="${esc(g.run.run_id)}" data-rank="${Number(g.rank)}"><span>${esc(g.genome_id || '—')}<small>${esc(g.strategy?.family || '')} · rank #${Number(g.rank)} · PF ${Number(g.oos_metrics?.profit_factor ?? NaN).toFixed(2)}</small></span><span>${spark(g.oos_equity)}</span><span class="hm-ret ${g.oos_metrics?.net_return_pct > 0 ? 'pos' : 'neg'}">${pct(g.oos_metrics?.net_return_pct, 1)}</span></button>`).join('')
      : '<div class="hm-empty">Genomes appear here after your first completed run.</div>';

    dash.innerHTML = `
      <div class="hm-kpis">
        ${kpi('Completed runs', completed.length.toLocaleString(), active.length ? `${active.length} active now` : 'no run active')}
        ${kpi('Genomes in recent databanks', genomes.length.toLocaleString(), `last ${details.length} runs`)}
        ${kpi('Passed OOS gates', withGates.length ? `${withGates.filter(g => g.passed_oos_gates).length}` : '—', withGates.length ? `of ${withGates.length} with gate data` : 'run a new search for gate data')}
        ${kpi('Selected systems passed', details.length ? `${passedSel} / ${details.length}` : '—', 'all OOS, Monte Carlo and WFO gates')}
        ${kpi('Archived strategies', archived.toLocaleString(), 'ready for Code Export')}
      </div>
      <div class="hm-cols">
        <section class="hm-panel"><p class="hm-label"><span>Recent runs</span><span>OOS return of selected system</span></p>${runRows}</section>
        <section class="hm-panel"><p class="hm-label"><span>Top genomes · recent runs</span><span>OOS net return</span></p>${topRows}
          <div class="hm-actions" style="margin-top:12px">
            <button class="button primary" type="button" data-hm="new">NEW TEST</button>
            ${active.length ? '<button class="button secondary" type="button" data-hm="live">OPEN LIVE RUN</button>' : ''}
            <button class="button secondary" type="button" data-hm="results">ALL RESULTS</button>
          </div></section>
      </div>
      <div class="hm-empty" style="padding:0">Historical simulations only. OOS was used for ranking; confirm finalists on fresh forward data.</div>`;
  }

  dash.addEventListener('click', async ev => {
    const a = ev.target.closest('[data-hm]');
    if (a && typeof goto === 'function') { goto({new: 'builder', live: 'live', results: 'results'}[a.dataset.hm]); return; }
    const row = ev.target.closest('.hm-row[data-run]');
    if (!row) return;
    try {
      if (typeof goto === 'function') goto('results');
      const rank = row.dataset.rank;
      if (rank && rank !== '1') {
        const report = await api(`/api/runs/${encodeURIComponent(row.dataset.run)}/candidates/${encodeURIComponent(rank)}`);
        report.run_id = report.run_id || row.dataset.run;
        if (typeof selectedRun !== 'undefined') try { selectedRun = row.dataset.run; } catch (_) {}
        renderResult(report);
      } else if (typeof showRun === 'function') await showRun(row.dataset.run);
    } catch (e) { if (typeof toast === 'function') toast(e.message); }
  });

  document.querySelector('#rail [data-view="overview"]')?.addEventListener('click', () => setTimeout(load, 0));
  // loadRuns() runs after sign-in and after every completed run; refresh the dashboard with it.
  try {
    const origLoadRuns = loadRuns;
    loadRuns = async function () { const out = await origLoadRuns.apply(this, arguments); load(); return out; };
  } catch (_) {}
  load();
  window.snHome = {load};
})();
