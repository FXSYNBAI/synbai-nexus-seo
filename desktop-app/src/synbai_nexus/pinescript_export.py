"""Independent Pine Script v6 generator for SYNBAI research strategies."""

from __future__ import annotations

import math
import re


SUPPORTED_FAMILIES = {
    "EMA crossover", "EMA + ADX trend following", "RSI mean reversion",
    "Bollinger breakout", "Donchian breakout", "Supertrend (ATR trend)",
    "Keltner (ATR channel breakout)", "Chandelier (ATR trend reversal)",
    "ATR impulse breakout", "ATR pullback continuation", "ATR expansion range breakout",
}


def _number(value, label: str, *, low: float, high: float, integer: bool = False) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label} parameter") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{label} parameter is outside the supported range")
    if integer and not number.is_integer():
        raise ValueError(f"{label} parameter must be an integer")
    return str(int(number)) if integer else f"{number:.8g}"


def _title(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9 _.-]", "", str(value)).strip() or "SYNBAI Strategy"
    return clean[:64]


MODULAR_GP_ENTRY_BLOCKS = {
    "ema_cross", "price_vs_ema", "supertrend_state", "rsi_level", "macd_signal_cross",
    "stochastic_cross", "adx_trend_filter", "bollinger_band_signal", "donchian_channel_breakout",
    "atr_volatility_expansion", "bar_range_breakout",
}


