/* Explicit frozen finalist and three independent reporting windows. */
(() => {
  'use strict';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const number = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(2) + '%';
  function metric(label, values) {
    return `<article class="card"><h3>${label}</h3><div>Net return <b>${number(values?.net_return_pct)}</b></div><div>Max drawdown <b>${number(values?.max_drawdown_pct)}</b></div><div>Completed trades <b>${values?.trades == null ? '—' : escape(values.trades)}</b></div></article>`;
  }
  function curve(daily) {
    if (!Array.isArray(daily) || !daily.length) return '';
    let equity = 1;
    const values = [0, ...daily.map(row => { equity *= 1 + Number(row.return); return (equity - 1) * 100; })];
    const min = Math.min(0, ...values), max = Math.max(0, ...values), span = max - min || 1;
    const points = values.map((v, i) => `${(8 + i / Math.max(1, values.length - 1) * 584).toFixed(2)},${(130 - (v-min)/span*120).toFixed(2)}`).join(' ');
    return `<p>Final Holdout equity · ${escape(daily[0].date)} → ${escape(daily[daily.length-1].date)} · independent starting capital</p><svg viewBox="0 0 600 145" role="img" aria-label="Frozen Final Holdout cumulative return" style="width:100%;max-height:200px"><polyline points="${points}" fill="none" stroke="var(--green,#65e6b5)" stroke-width="2"/></svg><p>${number(min)} to ${number(max)}</p>`;
  }
  function render(report) {
    const host = document.getElementById('resultSummary');
    if (!host || !report?.selected_strategy) return;
    host.querySelector('#finalHoldoutPanel')?.remove();
    const panel = document.createElement('section'); panel.id = 'finalHoldoutPanel'; panel.className = 'card';
    const state = report.final_holdout || {status:'not_evaluated'};
    const bank = report.candidate_leaderboard_oos || [];
    const rank = Number(report.candidate_rank) || 1;
    const row = bank[rank - 1];
    const eligible = row?.passed_all_validation_gates === true && report.run?.minimum_is_trades_met !== false && report.run?.engine_version === '0.2.2.1-checkpoint3';
    const matching = state.matches_candidate !== false;
    let message = 'Final Holdout is reserved. Freeze this candidate to evaluate it once. The same dataset cannot be evaluated again for another finalist.';
    if (state.status === 'completed') message = matching ? 'Frozen Final Holdout result. Reopening this report reuses the saved evaluation.' : 'A different candidate is already frozen for this run. Open that candidate to view its saved Final Holdout.';
    if (state.status === 'evaluating') message = 'The finalist is frozen and evaluation is in progress. Refresh the report to check its status.';
    if (state.status === 'failed') message = 'The reserved attempt failed and stays locked. ' + (state.error || '');
    if (state.status === 'legacy_exposed' || report.run?.engine_version !== '0.2.2.1-checkpoint3') message = 'This report predates the repaired engine or its holdout was already exposed. Start a corrected research run with fresh data.';
    panel.innerHTML = `<h2>IS · Validation · Final Holdout</h2><p>IS drives discovery. Validation ranks candidates. Retrospective stability folds reuse development data and are not independent walk-forward evidence.</p><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px">${metric('IS',report.is_metrics)}${metric('Validation',report.validation_metrics || report.oos_metrics)}${metric('Final Holdout',matching ? report.final_holdout_metrics : null)}</div><p data-holdout-status>${escape(message)}</p>${curve(matching ? report.final_holdout_daily_returns : [])}`;
    if (state.status === 'not_evaluated' && eligible && row?.genome_id) {
      const button = document.createElement('button'); button.className = 'button primary';
      button.textContent = `Freeze candidate #${rank} and evaluate Final Holdout once`;
      button.addEventListener('click', async () => {
        button.disabled = true;
        const status = panel.querySelector('[data-holdout-status]');
        status.textContent = 'Freezing finalist and evaluating the reserved data…';
        try {
          await api('/api/runs/' + encodeURIComponent(report.run_id) + '/final-holdout', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({rank,genome_id:row.genome_id})});
          const updated = await api('/api/runs/' + encodeURIComponent(report.run_id) + '/candidates/' + rank);
          renderResult(updated);
        } catch (error) {
          status.textContent = error.message;
          button.disabled = false;
        }
      });
      panel.appendChild(button);
    } else if (state.status === 'not_evaluated' && !eligible) {
      const text = document.createElement('p'); text.textContent = 'Only a candidate passing all development validation gates can be frozen.'; panel.appendChild(text);
    }
    host.prepend(panel);
  }
  const isSplit = document.getElementById('isSplit');
  const holdoutSplit = document.getElementById('finalHoldoutSplit');
  function updateSplits() {
    if (!isSplit || !holdoutSplit) return;
    const holdout = Math.min(30, Math.max(10, Number(holdoutSplit.value) || 15));
    isSplit.max = String(90 - holdout);
    if (Number(isSplit.value) > Number(isSplit.max)) isSplit.value = isSplit.max;
    const label = document.getElementById('validationSplitLabel');
    if (label) label.textContent = `Validation: ${(100 - Number(isSplit.value) - holdout).toFixed(0)}%`;
  }
  isSplit?.addEventListener('input', updateSplits);
  holdoutSplit?.addEventListener('input', updateSplits);
  updateSplits();
  const previousRequest = window.runRequest;
  if (typeof previousRequest === 'function') window.runRequest = function() {
    updateSplits();
    const request = previousRequest.apply(this, arguments);
    request.final_holdout_fraction = Number(holdoutSplit?.value || 15) / 100;
    return request;
  };
  const previous = window.renderResult;
  if (typeof previous === 'function') window.renderResult = function(report) { const result = previous.apply(this, arguments); render(report); return result; };
  window.snFinalHoldout = {render};
})();
