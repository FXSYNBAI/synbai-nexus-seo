from __future__ import annotations

import re
import zlib


def _strategy_magic(strategy_id: str, *, modular: bool) -> int:
    """Stable per-strategy magic number; avoids cross-managing positions from other generated EAs."""
    raw = zlib.crc32(str(strategy_id).encode("utf-8")) & 0xFFFFFFFF
    namespace = 1_700_000_000 if modular else 1_300_000_000
    return namespace + (raw % 300_000_000)


SESSION_ZONE = {"london": 1, "new_york": 2, "asia": 3}
SESSION_HOURS = {"london": (7, 16), "new_york": (8, 17), "asia": (9, 18)}
DATA_ZONE = {"UTC": 0, "Europe/London": 1, "America/New_York": 2, "Asia/Tokyo": 3}


def _time_filter_inputs(time_filters: dict | None) -> str:
    tf = time_filters or {}
    raw = str(tf.get("session_filter") or "all")
    sessions = set() if "all" in raw.split(",") else {x.strip() for x in raw.split(",") if x.strip() in SESSION_ZONE}
    flat = tf.get("friday_flat_hour")
    lines = [
        "// ---- Time filters exported from the SYNBAI Nexus research run (same rules as the backtest) ----",
        f"input bool UseLondonSession={'true' if 'london' in sessions else 'false'};   // 07:00-16:00 London local (DST aware)",
        f"input bool UseNewYorkSession={'true' if 'new_york' in sessions else 'false'}; // 08:00-17:00 New York local (DST aware)",
        f"input bool UseAsiaSession={'true' if 'asia' in sessions else 'false'};    // 09:00-18:00 Tokyo local",
        f"input bool SkipFriday={'true' if tf.get('skip_friday') else 'false'};",
        f"input bool SkipMondayOpen={'true' if tf.get('skip_monday_open') else 'false'}; // Sun 17:00 - Mon 02:00 New York",
        f"input int FridayNoEntryHour={int(flat) if flat is not None else -1};  // -1 = off; hour in DataClockZone",
        f"input int DataClockZone={DATA_ZONE.get(str(tf.get('data_timezone') or 'UTC'), 0)};  // 0 UTC,1 London,2 New York,3 Tokyo (clock of the research CSV)",
        "input int TesterServerGMTOffsetHours=2; // Strategy Tester only: broker server time minus GMT",
    ]
    return "\n".join(lines)


TIME_FILTER_CODE = r'''
int NthSunday(int year,int month,int n)
  {
   MqlDateTime d; d.year=year; d.mon=month; d.day=1; d.hour=0; d.min=0; d.sec=0;
   datetime first=StructToTime(d); MqlDateTime f; TimeToStruct(first,f);
   int firstSunday=1+((7-f.day_of_week)%7);
   return firstSunday+7*(n-1);
  }
int LastSunday(int year,int month)
  {
   int days[]={31,28,31,30,31,30,31,31,30,31,30,31};
   int last=days[month-1]; if(month==2 && ((year%4==0&&year%100!=0)||year%400==0)) last=29;
   MqlDateTime d; d.year=year; d.mon=month; d.day=last; d.hour=0; d.min=0; d.sec=0;
   MqlDateTime l; TimeToStruct(StructToTime(d),l);
   return last-l.day_of_week;
  }
datetime At(int y,int m,int day,int h){MqlDateTime d;d.year=y;d.mon=m;d.day=day;d.hour=h;d.min=0;d.sec=0;return StructToTime(d);}
// zone: 0 UTC, 1 London, 2 New York, 3 Tokyo. Returns local wall-clock time for a GMT instant.
datetime ToZone(datetime gmt,int zone)
  {
   MqlDateTime g; TimeToStruct(gmt,g);
   if(zone==1){ datetime s=At(g.year,3,LastSunday(g.year,3),1), e=At(g.year,10,LastSunday(g.year,10),1); return gmt+((gmt>=s&&gmt<e)?3600:0); }
   if(zone==2){ datetime s=At(g.year,3,NthSunday(g.year,3,2),7), e=At(g.year,11,NthSunday(g.year,11,1),6); return gmt-((gmt>=s&&gmt<e)?4:5)*3600; }
   if(zone==3) return gmt+9*3600;
   return gmt;
  }
datetime NowGMT()
  {
   if(MQLInfoInteger(MQL_TESTER)) return TimeCurrent()-TesterServerGMTOffsetHours*3600;
   return TimeGMT();
  }
bool InWindow(datetime gmt,int zone,int fromHour,int toHour)
  {
   MqlDateTime l; TimeToStruct(ToZone(gmt,zone),l);
   return l.day_of_week>=1 && l.day_of_week<=5 && l.hour>=fromHour && l.hour<toHour;
  }
bool EntryAllowed()
  {
   datetime gmt=NowGMT();
   if(UseLondonSession||UseNewYorkSession||UseAsiaSession)
     {
      bool ok=(UseLondonSession&&InWindow(gmt,1,7,16))||(UseNewYorkSession&&InWindow(gmt,2,8,17))||(UseAsiaSession&&InWindow(gmt,3,9,18));
      if(!ok) return false;
     }
   MqlDateTime d; TimeToStruct(ToZone(gmt,DataClockZone),d);
   if(SkipFriday && d.day_of_week==5) return false;
   if(FridayNoEntryHour>=0 && d.day_of_week==5 && d.hour>=FridayNoEntryHour) return false;
   if(SkipMondayOpen)
     {
      MqlDateTime ny; TimeToStruct(ToZone(gmt,2),ny);
      if((ny.day_of_week==0&&ny.hour>=17)||(ny.day_of_week==1&&ny.hour<2)) return false;
     }
   return true;
  }
'''


WILDER_ATR_CODE = r'''
// Wilder (RMA) ATR, matching the research engine. Index = bar shift (1 = last closed bar).
double gAtr[];
datetime gAtrStamp=0;
bool RefreshAtr()
  {
   datetime stamp=iTime(_Symbol,_Period,1);
   if(stamp==0) return false;
   if(stamp==gAtrStamp && ArraySize(gAtr)>0) return true;
   int total=(int)MathMin(Bars(_Symbol,_Period)-2,10000+AtrPeriod*12);
   if(total<AtrPeriod+2) return false;
   ArrayResize(gAtr,total+2);
   ArrayInitialize(gAtr,EMPTY_VALUE);
   double rma=0; int n=0;
   for(int s=total;s>=1;s--)
     {
      double h=iHigh(_Symbol,_Period,s),l=iLow(_Symbol,_Period,s),pc=iClose(_Symbol,_Period,s+1);
      double tr=MathMax(h-l,MathMax(MathAbs(h-pc),MathAbs(l-pc)));
      n++;
      rma=(n==1)?tr:rma+(tr-rma)/AtrPeriod;
      if(n>=AtrPeriod) gAtr[s]=rma;
     }
   gAtrStamp=stamp;
   return true;
  }
double AtrValue(const int shift)
  {
   if(shift<1 || shift>=ArraySize(gAtr)) return EMPTY_VALUE;
   return gAtr[shift];
  }
'''


def _wilder_atr_block(label: str, period: int) -> str:
    """A self-contained Wilder (RMA) ATR cache, matching the research engine's _atr(), namespaced by
    `label` so a genome using several differently-parameterized ATRs never shares state between them."""
    return f'''
input int {label}AtrPeriod={int(period)};
double g{label}Atr[];
datetime g{label}AtrStamp=0;
bool Refresh{label}Atr()
  {{
   datetime stamp=iTime(_Symbol,_Period,1);
   if(stamp==0) return false;
   if(stamp==g{label}AtrStamp && ArraySize(g{label}Atr)>0) return true;
   int total=(int)MathMin(Bars(_Symbol,_Period)-2,10000+{label}AtrPeriod*12);
   if(total<{label}AtrPeriod+2) return false;
   ArrayResize(g{label}Atr,total+2);
   ArrayInitialize(g{label}Atr,EMPTY_VALUE);
   double rma=0; int n=0;
   for(int s=total;s>=1;s--)
     {{
      double h=iHigh(_Symbol,_Period,s),l=iLow(_Symbol,_Period,s),pc=iClose(_Symbol,_Period,s+1);
      double tr=MathMax(h-l,MathMax(MathAbs(h-pc),MathAbs(l-pc)));
      n++;
      rma=(n==1)?tr:rma+(tr-rma)/{label}AtrPeriod;
      if(n>={label}AtrPeriod) g{label}Atr[s]=rma;
     }}
   g{label}AtrStamp=stamp;
   return true;
  }}
double {label}AtrValue(const int shift)
  {{
   if(!Refresh{label}Atr()) {{ gReadFailed=true; return EMPTY_VALUE; }}
   if(shift<1 || shift>=ArraySize(g{label}Atr)) {{ gReadFailed=true; return EMPTY_VALUE; }}
   return g{label}Atr[shift];
  }}
'''