def _modular_gp_entry_pine(index: int, block: str, params: dict) -> dict:
    """Translate one entry_conditions block to Pine v6, using native ta.* built-ins. Every read uses
    the `[shift]` history operator (shift >= 1), mirroring _modular_gp_block_signal() in engine.py."""
    n = index
    shift = int(params.get("shift", 1))
    decl: list[str] = []
    if block == "ema_cross":
        fast, slow = int(params["fast"]), int(params["slow"])
        decl = [f"entry{n}Fast = ta.ema(close, {fast})", f"entry{n}Slow = ta.ema(close, {slow})"]
        long_expr = f"(entry{n}Fast[{shift}] > entry{n}Slow[{shift}] and entry{n}Fast[{shift+1}] <= entry{n}Slow[{shift+1}])"
        short_expr = f"(entry{n}Fast[{shift}] < entry{n}Slow[{shift}] and entry{n}Fast[{shift+1}] >= entry{n}Slow[{shift+1}])"
    elif block == "price_vs_ema":
        period, slope = int(params["period"]), int(params["slope_bars"])
        decl = [f"entry{n}Ema = ta.ema(close, {period})"]
        long_expr = f"(close[{shift}] > entry{n}Ema[{shift}] and entry{n}Ema[{shift}] > entry{n}Ema[{shift+slope}])"
        short_expr = f"(close[{shift}] < entry{n}Ema[{shift}] and entry{n}Ema[{shift}] < entry{n}Ema[{shift+slope}])"
    elif block == "supertrend_state":
        mult = float(params["multiplier"])
        decl = [f"[entry{n}St, entry{n}Dir] = ta.supertrend({mult}, {int(params['atr_period'])})"]
        long_expr = f"(entry{n}Dir[{shift}] == -1)"
        short_expr = f"(entry{n}Dir[{shift}] == 1)"
    elif block == "rsi_level":
        period, level, mode = int(params["period"]), float(params["level"]), params.get("mode", "reversion")
        decl = [f"entry{n}Rsi = ta.rsi(close, {period})"]
        r0 = f"entry{n}Rsi[{shift}]"
        if mode == "momentum":
            long_expr, short_expr = f"({r0} > (100.0 - {level}))", f"({r0} < {level})"
        else:
            long_expr, short_expr = f"({r0} < {level})", f"({r0} > (100.0 - {level}))"
    elif block == "macd_signal_cross":
        fast, slow, signal = int(params["fast"]), int(params["slow"]), int(params["signal"])
        decl = [f"[entry{n}Macd, entry{n}Signal, entry{n}Hist] = ta.macd(close, {fast}, {slow}, {signal})"]
        m0, s0, h0 = f"entry{n}Macd[{shift}]", f"entry{n}Signal[{shift}]", f"entry{n}Hist[{shift}]"
        long_expr, short_expr = f"({m0} > {s0} and {h0} > 0)", f"({m0} < {s0} and {h0} < 0)"
    elif block == "stochastic_cross":
        k_period, d_period, oversold = int(params["k_period"]), int(params["d_period"]), float(params["oversold"])
        decl = [f"entry{n}K = ta.stoch(close, high, low, {k_period})", f"entry{n}D = ta.sma(entry{n}K, {d_period})"]
        k0, d0 = f"entry{n}K[{shift}]", f"entry{n}D[{shift}]"
        long_expr = f"({k0} > {d0} and {k0} < (100.0 - {oversold}))"
        short_expr = f"({k0} < {d0} and {k0} > {oversold})"
    elif block == "adx_trend_filter":
        period, min_adx = int(params["period"]), float(params["min_adx"])
        decl = [f"[entry{n}PlusDi, entry{n}MinusDi, entry{n}Adx] = ta.dmi({period}, {period})"]
        a0, p0, m0 = f"entry{n}Adx[{shift}]", f"entry{n}PlusDi[{shift}]", f"entry{n}MinusDi[{shift}]"
        long_expr, short_expr = f"({a0} >= {min_adx} and {p0} > {m0})", f"({a0} >= {min_adx} and {m0} > {p0})"
    elif block == "bollinger_band_signal":
        period, deviations, mode = int(params["period"]), float(params["deviations"]), params.get("mode", "breakout")
        decl = [f"entry{n}Basis = ta.sma(close, {period})", f"entry{n}Dev = ta.stdev(close, {period})",
               f"entry{n}Upper = entry{n}Basis + {deviations} * entry{n}Dev", f"entry{n}Lower = entry{n}Basis - {deviations} * entry{n}Dev"]
        c0, u0, l0 = f"close[{shift}]", f"entry{n}Upper[{shift}]", f"entry{n}Lower[{shift}]"
        if mode == "reversion":
            c1, u1, l1 = f"close[{shift+1}]", f"entry{n}Upper[{shift+1}]", f"entry{n}Lower[{shift+1}]"
            long_expr, short_expr = f"({c1} < {l1} and {c0} > {l0})", f"({c1} > {u1} and {c0} < {u0})"
        else:
            long_expr, short_expr = f"({c0} > {u0})", f"({c0} < {l0})"
    elif block == "donchian_channel_breakout":
        period = int(params["period"])
        decl = [f"entry{n}Upper = ta.highest(high, {period})", f"entry{n}Lower = ta.lowest(low, {period})"]
        long_expr = f"(close[{shift}] > entry{n}Upper[{shift+1}])"
        short_expr = f"(close[{shift}] < entry{n}Lower[{shift+1}])"
    elif block == "atr_volatility_expansion":
        atr_period, ma_period, ratio = int(params["atr_period"]), int(params["ma_period"]), float(params["ratio"])
        decl = [f"entry{n}Atr = ta.atr({atr_period})", f"entry{n}Ref = ta.sma(entry{n}Atr, {ma_period})"]
        cond = f"(entry{n}Atr[{shift}] > entry{n}Ref[{shift}] * {ratio})"
        long_expr = short_expr = cond
    elif block == "bar_range_breakout":
        atr_period, mult = int(params["atr_period"]), float(params["body_atr_mult"])
        decl = [f"entry{n}Atr = ta.atr({atr_period})"]
        o0, c0 = f"open[{shift}]", f"close[{shift}]"
        h1, l1 = f"high[{shift+1}]", f"low[{shift+1}]"
        a0 = f"entry{n}Atr[{shift}]"
        long_expr = f"(({c0} - {o0}) > {a0} * {mult} and {c0} > {h1})"
        short_expr = f"(({o0} - {c0}) > {a0} * {mult} and {c0} < {l1})"
    else:
        raise ValueError(f"Unknown modular_gp entry block: {block}")
    return {"decl": decl, "long": long_expr, "short": short_expr}


