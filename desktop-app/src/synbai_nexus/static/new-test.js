/* SYNBAI Nexus · New Test quick setup.
 * A compact front panel for the existing strategy builder. It only mirrors the builder's own
 * controls (#datasetSelect, #signalTimeframe, #strategyPreset, #sessionChips, #riskPerTradePct,
 * #challengePreset, ...) so runRequest() and the engine contract stay unchanged.
 */
(() => {
  'use strict';
  const view = document.getElementById('view-builder');
  if (!view) return;
  const $id = id => document.getElementById(id);

  const style = document.createElement('style');
  style.textContent = `
#ntQuick{display:grid;grid-template-columns:minmax(0,1fr) 330px;gap:14px;margin:14px 0 18px;font-family:"JetBrains Mono",Consolas,ui-monospace,monospace}
@media(max-width:1150px){#ntQuick{grid-template-columns:1fr}}
#ntQuick .nt-panel{border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236;padding:14px}
#ntQuick .nt-label{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9);margin:0 0 8px;display:flex;justify-content:space-between;gap:8px}
#ntQuick .nt-sec{margin-bottom:16px}
#ntQuick .nt-markets{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:8px}
#ntQuick .nt-market{min-height:128px;display:flex;flex-direction:column;justify-content:space-between;position:relative}
#ntQuick .nt-market .nt-market-state{font-size:9px;letter-spacing:.07em;color:#8d9aad}
#ntQuick .nt-market.on .nt-market-state{color:#5ce1b0}
#ntQuick .nt-market.nt-import{opacity:.65;background:transparent;border-style:dashed}
#ntQuick .nt-market:focus-visible{outline:2px solid #5ce1b0;outline-offset:3px}
#ntQuick .nt-market-history{margin-top:10px;font-size:11px;color:var(--muted,#b4acd9)}
#ntQuick .nt-market-history select{margin:6px 0 0;width:100%;padding:8px;color:var(--text,#fff);background:#1b1640;border:1px solid #4a3d86;border-radius:6px}
#ntQuick .nt-card{border:1px solid #2f2760;background:#1b1640;border-radius:10px;padding:10px;text-align:left;color:var(--text,#ffffff);font:inherit;cursor:pointer;transition:border-color .15s,background .15s}
#ntQuick .nt-card:hover{border-color:#3a4a43}
#ntQuick .nt-card.on{border-color:var(--amber,#C9A7FF);background:rgba(20,241,149,.08);box-shadow:0 0 0 1px #14F19533 inset}
#ntQuick .nt-card b{display:block;font-size:15px}
#ntQuick .nt-card span{display:block;font-size:10px;color:var(--muted,#b4acd9);margin-top:3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#ntQuick .nt-tfs{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
@media(max-width:700px){#ntQuick .nt-tfs{grid-template-columns:repeat(3,minmax(0,1fr))}}
#ntQuick .nt-tf{height:92px;display:flex;flex-direction:column;justify-content:space-between}
#ntQuick .nt-tf b{font-size:32px;font-weight:600;letter-spacing:.02em;color:#3d4a45;transition:color .15s}
#ntQuick .nt-tf.on b{color:var(--amber,#C9A7FF)}
#ntQuick .nt-chips{display:flex;flex-wrap:wrap;gap:6px}
#ntQuick .nt-chip{border:1px solid #4a3d86;background:transparent;color:var(--text,#ffffff);border-radius:7px;padding:6px 11px;font:inherit;font-size:11px;cursor:pointer}
#ntQuick .nt-chip.on{border-color:var(--amber,#C9A7FF);color:var(--amber,#C9A7FF);background:rgba(20,241,149,.1)}
#ntQuick .nt-row{display:grid;grid-template-columns:110px minmax(0,1fr);gap:16px;align-items:center}
#ntQuick .nt-check{display:flex;gap:7px;align-items:center;font-size:11px;color:var(--text,#ffffff);cursor:pointer}
#ntQuick .nt-checks{display:flex;flex-wrap:wrap;gap:8px 18px;margin-top:10px}
#ntQuick .nt-field{display:grid;grid-template-columns:minmax(0,1fr) 110px;gap:8px;align-items:center;font-size:11px;margin-bottom:8px}
#ntQuick .nt-field input,#ntQuick .nt-field select{width:100%;background:#1b1640;border:1px solid #4a3d86;border-radius:7px;color:var(--text,#ffffff);padding:6px 8px;font:inherit;font-size:12px}
#ntQuick .nt-field select{grid-column:1/-1}
#ntQuick .nt-sum{font-size:11px;border-top:1px dashed #2f2760;margin-top:10px;padding-top:10px}
#ntQuick .nt-sum div{display:flex;justify-content:space-between;gap:10px;padding:3px 0}
#ntQuick .nt-sum span:first-child{color:var(--muted,#b4acd9)}
#ntQuick .nt-sum span:last-child{text-align:right}
#ntQuick .nt-go{width:100%;margin-top:14px;padding:14px;border:0;border-radius:10px;background:linear-gradient(180deg,#f6d27f,#e2ad48);color:#1a1405;font:inherit;font-weight:800;letter-spacing:.08em;font-size:13px;cursor:pointer}
#ntQuick .nt-go:disabled{opacity:.45;cursor:not-allowed}
#ntQuick .nt-warn{font-size:11px;color:var(--red,#FF5C8A);margin-top:8px}
#ntQuick .nt-note{font-size:10px;color:var(--muted,#b4acd9);margin-top:8px}
`;
  document.head.appendChild(style);

  const box = document.createElement('div');
  box.id = 'ntQuick';
  box.innerHTML = `
    <section class="nt-panel">
      <div class="nt-sec"><p class="nt-label"><span>01 · Market</span><span>select a symbol · M1 source history</span></p><div class="nt-markets" id="ntMarkets" role="group" aria-label="Market symbols"></div><div id="ntMarketHistory" class="nt-market-history"></div></div>
      <div class="nt-sec"><p class="nt-label"><span>02 · Timeframe</span><span>strategy bars built from M1</span></p><div class="nt-tfs" id="ntTfs"></div></div>
      <div class="nt-sec"><p class="nt-label"><span>03 · What to search</span></p><div class="nt-chips" id="ntModes"></div><div class="nt-chips" id="ntTemplates" style="margin-top:8px"></div><div class="nt-warn" id="ntModeWarn"></div></div>
      <div class="nt-sec" style="margin-bottom:0"><p class="nt-label"><span>04 · Trading hours</span><span>union of selected windows</span></p>
        <div class="nt-row"><svg id="ntClock" viewBox="0 0 100 100" width="110" height="110" aria-hidden="true"></svg><div><div class="nt-chips" id="ntSessions"></div><div class="nt-checks" id="ntChecks"></div></div></div></div>
    </section>
    <aside class="nt-panel">
      <p class="nt-label"><span>Size and limits</span><span>simulation</span></p>
      <div class="nt-field"><span>Risk per trade %</span><input id="ntRisk" type="number" min="0.1" max="2" step="0.1"></div>
      <div class="nt-field"><span>Account balance</span><input id="ntBalance" type="number" min="100" step="100"></div>
      <div class="nt-field"><span>Prop rule preset</span><span></span><select id="ntProp"></select></div>
      <div class="nt-sum" id="ntSummary"></div>
      <button class="nt-go" type="button" id="ntGo">START SEARCH →</button>
      <div class="nt-warn" id="ntGoWarn"></div>
      <div class="nt-note">Runs locally on historical data. No orders are placed and results are not trading signals. Advanced settings stay available below.</div>
    </aside>`;
  const titleRow = view.querySelector('.title-row');
  (titleRow || view.firstElementChild)?.after(box);

  const TF_NOTE = {M1: 'Scalp', M5: 'High frequency', M15: 'Intraday', M30: 'Day trade', H1: 'Swing', H4: 'Position'};
  const SESSION_LABEL = {all: 'All hours', london: 'London 07–16', new_york: 'New York 08–17', asia: 'Asia 09–18'};
  const SESSION_ARC = {london: [7, 16, '#00C2FF'], new_york: [13, 22, '#14F195'], asia: [0, 9, '#9945FF']};  // UTC-ish for display only

  const set = (el, value, evt = 'change') => { if (!el) return; el.value = value; el.dispatchEvent(new Event(evt, {bubbles: true})); };
  const escHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  function familiesSelected() { return document.querySelectorAll('.custom-family:checked').length; }

  function renderMarkets() {
    const sel = $id('datasetSelect');
    const opts = sel ? [...sel.options].filter(o => o.value) : [];
    const markets = new Map();
    for (const option of opts) {
      // Imported filenames begin with a random prefix; use the API's symbol
      // label instead, otherwise all imported data appears under that prefix.
      const symbol = (option.textContent || '').split('·')[0].trim() || option.value.split('_')[0];
      if (!markets.has(symbol)) markets.set(symbol, []);
      markets.get(symbol).push(option);
    }
    const names = {EURUSD:'Euro / US Dollar',GBPUSD:'Pound / US Dollar',USDJPY:'US Dollar / Yen',USDCHF:'US Dollar / Swiss Franc',USDCAD:'US Dollar / Canadian Dollar',AUDUSD:'Australian Dollar / US Dollar',NZDUSD:'New Zealand Dollar / US Dollar',XAUUSD:'Gold / US Dollar'};
    const selected = opts.find(o => o.value === sel?.value);
    const activeSymbol = selected ? (selected.textContent || '').split('·')[0].trim() : '';
    const symbols = [...new Set([...Object.keys(names), ...markets.keys()])];
    $id('ntMarkets').innerHTML = symbols.map(symbol => {
      const histories = markets.get(symbol) || [];
      const active = symbol === activeSymbol;
      const chosen = histories.find(o => o.value === sel?.value) || histories[0];
      return `<button type="button" class="nt-card nt-market ${active?'on':''} ${chosen?'':'nt-import'}" aria-pressed="${active}" ${chosen?`data-ds="${escHtml(chosen.value)}"`:`data-import-symbol="${escHtml(symbol)}"`}><span class="nt-market-state">${chosen?'M1 OHLC · '+histories.length+' HISTORY':'IMPORT M1 HISTORY'}</span><div><b>${escHtml(symbol)}</b><span>${escHtml(names[symbol] || 'Imported market')}</span></div></button>`;
    }).join('');
    const histories = markets.get(activeSymbol) || [];
    $id('ntMarketHistory').innerHTML = histories.length > 1
      ? `<label>Source history for ${escHtml(activeSymbol)}<select id="ntHistorySelect">${histories.map(o=>`<option value="${escHtml(o.value)}" ${o.value===sel.value?'selected':''}>${escHtml(o.textContent)}</option>`).join('')}</select></label>`
      : selected ? escHtml(selected.textContent || selected.value) : 'Choose a market with M1 history, or import a CSV in Data.';
  }

  function renderTfs() {
    const sel = $id('signalTimeframe');
    const tfs = sel ? [...sel.options].map(o => o.value) : [];
    $id('ntTfs').innerHTML = tfs.map(tf => `<button type="button" class="nt-card nt-tf ${tf === sel.value ? 'on' : ''}" data-tf="${tf}"><span>${TF_NOTE[tf] || ''}</span><b>${tf}</b></button>`).join('');
  }

  function renderModes() {
    const sel = $id('strategyPreset');
    if (!sel) return;
    const v = sel.value;
    const mode = v === 'xauusd_auto' ? 'auto' : v === 'custom' ? 'custom' : v === 'modular_gp' ? 'modular_gp' : 'template';
    $id('ntModes').innerHTML = [['auto', 'Automatic scan · 5 compatible families'], ['modular_gp', 'Modular GP · multi-block evolution'], ['template', 'Start from a template'], ['custom', `Custom families${mode === 'custom' ? ` · ${familiesSelected()} selected` : ''}`]]
      .map(([k, l]) => `<button type="button" class="nt-chip ${k === mode ? 'on' : ''}" data-mode="${k}">${escHtml(l)}</button>`).join('');
    const tpls = [...sel.options].filter(o => o.value.startsWith('tpl_'));
    if (mode === 'template') {
      $id('ntTemplates').innerHTML = tpls.map(o => `<button type="button" class="nt-chip ${o.value === v ? 'on' : ''}" data-tpl="${o.value}">${escHtml(o.textContent)}</button>`).join('');
    } else if (mode === 'custom') {
      const boxes = [...document.querySelectorAll('.custom-family')];
      $id('ntTemplates').innerHTML = boxes.length
        ? boxes.map(cb => `<button type="button" class="nt-chip ${cb.checked ? 'on' : ''}" data-fam="${escHtml(cb.value)}">${escHtml(cb.value)}</button>`).join('')
        : '<div class="nt-note">Loading families…</div>';
    } else if (mode === 'modular_gp') {
      const boxes = [...document.querySelectorAll('.modular-entry-block')];
      $id('ntTemplates').innerHTML = boxes.length
        ? `<div class="nt-note">${boxes.filter(b => b.checked).length} of ${boxes.length} entry blocks enabled · edit below in 06 · Building blocks.</div>`
        : '<div class="nt-note">Loading building blocks…</div>';
    } else {
      $id('ntTemplates').innerHTML = '';
    }
    $id('ntModeWarn').textContent = mode === 'custom' && !familiesSelected() ? 'Pick at least one family above, or choose Automatic scan.' : '';
  }

  function renderSessions() {
    const value = ($id('sessionFilter')?.value || 'all');
    const on = new Set(value.split(','));
    $id('ntSessions').innerHTML = Object.entries(SESSION_LABEL).map(([k, l]) => `<button type="button" class="nt-chip ${on.has(k) ? 'on' : ''}" data-s="${k}">${l}</button>`).join('');
    const checks = [['skipFriday', 'Skip Friday entries'], ['skipMondayOpen', 'Skip Monday open'], ['weekendOff', 'Flat over the weekend']];
    $id('ntChecks').innerHTML = checks.filter(([id]) => $id(id)).map(([id, l]) => `<label class="nt-check"><input type="checkbox" data-mirror="${id}" ${$id(id).checked ? 'checked' : ''}> ${l}</label>`).join('');
    // 24h clock: highlighted arcs for the selected windows (indicative local session hours).
    const cx = 50, cy = 50, r = 40, a = h => (h / 24) * 2 * Math.PI - Math.PI / 2;
    const arc = (h0, h1) => { const x0 = cx + r * Math.cos(a(h0)), y0 = cy + r * Math.sin(a(h0)), x1 = cx + r * Math.cos(a(h1)), y1 = cy + r * Math.sin(a(h1)); return `M${x0.toFixed(1)} ${y0.toFixed(1)} A${r} ${r} 0 ${h1 - h0 > 12 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`; };
    let svg = `<circle cx="50" cy="50" r="${r}" fill="none" stroke="#2f2760" stroke-width="7"/>`;
    const all = on.has('all');
    for (const [k, [h0, h1, c]] of Object.entries(SESSION_ARC)) if (all || on.has(k)) svg += `<path d="${arc(h0, h1)}" fill="none" stroke="${all ? '#14F195' : c}" stroke-width="7" opacity="${all ? .55 : .9}"/>`;
    for (let h = 0; h < 24; h += 6) svg += `<text x="${(cx + 28 * Math.cos(a(h))).toFixed(1)}" y="${(cy + 28 * Math.sin(a(h)) + 3).toFixed(1)}" text-anchor="middle" font-size="8" fill="#9d95c8">${String(h).padStart(2, '0')}</text>`;
    svg += `<text x="50" y="53" text-anchor="middle" font-size="9" fill="#ffffff">${all ? '24H' : on.size + ' WIN'}</text>`;
    $id('ntClock').innerHTML = svg;
  }

  function renderRisk() {
    const risk = $id('riskPerTradePct'), bal = $id('accountBalance'), prop = $id('challengePreset');
    if (risk && document.activeElement !== $id('ntRisk')) $id('ntRisk').value = risk.value;
    if (bal && document.activeElement !== $id('ntBalance')) $id('ntBalance').value = bal.value;
    if (prop) $id('ntProp').innerHTML = [...prop.options].map(o => `<option value="${escHtml(o.value)}" ${o.value === prop.value ? 'selected' : ''}>${escHtml(o.textContent)}</option>`).join('');
  }

  function exitSummaryText() {
    if ($id('exitMode')?.value !== 'fixed_sl_tp') return 'Signal reversal';
    const sl = Number($id('stopLossPips')?.value) || 0, tp = Number($id('takeProfitPoints')?.value) || 0;
    // Showing raw SL/TP pips here read as unrelated to what was actually dialed in on step 05: in risk-% sizing,
    // Stop Loss is set as "Risk per trade %" and Take Profit as a reward:risk multiple of it, not as pips -- those
    // pips are only the derived distance. Showing the real inputs (with the pips alongside, not instead) matches
    // what the user configured.
    if ($id('positionSizingMode')?.value === 'risk_percent') {
      const risk = Number($id('riskPerTradePct')?.value) || 0, mult = sl > 0 ? tp / sl : 0;
      return `Risk ${risk}% / TP ${mult.toFixed(1)}× risk (SL ${sl} / TP ${tp} pips)`;
    }
    return `SL ${sl} / TP ${tp}`;
  }

  function renderSummary() {
    let req = null;
    try { req = typeof runRequest === 'function' ? runRequest() : null; } catch (_) {}
    const islands = Number($id('geneticIslands')?.value || 10), pop = Number($id('geneticPopulation')?.value || 75), gens = Number($id('geneticGenerations')?.value || 40);
    const preset = $id('strategyPreset');
    const sessions = ($id('sessionFilter')?.value || 'all').split(',').map(s => SESSION_LABEL[s] || s).join(' + ');
    const prop = $id('challengePreset');
    const propText = prop && prop.value !== 'none' ? prop.options[prop.selectedIndex]?.textContent.split('·').slice(1).join('·').trim() || prop.value : 'None';
    const rows = [
      ['Market', $id('datasetSelect')?.value?.replace(/\.csv$/i, '') || '—'],
      ['Timeframe', `${$id('signalTimeframe')?.value || '—'} · ${TF_NOTE[$id('signalTimeframe')?.value] || ''}`],
      ['Search', preset ? preset.options[preset.selectedIndex]?.textContent : '—'],
      ['Hours', sessions + ($id('skipFriday')?.checked ? ' · no Friday' : '')],
      ['Exit', exitSummaryText()],
      ['Prop rules', propText],
      ['Validation', `IS ${$id('isSplit')?.value || 70}% · MC ${Number($id('mcIterations')?.value || 0).toLocaleString()} · WFO ${$id('wfoFolds')?.value || 4}`],
      ['Evolution', `${islands} × ${pop} × ${gens} gen · up to ${(islands * pop * gens).toLocaleString()} evaluations`],
    ];
    $id('ntSummary').innerHTML = rows.map(([k, v]) => `<div><span>${k}</span><span>${escHtml(v)}</span></div>`).join('');
    const problems = [];
    if (!$id('datasetSelect')?.value) problems.push('Choose a market dataset.');
    if (preset?.value === 'custom' && !familiesSelected()) problems.push('Pick at least one family or use Automatic scan.');
    if (preset?.value === 'modular_gp' && !document.querySelectorAll('.modular-entry-block:checked').length) problems.push('Pick at least one entry condition block in 06 · Building blocks.');
    if (req === null) problems.push('Builder settings could not be read.');
    $id('ntGo').disabled = problems.length > 0 || !!$id('startRun')?.disabled;
    $id('ntGoWarn').textContent = problems.join(' ');
  }

  function renderAll() { renderMarkets(); renderTfs(); renderModes(); renderSessions(); renderRisk(); renderSummary(); }

  box.addEventListener('click', ev => {
    const t = ev.target.closest('button');
    if (!t) return;
    if (t.dataset.importSymbol) {
      if (typeof goto === 'function') goto('data');
      if (typeof toast === 'function') toast('Import M1 OHLC history for ' + t.dataset.importSymbol + ' to research this market.');
      return;
    }
    if (t.dataset.ds) set($id('datasetSelect'), t.dataset.ds);
    else if (t.dataset.tf) {
      const chip = document.querySelector(`#tradingStyleChips button[data-tf="${t.dataset.tf}"]`);
      if (chip) chip.click(); else set($id('signalTimeframe'), t.dataset.tf);
      set($id('signalTimeframe'), t.dataset.tf);
    } else if (t.dataset.mode) {
      const sel = $id('strategyPreset');
      if (t.dataset.mode === 'auto') set(sel, 'xauusd_auto');
      else if (t.dataset.mode === 'custom') set(sel, 'custom');
      else if (t.dataset.mode === 'modular_gp') set(sel, 'modular_gp');
      else set(sel, [...sel.options].find(o => o.value.startsWith('tpl_'))?.value || 'xauusd_auto');
    } else if (t.dataset.tpl) set($id('strategyPreset'), t.dataset.tpl);
    else if (t.dataset.fam) {
      const cb = [...document.querySelectorAll('.custom-family')].find(x => x.value === t.dataset.fam);
      if (cb) { cb.checked = !cb.checked; cb.dispatchEvent(new Event('change', {bubbles: true})); }
    }
    else if (t.dataset.s) {
      const orig = document.querySelector(`#sessionChips button[data-s="${t.dataset.s}"]`);
      if (orig) orig.click();
    } else if (t.id === 'ntGo') {
      $id('startRun')?.click();
      return;
    }
    renderAll();
  });
  box.addEventListener('change', ev => {
    const t = ev.target;
    if (t.dataset.mirror) { const o = $id(t.dataset.mirror); if (o) { o.checked = t.checked; o.dispatchEvent(new Event('change', {bubbles: true})); } }
    if (t.id === 'ntProp') set($id('challengePreset'), t.value);
    if (t.id === 'ntHistorySelect') set($id('datasetSelect'), t.value);
    renderAll();
  });
  box.addEventListener('input', ev => {
    if (ev.target.id === 'ntRisk') set($id('riskPerTradePct'), ev.target.value, 'input');
    if (ev.target.id === 'ntBalance') set($id('accountBalance'), ev.target.value, 'input');
    renderSummary();
  });
  // Keep the panel in sync when the detailed builder below is edited.
  view.addEventListener('change', ev => { if (!box.contains(ev.target)) renderAll(); });
  view.addEventListener('click', ev => { if (!box.contains(ev.target)) setTimeout(renderAll, 0); });
  // Datasets load asynchronously; re-render when the select is (re)filled.
  const ds = $id('datasetSelect');
  if (ds) new MutationObserver(renderAll).observe(ds, {childList: true});
  // Default to the automatic scan when a fresh profile would otherwise start a custom search with no families.
  const preset = $id('strategyPreset');
  if (preset && preset.value === 'custom' && !familiesSelected()) set(preset, 'xauusd_auto');
  renderAll();
  window.snNewTest = {render: renderAll};
})();