def _modular_gp_entry_block(index: int, block: str, params: dict) -> dict:
    """Translate one entry_conditions block to MQL5: its own inputs, indicator handle(s)/ATR cache,
    init/release code and a (LongN, ShortN) pair of boolean expressions, all namespaced by `index`
    so up to 3 independent blocks never collide. Mirrors _modular_gp_block_signal() in engine.py bar
    for bar: every read is ReadValue(handle, buffer, shift) or AtrValue(shift), shift>=1."""
    n = index
    shift = int(params.get("shift", 1))
    inputs: list[str] = []
    handles: list[str] = []
    handle_init: list[str] = []
    release: list[str] = []
    atr_blocks: list[str] = []
    if block == "ema_cross":
        inputs = [f"input int Entry{n}Fast={int(params['fast'])};", f"input int Entry{n}Slow={int(params['slow'])};"]
        handles = [f"int hEntry{n}Fast=INVALID_HANDLE;", f"int hEntry{n}Slow=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Fast=iMA(_Symbol,_Period,Entry{n}Fast,0,MODE_EMA,PRICE_CLOSE);",
                       f"hEntry{n}Slow=iMA(_Symbol,_Period,Entry{n}Slow,0,MODE_EMA,PRICE_CLOSE);"]
        release = [f"if(hEntry{n}Fast!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Fast);",
                   f"if(hEntry{n}Slow!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Slow);"]
        long_expr = (f"(ReadValue(hEntry{n}Fast,0,{shift})>ReadValue(hEntry{n}Slow,0,{shift})"
                    f"&&ReadValue(hEntry{n}Fast,0,{shift+1})<=ReadValue(hEntry{n}Slow,0,{shift+1}))")
        short_expr = (f"(ReadValue(hEntry{n}Fast,0,{shift})<ReadValue(hEntry{n}Slow,0,{shift})"
                     f"&&ReadValue(hEntry{n}Fast,0,{shift+1})>=ReadValue(hEntry{n}Slow,0,{shift+1}))")
    elif block == "price_vs_ema":
        slope = int(params["slope_bars"])
        inputs = [f"input int Entry{n}Period={int(params['period'])};", f"input int Entry{n}SlopeBars={slope};"]
        handles = [f"int hEntry{n}Ema=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Ema=iMA(_Symbol,_Period,Entry{n}Period,0,MODE_EMA,PRICE_CLOSE);"]
        release = [f"if(hEntry{n}Ema!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Ema);"]
        long_expr = (f"(iClose(_Symbol,_Period,{shift})>ReadValue(hEntry{n}Ema,0,{shift})"
                    f"&&ReadValue(hEntry{n}Ema,0,{shift})>ReadValue(hEntry{n}Ema,0,{shift+slope}))")
        short_expr = (f"(iClose(_Symbol,_Period,{shift})<ReadValue(hEntry{n}Ema,0,{shift})"
                     f"&&ReadValue(hEntry{n}Ema,0,{shift})<ReadValue(hEntry{n}Ema,0,{shift+slope}))")
    elif block == "supertrend_state":
        inputs = [f"input double Entry{n}AtrMultiplier={float(params['multiplier']):.2f};"]
        atr_blocks = [_wilder_atr_block(f"Entry{n}St", params["atr_period"])]
        handles = [f"int gEntry{n}Dir[];", f"datetime gEntry{n}Stamp=0;"]
        handle_init = []
        release = []
        # Supertrend direction is a stateful regime (not a pure indicator read), so it is computed
        # on demand into a small cache array, exactly like the legacy per-family Supertrend exporter.
        extra = f'''
void RefreshEntry{n}Supertrend()
  {{
   datetime stamp=iTime(_Symbol,_Period,1);
   if(stamp==gEntry{n}Stamp && ArraySize(gEntry{n}Dir)>0) return;
   int total=(int)MathMin(Bars(_Symbol,_Period)-2,10000);
   ArrayResize(gEntry{n}Dir,total+2); ArrayInitialize(gEntry{n}Dir,0);
   double upper=0,lower=0; int direction=0; bool ready=false;
   for(int s=total;s>=1;s--)
     {{
      double atr=Entry{n}StAtrValue(s); if(atr==EMPTY_VALUE) continue;
      double mid=(iHigh(_Symbol,_Period,s)+iLow(_Symbol,_Period,s))*0.5;
      double bu=mid+Entry{n}AtrMultiplier*atr, bl=mid-Entry{n}AtrMultiplier*atr;
      double prevClose=iClose(_Symbol,_Period,s+1);
      if(ready) {{ if(bu>=upper && prevClose<=upper) bu=upper; if(bl<=lower && prevClose>=lower) bl=lower; }}
      double c=iClose(_Symbol,_Period,s);
      if(ready) direction=(direction>=0 ? (c<lower?-1:1) : (c>upper?1:-1));
      else {{ direction=(c<bl ? -1 : 1); ready=true; }}
      upper=bu; lower=bl; gEntry{n}Dir[s]=direction;
     }}
   gEntry{n}Stamp=stamp;
  }}
int Entry{n}Direction(const int shift) {{ RefreshEntry{n}Supertrend(); if(shift<1||shift>=ArraySize(gEntry{n}Dir)) return 0; return gEntry{n}Dir[shift]; }}
'''
        atr_blocks.append(extra)
        long_expr = f"(Entry{n}Direction({shift})==1)"
        short_expr = f"(Entry{n}Direction({shift})==-1)"
    elif block == "rsi_level":
        mode = params.get("mode", "reversion")
        inputs = [f"input int Entry{n}Period={int(params['period'])};", f"input double Entry{n}Level={float(params['level']):.1f};"]
        handles = [f"int hEntry{n}Rsi=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Rsi=iRSI(_Symbol,_Period,Entry{n}Period,PRICE_CLOSE);"]
        release = [f"if(hEntry{n}Rsi!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Rsi);"]
        r0 = f"ReadValue(hEntry{n}Rsi,0,{shift})"
        if mode == "momentum":
            long_expr, short_expr = f"({r0}>(100.0-Entry{n}Level))", f"({r0}<Entry{n}Level)"
        else:
            long_expr, short_expr = f"({r0}<Entry{n}Level)", f"({r0}>(100.0-Entry{n}Level))"
    elif block == "macd_signal_cross":
        inputs = [f"input int Entry{n}Fast={int(params['fast'])};", f"input int Entry{n}Slow={int(params['slow'])};",
                 f"input int Entry{n}Signal={int(params['signal'])};"]
        handles = [f"int hEntry{n}Macd=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Macd=iMACD(_Symbol,_Period,Entry{n}Fast,Entry{n}Slow,Entry{n}Signal,PRICE_CLOSE);"]
        release = [f"if(hEntry{n}Macd!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Macd);"]
        main0, sig0 = f"ReadValue(hEntry{n}Macd,0,{shift})", f"ReadValue(hEntry{n}Macd,1,{shift})"
        long_expr = f"({main0}>{sig0}&&({main0}-{sig0})>0)"
        short_expr = f"({main0}<{sig0}&&({main0}-{sig0})<0)"
    elif block == "stochastic_cross":
        inputs = [f"input int Entry{n}KPeriod={int(params['k_period'])};", f"input int Entry{n}DPeriod={int(params['d_period'])};",
                 f"input double Entry{n}Oversold={float(params['oversold']):.1f};"]
        handles = [f"int hEntry{n}Stoch=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Stoch=iStochastic(_Symbol,_Period,Entry{n}KPeriod,Entry{n}DPeriod,1,MODE_SMA,STO_LOWHIGH);"]
        release = [f"if(hEntry{n}Stoch!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Stoch);"]
        k0, d0 = f"ReadValue(hEntry{n}Stoch,0,{shift})", f"ReadValue(hEntry{n}Stoch,1,{shift})"
        long_expr = f"({k0}>{d0}&&{k0}<(100.0-Entry{n}Oversold))"
        short_expr = f"({k0}<{d0}&&{k0}>Entry{n}Oversold)"
    elif block == "adx_trend_filter":
        inputs = [f"input int Entry{n}Period={int(params['period'])};", f"input double Entry{n}MinAdx={float(params['min_adx']):.1f};"]
        handles = [f"int hEntry{n}Adx=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Adx=iADXWilder(_Symbol,_Period,Entry{n}Period);"]
        release = [f"if(hEntry{n}Adx!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Adx);"]
        adx0 = f"ReadValue(hEntry{n}Adx,0,{shift})"; plus0 = f"ReadValue(hEntry{n}Adx,1,{shift})"; minus0 = f"ReadValue(hEntry{n}Adx,2,{shift})"
        long_expr = f"({adx0}>=Entry{n}MinAdx&&{plus0}>{minus0})"
        short_expr = f"({adx0}>=Entry{n}MinAdx&&{minus0}>{plus0})"
    elif block == "bollinger_band_signal":
        mode = params.get("mode", "breakout")
        inputs = [f"input int Entry{n}Period={int(params['period'])};", f"input double Entry{n}Deviations={float(params['deviations']):.2f};"]
        handles = [f"int hEntry{n}Bands=INVALID_HANDLE;"]
        handle_init = [f"hEntry{n}Bands=iBands(_Symbol,_Period,Entry{n}Period,0,Entry{n}Deviations,PRICE_CLOSE);"]
        release = [f"if(hEntry{n}Bands!=INVALID_HANDLE) IndicatorRelease(hEntry{n}Bands);"]
        c0 = f"iClose(_Symbol,_Period,{shift})"; u0 = f"ReadValue(hEntry{n}Bands,1,{shift})"; l0 = f"ReadValue(hEntry{n}Bands,2,{shift})"
        if mode == "reversion":
            c1 = f"iClose(_Symbol,_Period,{shift+1})"; u1 = f"ReadValue(hEntry{n}Bands,1,{shift+1})"; l1 = f"ReadValue(hEntry{n}Bands,2,{shift+1})"
            long_expr = f"({c1}<{l1}&&{c0}>{l0})"
            short_expr = f"({c1}>{u1}&&{c0}<{u0})"
        else:
            long_expr, short_expr = f"({c0}>{u0})", f"({c0}<{l0})"
    elif block == "donchian_channel_breakout":
        inputs = [f"input int Entry{n}Period={int(params['period'])};"]
        long_expr = (f"(iClose(_Symbol,_Period,{shift})>"
                    f"iHigh(_Symbol,_Period,iHighest(_Symbol,_Period,MODE_HIGH,Entry{n}Period,{shift+1})))")
        short_expr = (f"(iClose(_Symbol,_Period,{shift})<"
                     f"iLow(_Symbol,_Period,iLowest(_Symbol,_Period,MODE_LOW,Entry{n}Period,{shift+1})))")
    elif block == "atr_volatility_expansion":
        inputs = [f"input int Entry{n}MaPeriod={int(params['ma_period'])};", f"input double Entry{n}Ratio={float(params['ratio']):.2f};"]
        atr_blocks = [_wilder_atr_block(f"Entry{n}Vol", params["atr_period"])]
        extra = f'''
double Entry{n}VolRefAtr(const int shift)
  {{
   double sum=0; int count=0;
   for(int j=0;j<Entry{n}MaPeriod;j++) {{ double v=Entry{n}VolAtrValue(shift+j); if(v==EMPTY_VALUE) return EMPTY_VALUE; sum+=v; count++; }}
   return count>0 ? sum/count : EMPTY_VALUE;
  }}
'''
        atr_blocks.append(extra)
        cond = f"(Entry{n}VolAtrValue({shift})!=EMPTY_VALUE&&Entry{n}VolRefAtr({shift})!=EMPTY_VALUE&&Entry{n}VolAtrValue({shift})>Entry{n}VolRefAtr({shift})*Entry{n}Ratio)"
        long_expr = short_expr = cond
    elif block == "bar_range_breakout":
        inputs = [f"input double Entry{n}BodyAtrMult={float(params['body_atr_mult']):.2f};"]
        atr_blocks = [_wilder_atr_block(f"Entry{n}Bar", params["atr_period"])]
        o0 = f"iOpen(_Symbol,_Period,{shift})"; c0 = f"iClose(_Symbol,_Period,{shift})"
        h1 = f"iHigh(_Symbol,_Period,{shift+1})"; l1 = f"iLow(_Symbol,_Period,{shift+1})"
        a0 = f"Entry{n}BarAtrValue({shift})"
        long_expr = f"({a0}!=EMPTY_VALUE&&({c0}-{o0})>{a0}*Entry{n}BodyAtrMult&&{c0}>{h1})"
        short_expr = f"({a0}!=EMPTY_VALUE&&({o0}-{c0})>{a0}*Entry{n}BodyAtrMult&&{c0}<{l1})"
    else:
        raise ValueError(f"Unknown modular_gp entry block: {block}")
    return {"inputs": inputs, "handles": handles, "handle_init": handle_init, "release": release,
            "atr_blocks": atr_blocks, "long": long_expr, "short": short_expr}


