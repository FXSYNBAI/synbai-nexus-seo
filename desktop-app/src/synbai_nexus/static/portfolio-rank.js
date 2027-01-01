/* SYNBAI Nexus · Portfolio leaderboard.
 * Candidates archived from the Databank land here, already ranked on the six classification filters
 * (Net profit by default). Values come from the archived candidate record (its out-of-sample report); nothing is invented.
 */
(() => {
  'use strict';
  const view = document.getElementById('view-portfolio'), anchor = document.getElementById('archivedStrategies');
  if (!view || !anchor || document.getElementById('pfRank')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const fin = v => (v === null || v === undefined || v === '' || !isFinite(Number(v))) ? null : Number(v);
  const fmt = (v, d = 2) => v === Infinity ? '∞' : (v === null ? '—' : Number(v).toFixed(d));
  const FIELDS = [['net', 'Net profit', -1, m => fin(m.net_return_pct), '%'], ['ddd', 'Max daily drawdown', 1, m => fin(m.max_daily_drawdown_pct), '%'],
    ['ddt', 'Max trailing drawdown', 1, m => fin(m.max_trailing_drawdown_pct), '%'], ['sharpe', 'Sharpe ratio', -1, m => fin(m.sharpe_daily_annualized), ''],
    ['pf', 'Profit factor', -1, m => fin(m.profit_factor) !== null ? fin(m.profit_factor) : ((fin(m.net_return_pct) || 0) > 0 && (fin(m.trades) || 0) > 0 ? Infinity : null), ''],
    ['cons', 'Consistency factor', -1, m => fin(m.consistency_factor), '']];
  const style = document.createElement('style');
  style.textContent = `
#pfRank{margin-top:16px}
#pfRank .lb{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
#pfRank .lb .lbl{font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.16em;color:#9a93c4}
#pfRank .lb button{background:#120d2e;border:1px solid #3a2f6e;color:#d8dbe2;border-radius:999px;padding:7px 14px;font:600 10.5px "JetBrains Mono",Consolas,monospace;letter-spacing:.1em;cursor:pointer;transition:all .18s}
#pfRank .lb button:hover{border-color:#14F195}#pfRank .lb button.on{background:linear-gradient(90deg,#9945FF33,#14F19533);border-color:#14F195;color:#fff;box-shadow:0 0 14px #14F19544}
#pfRank .lb button i{font-style:normal;margin-left:7px;color:#14F195;font-size:9px}
#pfRank table{width:100%;border-collapse:collapse;font:11.5px "JetBrains Mono",Consolas,monospace}
#pfRank th{text-align:left;font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:#9a93c4;padding:8px 6px;border-bottom:1px solid #3a2f6e;white-space:nowrap}
#pfRank td{padding:8px 6px;border-bottom:1px solid #261e52;white-space:nowrap}
#pfRank tr.r{animation:pfIn .35s ease-out both}#pfRank tr.r:hover{background:#ffffff0c}
@keyframes pfIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
#pfRank .pf-x{background:transparent;border:0;color:#ff3b5c;font:600 22px/1 Inter,sans-serif;cursor:pointer;padding:0 8px;text-shadow:0 0 8px #ff3b5c55}#pfRank .pf-x:hover{color:#ff7088;transform:scale(1.15)}#pfRank .pf-x:disabled{opacity:.4;cursor:wait}
#pfRank .pos{color:#14F195}#pfRank .neg{color:#ff5c8a}#pfRank .hl{background:#14F1951a}#pfRank .medal{color:#ffd166}
#pfRank .wrap{overflow:auto;border:1px solid #2a2150;border-radius:12px;background:#0d0828}`;
  document.head.appendChild(style);
  const card = document.createElement('article');
  card.className = 'card'; card.id = 'pfRank';
  card.innerHTML = `<h3 class="section-title">Archived candidates · leaderboard</h3>
    <p class="muted" style="font-size:12px">Candidates archived from the Databank, ranked on the six classification filters. Click a filter to re-rank; Net profit is the default.</p>
    <div class="lb" id="pfLb"></div><div class="wrap"><table><thead id="pfHead"></thead><tbody id="pfBody"></tbody></table></div><div class="hint" id="pfMeta" style="margin-top:8px"></div>`;
  anchor.closest('.card')?.before(card) || view.appendChild(card);

  let items = [], key = 'net';
  const rowsOf = () => items.filter(s => s.strategy && s.strategy.oos_metrics).map(s => ({s, m: s.strategy.oos_metrics, vals: Object.fromEntries(FIELDS.map(f => [f[0], f[3](s.strategy.oos_metrics)]))}));

  function render() {
    const def = FIELDS.find(f => f[0] === key), dir = def[2];
    document.getElementById('pfLb').innerHTML = '<span class="lbl">LEADERBOARD</span>' + FIELDS.map(f => `<button type="button" data-k="${f[0]}" class="${f[0] === key ? 'on' : ''}">${f[1].toUpperCase()}<i>${f[2] < 0 ? '▼' : '▲'}</i></button>`).join('');
    document.getElementById('pfHead').innerHTML = '<tr><th>#</th><th>Candidate</th>' + FIELDS.map(f => `<th>${f[1]}${f[4] ? ' %' : ''}</th>`).join('') + '<th>Trades</th><th>Archived</th><th></th></tr>';
    const list = rowsOf().sort((a, b) => { const x = a.vals[key], y = b.vals[key]; if (x === null) return y === null ? 0 : 1; if (y === null) return -1; return x === y ? 0 : (x < y ? -1 : 1) * dir; });
    document.getElementById('pfBody').innerHTML = list.length ? list.map((r, i) => `<tr class="r" style="animation-delay:${Math.min(i, 20) * 20}ms"><td class="${i < 3 ? 'medal' : ''}">${i < 3 ? ['①', '②', '③'][i] : i + 1}</td>
      <td><b style="color:#fff;font-weight:500">${esc(r.s.name)}</b></td>
      ${FIELDS.map(f => { const v = r.vals[f[0]], cls = f[0] === 'net' || f[0] === 'sharpe' ? ((v ?? 0) >= 0 ? 'pos' : 'neg') : (f[0] === 'ddd' || f[0] === 'ddt' ? 'neg' : ''); return `<td class="${f[0] === key ? 'hl ' : ''}${cls}">${f[0] === 'net' && v !== null && v >= 0 ? '+' : ''}${fmt(v, f[0] === 'cons' ? 1 : 2)}</td>`; }).join('')}
      <td>${esc(r.m.trades ?? '—')}</td><td>${esc(String(r.s.created_at || '').slice(0, 10))}</td><td><button type="button" class="pf-x" data-id="${esc(r.s.id)}" aria-label="Delete">×</button></td></tr>`).join('')
      : `<tr><td colspan="${FIELDS.length + 5}" style="color:#9a93c4;padding:16px">No ranked candidates yet. Open the Databank and press ARCHIVE on a candidate.</td></tr>`;
    document.getElementById('pfMeta').textContent = list.length ? `${list.length} archived candidate${list.length === 1 ? '' : 's'} · ranked by ${def[1].toLowerCase()} (${dir < 0 ? 'highest' : 'lowest'} first). Historical simulation only; not a trading signal.` : '';
  }

  async function refresh() {
    try { const x = await api('/api/strategies'); items = x.items || []; } catch (_) { items = []; }
    render();
  }
  card.addEventListener('click', ev => {
    const b = ev.target.closest('#pfLb button'); if (b) { key = b.dataset.k; render(); return; }
    const x = ev.target.closest('.pf-x');
    if (x) {
      x.disabled = true;
      api('/api/strategies/' + encodeURIComponent(x.dataset.id), {method: 'DELETE'})
        .then(async () => { await refresh(); try { if (typeof window.loadStrategies === 'function') await window.loadStrategies(); } catch (_) {} window.dispatchEvent(new Event('sn:archived')); })
        .catch(e => { x.disabled = false; try { toast(e.message); } catch (_) {} });
    }
  });
  // keep in sync with the existing archive list and with the Databank
  if (typeof window.loadStrategies === 'function') {
    const orig = window.loadStrategies;
    window.loadStrategies = async function () { const r = await orig.apply(this, arguments); refresh(); return r; };
  }
  window.addEventListener('sn:archived', refresh);
  new MutationObserver(() => { if (view.classList.contains('active')) refresh(); }).observe(view, {attributes: true, attributeFilter: ['class']});
  window.snPortfolioRank = {refresh};
  refresh();
})();
