/* SYNBAI Nexus · Databank tab.
 * Lists up to 100 candidates from the saved runs' Validation candidate banks, filterable by run parameters.
 * Default order: Validation net profit, highest first. Selecting a candidate shows its chart and every analytic parameter.
 * Every number is read from the saved run results (GET /api/runs, GET /api/runs/{id}); nothing is simulated here.
 */
(() => {
  'use strict';
  const MAX_ROWS = 100, MAX_RUNS = 30;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const fin = v => (v === null || v === undefined || v === '' || !isFinite(Number(v))) ? null : Number(v);
  const fmt = (v, d = 2) => fin(v) === null ? '—' : Number(v).toFixed(d);
  const nice = k => String(k).replace(/_pct$/, ' %').replace(/_/g, ' ').replace(/\b(oos|is|mc|wfo|dd|pf)\b/gi, m => m.toUpperCase());

  const css = `
#view-databank .db-bar{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:14px 0}
#view-databank .db-bar label{display:block;font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9);margin-bottom:4px}
#view-databank .db-bar select,#view-databank .db-bar input{width:100%;box-sizing:border-box;background:#120d2e;color:#fff;border:1px solid #3a2f6e;border-radius:8px;padding:8px 10px;font:12px "JetBrains Mono",Consolas,monospace}
#view-databank .db-lb{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:14px 0 4px}
#view-databank .db-lb .lbl{font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.16em;color:#9a93c4;margin-right:4px}
#view-databank .db-lb button{background:#120d2e;border:1px solid #3a2f6e;color:#d8dbe2;border-radius:999px;padding:7px 14px;font:600 10.5px "JetBrains Mono",Consolas,monospace;letter-spacing:.1em;cursor:pointer;transition:all .18s}
#view-databank .db-lb button i{font-style:normal;margin-left:7px;color:#9a93c4;font-size:9px}
#view-databank .db-lb button:hover{border-color:#14F195}
#view-databank .db-lb button.on{background:linear-gradient(90deg,#9945FF33,#14F19533);border-color:#14F195;color:#fff;box-shadow:0 0 14px #14F19544}
#view-databank .db-lb button.on i{color:#14F195}
#view-databank .db-meta{font:11px "JetBrains Mono",Consolas,monospace;color:var(--muted,#b4acd9);margin:2px 0 10px;letter-spacing:.05em}
#view-databank .db-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(480px,1.25fr);gap:16px;align-items:start}
@media (max-width:1250px){#view-databank .db-layout{grid-template-columns:1fr}}
#view-databank .db-table{width:100%;border-collapse:collapse;font:11.5px "JetBrains Mono",Consolas,monospace}
#view-databank .db-table th{position:sticky;top:0;background:#171236;text-align:left;font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9);padding:8px 6px;border-bottom:1px solid #3a2f6e;cursor:pointer;white-space:nowrap}
#view-databank .db-table td{padding:6px 8px;border-bottom:1px solid #261e52;white-space:nowrap;vertical-align:middle}#view-databank .db-table{min-width:620px}#view-databank .wrap{overflow:auto}
#view-databank .db-table tr.row{display:table-row;flex-wrap:nowrap;gap:0;align-items:initial;cursor:pointer;animation:dbIn .35s ease-out both}#view-databank .db-table tr.row>td{display:table-cell}#view-databank .db-table{table-layout:auto}
#view-databank .db-table tr.row:hover{background:#ffffff0c}
#view-databank .db-table tr.sel{background:linear-gradient(90deg,#9945FF26,#14F19518);box-shadow:inset 2px 0 0 #14F195}
@keyframes dbIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
#view-databank .hl{background:#14F1951a}#view-databank .db-arch{background:#0b5a3a;border:1px solid #0f7a4d;color:#eafff5;border-radius:6px;padding:4px 10px;font:600 10px "JetBrains Mono",Consolas,monospace;letter-spacing:.1em;cursor:pointer;transition:background .15s}#view-databank .db-arch:hover{background:#0f7a4d;border-color:#14F195}#view-databank .db-arch:disabled{opacity:.5;cursor:wait}#view-databank .db-x{background:transparent;border:0;color:#ff3b5c;font:600 22px/1 Inter,sans-serif;cursor:pointer;padding:0 8px;text-shadow:0 0 8px #ff3b5c55}#view-databank .db-x:hover{color:#ff7088;transform:scale(1.15)}#view-databank .db-x:disabled{opacity:.4;cursor:wait}#view-databank .pos{color:#14F195}#view-databank .neg{color:#ff5c8a}
#view-databank .rank{color:#9a93c4}#view-databank .medal{color:#ffd166}
#view-databank .wrap{max-height:70vh;overflow:auto;border:1px solid #2a2150;border-radius:12px;background:#0d0828}
#view-databank canvas.spark{width:120px;height:30px;display:block}
#view-databank .two{display:grid;grid-template-columns:1fr 1fr;gap:12px}#view-databank .mt{width:100%;border-collapse:collapse;font:11px "JetBrains Mono",Consolas,monospace}
#view-databank .mt td,#view-databank .mt th{padding:3px 5px;border-bottom:1px dashed #2a2150;text-align:left;white-space:nowrap}#view-databank .mt th{font-size:9px;letter-spacing:.12em;color:#9a93c4;text-transform:uppercase}
#view-databank .mt td:not(:first-child){text-align:right}
#view-databank .db-detail{position:sticky;top:12px;border:1px solid #3a2f6e;border-radius:14px;padding:16px;background:radial-gradient(ellipse 80% 60% at 0 0,#9945FF22,transparent 70%),#0d0828}
#view-databank .db-detail h3{margin:0;font:600 17px Inter,Segoe UI,sans-serif;color:#fff}
#view-databank .db-detail .sub{font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9)}
#view-databank .db-detail canvas.big{width:100%;height:430px;display:block;margin:12px 0;background:#070416;border:1px solid #2a2150;border-radius:8px}
#view-databank .tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:8px}
#view-databank .tile{border:1px solid #2a2150;border-radius:8px;padding:7px 8px;background:#0a0620}
#view-databank .tile small{display:block;font:8.5px "JetBrains Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:#9a93c4}
#view-databank .tile b{font:500 15px "JetBrains Mono",Consolas,monospace;color:#fff}
#view-databank .chips{display:flex;flex-wrap:wrap;gap:5px;margin:8px 0}
#view-databank .chips span{font:10.5px "JetBrains Mono",Consolas,monospace;padding:2px 7px;border:1px solid #2a2150;border-left:2px solid #14F195;background:#120d2e}
#view-databank .gates div{display:flex;gap:8px;font:11px "JetBrains Mono",Consolas,monospace;padding:3px 0;border-bottom:1px dashed #2a2150;color:#d8dbe2}
#view-databank .gates .p{color:#14F195;width:38px}#view-databank .gates .f{color:#ff5c8a;width:38px}
#view-databank h4{margin:14px 0 6px;font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.16em;text-transform:uppercase;color:#9a93c4}
`;
  const style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);

  // Nav button + view (inserted once)
  const nav = document.querySelector('.nav button[data-view="results"]');
  if (nav && !document.querySelector('.nav button[data-view="databank"]')) {
    const b = document.createElement('button'); b.dataset.view = 'databank';
    b.innerHTML = '<span class="ico">◈</span><span class="label">Databank</span>';
    nav.after(b);
    b.addEventListener('click', () => { try { goto('databank'); } catch (_) {} });
  }
  const resultsView = document.getElementById('view-results');
  if (resultsView && !document.getElementById('view-databank')) {
    const sec = document.createElement('section'); sec.className = 'view'; sec.id = 'view-databank';
    sec.innerHTML = `<div class="title-row"><div><div class="eyebrow">Research bank / candidates</div><h1>Databank</h1>
      <p class="subtitle">Up to 100 candidates from your completed runs, ranked by out-of-sample net profit. Filter by run parameters; select a row for its chart and every analytic.</p></div>
      <button class="button secondary" id="dbRefresh">REFRESH</button></div>
      <div class="db-lb" id="dbLb"></div><div class="db-bar" id="dbBar"></div><div class="db-meta" id="dbMeta">Loading…</div>
      <div class="db-layout"><div class="wrap"><table class="db-table"><thead id="dbHead"></thead><tbody id="dbBody"></tbody></table></div>
      <aside class="db-detail" id="dbDetail"><div class="sub">Select a candidate</div><p style="font-size:12px;color:#b4acd9">Pick a row to see its out-of-sample equity curve, every metric, its parameters, the Validation gates and the settings of the run that produced it.</p></aside></div>
      <p class="footer-note">Historical simulation only. Passing a gate does not predict future results; this is not a trading signal.</p>`;
    resultsView.after(sec);
  }
  const root = document.getElementById('view-databank');
  if (!root) return;
  (window.SN_NAV_LABELS = window.SN_NAV_LABELS || {}).databank = 'Databank';

  const COLS = [
    ['rank', '#', null], ['spark', 'Profit / loss', null], ['family', 'Candidate', null],
    ['net', 'Net profit %', r => r.net], ['ddd', 'Max daily DD %', r => r.ddd], ['ddt', 'Max trailing DD %', r => r.ddt],
    ['sharpe', 'Sharpe', r => r.sharpe], ['pf', 'Profit factor', r => r.pf], ['cons', 'Consistency', r => r.cons],
    ['trades', 'Trades', r => r.trades], ['gates', 'Gates', null], ['arch', 'Archive', null], ['del', '', null],
  ];
  const LB = [['net', 'Net profit', -1, 'net_profit'], ['ddd', 'Max daily drawdown', 1, 'max_daily_dd'], ['ddt', 'Max trailing drawdown', 1, 'max_trailing_dd'],
              ['sharpe', 'Sharpe ratio', -1, 'sharpe'], ['pf', 'Profit factor', -1, 'profit_factor'], ['cons', 'Consistency factor', -1, 'consistency']];
  const BEST = {net: -1, ddd: 1, ddt: 1, sharpe: -1, pf: -1, cons: -1, trades: -1, win: -1};
  let archived = new Set();
  const specKey = (runId, st) => `${runId}|${st && st.family}|${JSON.stringify(Object.keys((st && st.params) || {}).sort().map(k => [k, st.params[k]]))}`;
  const archKey = r => specKey(r.runId, {family: r.family, params: r.params});
  async function loadArchived() { try { const x = await api('/api/strategies'); archived = new Set((x.items || []).filter(i => i.strategy && i.strategy.run_id && i.strategy.strategy).map(i => specKey(i.strategy.run_id, i.strategy.strategy))); } catch (_) {} }
  let rows = [], runsMeta = [], sortKey = 'net', sortDir = -1, selected = null, loaded = false, loading = false;
  const filt = {run: '', tf: '', family: '', risk: '', balance: '', gates: '', minTrades: '', maxDD: '', q: ''};

  function buildRows(runId, created, result) {
    const bank = result.candidate_leaderboard_oos || result.candidate_leaderboard_is_only || [];
    const run = result.run || {}, ds = result.dataset || {};
    const sizing = run.position_sizing || {};
    const meta = {id: runId, created, dataset: ds.name || run.dataset || '', tf: ds.timeframe || run.signal_timeframe || '', risk: sizing.risk_per_trade_pct ?? null, balance: sizing.account_balance ?? null, run, result};
    runsMeta.push(meta);
    return bank.map((c, i) => {
      const m = c.oos_metrics || {}, s = c.strategy || {};
      return {key: `${runId}:${c.genome_id || i}`, runId, meta, rank: c.rank || i + 1, genome: c.genome_id || '', family: s.family || '—', params: s.params || {}, strategy: s,
        tf: meta.tf, net: fin(m.net_return_pct), dd: fin(m.max_drawdown_pct), ddd: fin(m.max_daily_drawdown_pct), ddt: fin(m.max_trailing_drawdown_pct), sharpe: fin(m.sharpe_daily_annualized),
        pf: fin(m.profit_factor) !== null ? fin(m.profit_factor) : ((fin(m.net_return_pct) || 0) > 0 && (fin(m.trades) || 0) > 0 ? Infinity : null), cons: fin(m.consistency_factor), trades: fin(m.trades), win: fin(m.win_rate_pct),
        metrics: m, isMetrics: c.is_metrics || {}, gates: c.oos_gates || [], passed: !!c.passed_oos_gates, eq: c.oos_equity || [], isEq: c.is_equity || null,
        cls: result.classification || null, timeline: run.timeline || null, wfo: (result.wfo && result.wfo.folds) || [], mc: i === 0 ? (result.monte_carlo || null) : null};
    });
  }

  async function load(force) {
    if (loading) return; loading = true;
    $meta('Loading saved runs…');
    try {
      const list = await api('/api/runs');
      const done = (list.items || []).filter(r => r.status === 'completed').slice(0, MAX_RUNS);
      rows = []; runsMeta = [];
      const results = await Promise.all(done.map(r => api('/api/runs/' + encodeURIComponent(r.id)).then(res => [r, res]).catch(() => null)));
      for (const pair of results) { if (pair) rows.push(...buildRows(pair[0].id, pair[0].created_at, pair[1])); }
      await loadArchived();
      loaded = true;
    } catch (e) { $meta('Could not load runs: ' + e.message); loading = false; return; }
    loading = false; buildBar(); render();
  }
  const $meta = t => { const el = document.getElementById('dbMeta'); if (el) el.textContent = t; };

  function uniq(fn) { return [...new Set(rows.map(fn).filter(v => v !== null && v !== undefined && v !== ''))]; }
  function sel(id, label, opts, val) {
    return `<div><label>${label}</label><select data-f="${id}"><option value="">All</option>${opts.map(o => `<option value="${esc(o[0])}"${String(o[0]) === String(val) ? ' selected' : ''}>${esc(o[1])}</option>`).join('')}</select></div>`;
  }
  function buildBar() {
    const bar = document.getElementById('dbBar');
    bar.innerHTML = [
      sel('run', 'Run', runsMeta.map(r => [r.id, `${(r.created || '').slice(5, 16).replace('T', ' ')} · ${r.id.slice(0, 6)}`]), filt.run),
      sel('tf', 'Timeframe', uniq(r => r.tf).map(v => [v, v]), filt.tf),
      sel('family', 'Family', uniq(r => r.family).sort().map(v => [v, v]), filt.family),
      sel('risk', 'Risk % per trade', [...new Set(runsMeta.map(r => r.risk).filter(v => v !== null))].sort((a, b) => a - b).map(v => [v, v + '%']), filt.risk),
      sel('balance', 'Account balance', [...new Set(runsMeta.map(r => r.balance).filter(v => v !== null))].sort((a, b) => a - b).map(v => [v, '$' + Number(v).toLocaleString()]), filt.balance),
      sel('gates', 'Validation gates', [['pass', 'Passed all'], ['fail', 'Not passed']], filt.gates),
      `<div><label>Min trades</label><input data-f="minTrades" type="number" min="0" value="${esc(filt.minTrades)}" placeholder="any"></div>`,
      `<div><label>Max drawdown %</label><input data-f="maxDD" type="number" min="0" step="0.5" value="${esc(filt.maxDD)}" placeholder="any"></div>`,
      `<div><label>Search genome / family</label><input data-f="q" type="search" value="${esc(filt.q)}" placeholder="id or name"></div>`,
      `<div><label>Sort by</label><select data-f="sort">${[...LB.map(([k, n]) => [k, n]), ['trades', 'Trades'], ['win', 'Win rate']].map(([k, n]) => `<option value="${k}"${k === sortKey ? ' selected' : ''}>${n}</option>`).join('')}</select></div>`,
    ].join('');
    const lb = document.getElementById('dbLb');
    if (lb) lb.innerHTML = `<span class="lbl">LEADERBOARD</span>` + LB.map(([k, n, dir]) => `<button type="button" data-lb="${k}" class="${k === sortKey ? 'on' : ''}" title="${dir < 0 ? 'Highest first' : 'Lowest first'}">${n.toUpperCase()}<i>${dir < 0 ? '▼' : '▲'}</i></button>`).join('');
    document.getElementById('dbHead').innerHTML = '<tr>' + COLS.map(([k, n, g]) => `<th data-s="${g ? k : ''}">${n}${k === sortKey ? (sortDir < 0 ? ' ▼' : ' ▲') : ''}</th>`).join('') + '</tr>';
  }

  function filtered() {
    const q = filt.q.trim().toLowerCase();
    let list = rows.filter(r =>
      (!filt.run || r.runId === filt.run) && (!filt.tf || r.tf === filt.tf) && (!filt.family || r.family === filt.family) &&
      (filt.risk === '' || String(r.meta.risk) === filt.risk) && (filt.balance === '' || String(r.meta.balance) === filt.balance) &&
      (!filt.gates || (filt.gates === 'pass' ? r.passed : !r.passed)) &&
      (filt.minTrades === '' || (r.trades ?? 0) >= Number(filt.minTrades)) &&
      (filt.maxDD === '' || (r.dd !== null && Math.abs(r.dd) <= Number(filt.maxDD))) &&
      (!q || r.genome.toLowerCase().includes(q) || r.family.toLowerCase().includes(q)));
    const key = sortKey, dir = sortDir;
    list.sort((a, b) => {
      const av = a[key], bv = b[key];
      if (av === null || av === undefined) return (bv === null || bv === undefined) ? 0 : 1;
      if (bv === null || bv === undefined) return -1;
      if (av === bv) return 0;
      return (av < bv ? -1 : 1) * dir;
    });
    return list;
  }

  function stitched(r) {
    const o = r.eq || [], s = r.isEq || [];
    if (s.length > 1 && o.length > 1) { const base = 1 + s[s.length - 1] / 100; return s.concat(o.map(v => (base * (1 + v / 100) - 1) * 100)); }
    return o;
  }
  function spark(cv, r) {
    const eq = stitched(r), sc = 2, w = cv.clientWidth || 120, h = cv.clientHeight || 30; cv.width = w * sc; cv.height = h * sc;
    const g = cv.getContext('2d'); g.setTransform(sc, 0, 0, sc, 0, 0); if (!eq || eq.length < 2) return;
    const lo = Math.min(0, ...eq), hi = Math.max(0, ...eq), X = i => 1 + i / (eq.length - 1) * (w - 2), Y = v => h - 2 - (v - lo) / ((hi - lo) || 1) * (h - 4), y0 = Y(0);
    g.strokeStyle = 'rgba(154,147,196,.3)'; g.lineWidth = 1; g.beginPath(); g.moveTo(0, y0); g.lineTo(w, y0); g.stroke();
    const path = () => { g.beginPath(); eq.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))); };
    for (const [clipY, clipH, col, fillCol] of [[0, y0, '#14F195', 'rgba(20,241,149,.25)'], [y0, h - y0, '#ff5c8a', 'rgba(255,92,138,.25)']]) {
      g.save(); g.beginPath(); g.rect(0, clipY, w, clipH); g.clip();
      path(); g.lineTo(X(eq.length - 1), y0); g.lineTo(X(0), y0); g.closePath(); g.fillStyle = fillCol; g.fill();
      g.strokeStyle = col; g.lineWidth = 1.4; g.lineJoin = 'round'; path(); g.stroke(); g.restore();
    }
  }
  function render() {
    const list = filtered(), shown = list.slice(0, MAX_ROWS);
    const lbInfo = (LB.find(x => x[0] === sortKey) || [])[1];
    $meta(loaded && !rows.length ? 'No completed runs with a candidate bank yet. Finish a run and its candidates appear here.' : `${lbInfo ? 'Leaderboard · ' + lbInfo + ' · ' : ''}${shown.length} shown of ${list.length} matching · ${rows.length} candidates in ${runsMeta.length} run${runsMeta.length === 1 ? '' : 's'} · max ${MAX_ROWS}`);
    const body = document.getElementById('dbBody');
    body.innerHTML = shown.map((r, i) => `<tr class="row${selected === r.key ? ' sel' : ''}" data-k="${esc(r.key)}" style="animation-delay:${Math.min(i, 20) * 18}ms">
      <td class="rank ${i < 3 ? 'medal' : ''}">${i < 3 ? ['①', '②', '③'][i] : i + 1}</td><td><canvas class="spark"></canvas></td>
      <td><b style="color:#fff;font-weight:500">${window.snModularGp?.isModular(r.strategy) ? 'MODULAR GP' : esc(r.family)}</b><br><span style="color:#9a93c4;font-size:10px">${esc(r.genome.slice(0, 8))} · ${esc(r.tf)}</span></td>
      <td class="${sortKey === 'net' ? 'hl ' : ''}${(r.net ?? 0) >= 0 ? 'pos' : 'neg'}">${(r.net ?? 0) >= 0 ? '+' : ''}${fmt(r.net)}</td><td class="${sortKey === 'ddd' ? 'hl ' : ''}neg">${fmt(r.ddd)}</td><td class="${sortKey === 'ddt' ? 'hl ' : ''}neg">${fmt(r.ddt)}</td>
      <td class="${sortKey === 'sharpe' ? 'hl ' : ''}${(r.sharpe ?? 0) >= 0 ? 'pos' : 'neg'}">${fmt(r.sharpe)}</td><td class="${sortKey === 'pf' ? 'hl' : ''}">${r.pf === Infinity ? '∞' : fmt(r.pf)}</td><td class="${sortKey === 'cons' ? 'hl' : ''}">${fmt(r.cons, 1)}</td><td>${r.trades ?? '—'}</td>
      <td class="${r.passed ? 'pos' : 'neg'}">${r.passed ? 'PASS' : 'NO'}</td>
      <td>${archived.has(archKey(r)) ? '<span class="pos">★ ARCHIVED</span>' : `<button type="button" class="db-arch" data-arch="${esc(r.key)}">ARCHIVE</button>`}</td>
      <td><button type="button" class="db-x" data-del="${esc(r.key)}" aria-label="Delete">×</button></td></tr>`).join('');    body.querySelectorAll('tr.row').forEach((tr, i) => spark(tr.querySelector('canvas'), shown[i]));
    if (selected && !shown.some(r => r.key === selected)) { selected = null; }
  }

  let chartCtl = null;
  const val = v => typeof v === 'number' ? (Number.isInteger(v) ? String(v) : fmt(v, Math.abs(v) < 10 ? 3 : 2)) : (v === null || v === undefined ? '—' : esc(v));
  function periodTable(r) {
    const keys = [...new Set([...Object.keys(r.isMetrics || {}), ...Object.keys(r.metrics || {})])].filter(k => { const a = (r.isMetrics || {})[k], b = (r.metrics || {})[k]; return typeof a === 'number' || typeof b === 'number'; });
    return `<table class="mt"><tr><th>Metric</th><th>In-sample</th><th>Out-of-sample</th></tr>${keys.map(k => `<tr><td>${esc(nice(k))}</td><td>${val((r.isMetrics || {})[k])}</td><td>${val((r.metrics || {})[k])}</td></tr>`).join('')}</table>`;
  }
  function clsTable(r) {
    const cls = r.cls, boards = cls && cls.leaderboards;
    const defs = (cls && cls.filters) || LB.map(([k, n]) => ({key: k, label: n}));
    const fieldOf = {net_profit: v => r.net, max_daily_dd: v => r.ddd, max_trailing_dd: v => r.ddt, sharpe: v => r.sharpe, profit_factor: v => r.pf, consistency: v => r.cons};
    const unit = {net_profit: '%', max_daily_dd: '%', max_trailing_dd: '%'};
    return `<table class="mt"><tr><th>Filter</th><th>Value</th><th>Rank</th></tr>${defs.map(d => {
      const v = (fieldOf[d.key] || (() => null))(), board = boards && boards[d.key], pos = board ? board.indexOf(r.genome) + 1 : 0;
      return `<tr><td>${esc(d.label)}</td><td>${v === Infinity ? '∞' : fmt(v)}${v === null ? '' : esc(unit[d.key] || '')}</td><td>${pos ? '#' + pos + ' of ' + board.length : '—'}</td></tr>`;
    }).join('')}</table><div class="sub" style="text-transform:none;letter-spacing:.02em;margin-top:4px">Daily drawdown = worst single-day loss. Trailing drawdown = largest fall from the running equity high, in % of the starting balance. Consistency = 100 × (1 − share of net profit made on the best day).</div>`;
  }
  function wfoTable(r) {
    if (!r.wfo || !r.wfo.length) return '<span class="sub">No retrospective temporal stability folds saved for this run.</span>';
    return `<table class="mt"><tr><th>Fold</th><th>Test window</th><th>Net %</th><th>Max DD %</th><th>Trades</th></tr>${r.wfo.map(f => { const m = f.test_metrics || {}; return `<tr><td>F${f.fold}</td><td>${esc(String(f.test_start).slice(0, 10))} → ${esc(String(f.test_end).slice(0, 10))}</td><td class="${(m.net_return_pct ?? 0) >= 0 ? 'pos' : 'neg'}">${fmt(m.net_return_pct)}</td><td class="neg">${fmt(m.max_drawdown_pct)}</td><td>${m.trades ?? '—'}</td></tr>`; }).join('')}</table>
      <div class="sub" style="text-transform:none;letter-spacing:.02em;margin-top:4px">Each fold re-selects the best IS strategy for that window; these are run-level results, not specific to the row selected.</div>`;
  }
  function mcTable(mc) {
    if (!mc || typeof mc !== 'object') return '';
    const flat = (o, p = '') => Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' && !Array.isArray(v)) ? flat(v, p + k + ' ') : (typeof v === 'number' ? [[p + k, v]] : []));
    const rows = flat(mc).slice(0, 24);
    return rows.length ? `<h4>Monte Carlo · selected strategy of the run (rank 1)</h4><table class="mt">${rows.map(([k, v]) => `<tr><td>${esc(nice(k))}</td><td>${val(v)}</td></tr>`).join('')}</table>` : '';
  }
  function showDetail(r) {
    const d = document.getElementById('dbDetail'), run = r.meta.run || {};
    if (chartCtl) { chartCtl.destroy(); chartCtl = null; }
    const flat = (o, p = '') => Object.entries(o || {}).flatMap(([k, v]) => (v && typeof v === 'object' && !Array.isArray(v)) ? flat(v, p + k + '.') : [[p + k, Array.isArray(v) ? v.join(', ') : v]]);
    const runParams = ['position_sizing', 'execution_costs', 'validation', 'exit_logic'].flatMap(k => flat(run[k], k + '.')).filter(([, v]) => v !== null && v !== undefined && v !== '' && String(v).length < 60);
    const isModularRow = window.snModularGp?.isModular(r.strategy);
    const paramsChips = isModularRow
      ? [...(r.strategy.entry_conditions || []), r.strategy.order_type, r.strategy.exit_blocks?.sl_tp, r.strategy.exit_blocks?.management]
          .map(cond => `<span>${esc(window.snModularGp.blockLabel(cond))}</span>`).join('')
      : Object.entries(r.params).map(([k, v]) => `<span>${esc(k.replace(/_/g, ' '))} ${esc(v)}</span>`).join('') || '<span>—</span>';
    d.innerHTML = `<div class="sub">${r.passed ? 'Passed every Validation gate' : 'Did not pass every Validation gate'} · rank ${r.rank} · run ${esc(r.runId.slice(0, 8))}</div><h3>${isModularRow ? 'MODULAR GP' : esc(r.family)}</h3><div class="sub" style="text-transform:none;letter-spacing:.03em">${isModularRow ? esc(window.snModularGp.dnaLabel(r.strategy)) + ' · ' : ''}${esc(r.genome)} · ${esc(r.tf)} · ${esc(r.meta.dataset)}</div>
      <canvas class="big"></canvas>
      <div style="margin:0 0 8px">${archived.has(archKey(r)) ? '<span class="pos" style="font:600 11px monospace">★ ARCHIVED · see Portfolio</span>' : `<button type="button" class="db-arch" data-arch="${esc(r.key)}">ARCHIVE THIS CANDIDATE → PORTFOLIO</button>`}</div>
      <div class="sub" style="text-transform:none;letter-spacing:.02em">Profit green, loss red. IS and Validation are separate simulations; the Validation curve is re-based onto the end of the IS curve for one continuous view. Hover for values.</div>
      <h4>${isModularRow ? 'Building blocks' : 'Parameters'}</h4><div class="chips">${paramsChips}</div>
      <h4>Classification · rank among the admitted candidates</h4>${clsTable(r)}
      <h4>Analytics · in-sample vs out-of-sample</h4>${periodTable(r)}
      <h4>Validation gates</h4><div class="gates">${(r.gates || []).map(c => `<div><span class="${c.passed ? 'p' : 'f'}">${c.passed ? 'PASS' : 'FAIL'}</span><span>${esc(c.label || c.name || '')} · ${esc(Array.isArray(c.value) ? c.value.join('; ') : fmt(c.value, 2))} · threshold ${esc(c.threshold ?? '')}</span></div>`).join('') || '<div><span>—</span></div>'}</div>
      <h4>Temporal stability folds</h4>${wfoTable(r)}${mcTable(r.mc)}
      <h4>Run settings</h4><div class="tiles">${runParams.map(([k, v]) => `<div class="tile"><small>${esc(nice(k.split('.').slice(-1)[0]))}</small><b style="font-size:12px">${esc(typeof v === 'number' ? (Number.isInteger(v) ? v : fmt(v, 3)) : v)}</b></div>`).join('')}</div>
      <p class="sub" style="text-transform:none;letter-spacing:.02em;margin-top:12px">Historical simulation only. Educational research; not a forecast or a trading signal.</p>`;
    chartCtl = window.snChart ? window.snChart.mount(d.querySelector('canvas.big'), null, {is: r.isEq, oos: r.eq, timeline: r.timeline, wfo: r.wfo, title: `${r.family.toUpperCase()} · ${r.genome.slice(0, 8)}`}) : null;
  }
  root.addEventListener('input', ev => { const f = ev.target.dataset.f; if (!f || f === 'sort') return; filt[f] = ev.target.value; render(); });
  root.addEventListener('change', ev => {
    const f = ev.target.dataset.f; if (!f) return;
    if (f === 'sort') { sortKey = ev.target.value; sortDir = BEST[sortKey] ?? -1; buildBar(); render(); return; }
    filt[f] = ev.target.value; render();
  });
  root.addEventListener('click', ev => {
    const th = ev.target.closest('th[data-s]');
    const xb = ev.target.closest('button[data-del]');
    if (xb) {
      ev.stopPropagation();
      const r = rows.find(x => x.key === xb.dataset.del);
      if (r) {
        xb.disabled = true;
        api('/api/runs/' + encodeURIComponent(r.runId) + '/candidates/' + encodeURIComponent(r.rank), {method: 'DELETE'})
          .then(() => { if (selected === r.key) { selected = null; const d = document.getElementById('dbDetail'); if (d) d.innerHTML = '<div class="sub">Select a candidate</div>'; } return load(true); })
          .catch(e => { xb.disabled = false; try { toast(e.message); } catch (_) {} });
      }
      return;
    }
    const ab = ev.target.closest('button[data-arch]');
    if (ab) {
      ev.stopPropagation();
      const r = rows.find(x => x.key === ab.dataset.arch);
      if (r && typeof window.archiveRunCandidate === 'function') {
        ab.disabled = true; ab.textContent = 'ARCHIVING…';
        Promise.resolve(window.archiveRunCandidate(r.runId, r.rank))
          .then(async () => { await loadArchived(); render(); window.dispatchEvent(new Event('sn:archived')); })
          .catch(e => { try { toast(e.message); } catch (_) {} })
          .finally(() => { ab.disabled = false; ab.textContent = 'ARCHIVE'; });
      }
      return;
    }
    const chip = ev.target.closest('button[data-lb]');
    if (chip) { sortKey = chip.dataset.lb; sortDir = BEST[sortKey] ?? -1; buildBar(); render(); return; }
    if (th && th.dataset.s) { if (sortKey === th.dataset.s) sortDir = -sortDir; else { sortKey = th.dataset.s; sortDir = BEST[sortKey] ?? -1; } buildBar(); render(); return; }
    if (ev.target.closest('#dbRefresh')) { loaded = false; load(); return; }
    const tr = ev.target.closest('tr.row');
    if (tr) { selected = tr.dataset.k; root.querySelectorAll('tr.row').forEach(x => x.classList.toggle('sel', x === tr)); const r = rows.find(x => x.key === selected); if (r) showDetail(r); }
  });

  // Load when the tab becomes active
  new MutationObserver(() => { if (root.classList.contains('active') && !loaded && !loading) load(); }).observe(root, {attributes: true, attributeFilter: ['class']});
  if (root.classList.contains('active')) load();
  window.snDatabank = {reload: () => { loaded = false; return load(); }};
})();