def _generate_modular_gp_ea(strategy: dict, *, name: str, strategy_id: str, risk_percent: float,
                            stop_loss_points: int, reward_risk: float, max_spread_points: int,
                            trailing_stop_enabled: bool, time_filters: dict | None) -> str:
    conditions = strategy.get("entry_conditions") or []
    if not 1 <= len(conditions) <= 3:
        raise ValueError("A modular_gp strategy must carry 1 to 3 entry_conditions blocks")
    order_type = strategy.get("order_type") or {}
    exit_blocks = strategy.get("exit_blocks") or {}
    sl_tp = exit_blocks.get("sl_tp") or {}
    management = exit_blocks.get("management") or {}
    if sl_tp.get("block") != "exit_atr_sl_tp" or management.get("block") != "exit_trailing_and_time":
        raise ValueError("Unsupported modular_gp exit blocks")
    if order_type.get("block") not in {"order_market_next_open", "order_stop_atr_breakout"}:
        raise ValueError("Unsupported modular_gp order block")

    blocks = [_modular_gp_entry_block(i + 1, c["block"], c.get("params") or {}) for i, c in enumerate(conditions)]
    all_inputs = [line for b in blocks for line in b["inputs"]]
    all_handles = [line for b in blocks for line in b["handles"]]
    all_handle_init = [line for b in blocks for line in b["handle_init"]]
    all_release = [line for b in blocks for line in b["release"]]
    all_atr_blocks = [block for b in blocks for block in b["atr_blocks"]]
    long_cond = "&&".join(b["long"] for b in blocks)
    short_cond = "&&".join(b["short"] for b in blocks)

    sl_p = sl_tp.get("params") or {}
    mgmt_p = management.get("params") or {}
    order_p = order_type.get("params") or {}
    all_atr_blocks.append(_wilder_atr_block("ExitSlTp", sl_p.get("atr_period", 14)))
    is_stop_order = order_type.get("block") == "order_stop_atr_breakout"
    if is_stop_order:
        all_atr_blocks.append(_wilder_atr_block("OrderStop", order_p.get("atr_period", 14)))

    safe_name = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip()[:80] or "SYNBAI modular strategy"
    trail_mult = float(mgmt_p.get("trail_atr_mult", 0.0)) if trailing_stop_enabled else 0.0
    be_trigger = float(mgmt_p.get("be_trigger_r", 0.0))
    max_bars = int(mgmt_p.get("max_bars", 0))
    sl_mult = float(sl_p.get("sl_mult", 2.0))
    tp_mult = float(sl_p.get("tp_mult", 4.0))
    stop_order_mult = float(order_p.get("atr_mult", 0.3))

    template = r'''// SYNBAI Nexus independent MQL5 Expert Advisor -- modular_gp architecture
// Strategy: __NAME__
// Strategy ID: __ID__
// Generated by SYNBAI Nexus local exporter; rebuild is deterministic for this strategy/configuration.
// Validation note: source has not been compiled by MetaEditor or proven profitable.
#property strict
#property version "1.0"
#property description "SYNBAI Nexus research strategy (Modular GP); live trading is disabled by default."
#include <Trade/Trade.mqh>
CTrade trade;

input bool EnableLiveTrading=false;
input double RiskPercent=__RISK__;
input int StopLossPoints=__SL__;   // informational only; the genome's own ATR-based SL/TP is used for every trade
input double RewardRisk=__RR__;
input int MaxSpreadPoints=__MAXSPREAD__;
input ulong MagicNumber=__MAGIC__;
input int DeviationPoints=20;
__SIZINGINPUTS__
__TIMEINPUTS__
__ENTRYINPUTS__
input double ExitSlTpSlMultiplier=__SLMULT__;
input double ExitSlTpTpMultiplier=__TPMULT__;
input double ManagementTrailAtrMultiplier=__TRAILMULT__;
input double ManagementBreakevenTriggerR=__BETRIGGER__;
input int ManagementMaxBars=__MAXBARS__;
__ORDERINPUTS__
__HANDLES__
datetime lastBar=0;
int gBarsInTrade=0;
bool gBreakevenDone=false;
double gEntryPrice=0, gEntrySl=0, gEntryTp=0, gInitialSlDistance=0, gFavourable=0;
bool gReadFailed=false;
int gLastSignal=0, gBlockedSignal=0, gObservedDirection=0;
ulong gPositionTicket=0;
string StateKey() { return "SN3."+IntegerToString((long)MagicNumber)+"."+StringSubstr(_Symbol,0,20); }
void SaveSignalState()
  {
   GlobalVariableSet(StateKey()+".signal",gLastSignal);
   GlobalVariableSet(StateKey()+".blocked",gBlockedSignal);
   GlobalVariableSet(StateKey()+".observed",gObservedDirection);
  }
string RiskKey(ulong ticket) { return "SN3.risk."+IntegerToString((long)MagicNumber)+"."+IntegerToString((long)ticket); }
bool TradeAccepted(const bool sent,const bool pending=false)
  {
   uint code=trade.ResultRetcode();
   bool ok=sent && (code==TRADE_RETCODE_DONE || code==TRADE_RETCODE_DONE_PARTIAL || (pending && code==TRADE_RETCODE_PLACED));
   if(!ok) Print("SYNBAI trade rejected: ",code," ",trade.ResultRetcodeDescription());
   return ok;
  }
double AlignPrice(const double price)
  {
   double step=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   if(step<=0) return 0;
   return NormalizeDouble(MathRound(price/step)*step,(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS));
  }
bool BracketsAllowed(const int direction,const double entry,const double sl,const double tp)
  {
   double distance=SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL)*_Point;
   return entry>0 && sl>0 && tp>0 && direction*(entry-sl)>=MathMax(distance,_Point*0.1) && direction*(tp-entry)>=MathMax(distance,_Point*0.1);
  }
bool CanOpenPosition(const int direction,const double lots,const double price)
  {
   if(AccountInfoInteger(ACCOUNT_MARGIN_MODE)!=ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
     {
      for(int i=PositionsTotal()-1;i>=0;i--)
        {
         ulong ticket=PositionGetTicket(i);
         if(ticket>0 && PositionGetString(POSITION_SYMBOL)==_Symbol) return false;
        }
     }
   double margin=0;
   if(!OrderCalcMargin(direction>0?ORDER_TYPE_BUY:ORDER_TYPE_SELL,_Symbol,lots,price,margin)) return false;
   return margin<=AccountInfoDouble(ACCOUNT_MARGIN_FREE);
  }

double ReadValue(const int handle,const int buffer,const int shift)
  {
   double values[];
   if(handle==INVALID_HANDLE || CopyBuffer(handle,buffer,shift,1,values)!=1) { gReadFailed=true; return EMPTY_VALUE; }
   return values[0];
  }

__TIMECODE__
__ATRCODE__
int LongConditions() { return (__LONGCOND__) ? 1 : 0; }
int ShortConditions() { return (__SHORTCOND__) ? 1 : 0; }

int RawSignal()
  {
   gReadFailed=false;
   bool goLong=LongConditions(), goShort=ShortConditions();
   if(gReadFailed) return 0;
   if(goLong && !goShort) return 1;
   if(goShort && !goLong) return -1;
   return 0;
  }

int Signal()
  {
   if(!EntryAllowed()) return 0;
   return RawSignal();
  }

bool NewBar()
  {
   datetime current=iTime(_Symbol,_Period,0);
   if(current==0 || current==lastBar) return false;
   lastBar=current;
   return true;
  }

double LotsForRisk(const double slDistancePrice)
  {
   double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   double riskMoney=equity*RiskPercent/100.0;
   double tickSize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   double tickValue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(equity<=0 || tickSize<=0 || tickValue<=0 || slDistancePrice<=0) return 0;
   double lossPerLot=(slDistancePrice/tickSize)*tickValue;
   if(lossPerLot<=0) return 0;
   double lots=riskMoney/lossPerLot;
   if(UseFixedResearchLots) lots=MathMin(lots,ResearchFixedLots);
   double minLot=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN);
   double maxLot=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);
   double step=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   if(step<=0) return 0;
   if(lots<minLot)
     {
      if(minLot*lossPerLot>2.0*riskMoney) return 0;
      lots=minLot;
     }
   lots=MathFloor(MathMin(maxLot,lots)/step)*step;
   return NormalizeDouble(lots,8);
  }

int CurrentDirection()
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0) continue;
      if(PositionGetString(POSITION_SYMBOL)!=_Symbol || (ulong)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;
      return PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY ? 1 : -1;
     }
   return 0;
  }

bool CloseStrategyPositions()
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0) continue;
      if(PositionGetString(POSITION_SYMBOL)==_Symbol && (ulong)PositionGetInteger(POSITION_MAGIC)==MagicNumber)
        {
         if(!TradeAccepted(trade.PositionClose(ticket)))
           { Print("Could not close strategy position ",ticket,". Retcode ",trade.ResultRetcode()); return false; }
        }
     }
   return CurrentDirection()==0;
  }

bool CancelPendingStrategyOrders()
  {
   for(int i=OrdersTotal()-1;i>=0;i--)
     {
      ulong ticket=OrderGetTicket(i);
      if(ticket==0) continue;
      if(OrderGetString(ORDER_SYMBOL)==_Symbol && (ulong)OrderGetInteger(ORDER_MAGIC)==MagicNumber)
        { if(!TradeAccepted(trade.OrderDelete(ticket))) return false; }
     }
   return true;
  }

bool SyncPosition()
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0 || PositionGetString(POSITION_SYMBOL)!=_Symbol || (ulong)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;
      double price=PositionGetDouble(POSITION_PRICE_OPEN);
      if(ticket!=gPositionTicket)
        {
         gPositionTicket=ticket; gBreakevenDone=false; gFavourable=price;
         string key=RiskKey(ticket);
         if(GlobalVariableCheck(key)) gInitialSlDistance=GlobalVariableGet(key);
         else
           {
            gInitialSlDistance=MathAbs(price-PositionGetDouble(POSITION_SL));
            if(gInitialSlDistance>0) GlobalVariableSet(key,gInitialSlDistance);
           }
        }
      gEntryPrice=price;
      gEntrySl=PositionGetDouble(POSITION_SL); gEntryTp=PositionGetDouble(POSITION_TP);
      datetime entered=(datetime)PositionGetInteger(POSITION_TIME);
      gBarsInTrade=iBarShift(_Symbol,_Period,entered,false);
      return true;
     }
   gPositionTicket=0;
   return false;
  }

void ManageOpenPosition()
  {
   if(!EnableLiveTrading || !SyncPosition()) return;
   int dir=CurrentDirection();
   if(ManagementMaxBars>0 && gBarsInTrade>=ManagementMaxBars)
     {
      if(CloseStrategyPositions()) { gBlockedSignal=dir; gObservedDirection=0; SaveSignalState(); }
      return;
     }
   double atr=ExitSlTpAtrValue(1);
   if(atr==EMPTY_VALUE) return;
   // Only complete bars during which the position already existed can add extrema.
   datetime entered=(datetime)PositionGetInteger(POSITION_TIME);
   if(entered<=iTime(_Symbol,_Period,1))
     {
      double previous=dir>0?iHigh(_Symbol,_Period,1):iLow(_Symbol,_Period,1);
      gFavourable=dir>0?MathMax(gFavourable,previous):MathMin(gFavourable,previous);
     }
   double newStop=gEntrySl;
   bool reachedBe=false;
   if(ManagementBreakevenTriggerR>0 && gInitialSlDistance>0 && dir*(gFavourable-gEntryPrice)>=ManagementBreakevenTriggerR*gInitialSlDistance)
     {
      double buffer=SymbolInfoInteger(_Symbol,SYMBOL_SPREAD)*_Point*0.5;
      double beStop=gEntryPrice+dir*buffer;
      if(dir*(beStop-newStop)>0) newStop=beStop;
      reachedBe=true;
     }
   if(ManagementTrailAtrMultiplier>0)
     {
      double trailStop=gFavourable-dir*ManagementTrailAtrMultiplier*atr;
      if(dir*(trailStop-newStop)>0) newStop=trailStop;
     }
   newStop=AlignPrice(newStop);
   if(dir*(newStop-gEntrySl)<=_Point*0.1) return;
   MqlTick tick; if(!SymbolInfoTick(_Symbol,tick)) return;
   double mark=dir>0?tick.bid:tick.ask;
   if(dir*(mark-newStop)<=0)
     {
      if(CloseStrategyPositions()) { gBlockedSignal=dir; gObservedDirection=0; SaveSignalState(); }
      return;
     }
   double freeze=MathMax(SymbolInfoInteger(_Symbol,SYMBOL_TRADE_FREEZE_LEVEL),SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL))*_Point;
   if(dir*(mark-newStop)<freeze) return;
   if(TradeAccepted(trade.PositionModify(gPositionTicket,newStop,gEntryTp)))
     { gEntrySl=newStop; if(reachedBe) gBreakevenDone=true; }
  }

void OpenMarketPosition(const int direction)
  {
   double atr=ExitSlTpAtrValue(1);
   if(atr==EMPTY_VALUE) return;
   MqlTick tick; if(!SymbolInfoTick(_Symbol,tick)) return;
   double price=direction>0 ? tick.ask : tick.bid;
   double slDistance=ExitSlTpSlMultiplier*atr;
   double sl=AlignPrice(price-direction*slDistance);
   double tp=AlignPrice(price+direction*ExitSlTpTpMultiplier*atr);
   if(!BracketsAllowed(direction,price,sl,tp)) return;
   double lots=LotsForRisk(MathAbs(price-sl));
   if(lots<=0 || !CanOpenPosition(direction,lots,price)) return;
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(DeviationPoints);
   bool ok = direction>0 ? trade.Buy(lots,_Symbol,0.0,sl,tp,"SYNBAI modular_gp") : trade.Sell(lots,_Symbol,0.0,sl,tp,"SYNBAI modular_gp");
   if(TradeAccepted(ok) && SyncPosition())
     {
      gInitialSlDistance=MathAbs(price-sl); GlobalVariableSet(RiskKey(gPositionTicket),gInitialSlDistance);
      gObservedDirection=direction; gFavourable=gEntryPrice; SaveSignalState();
     }
  }

void PlaceStopOrder(const int direction)
  {
   double atr=OrderStopAtrValue(1);
   if(atr==EMPTY_VALUE) return;
   double level = AlignPrice(direction>0 ? iHigh(_Symbol,_Period,1)+OrderStopAtrMultiplier*atr : iLow(_Symbol,_Period,1)-OrderStopAtrMultiplier*atr);
   double exitAtr=ExitSlTpAtrValue(1);
   if(exitAtr==EMPTY_VALUE) return;
   double sl=AlignPrice(level-direction*ExitSlTpSlMultiplier*exitAtr);
   double tp=AlignPrice(level+direction*ExitSlTpTpMultiplier*exitAtr);
   if(!BracketsAllowed(direction,level,sl,tp)) return;
   double lots=LotsForRisk(MathAbs(level-sl));
   if(lots<=0 || !CanOpenPosition(direction,lots,level)) return;
   MqlTick tick; if(!SymbolInfoTick(_Symbol,tick)) return;
   double minimum=SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL)*_Point;
   if((direction>0 && level<tick.ask+minimum) || (direction<0 && level>tick.bid-minimum)) return;
   trade.SetExpertMagicNumber(MagicNumber);
   // Pending stop orders live for exactly one bar: the same convention as the research engine's
   // one-bar-only pending order (good-till the end of the bar it was placed on), so a breakout
   // that never triggers never lingers as a stale order.
   datetime expiry=iTime(_Symbol,_Period,0)+PeriodSeconds(_Period);
   bool ok=direction>0 ? trade.BuyStop(lots,level,_Symbol,sl,tp,ORDER_TIME_SPECIFIED,expiry,"SYNBAI modular_gp") : trade.SellStop(lots,level,_Symbol,sl,tp,ORDER_TIME_SPECIFIED,expiry,"SYNBAI modular_gp");
   if(TradeAccepted(ok,true)) { gEntryPrice=level; gEntrySl=sl; gEntryTp=tp; }
  }

void OnTick()
  {
   // A disabled EA must not open, close, cancel or modify anything on the account.
   if(!EnableLiveTrading) return;
   bool isNewBar=NewBar();
   int observed=CurrentDirection();
   if(observed==0 && gObservedDirection!=0) gBlockedSignal=gObservedDirection;
   gObservedDirection=observed;
   if(observed!=0 && SyncPosition())
     {
      MqlTick quote;
      if(SymbolInfoTick(_Symbol,quote))
        {
         double mark=observed>0?quote.bid:quote.ask;
         gFavourable=observed>0?MathMax(gFavourable,mark):MathMin(gFavourable,mark);
        }
     }
   if(!isNewBar) return;
   if(!CancelPendingStrategyOrders()) return;
   if(isNewBar) ManageOpenPosition();
   int signal=Signal();
   if(gReadFailed) return;
   if(signal!=gLastSignal) gBlockedSignal=0;
   gLastSignal=signal;
   SaveSignalState();
   // Zero is hold, consistently with the modular engine and Pine exporter.
   if(signal==0) return;
   int current=CurrentDirection();
   if(signal==current || signal==gBlockedSignal) return;
   if(current!=0 && !CloseStrategyPositions()) return;
   gObservedDirection=0;
   if(RiskPercent<=0 || RiskPercent>10.0) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || (tick.ask-tick.bid)/_Point>MaxSpreadPoints) return;
   __OPENORDER__
  }

int OnInit()
  {
   if(!EnableLiveTrading) Print("Live trading is disabled. Enable only after independent review and demo validation.");
   __HANDLE_INIT__
   trade.SetExpertMagicNumber(MagicNumber);
   if(GlobalVariableCheck(StateKey()+".signal")) gLastSignal=(int)GlobalVariableGet(StateKey()+".signal");
   if(GlobalVariableCheck(StateKey()+".blocked")) gBlockedSignal=(int)GlobalVariableGet(StateKey()+".blocked");
   if(GlobalVariableCheck(StateKey()+".observed")) gObservedDirection=(int)GlobalVariableGet(StateKey()+".observed");
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {__RELEASE__}
'''
    open_order = "if(signal>0) OpenMarketPosition(1); else OpenMarketPosition(-1);" if not is_stop_order else \
        "if(signal>0) PlaceStopOrder(1); else PlaceStopOrder(-1);"
    order_inputs = f"input double OrderStopAtrMultiplier={stop_order_mult:.2f};" if is_stop_order else ""
    handle_init_lines = "\n   ".join(all_handle_init)
    if all_handles:
        handle_init_lines += ("\n   if(" + " || ".join(f"{h}==INVALID_HANDLE" for h in re.findall(r"(h[A-Za-z0-9]+)=i[A-Za-z]+", "\n".join(all_handle_init))) + ") return INIT_FAILED;") if all_handle_init else ""
    return (template.replace("__NAME__", safe_name).replace("__ID__", strategy_id).replace("__MAGIC__", str(_strategy_magic(strategy_id, modular=True)))
            .replace("__RISK__", f"{risk_percent:.2f}").replace("__SL__", str(stop_loss_points))
            .replace("__RR__", f"{reward_risk:.2f}").replace("__MAXSPREAD__", str(max_spread_points))
            .replace("__SIZINGINPUTS__", "input bool UseFixedResearchLots="+("true" if (time_filters or {}).get("sizing_mode")=="fixed_lot" else "false")+";\ninput double ResearchFixedLots="+str(float((time_filters or {}).get("fixed_lot_size",0.02)))+";")
            .replace("__TIMEINPUTS__", _time_filter_inputs(time_filters)).replace("__TIMECODE__", TIME_FILTER_CODE)
            .replace("__ENTRYINPUTS__", "\n".join(all_inputs))
            .replace("__SLMULT__", f"{sl_mult:.2f}").replace("__TPMULT__", f"{tp_mult:.2f}")
            .replace("__TRAILMULT__", f"{trail_mult:.2f}").replace("__BETRIGGER__", f"{be_trigger:.2f}")
            .replace("__MAXBARS__", str(max_bars)).replace("__ORDERINPUTS__", order_inputs)
            .replace("__HANDLES__", "\n".join(all_handles))
            .replace("__ATRCODE__", "\n".join(all_atr_blocks))
            .replace("__LONGCOND__", long_cond).replace("__SHORTCOND__", short_cond)
            .replace("__OPENORDER__", open_order)
            .replace("__HANDLE_INIT__", handle_init_lines)
            .replace("__RELEASE__", "\n   ".join(all_release)))