def _pine_time_filter(settings: dict | None) -> list[str]:
    tf=settings or {}
    selected=str(tf.get("session_filter") or "all").split(",")
    zones={"london":("Europe/London",7,16),"new_york":("America/New_York",8,17),"asia":("Asia/Tokyo",9,18)}
    checks=[]
    for key in selected:
        if key in zones:
            zone,begin,end=zones[key]
            checks.append(f'(dayofweek(time_close,"{zone}")>=dayofweek.monday and dayofweek(time_close,"{zone}")<=dayofweek.friday and hour(time_close,"{zone}")>={begin} and hour(time_close,"{zone}")<{end})')
    expr="true" if "all" in selected or not checks else "("+" or ".join(checks)+")"
    zone=str(tf.get("data_timezone") or "UTC")
    if zone not in {"UTC","Europe/London","America/New_York","Asia/Tokyo"}:
        raise ValueError("Unsupported export data timezone")
    if tf.get("skip_friday"):
        expr+=f' and dayofweek(time_close,"{zone}")!=dayofweek.friday'
    if tf.get("friday_flat_hour") is not None:
        hour=int(tf["friday_flat_hour"])
        expr+=f' and not (dayofweek(time_close,"{zone}")==dayofweek.friday and hour(time_close,"{zone}")>={hour})'
    if tf.get("skip_monday_open"):
        expr+=' and not ((dayofweek(time_close,"America/New_York")==dayofweek.sunday and hour(time_close,"America/New_York")>=17) or (dayofweek(time_close,"America/New_York")==dayofweek.monday and hour(time_close,"America/New_York")<2))'
    return ['// Entry clock assumes the next intraday bar starts at this bar close; verify gaps and broker sessions.', 'entryAllowed='+expr]


