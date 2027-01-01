/* SYNBAI Nexus · Stop Loss / Take Profit input unit: PIPS, $ or % of equity.
 * The engine always works in pips (price distance). This module only converts what you type into the exact pip distance:
 *   $       -> pips = dollars / (reference lot x contract size x price per pip)
 *   % equity-> dollars = percent/100 x starting account balance, then as above
 * The reference lot is the "Fixed lot size" field. The pip inputs (#stopLossPips / #takeProfitPoints) stay the single source
 * of truth, so the risk preview and the run request keep working unchanged.
 */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const sl = $('stopLossPips'), tp = $('takeProfitPoints');
  if (!sl || !tp || $('slTpUnitBar')) return;
  const slField = sl.closest('.field'), grid = slField && slField.parentElement;
  if (!grid) return;

  const css = document.createElement('style');
  css.textContent = `
#slTpUnitBar{grid-column:1/-1;display:grid;gap:8px;border:1px solid #3a2f6e;border-radius:10px;padding:10px 12px;background:#120d2e}
#slTpUnitBar .seg{display:inline-flex;gap:10px;flex-wrap:wrap}
#slTpUnitBar .seg label{display:inline-flex;align-items:center;gap:8px;border:1px solid #3a2f6e;border-radius:8px;padding:6px 12px;cursor:pointer;font:600 11px "JetBrains Mono",Consolas,monospace;letter-spacing:.1em;color:#b4acd9;user-select:none}
#slTpUnitBar .seg label:has(input:checked){border-color:#14F195;color:#fff;background:linear-gradient(90deg,#9945FF22,#14F19522);box-shadow:0 0 10px #14F19533}
#slTpUnitBar .seg input{appearance:none;-webkit-appearance:none;width:16px;height:16px;margin:0;border:1.5px solid #5b5488;border-radius:4px;display:grid;place-content:center;cursor:pointer;background:#0a0620}
#slTpUnitBar .seg input:checked{background:#14F195;border-color:#14F195}
#slTpUnitBar .seg input:checked::after{content:"";width:8px;height:4px;border-left:2px solid #05030f;border-bottom:2px solid #05030f;transform:rotate(-45deg) translate(1px,-1px)}
#slTpUnitBar .vals{display:none;grid-template-columns:1fr 1fr;gap:10px}
#slTpUnitBar[data-u="usd"] .vals,#slTpUnitBar[data-u="pct"] .vals{display:grid}
#slTpUnitBar .vals label{display:block;font:10px "JetBrains Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:#b4acd9;margin-bottom:4px}
#slTpUnitBar .vals input{width:100%;box-sizing:border-box;background:#0a0620;color:#fff;border:1px solid #3a2f6e;border-radius:8px;padding:8px 10px;font:13px "JetBrains Mono",Consolas,monospace}
#slTpUnitBar .info{font:11px "JetBrains Mono",Consolas,monospace;color:#9a93c4}
#slTpUnitBar[data-u="usd"] ~ .field #stopLossPips,#slTpUnitBar[data-u="pct"] ~ .field #stopLossPips,
#slTpUnitBar[data-u="usd"] ~ .field #takeProfitPoints,#slTpUnitBar[data-u="pct"] ~ .field #takeProfitPoints{opacity:.65}`;
  document.head.appendChild(css);

  const bar = document.createElement('div');
  bar.id = 'slTpUnitBar'; bar.dataset.u = 'pct';
  bar.innerHTML = `<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><span style="font:10px 'JetBrains Mono',Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:#b4acd9">SL / TP unit</span>
    <div class="seg" role="group" aria-label="Stop loss and take profit unit"><label><input type="checkbox" data-u="pips"><span>PIPS</span></label><label><input type="checkbox" data-u="usd"><span>$ DOLLARS</span></label><label><input type="checkbox" data-u="pct" checked><span>% OF EQUITY</span></label></div></div>
    <div class="vals"><div><label id="slTpSlLabel">Stop Loss ($)</label><input id="slTpSlValue" type="number" min="0.01" step="0.1"></div><div><label id="slTpTpLabel">Take Profit ($)</label><input id="slTpTpValue" type="number" min="0.01" step="0.1"></div></div>
    <div class="info" id="slTpInfo"></div>`;
  grid.insertBefore(bar, slField);

  const num = id => Number($(id)?.value) || 0;
  const unitSize = () => num('exitUnitSize') || 0.1;
  const dollarsPerPipPerLot = () => unitSize() * (num('contractSizeOz') || 100);          // price distance of one pip x contract size
  const refLot = () => num('fixedLotSize') || 0.1;
  const toPips = (v, u) => { const usd = u === 'pct' ? v / 100 * (num('accountBalance') || 10000) : v; return usd / (dollarsPerPipPerLot() * refLot()); };
  const fromPips = (p, u) => { const usd = p * dollarsPerPipPerLot() * refLot(); return u === 'pct' ? usd / (num('accountBalance') || 10000) * 100 : usd; };
  const round = (v, d) => Math.round(v * 10 ** d) / 10 ** d;
  const fire = el => el.dispatchEvent(new Event('input', {bubbles: true}));

  function info() {
    const u = bar.dataset.u, pS = num('stopLossPips'), pT = num('takeProfitPoints'), usdS = pS * dollarsPerPipPerLot() * refLot(), usdT = pT * dollarsPerPipPerLot() * refLot(), bal = num('accountBalance') || 10000;
    $('slTpInfo').textContent = u === 'pips'
      ? `SL ${pS} pips ≈ $${usdS.toFixed(2)} (${(usdS / bal * 100).toFixed(2)}% of balance) · TP ${pT} pips ≈ $${usdT.toFixed(2)} (${(usdT / bal * 100).toFixed(2)}%) at the ${refLot()} reference lot.`
      : `Converted to ${pS.toFixed(1)} pips SL and ${pT.toFixed(1)} pips TP (price distance ${(pS * unitSize()).toFixed(2)} / ${(pT * unitSize()).toFixed(2)}). Reference lot = Fixed lot size (${refLot()}); risk-% sizing still sets the real lot per trade.`;
  }

  function riskPercentSizing() { return $('positionSizingMode')?.value === 'risk_percent'; }
  // In risk-% sizing, "% of equity" has no honest meaning for Take Profit either: TP's dollar value moves with
  // whatever lot risk-% sizing picks for that trade, same as SL, so showing it as its own independent % (via the
  // unrelated Fixed-lot-size conversion) produced a number with no real relationship to Stop Loss -- e.g. SL at
  // "Risk per trade %" and TP's old fixed-lot percentage could land at a coincidental, meaningless ratio (seen as
  // "TP is always 10x SL"). The honest relationship in this mode is the reward:risk multiple (TP pips / SL pips),
  // so that's what this field edits here; reward:risk is unit-less and has nothing to do with Fixed lot size.

  let syncing = false;   // re-entrancy guard: writing riskPerTradePct here re-fires the listener that calls setUnit again
  function applyFromValues() {
    if (syncing) return;
    const u = bar.dataset.u; if (u === 'pips') { info(); return; }
    if (u === 'pct' && riskPercentSizing()) {
      syncing = true;
      try { const risk = $('riskPerTradePct'); if (risk && risk.value !== $('slTpSlValue').value) { risk.value = $('slTpSlValue').value; fire(risk); } } finally { syncing = false; }
      const mult = Number($('slTpTpValue').value);
      if (mult > 0) { tp.value = round(num('stopLossPips') * mult, 1); fire(tp); }
    } else {
      const vs = Number($('slTpSlValue').value);
      if (vs > 0) { sl.value = round(toPips(vs, u), 1); fire(sl); }
      const vt = Number($('slTpTpValue').value);
      if (vt > 0) { tp.value = round(toPips(vt, u), 1); fire(tp); }
    }
    info();
  }

  function setUnit(u) {
    const prev = bar.dataset.u; bar.dataset.u = u;
    bar.querySelectorAll('.seg input').forEach(b => { b.checked = b.dataset.u === u; });
    const sym = u === 'usd' ? '$' : '% of equity';
    const riskPct = u === 'pct' && riskPercentSizing();
    $('slTpSlLabel').textContent = riskPct ? 'Risk per trade (%)' : `Stop Loss (${sym})`;
    $('slTpTpLabel').textContent = riskPct ? 'Take Profit (reward : risk)' : `Take Profit (${sym})`;
    bar.querySelector('.risk-note')?.remove();
    if (riskPct) {
      const note = document.createElement('div');
      note.className = 'info risk-note';
      note.style.cssText = 'color:#f2c36b';
      note.textContent = 'Risk-% sizing is on: Stop Loss above is the same number as "Risk per trade %" (step 03) -- editing either one updates both, since Stop Loss always costs exactly that % of equity AT THAT MOMENT (compounding), at any pip distance. Take Profit has no independent "% of equity" in this mode (its dollar value moves with whatever lot risk-% sizing picks, same as Stop Loss) -- it is set here as a reward:risk multiple of Stop Loss instead, e.g. 2 = Take Profit twice as far as Stop Loss.';
      bar.appendChild(note);
    }
    const small = id => { const el = $(id); if (el) el.textContent = u === 'pips' ? (el.dataset.orig || el.textContent) : `${u === 'usd' ? '$' : '% equity'} → pips`; };
    ['exitStopUnitLabel', 'exitTargetUnitLabel'].forEach(id => { const el = $(id); if (el && !el.dataset.orig) el.dataset.orig = el.textContent; small(id); });
    const readonly = u !== 'pips'; sl.readOnly = readonly || riskPct; tp.readOnly = readonly;
    if (u !== 'pips') {
      $('slTpSlValue').value = riskPct ? round(num('riskPerTradePct'), 3) : round(fromPips(num('stopLossPips'), u), u === 'pct' ? 3 : 2);
      $('slTpTpValue').value = riskPct ? round(num('takeProfitPoints') / (num('stopLossPips') || 1), 2) : round(fromPips(num('takeProfitPoints'), u), u === 'pct' ? 3 : 2);
      applyFromValues();
    } else info();
  }

  // Exactly one unit is checked at any time: checking another one switches, unchecking the active one is ignored.
  bar.addEventListener('change', ev => { const b = ev.target.closest('.seg input'); if (!b) return; if (!b.checked) { b.checked = true; return; } setUnit(b.dataset.u); });
  ['slTpSlValue', 'slTpTpValue'].forEach(id => $(id).addEventListener('input', applyFromValues));
  // Changing the lot, contract, balance, pip size or sizing mode re-derives the displayed $ / % values.
  ['fixedLotSize', 'contractSizeOz', 'accountBalance', 'exitUnitSize', 'positionSizingMode', 'riskPerTradePct'].forEach(id => { const el = $(id); if (el) el.addEventListener('input', () => { if (bar.dataset.u !== 'pips') setUnit(bar.dataset.u); else info(); }); });
  [sl, tp].forEach(el => el.addEventListener('input', info));
  setUnit(bar.dataset.u);
  window.snExitUnits = {setUnit, toPips, fromPips};
})();