def generate_ea(strategy: dict, *, name: str, strategy_id: str, risk_percent: float,
                stop_loss_points: int, reward_risk: float, max_spread_points: int,
                trailing_stop_enabled: bool = True, trailing_stop_points: int = 500,
                time_filters: dict | None = None) -> str:
    if not 0.1 <= risk_percent <= 2.0:
        raise ValueError("Risk per trade must be between 0.10% and 2.00%")
    if not 1 <= stop_loss_points <= 1_000_000:
        raise ValueError("Stop-loss distance must be 1..1,000,000 points")
    if not 0.5 <= reward_risk <= 10:
        raise ValueError("Reward/risk must be between 0.5 and 10")
    if not 1 <= max_spread_points <= 1_000_000:
        raise ValueError("Maximum spread must be a positive value in points")
    if not 1 <= trailing_stop_points <= 1_000_000:
        raise ValueError("Trailing-stop distance must be 1..1,000,000 points")
    if strategy.get("architecture") == "modular_gp":
        return _generate_modular_gp_ea(strategy, name=name, strategy_id=strategy_id, risk_percent=risk_percent,
                                       stop_loss_points=stop_loss_points, reward_risk=reward_risk,
                                       max_spread_points=max_spread_points,
                                       trailing_stop_enabled=trailing_stop_enabled, time_filters=time_filters)
    family = strategy.get("family")
    p = strategy.get("params") or {}
    supported = {"EMA crossover", "RSI mean reversion", "Bollinger breakout", "Donchian breakout",
                 "Supertrend (ATR trend)", "Keltner (ATR channel breakout)", "Chandelier (ATR trend reversal)",
                 "ATR impulse breakout", "ATR pullback continuation", "ATR expansion range breakout",
                 "EMA + ADX trend following"}
    if family not in supported:
        raise ValueError("This strategy family has no MQL5 transpiler")
    defaults = {"EMA crossover": (8, 40, 30, 70, 20, 2.0),
                "RSI mean reversion": (8, 40, 30, 70, 20, 2.0),
                "Bollinger breakout": (8, 40, 30, 70, 20, 2.0),
                "Donchian breakout": (8, 40, 30, 70, 20, 2.0)}
    fast, slow, low, high, period, deviations = defaults.get(family, (8, 40, 30, 70, 20, 2.0))
    if family == "EMA crossover":
        fast, slow = int(p["fast"]), int(p["slow"])
        slope_lookback = int(p.get("slope_lookback", 1))
        # Slope confirmation (same as research): the fast EMA must have actually moved in the
        # cross's direction over SlopeLookback bars, not just be on the right side of the slow EMA.
        signal_code = '''
   double fast_now=ReadValue(hFast,0,1), slow_now=ReadValue(hSlow,0,1), fast_prior=ReadValue(hFast,0,1+SlopeLookback);
   if(fast_now==EMPTY_VALUE || slow_now==EMPTY_VALUE || fast_prior==EMPTY_VALUE) return 0;
   if(fast_now>slow_now && fast_now>fast_prior) return 1;
   if(fast_now<slow_now && fast_now<fast_prior) return -1;
   return 0;'''
        handle_code = 'hFast=iMA(_Symbol,_Period,FastPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hSlow=iMA(_Symbol,_Period,SlowPeriod,0,MODE_EMA,PRICE_CLOSE);'
        release_code = 'if(hFast!=INVALID_HANDLE) IndicatorRelease(hFast);\n   if(hSlow!=INVALID_HANDLE) IndicatorRelease(hSlow);'
        inputs = f"input int FastPeriod={fast};\ninput int SlowPeriod={slow};\ninput int SlopeLookback={slope_lookback};"
        handles = 'int hFast=INVALID_HANDLE;\nint hSlow=INVALID_HANDLE;'
    elif family == "EMA + ADX trend following":
        fast, slow = int(p["fast"]), int(p["slow"])
        adx_period, min_adx = int(p["adx_period"]), float(p["min_adx"])
        signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);
   if(count<SlowPeriod+AdxPeriod+2)return 0;int direction=0;
   for(int shift=count;shift>=1;shift--){double f=ReadValue(hFast,0,shift),s=ReadValue(hSlow,0,shift),adx=ReadValue(hAdx,0,shift),plus=ReadValue(hAdx,1,shift),minus=ReadValue(hAdx,2,shift);double c=iClose(_Symbol,_Period,shift);
      if(f==EMPTY_VALUE||s==EMPTY_VALUE||adx==EMPTY_VALUE||plus==EMPTY_VALUE||minus==EMPTY_VALUE)continue;
      if(adx>=MinimumAdx&&f>s&&c>f&&plus>minus)direction=1;else if(adx>=MinimumAdx&&f<s&&c<f&&minus>plus)direction=-1;else direction=0;}
   return direction;'''
        # Research uses Wilder-smoothed DMI/ADX; iADX in MT5 uses a different smoothing.
        handle_code = 'hFast=iMA(_Symbol,_Period,FastPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hSlow=iMA(_Symbol,_Period,SlowPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hAdx=iADXWilder(_Symbol,_Period,AdxPeriod);'
        release_code = 'if(hFast!=INVALID_HANDLE) IndicatorRelease(hFast);\n   if(hSlow!=INVALID_HANDLE) IndicatorRelease(hSlow);\n   if(hAdx!=INVALID_HANDLE) IndicatorRelease(hAdx);'
        inputs = f"input int FastPeriod={fast};\ninput int SlowPeriod={slow};\ninput int AdxPeriod={adx_period};\ninput double MinimumAdx={min_adx:.1f};"
        handles = 'int hFast=INVALID_HANDLE;\nint hSlow=INVALID_HANDLE;\nint hAdx=INVALID_HANDLE;'
    elif family == "RSI mean reversion":
        period, low, high = int(p["period"]), int(p["lower"]), int(p["upper"])
        signal_code = '''
   int available=Bars(_Symbol,_Period)-1;
   int count=(int)MathMin(available,10000);
   if(count< RsiPeriod+2) return 0;
   double values[];
   if(CopyBuffer(hRsi,0,1,count,values)!=count) return 0;
   int direction=0;
   // CopyBuffer places the oldest requested value at index 0; replay forward
   // to reconstruct the same threshold-entry / midpoint-exit state as research.
   for(int i=0;i<count;i++)
     {
      double value=values[i];
      if(value==EMPTY_VALUE) continue;
      if(value<=RsiLower) direction=1;
      else if(value>=RsiUpper) direction=-1;
      else if(direction>0 && value>=50.0) direction=0;
      else if(direction<0 && value<=50.0) direction=0;
     }
   return direction;'''
        handle_code = 'hRsi=iRSI(_Symbol,_Period,RsiPeriod,PRICE_CLOSE);'
        release_code = 'if(hRsi!=INVALID_HANDLE) IndicatorRelease(hRsi);'
        inputs = f"input int RsiPeriod={period};\ninput double RsiLower={low};\ninput double RsiUpper={high};"
        handles = 'int hRsi=INVALID_HANDLE;'
    elif family == "Bollinger breakout":
        period, deviations = int(p["period"]), float(p["deviations"])
        rsi_period = int(p.get("rsi_period", 14))
        # Breakout state is latched until the opposite band breaks (same as research). RSI momentum
        # confirmation (>50 for a long break, <50 for a short break) screens out breaks with no
        # momentum behind them -- the classic breakout + momentum confluence filter.
        signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);if(count<BandPeriod+2)return 0;
   int direction=0;
   for(int shift=count;shift>=1;shift--){double upper=ReadValue(hBands,1,shift),lower=ReadValue(hBands,2,shift),rsi=ReadValue(hRsi,0,shift),c=iClose(_Symbol,_Period,shift);
      if(upper==EMPTY_VALUE||lower==EMPTY_VALUE||rsi==EMPTY_VALUE)continue;if(c>upper&&rsi>50.0)direction=1;else if(c<lower&&rsi<50.0)direction=-1;}
   return direction;'''
        handle_code = 'hBands=iBands(_Symbol,_Period,BandPeriod,0,BandDeviations,PRICE_CLOSE);\n   hRsi=iRSI(_Symbol,_Period,RsiConfirmPeriod,PRICE_CLOSE);'
        release_code = 'if(hBands!=INVALID_HANDLE) IndicatorRelease(hBands);\n   if(hRsi!=INVALID_HANDLE) IndicatorRelease(hRsi);'
        inputs = f"input int BandPeriod={period};\ninput double BandDeviations={deviations};\ninput int RsiConfirmPeriod={rsi_period};"
        handles = 'int hBands=INVALID_HANDLE;\nint hRsi=INVALID_HANDLE;'
    elif family == "Donchian breakout":
        period = int(p["period"])
        adx_period, adx_min = int(p.get("adx_period", 14)), float(p.get("adx_min", 15))
        # Channel breakout state is latched until the opposite side breaks (same as research). The ADX
        # gate only admits a breakout while the market is actually trending (research uses Wilder ADX).
        signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-DonchianPeriod-2,10000);if(count<2)return 0;
   int direction=0;
   for(int shift=count;shift>=1;shift--){int hi=iHighest(_Symbol,_Period,MODE_HIGH,DonchianPeriod,shift+1),lo=iLowest(_Symbol,_Period,MODE_LOW,DonchianPeriod,shift+1);
      double adx=ReadValue(hAdx,0,shift);if(hi<0||lo<0||adx==EMPTY_VALUE||adx<AdxMinimum)continue;double c=iClose(_Symbol,_Period,shift);if(c>iHigh(_Symbol,_Period,hi))direction=1;else if(c<iLow(_Symbol,_Period,lo))direction=-1;}
   return direction;'''
        handle_code = 'hAdx=iADXWilder(_Symbol,_Period,AdxPeriod);'
        release_code = 'if(hAdx!=INVALID_HANDLE) IndicatorRelease(hAdx);'
        inputs = f"input int DonchianPeriod={period};\ninput int AdxPeriod={adx_period};\ninput double AdxMinimum={adx_min:.1f};"
        handles = 'int hAdx=INVALID_HANDLE;'
    elif family == "Supertrend (ATR trend)":
        period, mult = int(p["atr_period"]), float(p["multiplier"])
        signal_code = f'''
   int bars=Bars(_Symbol,_Period); int count=(int)MathMin(bars-2,10000);
   if(count< AtrPeriod+2) return 0;
   double upper=0,lower=0; int direction=0; bool ready=false;
   for(int shift=count;shift>=1;shift--)
     {{
      double atr=ReadValue(hAtr,0,shift); if(atr==EMPTY_VALUE) continue;
      double mid=(iHigh(_Symbol,_Period,shift)+iLow(_Symbol,_Period,shift))*0.5;
      double bu=mid+AtrMultiplier*atr, bl=mid-AtrMultiplier*atr;
      double prevClose=iClose(_Symbol,_Period,shift+1);
      if(ready) {{ if(bu>=upper && prevClose<=upper) bu=upper; if(bl<=lower && prevClose>=lower) bl=lower; }}
      double c=iClose(_Symbol,_Period,shift);
      if(ready) direction=(direction>=0 ? (c<lower?-1:1) : (c>upper?1:-1));
      else {{ direction=(c<bl ? -1 : 1); ready=true; }}
      upper=bu; lower=bl;
     }}
   return direction;'''
        handle_code = 'hAtr=iATR(_Symbol,_Period,AtrPeriod);'
        release_code = 'if(hAtr!=INVALID_HANDLE) IndicatorRelease(hAtr);'
        inputs = f"input int AtrPeriod={period};\ninput double AtrMultiplier={mult:.2f};"
        handles = 'int hAtr=INVALID_HANDLE;'
    elif family == "Keltner (ATR channel breakout)":
        period, atr_period, mult = int(p["period"]), int(p["atr_period"]), float(p["multiplier"])
        slope_lookback = int(p.get("slope_lookback", 1))
        # Basis-slope filter (same as research): only take the break if the EMA basis itself was
        # already sloping in that direction over SlopeLookback bars, not flat or drifting the other way.
        signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);if(count<BasisPeriod+AtrPeriod+SlopeLookback+2)return 0;
   int direction=0;
   for(int shift=count;shift>=1;shift--){double basis=ReadValue(hBasis,0,shift),atr=ReadValue(hAtr,0,shift),basisPrior=ReadValue(hBasis,0,shift+SlopeLookback),c=iClose(_Symbol,_Period,shift);if(basis==EMPTY_VALUE||atr==EMPTY_VALUE||basisPrior==EMPTY_VALUE)continue;
      if(c>basis+AtrMultiplier*atr&&basis>basisPrior)direction=1;else if(c<basis-AtrMultiplier*atr&&basis<basisPrior)direction=-1;}
   return direction;'''
        handle_code = 'hBasis=iMA(_Symbol,_Period,BasisPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hAtr=iATR(_Symbol,_Period,AtrPeriod);'
        release_code = 'if(hBasis!=INVALID_HANDLE) IndicatorRelease(hBasis);\n   if(hAtr!=INVALID_HANDLE) IndicatorRelease(hAtr);'
        inputs = f"input int BasisPeriod={period};\ninput int AtrPeriod={atr_period};\ninput double AtrMultiplier={mult:.2f};\ninput int SlopeLookback={slope_lookback};"
        handles = 'int hBasis=INVALID_HANDLE;\nint hAtr=INVALID_HANDLE;'
    elif family in {"Chandelier (ATR trend reversal)", "ATR impulse breakout", "ATR expansion range breakout"}:
        atr_period = int(p["atr_period"]); mult = float(p.get("multiplier", p.get("threshold", 1)))
        handle_code = 'hAtr=iATR(_Symbol,_Period,AtrPeriod);'
        release_code = 'if(hAtr!=INVALID_HANDLE) IndicatorRelease(hAtr);'
        handles = 'int hAtr=INVALID_HANDLE;'
        if family == "Chandelier (ATR trend reversal)":
            period = int(p["period"])
            inputs = f"input int Lookback={period};\ninput int AtrPeriod={atr_period};\ninput double AtrMultiplier={mult:.2f};"
            # Replay the reversal state from history instead of reading the live position,
            # so session filters or manual closes cannot desynchronise it from research.
            signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-Lookback-2,10000);if(count<2)return 0;
   int direction=0;
   for(int shift=count;shift>=1;shift--){int hi=iHighest(_Symbol,_Period,MODE_HIGH,Lookback,shift+1),lo=iLowest(_Symbol,_Period,MODE_LOW,Lookback,shift+1);
      double atr=ReadValue(hAtr,0,shift);if(hi<0||lo<0||atr==EMPTY_VALUE)continue;
      double longExit=iHigh(_Symbol,_Period,hi)-AtrMultiplier*atr,shortExit=iLow(_Symbol,_Period,lo)+AtrMultiplier*atr,c=iClose(_Symbol,_Period,shift);
      if(direction>0)direction=(c<longExit?-1:1);else if(direction<0)direction=(c>shortExit?1:-1);else direction=(c>longExit?1:(c<shortExit?-1:0));}
   return direction;'''
        elif family == "ATR impulse breakout":
            confirm_bars = int(p.get("confirm_bars", 1))
            inputs = f"input int AtrPeriod={atr_period};\ninput double AtrThreshold={mult:.2f};\ninput int ConfirmBars={confirm_bars};"
            # N-bar persistence filter (same as research): a single spike bar is not enough -- the
            # impulse must hold for ConfirmBars consecutive bars before it triggers an entry.
            signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);if(count<AtrPeriod+ConfirmBars+2)return 0;int direction=0;int upRun=0,downRun=0;
   for(int shift=count;shift>=1;shift--){double atr=ReadValue(hAtr,0,shift+1);if(atr==EMPTY_VALUE){upRun=0;downRun=0;continue;}double c=iClose(_Symbol,_Period,shift),prev=iClose(_Symbol,_Period,shift+1);
      bool up=(c>prev+AtrThreshold*atr),down=(c<prev-AtrThreshold*atr);upRun=up?upRun+1:0;downRun=down?downRun+1:0;
      if(upRun>=ConfirmBars)direction=1;else if(downRun>=ConfirmBars)direction=-1;}
   return direction;'''
        else:
            period = int(p["period"]); expansion = float(p["expansion"])
            inputs = f"input int Lookback={period};\ninput int AtrPeriod={atr_period};\ninput double Expansion={expansion:.2f};"
            signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);if(count<Lookback+AtrPeriod*2+2)return 0;int direction=0;
   for(int shift=count;shift>=1;shift--){double atr=ReadValue(hAtr,0,shift);if(atr==EMPTY_VALUE)continue;double avg=0;bool valid=true;for(int j=1;j<=AtrPeriod;j++){double v=ReadValue(hAtr,0,shift+j);if(v==EMPTY_VALUE){valid=false;break;}avg+=v;}if(!valid)continue;avg/=AtrPeriod;
      int hi=iHighest(_Symbol,_Period,MODE_HIGH,Lookback,shift+1),lo=iLowest(_Symbol,_Period,MODE_LOW,Lookback,shift+1);if(hi<0||lo<0||atr<=avg*Expansion)continue;double c=iClose(_Symbol,_Period,shift);if(c>iHigh(_Symbol,_Period,hi))direction=1;else if(c<iLow(_Symbol,_Period,lo))direction=-1;}
   return direction;'''
    else:  # ATR pullback continuation
        fast, slow, atr_period, depth = int(p["fast"]), int(p["slow"]), int(p["atr_period"]), float(p["depth"])
        inputs = f"input int FastPeriod={fast};\ninput int SlowPeriod={slow};\ninput int AtrPeriod={atr_period};\ninput double PullbackDepth={depth:.2f};"
        handles = 'int hFast=INVALID_HANDLE;\nint hSlow=INVALID_HANDLE;\nint hAtr=INVALID_HANDLE;'
        handle_code = 'hFast=iMA(_Symbol,_Period,FastPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hSlow=iMA(_Symbol,_Period,SlowPeriod,0,MODE_EMA,PRICE_CLOSE);\n   hAtr=iATR(_Symbol,_Period,AtrPeriod);'
        release_code = 'if(hFast!=INVALID_HANDLE) IndicatorRelease(hFast);\n   if(hSlow!=INVALID_HANDLE) IndicatorRelease(hSlow);\n   if(hAtr!=INVALID_HANDLE) IndicatorRelease(hAtr);'
        signal_code = '''
   int bars=Bars(_Symbol,_Period),count=(int)MathMin(bars-2,10000);if(count<SlowPeriod+AtrPeriod+2)return 0;
   int direction=0;
   for(int shift=count;shift>=1;shift--){double f=ReadValue(hFast,0,shift),s=ReadValue(hSlow,0,shift),a=ReadValue(hAtr,0,shift+1),pf=ReadValue(hFast,0,shift+1),pc=iClose(_Symbol,_Period,shift+1),c=iClose(_Symbol,_Period,shift);if(f==EMPTY_VALUE||s==EMPTY_VALUE||a==EMPTY_VALUE||pf==EMPTY_VALUE)continue;
      if(f>s && pc<=pf-PullbackDepth*a && c>f)direction=1;else if(f<s && pc>=pf+PullbackDepth*a && c<f)direction=-1;else if(direction>0&&f<s)direction=0;else if(direction<0&&f>s)direction=0;}
   return direction;'''
    atr_code = ""
    if "hAtr" in handles:
        # Research ATR is Wilder-smoothed (RMA). MT5 iATR is a simple average of true
        # range, so compute Wilder ATR locally and drop the iATR handle.
        signal_code = "\n   if(!RefreshAtr()) return 0;" + signal_code.replace("ReadValue(hAtr,0,", "AtrValue(")
        handles = "\n".join(line for line in handles.split("\n") if "hAtr" not in line)
        handle_code = "\n   ".join(line.strip() for line in handle_code.split("\n") if "hAtr" not in line)
        release_code = "\n   ".join(line.strip() for line in release_code.split("\n") if "hAtr" not in line)
        atr_code = WILDER_ATR_CODE
    # Keep the generated source deterministic so an identical retry keeps the same hash.
    safe_name = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip()[:80] or "SYNBAI strategy"
    template = r'''// SYNBAI Nexus independent MQL5 Expert Advisor