def _generate_modular_gp_pinescript(strategy: dict, *, name: str, strategy_id: str, time_filters: dict | None = None) -> str:
    conditions = strategy.get("entry_conditions") or []
    if not 1 <= len(conditions) <= 3:
        raise ValueError("A modular_gp strategy must carry 1 to 3 entry_conditions blocks")
    order_type = strategy.get("order_type") or {}
    exit_blocks = strategy.get("exit_blocks") or {}
    sl_tp = exit_blocks.get("sl_tp") or {}
    management = exit_blocks.get("management") or {}
    if sl_tp.get("block") != "exit_atr_sl_tp" or management.get("block") != "exit_trailing_and_time":
        raise ValueError("Unsupported modular_gp exit blocks")
    order_block = order_type.get("block")
    if order_block not in {"order_market_next_open", "order_stop_atr_breakout"}:
        raise ValueError("Unsupported modular_gp order block")
    if any(c.get("block") not in MODULAR_GP_ENTRY_BLOCKS for c in conditions):
        raise ValueError("Unsupported modular_gp entry block")

    # Pine decides at bar close and fills at the next open; compensate the
    # engine's open-clock shift without reading an unclosed bar.
    pine_conditions=[]
    for c in conditions:
        params=dict(c.get("params") or {})
        original_shift=int(params.get("shift",1))
        if original_shift<1:
            raise ValueError("Entry shifts must use closed bars")
        params["shift"]=original_shift-1
        pine_conditions.append(_modular_gp_entry_pine(len(pine_conditions)+1,c["block"],params))
    declarations=[line for block in pine_conditions for line in block["decl"]]
    long_cond=" and ".join(block["long"] for block in pine_conditions)
    short_cond=" and ".join(block["short"] for block in pine_conditions)
    slp, mp, op=sl_tp.get("params") or {}, management.get("params") or {}, order_type.get("params") or {}
    is_stop=order_block=="order_stop_atr_breakout"
    lines=["//@version=6",f"// SYNBAI checkpoint3 archive {_title(strategy_id)}",
      "// Zero means hold. Entries use completed bars; ATR brackets freeze at entry/order placement.",
      "// Pine broker-emulator fills, indicator seeding and fees may differ. Compile and compare trades before use.",
      "// OHLC cannot resolve all pending-entry/SL ordering or extrema before an intrabar fill.",
      f'strategy("{_title(name)}", overlay=true, pyramiding=0, initial_capital=10000, default_qty_type=strategy.percent_of_equity, default_qty_value=1, commission_type=strategy.commission.percent, commission_value=0, slippage=0, process_orders_on_close=false, calc_on_order_fills=true, calc_on_every_tick=false)',
      f'slMult=input.float({float(slp.get("sl_mult",2))}, "SL ATR multiplier", minval=0.01)',
      f'tpMult=input.float({float(slp.get("tp_mult",4))}, "TP ATR multiplier", minval=0.01)',
      f'trailMult=input.float({float(mp.get("trail_atr_mult",0))}, "Trailing ATR multiplier", minval=0)',
      f'beTriggerR=input.float({float(mp.get("be_trigger_r",0))}, "Breakeven R", minval=0)',
      f'maxBars=input.int({int(mp.get("max_bars",0))}, "Time exit in bars", minval=0)',
      f'exitAtr=ta.atr({int(slp.get("atr_period",14))})',
      f'orderAtr=ta.atr({int(op.get("atr_period",14))})',
      f'orderMult=input.float({float(op.get("atr_mult",.3))}, "Pending ATR offset", minval=0)',
      *declarations,
      f'longAll={long_cond}', f'shortAll={short_cond}',
      'signal=(longAll and not shortAll)?1:(shortAll and not longAll)?-1:0',
      *_pine_time_filter(time_filters),
      'decisionSignal=entryAllowed?signal:0',
      'varip float requestedAtr=na',
      'varip float requestedAnchor=na',
      'varip float entryAtr=na',
      'varip float entrySlDistance=na',
      'varip float stopLevel=na',
      'varip float targetLevel=na',
      'varip float favourable=na',
      'varip bool beDone=false',
      'varip int observedDirection=0',
      'varip int closedCount=0',
      'varip int blockedSignal=0',
      'varip int lastDecisionSignal=0',
      'varip int lastDecisionBar=-1',
      'direction=strategy.position_size>0?1:strategy.position_size<0?-1:0',
      'newPosition=direction!=0 and direction!=observedDirection',
      'closedThisCalculation=strategy.closedtrades>closedCount',
      'if closedThisCalculation',
      '    blockedSignal:=strategy.closedtrades.size(strategy.closedtrades-1)>0?1:-1',
      '    closedCount:=strategy.closedtrades',
      'if newPosition',
      '    entryAtr:=na(requestedAtr)?exitAtr[1]:requestedAtr',
      '    entrySlDistance:=slMult*entryAtr',
      ('    anchor=na(requestedAnchor)?strategy.position_avg_price:requestedAnchor' if is_stop else '    anchor=strategy.position_avg_price'),
      '    stopLevel:=anchor-direction*entrySlDistance',
      '    targetLevel:=anchor+direction*tpMult*entryAtr',
      '    favourable:=strategy.position_avg_price',
      '    beDone:=false',
      'if direction==0',
      '    stopLevel:=na',
      '    targetLevel:=na',
      '    entryAtr:=na',
      '    entrySlDistance:=na',
      '    favourable:=na',
      '    beDone:=false',
      '// Fill-triggered recalculations set brackets only; they cannot place new entries using historical future OHLC.',
      'filledThisCalculation=newPosition or closedThisCalculation',
      'if direction!=0 and not na(entryAtr)',
      '    if barstate.isconfirmed and not filledThisCalculation',
      '        favourable:=direction>0?math.max(favourable,high):math.min(favourable,low)',
      '        if beTriggerR>0 and not beDone and direction*(favourable-strategy.position_avg_price)>=beTriggerR*entrySlDistance',
      '            beStop=strategy.position_avg_price',
      '            stopLevel:=direction>0?math.max(stopLevel,beStop):math.min(stopLevel,beStop)',
      '            beDone:=true',
      '        if trailMult>0',
      '            candidate=favourable-direction*trailMult*exitAtr',
      '            stopLevel:=direction>0?math.max(stopLevel,candidate):math.min(stopLevel,candidate)',
      '        barsInTrade=bar_index-strategy.opentrades.entry_bar_index(0)+1',
      '        if maxBars>0 and barsInTrade>=maxBars',
      '            strategy.close_all(comment="Time exit")',
      '    strategy.exit("Bracket",stop=stopLevel,limit=targetLevel)',
      'if barstate.isconfirmed and not filledThisCalculation and bar_index!=lastDecisionBar',
      '    lastDecisionBar:=bar_index',
      '    if decisionSignal!=lastDecisionSignal',
      '        blockedSignal:=0',
      '    lastDecisionSignal:=decisionSignal',
      '    strategy.cancel("StopLong")',
      '    strategy.cancel("StopShort")',
      '    if decisionSignal!=0 and decisionSignal!=blockedSignal and decisionSignal!=direction and not na(exitAtr)',
      '        requestedAtr:=exitAtr']
    if is_stop:
        lines += ['        requestedAnchor:=decisionSignal>0?high+orderMult*orderAtr:low-orderMult*orderAtr',
          '        if direction!=0', '            strategy.close_all(comment="Opposite signal")',
          '        if decisionSignal>0', '            strategy.entry("StopLong",strategy.long,stop=requestedAnchor)',
          '        else', '            strategy.entry("StopShort",strategy.short,stop=requestedAnchor)']
    else:
        lines += ['        requestedAnchor:=na',
          '        if decisionSignal>0', '            strategy.entry("Long",strategy.long)',
          '        else', '            strategy.entry("Short",strategy.short)']
    lines += ['observedDirection:=direction',
      'plot(stopLevel,"Frozen/trailing SL",color=color.red)',
      'plot(targetLevel,"Frozen TP",color=color.green)']
    return "\n".join(lines)+"\n"


