/* SYNBAI Nexus · strategy equity chart.
 * - Full timeline split into IN-SAMPLE and OUT-OF-SAMPLE periods with a marked Validation start, plus a retrospective temporal stability lane.
 * - Profit is drawn green (above the 0% line) and loss red (below it), for both the curve and its area.
 * - Right-hand scale with last-value tag, dashed grid, crosshair with axis tags, floating read-out, drawdown pane.
 * - Canvas is rendered at >= 2x so lines stay sharp on high-DPI screens.
 * Data is exactly what the engine saved for the candidate: the IS sketch, the Validation sketch, the run's timeline and WFO folds.
 * IS and Validation are separate simulations; the Validation curve is shown re-based onto the end of the IS curve (compounded) for one continuous view.
 */
(() => {
  'use strict';
  const GREEN = '#14F195', RED = '#ff5c8a', PURPLE = '#9945FF', CYAN = '#00C2FF', AMBER = '#ffd166', MUTED = '#9a93c4';
  const nice = (lo, hi, n) => {
    const span = (hi - lo) || 1, raw = span / n, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p, out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  };
  const num = (v, d = 2) => (v === null || v === undefined || !isFinite(v)) ? '—' : Number(v).toFixed(d);

  /* opts: {is:[%], oos:[%], timeline:{bars,is_end,wfo:[{fold,start,end}]}, wfo:[{fold,test_metrics:{net_return_pct}}], isMetrics, oosMetrics, title} */
  function mount(canvas, eq, opts = {}) {
    const isEq = Array.isArray(opts.is) ? opts.is.filter(isFinite) : null, oosEq = Array.isArray(opts.oos) ? opts.oos.filter(isFinite) : (Array.isArray(eq) ? eq.filter(isFinite) : []);
    const tl = opts.timeline && opts.timeline.bars ? opts.timeline : null;
    const segmented = !!(isEq && isEq.length > 1 && oosEq.length > 1 && tl);
    const bars = segmented ? tl.bars : 1, isEnd = segmented ? tl.is_end : 0;
    // Build one continuous series: {p: position 0..1, v: cumulative %, s: 'is'|'oos'}
    const pts = [];
    if (segmented) {
      isEq.forEach((v, i) => pts.push({p: i / (isEq.length - 1) * isEnd / bars, v, s: 'is'}));
      const base = 1 + isEq[isEq.length - 1] / 100;
      oosEq.forEach((v, j) => pts.push({p: (isEnd + j / (oosEq.length - 1) * (bars - isEnd)) / bars, v: (base * (1 + v / 100) - 1) * 100, s: 'oos'}));
    } else {
      oosEq.forEach((v, i) => pts.push({p: i / Math.max(1, oosEq.length - 1), v, s: 'oos'}));
    }
    let peak = 0; pts.forEach(q => { peak = Math.max(peak, q.v); q.dd = ((1 + q.v / 100) / (1 + peak / 100) - 1) * 100; });
    const wfoWin = (segmented && Array.isArray(tl.wfo)) ? tl.wfo : [];
    const wfoRes = Array.isArray(opts.wfo) ? opts.wfo : [];
    let hover = -1, t0 = performance.now(), raf = 0, destroyed = false;

    function draw(now) {
      if (destroyed) return;
      const scale = Math.min(3, Math.max(2, window.devicePixelRatio || 1)), w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) { canvas.width = Math.round(w * scale); canvas.height = Math.round(h * scale); }
      const g = canvas.getContext('2d'); g.setTransform(scale, 0, 0, scale, 0, 0); g.clearRect(0, 0, w, h);
      g.fillStyle = '#070416'; g.fillRect(0, 0, w, h);
      if (pts.length < 2) { g.fillStyle = MUTED; g.font = '12px Consolas, monospace'; g.fillText('No equity data saved for this candidate.', 16, h / 2); return; }
      const axisW = 60, L = 10, R = w - axisW, wfoH = wfoWin.length ? 30 : 0, ddH = Math.round(h * 0.17), T = 44;
      const wfoT = h - 18 - wfoH, ddB = wfoH ? wfoT - 8 : h - 20, ddT = ddB - ddH, mainB = ddT - 18;
      const prog = Math.min(1, (now - t0) / 1100), eased = 1 - Math.pow(1 - prog, 3), cut = eased;       // reveal left → right
      let lo = Math.min(0, ...pts.map(q => q.v)), hi = Math.max(0, ...pts.map(q => q.v)); const pad = Math.max(0.5, (hi - lo) * 0.08); lo -= pad; hi += pad;
      const X = p => L + p * (R - L), Y = v => mainB - (v - lo) / (hi - lo) * (mainB - T);
      const dMin = Math.min(-0.5, ...pts.map(q => q.dd)) * 1.1, Yd = v => ddT + (0 - v) / (0 - dMin) * (ddB - ddT);
      g.textBaseline = 'middle';
      // period bands: in-sample / out-of-sample
      if (segmented) {
        const sx = X(isEnd / bars);
        g.fillStyle = 'rgba(0,194,255,0.055)'; g.fillRect(L, T - 10, sx - L, ddB - T + 10);
        g.fillStyle = 'rgba(255,209,102,0.06)'; g.fillRect(sx, T - 10, R - sx, ddB - T + 10);
        g.strokeStyle = 'rgba(255,255,255,0.35)'; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(sx, T - 14); g.lineTo(sx, wfoT + wfoH); g.stroke(); g.setLineDash([]);
        g.font = '600 10px Consolas, monospace'; g.fillStyle = CYAN; g.fillText('IN-SAMPLE', L + 6, T - 2);
        g.fillStyle = AMBER; g.fillText('OUT-OF-SAMPLE', sx + 8, T - 2); g.fillStyle = MUTED; g.font = '9px Consolas, monospace'; g.fillText('Validation START', sx + 8, T + 10);
      }
      // grid + right scale
      g.font = '10.5px Consolas, monospace';
      for (const v of nice(lo, hi, 6)) {
        const y = Y(v); g.strokeStyle = v === 0 ? 'rgba(154,147,196,.45)' : 'rgba(154,147,196,.09)'; g.setLineDash(v === 0 ? [] : [2, 4]); g.beginPath(); g.moveTo(L, y); g.lineTo(R, y); g.stroke(); g.setLineDash([]);
        g.fillStyle = v > 0 ? 'rgba(20,241,149,.8)' : v < 0 ? 'rgba(255,92,138,.85)' : MUTED; g.fillText(`${v.toFixed(Math.abs(hi - lo) < 5 ? 2 : 1)}%`, R + 8, y);
      }
      const y0 = Y(0), shown = pts.filter(q => q.p <= cut + 1e-9);
      if (shown.length < 2) { if (prog < 1) raf = requestAnimationFrame(draw); return; }
      const trace = () => { g.beginPath(); shown.forEach((q, i) => i ? g.lineTo(X(q.p), Y(q.v)) : g.moveTo(X(q.p), Y(q.v))); };
      const area = () => { g.beginPath(); shown.forEach((q, i) => i ? g.lineTo(X(q.p), Y(q.v)) : g.moveTo(X(q.p), Y(q.v))); g.lineTo(X(shown[shown.length - 1].p), y0); g.lineTo(X(shown[0].p), y0); g.closePath(); };
      // profit region (above 0%) green, loss region (below 0%) red
      g.save(); g.beginPath(); g.rect(L, T - 14, R - L, y0 - (T - 14)); g.clip();
      const gf = g.createLinearGradient(0, T, 0, y0); gf.addColorStop(0, 'rgba(20,241,149,.34)'); gf.addColorStop(1, 'rgba(20,241,149,.03)'); area(); g.fillStyle = gf; g.fill();
      g.shadowColor = GREEN; g.shadowBlur = 12; g.strokeStyle = GREEN; g.lineWidth = 2.2; g.lineJoin = 'round'; trace(); g.stroke(); g.restore();
      g.save(); g.beginPath(); g.rect(L, y0, R - L, mainB + 14 - y0); g.clip();
      const rf = g.createLinearGradient(0, y0, 0, mainB); rf.addColorStop(0, 'rgba(255,92,138,.03)'); rf.addColorStop(1, 'rgba(255,92,138,.34)'); area(); g.fillStyle = rf; g.fill();
      g.shadowColor = RED; g.shadowBlur = 12; g.strokeStyle = RED; g.lineWidth = 2.2; g.lineJoin = 'round'; trace(); g.stroke(); g.restore();
      // last value tag
      const lastQ = shown[shown.length - 1], ly = Y(lastQ.v), up = lastQ.v >= 0, col = up ? GREEN : RED;
      g.strokeStyle = col; g.globalAlpha = 0.5; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(X(lastQ.p), ly); g.lineTo(R, ly); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
      g.fillStyle = col; g.fillRect(R + 2, ly - 9, axisW - 4, 18); g.fillStyle = '#05030f'; g.font = '600 10.5px Consolas, monospace'; g.fillText(`${lastQ.v.toFixed(2)}%`, R + 7, ly);
      g.save(); g.shadowColor = col; g.shadowBlur = 12; g.beginPath(); g.arc(X(lastQ.p), ly, 3.2, 0, 6.2832); g.fillStyle = col; g.fill(); g.restore();
      // drawdown pane (always a loss → red)
      g.strokeStyle = 'rgba(154,147,196,.2)'; g.beginPath(); g.moveTo(L, ddT); g.lineTo(R, ddT); g.stroke();
      const df = g.createLinearGradient(0, ddT, 0, ddB); df.addColorStop(0, 'rgba(255,92,138,.05)'); df.addColorStop(1, 'rgba(255,92,138,.4)');
      g.beginPath(); g.moveTo(X(shown[0].p), Yd(0)); shown.forEach(q => g.lineTo(X(q.p), Yd(q.dd))); g.lineTo(X(lastQ.p), Yd(0)); g.closePath(); g.fillStyle = df; g.fill();
      g.strokeStyle = RED; g.lineWidth = 1.2; g.beginPath(); shown.forEach((q, i) => i ? g.lineTo(X(q.p), Yd(q.dd)) : g.moveTo(X(q.p), Yd(q.dd))); g.stroke();
      g.font = '10px Consolas, monospace'; g.fillStyle = MUTED; g.fillText(`${dMin.toFixed(1)}%`, R + 8, ddB); g.fillText('0%', R + 8, ddT + 2); g.fillText('DRAWDOWN', L + 2, ddT + 10);
      // retrospective temporal stability lane (run-level windows + each fold's unseen-window result)
      if (wfoWin.length) {
        g.fillStyle = MUTED; g.font = '9px Consolas, monospace'; g.fillText('WALK-FORWARD · unseen test windows', L + 2, wfoT - 4);
        wfoWin.forEach(wn => {
          const x1 = X(wn.start / bars), x2 = X(wn.end / bars), r = wfoRes.find(f => f.fold === wn.fold), m = r && r.test_metrics ? Number(r.test_metrics.net_return_pct) : null;
          const c = m === null || !isFinite(m) ? PURPLE : m >= 0 ? GREEN : RED;
          g.fillStyle = c === GREEN ? 'rgba(20,241,149,.18)' : c === RED ? 'rgba(255,92,138,.2)' : 'rgba(153,69,255,.2)'; g.fillRect(x1 + 1, wfoT, x2 - x1 - 2, wfoH);
          g.strokeStyle = c; g.lineWidth = 1; g.strokeRect(x1 + 1.5, wfoT + .5, x2 - x1 - 3, wfoH - 1);
          g.fillStyle = '#fff'; g.font = '600 9.5px Consolas, monospace'; g.fillText(`F${wn.fold}${m === null ? '' : '  ' + (m >= 0 ? '+' : '') + m.toFixed(1) + '%'}`, x1 + 6, wfoT + wfoH / 2);
        });
      }
      g.fillStyle = MUTED; g.font = '10px Consolas, monospace'; g.fillText(opts.title || 'CUMULATIVE RETURN · IS → Validation', L + 2, 14);
      g.fillStyle = 'rgba(154,147,196,.7)'; g.fillText('START', L, h - 6); g.textAlign = 'right'; g.fillText('END', R, h - 6); g.textAlign = 'left';
      // crosshair
      if (hover >= 0 && hover < shown.length) {
        const q = shown[hover], x = X(q.p), y = Y(q.v), c = q.v >= 0 ? GREEN : RED;
        g.strokeStyle = 'rgba(255,255,255,.45)'; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(x, T - 14); g.lineTo(x, ddB); g.moveTo(L, y); g.lineTo(R, y); g.stroke(); g.setLineDash([]);
        g.fillStyle = '#fff'; g.fillRect(R + 2, y - 9, axisW - 4, 18); g.fillStyle = '#05030f'; g.font = '600 10.5px Consolas, monospace'; g.fillText(`${q.v.toFixed(2)}%`, R + 7, y);
        g.beginPath(); g.arc(x, y, 4, 0, 6.2832); g.fillStyle = '#fff'; g.fill();
        const bw = 168, bh = 62; let bx = x + 14; if (bx + bw > R) bx = x - bw - 14; const by = Math.max(T, Math.min(mainB - bh, y - bh / 2));
        g.fillStyle = 'rgba(17,12,46,.95)'; g.strokeStyle = '#3a2f6e'; g.lineWidth = 1; g.beginPath(); g.rect(bx, by, bw, bh); g.fill(); g.stroke();
        g.font = '11px Consolas, monospace'; g.fillStyle = q.s === 'is' ? CYAN : AMBER; g.fillText(q.s === 'is' ? 'IN-SAMPLE' : 'OUT-OF-SAMPLE', bx + 9, by + 13);
        g.fillStyle = c; g.fillText(`Return  ${q.v >= 0 ? '+' : ''}${q.v.toFixed(2)}%`, bx + 9, by + 29); g.fillStyle = RED; g.fillText(`Drawdown  ${q.dd.toFixed(2)}%`, bx + 9, by + 45);
      }
      g.textBaseline = 'alphabetic';
      if (prog < 1) raf = requestAnimationFrame(draw);
    }
    const redraw = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(draw); };
    const move = ev => {
      const r = canvas.getBoundingClientRect(), x = ev.clientX - r.left, L = 10, R = r.width - 60;
      if (x < L || x > R) { hover = -1; redraw(); return; }
      const p = (x - L) / (R - L); let best = 0, bd = 9; pts.forEach((q, i) => { const d = Math.abs(q.p - p); if (d < bd) { bd = d; best = i; } }); hover = best; redraw();
    };
    canvas.addEventListener('mousemove', move); canvas.addEventListener('mouseleave', () => { hover = -1; redraw(); });
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(redraw) : null; ro && ro.observe(canvas);
    redraw();
    return {redraw, destroy() { destroyed = true; cancelAnimationFrame(raf); ro && ro.disconnect(); }};
  }
  window.snChart = {mount};
})();