// Strategy: __NAME__
// Strategy ID: __ID__
// Generated by SYNBAI Nexus local exporter; rebuild is deterministic for this strategy/configuration.
// Validation note: source has not been compiled by MetaEditor or proven profitable.
#property strict
#property version "1.0"
#property description "SYNBAI Nexus research strategy; live trading is disabled by default."
#include <Trade/Trade.mqh>
CTrade trade;

input bool EnableLiveTrading=false;
input double RiskPercent=__RISK__;
input int StopLossPoints=__SL__;
input double RewardRisk=__RR__;
input int MaxSpreadPoints=__MAXSPREAD__;
input bool UseTrailingStop=__TRAILING__;
input int TrailingStopPoints=__TRAILPOINTS__;
input ulong MagicNumber=__MAGIC__;
input int DeviationPoints=20;
__INPUTS__
__TIMEINPUTS__
__HANDLES__
datetime lastBar=0;

double ReadValue(const int handle,const int buffer,const int shift)
  {
   double values[];
   if(handle==INVALID_HANDLE || CopyBuffer(handle,buffer,shift,1,values)!=1) return EMPTY_VALUE;
   return values[0];
  }

__TIMECODE__
__ATRCODE__
int RawSignal()
  {__SIGNAL__
  }

// Outside the allowed time windows the research engine treats the signal as flat (0);
// in signal-reversal mode that closes the open position, exactly like the backtest.
int Signal()
  {
   if(!EntryAllowed()) return 0;
   return RawSignal();
  }