def generate_pinescript(strategy: dict, *, name: str, strategy_id: str, time_filters: dict | None = None) -> str:
    """Generate a Pine v6 strategy; fills and indicator seeds may differ from the Python engine."""
    if strategy.get("architecture") == "modular_gp":
        return _generate_modular_gp_pinescript(strategy, name=name, strategy_id=strategy_id, time_filters=time_filters)
    family = strategy.get("family")
    p = strategy.get("params") or {}
    if family not in SUPPORTED_FAMILIES:
        raise ValueError("This strategy family has no Pine Script generator")

    declarations: list[str] = []
    if family == "EMA crossover":
        fast = _number(p.get("fast"), "Fast EMA", low=2, high=500, integer=True)
        slow = _number(p.get("slow"), "Slow EMA", low=3, high=1000, integer=True)
        slope_lookback = _number(p.get("slope_lookback", 1), "Slope lookback", low=1, high=50, integer=True)
        if int(fast) >= int(slow):
            raise ValueError("Fast EMA period must be shorter than the slow EMA period")
        declarations += [f'fastLen = input.int({fast}, "Fast EMA", minval = 2, maxval = 500)',
                         f'slowLen = input.int({slow}, "Slow EMA", minval = 3, maxval = 1000)',
                         f'slopeLen = input.int({slope_lookback}, "Slope lookback", minval = 1, maxval = 50)',
                         "fast = ta.ema(close, fastLen)", "slow = ta.ema(close, slowLen)",
                         "int signal = na(fast) or na(slow) or na(fast[slopeLen]) ? 0 : (fast > slow and fast > fast[slopeLen]) ? 1 : (fast < slow and fast < fast[slopeLen]) ? -1 : 0"]
    elif family == "EMA + ADX trend following":
        fast = _number(p.get("fast"), "Fast EMA", low=2, high=500, integer=True)
        slow = _number(p.get("slow"), "Slow EMA", low=3, high=1000, integer=True)
        period = _number(p.get("adx_period"), "ADX period", low=2, high=200, integer=True)
        minimum = _number(p.get("min_adx"), "Minimum ADX", low=1, high=100)
        if int(fast) >= int(slow):
            raise ValueError("Fast EMA period must be shorter than the slow EMA period")
        declarations += [f'fastLen = input.int({fast}, "Fast EMA", minval = 2, maxval = 500)',
                         f'slowLen = input.int({slow}, "Slow EMA", minval = 3, maxval = 1000)',
                         f'adxLen = input.int({period}, "ADX period", minval = 2, maxval = 200)',
                         f'minAdx = input.float({minimum}, "Minimum ADX", minval = 1, maxval = 100)',
                         "fast = ta.ema(close, fastLen)", "slow = ta.ema(close, slowLen)",
                         "[plusDI, minusDI, adx] = ta.dmi(adxLen, adxLen)",
                         "int signal = na(adx) ? 0 : adx >= minAdx and fast > slow and close > fast and plusDI > minusDI ? 1 : adx >= minAdx and fast < slow and close < fast and minusDI > plusDI ? -1 : 0"]
    elif family == "RSI mean reversion":
        period = _number(p.get("period"), "RSI period", low=2, high=200, integer=True)
        lower = _number(p.get("lower"), "RSI lower", low=1, high=49)
        upper = _number(p.get("upper"), "RSI upper", low=51, high=99)
        declarations += [f'rsiLen = input.int({period}, "RSI period", minval = 2, maxval = 200)',
                         f'lower = input.float({lower}, "Oversold", minval = 1, maxval = 49)',
                         f'upper = input.float({upper}, "Overbought", minval = 51, maxval = 99)',
                         "rsi = ta.rsi(close, rsiLen)", "var int signalState = 0",
                         "if not na(rsi)", "    if rsi <= lower", "        signalState := 1", "    else if rsi >= upper", "        signalState := -1",
                         "    else if signalState > 0 and rsi >= 50", "        signalState := 0",
                         "    else if signalState < 0 and rsi <= 50", "        signalState := 0",
                         "int signal = signalState"]
    elif family == "Bollinger breakout":
        period = _number(p.get("period"), "Band period", low=2, high=500, integer=True)
        width = _number(p.get("deviations"), "Band deviations", low=0.5, high=5)
        rsi_period = _number(p.get("rsi_period", 14), "RSI confirm period", low=2, high=200, integer=True)
        declarations += [f'bandLen = input.int({period}, "Band period", minval = 2, maxval = 500)',
                         f'bandWidth = input.float({width}, "Standard deviations", minval = 0.5, maxval = 5, step = 0.1)',
                         f'rsiConfirmLen = input.int({rsi_period}, "RSI confirm period", minval = 2, maxval = 200)',
                         "basis = ta.sma(close, bandLen)", "deviation = ta.stdev(close, bandLen, true)",
                         "upperBand = basis + bandWidth * deviation", "lowerBand = basis - bandWidth * deviation",
                         "rsiConfirm = ta.rsi(close, rsiConfirmLen)",
                         "var int signalState = 0", "if not na(upperBand) and not na(lowerBand) and not na(rsiConfirm)",
                         "    if close > upperBand and rsiConfirm > 50", "        signalState := 1", "    else if close < lowerBand and rsiConfirm < 50", "        signalState := -1", "int signal = signalState"]
    elif family == "Donchian breakout":
        period = _number(p.get("period"), "Donchian period", low=2, high=500, integer=True)
        adx_period = _number(p.get("adx_period", 14), "ADX period", low=2, high=200, integer=True)
        adx_min = _number(p.get("adx_min", 15), "Minimum ADX", low=1, high=100)
        declarations += [f'channelLen = input.int({period}, "Donchian period", minval = 2, maxval = 500)',
                         f'adxLen = input.int({adx_period}, "ADX period", minval = 2, maxval = 200)',
                         f'adxMin = input.float({adx_min}, "Minimum ADX", minval = 1, maxval = 100)',
                         "upperBand = ta.highest(high, channelLen)[1]", "lowerBand = ta.lowest(low, channelLen)[1]",
                         "[plusDIDon, minusDIDon, adxDon] = ta.dmi(adxLen, adxLen)",
                         "var int signalState = 0", "if not na(upperBand) and not na(lowerBand) and not na(adxDon) and adxDon >= adxMin",
                         "    if close > upperBand", "        signalState := 1", "    else if close < lowerBand", "        signalState := -1", "int signal = signalState"]
    elif family == "Supertrend (ATR trend)":
        period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        mult = _number(p.get("multiplier"), "ATR multiplier", low=0.1, high=20)
        declarations += [f'atrLen = input.int({period}, "ATR period", minval = 2, maxval = 200)',
                         f'mult = input.float({mult}, "ATR multiplier", minval = 0.1, maxval = 20, step = 0.1)',
                         "atr = ta.atr(atrLen)", "midpoint = (high + low) / 2", "basicUpper = midpoint + mult * atr", "basicLower = midpoint - mult * atr",
                         "var float upperBand = na", "var float lowerBand = na", "var int trendState = 0",
                         "if not na(basicUpper) and not na(basicLower)",
                         "    float nextUpper = basicUpper", "    float nextLower = basicLower",
                         "    if not na(upperBand[1]) and basicUpper >= upperBand[1] and close[1] <= upperBand[1]", "        nextUpper := upperBand[1]",
                         "    if not na(lowerBand[1]) and basicLower <= lowerBand[1] and close[1] >= lowerBand[1]", "        nextLower := lowerBand[1]",
                         "    upperBand := nextUpper", "    lowerBand := nextLower",
                         "    int priorTrend = nz(trendState[1], 0)",
                         "    trendState := priorTrend >= 0 ? (close < nextLower ? -1 : 1) : (close > nextUpper ? 1 : -1)",
                         "int signal = na(atr) ? 0 : trendState"]
    elif family == "Keltner (ATR channel breakout)":
        period = _number(p.get("period"), "Basis period", low=2, high=500, integer=True)
        atr_period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        mult = _number(p.get("multiplier"), "ATR multiplier", low=0.1, high=20)
        slope_lookback = _number(p.get("slope_lookback", 1), "Slope lookback", low=1, high=50, integer=True)
        declarations += [f'basisLen = input.int({period}, "Basis EMA period", minval = 2, maxval = 500)',
                         f'atrLen = input.int({atr_period}, "ATR period", minval = 2, maxval = 200)',
                         f'mult = input.float({mult}, "ATR multiplier", minval = 0.1, maxval = 20, step = 0.1)',
                         f'slopeLen = input.int({slope_lookback}, "Slope lookback", minval = 1, maxval = 50)',
                         "basis = ta.ema(close, basisLen)", "atr = ta.atr(atrLen)", "upperBand = basis + mult * atr", "lowerBand = basis - mult * atr",
                         "var int signalState = 0", "if not na(atr) and not na(basis) and not na(basis[slopeLen])",
                         "    if close > upperBand and basis > basis[slopeLen]", "        signalState := 1", "    else if close < lowerBand and basis < basis[slopeLen]", "        signalState := -1", "int signal = na(atr) ? 0 : signalState"]
    elif family == "Chandelier (ATR trend reversal)":
        period = _number(p.get("period"), "Chandelier period", low=2, high=500, integer=True)
        atr_period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        mult = _number(p.get("multiplier"), "ATR multiplier", low=0.1, high=20)
        declarations += [f'channelLen = input.int({period}, "Chandelier period", minval = 2, maxval = 500)',
                         f'atrLen = input.int({atr_period}, "ATR period", minval = 2, maxval = 200)',
                         f'mult = input.float({mult}, "ATR multiplier", minval = 0.1, maxval = 20, step = 0.1)',
                         "atr = ta.atr(atrLen)", "longExit = ta.highest(high, channelLen)[1] - mult * atr", "shortExit = ta.lowest(low, channelLen)[1] + mult * atr",
                         "var int signalState = 0", "if not na(longExit) and not na(shortExit)",
                         "    int prior = nz(signalState[1], 0)",
                         "    signalState := prior > 0 ? (close < longExit ? -1 : 1) : prior < 0 ? (close > shortExit ? 1 : -1) : close > longExit ? 1 : close < shortExit ? -1 : 0",
                         "int signal = na(atr) ? 0 : signalState"]
    elif family == "ATR impulse breakout":
        period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        threshold = _number(p.get("threshold"), "ATR threshold", low=0.1, high=20)
        confirm_bars = _number(p.get("confirm_bars", 1), "Confirm bars", low=1, high=20, integer=True)
        declarations += [f'atrLen = input.int({period}, "ATR period", minval = 2, maxval = 200)',
                         f'threshold = input.float({threshold}, "ATR threshold", minval = 0.1, maxval = 20, step = 0.1)',
                         f'confirmBars = input.int({confirm_bars}, "Confirm bars", minval = 1, maxval = 20)',
                         "atr = ta.atr(atrLen)", "var int upRun = 0", "var int downRun = 0", "var int signalState = 0",
                         "if not na(atr) and not na(atr[1])",
                         "    bool upCond = close > close[1] + threshold * atr[1]",
                         "    bool downCond = close < close[1] - threshold * atr[1]",
                         "    upRun := upCond ? upRun + 1 : 0", "    downRun := downCond ? downRun + 1 : 0",
                         "    if upRun >= confirmBars", "        signalState := 1",
                         "    else if downRun >= confirmBars", "        signalState := -1",
                         "int signal = na(atr) ? 0 : signalState"]
    elif family == "ATR pullback continuation":
        fast = _number(p.get("fast"), "Fast EMA", low=2, high=500, integer=True)
        slow = _number(p.get("slow"), "Slow EMA", low=3, high=1000, integer=True)
        atr_period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        depth = _number(p.get("depth"), "Pullback depth", low=0.1, high=20)
        if int(fast) >= int(slow):
            raise ValueError("Fast EMA period must be shorter than the slow EMA period")
        declarations += [f'fastLen = input.int({fast}, "Fast EMA", minval = 2, maxval = 500)',
                         f'slowLen = input.int({slow}, "Slow EMA", minval = 3, maxval = 1000)',
                         f'atrLen = input.int({atr_period}, "ATR period", minval = 2, maxval = 200)',
                         f'depth = input.float({depth}, "Pullback depth in ATR", minval = 0.1, maxval = 20, step = 0.1)',
                         "fast = ta.ema(close, fastLen)", "slow = ta.ema(close, slowLen)", "atr = ta.atr(atrLen)",
                         "upEvent = fast > slow and close[1] <= fast[1] - depth * atr[1] and close > fast",
                         "downEvent = fast < slow and close[1] >= fast[1] + depth * atr[1] and close < fast",
                         "var int signalState = 0", "if upEvent", "    signalState := 1", "else if downEvent", "    signalState := -1",
                         "if signalState > 0 and fast < slow or signalState < 0 and fast > slow", "    signalState := 0", "int signal = na(atr) ? 0 : signalState"]
    else:  # ATR expansion range breakout
        period = _number(p.get("period"), "Range period", low=2, high=500, integer=True)
        atr_period = _number(p.get("atr_period"), "ATR period", low=2, high=200, integer=True)
        expansion = _number(p.get("expansion"), "ATR expansion", low=0.1, high=10)
        declarations += [f'rangeLen = input.int({period}, "Range period", minval = 2, maxval = 500)',
                         f'atrLen = input.int({atr_period}, "ATR period", minval = 2, maxval = 200)',
                         f'expansion = input.float({expansion}, "ATR expansion threshold", minval = 0.1, maxval = 10, step = 0.05)',
                         "atr = ta.atr(atrLen)", "referenceAtr = ta.sma(atr, atrLen)[1]", "upperBand = ta.highest(high, rangeLen)[1]", "lowerBand = ta.lowest(low, rangeLen)[1]",
                         "expanded = not na(referenceAtr) and atr > referenceAtr * expansion", "var int signalState = 0",
                         "if expanded and not na(upperBand) and not na(lowerBand)", "    if close > upperBand", "        signalState := 1", "    else if close < lowerBand", "        signalState := -1", "int signal = na(atr) or na(referenceAtr) ? 0 : signalState"]

    title = _title(name)
    safe_id = re.sub(r"[^a-fA-F0-9]", "", str(strategy_id))[:12] or "local"
    lines = [
        "//@version=6",
        f'// SYNBAI Nexus strategy export · archive {safe_id}',
        "// Generated source is editable. Review and compile it in TradingView Pine Editor before use or publication.",
        "// Historical Python research, TradingView fills, indicator seeding, fees and data may differ; parity is not claimed.",
        "// Set commission, slippage, symbol properties and sizing in TradingView Strategy Properties before comparing results.",
        f'strategy("{title}", overlay = true, pyramiding = 0, initial_capital = 10000, default_qty_type = strategy.percent_of_equity, default_qty_value = 1, commission_type = strategy.commission.percent, commission_value = 0, slippage = 0, process_orders_on_close = false, calc_on_every_tick = false)',
        "",
        *declarations,
        "",
        "if signal > 0 and strategy.position_size <= 0",
        '    strategy.entry("Long", strategy.long)',
        "else if signal < 0 and strategy.position_size >= 0",
        '    strategy.entry("Short", strategy.short)',
        "else if signal == 0 and strategy.position_size != 0",
        '    strategy.close_all(comment = "Signal flat")',
        "",
        'plot(signal > 0 ? 1 : signal < 0 ? -1 : 0, "SYNBAI signal", color = signal > 0 ? color.lime : signal < 0 ? color.red : color.gray, display = display.data_window)',
    ]
    return "\n".join(lines) + "\n"
