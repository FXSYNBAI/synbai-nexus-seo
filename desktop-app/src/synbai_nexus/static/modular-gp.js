/* SYNBAI Nexus · Modular GP (multi-block evolution) front-end wiring.
 * Loaded last so it can safely extend runRequest() and the New Strategy panel without
 * touching the existing builder, new-test quick panel or run controller.
 * JSON keys here mirror engine.py 1:1: spec.architecture === "modular_gp", spec.entry_conditions
 * (1-3 {block,params}), spec.order_type ({block,params}) and spec.exit_blocks.sl_tp /
 * .management ({block,params}). candidate_space.modular_gp_blocks / .gp_stop_mode are read by
 * _genetic_search_inner() in engine.py.
 */
(() => {
  'use strict';
  const $id = id => document.getElementById(id);
  const escHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  const BLOCK_LABELS = {
    ema_cross: 'EMA Cross', price_vs_ema: 'Price vs EMA', supertrend_state: 'Supertrend',
    rsi_level: 'RSI Level', macd_signal_cross: 'MACD Cross', stochastic_cross: 'Stochastic Cross',
    adx_trend_filter: 'ADX Trend Filter', bollinger_band_signal: 'Bollinger Band',
    donchian_channel_breakout: 'Donchian Breakout', atr_volatility_expansion: 'ATR Volatility Expansion',
    bar_range_breakout: 'Bar Range Breakout', order_market_next_open: 'Market (Next Open)',
    order_stop_atr_breakout: 'Pending Stop (ATR Breakout)', exit_atr_sl_tp: 'Dynamic ATR SL/TP',
    exit_trailing_and_time: 'Trailing / Breakeven / Time Exit',
  };

  function isModular(strategy) { return !!strategy && strategy.architecture === 'modular_gp'; }

  // One short, human-readable expression per block, e.g. "RSI(14) < 32" or "Stop ATR(0.4)".
  function blockLabel(c) {
    if (!c || !c.block) return '—';
    const p = c.params || {};
    switch (c.block) {
      case 'ema_cross': return `EMA(${p.fast}) x EMA(${p.slow})`;
      case 'price_vs_ema': return `Price vs EMA(${p.period})`;
      case 'supertrend_state': return `Supertrend(${p.atr_period},${p.multiplier})`;
      case 'rsi_level': { const rev = p.mode !== 'momentum'; const lvl = rev ? p.level : (100 - p.level); return `RSI(${p.period}) ${rev ? '<' : '>'} ${lvl}`; }
      case 'macd_signal_cross': return `MACD(${p.fast}/${p.slow}/${p.signal})`;
      case 'stochastic_cross': return `Stoch(${p.k_period},${p.d_period})`;
      case 'adx_trend_filter': return `ADX(${p.period}) ≥ ${p.min_adx}`;
      case 'bollinger_band_signal': return `BB(${p.period},${p.deviations})${p.mode === 'reversion' ? ' reversion' : ' breakout'}`;
      case 'donchian_channel_breakout': return `Donchian(${p.period})`;
      case 'atr_volatility_expansion': return `ATR Expansion(${p.atr_period}/${p.ma_period})`;
      case 'bar_range_breakout': return `Bar Range(${p.atr_period})`;
      case 'order_market_next_open': return 'Market (Next Open)';
      case 'order_stop_atr_breakout': return `Stop ATR(${p.atr_mult})`;
      case 'exit_atr_sl_tp': return `SL/TP ATR(${p.sl_mult}/${p.tp_mult})`;
      case 'exit_trailing_and_time': return `Trail ${p.trail_atr_mult} · BE ${p.be_trigger_r} · ${p.max_bars} bars`;
      default: return BLOCK_LABELS[c.block] || c.block;
    }
  }

  // "RSI(14) < 32 AND Price vs EMA(50) · Stop ATR(0.4) · SL/TP ATR(2.0/4.0)"
  function dnaLabel(strategy) {
    if (!isModular(strategy)) return strategy?.family || '—';
    const conds = (strategy.entry_conditions || []).map(blockLabel).join(' AND ') || '—';
    const order = blockLabel(strategy.order_type);
    const slTp = blockLabel(strategy.exit_blocks?.sl_tp);
    return `${conds} · ${order} · ${slTp}`;
  }

  function badgeHtml(strategy) {
    return isModular(strategy) ? '<span class="badge" style="background:#1d2d49;color:#8ec9ff;border:1px solid #2f4a74">MODULAR GP</span>' : '';
  }

  // Full block tree as a small definition list, for an "expand to see every parameter" view.
  function blockTreeHtml(strategy) {
    if (!isModular(strategy)) return '';
    const row = (title, c) => `<div style="padding:4px 0;border-bottom:1px dashed #2c3934"><b>${escHtml(title)}</b> · ${escHtml(blockLabel(c))}<div class="hint" style="margin-top:2px">${escHtml(JSON.stringify(c?.params || {}))}</div></div>`;
    const conds = (strategy.entry_conditions || []).map((c, i) => row(`Entry ${i + 1}`, c)).join('');
    const order = row('Order type', strategy.order_type);
    const slTp = row('Exit · SL/TP', strategy.exit_blocks?.sl_tp);
    const mgmt = row('Exit · management', strategy.exit_blocks?.management);
    return `<div style="font-size:11px">${conds}${order}${slTp}${mgmt}</div>`;
  }

  window.snModularGp = {isModular, blockLabel, dnaLabel, badgeHtml, blockTreeHtml};

  // ---------------- New Strategy panel: show/hide + collect the building-blocks selection ----------------
  function panelVisible() { return $id('strategyPreset')?.value === 'modular_gp'; }

  function syncPanel() {
    const on = panelVisible();
    const panel = $id('modularGpPanel');
    if (panel) panel.style.display = on ? '' : 'none';
    const stopField = $id('gpStopModeField');
    if (stopField) stopField.style.display = on ? '' : 'none';
    // Keep step 06's legacy "Candidate parameter ranges" / custom-families panel hidden while
    // Modular GP is selected; they belong to the (family, params) architecture only.
    const customPanel = $id('customFamiliesPanel');
    if (on && customPanel && customPanel.style.display !== 'none') customPanel.style.display = 'none';
    const warn = $id('modularGpWarn');
    if (warn) {
      const n = document.querySelectorAll('.modular-entry-block:checked').length;
      warn.textContent = n === 0 ? 'Select at least one entry condition block.' : '';
    }
  }

  function modularGpBlocksForRun() {
    const entry = [...document.querySelectorAll('.modular-entry-block:checked')].map(x => x.value);
    const order = [...document.querySelectorAll('.modular-order-block:checked')].map(x => x.value);
    const allEntry = document.querySelectorAll('.modular-entry-block').length;
    const allOrder = document.querySelectorAll('.modular-order-block').length;
    const management = {
      trailing: $id('modularManagementToggles')?.querySelector('[data-mgmt="trailing"]')?.checked !== false,
      breakeven: $id('modularManagementToggles')?.querySelector('[data-mgmt="breakeven"]')?.checked !== false,
      time_exit: $id('modularManagementToggles')?.querySelector('[data-mgmt="time_exit"]')?.checked !== false,
    };
    const mgmtCustomized = !management.trailing || !management.breakeven || !management.time_exit;
    const blocks = {};
    if (entry.length && entry.length < allEntry) blocks.entry = entry;
    if (order.length && order.length < allOrder) blocks.order = order;
    if (mgmtCustomized) blocks.management = management;
    return Object.keys(blocks).length ? blocks : null;
  }

  document.addEventListener('change', ev => {
    if (ev.target.id === 'strategyPreset') syncPanel();
    if (ev.target.classList?.contains('modular-entry-block') || ev.target.classList?.contains('modular-order-block') || ev.target.classList?.contains('modular-mgmt-toggle')) syncPanel();
  });
  syncPanel();

  // ---------------- Extend runRequest() so candidate_space actually carries modular_gp ----------------
  if (typeof runRequest === 'function') {
    const _runRequest = runRequest;
    runRequest = function () {
      const r = _runRequest();
      if ($id('strategyPreset')?.value === 'modular_gp') {
        r.candidate_space = {preset: 'modular_gp'};
        const blocks = modularGpBlocksForRun();
        if (blocks) r.candidate_space.modular_gp_blocks = blocks;
        const stopMode = $id('gpStopMode')?.value;
        if (stopMode === 'until_full') r.candidate_space.gp_stop_mode = 'until_full';
        // Every modular_gp genome evolves its own ATR-based SL/TP/trailing/time exit, independent
        // of exit_mode/stop_loss_pips; risk_percent and fixed_lot sizing still work, sized from
        // each trade's own realized ATR distance (see _apply_account_sizing_modular in engine.py).
      }
      return r;
    };
  }
})();
