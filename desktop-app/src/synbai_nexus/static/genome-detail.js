/* SYNBAI Nexus · Genome detail workspace (Results).
 * Compact leaderboard on the left, analytic synthesis of the selected candidate on the right.
 * Every chart is drawn from the candidate's real report: daily IS/Validation returns, Monte Carlo,
 * retrospective temporal stability folds and validation gates returned by the engine.
 */
(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
#gdWorkspace{display:grid;grid-template-columns:300px minmax(0,1fr);gap:14px;margin-bottom:16px;font-family:"JetBrains Mono",Consolas,ui-monospace,monospace}
@media(max-width:1100px){#gdWorkspace{grid-template-columns:1fr}}
#gdWorkspace .gd-panel{border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236;padding:12px}
#gdWorkspace .gd-label{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9);margin:0 0 8px;display:flex;justify-content:space-between;gap:8px}
#gdList{max-height:1120px;overflow-y:auto;margin:0 -4px;padding:0 4px}
#gdList button{display:grid;grid-template-columns:30px minmax(0,1fr) 56px;gap:6px;align-items:center;width:100%;text-align:left;background:transparent;border:1px solid transparent;border-radius:8px;padding:6px;color:var(--text,#ffffff);font:inherit;font-size:11px;cursor:pointer}
#gdList button:hover{background:rgba(153,69,255,.14)}
#gdList button.on{border-color:var(--amber,#C9A7FF);background:rgba(20,241,149,.08)}
#gdList .gd-rank{color:var(--muted,#b4acd9)}
#gdList .gd-id{color:var(--amber,#C9A7FF);display:block;font-size:10px}
#gdList .gd-fam{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted,#b4acd9);font-size:10px}
#gdList .gd-ret{text-align:right;font-variant-numeric:tabular-nums}
#gdList .gd-ret.pos{color:var(--green,#14F195)} #gdList .gd-ret.neg{color:var(--red,#FF5C8A)}
#gdList .gd-mini{grid-column:2/4}
#gdList .gd-pass{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:5px;vertical-align:middle}
.gd-head{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px;align-items:flex-start}
.gd-title{font-family:Inter,Segoe UI,sans-serif;font-size:20px;font-weight:700;color:var(--text,#ffffff)}
.gd-sub{font-size:11px;color:var(--muted,#b4acd9);margin-top:4px}
.gd-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.gd-chip{font-size:10px;border:1px solid #4a3d86;border-radius:6px;padding:2px 7px;color:var(--text,#ffffff)}
.gd-big{font-size:44px;line-height:1;font-variant-numeric:tabular-nums;text-align:right}
.gd-big.pos{color:var(--green,#14F195)} .gd-big.neg{color:var(--red,#FF5C8A)}
.gd-big small{display:block;font-size:10px;letter-spacing:.12em;color:var(--muted,#b4acd9);margin-top:6px}
.gd-verdict{display:inline-block;margin-top:8px;padding:3px 9px;border-radius:6px;font-size:11px;font-weight:700;letter-spacing:.06em}
.gd-verdict.pass{background:#14F19522;color:var(--green,#14F195);border:1px solid #14F19555}
.gd-verdict.fail{background:#FF5C8A18;color:var(--red,#FF5C8A);border:1px solid #FF5C8A55}
.gd-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:8px;margin:14px 0}
.gd-kpi{border:1px solid #2f2760;border-radius:9px;padding:8px 10px;background:#1b1640}
.gd-kpi small{display:block;font-size:9px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted,#b4acd9)}
.gd-kpi b{display:block;font-size:17px;font-weight:500;margin-top:3px;font-variant-numeric:tabular-nums;color:var(--text,#ffffff)}
.gd-kpi b.pos{color:var(--green,#14F195)} .gd-kpi b.neg{color:var(--red,#FF5C8A)}
.gd-kpi span{font-size:10px;color:var(--muted,#b4acd9)}
.gd-chart{position:relative}
.gd-chart svg{display:block;width:100%;height:auto}
.gd-tip{position:absolute;pointer-events:none;background:#0d1311f2;border:1px solid #4a3d86;border-radius:7px;padding:6px 8px;font-size:11px;color:var(--text,#ffffff);white-space:nowrap;transform:translate(-50%,-110%);display:none;z-index:2}
.gd-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;margin-top:12px}
@media(max-width:900px){.gd-row{grid-template-columns:1fr}}
.gd-list{font-size:11px;line-height:1.5}
.gd-list div{display:flex;gap:8px;padding:4px 0;border-bottom:1px dashed #2f2760}
.gd-list .ok{color:var(--green,#14F195)} .gd-list .bad{color:var(--red,#FF5C8A)}
.gd-list em{font-style:normal;color:var(--muted,#b4acd9)}
.gd-heat{display:grid;gap:3px;font-size:10px}
.gd-heat div{border-radius:4px;padding:5px 2px;text-align:center;font-variant-numeric:tabular-nums}
.gd-note{font-size:10px;color:var(--muted,#b4acd9);margin-top:10px}
.gd-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
`;
  document.head.appendChild(style);

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const n2 = (v, d = 2) => (v === null || v === undefined || !isFinite(v)) ? '—' : Number(v).toFixed(d);
  const pct = (v, d = 2) => (v === null || v === undefined || !isFinite(v)) ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(d)}%`;
  const sign = v => (v > 0 ? 'pos' : v < 0 ? 'neg' : '');
  const fmtVal = v => Array.isArray(v) ? (v.length ? v.join('; ') : 'none') : typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : String(v ?? '—');
  const PARAM_LABELS = {fast: 'Fast EMA', slow: 'Slow EMA', atr_period: 'ATR', adx_period: 'ADX', min_adx: 'Min ADX', period: 'Period', deviations: 'Dev', lower: 'RSI low', upper: 'RSI high', multiplier: 'Mult', depth: 'Depth', expansion: 'Expansion', threshold: 'Threshold'};

  // ---------- Shared motion helpers (also exposed as window.snGx for results-genomes.js) ----------
  const REDUCED = !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  let uid = 0;
  const POS = '#14F195', NEG = '#FF5C8A';
  const PALETTE = ['#9945FF', '#00C2FF', '#14F195', '#C9A7FF', '#FFB86B', '#FF5C8A', '#5CE1E6'];
  const famColor = f => { let h = 0; for (const ch of String(f || '')) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return PALETTE[h % PALETTE.length]; };

  function cu(v, o = {}) {
    const n = Number(v);
    if (v === null || v === undefined || !isFinite(n)) return '—';
    const dec = o.dec ?? 2, text = `${o.plus && n > 0 ? '+' : ''}${o.pre || ''}${n.toFixed(dec)}${o.suf || ''}`;
    return `<span class="gx-cu" data-to="${n}" data-dec="${dec}" data-pre="${o.pre || ''}" data-suf="${o.suf || ''}" data-plus="${o.plus ? 1 : 0}" data-delay="${o.delay || 0}" data-dur="${o.dur || 900}">${text}</span>`;
  }
  function runCountUps(root) {
    if (!root) return;
    root.querySelectorAll('.gx-cu').forEach(el => {
      const to = Number(el.dataset.to);
      if (!isFinite(to) || REDUCED) return;
      const dec = Number(el.dataset.dec) || 0, pre = el.dataset.pre || '', suf = el.dataset.suf || '', plus = el.dataset.plus === '1';
      const dur = Number(el.dataset.dur) || 900, delay = Number(el.dataset.delay) || 0;
      const fmt = v => `${plus && v > 0.0000001 ? '+' : ''}${pre}${v.toFixed(dec)}${suf}`;
      el.textContent = fmt(0);
      const t0 = performance.now();
      const step = now => {
        if (!el.isConnected) return;
        const k = Math.min(1, Math.max(0, (now - t0 - delay) / dur)), e = 1 - Math.pow(1 - k, 3);
        el.textContent = fmt(to * e);
        if (k < 1) requestAnimationFrame(step); else el.textContent = fmt(to);
      };
      requestAnimationFrame(step);
    });
  }

  // The databank/leaderboard mini-charts must trace the full IS→Validation equity curve (like the
  // big chart does), not just the Validation tail — a curve built from only the last few bars looks
  // like a generic near-straight line and hides each genome's real shape (drawdowns, the
  // IS/Validation seam). Both legs are already sent per-candidate as separate %-cumulative sketches
  // (is_equity, oos_equity); stitch them into one continuous curve before drawing.
  function stitchEquity(isEq, oosEq) {
    if (!Array.isArray(isEq) || !isEq.length) return Array.isArray(oosEq) ? oosEq : [];
    if (!Array.isArray(oosEq) || !oosEq.length) return isEq;
    const carry = isEq[isEq.length - 1];
    return [...isEq, ...oosEq.map(v => v + carry)];
  }

  // Animated sparkline: gradient area + glowing stroke that draws itself in. Vector SVG, so it is crisp at any DPI.
  function sparkSvg(eq, w = 200, h = 22, o = {}) {
    if (!Array.isArray(eq) || eq.length < 2) return '';
    const id = `gxs${++uid}`, pad = o.pad ?? 2;
    const lo = Math.min(0, ...eq), hi = Math.max(0, ...eq), span = (hi - lo) || 1;
    const X = i => i / (eq.length - 1) * w, Y = v => h - pad - (v - lo) / span * (h - pad * 2);
    const line = eq.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join('');
    const last = eq[eq.length - 1], color = last >= 0 ? POS : NEG, zero = Y(0).toFixed(1);
    const delay = o.delay || 0;
    return `<svg class="gx-sp" viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none" aria-hidden="true" style="--d:${delay}ms">
      <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".38"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
      <line x1="0" y1="${zero}" x2="${w}" y2="${zero}" stroke="#4a3d86" stroke-dasharray="2 3" vector-effect="non-scaling-stroke"/>
      <path class="gx-sp-area" d="${line}L${w},${zero}L0,${zero}Z" fill="url(#${id})"/>
      <path class="gx-sp-glow" d="${line}" fill="none" stroke="${color}" stroke-width="3" opacity=".35" vector-effect="non-scaling-stroke" pathLength="1"/>
      <path class="gx-sp-line" d="${line}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" pathLength="1"/></svg>`;
  }

  const GX_CSS = `
@keyframes gxRowIn{from{opacity:0;transform:translateX(-14px) scale(.98)}to{opacity:1;transform:none}}
@keyframes gxFadeUp{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
@keyframes gxDraw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
@keyframes gxArea{from{opacity:0}to{opacity:1}}
@keyframes gxPulse{0%,100%{box-shadow:0 0 0 0 rgba(20,241,149,.0)}50%{box-shadow:0 0 14px 1px rgba(20,241,149,.35)}}
@keyframes gxSheen{from{background-position:-200% 0}to{background-position:200% 0}}
@keyframes gxRing{from{stroke-dashoffset:var(--c)}to{stroke-dashoffset:var(--o)}}
@keyframes gxBar{from{transform:scaleX(0)}to{transform:scaleX(1)}}
.gx-sp-line,.gx-sp-glow{stroke-dasharray:1;stroke-dashoffset:1;animation:gxDraw 1.1s cubic-bezier(.3,.7,.2,1) forwards;animation-delay:var(--d,0ms)}
.gx-sp-area{opacity:0;animation:gxArea .9s ease forwards;animation-delay:calc(var(--d,0ms) + .5s)}
.gx-noanim .gx-sp-line,.gx-noanim .gx-sp-glow{animation:none;stroke-dashoffset:0}
.gx-noanim .gx-sp-area{animation:none;opacity:1}
@media (prefers-reduced-motion:reduce){.gx-sp-line,.gx-sp-glow{animation:none;stroke-dashoffset:0}.gx-sp-area{animation:none;opacity:1}#gdWorkspace *{animation-duration:.01ms!important}}
#gdWorkspace{grid-template-columns:390px minmax(0,1fr)}
@media(max-width:1100px){#gdWorkspace{grid-template-columns:1fr}}
#gdWorkspace .gd-panel{background:linear-gradient(160deg,rgba(153,69,255,.10),rgba(23,18,54,.96) 38%,rgba(0,194,255,.04));box-shadow:0 0 0 1px rgba(153,69,255,.10),0 12px 40px rgba(8,4,26,.55)}
.gd-lb{display:flex;flex-direction:column;position:sticky;top:8px;align-self:start;max-height:calc(100vh - 24px)}
.gd-tools{display:flex;flex-direction:column;gap:7px;margin-bottom:8px}
.gd-search{width:100%;box-sizing:border-box;background:#120d2e;border:1px solid #3a2f6e;border-radius:8px;color:var(--text,#fff);padding:6px 9px;font:inherit;font-size:11px}
.gd-search:focus{outline:none;border-color:#9945FF;box-shadow:0 0 0 2px rgba(153,69,255,.25)}
.gd-seg{display:flex;flex-wrap:wrap;gap:5px}
.gd-seg button{background:#1b1640;border:1px solid #3a2f6e;color:var(--muted,#b4acd9);border-radius:999px;padding:3px 9px;font:inherit;font-size:10px;cursor:pointer;transition:all .18s}
.gd-seg button:hover{border-color:#9945FF;color:#fff}
.gd-seg button.on{background:linear-gradient(90deg,rgba(153,69,255,.5),rgba(0,194,255,.35));border-color:#9945FF;color:#fff;box-shadow:0 0 12px rgba(153,69,255,.35)}
.gd-seg .gd-lbl{font-size:9px;letter-spacing:.12em;text-transform:uppercase;color:#7d74b0;align-self:center;margin-right:2px}
#gdList{max-height:none;flex:1;min-height:200px;overflow-y:auto;position:relative}
#gdList::-webkit-scrollbar{width:6px}#gdList::-webkit-scrollbar-thumb{background:#3a2f6e;border-radius:3px}
#gdList button.gd-row-b{display:grid;grid-template-columns:34px minmax(0,1fr) 64px;gap:2px 8px;margin-bottom:5px;padding:8px 8px 6px;border:1px solid #2a2358;background:rgba(27,22,64,.65);position:relative;overflow:hidden;transition:border-color .2s,background .2s,transform .2s,box-shadow .2s}
#gdList button.gd-row-b::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--fc,#9945FF);opacity:.8}
#gdList button.gd-row-b:hover{background:rgba(153,69,255,.2);border-color:#9945FF;transform:translateX(3px);box-shadow:0 0 18px rgba(153,69,255,.28)}
#gdList button.gd-row-b.on{border-color:#14F195;background:linear-gradient(90deg,rgba(20,241,149,.13),rgba(153,69,255,.12));box-shadow:0 0 20px rgba(20,241,149,.2)}
#gdList button.gd-row-b.on::after{content:"";position:absolute;inset:0;background:linear-gradient(100deg,transparent 30%,rgba(255,255,255,.07) 50%,transparent 70%);background-size:200% 100%;animation:gxSheen 3.2s linear infinite;pointer-events:none}
#gdList.gx-anim button.gd-row-b{animation:gxRowIn .5s cubic-bezier(.2,.8,.2,1) both;animation-delay:var(--i,0ms)}
.gd-medal{width:30px;height:30px;display:grid;place-items:center;font-size:11px;font-weight:700;border-radius:50%;color:var(--muted,#b4acd9);border:1px solid #3a2f6e;background:#120d2e}
.gd-medal.m1{background:radial-gradient(circle at 30% 25%,#fff3b0,#f5b942 55%,#9a6a10);color:#3b2600;border-color:#ffe08a;box-shadow:0 0 14px rgba(245,185,66,.55)}
.gd-medal.m2{background:radial-gradient(circle at 30% 25%,#ffffff,#c9d2e3 55%,#7c8499);color:#23283a;border-color:#e6ecf7;box-shadow:0 0 12px rgba(201,210,227,.4)}
.gd-medal.m3{background:radial-gradient(circle at 30% 25%,#ffd7b0,#d9843b 55%,#7a3d12);color:#331700;border-color:#f0b27a;box-shadow:0 0 12px rgba(217,132,59,.4)}
.gd-rowchips{display:flex;flex-wrap:wrap;gap:3px;margin-top:3px}
.gd-mchip{font-size:9px;border-radius:4px;padding:1px 5px;background:rgba(255,255,255,.05);border:1px solid #3a2f6e;color:#d8d2f5;white-space:nowrap}
.gd-mchip.fam{border-color:var(--fc);color:var(--fc);background:color-mix(in srgb,var(--fc) 12%,transparent)}
.gd-score{grid-column:2/4;height:4px;border-radius:3px;background:#120d2e;margin-top:5px;overflow:hidden}
.gd-score i{display:block;height:100%;transform-origin:left;border-radius:3px;background:linear-gradient(90deg,#9945FF,#00C2FF,#14F195);animation:gxBar .9s cubic-bezier(.2,.8,.2,1) both;animation-delay:calc(var(--i,0ms) + 200ms)}
.gd-score i.neg{background:linear-gradient(90deg,#FF5C8A,#9945FF)}
.gd-noanim .gd-score i{animation:none}
#gdList .gd-mini{grid-column:1/4;margin-top:4px;height:26px}
#gdList .gd-ret{font-size:12px;font-weight:700}
.gd-preview{margin-top:8px;border:1px solid #3a2f6e;border-radius:10px;padding:8px 10px;background:rgba(18,13,46,.85);min-height:88px;font-size:10px;color:var(--muted,#b4acd9)}
.gd-preview .gd-pv-h{display:flex;justify-content:space-between;color:#fff;margin-bottom:3px}
.gd-preview .gd-pv-g{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin-top:4px}
.gd-preview .gd-pv-g b{display:block;color:#fff;font-size:11px;font-weight:600}
.gd-empty{text-align:center;padding:26px 10px;color:var(--muted,#b4acd9);font-size:11px}
.gd-empty svg{display:block;margin:0 auto 10px;opacity:.9}
.gd-hero{position:relative;border-radius:12px;overflow:hidden;padding:14px 16px;margin:-2px -2px 0;background:linear-gradient(135deg,rgba(153,69,255,.22),rgba(0,194,255,.08) 60%,rgba(20,241,149,.08));border:1px solid rgba(153,69,255,.35)}
.gd-hero canvas{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;opacity:.8}
.gd-hero>*:not(canvas){position:relative}
.gd-hero .gd-head{animation:gxFadeUp .6s both}
.gd-title{background:linear-gradient(90deg,#fff,#C9A7FF 70%);-webkit-background-clip:text;background-clip:text;color:transparent}
.gd-big{text-shadow:0 0 24px currentColor}
.gd-ring{display:flex;gap:10px;align-items:center;margin-top:10px;flex-wrap:wrap}
.gd-ring svg{flex:none}
.gd-gate-chips{display:flex;flex-wrap:wrap;gap:5px;flex:1;min-width:200px}
.gd-gate-chips span{font-size:9px;padding:2px 7px;border-radius:5px;border:1px solid;animation:gxFadeUp .5s both}
.gd-gate-chips .p{color:#14F195;border-color:#14F19555;background:#14F19512}
.gd-gate-chips .f{color:#FF5C8A;border-color:#FF5C8A55;background:#FF5C8A12}
.gd-kpi{position:relative;overflow:hidden;transition:transform .2s,border-color .2s,box-shadow .2s;animation:gxFadeUp .55s both;animation-delay:var(--i,0ms)}
.gd-kpi:hover{transform:translateY(-2px);border-color:#9945FF;box-shadow:0 6px 22px rgba(153,69,255,.28)}
.gd-kpi .gd-meter{display:block;height:3px;margin-top:6px;border-radius:2px;background:#120d2e;overflow:hidden}
.gd-kpi .gd-meter i{display:block;height:100%;transform-origin:left;background:linear-gradient(90deg,#9945FF,#14F195);animation:gxBar .9s .3s cubic-bezier(.2,.8,.2,1) both}
.gd-kpi .gd-meter.neg i{background:linear-gradient(90deg,#9945FF,#FF5C8A)}
.gd-secs>*{animation:gxFadeUp .6s both}
.gd-replay{background:transparent;border:1px solid #3a2f6e;color:var(--muted,#b4acd9);border-radius:6px;font:inherit;font-size:10px;padding:2px 8px;cursor:pointer;margin-left:8px}
.gd-replay:hover{border-color:#00C2FF;color:#fff}
.gd-eqline,.gd-eqglow{stroke-dasharray:1;stroke-dashoffset:1;animation:gxDraw 1.8s cubic-bezier(.3,.7,.2,1) .15s forwards}
.gd-eqfill{opacity:0;animation:gxArea 1s ease 1.1s forwards}
@keyframes gxArea35{from{opacity:0}to{opacity:.35}}
.gd-ddfill{opacity:0;animation:gxArea35 1s ease 1.3s forwards}
.gd-barx{transform-origin:left;animation:gxBar .8s cubic-bezier(.2,.8,.2,1) both}
@media (prefers-reduced-motion:reduce){.gd-eqline,.gd-eqglow{animation:none;stroke-dashoffset:0}.gd-eqfill{animation:none;opacity:1}.gd-ddfill{animation:none;opacity:.35}}
`;
  const gxStyle = document.createElement('style');
  gxStyle.textContent = GX_CSS;
  document.head.appendChild(gxStyle);

  // ---------- Big equity + underwater chart with hover ----------
  function equityChart(host, isDays, oosDays) {
    const days = [...isDays.map(d => ({...d, oos: false})), ...oosDays.map(d => ({...d, oos: true}))];
    if (days.length < 2) { host.innerHTML = '<div class="gd-note">No daily return series was saved for this candidate.</div>'; return; }
    let eq = 1, peak = 1;
    const pts = days.map(d => { eq *= 1 + Number(d.return || 0); peak = Math.max(peak, eq); return {date: d.date, oos: d.oos, eq: (eq - 1) * 100, dd: (eq / peak - 1) * 100, ret: Number(d.return || 0) * 100}; });
    const W = 1000, H = 360, L = 56, R = 16, T = 18, EQB = 250, DDT = 272, B = 336;
    const lo = Math.min(0, ...pts.map(p => p.eq)), hi = Math.max(0, ...pts.map(p => p.eq)), pad = Math.max(0.5, (hi - lo) * 0.08);
    const ymin = lo - pad, ymax = hi + pad, ddmin = Math.min(-0.5, ...pts.map(p => p.dd));
    const x = i => L + i / (pts.length - 1) * (W - L - R);
    const y = v => T + (ymax - v) / (ymax - ymin) * (EQB - T);
    const yd = v => DDT + (v / ddmin) * (B - DDT);
    const split = isDays.length;
    let svg = '';
    for (let k = 0; k <= 4; k++) {
      const v = ymin + (ymax - ymin) * k / 4, yy = y(v);
      svg += `<line x1="${L}" y1="${yy.toFixed(1)}" x2="${W - R}" y2="${yy.toFixed(1)}" stroke="#2a2358"/><text x="${L - 6}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#9d95c8">${v.toFixed(1)}%</text>`;
    }
    if (split > 0 && split < pts.length) {
      const sx = x(split - 0.5);
      svg += `<rect x="${sx.toFixed(1)}" y="${T}" width="${(W - R - sx).toFixed(1)}" height="${B - T}" fill="var(--blue,#00C2FF)" opacity=".06"/>`;
      svg += `<line x1="${sx.toFixed(1)}" y1="${T}" x2="${sx.toFixed(1)}" y2="${B}" stroke="var(--blue,#00C2FF)" stroke-dasharray="4 4" opacity=".7"/>`;
      svg += `<text x="${(sx - 6).toFixed(1)}" y="${T + 11}" text-anchor="end" font-size="10" fill="#b4acd9">IN-SAMPLE</text><text x="${(sx + 6).toFixed(1)}" y="${T + 11}" font-size="10" fill="var(--blue,#00C2FF)">OUT-OF-SAMPLE</text>`;
    }
    svg += `<line x1="${L}" y1="${y(0).toFixed(1)}" x2="${W - R}" y2="${y(0).toFixed(1)}" stroke="#7d74b0" stroke-dasharray="3 4"/>`;
    const line = pts.map((p, i) => `${x(i).toFixed(1)},${y(p.eq).toFixed(1)}`).join(' ');
    svg += `<defs><linearGradient id="gdFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#14F195" stop-opacity=".35"/><stop offset="1" stop-color="#14F195" stop-opacity="0"/></linearGradient><linearGradient id="gdStroke" gradientUnits="userSpaceOnUse" x1="${L}" y1="0" x2="${W - R}" y2="0"><stop offset="0" stop-color="#9945FF"/><stop offset=".55" stop-color="#00C2FF"/><stop offset="1" stop-color="#14F195"/></linearGradient><filter id="gdGlow" x="-5%" y="-20%" width="110%" height="140%"><feGaussianBlur stdDeviation="4"/></filter></defs>`;
    const pathD = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.eq).toFixed(1)}`).join('');
    svg += `<polygon class="gd-eqfill" points="${x(0).toFixed(1)},${y(0).toFixed(1)} ${line} ${x(pts.length - 1).toFixed(1)},${y(0).toFixed(1)}" fill="url(#gdFill)"/>`;
    svg += `<path class="gd-eqglow" d="${pathD}" fill="none" stroke="url(#gdStroke)" stroke-width="6" opacity=".55" filter="url(#gdGlow)" pathLength="1"/>`;
    svg += `<path class="gd-eqline" d="${pathD}" fill="none" stroke="url(#gdStroke)" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" pathLength="1"/>`;
    svg += `<text x="${L}" y="${DDT - 6}" font-size="10" fill="#b4acd9">DAILY-CLOSE DRAWDOWN · ${ddmin.toFixed(2)}% max</text>`;
    const dd = pts.map((p, i) => `${x(i).toFixed(1)},${yd(p.dd).toFixed(1)}`).join(' ');
    svg += `<polygon points="${x(0).toFixed(1)},${DDT} ${dd} ${x(pts.length - 1).toFixed(1)},${DDT}" fill="var(--red,#FF5C8A)" opacity=".35" class="gd-ddfill"/><line x1="${L}" y1="${DDT}" x2="${W - R}" y2="${DDT}" stroke="#4a3d86"/>`;
    svg += `<text x="${L}" y="${H - 6}" font-size="10" fill="#9d95c8">${esc(pts[0].date)}</text><text x="${W - R}" y="${H - 6}" text-anchor="end" font-size="10" fill="#9d95c8">${esc(pts[pts.length - 1].date)}</text>`;
    svg += `<line id="gdCross" x1="0" y1="${T}" x2="0" y2="${B}" stroke="#ffffff" opacity="0"/><circle id="gdDot" r="4" fill="var(--amber,#C9A7FF)" opacity="0"/>`;
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Cumulative return and drawdown of the selected candidate, in-sample then out-of-sample">${svg}<rect id="gdHit" x="${L}" y="${T}" width="${W - L - R}" height="${B - T}" fill="transparent"/></svg><div class="gd-tip" id="gdTip"></div>`;
    const svgEl = host.querySelector('svg'), tip = host.querySelector('#gdTip'), cross = host.querySelector('#gdCross'), dot = host.querySelector('#gdDot');
    const move = ev => {
      const box = svgEl.getBoundingClientRect(), sx = (ev.clientX - box.left) / box.width * W;
      const i = Math.max(0, Math.min(pts.length - 1, Math.round((sx - L) / (W - L - R) * (pts.length - 1))));
      const p = pts[i], px = x(i);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('opacity', '.25');
      dot.setAttribute('cx', px); dot.setAttribute('cy', y(p.eq)); dot.setAttribute('opacity', '1');
      tip.style.display = 'block';
      tip.style.left = `${px / W * box.width}px`; tip.style.top = `${y(p.eq) / H * box.height}px`;
      tip.innerHTML = `${esc(p.date)} · ${p.oos ? 'Validation' : 'IS'}<br>Cumulative <b>${pct(p.eq)}</b> · day ${pct(p.ret)}<br>Drawdown ${p.dd.toFixed(2)}%`;
    };
    svgEl.addEventListener('mousemove', move);
    svgEl.addEventListener('mouseleave', () => { tip.style.display = 'none'; cross.setAttribute('opacity', '0'); dot.setAttribute('opacity', '0'); });
  }

  function monteCarloChart(mc) {
    if (!mc?.available || !mc.return_histogram) return `<div class="gd-note">${esc(mc?.reason || 'Monte Carlo is not available for this candidate.')}</div>`;
    let edges = mc.return_histogram.edges_pct || [], counts = mc.return_histogram.counts || [];
    const p = mc.net_return_pct_percentiles || {};
    // Runs created before the histogram fix stored edges x100; detect and rescale for display.
    const p95 = Math.abs(Number(p['95'] || 0)), p5 = Math.abs(Number(p['5'] || 0)), maxEdge = Math.max(...edges.map(Math.abs));
    if (maxEdge > 20 * Math.max(1, p95, p5)) edges = edges.map(e => e / 100);
    if (edges.length !== counts.length + 1 || !counts.length) return '';
    const W = 480, H = 210, L = 34, R = 8, T = 10, B = 30, min = edges[0], max = edges[edges.length - 1], top = Math.max(...counts, 1);
    const x = v => L + (v - min) / ((max - min) || 1) * (W - L - R);
    let svg = '';
    counts.forEach((c, i) => {
      const x0 = x(edges[i]), x1 = x(edges[i + 1]), h = c / top * (H - T - B);
      const mid = (edges[i] + edges[i + 1]) / 2;
      svg += `<rect x="${(x0 + 0.5).toFixed(1)}" y="${(H - B - h).toFixed(1)}" width="${Math.max(0.5, x1 - x0 - 1).toFixed(1)}" height="${h.toFixed(1)}" fill="${mid < 0 ? 'var(--red,#FF5C8A)' : 'var(--amber,#C9A7FF)'}" opacity=".75"/>`;
    });
    for (const [k, label] of [['5', 'P5'], ['50', 'P50'], ['95', 'P95']]) {
      const v = Number(p[k]); if (!isFinite(v) || v < min || v > max) continue;
      svg += `<line x1="${x(v).toFixed(1)}" y1="${T}" x2="${x(v).toFixed(1)}" y2="${H - B}" stroke="#ffffff" stroke-dasharray="3 3" opacity=".55"/><text x="${x(v).toFixed(1)}" y="${T + 9}" text-anchor="middle" font-size="9" fill="#ffffff">${label} ${v.toFixed(1)}%</text>`;
    }
    if (min < 0 && max > 0) svg += `<line x1="${x(0).toFixed(1)}" y1="${T}" x2="${x(0).toFixed(1)}" y2="${H - B}" stroke="#7d74b0"/>`;
    svg += `<text x="${L}" y="${H - 10}" font-size="10" fill="#9d95c8">${min.toFixed(1)}%</text><text x="${W - R}" y="${H - 10}" text-anchor="end" font-size="10" fill="#9d95c8">${max.toFixed(1)}%</text>`;
    const ddp = mc.max_drawdown_pct_percentiles || {};
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Monte Carlo distribution of Validation net return">${svg}</svg>
      <div class="gd-note">${Number(mc.iterations || 0).toLocaleString()} bootstrap paths · ${n2(mc.probability_negative_return_pct, 1)}% end below zero · 95% worst drawdown ${n2(Math.abs(Number(ddp['5'])), 2)}%</div>`;
  }

  function wfoChart(wfo) {
    const sets = [['Anchored', wfo?.folds || []], ['Rolling', wfo?.rolling_folds || []]].filter(([, f]) => f.length);
    if (!sets.length) return '<div class="gd-note">No retrospective temporal stability test folds were usable for this candidate (history too short for the requested folds).</div>';
    const all = sets.flatMap(([, f]) => f.map(x => Number(x.test_metrics?.net_return_pct || 0)));
    const span = Math.max(0.5, ...all.map(Math.abs));
    const W = 480, rowH = 18, L = 70, R = 52;
    let svg = '', yy = 4;
    for (const [name, folds] of sets) {
      svg += `<text x="0" y="${yy + 11}" font-size="10" fill="#b4acd9">${name.toUpperCase()}</text>`; yy += 16;
      for (const f of folds) {
        const v = Number(f.test_metrics?.net_return_pct || 0), mid = L + (W - L - R) / 2, w = Math.abs(v) / span * (W - L - R) / 2;
        svg += `<text x="${L - 8}" y="${yy + 12}" text-anchor="end" font-size="10" fill="#9d95c8">fold ${f.fold}</text>`;
        svg += `<rect x="${(v >= 0 ? mid : mid - w).toFixed(1)}" y="${yy + 3}" width="${Math.max(1, w).toFixed(1)}" height="${rowH - 6}" rx="2" fill="${v >= 0 ? 'var(--green,#14F195)' : 'var(--red,#FF5C8A)'}" opacity=".8"/>`;
        svg += `<line x1="${mid}" y1="${yy}" x2="${mid}" y2="${yy + rowH}" stroke="#4a3d86"/>`;
        svg += `<text x="${W - 2}" y="${yy + 12}" text-anchor="end" font-size="10" fill="#ffffff">${pct(v, 1)}</text>`;
        yy += rowH;
      }
      yy += 6;
    }
    const agg = wfo?.aggregate;
    return `<svg viewBox="0 0 ${W} ${yy}" role="img" aria-label="Temporal stability out-of-sample test results per fold">${svg}</svg>
      <div class="gd-note">${agg ? `Anchored aggregate ${pct(agg.net_return_pct)} · max drawdown ${n2(agg.max_drawdown_pct)}% · ${agg.test_days} test days` : 'Each fold tests the following unseen period.'}</div>`;
  }

  function monthlyHeat(days) {
    const months = new Map();
    for (const d of days) { const k = String(d.date).slice(0, 7); months.set(k, (months.get(k) ?? 1) * (1 + Number(d.return || 0))); }
    if (!months.size) return '';
    const years = [...new Set([...months.keys()].map(k => k.slice(0, 4)))].sort();
    const vals = [...months.values()].map(v => (v - 1) * 100), span = Math.max(0.5, ...vals.map(Math.abs));
    const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    let html = `<div class="gd-heat" style="grid-template-columns:44px repeat(12,minmax(0,1fr))"><div></div>${names.map(m => `<div style="color:#9d95c8">${m}</div>`).join('')}`;
    for (const y of years) {
      html += `<div style="color:#b4acd9;text-align:left">${y}</div>`;
      for (let m = 1; m <= 12; m++) {
        const k = `${y}-${String(m).padStart(2, '0')}`;
        if (!months.has(k)) { html += '<div style="background:#1e1846"></div>'; continue; }
        const v = (months.get(k) - 1) * 100, a = (0.15 + 0.7 * Math.min(1, Math.abs(v) / span)).toFixed(2);
        html += `<div title="${k}: ${pct(v)}" style="background:${v >= 0 ? `rgba(166,243,75,${a})` : `rgba(255,107,103,${a})`};color:#171236">${v.toFixed(1)}</div>`;
      }
    }
    return html + '</div>';
  }

  function positivesFailing(r) {
    const checks = r.robustness?.checks || [];
    const m = r.oos_metrics || {}, im = r.is_metrics || {};
    const pos = checks.filter(c => c.passed).map(c => `${c.label}: ${fmtVal(c.value)}`);
    const neg = checks.filter(c => !c.passed).map(c => `${c.label}: ${fmtVal(c.value)} (needs ${fmtVal(c.threshold)})`);
    if (isFinite(im.net_return_pct) && isFinite(m.net_return_pct)) {
      (im.net_return_pct > 0 && m.net_return_pct > 0 ? pos : neg).push(`IS ${pct(im.net_return_pct)} → Validation ${pct(m.net_return_pct)}`);
    }
    if (isFinite(m.trades) && m.trades < 30) neg.push(`Only ${m.trades} Validation trades; statistics are fragile`);
    const list = (items, cls, mark) => items.length ? items.map(t => `<div><span class="${cls}">${mark}</span><span>${esc(t)}</span></div>`).join('') : '<div><em>None</em></div>';
    return `<div class="gd-row" style="margin-top:0"><div><p class="gd-label">Positives</p><div class="gd-list">${list(pos, 'ok', '✓')}</div></div><div><p class="gd-label">Failing / caution</p><div class="gd-list">${list(neg, 'bad', '✕')}</div></div></div>`;
  }

  // ---------- Leaderboard state (survives re-renders so sorting/filtering is not lost on selection) ----------
  const lbui = {sort: 'rank', filters: new Set(), q: '', lastRun: null};
  const SORTS = [['rank', 'Rank'], ['ret', 'Validation return'], ['dd', 'Drawdown'], ['trades', 'Trades'], ['pf', 'Profit factor']];
  const FILTERS = [['passed', 'Passed gates'], ['pos', 'Net positive'], ['lowdd', 'Low drawdown']];
  const metric = (c, k) => Number(c?.oos_metrics?.[k]);
  const ddAbs = c => { const v = Math.abs(metric(c, 'max_drawdown_pct')); return isFinite(v) ? v : Infinity; };
  const num = v => isFinite(v) ? v : -Infinity;

  function medal(rank) {
    return `<span class="gd-medal${rank <= 3 ? ` m${rank}` : ''}" title="Databank rank #${rank}">${rank <= 3 ? rank : `#${rank}`}</span>`;
  }

  const MODULAR_FC = '#00C2FF';

  function rowChips(c) {
    const st = c.strategy || {};
    if (window.snModularGp?.isModular(st)) {
      const chips = [`<span class="gd-mchip fam" style="--fc:${MODULAR_FC}">MODULAR GP</span>`];
      (st.entry_conditions || []).slice(0, 3).forEach(cond => chips.push(`<span class="gd-mchip">${esc(window.snModularGp.blockLabel(cond))}</span>`));
      return chips.join('');
    }
    const fc = famColor(st.family);
    const chips = [`<span class="gd-mchip fam" style="--fc:${fc}">${esc(st.family || 'genome')}</span>`];
    Object.entries(st.params || {}).slice(0, 3).forEach(([k, v]) => chips.push(`<span class="gd-mchip">${esc(PARAM_LABELS[k] || k)} ${esc(v)}</span>`));
    return chips.join('');
  }

  function rowHtml(c, i, maxAbs, rank, animate) {
    const ret = metric(c, 'net_return_pct');
    const passColor = c.passed_all_validation_gates === true ? POS : c.passed_all_validation_gates === false ? NEG : '#7d74b0';
    const w = isFinite(ret) ? Math.max(3, Math.min(100, Math.abs(ret) / maxAbs * 100)) : 0;
    const delay = animate ? Math.min(i, 24) * 45 : 0;
    return `<button type="button" data-rank="${Number(c.rank)}" class="gd-row-b ${Number(c.rank) === rank ? 'on' : ''}" style="--fc:${window.snModularGp?.isModular(c.strategy) ? MODULAR_FC : famColor(c.strategy?.family)};--i:${delay}ms">
      ${medal(Number(c.rank))}
      <span style="min-width:0"><span class="gd-id"><span class="gd-pass" style="background:${passColor};box-shadow:0 0 6px ${passColor}"></span>${esc(c.genome_id || '—')}</span><span class="gd-rowchips">${rowChips(c)}</span></span>
      <span class="gd-ret ${sign(ret)}">${animate ? cu(ret, {dec: 1, suf: '%', plus: true, delay, dur: 800}) : pct(ret, 1)}</span>
      <span class="gd-mini">${sparkSvg(stitchEquity(c.is_equity, c.oos_equity), 220, 26, {delay: delay + 150})}</span>
      <span class="gd-score" title="Bar length is the genome's Validation return relative to the best in this databank"><i class="${ret < 0 ? 'neg' : ''}" style="width:${w.toFixed(0)}%"></i></span>
    </button>`;
  }

  function previewHtml(c) {
    if (!c) return '<div class="gd-empty" style="padding:10px">Hover a genome for a quick preview.</div>';
    const m = c.oos_metrics || {}, ret = Number(m.net_return_pct);
    const label = window.snModularGp?.isModular(c.strategy) ? 'Modular GP' : (c.strategy?.family || '');
    return `<div class="gd-pv-h"><span>${esc(c.genome_id || '—')} · ${esc(label)}</span><span class="${sign(ret)}" style="color:${ret >= 0 ? POS : NEG}">${pct(ret)}</span></div>
      ${sparkSvg(stitchEquity(c.is_equity, c.oos_equity), 260, 40, {pad: 3})}
      <div class="gd-pv-g"><div>PF<b>${n2(m.profit_factor)}</b></div><div>Max DD<b>${n2(Math.abs(m.max_drawdown_pct))}%</b></div><div>Trades<b>${m.trades ?? '—'}</b></div><div>Win rate<b>${n2(m.win_rate_pct, 1)}%</b></div></div>`;
  }

  function emptyState(msg, sub) {
    return `<div class="gd-empty"><svg width="84" height="84" viewBox="0 0 84 84" aria-hidden="true"><circle cx="42" cy="42" r="30" fill="none" stroke="#3a2f6e" stroke-dasharray="3 5"/><circle cx="42" cy="42" r="18" fill="none" stroke="#9945FF" stroke-opacity=".6"/><circle cx="42" cy="42" r="5" fill="#00C2FF"/><circle r="4" fill="#14F195"><animateMotion dur="4s" repeatCount="indefinite" path="M42,12 a30,30 0 1,1 -0.01,0"/></circle></svg><div style="color:#fff;font-size:12px">${esc(msg)}</div><div style="margin-top:4px">${esc(sub || '')}</div></div>`;
  }

  // Ambient particle field behind the hero. Backing store is >= 2x CSS pixels so it stays sharp on HiDPI screens.
  function heroCanvas(cv) {
    if (!cv || REDUCED) return;
    const ctx = cv.getContext('2d');
    const scale = Math.max(2, window.devicePixelRatio || 1);
    let W = 0, H = 0;
    const fit = () => { const b = cv.getBoundingClientRect(); W = Math.max(1, b.width); H = Math.max(1, b.height); cv.width = Math.round(W * scale); cv.height = Math.round(H * scale); };
    fit();
    const cols = ['153,69,255', '0,194,255', '20,241,149'];
    const P = Array.from({length: 34}, () => ({x: Math.random(), y: Math.random(), vx: (Math.random() - .5) * .00006, vy: (Math.random() - .5) * .00006, r: .6 + Math.random() * 1.6, c: cols[(Math.random() * 3) | 0], ph: Math.random() * 6.28}));
    let last = performance.now();
    const frame = now => {
      if (!cv.isConnected) return;
      requestAnimationFrame(frame);
      if (document.hidden) { last = now; return; }
      const dt = Math.min(50, now - last); last = now;
      if (cv.width !== Math.round(W * scale)) fit();
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.clearRect(0, 0, W, H);
      for (const p of P) { p.x = (p.x + p.vx * dt + 1) % 1; p.y = (p.y + p.vy * dt + 1) % 1; p.ph += dt * .002; }
      for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) {
        const dx = (P[i].x - P[j].x) * W, dy = (P[i].y - P[j].y) * H, d = Math.hypot(dx, dy);
        if (d < 90) { ctx.strokeStyle = `rgba(153,69,255,${(.16 * (1 - d / 90)).toFixed(3)})`; ctx.lineWidth = .6; ctx.beginPath(); ctx.moveTo(P[i].x * W, P[i].y * H); ctx.lineTo(P[j].x * W, P[j].y * H); ctx.stroke(); }
      }
      for (const p of P) { const a = .35 + .35 * Math.sin(p.ph); ctx.fillStyle = `rgba(${p.c},${a.toFixed(2)})`; ctx.shadowColor = `rgba(${p.c},.9)`; ctx.shadowBlur = 8; ctx.beginPath(); ctx.arc(p.x * W, p.y * H, p.r, 0, 6.2832); ctx.fill(); }
      ctx.shadowBlur = 0;
    };
    requestAnimationFrame(frame);
  }

  function gateRing(checks) {
    if (!checks.length) return '';
    const passed = checks.filter(c => c.passed).length, R = 22, C = 2 * Math.PI * R, off = C * (1 - passed / checks.length);
    const col = passed === checks.length ? POS : passed / checks.length >= .5 ? '#00C2FF' : NEG;
    return `<svg width="64" height="64" viewBox="0 0 64 64" role="img" aria-label="${passed} of ${checks.length} validation gates passed"><circle cx="32" cy="32" r="${R}" fill="none" stroke="#2a2358" stroke-width="5"/><circle cx="32" cy="32" r="${R}" fill="none" stroke="${col}" stroke-width="5" stroke-linecap="round" stroke-dasharray="${C.toFixed(1)}" style="--c:${C.toFixed(1)};--o:${off.toFixed(1)};stroke-dashoffset:${off.toFixed(1)};animation:gxRing 1.2s cubic-bezier(.3,.7,.2,1) both" transform="rotate(-90 32 32)"/><text x="32" y="30" text-anchor="middle" font-size="13" font-weight="700" fill="#fff">${passed}/${checks.length}</text><text x="32" y="42" text-anchor="middle" font-size="7" fill="#9d95c8" letter-spacing=".1em">GATES</text></svg>`;
  }

  function render(r) {
    const host = document.getElementById('resultSummary');
    if (!host || !r || !r.selected_strategy) return;
    host.querySelector('#gdWorkspace')?.remove();
    const bank = r.candidate_leaderboard_oos || [];
    const rank = Number(r.candidate_rank || 1);
    const entry = bank.find(c => Number(c.rank) === rank) || {};
    const s = r.selected_strategy, m = r.oos_metrics || {}, im = r.is_metrics || {}, rb = r.robustness;
    const runId = r.run_id || (typeof selectedRun !== 'undefined' ? selectedRun : '');
    const animateList = lbui.lastRun !== runId;   // entrance animation only when a different run is opened
    lbui.lastRun = runId;
    const ws = document.createElement('div');
    ws.id = 'gdWorkspace';
    const maxAbs = Math.max(0.01, ...bank.map(c => Math.abs(metric(c, 'net_return_pct'))).filter(isFinite));
    const rowsHtml = bank.map((c, i) => rowHtml(c, i, maxAbs, rank, animateList)).join('');
    const ddMedian = (() => { const a = bank.map(ddAbs).filter(isFinite).sort((p, q) => p - q); return a.length ? a[Math.floor(a.length / 2)] : Infinity; })();
    const passedCount = bank.filter(c => c.passed_all_validation_gates === true).length;
    const isModularSel = window.snModularGp?.isModular(s);
    const chipList = isModularSel
      ? (s.entry_conditions || []).map(cond => `<span class="gd-chip" style="border-color:${MODULAR_FC}66">${esc(window.snModularGp.blockLabel(cond))}</span>`).join('')
        + `<span class="gd-chip" style="border-color:${MODULAR_FC}66">${esc(window.snModularGp.blockLabel(s.order_type))}</span>`
        + `<span class="gd-chip" style="border-color:${MODULAR_FC}66">${esc(window.snModularGp.blockLabel(s.exit_blocks?.sl_tp))}</span>`
      : Object.entries(s.params || {}).map(([k, v]) => `<span class="gd-chip" style="border-color:${famColor(s.family)}66">${esc(PARAM_LABELS[k] || k)} <b>${esc(v)}</b></span>`).join('');
    const params = isModularSel
      ? `<span class="gd-chip" style="border-color:${MODULAR_FC};color:${MODULAR_FC};background:${MODULAR_FC}1a">MODULAR GP</span>${chipList}`
      : `<span class="gd-chip" style="border-color:${famColor(s.family)};color:${famColor(s.family)};background:${famColor(s.family)}1a">${esc(s.family)}</span>${chipList}`;
    const blockTree = isModularSel ? window.snModularGp.blockTreeHtml(s) : '';
    const kpi = (label, value, cls = '', sub = '', meter = null, i = 0) => `<div class="gd-kpi" style="--i:${100 + i * 60}ms"><small>${label}</small><b class="${cls}">${value}</b>${sub ? `<span>${sub}</span>` : ''}${meter === null ? '' : `<i class="gd-meter ${cls === 'neg' ? 'neg' : ''}" title="Visual scale only"><i style="width:${Math.max(3, Math.min(100, meter * 100)).toFixed(0)}%"></i></i>`}</div>`;
    const checks = rb?.checks || [];
    const gateChips = checks.map((c, i) => `<span class="${c.passed ? 'p' : 'f'}" style="animation-delay:${300 + i * 50}ms" title="${esc(`${c.label}: ${fmtVal(c.value)} (threshold ${fmtVal(c.threshold)})`)}">${c.passed ? '✓' : '✕'} ${esc(c.label)}</span>`).join('');
    const recov = isFinite(m.net_return_pct) && m.max_drawdown_pct ? m.net_return_pct / Math.abs(m.max_drawdown_pct) : null;
    ws.innerHTML = `
      <aside class="gd-panel gd-lb"><p class="gd-label"><span>Genome leaderboard</span><span id="gdCount">${bank.length} genomes${bank.length ? ` · ${passedCount} passed gates` : ''}</span></p>
        <div class="gd-tools">
          <input class="gd-search" id="gdSearch" type="search" placeholder="Search genome ID or family…" value="${esc(lbui.q)}" aria-label="Search genomes">
          <div class="gd-seg" id="gdSort"><span class="gd-lbl">Sort</span>${SORTS.map(([k, l]) => `<button type="button" data-sort="${k}" class="${lbui.sort === k ? 'on' : ''}">${l}</button>`).join('')}</div>
          <div class="gd-seg" id="gdFilt"><span class="gd-lbl">Filter</span>${FILTERS.map(([k, l]) => `<button type="button" data-f="${k}" class="${lbui.filters.has(k) ? 'on' : ''}">${l}</button>`).join('')}</div>
        </div>
        <div id="gdList" class="${animateList ? 'gx-anim' : 'gd-noanim gx-noanim'}">${rowsHtml || emptyState('No genome databank for this run.', 'Start a New Test to evolve and rank strategy genomes.')}</div>
        <div class="gd-preview" id="gdPreview">${previewHtml(entry.rank ? entry : null)}</div>
      </aside>
      <section class="gd-panel">
        <div class="gd-hero"><canvas id="gdHeroCv" aria-hidden="true"></canvas>
          <div class="gd-head">
            <div><div class="gd-title">Genome ${esc(entry.genome_id || '')} <span style="color:#b4acd9;font-weight:400;-webkit-text-fill-color:#b4acd9">· rank #${rank}</span></div>
              <div class="gd-sub">${isModularSel ? esc(window.snModularGp.dnaLabel(s)) : esc(s.family)} · ${esc(r.dataset?.symbols?.[0] || 'XAUUSD')} ${esc(r.dataset?.timeframe || '')} · ${esc(r.run?.oos_start?.slice(0, 10) || '')} → ${esc(r.run?.oos_end?.slice(0, 10) || '')} Validation</div>
              <div class="gd-chips">${params}</div>
              ${rb ? `<span class="gd-verdict ${rb.passed ? 'pass' : 'fail'}" ${rb.passed ? 'style="animation:gxPulse 2.4s ease-in-out infinite"' : ''}>${rb.passed ? 'PASSED ALL VALIDATION GATES' : 'DID NOT PASS ALL GATES'}</span>` : ''}
              ${blockTree ? `<details style="margin-top:8px"><summary style="cursor:pointer;font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted,#b4acd9)">Full block tree</summary>${blockTree}</details>` : ''}</div>
            <div class="gd-big ${sign(m.net_return_pct)}">${cu(m.net_return_pct, {dec: 2, suf: '%', plus: true, dur: 1200})}<small>Validation NET RETURN · SIMULATED</small></div>
          </div>
          ${checks.length ? `<div class="gd-ring">${gateRing(checks)}<div class="gd-gate-chips">${gateChips}</div></div>` : ''}
        </div>
        <div class="gd-kpis">
          ${kpi('Profit factor', cu(m.profit_factor), m.profit_factor > 1 ? 'pos' : 'neg', '', Math.min(1, Number(m.profit_factor) / 3), 0)}
          ${kpi('Max drawdown', cu(m.max_drawdown_pct, {suf: '%'}), 'neg', '', Math.min(1, Math.abs(m.max_drawdown_pct) / 20), 1)}
          ${kpi('Sharpe', cu(m.sharpe_daily_annualized), sign(m.sharpe_daily_annualized), '', Math.min(1, Math.max(0, m.sharpe_daily_annualized) / 3), 2)}
          ${kpi('Sortino', cu(m.sortino_daily_annualized), sign(m.sortino_daily_annualized), '', Math.min(1, Math.max(0, m.sortino_daily_annualized) / 4), 3)}
          ${kpi('Win rate', cu(m.win_rate_pct, {dec: 1, suf: '%'}), '', '', Number(m.win_rate_pct) / 100, 4)}
          ${kpi('Validation trades', isFinite(m.trades) ? cu(m.trades, {dec: 0}) : '—', '', '', null, 5)}
          ${kpi('IS return', cu(im.net_return_pct, {plus: true, suf: '%'}), sign(im.net_return_pct), `${im.trades ?? '—'} IS trades`, null, 6)}
          ${kpi('Recovery', recov === null ? '—' : cu(recov), '', 'return / max DD', null, 7)}
          ${isFinite(m.stability_r2) ? kpi('Stability (R²)', cu(m.stability_r2, {dec: 3}), '', 'equity-curve smoothness', Number(m.stability_r2), 8) : ''}
          ${isFinite(m.sqn) ? kpi('SQN', cu(m.sqn), sign(m.sqn), 'system quality number', Math.min(1, Math.max(0, Number(m.sqn)) / 3), 9) : ''}
        </div>
        <div class="gd-secs">
        <p class="gd-label" style="animation-delay:.2s"><span>Equity · in-sample → out-of-sample</span><span>daily closes · hover for values<button class="gd-replay" type="button" id="gdReplay">↻ Replay</button></span></p>
        <div class="gd-chart" id="gdEquity"></div>
        <div class="gd-row" style="animation-delay:.5s">
          <div><p class="gd-label"><span>Monte Carlo · Validation net return</span></p>${monteCarloChart(r.monte_carlo)}</div>
          <div><p class="gd-label"><span>Temporal stability test folds</span></p>${wfoChart(r.wfo)}</div>
        </div>
        <div class="gd-row" style="animation-delay:.7s">
          <div><p class="gd-label"><span>Monthly returns (%)</span></p>${monthlyHeat([...(r.is_daily_returns || []), ...(r.oos_daily_returns || [])])}</div>
          <div>${positivesFailing(r)}</div>
        </div>
        </div>
        <div class="gd-actions"><button class="button secondary" type="button" data-gd="archive">ARCHIVE THIS GENOME</button><button class="button primary" type="button" data-gd="export">DEPLOY → MQL5 / PINE</button></div>
        <div class="gd-note">Historical simulation. Position sizing: ${esc(r.oos_metrics?.position_sizing?.mode || "unavailable")}. Validation was used for ranking, so confirm any candidate on fresh forward data. Educational only: not a forecast, not a trading signal.</div>
      </section>`;
    host.prepend(ws);
    const eqHost = ws.querySelector('#gdEquity');
    equityChart(eqHost, r.is_daily_returns || [], r.oos_daily_returns || []);
    ws.querySelector('#gdReplay').addEventListener('click', () => equityChart(eqHost, r.is_daily_returns || [], r.oos_daily_returns || []));
    runCountUps(ws);
    heroCanvas(ws.querySelector('#gdHeroCv'));

    // --- leaderboard sort / filter / search with FLIP reordering ---
    const list = ws.querySelector('#gdList'), rowEls = [...list.querySelectorAll('button[data-rank]')];
    const byRank = new Map(bank.map(c => [Number(c.rank), c]));
    const key = {rank: c => Number(c.rank), ret: c => -num(metric(c, 'net_return_pct')), dd: c => ddAbs(c), trades: c => -num(metric(c, 'trades')), pf: c => -num(metric(c, 'profit_factor'))};
    const passes = c => (!lbui.filters.has('passed') || c.passed_all_validation_gates === true) && (!lbui.filters.has('pos') || metric(c, 'net_return_pct') > 0) && (!lbui.filters.has('lowdd') || ddAbs(c) <= ddMedian)
      && (!lbui.q || `${c.genome_id} ${c.strategy?.family}`.toLowerCase().includes(lbui.q.toLowerCase()));
    function applyList(animate) {
      if (!rowEls.length) return;
      const before = new Map(rowEls.map(b => [b, b.style.display === 'none' ? null : b.getBoundingClientRect().top]));
      const order = [...rowEls].sort((a, b) => key[lbui.sort](byRank.get(Number(a.dataset.rank))) - key[lbui.sort](byRank.get(Number(b.dataset.rank))) || Number(a.dataset.rank) - Number(b.dataset.rank));
      let shown = 0;
      order.forEach(b => { list.appendChild(b); const ok = passes(byRank.get(Number(b.dataset.rank))); b.style.display = ok ? '' : 'none'; if (ok) shown++; });
      list.querySelector('.gd-empty.gd-nomatch')?.remove();
      if (!shown) list.insertAdjacentHTML('beforeend', emptyState('No genomes match these filters.', 'Clear a filter or change the search text.').replace('gd-empty', 'gd-empty gd-nomatch'));
      ws.querySelector('#gdCount').textContent = `${shown} of ${bank.length} genomes · ${passedCount} passed gates`;
      if (!animate || REDUCED) return;
      order.forEach(b => {
        const y0 = before.get(b); if (y0 === null || b.style.display === 'none') return;
        const dy = y0 - b.getBoundingClientRect().top;
        if (Math.abs(dy) > 1) b.animate([{transform: `translateY(${dy}px)`}, {transform: 'none'}], {duration: 420, easing: 'cubic-bezier(.2,.8,.2,1)'});
      });
    }
    applyList(false);
    ws.querySelector('#gdSort').addEventListener('click', ev => {
      const b = ev.target.closest('button[data-sort]'); if (!b) return;
      lbui.sort = b.dataset.sort; ws.querySelectorAll('#gdSort button').forEach(x => x.classList.toggle('on', x === b)); applyList(true);
    });
    ws.querySelector('#gdFilt').addEventListener('click', ev => {
      const b = ev.target.closest('button[data-f]'); if (!b) return;
      const k = b.dataset.f; lbui.filters.has(k) ? lbui.filters.delete(k) : lbui.filters.add(k); b.classList.toggle('on', lbui.filters.has(k)); applyList(true);
    });
    ws.querySelector('#gdSearch').addEventListener('input', ev => { lbui.q = ev.target.value; applyList(true); });
    // Hover shows a live preview of the genome under the cursor; leaving restores the selected one.
    const pv = ws.querySelector('#gdPreview');
    list.addEventListener('mouseover', ev => { const b = ev.target.closest('button[data-rank]'); if (b) pv.innerHTML = previewHtml(byRank.get(Number(b.dataset.rank))); });
    list.addEventListener('mouseleave', () => { pv.innerHTML = previewHtml(entry.rank ? entry : null); });
    list.addEventListener('click', async ev => {
      const b = ev.target.closest('button[data-rank]');
      if (!b || !runId) return;
      const target = Number(b.dataset.rank);
      list.querySelectorAll('button[data-rank]').forEach(x => x.classList.toggle('on', x === b));
      try {
        const report = await api(`/api/runs/${encodeURIComponent(runId)}/candidates/${encodeURIComponent(target)}`);
        report.run_id = report.run_id || runId;
        const scroll = list.scrollTop;
        renderResult(report);
        const nl = document.querySelector('#gdWorkspace #gdList'); if (nl) nl.scrollTop = scroll;
      } catch (e) { if (typeof toast === 'function') toast(e.message); }
    });
    ws.querySelector('[data-gd=archive]').addEventListener('click', async () => {
      const button = ws.querySelector('[data-gd=archive]');
      if (typeof archiveRunCandidate !== 'function' || button?.disabled) return;
      if (button) { button.disabled = true; button.textContent = 'ARCHIVING…'; }
      try { await archiveRunCandidate(runId, rank); }
      catch (_) {}
      finally { if (button) { button.disabled = false; button.textContent = 'ARCHIVE'; } }
    });
    ws.querySelector('[data-gd=export]').addEventListener('click', () => {
      if (window.snDeploy) window.snDeploy.deploy(runId, rank); else if (typeof goto === 'function') goto('export');
    });
  }

  window.snGx = {cu, runCountUps, sparkSvg, stitchEquity, famColor, REDUCED, esc};
  window.snGenomeDetail = {render};
  // The legacy renderProfitChart() lives inside a private IIFE, so global callers (showRun and the
  // Start-run completion handler) threw "renderProfitChart is not defined" and the run was shown as
  // FAILED. The genome workspace now draws the equity chart, so the global name is a safe no-op.
  if (typeof window.renderProfitChart !== 'function') window.renderProfitChart = function () {};
})();
