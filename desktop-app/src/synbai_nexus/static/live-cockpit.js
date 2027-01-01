/* SYNBAI Nexus · Live Run cockpit.
 * Renders only real engine events streamed from GET /api/runs/{id}/events (SSE).
 * No simulated telemetry: every number, curve and verdict comes from the engine.
 */
(() => {
  'use strict';
  const root = document.getElementById('snCockpit');
  if (!root) return;

  const css = `
#snCockpit{--ck-gold:#14F195;--ck-gold2:#9945FF;--ck-blue:#6aa7ff;--ck-red:#ff5c8a;--ck-green:#14F195;
  --ck-line:#2a2150;--ck-muted:#9a93c4;--ck-dim:#5b5488;--ck-panel:#0a0620;position:relative;overflow:hidden;margin:0 0 16px;border:1px solid #3a2f6e;border-radius:14px;box-shadow:0 0 0 1px #0004,0 18px 60px -20px #9945FF55;
  background:radial-gradient(ellipse 60% 50% at 12% 0%,#9945FF26,transparent 70%),radial-gradient(ellipse 55% 50% at 100% 100%,#14F19520,transparent 70%),var(--ck-panel);padding:14px 8px 12px;font-family:"JetBrains Mono","IBM Plex Mono",Consolas,ui-monospace,monospace;color:#d8dbe2}
#snCockpit .ck-head{display:flex;flex-wrap:wrap;gap:8px 22px;align-items:center;font-size:10.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--ck-muted)}
#snCockpit .ck-head b{color:#e8eaf0;font-weight:600}
#snCockpit .ck-dot{width:7px;height:7px;border-radius:50%;background:var(--ck-dim);display:inline-block;margin-right:8px;vertical-align:middle}
#snCockpit[data-state=running] .ck-dot{background:var(--ck-gold);box-shadow:0 0 8px var(--ck-gold)}
#snCockpit[data-state=done] .ck-dot{background:var(--ck-green)}
#snCockpit[data-state=failed] .ck-dot{background:var(--ck-red)}
#snCockpit .ck-title{display:flex;flex-wrap:wrap;gap:6px 26px;align-items:baseline;margin-top:14px;padding-bottom:12px;border-bottom:1px solid var(--ck-line);font-size:10.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--ck-muted)}
#snCockpit .ck-title strong{color:#fff;letter-spacing:.3em;font-size:12px}
#snCockpit .ck-title .ck-r{margin-left:auto;display:flex;gap:22px}
#snCockpit .ck-title b{color:#cfd3dc;font-weight:500}
#snCockpit .ck-grid{display:grid;grid-template-columns:minmax(170px,200px) minmax(0,1fr) minmax(325px,416px);gap:0;margin-top:0}
#snCockpit .ck-grid>div{padding:14px 16px;min-width:0}
#snCockpit .ck-grid>div+div{border-left:1px solid var(--ck-line)}
@media (max-width:1100px){#snCockpit .ck-grid{grid-template-columns:1fr}#snCockpit .ck-grid>div+div{border-left:0;border-top:1px solid var(--ck-line)}}
#snCockpit .ck-label{font-size:9.5px;letter-spacing:.2em;text-transform:uppercase;color:var(--ck-muted);margin:0 0 8px}
#snCockpit .ck-count{font-size:72px;line-height:1;background:linear-gradient(90deg,#14F195,#00C2FF 55%,#9945FF);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 0 14px #14F19544);font-variant-numeric:tabular-nums;font-weight:400}
#snCockpit .ck-hero{display:flex;gap:18px;align-items:flex-end;border-bottom:1px solid var(--ck-line);padding-bottom:12px}
#snCockpit .ck-sub{font-size:10.5px;color:var(--ck-muted);letter-spacing:.08em;text-transform:uppercase}
#snCockpit .ck-sub.good{color:var(--ck-green)}
#snCockpit .ck-stat{display:flex;justify-content:space-between;font-size:10.5px;padding:5px 0;letter-spacing:.08em;text-transform:uppercase;color:var(--ck-muted)}
#snCockpit .ck-stat span:last-child{color:#e8eaf0;font-variant-numeric:tabular-nums}
#snCockpit .ck-stat small{display:block;color:var(--ck-dim);font-size:9px;letter-spacing:.06em}
#snCockpit .ck-bar{height:2px;background:#1d1640;margin:1px 0 9px;overflow:hidden}
#snCockpit .ck-bar i{display:block;height:100%;background:var(--ck-red);opacity:.8}
#snCockpit .ck-canvas-wrap{position:relative;min-height:390px}
#snCockpit canvas{display:block;width:100%;height:390px}
#snCockpit .ck-legend{position:absolute;left:0;top:18px;font-size:9.5px;color:var(--ck-muted);display:flex;gap:14px;letter-spacing:.12em;text-transform:uppercase}
#snCockpit .ck-legend i{display:inline-block;width:10px;height:2px;margin-right:5px;vertical-align:middle}
#snCockpit .ck-best{position:absolute;right:0;top:0;font-size:10px;color:var(--ck-muted);text-align:right;letter-spacing:.1em;text-transform:uppercase}
#snCockpit .ck-best b{color:#e8eaf0}
#snCockpit .ck-tape{font-size:10.5px;max-height:190px;overflow:hidden}
#snCockpit .ck-tape div{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:6px;padding:3px 0;color:var(--ck-muted);white-space:nowrap}
#snCockpit .ck-tape div span:nth-child(2){overflow:hidden;text-overflow:ellipsis;color:#d8dbe2}
#snCockpit .ck-tape .ok span:first-child{color:var(--ck-green)}
#snCockpit .ck-tape .no span:first-child{color:var(--ck-red)}
#snCockpit .ck-tape .oos span:first-child{color:var(--ck-blue)}
#snCockpit .ck-gauges{display:grid;grid-template-columns:repeat(3,92px) minmax(0,1fr);gap:14px;align-items:center;border-top:1px solid var(--ck-line);margin-top:10px;padding-top:12px}
#snCockpit .ck-gauges svg{width:92px;height:70px;display:block}
#snCockpit .ck-gauges .lead{font-size:10px;letter-spacing:.05em;color:var(--ck-muted);display:grid;gap:4px}
#snCockpit .ck-gauges .lead b{color:#fff;font-weight:500}
#snCockpit .ck-filter button{background:transparent;border:1px solid #2a2150;color:var(--ck-muted);font:inherit;font-size:8.5px;letter-spacing:.12em;padding:2px 6px;cursor:pointer}
#snCockpit .ck-filter button.on{color:#fff;border-color:var(--ck-green);box-shadow:0 0 8px #14F19544}
#snCockpit .ck-tape{max-height:360px;overflow:auto;scrollbar-width:thin}
#snCockpit .ck-tape .tr{display:grid;grid-template-columns:12px minmax(0,1fr) auto;gap:6px;padding:4px 4px;white-space:normal;cursor:pointer;border-radius:3px;animation:ckIn .35s ease-out}
#snCockpit .ck-tape .tr:hover{background:#ffffff0d}
#snCockpit .ck-tape .tr .nm{line-height:1.25}#snCockpit .ck-tape .tr .nm small{display:block;color:var(--ck-dim);font-size:8.5px;letter-spacing:.06em}
@keyframes ckIn{from{opacity:0;transform:translateX(-10px)}to{opacity:1;transform:none}}
.ck-cand{position:fixed;inset:0;z-index:10000;background:#000b;display:flex;align-items:center;justify-content:center;padding:16px}
.ck-cand>div{width:min(860px,100%);max-height:92vh;overflow:auto;background:#0a0620;border:1px solid #3a2f6e;border-radius:14px;padding:18px 20px;font-family:"JetBrains Mono",Consolas,monospace;color:#d8dbe2;box-shadow:0 20px 80px -20px #9945FF88}
.ck-cand h3{margin:0 0 2px;font:600 17px Inter,Segoe UI,sans-serif;color:#fff}.ck-cand .sub{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:#9a93c4}
.ck-cand canvas{width:100%;height:260px;display:block;margin:12px 0;background:#070416;border:1px solid #2a2150;border-radius:8px}
.ck-cand .tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px}.ck-cand .tile{border:1px solid #2a2150;padding:8px;border-radius:6px}
.ck-cand .tile small{display:block;font-size:8.5px;letter-spacing:.14em;color:#9a93c4;text-transform:uppercase}.ck-cand .tile b{font-size:16px;color:#fff;font-weight:500}
.ck-cand .chips{display:flex;flex-wrap:wrap;gap:5px;margin:10px 0}.ck-cand .chips span{font-size:10px;padding:2px 7px;border:1px solid #2a2150;border-left:2px solid #14F195;background:#0d0828}
#snCockpit .ck-chips{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:10px}
#snCockpit .ck-chips span{font-size:9px;letter-spacing:.04em;padding:2px 6px;border:1px solid #2a2150;border-left:2px solid var(--ck-green);background:#0d0828;color:#d8dbe2}
#snCockpit .ck-chips span:nth-child(2n){border-left-color:#9945FF}#snCockpit .ck-chips span:nth-child(3n){border-left-color:#00C2FF}
#snCockpit .ck-gene{display:grid;grid-template-columns:8px minmax(0,1fr) 92px 44px;gap:8px;align-items:center;font-size:9.5px;padding:4px 0;color:#d8dbe2;letter-spacing:.03em}
#snCockpit .ck-gene i.d{width:6px;height:6px;border-radius:50%;display:block}
#snCockpit .ck-gene .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#snCockpit .ck-gene .tr{position:relative;height:2px;background:#1d1640}
#snCockpit .ck-gene .tr b{position:absolute;left:0;top:0;height:100%;display:block;opacity:.55}
#snCockpit .ck-gene .tr u{position:absolute;top:-3px;width:2px;height:8px;background:#fff;display:block;box-shadow:0 0 6px currentColor;transition:left .6s}
#snCockpit .ck-gene .ct{text-align:right;color:var(--ck-muted);font-variant-numeric:tabular-nums}
#snCockpit .ck-emerging{font-size:9.5px;color:#d8dbe2;letter-spacing:.03em;display:grid;gap:3px}
#snCockpit .ck-strip{display:flex;gap:26px;align-items:flex-end;border-top:1px solid var(--ck-line);margin-top:6px;padding-top:12px}
#snCockpit .ck-strip .n{font-size:20px;color:#e8eaf0;font-variant-numeric:tabular-nums;text-align:right}
#snCockpit .ck-strip .n small{display:block;font-size:8.5px;letter-spacing:.16em;color:var(--ck-muted);text-transform:uppercase}
#snCockpit .ck-strip .n.g{color:var(--ck-green)}
#snCockpit .ck-pops{display:flex;align-items:flex-end;gap:5px;height:34px;flex:1}
#snCockpit .ck-pops i{display:block;width:12px;background:#2b2352;border-top:2px solid var(--ck-gold2)}
#snCockpit #ckDial{max-width:442px!important;height:auto!important}
#snCockpit .ck-stages{font-size:11px;margin-top:12px;letter-spacing:.04em;text-transform:none;font-weight:650}
#snCockpit .ck-stages div{display:flex;justify-content:space-between;padding:5px 0;color:#cbd5e1}
#snCockpit .ck-stages .done{color:#cbd5e1}
#snCockpit .ck-stages .done span:last-child{color:var(--ck-green)}
#snCockpit .ck-stages .active{color:#f8fafc;font-weight:700}
#snCockpit .ck-stages .active span:last-child{color:#38bdf8}
#snCockpit .ck-note{font-size:9.5px;color:var(--ck-dim);margin-top:8px;letter-spacing:.06em}
#snCockpit .ck-ctrls{margin-left:auto;display:flex;gap:6px}
#snCockpit .ck-btn{background:transparent;border:0;color:var(--ck-muted);padding:4px 8px;font:inherit;font-size:10px;letter-spacing:.16em;cursor:pointer}
#snCockpit .ck-btn:hover:not(:disabled){color:#fff}
#snCockpit .ck-btn.danger{color:var(--ck-red);border-left:1px solid var(--ck-line)}
#snCockpit .ck-btn:disabled{opacity:.3;cursor:not-allowed}
#snCockpit .ck-foot{display:flex;gap:16px;justify-content:space-between;border-top:1px solid var(--ck-line);margin-top:4px;padding-top:9px;font-size:10px;color:var(--ck-muted);letter-spacing:.08em;text-transform:uppercase}
#snCockpit .ck-foot .bad{color:var(--ck-red)}
#snCockpit:fullscreen{overflow:auto;padding:24px;background:#0a0620}
#snCockpit:fullscreen canvas{height:44vh}
.ck-log{margin-top:4px;border:1px solid var(--line,#3a2f6e);border-radius:12px;background:#171236}
.ck-log>summary{cursor:pointer;padding:10px 14px;font:11px "JetBrains Mono",Consolas,monospace;letter-spacing:.1em;text-transform:uppercase;color:var(--muted,#b4acd9)}
.ck-log[open]>summary{border-bottom:1px solid #2f2760}
.ck-log>.ck-log-body{padding:12px}
.ck-modal{position:fixed;inset:0;background:#000a;display:flex;align-items:center;justify-content:center;z-index:9999;padding:16px}
.ck-modal>div{width:min(620px,100%);max-height:90vh;overflow:auto;background:#1b1640;border:1px solid var(--line,#3a2f6e);border-radius:14px;padding:20px 22px;font-family:"JetBrains Mono",Consolas,monospace;color:var(--text,#ffffff)}
.ck-modal h2{margin:4px 0 4px;font-family:Inter,Segoe UI,sans-serif;font-size:20px}
.ck-modal .ck-eyebrow{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted,#b4acd9)}
.ck-modal table{width:100%;border-collapse:collapse;font-size:12px;margin:12px 0}
.ck-modal td{padding:6px 4px;border-bottom:1px solid #2f2760;vertical-align:top}
.ck-modal td:first-child{width:52px;font-weight:700}
.ck-modal .pass{color:var(--green,#14F195)} .ck-modal .fail{color:var(--red,#FF5C8A)}
.ck-modal .ck-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}
`;
  const style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  const STAGES = [
    ['data', 'Data validation'], ['search', 'Genetic search (IS)'], ['oos', 'Validation ranking'],
    ['mc', 'Monte Carlo'], ['wfo', 'Temporal stability'], ['validation', 'Validation gates'],
  ];
  const REJECT_LABELS = {min_trades: 'Too few IS trades', max_trades: 'Too many IS trades (churn)', rules: 'Rule breach (grid / martingale)', invalid_metrics: 'Invalid metrics', prop_rules: 'Prop rule breach', net_negative: 'Net profit not positive', min_win_rate: 'IS win rate too low'};
  const Validation_REJECT_LABELS = {net_negative: 'Validation net profit not positive', oos_profit_factor: 'Validation profit factor too low', oos_net_profit_pct: 'Validation net profit % too low', oos_max_drawdown: 'Validation max drawdown too high', oos_trailing_drawdown: 'Validation trailing drawdown too high', oos_min_trades: 'Too few Validation trades', oos_min_win_rate: 'Validation win rate too low'};
  const MAX_CURVES = 70;
  const CURVE_VISIBLE_MS = 10_000;
  const CURVE_FADE_MS = 2_500;

  root.innerHTML = `
  <div class="ck-head"><span><span class="ck-dot"></span><b id="ckStatus">Idle</b></span>
    <span class="ck-ctrls"><button type="button" class="ck-btn" data-ck-ctrl="fullscreen">FULLSCREEN</button><button type="button" class="ck-btn" data-ck-ctrl="startResumeRun">RESUME</button><button type="button" class="ck-btn" data-ck-ctrl="pauseRun">PAUSE</button><button type="button" class="ck-btn danger" data-ck-ctrl="cancelRun">ABORT</button></span></div>
  <div class="ck-title"><strong>SYNBAI</strong><span>Run monitor</span><span><b id="ckMarket">—</b></span>
    <span>Stage <b id="ckStage">—</b></span><span>Generation <b id="ckGen">—</b></span><span>Islands <b id="ckIslands">—</b></span><span>Run <b id="ckRun">—</b></span>
    <span class="ck-r"><span>T+ <b id="ckElapsed">00:00</b></span><span>ETA <b id="ckEta">—</b></span><span><b id="ckNominal" style="color:var(--ck-green)">OK</b></span></span></div>
  <div class="ck-grid">
    <div>
      <p class="ck-label">Run status</p>
      <div class="ck-stat"><span>Data feed</span><span id="ckSubFeed">—</span></div>
      <div class="ck-stat"><span>Silence</span><span id="ckSubWatch">—</span></div>
      <div class="ck-stat"><span>Memory</span><span id="ckSubMem">—</span></div>
      <div class="ck-stat"><span>Workers</span><span id="ckSubWork">—</span></div>
      <div class="ck-stat"><span>Round</span><span id="ckSubCheck">—</span></div>
      <div class="ck-stat"><span>Seed</span><span id="ckSubSeed">—</span></div>
      <p class="ck-label" style="margin-top:16px">Run counters</p>
      <div class="ck-stat"><span>Evaluations</span><span id="ckEval">0</span></div>
      <div class="ck-stat"><span>In-sample test</span><span id="ckQualified">0</span></div>
      <div class="ck-stat" style="margin-top:-4px"><small id="ckFirstSub" style="color:var(--ck-dim);font-size:9px;letter-spacing:.06em;text-transform:none">—</small><span></span></div>
      <div class="ck-stat"><span>Out-of-sample test</span><span id="ckOos">0</span></div>
      <div class="ck-stat"><span>Passed</span><span id="ckPassed">—</span></div>
      <div class="ck-stat"><span>Best IS fitness</span><span id="ckBestFit">—</span></div>
      <p class="ck-label" style="margin-top:16px">Nearest to qualifying</p>
      <div class="ck-sub" id="ckClosest" style="text-transform:none;letter-spacing:.02em">No candidate has come close yet.</div>
      <!-- The scrolling candidate feed was removed: genomes are evaluated far faster than it can be read. The engine queue still drives the live curves and counters. -->
    </div>
    <div>
      <div class="ck-hero"><div><p class="ck-label">Candidates</p><div class="ck-count" id="ckCount">0</div></div>
        <div><div class="ck-sub" id="ckCountSub">Waiting for a run.</div></div></div>
      <div class="ck-canvas-wrap" style="margin-top:12px">
        <canvas id="ckCanvas" aria-label="Equity curves of the most recent candidates evaluated by the engine"></canvas>
        <div class="ck-legend"><span><i style="background:var(--ck-gold)"></i>Passed</span><span><i style="background:#5b5488"></i>Cut</span><span><i style="background:var(--ck-blue)"></i>Unseen (Validation)</span></div>
        <div class="ck-best" id="ckBest"></div>
      </div>
      <div class="ck-strip"><div><p class="ck-label" style="margin:0">Per generation</p><div class="ck-pops" id="ckPops"></div></div>
        <div class="n" id="ckStTested">0<small>Tested</small></div><div class="n g" id="ckStBank">0<small>Databank</small></div><div class="n" id="ckStSel">0<small>Qualified</small></div><div class="n g" id="ckStFwd">0<small>Validation ranked</small></div></div>
      <div class="ck-gauges" id="ckGauges"></div>
      <p class="ck-label" style="margin:14px 0 6px">Activity · candidates per second, last 3 min</p>
      <canvas id="ckBeat" style="height:54px"></canvas>
    </div>
    <div>
      <p class="ck-label">Run dial</p>
      <canvas id="ckDial" style="width:100%;max-width:340px;aspect-ratio:1;display:block;margin:0 auto" aria-label="Run progress dial"></canvas>
      <div class="ck-stages" id="ckStages"></div>
      <p class="ck-label" style="margin-top:16px">Why candidates were rejected</p>
      <div class="ck-rej" id="ckRej"><div class="ck-sub">None yet.</div></div>
      <p class="ck-label" style="margin-top:16px">Why Validation admission failed</p>
      <div class="ck-rej" id="ckOosRej"><div class="ck-sub">None yet.</div></div>
      <p class="ck-label" style="margin-top:16px">Workers</p>
      <div class="ck-stat"><span id="ckWorkers">—</span><span id="ckWorkerState">idle</span></div>
      <p class="ck-label" style="margin-top:16px;display:flex;justify-content:space-between"><span>Rule mix</span><span id="ckGenesGen">—</span></p>
      <div class="ck-chips" id="ckChips"></div>
      <div id="ckGenes"><div class="ck-sub">None yet.</div></div>
      <p class="ck-label" style="margin-top:16px;display:flex;justify-content:space-between"><span>Just missed</span><span id="ckNear">—</span></p>
      <div class="ck-emerging" id="ckEmerging"><div class="ck-sub" style="text-transform:none">No near-miss candidates recorded.</div></div>
      <p class="ck-label" style="margin-top:16px">System</p>
      <div class="ck-stat"><span>CPU · this process</span><span id="ckCpu">—</span></div>
      <div class="ck-stat"><span>Memory · system</span><span id="ckMem">—</span></div>
      <div class="ck-stat"><span>Silence</span><span id="ckSilence">0s</span></div>
      <div class="ck-stat"><span>Seed</span><span id="ckSeed">—</span></div>
    </div>
  </div>
  <div class="ck-foot"><span id="ckFootL">Batch —</span><span class="bad" id="ckFootR"></span></div>
  <div class="ck-note">Curves are cumulative-return sketches of candidates as the engine evaluates them (64 points each). Every number comes from the local engine. Historical simulation only; not a forecast or a trading signal.</div>`;

  const $ = id => document.getElementById(id);
  const escHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const num = (v, d = 2) => (v === null || v === undefined || !isFinite(v)) ? '—' : Number(v).toFixed(d);
  // Modular GP genomes carry architecture:'modular_gp' plus the full block tree mirrored into
  // `params` (see engine.py's on_event "candidate" payload); legacy genomes just show .family.
  const famLabel = e => (e && e.architecture === 'modular_gp') ? 'MODULAR GP' : (e?.family || '—');
  const dnaChips = e => (e && e.architecture === 'modular_gp' && window.snModularGp)
    ? [...(e.params?.entry_conditions || []), e.params?.order_type].map(c => window.snModularGp.blockLabel(c))
    : (e ? [e.family, ...Object.entries(e.params || {}).map(([k, v]) => `${String(k).replace(/_/g, ' ')} ${v}`)] : []);

  let S = null, ctrl = null, rafPending = false;

  function reset(runId) {
    S = {runId, seq: 0, status: 'connecting', stage: 'data', done: new Set(), tested: 0, qualified: 0, oosRanked: 0, oosTotal: 0,
         rejections: {}, oosRejections: {}, curves: [], best: null, gen: 0, genTotal: 0, islands: 0, island: 0, tape: [], market: '—', validation: null, selected: null,
         t0: Date.now(), tEnd: null, genStats: {}, dots: [], price: null, minTrades: null, seed: null, famCounts: {}, closest: null, sys: null, lastEventAt: Date.now(), beat: {}, tapeQueue: [], tapeFilter: 'all'};
    scheduleRender();
  }

  function hashId(s) {
    let h = 2166136261;
    for (const ch of String(s ?? '')) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); }
    return (h >>> 0) / 4294967296;
  }

  const fmtClock = ms => { const s = Math.max(0, Math.floor(ms / 1000)); return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };

  function markStage(stage) {
    const order = STAGES.map(s => s[0]);
    const idx = order.indexOf(stage);
    for (let i = 0; i < idx; i++) S.done.add(order[i]);
    S.stage = stage;
  }

  function pushCurve(eq, kind) {
    if (!Array.isArray(eq) || eq.length < 2) return;
    // The evolution graph is an acceptance monitor, not a trace of every attempt.
    // Refuse non-validated and non-profitable paths before they reach the canvas queue.
    if (kind !== 'ok' || !(Number(eq[eq.length - 1]) > 0)) return;
    let lo = Infinity, hi = -Infinity;
    for (const v of eq) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (hi - lo < 0.25) return;   // flat (0–1 trades): nothing to draw
    S.curves.push({eq, kind, born: performance.now()});
    if (S.curves.length > MAX_CURVES) S.curves.shift();
  }

  function hasPositiveNetProfit(e) {
    const metrics = e?.metrics || {};
    const reported = metrics.net_profit_pct ?? metrics.net_return_pct ?? metrics.net_profit ?? metrics.net_return;
    if (reported !== null && reported !== undefined && Number.isFinite(Number(reported))) return Number(reported) > 0;
    const eq = e?.equity;
    return Array.isArray(eq) && Number(eq[eq.length - 1]) > 0;
  }

  function pushTape(e, kind, right) {
    S.tapeQueue = S.tapeQueue || [];
    S.tapeQueue.push({id: e.genome_id, family: e.family, architecture: e.architecture, kind, curveKind: (kind === 'no' && right === 'prop') ? 'oos' : kind, right, params: e.params || {}, metrics: e.metrics || {}, eq: e.equity, fitness: e.fitness, gen: e.generation, rejection: e.rejection || null});
    if (S.tapeQueue.length > 400) S.tapeQueue.splice(0, S.tapeQueue.length - 400);
  }

  function handle(type, e) {
    if (!S) return;
    if (e.seq) S.seq = Math.max(S.seq, e.seq);
    S.lastEventAt = Date.now();
    if (type === 'candidate') { S.beat = S.beat || {}; const sec = Math.floor(Date.now() / 1000); S.beat[sec] = (S.beat[sec] || 0) + 1; }
    switch (type) {
      case 'heartbeat':
        S.sys = {cpu: e.cpu_pct, mem: e.memory_pct, workers: e.workers};
        break;
      case 'run_start':
        S.price = e.price || null; S.minTrades = e.min_is_trades ?? null; S.seed = e.mc_seed ?? null;
        if (e.ts) S.t0 = e.ts * 1000;
        S.status = 'running'; S.genTotal = e.generations || 0; S.islands = e.islands || 0;
        S.market = `${e.dataset || '—'} · ${e.signal_timeframe || ''}`;
        markStage('search');
        break;
      case 'generation_start':
        S.status = 'running'; S.gen = e.generation; S.genTotal = e.generation_total || S.genTotal; markStage('search');
        break;
      case 'candidate':
        S.status = 'running';
        if (e.stage === 'is_search') {
          markStage('search');
          S.tested = e.tested || S.tested + 1; S.gen = e.generation || S.gen; S.island = e.island || S.island;
          { const gs = S.genStats[S.gen] || (S.genStats[S.gen] = {tested: 0, qualified: 0}); gs.tested++; if (e.qualified) gs.qualified++; }
          const showIt = e.qualified && hasPositiveNetProfit(e);
          // Keep one new record per island, but only after it has passed validation and has positive net profit.
          // This avoids queueing rejected paths at high evaluation rates.
          const islandBest = (S.islandBest ||= {});
          const isNewIslandBest = showIt && e.island != null && e.fitness != null && (!(e.island in islandBest) || e.fitness > islandBest[e.island]);
          if (isNewIslandBest) { islandBest[e.island] = e.fitness; pushTape(e, 'ok', num(e.fitness)); }
          if (e.qualified) {
            S.qualified++; S.famCounts[e.family] = (S.famCounts[e.family] || 0) + 1; if (e.fitness != null) { S.fitSum = (S.fitSum || 0) + e.fitness; S.avgFit = S.fitSum / S.qualified; }
            if (e.fitness !== null && (S.best === null || e.fitness > S.best.fitness)) S.best = {fitness: e.fitness, id: e.genome_id, family: e.family, architecture: e.architecture, params: e.params || {}, metrics: e.metrics || {}, eq: e.equity, born: performance.now()};
          } else {
            const r = e.rejection || 'other';
            if (r === 'min_trades' && S.minTrades) { const tr = Number((e.metrics || {}).trades) || 0; if (!S.closest || tr > S.closest.trades) S.closest = {id: e.genome_id, family: e.family, trades: tr}; if (tr >= S.minTrades * 0.6) { S.nearMiss = S.nearMiss || []; S.nearMiss.push({id: e.genome_id, family: e.family, trades: tr}); S.nearMiss.sort((a, b) => b.trades - a.trades); S.nearMissCount = (S.nearMissCount || 0) + 1; if (S.nearMiss.length > 3) S.nearMiss.length = 3; } }
            S.rejections[r] = (S.rejections[r] || 0) + 1;
          }
        } else if (e.stage === 'oos_ranking') {
          markStage('oos');
          S.oosTotal = e.total || S.oosTotal; S.oosRanked = e.index || S.oosRanked + 1;
          if (e.rejection === 'prop_rules') { S.rejections.prop_rules = (S.rejections.prop_rules || 0) + 1; pushTape(e, 'no', 'prop'); }
          else pushTape(e, 'oos', `${num((e.metrics || {}).net_return_pct, 1)}%`);
        }
        break;
      case 'bank_update':
        S.bank = Number(e.bank_size) || 0;   // real-time size of this run's databank (max 100)
        if (e.oos_rejections) { for (const [k, v] of Object.entries(e.oos_rejections)) S.oosRejections[k] = Number(v) || 0; }
        scheduleRender();
        break;
      case 'selected':
        S.selected = e; markStage('mc');
        break;
      case 'status':
        // Instant Pause/Resume/Abort feedback pushed by the backend (_check_pause_and_cancel /
        // the cancel|pause|resume endpoints) -- without this case the SSE event arrived but did
        // nothing, and the buttons only updated once the next polled /api/runs/{id} reconciled.
        if (e.status) S.status = e.status;
        scheduleRender();
        break;
      case 'stage_complete':
        if (e.stage === 'monte_carlo') markStage('wfo');
        if (e.stage === 'wfo') markStage('validation');
        break;
      case 'stage_start':
        if (e.stage === 'monte_carlo') markStage('mc');
        if (e.stage === 'wfo') markStage('wfo');
        break;
      case 'validation':
        S.validation = e; S.done.add('validation'); S.stage = 'validation';
        break;
      case 'run_end':
        S.status = e.status || 'completed'; S.tEnd = Date.now();
        if (S.status === 'completed') STAGES.forEach(s => S.done.add(s[0]));
        if (S.status === 'completed' && S.validation) showValidation(S.validation, S.runId);
        if (e.error) S.error = e.error;
        break;
    }
    scheduleRender();
  }

  function progressPercent() {
    if (!S) return 0;
    if (S.status === 'completed') return 100;
    const w = {data: [0, 3], search: [3, 50], oos: [50, 80], mc: [80, 85], wfo: [85, 97], validation: [97, 100]};
    const [lo, hi] = w[S.stage] || [0, 0];
    let frac = 0;
    if (S.stage === 'search' && S.genTotal) frac = Math.max(0, (S.gen - 1 + (S.islands ? S.island / S.islands : 0)) / S.genTotal);
    if (S.stage === 'oos' && S.oosTotal) frac = S.oosRanked / S.oosTotal;
    return Math.min(100, lo + (hi - lo) * Math.min(1, frac));
  }

  function scheduleRender() {
    if (rafPending) return;
    rafPending = true;
    requestAnimationFrame(() => { rafPending = false; render(); });
  }

  function etaText() {
    if (!S || S.status !== 'running') return S && S.status === 'completed' ? 'DONE' : '—';
    const pct = progressPercent();
    if (pct < 2) return 'CALCULATING';
    const ms = (Date.now() - S.t0) * (100 - pct) / pct;
    return ms < 60000 ? `${Math.max(1, Math.round(ms / 1000))} S` : `${Math.max(1, Math.round(ms / 60000))} MIN`;
  }

  function updateClock() {
    if (!S) return;
    const t = S.t0 ? (S.tEnd || Date.now()) - S.t0 : 0;
    $('ckElapsed').textContent = S.runId ? fmtClock(t) : '00:00';
    $('ckEta').textContent = etaText();
    $('ckSilence').textContent = S.lastEventAt && S.status === 'running' ? `${Math.floor((Date.now() - S.lastEventAt) / 1000)}s` : '—';
    const nominal = $('ckNominal');
    nominal.textContent = S.status === 'failed' ? 'FAULT' : S.status === 'cancelled' ? 'ABORTED' : S.status === 'completed' ? 'DONE' : S.status === 'running' ? 'OK' : 'STANDBY';
    nominal.style.color = S.status === 'failed' || S.status === 'cancelled' ? 'var(--ck-red)' : S.status === 'running' || S.status === 'completed' ? 'var(--ck-green)' : 'var(--ck-muted)';
  }

  function render() {
    if (!S) return;
    // The stream can transition from idle/connecting to running after the first paint.
    // Reconcile controls on every state render so Pause and Abort never retain their initial
    // disabled state while the cockpit visibly reports a live run.
    syncControls();
    root.dataset.state = S.status === 'completed' ? 'done' : S.status;
    const statusText = {idle: 'Idle · waiting for a run', connecting: 'Connecting', running: 'Running', completed: 'Completed', cancelled: 'Cancelled', failed: 'Failed', unavailable: 'Live feed unavailable'}[S.status] || S.status;
    $('ckStatus').textContent = statusText;
    $('ckRun').textContent = S.runId ? S.runId.slice(0, 12) : '—';
    $('ckMarket').textContent = S.market;
    const sIdx = STAGES.findIndex(s => s[0] === S.stage);
    $('ckStage').textContent = sIdx >= 0 ? `${sIdx + 1} / ${STAGES.length} ${STAGES[sIdx][1]}` : '—';
    $('ckGen').textContent = S.genTotal ? `${S.gen || 0} / ${S.genTotal}` : '—';
    $('ckIslands').textContent = S.islands || '—';
    $('ckCount').textContent = S.tested.toLocaleString();
    $('ckEval').textContent = S.tested.toLocaleString();
    const rejected = Object.entries(S.rejections).filter(([k]) => k !== 'prop_rules').reduce((a, [, v]) => a + v, 0);
    $('ckCountSub').innerHTML = S.error ? escHtml(S.error) : S.tested ? `<span class="${S.bank ? 'good' : ''}">${(S.bank || 0).toLocaleString()} in the databank</span><br>${rejected.toLocaleString()} judged out in IS` : 'Waiting for a run.';
    $('ckQualified').textContent = (S.qualified || 0).toLocaleString();
    { const judged = S.qualified + rejected; $('ckFirstSub').textContent = judged ? `${rejected.toLocaleString()} cut · ${Math.round(S.qualified / judged * 100)}% pass` : '—';
      $('ckPassed').textContent = S.validation && S.validation.bank_passed_oos_gates != null ? `${S.validation.bank_passed_oos_gates} / ${S.validation.bank_size}` : '—';
      $('ckSubFeed').textContent = S.market && S.market !== '—' ? 'OK' : '—';
      $('ckSubWatch').textContent = S.status === 'running' ? (S.lastEventAt ? `${Math.floor((Date.now() - S.lastEventAt) / 1000)}s` : '—') : S.status === 'completed' ? 'DONE' : '—';
      $('ckSubMem').textContent = S.sys && S.sys.mem != null ? `${S.sys.mem}%` : '—';
      $('ckSubWork').textContent = S.sys && S.sys.workers ? String(S.sys.workers) : '—';
      $('ckSubCheck').textContent = S.genTotal ? `ROUND ${S.gen || 0}` : '—';
      $('ckSubSeed').textContent = S.seed ?? '—'; }
    $('ckOos').textContent = S.oosTotal ? `${S.oosRanked} / ${S.oosTotal}` : (S.bank || 0).toLocaleString();
    $('ckBestFit').textContent = S.best ? num(S.best.fitness) : '—';
    $('ckStTested').innerHTML = `${S.tested.toLocaleString()}<small>Tested</small>`;
    $('ckStBank').innerHTML = `${(S.bank || 0).toLocaleString()}<small>Databank</small>`;
    $('ckStSel').innerHTML = `${(S.qualified || 0).toLocaleString()}<small>Qualified</small>`;
    $('ckStFwd').innerHTML = `${S.oosRanked.toLocaleString()}<small>Validation ranked</small>`;
    const gens = Object.keys(S.genStats).map(Number).sort((a, b) => a - b);
    const maxT = Math.max(1, ...gens.map(k => S.genStats[k].tested));
    $('ckPops').innerHTML = gens.map(k => { const gs = S.genStats[k]; return `<i title="Generation ${k}: ${gs.qualified} of ${gs.tested} qualified" style="height:${Math.max(4, gs.tested / maxT * 30).toFixed(0)}px;border-top-color:${gs.qualified ? 'var(--ck-gold2)' : '#5b5488'}"></i>`; }).join('') || '<span class="ck-sub">—</span>';
    const rej = Object.entries(S.rejections);
    const totalRej = Math.max(1, rej.reduce((a, [, v]) => a + v, 0));
    $('ckRej').innerHTML = rej.length ? rej.map(([k, v]) => `<div class="ck-stat"><span>${escHtml(REJECT_LABELS[k] || k)}</span><span>${Math.round(v / totalRej * 100)}%</span></div><div class="ck-bar"><i style="width:${(v / totalRej * 100).toFixed(1)}%"></i></div>`).join('') : '<div class="ck-sub">None yet.</div>';
    const oosRej = Object.entries(S.oosRejections || {});
    const totalOosRej = Math.max(1, oosRej.reduce((a, [, v]) => a + v, 0));
    $('ckOosRej').innerHTML = oosRej.length ? oosRej.map(([k, v]) => `<div class="ck-stat"><span>${escHtml(Validation_REJECT_LABELS[k] || k)}</span><span>${Math.round(v / totalOosRej * 100)}%</span></div><div class="ck-bar"><i style="width:${(v / totalOosRej * 100).toFixed(1)}%"></i></div>`).join('') : '<div class="ck-sub">None yet.</div>';
    $('ckBest').innerHTML = S.best ? `Best score <b>${num(S.best.fitness)}</b><br>${escHtml(S.best.id)} · ${escHtml(famLabel(S.best))}` : '';
    const mark = {ok: '▲', no: '▽', oos: '◆'};
    renderTape();
    $('ckFootL').textContent = S.genTotal ? `Batch generation ${S.gen || 0}/${S.genTotal} · island ${S.island || 0}/${S.islands || 0}` : 'Batch —';
    $('ckFootR').textContent = S.status === 'failed' ? (S.error || 'Run failed') : S.status === 'cancelled' ? 'Run aborted by user' : '';
    $('ckClosest').textContent = S.closest ? `${S.closest.family} (${String(S.closest.id).slice(0, 8)}) · ${S.closest.trades} of ${S.minTrades} trades needed` : S.bank ? `${S.bank} candidates in the databank.` : 'No near-miss candidate recorded.';
    const GC = ['#14F195', '#9945FF', '#00C2FF', '#ff5c8a', '#c9a7ff', '#5b9dff'];
    const fam = Object.entries(S.famCounts).sort((a, b) => b[1] - a[1]).slice(0, 6), famTotal = Math.max(1, S.qualified);
    $('ckGenesGen').textContent = S.genTotal ? `G${S.gen || 0}` : '—';
    const bp = S.best ? dnaChips(S.best) : [];
    $('ckChips').innerHTML = bp.map(x => `<span>${escHtml(x)}</span>`).join('');
    $('ckGenes').innerHTML = fam.length ? fam.map(([k, v], i) => { const pct = v / famTotal * 100; return `<div class="ck-gene"><i class="d" style="background:${GC[i % GC.length]};box-shadow:0 0 6px ${GC[i % GC.length]}"></i><span class="nm">${escHtml(k)}</span><span class="tr" style="color:${GC[i % GC.length]}"><b style="width:${pct.toFixed(0)}%;background:${GC[i % GC.length]}"></b><u style="left:calc(${Math.min(98, pct).toFixed(0)}% - 1px)"></u></span><span class="ct">${v}/${S.qualified}</span></div>`; }).join('') : '<div class="ck-sub">None yet.</div>';
    $('ckNear').textContent = S.nearMissCount ? `${S.nearMissCount} JUST MISSED` : '—';
    $('ckEmerging').innerHTML = S.nearMiss && S.nearMiss.length ? S.nearMiss.map(n => `<div>${escHtml(n.family)} (${escHtml(String(n.id).slice(0, 8))}) · ${n.trades}/${S.minTrades} trades</div>`).join('') : '<div class="ck-sub" style="text-transform:none">No near-miss candidates recorded.</div>';    $('ckWorkers').textContent = S.sys && S.sys.workers ? `W1 · ${S.sys.workers} engaged` : '—';
    $('ckWorkerState').textContent = S.status === 'running' ? 'scoring' : S.status === 'idle' ? 'idle' : S.status;
    $('ckCpu').textContent = S.sys && S.sys.cpu != null ? `${S.sys.cpu}%` : '—';
    $('ckMem').textContent = S.sys && S.sys.mem != null ? `${S.sys.mem}%` : '—';
    $('ckSeed').textContent = S.seed ?? '—';
    updateClock();
    drawCurves();
    drawDial();
    drawGauges();
    drawBeat();
  }

  const KIND_MARK = {ok: '▲', no: '▽', oos: '◆'};
  function renderTape() {
    const el = $('ckTape'); if (!el) return;
    const list = (S.tapeFilter === 'ok' ? S.tape.filter(t => t.kind === 'ok' || t.kind === 'oos') : S.tape).slice(0, 40);
    const key = list.length + ':' + (list[0] ? list[0].id : '') + ':' + (S.tapeFilter || 'all');
    if (key === S._tapeKey) return; S._tapeKey = key;
    el.innerHTML = list.length ? list.map(t => `<div class="tr ${t.kind}" data-id="${escHtml(t.id)}"><span>${KIND_MARK[t.kind] || '·'}</span><span class="nm">${escHtml(famLabel(t))}<small>${escHtml(String(t.id).slice(0, 8))}${t.gen ? ' · G' + t.gen : ''}</small></span><span>${escHtml(t.right)}</span></div>`).join('')
      : `<div><span>·</span><span>${S.tapeFilter === 'ok' ? 'No accepted candidates yet' : 'No candidates yet'}</span><span></span></div>`;
  }
  function drainTape() {
    if (!S || !S.tapeQueue || !S.tapeQueue.length) return;
    const backlog = S.tapeQueue.length;
    if (backlog > 240) S.tapeQueue.splice(0, backlog - 240);          // the engine outruns the screen: show the freshest genomes
    const n = Math.min(40, Math.max(1, Math.ceil(S.tapeQueue.length / 10)));
    for (let i = 0; i < n && S.tapeQueue.length; i++) {
      const item = S.tapeQueue.shift();
      S.tape.unshift(item);
      pushCurve(item.eq, item.curveKind || item.kind);                // same step as the list: no lag between list and chart
    }
    if (S.tape.length > 400) S.tape.length = 400;
    renderTape();
    // The DOM panels (gauges, stages, counters) do not need to follow every drained batch; refresh them at most ~3x per second
    // so the canvas animation keeps the main thread to itself.
    const nowMs = performance.now();
    if (!S._lastDomRender || nowMs - S._lastDomRender > 330) { S._lastDomRender = nowMs; scheduleRender(); }
  }
  function showCandidate(t) {
    document.querySelector('.ck-cand')?.remove();
    const m = t.metrics || {}, ok = t.kind === 'ok' || t.kind === 'oos';
    const tile = (l, v) => `<div class="tile"><small>${l}</small><b>${v}</b></div>`;
    const reason = {min_trades: 'Rejected after the in-sample test: too few trades', max_trades: 'Rejected after the in-sample test: too many trades (churn)', invalid_metrics: 'Rejected: invalid metrics', rules: 'Rejected: breached the no-grid / no-martingale rule', prop_rules: 'Rejected by the prop-firm rule screen'}[t.rejection] || (ok ? 'Accepted after the in-sample test' : 'Rejected');
    const modal = document.createElement('div'); modal.className = 'ck-cand';
    modal.innerHTML = `<div><div class="sub">${ok ? 'Accepted candidate' : 'Rejected candidate'} · ${escHtml(String(t.id))}</div><h3>${escHtml(famLabel(t))}</h3><div class="sub" style="text-transform:none;letter-spacing:.03em">${escHtml(reason)}</div>
      <canvas></canvas><div class="chips">${dnaChips(t).map(x => `<span>${escHtml(x)}</span>`).join('')}</div>
      <div class="tiles">${tile('Net return', num(m.net_return_pct, 2) + '%')}${tile('Max drawdown', num(m.max_drawdown_pct, 2) + '%')}${tile('Trades', m.trades ?? '—')}${tile('Win rate', m.win_rate_pct == null ? '—' : num(m.win_rate_pct, 1) + '%')}${tile('Profit factor', m.profit_factor == null ? '—' : num(m.profit_factor, 2))}${tile('Fitness', t.fitness == null ? '—' : num(t.fitness, 2))}</div>
      <div class="sub" style="margin-top:12px;text-transform:none;letter-spacing:.02em">In-sample simulation on historical data. Educational research only; not a forecast or a trading signal.</div>
      <div style="margin-top:12px;text-align:right"><button class="button secondary" data-close>CLOSE</button></div></div>`;
    modal.addEventListener('click', ev => { if (ev.target === modal || ev.target.dataset.close !== undefined) modal.remove(); });
    document.addEventListener('keydown', function k(ev) { if (ev.key === 'Escape') { modal.remove(); document.removeEventListener('keydown', k); } });
    document.body.appendChild(modal);
    const cv = modal.querySelector('canvas'), sc = Math.min(3, Math.max(2, window.devicePixelRatio || 1)), w = cv.clientWidth, h = cv.clientHeight;
    cv.width = w * sc; cv.height = h * sc; const g = cv.getContext('2d'); g.setTransform(sc, 0, 0, sc, 0, 0);
    const eq = t.eq || [];
    if (eq.length < 2) { g.fillStyle = '#9a93c4'; g.font = '11px Consolas'; g.fillText('No equity sketch for this candidate.', 14, h / 2); return; }
    let lo = Math.min(0, ...eq), hi = Math.max(0, ...eq); const pad = Math.max(1, (hi - lo) * 0.1); lo -= pad; hi += pad;
    const X = i => 12 + i / (eq.length - 1) * (w - 24), Y = v => h - 18 - (v - lo) / (hi - lo) * (h - 36);
    g.strokeStyle = '#2a2150'; g.setLineDash([3, 4]); g.beginPath(); g.moveTo(12, Y(0)); g.lineTo(w - 12, Y(0)); g.stroke(); g.setLineDash([]);
    const col = ok ? '#14F195' : '#ff5c8a', fill = g.createLinearGradient(0, 0, 0, h); fill.addColorStop(0, ok ? 'rgba(20,241,149,.25)' : 'rgba(255,92,138,.22)'); fill.addColorStop(1, 'rgba(153,69,255,0)');
    g.beginPath(); eq.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))); g.lineTo(X(eq.length - 1), Y(0)); g.lineTo(X(0), Y(0)); g.closePath(); g.fillStyle = fill; g.fill();
    g.save(); g.shadowColor = col; g.shadowBlur = 10; g.strokeStyle = col; g.lineWidth = 1.8; g.lineJoin = 'round'; g.beginPath(); eq.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))); g.stroke(); g.restore();
    g.fillStyle = '#9a93c4'; g.font = '10px Consolas'; g.fillText(`${hi.toFixed(1)}%`, w - 50, 14); g.fillText(`${lo.toFixed(1)}%`, w - 50, h - 4); g.fillText('IN-SAMPLE CUMULATIVE RETURN (64 PTS)', 12, 14);
  }
  root.addEventListener('click', ev => {
    const f = ev.target.closest('.ck-filter button');
    if (f) { S.tapeFilter = f.dataset.f; root.querySelectorAll('.ck-filter button').forEach(b => b.classList.toggle('on', b === f)); S._tapeKey = null; renderTape(); return; }
    const row = ev.target.closest('#ckTape .tr');
    if (row && S) { const t = S.tape.find(x => String(x.id) === row.dataset.id); if (t) showCandidate(t); }
  });
  setInterval(drainTape, 50);
  function gaugeSvg(label, value, lo, hi, text, color) {
    const f = Math.max(0, Math.min(1, (value - lo) / ((hi - lo) || 1))), cx = 46, cy = 46, r = 32, a0 = Math.PI * 0.8, a1 = Math.PI * 2.2, a = a0 + (a1 - a0) * f;
    const p = (ang, rr) => `${(cx + rr * Math.cos(ang)).toFixed(1)} ${(cy + rr * Math.sin(ang)).toFixed(1)}`;
    return `<svg viewBox="0 0 92 70"><defs><filter id="gg${label}"><feGaussianBlur stdDeviation="1.6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
      <path d="M${p(a0, r)} A${r} ${r} 0 1 1 ${p(a1, r)}" fill="none" stroke="#2a2150" stroke-width="3" stroke-linecap="round"/>
      ${f > 0.01 ? `<path d="M${p(a0, r)} A${r} ${r} 0 ${a - a0 > Math.PI ? 1 : 0} 1 ${p(a, r)}" fill="none" stroke="${color}" stroke-width="3" stroke-linecap="round" filter="url(#gg${label})"/>` : ''}
      <line x1="${cx}" y1="${cy}" x2="${(cx + 24 * Math.cos(a)).toFixed(1)}" y2="${(cy + 24 * Math.sin(a)).toFixed(1)}" stroke="#fff" stroke-width="1.2" stroke-linecap="round"/><circle cx="${cx}" cy="${cy}" r="2.4" fill="${color}"/>
      <text x="${cx}" y="${cy + 20}" text-anchor="middle" font-family="Consolas,monospace" font-size="10" fill="#fff">${escHtml(text)}</text>
      <text x="${cx}" y="${cy + 29}" text-anchor="middle" font-family="Consolas,monospace" font-size="6.5" letter-spacing="1.4" fill="#9a93c4">${label}</text></svg>`;
  }

  function drawGauges() {
    const m = (S.best && S.best.metrics) || {}, has = S.best != null;
    const win = Number(m.win_rate_pct), tr = Number(m.trades), sc = S.best ? Number(S.best.fitness) : 0;
    const gaugesHtml = gaugeSvg('WIN', has && isFinite(win) ? win : 0, 0, 100, has && isFinite(win) ? `${win.toFixed(0)}%` : '—', '#14F195')
      + gaugeSvg('SCORE', has ? sc : 0, -5, 5, has ? sc.toFixed(2) : '—', '#9945FF')
      + gaugeSvg('TRADES', has && isFinite(tr) ? tr : 0, 0, Math.max(100, (S.minTrades || 30) * 8), has && isFinite(tr) ? String(tr) : '—', '#00C2FF')
      + `<div class="lead"><span>TOP CANDIDATE ${has ? `<b>${escHtml(famLabel(S.best))}</b> · ${escHtml(String(S.best.id).slice(0, 8))}` : '—'}</span>`
      + (has ? `<span>Net <b>${num(m.net_return_pct, 1)}%</b> · DD <b>${num(m.max_drawdown_pct, 1)}%</b> · PF <b>${m.profit_factor == null ? '—' : num(m.profit_factor, 2)}</b></span>` : '<span>Waiting for the first qualified candidate.</span>') + `</div>`;
    if (gaugesHtml !== S._gaugesHtml) { S._gaugesHtml = gaugesHtml; $('ckGauges').innerHTML = gaugesHtml; }   // untouched DOM when nothing changed: no SVG-filter rebuild
  }

  function drawBeat() {
    const cv = $('ckBeat'); if (!cv) return;
    const scale = Math.min(3, Math.max(2, window.devicePixelRatio || 1)), w = cv.clientWidth, h = cv.clientHeight; if (!w || !h) return;
    if (cv.width !== Math.round(w * scale)) { cv.width = Math.round(w * scale); cv.height = Math.round(h * scale); }
    const g = cv.getContext('2d'); g.setTransform(scale, 0, 0, scale, 0, 0); g.clearRect(0, 0, w, h);
    const now = Math.floor(Date.now() / 1000), N = 180, beat = S.beat || {};
    let mx = 1; for (let i = 0; i < N; i++) mx = Math.max(mx, beat[now - i] || 0);
    const bw = w / N;
    for (let i = 0; i < N; i++) {
      const v = beat[now - (N - 1 - i)] || 0, bh = v ? Math.max(2, v / mx * (h - 6)) : 1;
      g.fillStyle = v ? `hsla(${150 + (1 - v / mx) * 110},90%,60%,${0.35 + 0.6 * v / mx})` : 'rgba(154,147,196,0.15)';
      g.fillRect(i * bw, h - bh, Math.max(1, bw - 0.6), bh);
    }
    g.fillStyle = '#9a93c4'; g.font = '9px Consolas, monospace'; g.fillText(`${S.status === 'running' ? ((now - (S.lastEventAt ? Math.floor(S.lastEventAt / 1000) : now)) + 's since last event') : ''}`, w - 120, 9);
  }
  function cssVar(name, fallback) {
    return getComputedStyle(root).getPropertyValue(name).trim() || fallback;
  }

  function drawCurves() {
    const canvas = $('ckCanvas');
    const scale = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) { canvas.width = Math.round(w * scale); canvas.height = Math.round(h * scale); }
    const g = canvas.getContext('2d');
    g.setTransform(scale, 0, 0, scale, 0, 0);
    g.clearRect(0, 0, w, h);
    const now = performance.now();
    // Candidate paths are transient: after ten seconds they fade, then leave the
    // render queue entirely. The current best remains as the stable visual anchor.
    S.curves = S.curves.filter(c => now - c.born < CURVE_VISIBLE_MS + CURVE_FADE_MS);
    const curves = S.curves.filter(c => c.kind === 'ok' && Number(c.eq?.[c.eq.length - 1]) > 0);
    const bestCurve = S.best && S.best.eq && S.best.eq.length > 1 && S.best.eq[S.best.eq.length - 1] > 0 ? {eq: S.best.eq, kind: 'best', born: S.best.born || 0} : null;   // positive net profit only
    const top = 40, bottom = h - 26, left = 2, right = w - 2;
    // faint grid
    g.lineWidth = 1; g.strokeStyle = 'rgba(154,147,196,0.07)';
    for (let i = 0; i <= 4; i++) { const gy = top + (bottom - top) * i / 4; g.beginPath(); g.moveTo(left, gy); g.lineTo(right, gy); g.stroke(); }
    for (let i = 1; i < 8; i++) { const gx = left + (right - left) * i / 8; g.beginPath(); g.moveTo(gx, top); g.lineTo(gx, bottom); g.stroke(); }
    g.font = '9.5px Consolas, monospace';
    // The current fitness leader is an anchor, not a transient candidate trace.
    // It survives the ten-second cleanup and is replaced only by a higher-fitness,
    // positive-net-profit candidate.
    if (!curves.length && !bestCurve) {
      // This used to plot the raw market price as a fake "candidate" squiggle while nothing had been evaluated
      // yet -- it looked exactly like a real equity curve but was not one, and showed on every run's first
      // second or two regardless of what the engine was actually doing. A plain status line instead.
      g.fillStyle = '#5b5488'; g.fillText('WAITING FOR THE FIRST ISLAND RECORD…', left, h - 10);
      return;
    }
    if (bestCurve) curves.push(bestCurve);
    // Robust vertical scale: ignore the extreme tail (2 % lowest, 0.5 % highest points) so a single blown-up candidate does not
    // flatten the rest; the best curve is always fully inside; the zero line keeps room above it so profits read upward.
    const all = []; for (const c of curves) for (const v of c.eq) all.push(Math.max(-100, v));
    all.sort((p, q) => p - q);
    const quant = f => all[Math.min(all.length - 1, Math.max(0, Math.floor(f * (all.length - 1))))];
    let lo = Math.min(0, quant(0.02)), hi = Math.max(0, quant(0.995));
    if (bestCurve) for (const v of bestCurve.eq) { if (v < lo) lo = v; if (v > hi) hi = v; }
    lo = Math.max(lo, -100);
    // Profit reads upward from a baseline near the bottom of the chart: when there is real profit the zero line sits at most
    // ~30 % of the profit range above the bottom edge; deeper losers are simply cut at the bottom edge.
    if (hi >= 1) lo = Math.max(lo, -hi * 0.3);
    hi = Math.max(hi, 1);
    const pad = Math.max(0.5, (hi - lo) * 0.05); lo -= pad; hi += pad;
    const y = v => bottom - (v - lo) / (hi - lo) * (bottom - top);
    g.save(); g.beginPath(); g.rect(left - 2, top - 12, right - left + 4, bottom - top + 24); g.clip();
    const x = (j, n) => left + j / (n - 1) * (right - left);
    // Cubic Catmull–Rom interpolation yields a continuous, synapse-like path through
    // the engine's discrete equity samples without fabricating or resampling values.
    const traceSynapse = eq => {
      const n = eq.length;
      if (n < 2) return;
      const point = j => ({x: x(j, n), y: y(eq[j])});
      const first = point(0);
      g.moveTo(first.x, first.y);
      for (let j = 0; j < n - 1; j++) {
        const p0 = point(Math.max(0, j - 1)), p1 = point(j);
        const p2 = point(j + 1), p3 = point(Math.min(n - 1, j + 2));
        g.bezierCurveTo(
          p1.x + (p2.x - p0.x) / 6, p1.y + (p2.y - p0.y) / 6,
          p2.x - (p3.x - p1.x) / 6, p2.y - (p3.y - p1.y) / 6,
          p2.x, p2.y,
        );
      }
    };
    g.strokeStyle = 'rgba(154,147,196,0.28)'; g.setLineDash([2, 4]);
    g.beginPath(); g.moveTo(left, y(0)); g.lineTo(right, y(0)); g.stroke(); g.setLineDash([]);
    g.fillStyle = '#5b5488'; g.fillText(`${hi.toFixed(1)}%`, right - 40, top + 4); g.fillText(`${lo.toFixed(1)}%`, right - 40, bottom + 12); g.fillText('0%', left + 2, y(0) - 4);
    g.fillText('EQUITY OF EVALUATED CANDIDATES', left, h - 4);
    g.lineJoin = 'round'; g.lineCap = 'round';
    const nCurves = curves.length - (bestCurve ? 1 : 0);
    g.globalCompositeOperation = 'lighter';
    curves.forEach((c, i) => {
      if (c.kind === 'best') return;
      const age = (i + 1) / Math.max(1, nCurves);
       const elapsed = Math.max(0, now - (c.born || now));
       const fade = elapsed <= CURVE_VISIBLE_MS ? 1 : Math.max(0, 1 - (elapsed - CURVE_VISIBLE_MS) / CURVE_FADE_MS);
       const alpha = (0.18 + 0.30 * age) * fade, lw = 3;
       for (const pass of [{w: lw, a: alpha}]) {
         g.strokeStyle = `rgba(248,250,252,${pass.a.toFixed(3)})`; g.lineWidth = pass.w;
        g.beginPath();
         traceSynapse(c.eq);
        g.stroke();
      }
    });
    g.globalCompositeOperation = 'source-over';
    g.restore();
    g.save(); g.beginPath(); g.rect(left - 2, top - 12, right - left + 4, bottom - top + 24); g.clip();
    if (bestCurve) {
       const n = bestCurve.eq.length;
       g.save(); g.shadowColor = 'rgba(255,255,255,.28)'; g.shadowBlur = 6; g.strokeStyle = '#ffffff'; g.lineWidth = 3.25;
       g.beginPath(); traceSynapse(bestCurve.eq); g.stroke(); g.restore();
      const lx = x(n - 1, n), ly = y(bestCurve.eq[n - 1]);
       g.beginPath(); g.arc(lx, ly, 3, 0, 6.2832); g.fillStyle = '#ffffff'; g.shadowColor = 'rgba(255,255,255,.35)'; g.shadowBlur = 8; g.fill(); g.shadowBlur = 0;
    }
    g.restore();
  }

  function arc(cx, cy, r, a0, a1) {
    const p = a => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    const [x0, y0] = p(a0), [x1, y1] = p(a1);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  }

  // ---- Run dial: canvas progress dial (Solana palette). All values are real run data. ----
  const DIAL_STAGES = [
    // [key, label, x, y (fractions of the dial radius), done(S), active(S)]
    ['data', 'DATA VALIDATION', 0, -0.75, S => S.done.has('data') || S.stage !== 'data', S => S.stage === 'data'],
    ['search', 'GENETIC SEARCH (IS)', 0.60, -0.31, S => S.done.has('search'), S => S.stage === 'search'],
    ['oos', 'Validation RANKING', 0.60, 0.35, S => S.done.has('oos'), S => S.stage === 'oos'],
    ['mc', 'MONTE CARLO', 0, 0.75, S => S.done.has('mc'), S => S.stage === 'mc'],
    ['wfo', 'WALK-FORWARD', -0.60, 0.35, S => S.done.has('wfo'), S => S.stage === 'wfo'],
    ['validation', 'VALIDATION GATES', -0.60, -0.31, S => S.done.has('validation'), S => S.stage === 'validation'],
  ];
  const dialAnim = {mem: 0, tempo: 0, gen: 0};

  function drawDial() {
    const cv = $('ckDial'); if (!cv) return;
    const size = cv.clientWidth, scale = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1)); if (!size) return;
    if (cv.width !== Math.round(size * scale)) { cv.width = Math.round(size * scale); cv.height = Math.round(size * scale); }
    const g = cv.getContext('2d'); g.setTransform(scale, 0, 0, scale, 0, 0); g.clearRect(0, 0, size, size);
    const C = size / 2, R = size / 2 - 3, pct = progressPercent();
    const P = (a, r) => [C + Math.cos(a) * r, C + Math.sin(a) * r], top = -Math.PI / 2;
    const font = (px, w = 400) => `${w} ${Math.max(7, px)}px "JetBrains Mono", Consolas, monospace`;
    const label = (txt, x, y, col, px = R * 0.036, ls = 1.1, weight = 700) => { g.font = font(px, weight); g.fillStyle = col; g.textAlign = 'center'; g.textBaseline = 'middle'; if ('letterSpacing' in g) g.letterSpacing = `${ls}px`; g.fillText(txt, x, y); if ('letterSpacing' in g) g.letterSpacing = '0px'; };
    // fine tick ring + discs
    // Static layer (240 ticks + disc) is drawn once per size into an offscreen canvas and blitted every frame.
    const sk = `${size}x${scale}`;
    if (!dialAnim.layer || dialAnim.layerKey !== sk) {
      const lc = document.createElement('canvas'); lc.width = cv.width; lc.height = cv.height;
      const lg = lc.getContext('2d'); lg.setTransform(scale, 0, 0, scale, 0, 0);
      for (let k = 0; k < 240; k++) { const a = k / 240 * 6.2832, [x1, y1] = P(a, R * 0.955), [x2, y2] = P(a, R * 0.995); lg.strokeStyle = `rgba(154,147,196,${k % 10 ? 0.07 : 0.2})`; lg.lineWidth = 0.7; lg.beginPath(); lg.moveTo(x1, y1); lg.lineTo(x2, y2); lg.stroke(); }
      lg.beginPath(); lg.arc(C, C, R * 0.935, 0, 6.2832); lg.fillStyle = '#05030f'; lg.fill(); lg.strokeStyle = 'rgba(154,147,196,.28)'; lg.lineWidth = 1; lg.stroke();
      // Clear, static boundaries for the four dial quadrants.
      lg.strokeStyle = 'rgba(203,213,225,.38)'; lg.lineWidth = 1.2;
      for (const a of [0, Math.PI / 2, Math.PI, Math.PI * 1.5]) { lg.beginPath(); lg.moveTo(C, C); lg.lineTo(...P(a, R * 0.89)); lg.stroke(); }
      dialAnim.layer = lc; dialAnim.layerKey = sk;
    }
    g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(dialAnim.layer, 0, 0); g.restore();
    // Static progress arc and a high-contrast chrome-yellow arrow head.
    const pa = top + Math.min(pct, 99.9) / 100 * 6.2832;
    if (pct > 0.2) { const ag = g.createLinearGradient(0, 0, size, size); ag.addColorStop(0, '#9945FF'); ag.addColorStop(1, '#14F195'); g.save(); g.shadowColor = '#14F195'; g.shadowBlur = 8; g.strokeStyle = ag; g.lineWidth = 1.8; g.beginPath(); g.arc(C, C, R * 0.9, top, pa); g.stroke(); g.restore(); }
    g.strokeStyle = 'rgba(248,250,252,.90)'; g.lineWidth = 2; g.beginPath(); g.moveTo(C, C); g.lineTo(...P(pa, R * 0.84)); g.stroke();
    for (let k = 0; k < 8; k++) { const a = top + k * Math.PI / 4, [x, y] = P(a, R * 0.955), major = k % 2 === 0; g.strokeStyle = major ? 'rgba(20,241,149,.8)' : 'rgba(154,147,196,.4)'; g.lineWidth = 0.9; g.beginPath(); g.arc(x, y, major ? 3.2 : 2, 0, 6.2832); g.stroke(); if (major) { g.beginPath(); g.moveTo(x - 6, y); g.lineTo(x + 6, y); g.moveTo(x, y - 6); g.lineTo(x, y + 6); g.stroke(); } }
    { const [hx, hy] = P(pa, R * 0.9), wing = R * 0.045, tail = P(pa + Math.PI, R * 0.05); g.save(); g.fillStyle = '#facc15'; g.strokeStyle = '#eab308'; g.lineWidth = 1; g.beginPath(); g.moveTo(hx, hy); g.lineTo(hx + Math.cos(pa + Math.PI / 2) * wing, hy + Math.sin(pa + Math.PI / 2) * wing); g.lineTo(...tail); g.lineTo(hx + Math.cos(pa - Math.PI / 2) * wing, hy + Math.sin(pa - Math.PI / 2) * wing); g.closePath(); g.fill(); g.stroke(); g.restore(); }
    // stage labels (clockwise from the top)
    for (const [, name, fx, fy, doneF, actF] of DIAL_STAGES) { const act = actF(S), done = doneF(S) && !act; label(name, C + fx * R, C + fy * R, act ? '#ffffff' : done ? '#f8fafc' : '#ffffff', R * 0.040, 0.4, 700); }
    // centre read-out
    g.textAlign = 'center'; g.textBaseline = 'alphabetic'; g.font = font(R * 0.17, 500); g.fillStyle = '#ffffff'; g.save(); g.shadowColor = 'rgba(20,241,149,.5)'; g.shadowBlur = 10;
    const num = String(Math.floor(pct)); g.fillText(num, C - R * 0.04, C - R * 0.2); g.restore(); g.font = font(R * 0.085); g.fillStyle = '#9a93c4'; g.textAlign = 'left'; g.fillText('%', C - R * 0.04 + g.measureText(num).width * 0.0 + R * (0.1 * num.length) * 0.62, C - R * 0.2); g.textAlign = 'center';
    label('PROGRESS', C, C - R * 0.1, '#6f68a0', R * 0.034, 1.4);
    if (S.genTotal) { const bw = R * 0.2, bh = R * 0.075; g.strokeStyle = '#14F195'; g.lineWidth = 0.9; g.strokeRect(C - bw / 2, C - R * 0.005 - bh / 2, bw, bh); label(`GEN ${S.gen || 0}`, C, C, '#14F195', R * 0.04, 1); }
    label(S.stage === 'search' ? 'STAGE' : (STAGES.find(s => s[0] === S.stage) || ['', ''])[1].toUpperCase(), C, C + R * 0.135, '#4d4780', R * 0.03, 1.2);
    const q = S.bank || 0; label(q ? `+${q}` : '—', C, C + R * 0.2, '#14F195', R * 0.06, 1);
    const fits = S.avgFit; label(`AVG ${fits === null || fits === undefined ? '—' : fits.toFixed(1)}`, C + R * 0.4, C + R * 0.04, '#4d4780', R * 0.032, 1);
    // three sub-dials: memory %, tempo /min, generation
    const nowS = Math.floor(Date.now() / 1000); let recent = 0; for (let i = 0; i < 60; i++) recent += (S.beat || {})[nowS - i] || 0;
    const targets = {mem: S.sys && S.sys.mem != null ? S.sys.mem / 100 : 0, tempo: Math.min(1, recent / Math.max(60, (S.peakTempo = Math.max(S.peakTempo || 0, recent)))), gen: S.genTotal ? Math.min(1, (S.gen || 0) / S.genTotal) : 0};
    for (const k in targets) dialAnim[k] += (targets[k] - dialAnim[k]) * 0.08;
    const mini = (fx, fy, rr, val, txtLabel, col, bigTxt, valTxt) => {
      const x = C + fx * R, y = C + fy * R, r = rr * R; g.strokeStyle = 'rgba(154,147,196,.3)'; g.lineWidth = 0.8; g.beginPath(); g.arc(x, y, r, 0, 6.2832); g.stroke();
      for (let k = 0; k < 24; k++) { const a = k / 24 * 6.2832; g.strokeStyle = 'rgba(154,147,196,.14)'; g.beginPath(); g.moveTo(x + Math.cos(a) * r * 1.12, y + Math.sin(a) * r * 1.12); g.lineTo(x + Math.cos(a) * r * 1.22, y + Math.sin(a) * r * 1.22); g.stroke(); }
      const a0 = Math.PI * 0.75, a1 = a0 + Math.PI * 1.5 * val; g.strokeStyle = col; g.lineWidth = 1.6; g.beginPath(); g.arc(x, y, r, a0, a1); g.stroke();
      g.strokeStyle = 'rgba(220,214,255,.75)'; g.lineWidth = 1; g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a1) * r * 0.82, y + Math.sin(a1) * r * 0.82); g.stroke(); g.fillStyle = col; g.beginPath(); g.arc(x, y, 1.8, 0, 6.2832); g.fill();
      if (txtLabel) label(txtLabel, x, y + r + R * 0.1, '#6f68a0', R * 0.033, 1.2);
      if (valTxt) label(valTxt, x, y + r * 0.6, col, R * 0.036, 0.8);
      if (bigTxt) label(bigTxt, x, y + r + R * 0.1, col, R * 0.05, 1);
    };
    mini(-0.44, 0.27, 0.15, dialAnim.mem, 'SYSTEM MEMORY', '#9945FF', null, S.sys && S.sys.mem != null ? `${S.sys.mem}` : '—');
    mini(0.44, 0.27, 0.15, dialAnim.tempo, 'EVALUATION RATE', '#00C2FF', null, `${recent}`);
    mini(0, 0.5, 0.115, dialAnim.gen, null, '#14F195', S.genTotal ? `${S.gen || 0} / ${S.genTotal}` : '0 / 0');
    label('RUN GENERATION', C, C + R * 0.715, '#ffffff', R * 0.033, 1.2, 700);
    updateStages();
  }

  function updateStages() {
    const stagesHtml = STAGES.map(([key, label]) => {
      const done = S.done.has(key), active = S.stage === key && !done;
      let right = done ? 'done' : active ? 'active' : '—';
      if (key === 'search' && S.genTotal && !done) right = active ? `gen ${S.gen}/${S.genTotal}` : '—';
      if (key === 'oos' && active && S.oosTotal) right = `${S.oosRanked}/${S.oosTotal}`;
      if (key === 'validation' && S.validation) right = S.validation.passed ? 'passed' : 'not passed';
      return `<div class="${done ? 'done' : active ? 'active' : ''}"><span>${escHtml(label)}</span><span>${escHtml(right)}</span></div>`;
    }).join('');
    if (stagesHtml !== S._stagesHtml) { S._stagesHtml = stagesHtml; $('ckStages').innerHTML = stagesHtml; }
  }

  // Animation + clock while a run is live (local drawing only; no network, no invented data).
  // One vsync-aligned loop instead of a 40 ms timer: the dial and the curve chart are drawn on alternating frames (each ~30 fps),
  // so no single frame carries both heavy canvases; the clock and the activity bars refresh a few times per second.
  let ckFrame = 0, ckSlow = 0;
  function ckLoop(ts) {
    requestAnimationFrame(ckLoop);
    if (!S || document.hidden) return;
    ckFrame++;
    if (S.status === 'running') {
      if (ts - ckSlow > 250) { ckSlow = ts; updateClock(); drawBeat(); }
      if (ckFrame % 2) drawCurves(); else drawDial();
    } else if (S.best?.eq?.length > 1 || S.curves.some(c => c.born && performance.now() - c.born < CURVE_VISIBLE_MS + CURVE_FADE_MS)) drawCurves();
  }
  requestAnimationFrame(ckLoop);

  function showValidation(v, runId) {
    document.querySelector('.ck-modal')?.remove();
    const rows = (v.checks || []).map(c => {
      const val = Array.isArray(c.value) ? (c.value.length ? c.value.join('; ') : 'none') : (typeof c.value === 'number' ? (Number.isInteger(c.value) ? String(c.value) : num(c.value)) : c.value);
      return `<tr><td class="${c.passed ? 'pass' : 'fail'}">${c.passed ? 'PASS' : 'FAIL'}</td><td>${escHtml(c.label)}<br><span style="color:#b4acd9">${escHtml(val)} · threshold ${escHtml(c.threshold)}</span></td></tr>`;
    }).join('');
    const modal = document.createElement('div');
    modal.className = 'ck-modal';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.innerHTML = `<div>
      <div class="ck-eyebrow">Run complete · ${escHtml((runId || '').slice(0, 12))}</div>
      <h2>${v.passed ? 'Selected system passed every validation gate' : 'Selected system did not pass every validation gate'}</h2>
      <div style="font-size:12px;color:#b4acd9">Genome ${escHtml(v.genome_id)} · ${Number(v.bank_passed_all_gates ?? v.bank_passed_oos_gates ?? 0)} of ${Number(v.bank_size || 0)} databank systems passed every validation gate</div>
      <table>${rows}</table>
      <div style="font-size:11px;color:#b4acd9">Gates use historical simulations only. Passing them does not predict future results; confirm on fresh forward data before any use.</div>
      <div class="ck-actions"><button class="button primary" data-ck="results">VIEW FULL RESULTS</button><button class="button secondary" data-ck="close">CLOSE</button></div></div>`;
    modal.addEventListener('click', ev => {
      const action = ev.target?.dataset?.ck;
      if (ev.target === modal || action === 'close') modal.remove();
      if (action === 'results') {
        modal.remove();
        try { if (typeof showRun === 'function') showRun(runId); else if (typeof goto === 'function') goto('results'); } catch (_) {}
      }
    });
    document.addEventListener('keydown', function onKey(ev) { if (ev.key === 'Escape') { modal.remove(); document.removeEventListener('keydown', onKey); } });
    document.body.appendChild(modal);
    modal.querySelector('[data-ck=results]').focus();
  }

  function authHeaders() {
    const h = {Accept: 'text/event-stream'};
    try { if (typeof desktopGate !== 'undefined' && desktopGate && desktopSessionToken) h.Authorization = `Bearer ${desktopSessionToken}`; } catch (_) {}
    return h;
  }

  async function stream(runId) {
    if (ctrl) ctrl.abort();
    const myCtrl = new AbortController();
    ctrl = myCtrl;
    reset(runId);
    let attempts = 0, ended = false;
    while (!ended && !myCtrl.signal.aborted && attempts < 20) {
      try {
        const path = `/api/runs/${encodeURIComponent(runId)}/events?since=${S.seq}`;
        const url = typeof apiUrl === 'function' ? apiUrl(path) : path;
        const res = await fetch(url, {headers: authHeaders(), credentials: 'include', signal: myCtrl.signal, cache: 'no-store'});
        if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
        attempts = 0;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        for (;;) {
          const {value, done} = await reader.read();
          if (done) break;
          buf += decoder.decode(value, {stream: true});
          let cut;
          while ((cut = buf.indexOf('\n\n')) >= 0) {
            const block = buf.slice(0, cut); buf = buf.slice(cut + 2);
            let type = 'message', data = '';
            for (const line of block.split('\n')) {
              if (line.startsWith('event: ')) type = line.slice(7);
              else if (line.startsWith('data: ')) data += line.slice(6);
            }
            if (!data) continue;
            if (type === 'end') {
              ended = true;
              const info = JSON.parse(data || '{}');
              if (info.reason === 'no live buffer' && S.status === 'connecting') { S.status = info.status === 'completed' ? 'completed' : 'unavailable'; scheduleRender(); }
              break;
            }
            try { handle(type, JSON.parse(data)); } catch (err) { console.warn('Live Run event skipped', err); }
          }
          if (ended) break;
        }
      } catch (err) {
        if (myCtrl.signal.aborted) return;
        attempts++;
      }
      if (!ended && !myCtrl.signal.aborted) await new Promise(r => setTimeout(r, 1500));
    }
  }

  // Follow the run the existing Live Run controller starts (global `activeRun`).
  let followed = null;
  setInterval(() => {
    let current = null;
    try { current = typeof activeRun !== 'undefined' ? activeRun : null; } catch (_) {}
    if (current && current !== followed) { followed = current; stream(current); }
  }, 400);

  // `activeRun` only gets set when THIS tab's Start/Run button is clicked -- after a page reload
  // (or on a tab that never started the run itself), it is null and the cockpit above never
  // attaches, leaving Pause/Resume/Abort permanently disabled even though a run is genuinely in
  // progress server-side. Ask the server once for this account's own in-flight run and adopt it.
  (async () => {
    try {
      if ((typeof activeRun !== 'undefined' && activeRun) || typeof window.api !== 'function') return;
      const {items} = await window.api('/api/runs');
      const live = (items || []).find(x => ['queued', 'running', 'paused', 'pause_requested', 'pausing', 'cancelling'].includes(x.status));
      if (live && typeof activeRun !== 'undefined') {
        activeRun = live.id;
        if (typeof selectedRun !== 'undefined') selectedRun = live.id;
      }
    } catch (_) { /* best effort -- a run started in this tab still attaches normally */ }
  })();

  // The cockpit header's Pause/Resume/Abort are the only run controls (the old duplicate
  // #startResumeRun/#pauseRun/#cancelRun buttons and their inline handlers were removed).
  // Single source of truth for what each control shows, keyed by the run's real status (the one
  // status.* SSE pushes and run_end/validation set) -- not a client-side guess.
  const PAUSED_LIKE = ['paused', 'pause_requested', 'pausing'];
  const ACTIVE_LIKE = ['queued', 'running'];
  const TERMINAL_LIKE = ['completed', 'cancelled', 'failed'];
  function syncControls() {
    const status = S && S.runId ? S.status : null;
    root.querySelectorAll('[data-ck-ctrl]').forEach(b => {
      const id = b.dataset.ckCtrl;
      if (id === 'fullscreen') { b.textContent = document.fullscreenElement === root ? 'EXIT FULLSCREEN' : 'FULLSCREEN'; return; }
      if (id === 'startResumeRun') {
        b.disabled = !(status && PAUSED_LIKE.includes(status) && status !== 'cancelling');
        b.textContent = 'RESUME';
        return;
      }
      if (id === 'pauseRun') {
        b.disabled = !(status && ACTIVE_LIKE.includes(status));
        b.textContent = status && PAUSED_LIKE.includes(status) ? 'PAUSED' : 'PAUSE';
        return;
      }
      if (id === 'cancelRun') {
        b.disabled = !(status && status !== 'cancelling' && !TERMINAL_LIKE.includes(status));
        b.textContent = status === 'cancelling' ? 'ABORTING…' : 'ABORT';
      }
    });
  }
  root.addEventListener('click', ev => {
    const b = ev.target.closest('[data-ck-ctrl]');
    if (!b || b.disabled) return;
    const id = b.dataset.ckCtrl;
    if (id === 'fullscreen') {
      if (document.fullscreenElement) document.exitFullscreen?.(); else root.requestFullscreen?.().catch(() => {});
      return;
    }
    if (id === 'cancelRun') {
      if (!window.confirm('Abort this run? It cannot be resumed; completed evaluations are discarded.')) return;
      const runId = S?.runId;
      if (!runId || typeof window.api !== 'function') return;
      b.disabled = true;
      window.api('/api/runs/' + encodeURIComponent(runId) + '/cancel', {method: 'POST'})
        .then(() => {
          S.status = 'cancelling';
          scheduleRender();
          syncControls();
        })
        .catch(err => {
          b.disabled = false;
          window.toast?.(err.message || 'Could not abort the run');
        });
      return;
    }
    if (id === 'pauseRun' || id === 'startResumeRun') {
      const runId = S?.runId;
      if (!runId || typeof window.api !== 'function') return;
      const action = id === 'pauseRun' ? 'pause' : 'resume';
      b.disabled = true;
      window.api('/api/runs/' + encodeURIComponent(runId) + '/' + action, {method: 'POST'})
        .then(() => {
          // Pause is cooperative: keep Abort live while the worker reaches a safe checkpoint.
          // The status.* SSE event (pushed the instant _check_pause_and_cancel acts on it) should
          // arrive first and override this; the reconcile poll below is only a fallback for it.
          S.status = action === 'pause' ? 'pause_requested' : 'resuming';
          scheduleRender();
          syncControls();
          let attempts = 0;
          const reconcile = () => window.api('/api/runs/' + encodeURIComponent(runId))
            .then(state => {
              if (!S || S.runId !== runId) return;
              S.status = state.status || S.status;
              scheduleRender();
              syncControls();
              if (action === 'pause' && S.status === 'running' && ++attempts < 80) setTimeout(reconcile, 250);
            })
            .catch(() => { b.disabled = false; });
          setTimeout(reconcile, 250);
        })
        .catch(err => {
          b.disabled = false;
          window.toast?.(err.message || `Could not ${action} the run`);
        });
      return;
    }
  });
  document.addEventListener('fullscreenchange', () => { syncControls(); scheduleRender(); });
  syncControls();

  // Fold the legacy Live Run cards (timeline, health, 3D population, fitness history, verdicts)
  // into a collapsible run log. Their elements and IDs stay intact; the run-control buttons that
  // used to live in the timeline card were removed, Pause/Resume/Abort now live only above, in
  // the cockpit header.
  const liveView = document.getElementById('view-live');
  if (liveView && !liveView.querySelector('.ck-log')) {
    const legacy = [];
    for (let el = root.nextElementSibling; el; el = el.nextElementSibling) legacy.push(el);
    if (legacy.length) {
      const log = document.createElement('details');
      log.className = 'ck-log';
      log.innerHTML = '<summary>Run log · engine messages, timeline and legacy telemetry</summary><div class="ck-log-body"></div>';
      legacy.forEach(el => log.lastElementChild.appendChild(el));
      root.after(log);
    }
  }

  window.addEventListener('resize', scheduleRender);
  window.snLiveCockpit = {attach: id => { followed = id; return stream(id); }, showValidation};
  S = {runId: null, seq: 0, status: 'idle', stage: 'data', done: new Set(), tested: 0, qualified: 0, oosRanked: 0, oosTotal: 0,
       rejections: {}, curves: [], best: null, gen: 0, genTotal: 0, islands: 0, island: 0, tape: [], market: '—', validation: null, t0: null, tEnd: null, genStats: {}, dots: [], price: null, minTrades: null, seed: null, famCounts: {}, closest: null, sys: null, lastEventAt: null};
  render();
})();