bool NewBar()
  {
   datetime current=iTime(_Symbol,_Period,0);
   if(current==0 || current==lastBar) return false;
   lastBar=current;
   return true;
  }

bool TradeAccepted(const bool sent)
  {
   uint code=trade.ResultRetcode();
   bool ok=sent && (code==TRADE_RETCODE_DONE || code==TRADE_RETCODE_DONE_PARTIAL);
   if(!ok) Print("SYNBAI trade operation rejected: ",code," ",trade.ResultRetcodeDescription());
   return ok;
  }

double TrailStopPrice(const double price,const int direction,const double tickSize)
  {
   int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
   double units=price/tickSize;
   // Round away from the market so the stop never violates the requested distance.
   double aligned=direction>0 ? MathFloor(units+1e-10)*tickSize : MathCeil(units-1e-10)*tickSize;
   return NormalizeDouble(aligned,digits);
  }

void ManageTrailingStops(const MqlTick &tick)
  {
   if(!UseTrailingStop || TrailingStopPoints<=0) return;
   double tickSize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   if(tickSize<=0) return;
   double brokerGap=(double)MathMax(SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL),
                                    SymbolInfoInteger(_Symbol,SYMBOL_TRADE_FREEZE_LEVEL))*_Point;
   double distance=MathMax(TrailingStopPoints*_Point,brokerGap+tickSize);
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0 || PositionGetString(POSITION_SYMBOL)!=_Symbol ||
         (ulong)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;
      int direction=PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY ? 1 : -1;
      double market=direction>0 ? tick.bid : tick.ask;
      double currentSl=PositionGetDouble(POSITION_SL);
      double takeProfit=PositionGetDouble(POSITION_TP);
      double nextSl=TrailStopPrice(market-direction*distance,direction,tickSize);
      if(direction*(market-nextSl)<brokerGap ||
         (currentSl>0 && direction*(nextSl-currentSl)<tickSize*0.5)) continue;
      TradeAccepted(trade.PositionModify(ticket,nextSl,takeProfit));
     }
  }

double LotsForRisk()
  {
   double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   double riskMoney=equity*RiskPercent/100.0;
   double tickSize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   double tickValue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE_LOSS);
   double lossPerLot=(StopLossPoints*_Point/tickSize)*tickValue;
   if(equity<=0 || tickSize<=0 || tickValue<=0 || lossPerLot<=0) return 0;
   double lots=riskMoney/lossPerLot;
   double minLot=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN);
   double maxLot=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);
   double step=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   if(step<=0) return 0;
   if(lots<minLot) return 0;
   lots=MathFloor(MathMin(maxLot,lots)/step)*step;
   return NormalizeDouble(lots,8);
  }

int CurrentDirection()
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0) continue;
      if(PositionGetString(POSITION_SYMBOL)!=_Symbol || (ulong)PositionGetInteger(POSITION_MAGIC)!=MagicNumber) continue;
      long type=PositionGetInteger(POSITION_TYPE);
      return type==POSITION_TYPE_BUY ? 1 : -1;
     }
   return 0;
  }

bool CloseStrategyPositions()
  {
   for(int i=PositionsTotal()-1;i>=0;i--)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0) continue;
      if(PositionGetString(POSITION_SYMBOL)==_Symbol && (ulong)PositionGetInteger(POSITION_MAGIC)==MagicNumber)
        {
         if(!trade.PositionClose(ticket) || (trade.ResultRetcode()!=TRADE_RETCODE_DONE && trade.ResultRetcode()!=TRADE_RETCODE_DONE_PARTIAL))
           {
            Print("Could not close strategy position ",ticket,". Retcode ",trade.ResultRetcode());
            return false;
           }
        }
     }
   return true;
  }

void OnTick()
  {
   if(!EnableLiveTrading) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick)) return;
   ManageTrailingStops(tick);
   if(!NewBar()) return;
   if(RiskPercent<0.1 || RiskPercent>2.0 || StopLossPoints<=0 || RewardRisk<0.5 || MaxSpreadPoints<=0) return;
   if((tick.ask-tick.bid)/_Point>MaxSpreadPoints) return;
   int signal=Signal();
   int current=CurrentDirection();
   if(signal==current) return;
   if(!CloseStrategyPositions()) return;
   if(signal==0) return;
   double lots=LotsForRisk();
   if(lots<=0) return;
   double sl=signal>0 ? tick.ask-StopLossPoints*_Point : tick.bid+StopLossPoints*_Point;
   double tp=signal>0 ? tick.ask+StopLossPoints*RewardRisk*_Point : tick.bid-StopLossPoints*RewardRisk*_Point;
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(DeviationPoints);
   if(signal>0) trade.Buy(lots,_Symbol,0.0,sl,tp,"SYNBAI research EA");
   else trade.Sell(lots,_Symbol,0.0,sl,tp,"SYNBAI research EA");
  }

int OnInit()
  {
   if(!EnableLiveTrading) Print("Live trading is disabled. Enable only after independent review and demo validation.");
   __HANDLE_INIT__
   trade.SetExpertMagicNumber(MagicNumber);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {__RELEASE__}
'''
    return (template.replace("__NAME__", safe_name).replace("__ID__", strategy_id).replace("__MAGIC__", str(_strategy_magic(strategy_id, modular=False)))
            .replace("__RISK__", f"{risk_percent:.2f}")
            .replace("__SL__", str(stop_loss_points)).replace("__RR__", f"{reward_risk:.2f}")
            .replace("__MAXSPREAD__", str(max_spread_points)).replace("__INPUTS__", inputs)
            .replace("__TRAILING__", "true" if trailing_stop_enabled else "false")
            .replace("__TRAILPOINTS__", str(trailing_stop_points))
            .replace("__TIMEINPUTS__", _time_filter_inputs(time_filters)).replace("__TIMECODE__", TIME_FILTER_CODE)
            .replace("__ATRCODE__", atr_code)
            .replace("__HANDLES__", handles).replace("__SIGNAL__", signal_code)
            .replace("__HANDLE_INIT__", handle_code + "\n   if(" + " || ".join(f"{h}==INVALID_HANDLE" for h in re.findall(r"(h[A-Za-z]+)=i[A-Za-z]+", handle_code)) + ") return INIT_FAILED;" if handles.strip() else "")
            .replace("__RELEASE__", release_code))

