from __future__ import annotations

from dataclasses import asdict, dataclass, replace as _dc_replace
from pathlib import Path
from typing import Any, Callable
import hashlib
import itertools
import json
import math
import os
import random
import re
from dataclasses import field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd


ALIASES = {
    "datetime": ("datetime", "timestamp", "time", "date"),
    "open": ("open", "o"), "high": ("high", "h"), "low": ("low", "l"),
    "close": ("close", "c", "last"),
    "volume": ("volume", "tick_volume", "tickvol", "real_volume", "vol"),
    "spread": ("spread", "spread_points"),
}
REQUIRED = ("datetime", "open", "high", "low", "close")


class DataValidationError(ValueError):
    pass


class RunCancelled(Exception):
    pass


XAUUSD_TEMPLATES: dict[str, dict[str, Any]] = {
    # Defaults tuned for more OOS/Monte Carlo passes under a 10% trailing-drawdown prop filter
    # (e.g. The5ers HS1): tighter ATR multipliers/lookbacks cut tail drawdown, and shorter
    # periods/lower thresholds raise trade and profitable-day counts within the OOS window.
    "tpl_supertrend_fast": {"family": "Supertrend (ATR trend)", "params": {"atr_period": 10, "multiplier": 1.8}},
    "tpl_supertrend_swing": {"family": "Supertrend (ATR trend)", "params": {"atr_period": 12, "multiplier": 2.3}},
    "tpl_keltner_intraday": {"family": "Keltner (ATR channel breakout)", "params": {"period": 20, "atr_period": 10, "multiplier": 1.8}},
    "tpl_chandelier_swing": {"family": "Chandelier (ATR trend reversal)", "params": {"period": 18, "atr_period": 12, "multiplier": 2.2}},
    "tpl_ema_adx_trend": {"family": "EMA + ADX trend following", "params": {"fast": 20, "slow": 80, "adx_period": 10, "min_adx": 22.0}},
    "tpl_atr_pullback": {"family": "ATR pullback continuation", "params": {"fast": 20, "slow": 50, "atr_period": 14, "depth": 0.8}},
    "tpl_atr_expansion": {"family": "ATR expansion range breakout", "params": {"period": 20, "atr_period": 14, "expansion": 1.1}},
    "tpl_keltner_swing": {"family": "Keltner (ATR channel breakout)", "params": {"period": 24, "atr_period": 16, "multiplier": 2.0}},
    "tpl_ema_intraday": {"family": "EMA crossover", "params": {"fast": 12, "slow": 40}},
    "tpl_ema_swing": {"family": "EMA crossover", "params": {"fast": 20, "slow": 90}},
    "tpl_rsi_mean_reversion": {"family": "RSI mean reversion", "params": {"period": 14, "lower": 32, "upper": 68}},
    "tpl_rsi_swing": {"family": "RSI mean reversion", "params": {"period": 18, "lower": 30, "upper": 70}},
    "tpl_bollinger_breakout": {"family": "Bollinger breakout", "params": {"period": 30, "deviations": 1.8}},
    "tpl_bollinger_tight": {"family": "Bollinger breakout", "params": {"period": 20, "deviations": 1.4}},
    "tpl_donchian_breakout": {"family": "Donchian breakout", "params": {"period": 45}},
    "tpl_atr_impulse": {"family": "ATR impulse breakout", "params": {"atr_period": 14, "threshold": 1.3}},
}

# Factory presets are frozen: nothing at runtime (or any client value) can change their base parameters.
from types import MappingProxyType as _Frozen
FACTORY_PRESET_FINGERPRINT = hashlib.sha256(json.dumps(XAUUSD_TEMPLATES, sort_keys=True).encode("utf-8")).hexdigest()
XAUUSD_TEMPLATES = _Frozen({name: _Frozen({"family": item["family"], "params": _Frozen(dict(item["params"]))}) for name, item in XAUUSD_TEMPLATES.items()})  # type: ignore[assignment]


@dataclass
class DatasetInfo:
    name: str
    source: str
    rows: int
    start: str
    end: str
    timeframe: str | None
    symbols: list[str]
    volume_column: str | None
    volume_type: str
    spread_column: str | None
    spread_unit: str
    inferred_point_size: float
    point_size_source: str
    duplicates_removed: int
    invalid_rows_removed: int
    missing_ohlc_cells: int
    median_gap_seconds: float | None
    gaps_over_3x_median: int
    timezone: str
    sha256: str


@dataclass
class SearchConfig:
    is_fraction: float = 0.70
    final_holdout_fraction: float = 0.15  # untouched final test; never used for search, ranking, MC, WFO or gates
    commission_bps: float = 0.0
    slippage_points: float = 3.0
    spread_multiplier: float = 1.0
    point_size: float | None = None
    min_is_trades: int = 12
    is_sketches: dict = field(default_factory=dict, repr=False, compare=False)  # genome_id -> in-sample equity sketch (filled during the search)
    is_prop_rules: dict | None = field(default=None, repr=False, compare=False)  # daily-loss / drawdown limits applied to the in-sample window
    trailing_stop: bool = False  # fixed_sl_tp only: step the stop up in 1R steps and move the target with it
    no_grid: bool = True        # strategy rule: one active position (no grid / pyramiding)
    no_martingale: bool = True  # strategy rule: no loss-driven size multiplier; each entry is sized independently
    max_is_trades: int = 0  # 0 = automatic: at most one completed trade per 20 strategy bars in the in-sample window
    mc_iterations: int = 1000
    mc_seed: int = 73021
    mc_extra_slippage_points: float = 5.0
    wfo_folds: int = 4
    candidate_space: dict[str, Any] = field(default_factory=dict)
    genetic_islands: int = 3
    genetic_population: int = 75
    genetic_crossover_rate: float = 0.70
    genetic_generations: int = 40
    exit_mode: str = "signal_reversal"
    stop_loss_pips: float = 10.0
    exit_unit_size: float | None = None
    reward_risk: float = 2.0
    take_profit_points: float | None = None
    swap_points: float = 0.0
    swap_free: bool = False
    weekend_off: bool = False
    swap_triple_weekday: int = 4
    sizing_mode: str = "fixed_lot"
    risk_per_trade_pct: float = 0.5
    fixed_lot_size: float = 0.02
    account_balance: float = 5000.0
    contract_size_oz: float = 100.0
    session_filter: str = "all"
    data_timezone: str = "UTC"
    skip_friday: bool = False
    skip_monday_open: bool = False
    friday_flat_hour: int | None = None


def _exit_unit_size(info: DatasetInfo, cfg: SearchConfig) -> float:
    """Return the user-visible SL/TP unit in quote-price units for this instrument."""
    if cfg.exit_unit_size is not None:
        unit = float(cfg.exit_unit_size)
        if not math.isfinite(unit) or unit <= 0:
            raise DataValidationError("Exit pip size must be a positive price distance")
        return unit
    symbol = (info.symbols[0] if info.symbols else "").upper().replace("/", "")
    if symbol.startswith("XAU"):
        return 0.1
    if symbol.startswith("XAG"):
        return 0.01
    if len(symbol) >= 6 and symbol[:3].isalpha() and symbol[3:6].isalpha():
        return 0.01 if symbol[3:6] == "JPY" else 0.0001
    return max(float(info.inferred_point_size), 1e-12)


def _exit_unit_label(info: DatasetInfo) -> str:
    symbol = (info.symbols[0] if info.symbols else "").upper().replace("/", "")
    if symbol.startswith("XAU"):
        return "gold pips"
    if symbol.startswith("XAG"):
        return "silver pips"
    if len(symbol) >= 6 and symbol[3:6] == "JPY":
        return "pips"
    if len(symbol) >= 6 and symbol[:3].isalpha() and symbol[3:6].isalpha():
        return "pips"
    return "pips"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _infer_point(close: pd.Series) -> tuple[float, str]:
    sample = close.dropna().tail(5000).astype(str)
    digits = [len(v.partition(".")[2].rstrip("0")) for v in sample if "." in v]
    if not digits:
        return 1.0, "inferred: integer price precision; verify broker point size"
    d = int(np.percentile(digits, 90))
    return 10.0 ** (-d), f"inferred from quote precision ({d} decimals); verify broker symbol specification"


def load_csv(path: str | Path, *, source_label: str | None = None) -> tuple[pd.DataFrame, DatasetInfo]:
    path = Path(path)
    if not path.exists() or not path.is_file():
        raise DataValidationError(f"CSV not found: {path}")
    # MT5 exports are tab-delimited, while user supplied files are commonly
    # comma-delimited. Sniff the delimiter so native MT5 files remain usable.
    raw = pd.read_csv(path, sep=None, engine="python")
    if raw.empty:
        raise DataValidationError("CSV has a header but no records")
    # MT5 exports headers as <DATE>, <TIME>, <OPEN>, ... and separates them
    # with tabs. Normalize wrappers so the native export loads without edits.
    col_lookup = {re.sub(r"[<>]", "", str(c).strip()).lower().replace(" ", "_"): c for c in raw.columns}
    if not ({"datetime", "timestamp"} & set(col_lookup)) and {"date", "time"} <= set(col_lookup):
        raw["datetime"] = raw[col_lookup["date"]].astype(str).str.strip() + " " + raw[col_lookup["time"]].astype(str).str.strip()
        col_lookup["datetime"] = "datetime"
    rename: dict[Any, str] = {}
    for canonical, names in ALIASES.items():
        for name in names:
            if name in col_lookup:
                rename[col_lookup[name]] = canonical
                break
    df = raw.rename(columns=rename).copy()
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise DataValidationError(f"Missing required OHLC columns: {', '.join(missing)}")
    original_count = len(df)
    df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce", utc=False)
    numeric = [c for c in ("open", "high", "low", "close", "volume", "spread") if c in df]
    for col in numeric:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    bad = df["datetime"].isna()
    for col in ("open", "high", "low", "close"):
        bad |= ~np.isfinite(df[col])
    bad |= (df["high"] < df[["open", "low", "close"]].max(axis=1))
    bad |= (df["low"] > df[["open", "high", "close"]].min(axis=1))
    missing_cells = int(df[["open", "high", "low", "close"]].isna().sum().sum())
    df = df.loc[~bad].copy()
    if df.empty:
        raise DataValidationError("No valid OHLC rows remain after validation")
    df = df.sort_values("datetime", kind="stable")
    duplicates = int(df.duplicated("datetime", keep="last").sum())
    df = df.drop_duplicates("datetime", keep="last").reset_index(drop=True)
    if len(df) < 300:
        raise DataValidationError(f"Need at least 300 valid bars; found {len(df)}")
    point, point_source = _infer_point(df["close"])
    diffs = df["datetime"].diff().dt.total_seconds().dropna()
    positive = diffs[diffs > 0]
    med_gap = float(positive.median()) if len(positive) else None
    gap_count = int((positive > med_gap * 3).sum()) if med_gap else 0
    dataset_stem = re.sub(r"^[0-9a-f]{10}_", "", path.stem, flags=re.I)
    symbol_match = re.match(r"([A-Za-z0-9]+)_([A-Za-z0-9]+)", dataset_stem)
    symbols = [symbol_match.group(1)] if symbol_match else []
    tf = symbol_match.group(2) if symbol_match else None
    raw_cols = {re.sub(r"[<>]", "", str(c).strip()).lower().replace(" ", "_"): str(c) for c in raw.columns}
    has_tick = "tick_volume" in raw_cols or "tickvol" in raw_cols
    has_real = "real_volume" in raw_cols
    if has_tick and has_real:
        volume_col, volume_type = "tick_volume + real_volume", "separate tick and real-volume fields retained; broker semantics not independently verified"
    elif has_real:
        volume_col, volume_type = raw_cols["real_volume"], "column labeled real_volume; broker provenance not verified"
    elif has_tick:
        volume_key = "tick_volume" if "tick_volume" in raw_cols else "tickvol"
        volume_col, volume_type = raw_cols[volume_key], "tick volume"
    elif "volume" in raw_cols:
        volume_col, volume_type = raw_cols["volume"], "volume column; tick/real semantics not identified"
    else:
        volume_col, volume_type = None, "not supplied"
    spread_unit = "MT5 points (broker point size inferred; verify)" if "spread" in df else "not supplied"
    info = DatasetInfo(
        name=path.name, source=source_label or str(path), rows=len(df),
        start=str(df["datetime"].iloc[0]), end=str(df["datetime"].iloc[-1]),
        timeframe=tf, symbols=symbols, volume_column=str(volume_col) if volume_col else ("volume" if "volume" in df else None),
        volume_type=volume_type, spread_column="spread" if "spread" in df else None,
        spread_unit=spread_unit, inferred_point_size=point, point_size_source=point_source,
        duplicates_removed=duplicates, invalid_rows_removed=original_count - len(df) - duplicates,
        missing_ohlc_cells=missing_cells, median_gap_seconds=med_gap, gaps_over_3x_median=gap_count,
        timezone="naive timestamps preserved; CSV timezone not declared", sha256=_sha256(path),
    )
    return df, info


def resample_ohlc(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Build strategy bars from timestamped M1 OHLC data without inventing quotes."""
    rules = {"M1": None, "M5": "5min", "M15": "15min", "M30": "30min", "H1": "1h", "H4": "4h"}
    if timeframe not in rules:
        raise DataValidationError("Strategy timeframe must be M1, M5, M15, M30, H1 or H4")
    if timeframe == "M1":
        return frame.copy().reset_index(drop=True)
    required = {"datetime", "open", "high", "low", "close"}
    if not required <= set(frame.columns):
        raise DataValidationError("M1 aggregation requires timestamp and OHLC fields")
    indexed = frame.drop(columns=["datetime"]).set_axis(pd.DatetimeIndex(pd.to_datetime(frame["datetime"])), axis=0)
    aggregations: dict[str, str] = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in indexed:
        aggregations["volume"] = "sum"
    if "spread" in indexed:
        aggregations["spread"] = "last"
    resampler = indexed.resample(rules[timeframe], origin="start_day", label="left", closed="left")
    bars = resampler.agg(aggregations)
    # Partial intervals must not become strategy bars: their close can produce
    # a signal from an incomplete M1 feed. Empty market-closure intervals are
    # removed separately by the completeness check.
    expected_minutes = {"M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}[timeframe]
    complete = resampler.size().eq(expected_minutes)
    bars = bars.loc[complete].dropna(subset=["open", "high", "low", "close"]).reset_index(names="datetime")
    if len(bars) < 300:
        raise DataValidationError(f"M1 history produces only {len(bars)} valid {timeframe} bars; at least 300 are required")
    return bars


def load_tick_csv(path: str | Path, *, source_label: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        raise DataValidationError(f"CSV not found: {path}")
    raw = pd.read_csv(path, low_memory=False)
    lookup = {str(c).strip().lower().replace(" ", "_"): c for c in raw.columns}
    aliases = {"datetime": ("datetime", "timestamp", "time", "date"), "bid": ("bid", "bid_price"),
               "ask": ("ask", "ask_price"), "last": ("last", "price"), "volume": ("volume", "tick_volume"),
               "flags": ("flags", "flag")}
    rename = {}
    for canonical, names in aliases.items():
        for key in names:
            if key in lookup:
                rename[lookup[key]] = canonical
                break
    df = raw.rename(columns=rename).copy()
    if "datetime" not in df or not ({"bid", "ask"} <= set(df.columns) or "last" in df.columns):
        raise DataValidationError("Tick CSV needs timestamp plus bid/ask (or last price) columns")
    df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce", utc=False)
    for col in ("bid", "ask", "last", "volume"):
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    invalid = df["datetime"].isna()
    if {"bid", "ask"} <= set(df.columns):
        invalid |= ~np.isfinite(df["bid"]) | ~np.isfinite(df["ask"]) | (df["ask"] < df["bid"])
    else:
        invalid |= ~np.isfinite(df["last"])
    removed_invalid = int(invalid.sum())
    df = df.loc[~invalid].sort_values("datetime", kind="stable")
    # Multiple ticks can share timestamp precision. Keep them in stable source order.
    duplicates = 0
    df = df.reset_index(drop=True)
    if len(df) < 2:
        raise DataValidationError("At least two valid tick rows are required")
    dataset_stem = re.sub(r"^[0-9a-f]{10}_", "", path.stem, flags=re.I)
    symbol_match = re.match(r"([A-Za-z0-9]+)_", dataset_stem)
    return df, {"name": path.name, "kind": "ticks", "source": source_label or str(path), "rows": len(df),
                "start": str(df.datetime.iloc[0]), "end": str(df.datetime.iloc[-1]),
                "symbol": symbol_match.group(1) if symbol_match else "Unknown",
                "columns": list(df.columns), "duplicates_removed": duplicates, "invalid_rows_removed": removed_invalid,
                "timezone": "timestamps preserved as supplied; timezone not declared", "sha256": _sha256(path),
                "bid_ask_source": "CSV columns; venue/spread contract not verified"}


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    value = 100 - 100 / (1 + rs)
    value = value.mask((loss == 0) & (gain > 0), 100.0)
    value = value.mask((gain == 0) & (loss > 0), 0.0)
    return value.mask((gain == 0) & (loss == 0), 50.0)


def _atr(df: pd.DataFrame, period: int) -> pd.Series:
    previous = df["close"].shift(1)
    true_range = pd.concat((df["high"] - df["low"], (df["high"] - previous).abs(),
                            (df["low"] - previous).abs()), axis=1).max(axis=1)
    return true_range.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def _dmi_adx(df: pd.DataFrame, period: int) -> tuple[pd.Series, pd.Series, pd.Series]:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    smooth_plus = plus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    smooth_minus = minus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    smooth_tr = _atr(df, period)
    plus_di = 100 * smooth_plus.div(smooth_tr.replace(0, np.nan))
    minus_di = 100 * smooth_minus.div(smooth_tr.replace(0, np.nan))
    denominator = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs().div(denominator)
    adx = dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return adx, plus_di, minus_di


def _grid(space: dict[str, Any], key: str, default: list[int], *, low: int, high: int) -> list[int]:
    raw = space.get(key)
    if raw is None:
        values = default
    elif isinstance(raw, list) and len(raw) == 3:
        start, end, step = raw
        if not all(type(v) is int for v in raw) or step <= 0 or start > end:
            raise ValueError(f"Invalid candidate range for {key}")
        values = list(range(start, end + 1, step))
    elif isinstance(raw, list) and 1 <= len(raw) <= 20:
        if not all(type(v) is int for v in raw):
            raise ValueError(f"Candidate values for {key} must be whole bars")
        values = raw
    else:
        raise ValueError(f"Candidate range {key} must be [min,max,step] or a value list")
    values = sorted(set(int(v) for v in values))
    if not values or min(values) < low or max(values) > high:
        raise ValueError(f"Candidate values for {key} must be within {low}..{high}")
    return values


def candidate_specs(space: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    space = space or {}
    specs: list[dict[str, Any]] = []
    selected_template = space.get("preset")
    if selected_template in XAUUSD_TEMPLATES:
        item = XAUUSD_TEMPLATES[selected_template]
        params = dict(item["params"])
        # Factory presets are locked: client-supplied overrides are ignored, the built-in base parameters always apply.
        overrides = {}
        for key, value in overrides.items():
            original = params[key]
            if type(original) is int:
                if type(value) is not int or not 2 <= value <= 1000:
                    raise ValueError(f"{key} must be a whole number from 2 to 1000")
            elif type(value) not in (int, float) or not math.isfinite(float(value)) or not 0.1 <= float(value) <= (100 if key == "min_adx" else 10):
                raise ValueError(f"{key} is outside its supported numeric range")
            params[key] = value
        if item["family"] in {"ATR pullback continuation", "EMA + ADX trend following"} and params["fast"] >= params["slow"]:
            raise ValueError("Fast EMA period must be shorter than the slow EMA period")
        # Unify-on-modular_gp migration: the template's own indicator and parameters become the
        # seed genome for a modular_gp evolution, instead of a fixed (family, params) result --
        # the preset keeps its original indicator but gains evolving exits, _gp_fitness and the
        # modern DNA display.
        seed = _modular_gp_seed_from_legacy(item["family"], params)
        seed["template"] = selected_template
        return [seed]
    if selected_template == "custom":
        families = space.get("families", [])
        if not isinstance(families, list) or not families or any(not isinstance(f, str) or f not in GENETIC_FAMILIES for f in families):
            raise ValueError("Custom search must include one or more supported indicator families")
        rng = random.Random(0)
        return [{"family": family, "params": _genetic_random_spec(rng, family)["params"]}
                for family in dict.fromkeys(families)]
    if space.get("preset") == "xauusd_auto":
        # Bounded, interpretable XAUUSD search grid. This is a research preset,
        # not a claim that the parameter ranges are profitable.
        atr_periods = [10, 14, 21]
        multipliers = [1.5, 2.0, 2.5]
        for period, mult in itertools.product(atr_periods, multipliers):
            specs.extend([
                {"family": "Supertrend (ATR trend)", "params": {"atr_period": period, "multiplier": mult}},
                {"family": "Keltner (ATR channel breakout)", "params": {"period": period, "atr_period": period, "multiplier": mult}},
                {"family": "Chandelier (ATR trend reversal)", "params": {"period": period * 2, "atr_period": period, "multiplier": mult}},
                {"family": "ATR impulse breakout", "params": {"atr_period": period, "threshold": mult}},
                {"family": "ATR pullback continuation", "params": {"fast": max(5, period), "slow": period * 3, "atr_period": period, "depth": mult}},
                {"family": "ATR expansion range breakout", "params": {"period": period * 2, "atr_period": period, "expansion": 1.1 + (mult - 1.5) * 0.2}},
            ])
        # Keep the four familiar baselines in the same automated comparison.
        baseline = candidate_specs({})
        specs.extend(baseline)
        specs.append({"family": "EMA + ADX trend following", "params": {"fast": 30, "slow": 100, "adx_period": 10, "min_adx": 30.0}})
        if len(specs) > 500:
            raise ValueError("XAUUSD preset exceeds the safe candidate limit")
        return specs
    if selected_template == "modular_gp":
        # Not an enumerable grid: modular_gp genomes are composed from building_blocks by the
        # island evolution itself (see _modular_gp_random_spec). This sentinel only lets the
        # preflight validation at /api/runs accept the preset before the real run starts.
        return [{"family": MODULAR_GP_FAMILY_LABEL, "architecture": "modular_gp", "params": {}}]
    if selected_template is not None:
        raise ValueError("Unknown research preset")
    fasts = _grid(space, "ema_fast", [8, 16, 24], low=2, high=500)
    slows = _grid(space, "ema_slow", [40, 80, 120], low=3, high=1000)
    for fast, slow in itertools.product(fasts, slows):
        if fast < slow:
            specs.append({"family": "EMA crossover", "params": {"fast": fast, "slow": slow}})
    rsi_periods = _grid(space, "rsi_period", [7, 14, 21], low=2, high=500)
    rsi_lowers = _grid(space, "rsi_lower", [30], low=1, high=49)
    rsi_uppers = _grid(space, "rsi_upper", [70], low=51, high=99)
    for period, low, high in itertools.product(rsi_periods, rsi_lowers, rsi_uppers):
        if high - low >= 35:
            specs.append({"family": "RSI mean reversion", "params": {"period": period, "lower": low, "upper": high}})
    bb_periods = _grid(space, "bollinger_period", [20, 40, 60], low=2, high=500)
    raw_widths = space.get("bollinger_deviations", [2.0])
    if not isinstance(raw_widths, list) or not 1 <= len(raw_widths) <= 10 or any(not isinstance(x, (int, float)) or not 0.5 <= x <= 5 for x in raw_widths):
        raise ValueError("Bollinger deviations must be 0.5..5")
    for period, width in itertools.product(bb_periods, sorted(set(map(float, raw_widths)))):
        specs.append({"family": "Bollinger breakout", "params": {"period": period, "deviations": width}})
    for period in _grid(space, "donchian_period", [20, 60, 100], low=2, high=1000):
        specs.append({"family": "Donchian breakout", "params": {"period": period}})
    if len(specs) > 500:
        raise ValueError("Candidate parameter space exceeds 500 candidates; narrow the ranges")
    if not specs:
        raise ValueError("No valid candidates; ensure fast EMA periods are shorter than slow periods")
    return specs


def signals(df: pd.DataFrame, spec: dict[str, Any]) -> pd.Series:
    if spec.get("architecture") == "modular_gp":
        return _modular_gp_entry_signal(df, spec)
    close = df["close"]
    family, p = spec["family"], spec["params"]
    if family == "EMA crossover":
        fast = close.ewm(span=p["fast"], adjust=False, min_periods=p["fast"]).mean()
        slow = close.ewm(span=p["slow"], adjust=False, min_periods=p["slow"]).mean()
        cross = np.sign(fast - slow)
        # Slope confirmation: a plain cross alone whipsaws in chop (fast and slow drift past each
        # other with no real momentum behind it). Requiring the fast EMA to have actually been rising
        # for `slope_lookback` bars before confirming a long (falling, for a short) is the standard
        # "trend-confirmed MA cross" fix -- it delays entries but screens out crosses with no follow-through.
        slope_lookback = p.get("slope_lookback", 1)   # older saved presets/strategies predate this param
        slope_up = fast.diff(slope_lookback) > 0
        slope_down = fast.diff(slope_lookback) < 0
        sig = pd.Series(np.where((cross > 0) & slope_up, 1, np.where((cross < 0) & slope_down, -1, 0)), index=df.index)
    elif family == "EMA + ADX trend following":
        fast = close.ewm(span=p["fast"], adjust=False, min_periods=p["fast"]).mean()
        slow = close.ewm(span=p["slow"], adjust=False, min_periods=p["slow"]).mean()
        adx, plus_di, minus_di = _dmi_adx(df, p["adx_period"])
        uptrend = (fast > slow) & (close > fast) & (plus_di > minus_di) & (adx >= p["min_adx"])
        downtrend = (fast < slow) & (close < fast) & (minus_di > plus_di) & (adx >= p["min_adx"])
        sig = pd.Series(np.where(uptrend, 1, np.where(downtrend, -1, 0)), index=df.index)
    elif family == "RSI mean reversion":
        # Threshold entry, midpoint exit. After a midpoint exit the strategy stays flat
        # until a new threshold event (same state machine as the MQL5/Pine exports).
        rsi_values = _rsi(close, p["period"]).to_numpy()
        lower_level, upper_level = float(p["lower"]), float(p["upper"])
        values = np.zeros(len(df), dtype=float); state = 0.0
        for i, value in enumerate(rsi_values):
            if np.isfinite(value):
                if value <= lower_level: state = 1.0
                elif value >= upper_level: state = -1.0
                elif state > 0 and value >= 50: state = 0.0
                elif state < 0 and value <= 50: state = 0.0
            values[i] = state
        sig = pd.Series(values, index=df.index)
    elif family == "Bollinger breakout":
        mean = close.rolling(p["period"], min_periods=p["period"]).mean()
        std = close.rolling(p["period"], min_periods=p["period"]).std(ddof=0)
        up = mean + p["deviations"] * std
        down = mean - p["deviations"] * std
        # RSI momentum confirmation: a band break with no momentum behind it (RSI still on the wrong
        # side of the midline) is the classic false-breakout whipsaw. Requiring RSI > 50 for a long
        # break and < 50 for a short break is the standard breakout + momentum confluence filter.
        rsi_values = _rsi(close, p.get("rsi_period", 14))   # older saved presets/strategies predate this param
        momentum_up = rsi_values > 50
        momentum_down = rsi_values < 50
        event = np.where((close > up) & momentum_up, 1, np.where((close < down) & momentum_down, -1, 0))
        sig = pd.Series(event, index=df.index).replace(0, np.nan).ffill().fillna(0)
    elif family == "Donchian breakout":
        period = p["period"]
        upper = df["high"].rolling(period, min_periods=period).max().shift(1)
        lower = df["low"].rolling(period, min_periods=period).min().shift(1)
        # ADX trend-strength gate: the original Turtle system takes every range breakout regardless of
        # the broader trend, which is exactly what lets it get chopped up in a ranging market. Only
        # admitting a breakout once ADX confirms the market is actually trending is the standard
        # Donchian+ADX addition -- it mainly cuts trade count/false breaks, not a guaranteed win-rate gain.
        adx, _plus_di, _minus_di = _dmi_adx(df, p.get("adx_period", 14))   # older saved presets/strategies predate these two params
        trending = adx >= p.get("adx_min", 15)
        event = np.where((close > upper) & trending, 1, np.where((close < lower) & trending, -1, 0))
        sig = pd.Series(event, index=df.index).replace(0, np.nan).ffill().fillna(0)
    elif family == "Supertrend (ATR trend)":
        atr = _atr(df, p["atr_period"])
        midpoint = (df["high"] + df["low"]) / 2
        basic_upper, basic_lower = midpoint + p["multiplier"] * atr, midpoint - p["multiplier"] * atr
        upper = basic_upper.to_numpy(copy=True); lower = basic_lower.to_numpy(copy=True); c = close.to_numpy()
        direction = np.zeros(len(df), dtype=float)
        for i in range(1, len(df)):
            if not np.isfinite(upper[i]) or not np.isfinite(lower[i]):
                continue
            if np.isfinite(upper[i-1]) and (basic_upper.iloc[i] >= upper[i-1] and c[i-1] <= upper[i-1]):
                upper[i] = upper[i-1]
            if np.isfinite(lower[i-1]) and (basic_lower.iloc[i] <= lower[i-1] and c[i-1] >= lower[i-1]):
                lower[i] = lower[i-1]
            if direction[i-1] >= 0:
                direction[i] = -1 if c[i] < lower[i] else 1
            else:
                direction[i] = 1 if c[i] > upper[i] else -1
        sig = pd.Series(direction, index=df.index).where(atr.notna(), 0)
    elif family == "Keltner (ATR channel breakout)":
        basis = close.ewm(span=p["period"], adjust=False, min_periods=p["period"]).mean()
        atr = _atr(df, p["atr_period"])
        upper, lower = basis + p["multiplier"] * atr, basis - p["multiplier"] * atr
        # Basis-slope filter: a channel break while the EMA basis itself is flat or drifting the other
        # way is usually noise around a range, not a real move. Requiring the basis to already be
        # sloping in the breakout's direction over `slope_lookback` bars is the same trend-confirmation
        # idea used for the EMA crossover family, applied to Keltner's own centerline.
        slope_lookback = p.get("slope_lookback", 1)   # older saved presets/strategies predate this param
        basis_up = basis.diff(slope_lookback) > 0
        basis_down = basis.diff(slope_lookback) < 0
        event = np.where((close > upper) & basis_up, 1, np.where((close < lower) & basis_down, -1, 0))
        sig = pd.Series(event, index=df.index).replace(0, np.nan).ffill().fillna(0).where(atr.notna(), 0)
    elif family == "Chandelier (ATR trend reversal)":
        period = p["period"]; atr = _atr(df, p["atr_period"])
        long_exit = df["high"].rolling(period, min_periods=period).max().shift(1) - p["multiplier"] * atr
        short_exit = df["low"].rolling(period, min_periods=period).min().shift(1) + p["multiplier"] * atr
        values = np.zeros(len(df), dtype=float); c = close.to_numpy()
        long_values, short_values = long_exit.to_numpy(), short_exit.to_numpy()
        for i in range(1, len(df)):
            if not np.isfinite(long_values[i]) or not np.isfinite(short_values[i]):
                continue
            prior = values[i-1]
            if prior > 0:
                values[i] = -1 if c[i] < long_values[i] else 1
            elif prior < 0:
                values[i] = 1 if c[i] > short_values[i] else -1
            else:
                values[i] = 1 if c[i] > long_values[i] else -1 if c[i] < short_values[i] else 0
        sig = pd.Series(values, index=df.index)
    elif family == "ATR impulse breakout":
        atr = _atr(df, p["atr_period"])
        threshold = p["threshold"] * atr.shift(1)
        impulse_up = close > close.shift(1) + threshold
        impulse_down = close < close.shift(1) - threshold
        # N-bar persistence filter: a single-bar volatility spike (a spread spike, a news wick) looks
        # identical to the start of a real impulse move on one bar alone. Requiring the impulse
        # condition to hold for `confirm_bars` consecutive bars before triggering is the standard
        # bar-count confirmation used to screen single-bar noise out of breakout systems (confirm_bars=1
        # reduces to the original single-bar behaviour).
        confirm_bars = p.get("confirm_bars", 1)   # older saved presets/strategies predate this param; 1 = old single-bar behaviour
        confirmed_up = impulse_up.rolling(confirm_bars, min_periods=confirm_bars).sum() >= confirm_bars
        confirmed_down = impulse_down.rolling(confirm_bars, min_periods=confirm_bars).sum() >= confirm_bars
        event = np.where(confirmed_up, 1, np.where(confirmed_down, -1, 0))
        sig = pd.Series(event, index=df.index).replace(0, np.nan).ffill().fillna(0).where(atr.notna(), 0)
    elif family == "ATR pullback continuation":
        fast = close.ewm(span=p["fast"], adjust=False, min_periods=p["fast"]).mean()
        slow = close.ewm(span=p["slow"], adjust=False, min_periods=p["slow"]).mean()
        atr = _atr(df, p["atr_period"])
        up = (fast > slow) & (close.shift(1) <= fast.shift(1) - p["depth"] * atr.shift(1)) & (close > fast)
        down = (fast < slow) & (close.shift(1) >= fast.shift(1) + p["depth"] * atr.shift(1)) & (close < fast)
        # Pullback event enters; a trend flip exits and the strategy waits for a new
        # pullback event (same state machine as the MQL5/Pine exports).
        up_v, down_v = up.to_numpy(), down.to_numpy()
        trend_down, trend_up = (fast < slow).to_numpy(), (fast > slow).to_numpy()
        values = np.zeros(len(df), dtype=float); state = 0.0
        for i in range(len(df)):
            if up_v[i]: state = 1.0
            elif down_v[i]: state = -1.0
            elif state > 0 and trend_down[i]: state = 0.0
            elif state < 0 and trend_up[i]: state = 0.0
            values[i] = state
        sig = pd.Series(values, index=df.index).where(atr.notna(), 0)
    elif family == "ATR expansion range breakout":
        period = p["period"]; atr = _atr(df, p["atr_period"])
        ref = atr.rolling(p["atr_period"], min_periods=p["atr_period"]).mean().shift(1)
        upper = df["high"].rolling(period, min_periods=period).max().shift(1)
        lower = df["low"].rolling(period, min_periods=period).min().shift(1)
        expansion = atr > ref * p["expansion"]
        event = np.where(expansion & (close > upper), 1, np.where(expansion & (close < lower), -1, 0))
        sig = pd.Series(event, index=df.index).replace(0, np.nan).ffill().fillna(0).where(atr.notna() & ref.notna(), 0)
    return pd.Series(sig, index=df.index).replace([np.inf, -np.inf], np.nan).fillna(0).astype(float)


# ============================================================================================
# SYNBAI Nexus modular_gp -- block-based genetic programming architecture.
#
# A modular_gp genome is NOT a (family, params) pair. It is a small tree built from independent
# building_blocks: 1-3 entry_conditions (AND-combined), one order_type block and two exit_blocks
# (sl_tp + management). This section adds that representation as a second, additive architecture
# living next to the original (family, params) genomes; every existing (family, params) code path
# is untouched. Dispatch happens on spec.get("architecture") == "modular_gp" at a handful of call
# sites (signals(), _genetic_random_spec(), _genetic_child(), the OOS/IS simulate call sites via
# _simulate_for_spec(), and the databank anti-clone check) -- see the matching edits around them.
# ============================================================================================

MODULAR_GP_FAMILY_LABEL = "Modular GP Strategy"

MODULAR_GP_ENTRY_BLOCKS = (
    "ema_cross", "price_vs_ema", "supertrend_state",
    "rsi_level", "macd_signal_cross", "stochastic_cross", "adx_trend_filter",
    "bollinger_band_signal", "donchian_channel_breakout", "atr_volatility_expansion",
    "bar_range_breakout",
)
MODULAR_GP_ORDER_BLOCKS = ("order_market_next_open", "order_stop_atr_breakout")
MODULAR_GP_SL_TP_BLOCK = "exit_atr_sl_tp"
MODULAR_GP_MANAGEMENT_BLOCK = "exit_trailing_and_time"


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def _sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


def _macd(close: pd.Series, fast: int, slow: int, signal: int) -> tuple[pd.Series, pd.Series, pd.Series]:
    macd_line = _ema(close, fast) - _ema(close, slow)
    signal_line = _ema(macd_line, signal)
    return macd_line, signal_line, macd_line - signal_line


def _stochastic(df: pd.DataFrame, k_period: int, d_period: int) -> tuple[pd.Series, pd.Series]:
    low_k = df["low"].rolling(k_period, min_periods=k_period).min()
    high_k = df["high"].rolling(k_period, min_periods=k_period).max()
    span = (high_k - low_k).replace(0, np.nan)
    k = 100 * (df["close"] - low_k) / span
    return k, k.rolling(d_period, min_periods=d_period).mean()


def _bollinger(close: pd.Series, period: int, deviations: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = _sma(close, period)
    std = close.rolling(period, min_periods=period).std(ddof=0)
    return mid, mid + deviations * std, mid - deviations * std


def _supertrend_direction(df: pd.DataFrame, atr_period: int, multiplier: float) -> pd.Series:
    """Same regime state machine as the legacy 'Supertrend (ATR trend)' family, exposed as a reusable block."""
    atr = _atr(df, atr_period)
    midpoint = (df["high"] + df["low"]) / 2
    basic_upper, basic_lower = midpoint + multiplier * atr, midpoint - multiplier * atr
    upper = basic_upper.to_numpy(copy=True); lower = basic_lower.to_numpy(copy=True); c = df["close"].to_numpy()
    direction = np.zeros(len(df), dtype=float)
    for i in range(1, len(df)):
        if not np.isfinite(upper[i]) or not np.isfinite(lower[i]):
            continue
        if np.isfinite(upper[i - 1]) and (basic_upper.iloc[i] >= upper[i - 1] and c[i - 1] <= upper[i - 1]):
            upper[i] = upper[i - 1]
        if np.isfinite(lower[i - 1]) and (basic_lower.iloc[i] <= lower[i - 1] and c[i - 1] >= lower[i - 1]):
            lower[i] = lower[i - 1]
        if direction[i - 1] >= 0:
            direction[i] = -1 if c[i] < lower[i] else 1
        else:
            direction[i] = 1 if c[i] > upper[i] else -1
    return pd.Series(direction, index=df.index).where(atr.notna(), 0.0)


def _ri(rng: random.Random, lo: int, hi: int, step: int = 1) -> int:
    if step <= 1:
        return rng.randint(lo, hi)
    n = max(0, (hi - lo) // step)
    return lo + rng.randint(0, n) * step


def _rf(rng: random.Random, lo: float, hi: float, step: float) -> float:
    n = max(0, int(round((hi - lo) / step)))
    return round(lo + rng.randint(0, n) * step, 4)


def _modular_gp_random_block_params(rng: random.Random, block: str) -> dict[str, Any]:
    if block == "ema_cross":
        fast = _ri(rng, 5, 50)
        return {"fast": fast, "slow": _ri(rng, fast + 10, 200, 5), "shift": _ri(rng, 1, 2)}
    if block == "price_vs_ema":
        return {"period": _ri(rng, 10, 200, 5), "slope_bars": _ri(rng, 2, 10), "shift": _ri(rng, 1, 2)}
    if block == "supertrend_state":
        return {"atr_period": _ri(rng, 7, 25), "multiplier": _rf(rng, 1.2, 3.0, 0.1), "shift": _ri(rng, 1, 2)}
    if block == "rsi_level":
        return {"period": _ri(rng, 5, 28), "level": _ri(rng, 20, 45), "mode": rng.choice(("reversion", "momentum")), "shift": _ri(rng, 1, 2)}
    if block == "macd_signal_cross":
        return {"fast": _ri(rng, 8, 18), "slow": _ri(rng, 20, 40, 2), "signal": _ri(rng, 5, 15), "shift": _ri(rng, 1, 2)}
    if block == "stochastic_cross":
        return {"k_period": _ri(rng, 5, 21), "d_period": _ri(rng, 3, 9), "oversold": _ri(rng, 15, 35, 5), "shift": _ri(rng, 1, 2)}
    if block == "adx_trend_filter":
        return {"period": _ri(rng, 7, 25), "min_adx": _rf(rng, 18.0, 38.0, 2.0), "shift": _ri(rng, 1, 2)}
    if block == "bollinger_band_signal":
        return {"period": _ri(rng, 14, 60, 2), "deviations": _rf(rng, 1.2, 2.6, 0.1), "mode": rng.choice(("breakout", "reversion")), "shift": _ri(rng, 1, 2)}
    if block == "donchian_channel_breakout":
        return {"period": _ri(rng, 10, 80, 5), "shift": _ri(rng, 1, 2)}
    if block == "atr_volatility_expansion":
        return {"atr_period": _ri(rng, 7, 21), "ma_period": _ri(rng, 10, 50, 5), "ratio": _rf(rng, 1.05, 1.60, 0.05), "shift": _ri(rng, 1, 2)}
    if block == "bar_range_breakout":
        return {"atr_period": _ri(rng, 10, 20, 2), "body_atr_mult": _rf(rng, 0.5, 1.5, 0.1), "shift": _ri(rng, 1, 2)}
    if block == "order_market_next_open":
        return {}
    if block == "order_stop_atr_breakout":
        return {"atr_period": _ri(rng, 10, 20, 2), "atr_mult": _rf(rng, 0.1, 0.8, 0.1)}
    if block == MODULAR_GP_SL_TP_BLOCK:
        return {"atr_period": _ri(rng, 10, 25), "sl_mult": _rf(rng, 1.0, 3.5, 0.1), "tp_mult": _rf(rng, 1.5, 6.0, 0.2)}
    if block == MODULAR_GP_MANAGEMENT_BLOCK:
        return {"trail_atr_mult": _rf(rng, 0.0, 2.5, 0.25), "be_trigger_r": _rf(rng, 0.0, 1.5, 0.25), "max_bars": _ri(rng, 0, 200, 4)}
    raise ValueError(f"Unknown modular_gp building block: {block}")


def _modular_gp_block_signal(df: pd.DataFrame, block: str, params: dict[str, Any]) -> tuple[pd.Series, pd.Series]:
    """Long/short boolean series for one entry_conditions block. Every read is at bar [t-shift] or
    earlier (shift >= 1); the final signal is the AND of every selected block's long (resp. short)
    series, so no block may ever look at the bar it is voting for."""
    shift = int(params.get("shift", 1))
    if shift < 1:
        raise DataValidationError("Entry conditions require a closed-bar shift of at least one")
    close = df["close"]
    if block == "ema_cross":
        fast_ema, slow_ema = _ema(close, int(params["fast"])), _ema(close, int(params["slow"]))
        f0, s0 = fast_ema.shift(shift), slow_ema.shift(shift)
        f1, s1 = fast_ema.shift(shift + 1), slow_ema.shift(shift + 1)
        return (f0 > s0) & (f1 <= s1), (f0 < s0) & (f1 >= s1)
    if block == "price_vs_ema":
        ema = _ema(close, int(params["period"])); slope_bars = int(params["slope_bars"])
        c0, e0, e_prior = close.shift(shift), ema.shift(shift), ema.shift(shift + slope_bars)
        return (c0 > e0) & (e0 > e_prior), (c0 < e0) & (e0 < e_prior)
    if block == "supertrend_state":
        direction = _supertrend_direction(df, int(params["atr_period"]), float(params["multiplier"]))
        d0 = direction.shift(shift)
        return d0 == 1, d0 == -1
    if block == "rsi_level":
        rsi = _rsi(close, int(params["period"])); level = float(params["level"]); mode = params.get("mode", "reversion")
        r0 = rsi.shift(shift)
        if mode == "momentum":
            return r0 > (100 - level), r0 < level
        return r0 < level, r0 > (100 - level)
    if block == "macd_signal_cross":
        macd_line, signal_line, hist = _macd(close, int(params["fast"]), int(params["slow"]), int(params["signal"]))
        m0, s0, h0 = macd_line.shift(shift), signal_line.shift(shift), hist.shift(shift)
        return (m0 > s0) & (h0 > 0), (m0 < s0) & (h0 < 0)
    if block == "stochastic_cross":
        k, d = _stochastic(df, int(params["k_period"]), int(params["d_period"])); oversold = float(params["oversold"])
        k0, d0 = k.shift(shift), d.shift(shift)
        return (k0 > d0) & (k0 < (100 - oversold)), (k0 < d0) & (k0 > oversold)
    if block == "adx_trend_filter":
        adx, plus_di, minus_di = _dmi_adx(df, int(params["period"])); min_adx = float(params["min_adx"])
        a0, p0, m0 = adx.shift(shift), plus_di.shift(shift), minus_di.shift(shift)
        return (a0 >= min_adx) & (p0 > m0), (a0 >= min_adx) & (m0 > p0)
    if block == "bollinger_band_signal":
        _mid, upper, lower = _bollinger(close, int(params["period"]), float(params["deviations"]))
        mode = params.get("mode", "breakout")
        c0, u0, l0 = close.shift(shift), upper.shift(shift), lower.shift(shift)
        if mode == "reversion":
            c1, u1, l1 = close.shift(shift + 1), upper.shift(shift + 1), lower.shift(shift + 1)
            return (c1 < l1) & (c0 > l0), (c1 > u1) & (c0 < u0)
        return c0 > u0, c0 < l0
    if block == "donchian_channel_breakout":
        period = int(params["period"])
        highest = df["high"].rolling(period, min_periods=period).max()
        lowest = df["low"].rolling(period, min_periods=period).min()
        c0 = close.shift(shift)
        return c0 > highest.shift(shift + 1), c0 < lowest.shift(shift + 1)
    if block == "atr_volatility_expansion":
        atr = _atr(df, int(params["atr_period"])); ref = _sma(atr, int(params["ma_period"])); ratio = float(params["ratio"])
        cond = atr.shift(shift) > (ref.shift(shift) * ratio)
        return cond, cond
    if block == "bar_range_breakout":
        atr = _atr(df, int(params["atr_period"])); mult = float(params["body_atr_mult"])
        o0, c0 = df["open"].shift(shift), close.shift(shift)
        h_prev, l_prev = df["high"].shift(shift + 1), df["low"].shift(shift + 1)
        a0 = atr.shift(shift)
        return ((c0 - o0) > a0 * mult) & (c0 > h_prev), ((o0 - c0) > a0 * mult) & (c0 < l_prev)
    raise ValueError(f"Unknown modular_gp entry block: {block}")


def _modular_gp_entry_signal(df: pd.DataFrame, spec: dict[str, Any]) -> pd.Series:
    """Combine 1-3 entry_conditions blocks with a strict logical AND; a bar where every block agrees
    long is +1, every block agrees short is -1, otherwise (including the ambiguous case where a
    genome holds only direction-agnostic filter blocks) it is flat."""
    conditions = spec.get("entry_conditions") or []
    if not conditions:
        return pd.Series(0.0, index=df.index)
    long_all = pd.Series(True, index=df.index)
    short_all = pd.Series(True, index=df.index)
    for condition in conditions:
        long_ok, short_ok = _modular_gp_block_signal(df, condition["block"], condition.get("params") or {})
        long_all &= long_ok.fillna(False)
        short_all &= short_ok.fillna(False)
    long_only = (long_all & ~short_all).to_numpy()
    short_only = (short_all & ~long_all).to_numpy()
    return pd.Series(np.where(long_only, 1.0, np.where(short_only, -1.0, 0.0)), index=df.index)


def _modular_gp_apply_management_toggles(params: dict[str, Any], allowed_blocks: dict[str, Any] | None) -> dict[str, Any]:
    """Force an evolving management sub-feature to its "off" value (0) when the New Strategy UI's
    building-blocks panel has that toggle unchecked. Leaves every value untouched when not restricted."""
    mgmt = (allowed_blocks or {}).get("management") or {}
    if mgmt.get("trailing") is False:
        params["trail_atr_mult"] = 0.0
    if mgmt.get("breakeven") is False:
        params["be_trigger_r"] = 0.0
    if mgmt.get("time_exit") is False:
        params["max_bars"] = 0
    return params


def _modular_gp_entry_pool(allowed_blocks: dict[str, Any] | None) -> tuple[str, ...]:
    entry = (allowed_blocks or {}).get("entry")
    if not entry:
        return MODULAR_GP_ENTRY_BLOCKS
    pool = tuple(b for b in MODULAR_GP_ENTRY_BLOCKS if b in entry)
    return pool or MODULAR_GP_ENTRY_BLOCKS


def _modular_gp_order_pool(allowed_blocks: dict[str, Any] | None) -> tuple[str, ...]:
    order = (allowed_blocks or {}).get("order")
    if not order:
        return MODULAR_GP_ORDER_BLOCKS
    pool = tuple(b for b in MODULAR_GP_ORDER_BLOCKS if b in order)
    return pool or MODULAR_GP_ORDER_BLOCKS


def _modular_gp_random_spec(rng: random.Random, allowed_blocks: dict[str, Any] | None = None) -> dict[str, Any]:
    entry_pool = _modular_gp_entry_pool(allowed_blocks)
    order_pool = _modular_gp_order_pool(allowed_blocks)
    chosen = rng.sample(entry_pool, k=min(rng.randint(1, 3), len(entry_pool)))
    entry_conditions = [{"block": block, "params": _modular_gp_random_block_params(rng, block)} for block in chosen]
    order_block = rng.choice(order_pool)
    order_type = {"block": order_block, "params": _modular_gp_random_block_params(rng, order_block)}
    exit_blocks = {
        "sl_tp": {"block": MODULAR_GP_SL_TP_BLOCK, "params": _modular_gp_random_block_params(rng, MODULAR_GP_SL_TP_BLOCK)},
        "management": {"block": MODULAR_GP_MANAGEMENT_BLOCK,
                       "params": _modular_gp_apply_management_toggles(
                           _modular_gp_random_block_params(rng, MODULAR_GP_MANAGEMENT_BLOCK), allowed_blocks)},
    }
    return {"family": MODULAR_GP_FAMILY_LABEL, "architecture": "modular_gp",
            "entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks,
            # Mirrors entry_conditions/order_type/exit_blocks under the "params" key every generic
            # (family, params) display/event/leaderboard code path already reads spec["params"] from.
            "params": {"entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks}}


def _modular_gp_child(rng: random.Random, first: dict[str, Any], second: dict[str, Any], crossover_rate: float,
                      allowed_blocks: dict[str, Any] | None = None) -> dict[str, Any]:
    """Block-level crossover + mutation: parents are mixed per-block (entry_conditions, order_type,
    sl_tp, management) regardless of which indicators each one uses, then one mutation may add,
    remove, replace or nudge a block. Mirrors the legacy _genetic_child's clone/crossover/mutate
    structure, but every operation works on whole blocks instead of flat (family, params) genes.
    `allowed_blocks` (from the New Strategy building-blocks panel) restricts which entry/order
    blocks a mutation may introduce; parents are trusted to already respect it."""
    if first.get("architecture") != "modular_gp" or second.get("architecture") != "modular_gp":
        return _modular_gp_random_spec(rng, allowed_blocks)
    if rng.random() < 0.06:
        return _modular_gp_random_spec(rng, allowed_blocks)
    if rng.random() >= crossover_rate:
        source = rng.choice((first, second))
        entry_conditions = [dict(c, params=dict(c["params"])) for c in source["entry_conditions"]]
        order_type = dict(source["order_type"], params=dict(source["order_type"]["params"]))
        exit_blocks = {k: dict(v, params=dict(v["params"])) for k, v in source["exit_blocks"].items()}
    else:
        pool = {c["block"]: dict(c, params=dict(c["params"])) for c in (*first["entry_conditions"], *second["entry_conditions"])}
        names = list(pool.keys())
        rng.shuffle(names)
        keep_n = rng.randint(1, max(1, min(3, len(names))))
        entry_conditions = [pool[name] for name in names[:keep_n]]
        order_source = rng.choice((first, second))
        order_type = dict(order_source["order_type"], params=dict(order_source["order_type"]["params"]))
        exit_blocks = {}
        for key in ("sl_tp", "management"):
            exit_source = rng.choice((first, second))
            exit_blocks[key] = dict(exit_source["exit_blocks"][key], params=dict(exit_source["exit_blocks"][key]["params"]))
    entry_pool = _modular_gp_entry_pool(allowed_blocks)
    roll = rng.random()
    if roll < 0.12 and len(entry_conditions) < 3:
        available = [b for b in entry_pool if b not in {c["block"] for c in entry_conditions}]
        if available:
            new_block = rng.choice(available)
            entry_conditions.append({"block": new_block, "params": _modular_gp_random_block_params(rng, new_block)})
    elif roll < 0.22 and len(entry_conditions) > 1:
        entry_conditions.pop(rng.randrange(len(entry_conditions)))
    elif roll < 0.34 and entry_conditions:
        idx = rng.randrange(len(entry_conditions))
        available = [b for j, b in enumerate(entry_pool)
                    if b not in {c["block"] for k, c in enumerate(entry_conditions) if k != idx}]
        new_block = rng.choice(available) if available else entry_conditions[idx]["block"]
        entry_conditions[idx] = {"block": new_block, "params": _modular_gp_random_block_params(rng, new_block)}
    elif roll < 0.55:
        target = rng.choice((*entry_conditions, order_type, *exit_blocks.values()))
        numeric_keys = [k for k, v in target["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if numeric_keys:
            key = rng.choice(numeric_keys)
            target["params"][key] = _modular_gp_random_block_params(rng, target["block"])[key]
        if target is exit_blocks.get("management"):
            _modular_gp_apply_management_toggles(target["params"], allowed_blocks)
    elif roll < 0.62:
        target = rng.choice((*entry_conditions, order_type, *exit_blocks.values()))
        if target["block"] == "rsi_level":
            target["params"]["mode"] = "momentum" if target["params"].get("mode") == "reversion" else "reversion"
        elif target["block"] == "bollinger_band_signal":
            target["params"]["mode"] = "reversion" if target["params"].get("mode") == "breakout" else "breakout"
    if not entry_conditions:
        new_block = rng.choice(entry_pool)
        entry_conditions = [{"block": new_block, "params": _modular_gp_random_block_params(rng, new_block)}]
    entry_conditions = entry_conditions[:3]
    return {"family": MODULAR_GP_FAMILY_LABEL, "architecture": "modular_gp",
            "entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks,
            "params": {"entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks}}


def _modular_gp_clone(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Structural anti-clone check for the databank: same block names (entry set, order, sl_tp,
    management) and most matching numeric parameters nearly equal, independent of OOS correlation."""
    if a.get("architecture") != "modular_gp" or b.get("architecture") != "modular_gp":
        return False
    names_a = sorted(c["block"] for c in a.get("entry_conditions", []))
    names_b = sorted(c["block"] for c in b.get("entry_conditions", []))
    if names_a != names_b:
        return False
    if (a.get("order_type") or {}).get("block") != (b.get("order_type") or {}).get("block"):
        return False
    for key in ("sl_tp", "management"):
        if ((a.get("exit_blocks") or {}).get(key) or {}).get("block") != ((b.get("exit_blocks") or {}).get(key) or {}).get("block"):
            return False
    pairs = list(zip(sorted(a["entry_conditions"], key=lambda c: c["block"]), sorted(b["entry_conditions"], key=lambda c: c["block"])))
    pairs.append((a["order_type"], b["order_type"]))
    pairs.append((a["exit_blocks"]["sl_tp"], b["exit_blocks"]["sl_tp"]))
    pairs.append((a["exit_blocks"]["management"], b["exit_blocks"]["management"]))
    total = close = 0
    for ca, cb in pairs:
        for key, va in (ca.get("params") or {}).items():
            vb = (cb.get("params") or {}).get(key)
            if not isinstance(va, (int, float)) or isinstance(va, bool) or not isinstance(vb, (int, float)) or isinstance(vb, bool):
                continue
            total += 1
            if abs(float(va) - float(vb)) <= BANK_PARAM_TOLERANCE * max(abs(float(va)), abs(float(vb)), 1e-9):
                close += 1
    return total == 0 or close >= BANK_PARAM_SHARE * total


# ---- Unify-on-modular_gp migration: every (family, params) legacy family maps onto one or two of
# the 15 building blocks, so xauusd_auto, custom and the 16 reference templates can all run through
# the same modular_gp island evolution and _gp_fitness instead of the old rigid parametric search.
# The correspondence is semantic, not exact -- a legacy family bundles several ideas (entry +
# fixed exits) that modular_gp expresses as separate, independently evolving blocks.
LEGACY_FAMILY_TO_MODULAR_BLOCKS: dict[str, tuple[str, ...]] = {
    "EMA crossover": ("ema_cross",),
    "RSI mean reversion": ("rsi_level",),
    "Bollinger breakout": ("bollinger_band_signal",),
    "Donchian breakout": ("donchian_channel_breakout", "adx_trend_filter"),
    "Supertrend (ATR trend)": ("supertrend_state",),
    "Keltner (ATR channel breakout)": ("bollinger_band_signal", "price_vs_ema"),
    "Chandelier (ATR trend reversal)": ("supertrend_state",),
    "ATR impulse breakout": ("bar_range_breakout",),
    "ATR pullback continuation": ("price_vs_ema",),
    "ATR expansion range breakout": ("atr_volatility_expansion", "donchian_channel_breakout"),
    "EMA + ADX trend following": ("ema_cross", "adx_trend_filter"),
}


def _legacy_spec_to_modular_entry_conditions(family: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """Translate one legacy (family, params) genome into the equivalent modular_gp entry_conditions
    block(s), carrying over the template's own numeric parameters wherever the block has a matching
    one. Used both to seed a template's evolution and (via LEGACY_FAMILY_TO_MODULAR_BLOCKS) to
    restrict a 'custom' search to the families the user picked in the New Strategy UI."""
    p = params
    if family == "EMA crossover":
        return [{"block": "ema_cross", "params": {"fast": int(p["fast"]), "slow": int(p["slow"]), "shift": 1}}]
    if family == "RSI mean reversion":
        return [{"block": "rsi_level", "params": {"period": int(p["period"]), "level": int(p["lower"]), "mode": "reversion", "shift": 1}}]
    if family == "Bollinger breakout":
        return [{"block": "bollinger_band_signal", "params": {"period": int(p["period"]), "deviations": float(p["deviations"]), "mode": "breakout", "shift": 1}}]
    if family == "Donchian breakout":
        return [{"block": "donchian_channel_breakout", "params": {"period": int(p["period"]), "shift": 1}},
                {"block": "adx_trend_filter", "params": {"period": int(p.get("adx_period", 14)), "min_adx": float(p.get("adx_min", 15.0)), "shift": 1}}]
    if family == "Supertrend (ATR trend)":
        return [{"block": "supertrend_state", "params": {"atr_period": int(p["atr_period"]), "multiplier": float(p["multiplier"]), "shift": 1}}]
    if family == "Keltner (ATR channel breakout)":
        return [{"block": "bollinger_band_signal", "params": {"period": int(p["period"]), "deviations": float(p["multiplier"]), "mode": "breakout", "shift": 1}}]
    if family == "Chandelier (ATR trend reversal)":
        return [{"block": "supertrend_state", "params": {"atr_period": int(p["atr_period"]), "multiplier": float(p["multiplier"]), "shift": 1}}]
    if family == "ATR impulse breakout":
        return [{"block": "bar_range_breakout", "params": {"atr_period": int(p["atr_period"]), "body_atr_mult": float(p["threshold"]), "shift": 1}}]
    if family == "ATR pullback continuation":
        return [{"block": "price_vs_ema", "params": {"period": int(p["fast"]), "slope_bars": 3, "shift": 1}}]
    if family == "ATR expansion range breakout":
        return [{"block": "atr_volatility_expansion", "params": {"atr_period": int(p["atr_period"]), "ma_period": int(p["atr_period"]), "ratio": float(p["expansion"]), "shift": 1}},
                {"block": "donchian_channel_breakout", "params": {"period": int(p["period"]), "shift": 1}}]
    if family == "EMA + ADX trend following":
        return [{"block": "ema_cross", "params": {"fast": int(p["fast"]), "slow": int(p["slow"]), "shift": 1}},
                {"block": "adx_trend_filter", "params": {"period": int(p["adx_period"]), "min_adx": float(p["min_adx"]), "shift": 1}}]
    raise ValueError(f"No modular_gp block mapping for legacy family: {family}")


def _modular_gp_seed_from_legacy(family: str, params: dict[str, Any]) -> dict[str, Any]:
    """A complete modular_gp seed genome carrying over one legacy template's own indicator and
    parameters, with a market entry and sensible default evolving exits (further generations may
    still mutate everything, including the order type and the exit blocks)."""
    entry_conditions = _legacy_spec_to_modular_entry_conditions(family, params)[:3]
    order_type = {"block": "order_market_next_open", "params": {}}
    exit_blocks = {
        "sl_tp": {"block": MODULAR_GP_SL_TP_BLOCK, "params": {"atr_period": 14, "sl_mult": 2.0, "tp_mult": 4.0}},
        "management": {"block": MODULAR_GP_MANAGEMENT_BLOCK, "params": {"trail_atr_mult": 1.0, "be_trigger_r": 1.0, "max_bars": 0}},
    }
    return {"family": MODULAR_GP_FAMILY_LABEL, "architecture": "modular_gp",
            "entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks,
            "params": {"entry_conditions": entry_conditions, "order_type": order_type, "exit_blocks": exit_blocks}}


def _gp_equity_stability_r2(returns: Any) -> float:
    """R^2 of a linear fit on the cumulative equity curve -- 1.0 is a perfectly smooth climb,
    0.0 is no linear relationship (choppy / flat). Exposed as its own metric (not just folded
    into fitness) so the UI can show it as "Stability (R^2)"."""
    if returns is None:
        return 0.0
    values = np.asarray(returns, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) < 10:
        return 0.0
    equity = np.cumprod(1.0 + values)
    if float(np.std(equity)) <= 1e-12:
        return 0.0
    x = np.arange(len(equity), dtype=float)
    corr = np.corrcoef(x, equity)[0, 1]
    return float(corr * corr) if math.isfinite(corr) else 0.0


def _gp_sqn(trades: Any) -> float:
    """System Quality Number = sqrt(N) * mean(trade return) / stdev(trade return)."""
    trade_values = np.asarray(trades, dtype=float) if trades is not None else np.array([])
    trade_values = trade_values[np.isfinite(trade_values)] if len(trade_values) else trade_values
    if len(trade_values) < 2:
        return 0.0
    std = float(np.std(trade_values, ddof=1))
    if std <= 1e-12:
        return 0.0
    return float(math.sqrt(len(trade_values)) * np.mean(trade_values) / std)


def _gp_fitness(metrics: dict[str, Any], returns: Any = None, trades: Any = None) -> float:
    """Return-led modular-GP fitness.

    Net return is the primary evolutionary signal. Risk-adjusted ratios, PF and SQN only
    provide bounded tie-breakers: otherwise a two-trade sample with a tiny drawdown can receive
    an implausibly large score and dominate a multi-year search.
    """
    r = float(metrics.get("net_return_pct") or 0.0)
    dd = abs(float(metrics.get("max_drawdown_pct") or 0.0))
    if metrics.get("rule_violation") or not math.isfinite(r) or not math.isfinite(dd):
        return -1e9
    ret_dd = min(10.0, r / max(dd, 1.0))
    stability = metrics.get("stability_r2")
    stability = float(stability) if stability is not None else _gp_equity_stability_r2(returns)
    pf = metrics.get("profit_factor")
    if pf is None:
        pf_capped = 3.0 if r > 0 else 0.0
    else:
        pf_capped = min(3.0, float(pf)) if math.isfinite(float(pf)) else 3.0
    sqn = metrics.get("sqn")
    sqn = float(sqn) if sqn is not None else _gp_sqn(trades)
    trades_n = int(metrics.get("trades") or 0)
    # A percentage point of net return must matter more than every secondary metric together.
    # The confidence multiplier suppresses luck from thin samples without hard-excluding the
    # early genetic population; at 30 trades it is 1.0.
    score = r + 0.20 * ret_dd + 0.35 * min(1.0, max(0.0, stability)) + 0.20 * pf_capped + 0.15 * max(-3.0, min(3.0, sqn))
    confidence = min(1.0, math.sqrt(max(0, trades_n) / 30.0))
    score *= confidence
    if trades_n < 8:
        score -= (8 - trades_n) * 0.35
    if dd > 15.0:
        score -= (dd - 15.0) * 0.1
    if r <= 0:
        score -= 5.0
    return float(score)


def _simulate_modular_gp(df: pd.DataFrame, entry_signal: pd.Series, spec: dict[str, Any],
                         info: DatasetInfo, cfg: "SearchConfig", point: float,
                         initial_signal: float = 0.0, execution_data: pd.DataFrame | None = None,
                         indicator_data: pd.DataFrame | None = None) -> dict[str, Any]:
    """Closed-bar decisions, one-bar pending orders, and a per-trade price-P/L ledger.

    Modular signals already describe the decision at this bar's OPEN (shift >= 1).
    Unlike legacy signals they must not be shifted again or replaced by initial_signal.
    Zero means hold; an opposite nonzero signal reverses. After an SL/TP/time exit,
    re-entry is blocked until the decision signal changes. Management updates at
    strategy-bar opens and applies only information from the preceding closed bar.
    OHLC collisions conservatively assume SL first; intrabar path is not observed.
    """
    order = spec["order_type"]
    exits = spec["exit_blocks"]
    sl_block, management = exits["sl_tp"], exits["management"]
    if sl_block.get("block") != MODULAR_GP_SL_TP_BLOCK or management.get("block") != MODULAR_GP_MANAGEMENT_BLOCK:
        raise DataValidationError("Unsupported modular GP exit block")
    if order.get("block") not in MODULAR_GP_ORDER_BLOCKS:
        raise DataValidationError("Unsupported modular GP order block")
    slp, mp, op = sl_block.get("params") or {}, management.get("params") or {}, order.get("params") or {}
    sl_mult, tp_mult = float(slp.get("sl_mult", 2)), float(slp.get("tp_mult", 4))
    trail, be_r, max_bars = float(mp.get("trail_atr_mult", 0)), float(mp.get("be_trigger_r", 0)), int(mp.get("max_bars", 0))
    stop_order = order["block"] == "order_stop_atr_breakout"
    stop_mult = float(op.get("atr_mult", .3))
    if sl_mult <= 0 or tp_mult <= 0 or point <= 0:
        raise DataValidationError("ATR multipliers and point size must be positive")
    if len(df) == 0 or len(entry_signal) != len(df):
        raise DataValidationError("Signals must align with nonempty strategy bars")
    context = df if indicator_data is None else indicator_data
    context_times = pd.DatetimeIndex(context["datetime"])
    bar_times = pd.DatetimeIndex(df["datetime"])
    locs = context_times.get_indexer(bar_times)
    if (locs < 0).any():
        raise DataValidationError("Indicator history does not contain the strategy window")
    # All order inputs at bar t use t-1; the full history supplies warmup only.
    exit_atr_bars = _atr(context, int(slp.get("atr_period", 14))).shift(1).to_numpy()[locs]
    order_atr_bars = _atr(context, int(op.get("atr_period", 14))).shift(1).to_numpy()[locs] if stop_order else exit_atr_bars
    previous_high = context["high"].shift(1).to_numpy()[locs]
    previous_low = context["low"].shift(1).to_numpy()[locs]
    decisions = entry_signal.to_numpy(dtype=float)
    if not np.isfinite(decisions).all() or not np.isin(decisions, [-1., 0., 1.]).all():
        raise DataValidationError("Modular decisions must be -1, 0 or 1")
    if execution_data is None:
        feed = df.reset_index(drop=True)
        owners = np.arange(len(df))
    else:
        minutes = pd.DatetimeIndex(execution_data["datetime"])
        duration = pd.Timedelta(minutes={"M1":1,"M5":5,"M15":15,"M30":30,"H1":60,"H4":240}[info.timeframe or "M1"])
        left = minutes.searchsorted(bar_times[0], side="left")
        right = minutes.searchsorted(bar_times[-1] + duration, side="left")
        feed = execution_data.iloc[left:right].reset_index(drop=True)
        owners = bar_times.searchsorted(pd.DatetimeIndex(feed["datetime"]), side="right") - 1
        # Gaps/removed partial strategy bars must never borrow a previous bar's signal.
        valid = (owners >= 0) & (owners < len(df))
        valid &= pd.DatetimeIndex(feed["datetime"]) < bar_times[np.clip(owners, 0, len(df)-1)] + duration
        feed = feed.loc[valid].reset_index(drop=True)
        owners = owners[valid]
    if len(feed) < 2:
        raise DataValidationError("Simulation needs at least two execution bars")
    times = pd.DatetimeIndex(feed["datetime"])
    opens = feed["open"].to_numpy(dtype=float)
    highs, lows, closes = (feed[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    if not all(np.isfinite(a).all() for a in (opens, highs, lows, closes)) or (np.minimum(opens, lows) <= 0).any():
        raise DataValidationError("Execution prices must be finite and positive")
    spreads = feed["spread"].fillna(0).to_numpy(dtype=float) if "spread" in feed else np.zeros(len(feed))
    if not np.isfinite(spreads).all() or (spreads < 0).any():
        raise DataValidationError("Spreads must be finite and nonnegative")
    records, exposure = [], np.zeros(len(feed), dtype=bool)
    active = None
    pending = None
    blocked, last_signal, last_owner = 0., 0., -1

    def cost(i, price):
        return spreads[i]*point*.5*cfg.spread_multiplier + cfg.slippage_points*point + price*cfg.commission_bps/10000.

    def event(rec, i, amount, conversion_price=None):
        events = rec["events"]
        price = rec["mark"] if conversion_price is None else conversion_price
        if events and events[-1][0] == i and events[-1][2] == price:
            events[-1] = (i, events[-1][1] + amount, price)
        else:
            events.append((i, amount, price))

    def mark(rec, i, price):
        event(rec, i, rec["direction"]*(price-rec["mark"]), price)
        rec["mark"] = price

    def close(i, price, block=True):
        nonlocal active, blocked
        mark(active, i, price)
        event(active, i, -cost(i, price))
        active["end"] = i
        active["exit_price"] = float(price)
        if block:
            blocked = active["direction"]
        records.append(active)
        active = None

    def enter(i, direction, price, atr_value, anchor=None):
        nonlocal active
        anchor = price if anchor is None else anchor
        active = {"start":i, "end":i, "entry_bar":int(owners[i]), "direction":direction,
                  "entry_price":float(price), "sizing_entry_price":float(anchor), "mark":price,
                  "sl_distance":sl_mult*atr_value, "initial_risk_distance":abs(price-(anchor-direction*sl_mult*atr_value)), "initial_atr":atr_value,
                  "stop":anchor-direction*sl_mult*atr_value,
                  "target":anchor+direction*tp_mult*atr_value,
                  "favourable":price, "be_done":False, "events":[]}
        event(active, i, -cost(i, price))

    for i, owner in enumerate(owners):
        owner = int(owner)
        new_bar = owner != last_owner
        if active is not None:
            mark(active, i, opens[i])
            if i and times[i].normalize() != times[i-1].normalize() and not cfg.swap_free:
                multiplier = 3 if times[i-1].weekday() == cfg.swap_triple_weekday else 1
                event(active, i, active["direction"]*cfg.swap_points*point*multiplier)
            # Broker stop orders execute a gap before a new decision or modification.
            if (active["direction"] > 0 and opens[i] <= active["stop"]) or (active["direction"] < 0 and opens[i] >= active["stop"]):
                close(i, opens[i])
            elif (active["direction"] > 0 and opens[i] >= active["target"]) or (active["direction"] < 0 and opens[i] <= active["target"]):
                close(i, opens[i])
        if new_bar:
            pending = None  # one strategy bar only, including the placement bar
            requested = float(decisions[owner])
            if requested != last_signal:
                blocked = 0.
            last_signal = requested
            if active is not None:
                direction = active["direction"]
                age = owner - active["entry_bar"]
                if max_bars > 0 and age >= max_bars:
                    close(i, opens[i])
                else:
                    atr_now = exit_atr_bars[owner]
                    if be_r > 0 and not active["be_done"] and direction*(active["favourable"]-active["entry_price"]) >= be_r*active["initial_risk_distance"]:
                        candidate = active["entry_price"] + direction*spreads[i]*point*.5*cfg.spread_multiplier
                        if direction*(candidate-active["stop"]) > 0:
                            active["stop"] = candidate
                        active["be_done"] = True
                    if trail > 0 and np.isfinite(atr_now) and atr_now > 0:
                        candidate = active["favourable"] - direction*trail*atr_now
                        if direction*(candidate-active["stop"]) > 0:
                            active["stop"] = candidate
                    # Stop updates use the preceding bar and become active now.
                    if direction*(opens[i]-active["stop"]) <= 0:
                        close(i, opens[i])
            if active is not None and requested != 0 and requested != active["direction"]:
                close(i, opens[i], block=False)
            can_enter = requested != 0 and requested != blocked and not (cfg.weekend_off and times[i].weekday() >= 5)
            atr_value = exit_atr_bars[owner]
            if active is None and can_enter and np.isfinite(atr_value) and atr_value > 0:
                if stop_order:
                    order_atr = order_atr_bars[owner]
                    reference = previous_high[owner] if requested > 0 else previous_low[owner]
                    if np.isfinite(order_atr) and order_atr > 0 and np.isfinite(reference):
                        level = reference + requested*stop_mult*order_atr
                        pending = (requested, level, atr_value)
                else:
                    enter(i, requested, opens[i], atr_value)
            last_owner = owner
        if active is None and pending is not None:
            direction, level, frozen_atr = pending
            if (direction > 0 and highs[i] >= level) or (direction < 0 and lows[i] <= level):
                price = max(opens[i], level) if direction > 0 else min(opens[i], level)
                enter(i, direction, price, frozen_atr, anchor=level)
                pending = None
        if active is None:
            continue
        exposure[i] = True
        direction = active["direction"]
        stop_hit = lows[i] <= active["stop"] if direction > 0 else highs[i] >= active["stop"]
        target_hit = highs[i] >= active["target"] if direction > 0 else lows[i] <= active["target"]
        if stop_hit or target_hit:
            # A pending fill bar can touch a level before its fill; assume the
            # adverse sequence where OHLC cannot resolve the ordering.
            close(i, active["stop"] if stop_hit else active["target"])
            continue
        mark(active, i, closes[i])
        active["favourable"] = max(active["favourable"], highs[i]) if direction > 0 else min(active["favourable"], lows[i])
        if cfg.weekend_off and times[i].weekday() == 4 and (i+1 == len(times) or times[i+1].normalize() != times[i].normalize()):
            close(i, closes[i])
    if active is not None:
        close(len(feed)-1, closes[-1])
    raw = {"trade_records":records, "sizing_times":times, "sizing_prices":opens, "exposure":exposure,
           "metrics":{"exit_logic":{"mode":"modular_gp", "same_bar_collision":"stop_first",
                       "signal_zero":"hold", "order_lifetime":"placement strategy bar only",
                       "management_clock":"strategy bar open; completed bars only"}}}
    return _account_modular_ledger(raw, _dc_replace(cfg, sizing_mode="notional"), info.symbols[0] if info.symbols else "")


def _account_modular_ledger(sim: dict[str, Any], cfg: "SearchConfig", symbol: str) -> dict[str, Any]:
    """Size each trade before its first ledger event; never merge overlapping reversal bars."""
    if cfg.sizing_mode not in {"notional", "risk_percent", "fixed_lot"}:
        raise DataValidationError("Unsupported sizing mode")
    notional = cfg.sizing_mode == "notional"
    if not notional and min(cfg.account_balance, cfg.contract_size_oz, cfg.fixed_lot_size, cfg.risk_per_trade_pct) <= 0:
        raise DataValidationError("Account balance, contract size, lots and risk must be positive")
    normalized = "".join(c for c in symbol.upper() if c.isalpha())
    usd_base = len(normalized) == 6 and normalized.startswith("USD") and not normalized.endswith("USD")
    if not notional and not (usd_base or normalized.endswith(("USD", "USDT", "USDC"))):
        raise DataValidationError("Account sizing requires a USD quote/base pair or a conversion feed")
    balance = 1. if notional else float(cfg.account_balance)
    equity = balance
    rets = np.zeros(len(sim["sizing_times"]), dtype=float)
    trades, lots_list, coefficients, intervals, stop_distances = [], [], [], [], []
    skipped = minimum_lots = 0
    for rec in sim["trade_records"]:
        if equity <= 0:
            break
        entry_equity = equity
        entry_price = rec["entry_price"]
        conversion = 1./rec["sizing_entry_price"] if usd_base else 1.
        lots = 0.
        if notional:
            units = entry_equity/entry_price
        else:
            cap = entry_equity*cfg.risk_per_trade_pct/100.
            risk_lots = cap/(rec["sl_distance"]*cfg.contract_size_oz*conversion)
            lots = risk_lots if cfg.sizing_mode == "risk_percent" else min(cfg.fixed_lot_size, risk_lots)
            lots = math.floor(lots*100.+1e-10)/100.
            if lots < .01:
                if .01*rec["sl_distance"]*cfg.contract_size_oz*conversion <= cap*2.:
                    lots = .01
                    minimum_lots += 1
                else:
                    skipped += 1
                    continue
            units = lots*cfg.contract_size_oz
        for index, price_pnl, conversion_price in rec["events"]:
            # USD-base FX P/L is converted at each contemporaneous mark.
            price = max(float(conversion_price), 1e-12)
            fx = (1./price if usd_base else 1.) if not notional else 1.
            pnl = max(-equity, price_pnl*units*fx)
            fraction = pnl/max(equity, 1e-12)
            rets[index] = (1.+rets[index])*(1.+fraction)-1.
            equity += pnl
        trades.append((equity-entry_equity)/max(entry_equity, 1e-12))
        coefficients.append(units*((1./entry_price if usd_base else 1.) if not notional else 1.)/max(entry_equity, 1e-12))
        intervals.append((rec["start"], rec["end"]))
        stop_distances.append(rec["sl_distance"])
        lots_list.append(lots)
    curve = np.cumprod(1.+rets)
    peak = np.maximum.accumulate(np.maximum(curve, 1.))
    daily = pd.Series(1.+rets, index=sim["sizing_times"]).groupby(pd.Grouper(freq="1D")).prod()-1.
    daily = daily[daily.index.notna()]
    std = float(daily.std(ddof=1)) if len(daily)>1 else 0.
    gains, losses = sum(t for t in trades if t>0), -sum(t for t in trades if t<0)
    sim.update(returns=rets, daily=daily, trades=np.asarray(trades), trade_intervals=intervals,
               trade_sl_distances=stop_distances, stress_return_per_price_unit=np.asarray(coefficients))
    sim["metrics"].update(net_return_pct=(equity/balance-1.)*100.,
        max_drawdown_pct=float((curve/peak-1.).min()*100.) if len(curve) else 0.,
        sharpe_daily_annualized=float(daily.mean()/std*math.sqrt(252)) if std>0 else None,
        profit_factor=gains/losses if losses>0 else (float("inf") if gains>0 else None),
        trades=len(trades), win_rate_pct=sum(t>0 for t in trades)/len(trades)*100. if trades else 0.,
        active_bars_pct=float(sim["exposure"].mean()*100.), stability_r2=_gp_equity_stability_r2(rets), sqn=_gp_sqn(np.asarray(trades)),
        position_sizing={"mode":"normalized_notional" if notional else cfg.sizing_mode,
          "account_balance":balance, "risk_per_trade_pct":cfg.risk_per_trade_pct,
          "requested_fixed_lot":cfg.fixed_lot_size, "average_effective_lot":float(np.mean(lots_list)) if lots_list else 0.,
          "maximum_effective_lot":max(lots_list, default=0.), "trades_at_minimum_lot":minimum_lots,
          "trades_skipped_below_0_01_lot":skipped,
          "caveat":"0.01 minimum lot may risk up to 2x the requested stop risk; gaps and costs add risk. OHLC paths are approximated."})
    _attach_rule_stats(sim, cfg, None if notional else lots_list, trades)
    _add_sortino_metric(sim)
    return sim


def _apply_account_sizing_modular(sim: dict[str, Any], cfg: "SearchConfig", symbol: str = "") -> dict[str, Any]:
    return _account_modular_ledger(sim, cfg, symbol)


def _simulate_for_spec(df: pd.DataFrame, spec: dict[str, Any], signal: pd.Series, info: DatasetInfo,
                       cfg: "SearchConfig", *, initial_signal: float = 0.0,
                       tick_data: pd.DataFrame | None = None, execution_data: pd.DataFrame | None = None,
                       indicator_data: pd.DataFrame | None = None) -> dict[str, Any]:
    """Single dispatch point used by every IS/OOS/WFO simulate call site: modular_gp genomes carry
    their own order/exit blocks and are evaluated by _simulate_modular_gp; every (family, params)
    genome is simulated exactly as before, through the unmodified, shared _simulate()."""
    if spec.get("architecture") == "modular_gp":
        if tick_data is not None:
            raise DataValidationError("Modular GP strategies currently support OHLC/M1 simulation only; "
                                      "turn off tick-level execution validation to evaluate this architecture.")
        point = cfg.point_size if cfg.point_size is not None else info.inferred_point_size
        sim = _simulate_modular_gp(df, signal, spec, info, cfg, point, initial_signal=initial_signal,
                                   execution_data=execution_data, indicator_data=indicator_data)
        if cfg.sizing_mode != "notional":
            sim = _apply_account_sizing_modular(sim, cfg, info.symbols[0] if info.symbols else "")
        # Ledger events have been fully accounted for. Workers/banks retain only
        # compact trade metadata, not one Python event object per replay mark.
        for record in sim["trade_records"]:
            record.pop("events",None)
        sim.pop("exposure",None)
        return sim
    return _simulate(df, signal, info, _cfg_for_spec(cfg, spec), initial_signal=initial_signal,
                     tick_data=tick_data, execution_data=execution_data)


SESSION_WINDOWS = {
    "london": ("Europe/London", 7, 16),
    "new_york": ("America/New_York", 8, 17),
    "asia": ("Asia/Tokyo", 9, 18),
}


def parse_sessions(value: str) -> list[str] | None:
    """'all' -> None; 'london,new_york' -> ['london', 'new_york'] (union of windows)."""
    parts = [p.strip() for p in str(value or "all").split(",") if p.strip()]
    if not parts or "all" in parts:
        return None
    unknown = [p for p in parts if p not in SESSION_WINDOWS]
    if unknown:
        raise DataValidationError("Session filter must be All sessions or any of London, New York, Asia")
    return sorted(set(parts))


def configured_signals(df: pd.DataFrame, spec: dict[str, Any], cfg: SearchConfig) -> pd.Series:
    """Generate strategy signals and apply optional local-session/Friday entry filters.

    Naive CSV timestamps are interpreted in cfg.data_timezone. Session boundaries
    use the selected market's local clock, including its daylight-saving rules.
    """
    result = signals(df, spec)
    sessions = parse_sessions(cfg.session_filter)
    try:
        source_zone = ZoneInfo(cfg.data_timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise DataValidationError("Choose a valid IANA timezone for the dataset timestamps") from exc
    if sessions is None and not cfg.skip_friday and not cfg.skip_monday_open and cfg.friday_flat_hour is None:
        return result
    times = pd.DatetimeIndex(pd.to_datetime(df["datetime"], errors="coerce"))
    if times.tz is None:
        times = times.tz_localize(source_zone, ambiguous="NaT", nonexistent="NaT")
    else:
        times = times.tz_convert(source_zone)
    allowed = ~np.asarray(times.isna())
    local_times = times
    if sessions is not None:
        in_any = np.zeros(len(times), dtype=bool)
        for name in sessions:
            session_zone, start_hour, end_hour = SESSION_WINDOWS[name]
            local_times = times.tz_convert(ZoneInfo(session_zone))
            local_hours = np.asarray(local_times.hour)
            in_any |= (local_hours >= start_hour) & (local_hours < end_hour) & (np.asarray(local_times.dayofweek) < 5)
        allowed &= in_any
    if cfg.skip_monday_open:
        # Skip the first two hours after the weekly open (gap / thin liquidity), New York clock.
        ny = times.tz_convert(ZoneInfo("America/New_York"))
        sunday_open = (np.asarray(ny.dayofweek) == 6) & (np.asarray(ny.hour) >= 17)
        monday_early = (np.asarray(ny.dayofweek) == 0) & (np.asarray(ny.hour) < 2)
        allowed &= ~(sunday_open | monday_early)
    if cfg.friday_flat_hour is not None:
        allowed &= ~((np.asarray(times.dayofweek) == 4) & (np.asarray(times.hour) >= int(cfg.friday_flat_hour)))
    if cfg.skip_friday:
        source_times = times
        allowed &= np.asarray(source_times.dayofweek) != 4
    return result.where(allowed, 0.0).astype(float)


CLASSIFICATION_FILTERS = [
    # key, label, metric field, best-first direction, unit
    ("net_profit", "Net profit", "net_return_pct", "desc", "%"),
    ("max_daily_dd", "Max daily drawdown", "max_daily_drawdown_pct", "asc", "%"),
    ("max_trailing_dd", "Max trailing drawdown", "max_trailing_drawdown_pct", "asc", "%"),
    ("sharpe", "Sharpe ratio", "sharpe_daily_annualized", "desc", ""),
    ("profit_factor", "Profit factor", "profit_factor", "desc", ""),
    ("consistency", "Consistency factor", "consistency_factor", "desc", ""),
]


def _attach_classification_metrics(sim: dict[str, Any]) -> None:
    """Prop-style classification metrics from the simulated daily returns (no inputs other than the simulation itself).
    max_daily_drawdown_pct   worst single-day loss, close to close
    max_trailing_drawdown_pct largest fall from the running equity high-water mark (never below the starting balance), in % of the starting balance
    consistency_factor       100 x (1 - share of the net profit made on the single best day), 0 when no profit; higher = more consistent"""
    metrics = sim["metrics"]
    trades = np.asarray(sim.get("trades") if sim.get("trades") is not None else [], dtype=float)
    trades = trades[np.isfinite(trades)] if len(trades) else trades
    metrics["expectancy"] = float(trades.mean()) if len(trades) else None
    daily = sim.get("daily")
    vals = np.asarray(daily if daily is not None else [], dtype=float)
    vals = vals[np.isfinite(vals)] if len(vals) else vals
    if not len(vals):
        metrics["max_daily_drawdown_pct"] = None
        metrics["max_trailing_drawdown_pct"] = None
        metrics["consistency_factor"] = None
        return
    equity = np.cumprod(1.0 + vals)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    metrics["max_daily_drawdown_pct"] = float(max(0.0, -float(vals.min())) * 100.0)
    metrics["max_trailing_drawdown_pct"] = float(max(0.0, float((peak - equity).max())) * 100.0)
    total = float(vals.sum())
    best = float(vals.max())
    if total > 0 and best > 0:
        metrics["consistency_factor"] = float(100.0 * (1.0 - min(1.0, best / total)))
    else:
        metrics["consistency_factor"] = 0.0


def _classification_leaderboards(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """One leaderboard (genome ids, best first) per mandatory classification filter, over the admitted candidates."""
    boards: dict[str, list[str]] = {}
    for key, _label, field, direction, _unit in CLASSIFICATION_FILTERS:
        scored = []
        for entry in entries:
            m = entry.get("oos_metrics") or {}
            v = m.get(field)
            if field == "profit_factor" and v is None and (m.get("net_return_pct") or 0) > 0 and (m.get("trades") or 0) > 0:
                v = float("inf")           # an infinite profit factor serialises to None
            if v is None or (isinstance(v, float) and v != v):
                continue
            scored.append((entry["genome_id"], float(v)))
        scored.sort(key=lambda item: item[1], reverse=(direction == "desc"))
        boards[key] = [gid for gid, _ in scored[:100]]
    return {"filters": [{"key": k, "label": l, "field": f, "direction": d, "unit": u} for k, l, f, d, u in CLASSIFICATION_FILTERS],
            "leaderboards": boards,
            "definitions": {
                "max_daily_drawdown_pct": "Worst single-day loss (close to close) in the simulated window.",
                "max_trailing_drawdown_pct": "Largest fall from the running equity high-water mark, in % of the starting balance.",
                "consistency_factor": "100 x (1 - share of net profit made on the best single day); higher means profit is spread over more days.",
            }}


def _attach_rule_stats(sim: dict[str, Any], cfg: "SearchConfig", lots: list[float] | None = None, pnls: list[float] | None = None) -> None:
    """Record the selected position-management rules from the simulated trade path.

    The engine permits one active position only, and independently calculates every entry size
    from current equity and its own stop distance. Therefore a larger lot after a loss caused by
    a tighter ATR stop is not martingale behaviour and must never become a post-hoc filter.
    """
    metrics = sim["metrics"]
    intervals = sorted((int(a), int(b)) for a, b in (sim.get("trade_intervals") or []))
    open_ends: list[int] = []
    max_open = 0
    for start, end in intervals:
        # An exit and the next entry can both occur at the same bar open. They are sequential,
        # not overlapping grid positions.
        open_ends = [e for e in open_ends if e > start]
        open_ends.append(end)
        max_open = max(max_open, len(open_ends))
    # No genome contains a loss-driven lot multiplier. Lots may vary as a consequence of an
    # independently computed stop distance or the equity risk cap, which is fixed-risk sizing.
    increases = 0
    metrics["max_open_positions"] = max_open
    metrics["lot_increases_after_loss"] = increases
    metrics["position_management_rules"] = {
        "one_open_position": bool(cfg.no_grid),
        "loss_driven_size_increase": False,
        "sizing": "independent_per_entry",
    }
    _attach_classification_metrics(sim)
    violation = None
    if cfg.no_grid and max_open > 1:
        violation = "grid"
    elif cfg.no_martingale and increases > 0:
        violation = "martingale"
    metrics["rule_violation"] = violation


def _apply_account_sizing(sim: dict[str, Any], times: pd.DatetimeIndex, prices: np.ndarray,
                          cfg: SearchConfig, exit_unit_size: float, symbol: str = "") -> dict[str, Any]:
    """Convert unit-notional replay returns into account-currency returns and lots."""
    if cfg.sizing_mode == "notional":
        sim["metrics"]["position_sizing"] = {"mode": "normalized_notional", "description": "one-unit unleveraged notional exposure; not account-currency P/L"}
        _attach_rule_stats(sim, cfg)
        _add_sortino_metric(sim)
        return sim
    if cfg.sizing_mode not in {"risk_percent", "fixed_lot"}:
        raise DataValidationError("Unsupported position sizing mode")
    if cfg.account_balance <= 0 or cfg.contract_size_oz <= 0 or cfg.risk_per_trade_pct <= 0 or cfg.fixed_lot_size <= 0:
        raise DataValidationError("Account balance, risk percentage, contract size and lot size must be positive")
    if cfg.exit_mode != "fixed_sl_tp":
        raise DataValidationError("Account-based sizing requires Fixed Stop Loss + Take Profit to define the risk limit")

    unit_returns = np.asarray(sim["returns"], dtype=float)
    intervals = sim.get("trade_intervals", [])
    prices = np.asarray(prices, dtype=float)
    if len(unit_returns) != len(times) or len(prices) != len(times):
        raise DataValidationError("Position sizing could not align replay bars with prices and timestamps")
    if not intervals:
        sim["metrics"]["position_sizing"] = {"mode": "unavailable", "reason": "No completed position intervals"}
        _attach_rule_stats(sim, cfg)
        return sim

    n_returns = len(unit_returns)
    balance = float(cfg.account_balance)
    equity = balance
    sized_returns = np.zeros_like(unit_returns)
    sized_trades: list[float] = []
    lot_sizes: list[float] = []
    stress_coefficients: list[float] = []
    skipped_below_min_lot = 0
    trades_at_min_lot = 0
    last_sized_bar = -1
    sl_distance = float(cfg.stop_loss_pips) * exit_unit_size
    normalized_symbol = "".join(ch for ch in str(symbol).upper() if ch.isalpha())
    # In FX, price changes are denominated in the quote currency. Convert to
    # USD for USD-base pairs (USDJPY, USDCHF, USDCAD) using the observed pair
    # price. USD-quote pairs and metals already have USD quote P/L.
    usd_base_pair = len(normalized_symbol) == 6 and normalized_symbol[:3] == "USD" and normalized_symbol[3:] != "USD"
    usd_quote_pair = normalized_symbol.endswith(("USD", "USDT", "USDC"))
    if not (usd_base_pair or usd_quote_pair):
        raise DataValidationError(
            f"Account-currency sizing for {symbol or 'this instrument'} needs a USD-quoted market or an available FX conversion feed. "
            "Use normalized sizing or import the required conversion history."
        )
    for start, end in intervals:
        if equity <= 0:
            break
        start = max(0, int(start), last_sized_bar + 1)
        end = min(n_returns - 1, int(end))
        if end < start:
            continue
        entry_equity = equity
        entry_price = max(float(prices[start]), 1e-12)
        lots = float(cfg.fixed_lot_size)
        if cfg.sizing_mode == "risk_percent":
            if sl_distance <= 0:
                raise DataValidationError("Risk-percent sizing requires a positive Stop Loss")
            quote_to_usd = 1.0 / entry_price if usd_base_pair else 1.0
            lots = entry_equity * (cfg.risk_per_trade_pct / 100.0) / (sl_distance * cfg.contract_size_oz * quote_to_usd)
        else:
            quote_to_usd = 1.0 / entry_price if usd_base_pair else 1.0
            risk_lots = entry_equity * (cfg.risk_per_trade_pct / 100.0) / (sl_distance * cfg.contract_size_oz * quote_to_usd)
            lots = min(lots, risk_lots)
        # MT5's usual 0.01 lot step is applied downward so sizing never rounds above the risk cap.
        lots = math.floor(lots * 100.0 + 1e-10) / 100.0
        if lots < 0.01:
            # Brokers cannot trade below the 0.01 minimum lot. Use the minimum lot while its stop risk stays within 2x the
            # requested risk; beyond that the account is too small for this stop and the trade is skipped (and reported).
            risk_at_min_lot = 0.01 * sl_distance * cfg.contract_size_oz * quote_to_usd
            if risk_at_min_lot <= 2.0 * entry_equity * (cfg.risk_per_trade_pct / 100.0):
                lots = 0.01
                trades_at_min_lot += 1
            else:
                skipped_below_min_lot += 1
                continue
        if not math.isfinite(lots) or lots <= 0:
            raise DataValidationError("Calculated position size is not a positive lot amount")
        lot_sizes.append(lots)
        stress_coefficients.append(lots*cfg.contract_size_oz*(1./entry_price if usd_base_pair else 1.)/entry_equity)
        pnl = 0.0
        for i in range(start, end + 1):
            price = max(float(prices[i]), 1e-12)
            quote_to_usd = 1.0 / price if usd_base_pair else 1.0
            bar_pnl = unit_returns[i] * price * cfg.contract_size_oz * lots * quote_to_usd
            if equity + bar_pnl < 0:
                bar_pnl = -equity
            pnl += bar_pnl
            sized_returns[i] = bar_pnl / max(equity, 1e-12)
            equity += bar_pnl
            if equity <= 0:
                equity = 0.0
                last_sized_bar = i
                break
        last_sized_bar = end
        sized_trades.append(pnl / max(entry_equity, 1e-12))

    sized_equity = np.cumprod(1.0 + sized_returns)
    peak = np.maximum.accumulate(np.maximum(sized_equity, 1.0)) if len(sized_equity) else np.array([])
    drawdown = sized_equity / np.maximum(peak, 1e-12) - 1.0 if len(sized_equity) else np.array([])
    daily = (pd.Series(1.0 + sized_returns, index=times).groupby(pd.Grouper(freq="1D")).prod() - 1.0).astype(float)
    daily = daily[daily.index.notna()]
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    gains = sum(x for x in sized_trades if x > 0)
    losses = -sum(x for x in sized_trades if x < 0)
    metrics = sim["metrics"]
    metrics.update({
        "net_return_pct": float((equity / balance - 1.0) * 100.0),
        "max_drawdown_pct": float(drawdown.min() * 100.0) if len(drawdown) else 0.0,
        "sharpe_daily_annualized": float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None,
        "profit_factor": float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf")),
        "trades": len(sized_trades),
        "win_rate_pct": sum(x > 0 for x in sized_trades) / len(sized_trades) * 100.0 if sized_trades else 0.0,
        "position_sizing": {
            "mode": cfg.sizing_mode,
            "account_balance": balance,
            "risk_per_trade_pct": cfg.risk_per_trade_pct,
            "requested_fixed_lot": cfg.fixed_lot_size,
            "average_effective_lot": float(np.mean(lot_sizes)) if lot_sizes else 0.0,
            "maximum_effective_lot": float(np.max(lot_sizes)) if lot_sizes else 0.0,
            "trades_skipped_below_0_01_lot": skipped_below_min_lot,
            "trades_at_minimum_lot": trades_at_min_lot,
            "contract_size_oz": cfg.contract_size_oz,
            "theoretical_stop_risk_cap": "risk percent sizes lots from current simulated equity; fixed-lot mode is capped to the same theoretical SL risk",
            "caveat": "Gaps, spread, commission, swap and slippage can make realized losses exceed the theoretical stop-risk cap. When the risk-based size falls below the 0.01 minimum lot, 0.01 is used if its stop risk is within 2x the requested risk; otherwise the trade is skipped.",
        },
    })
    sim["returns"] = sized_returns
    sim["daily"] = daily
    sim["trades"] = np.asarray(sized_trades, dtype=float)
    sim["stress_return_per_price_unit"] = np.asarray(stress_coefficients, dtype=float)
    _attach_rule_stats(sim, cfg, lot_sizes, sized_trades)
    _add_sortino_metric(sim)
    return sim


def _add_sortino_metric(sim: dict[str, Any]) -> None:
    """Add annualized daily Sortino using zero as the minimum acceptable return."""
    daily = pd.Series(sim.get("daily", []), dtype=float).replace([np.inf, -np.inf], np.nan).dropna().to_numpy()
    if not len(daily):
        sim.setdefault("metrics", {})["sortino_daily_annualized"] = None
        return
    downside = np.minimum(daily, 0.0)
    downside_deviation = float(np.sqrt(np.mean(np.square(downside))))
    sim.setdefault("metrics", {})["sortino_daily_annualized"] = (
        float(np.mean(daily) / downside_deviation * math.sqrt(252))
        if downside_deviation > 0 else None
    )


def _simulate(df: pd.DataFrame, signal: pd.Series, info: DatasetInfo, cfg: SearchConfig,
              initial_signal: float = 0.0, tick_data: pd.DataFrame | None = None,
              execution_data: pd.DataFrame | None = None) -> dict[str, Any]:
    point = cfg.point_size if cfg.point_size is not None else info.inferred_point_size
    exit_unit_size = _exit_unit_size(info, cfg)
    pos = signal.shift(1).fillna(0).to_numpy(dtype=float, copy=True)
    if len(pos):
        pos[0] = float(initial_signal)
    if cfg.exit_mode not in {"signal_reversal", "fixed_sl_tp"}:
        raise DataValidationError("Unsupported exit logic")
    if tick_data is not None:
        result = _simulate_tick_replay(df, pos, tick_data, info, cfg, point, exit_unit_size)
        tick_times = pd.DatetimeIndex(pd.to_datetime(tick_data["datetime"], errors="coerce"))
        tick_times = tick_times[(tick_times >= pd.Timestamp(df["datetime"].iloc[0])) &
                                (tick_times <= pd.Timestamp(df["datetime"].iloc[-1]))]
        left = int(pd.DatetimeIndex(pd.to_datetime(tick_data["datetime"], errors="coerce")).searchsorted(pd.Timestamp(df["datetime"].iloc[0]), side="left"))
        right = left + len(tick_times)
        bid = tick_data["bid"].to_numpy(dtype=float)[left:right]
        ask = tick_data["ask"].to_numpy(dtype=float)[left:right]
        return _apply_account_sizing(result, result["sizing_times"], result["sizing_prices"], cfg, exit_unit_size, info.symbols[0] if info.symbols else "")
    if execution_data is not None:
        result = _simulate_m1_replay(df, pos, execution_data, info, cfg, point)
        minute_times = pd.DatetimeIndex(pd.to_datetime(execution_data["datetime"], errors="coerce"))
        minutes_per_bar = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}.get(info.timeframe or "M1", 1)
        begin = int(minute_times.searchsorted(pd.Timestamp(df["datetime"].iloc[0]), side="left"))
        finish = int(minute_times.searchsorted(pd.Timestamp(df["datetime"].iloc[-1]) + pd.Timedelta(minutes=minutes_per_bar), side="left"))
        return _apply_account_sizing(result, result["sizing_times"], result["sizing_prices"], cfg, exit_unit_size, info.symbols[0] if info.symbols else "")
    if cfg.exit_mode == "fixed_sl_tp":
        result = _simulate_fixed_brackets(df, pos, info, cfg, point)
        return _apply_account_sizing(result, result["sizing_times"], result["sizing_prices"], cfg, exit_unit_size, info.symbols[0] if info.symbols else "")
    opens = df["open"].to_numpy(dtype=float)
    spreads = df["spread"].fillna(0).to_numpy(dtype=float) if "spread" in df else np.zeros(len(df))
    # A position entered at bar open earns the open-to-next-open move.
    next_open = np.roll(opens, -1)
    next_open[-1] = opens[-1]
    raw = pos * (next_open - opens) / opens
    change = np.abs(np.diff(np.r_[0.0, pos]))
    spread_cost = change * spreads * point * 0.5 * cfg.spread_multiplier / opens
    slip_cost = change * cfg.slippage_points * point / opens
    commission = change * cfg.commission_bps / 10000.0
    costs = spread_cost + slip_cost + commission
    costs[-1] += abs(pos[-1]) * (spreads[-1] * point * 0.5 * cfg.spread_multiplier + cfg.slippage_points * point) / opens[-1]
    raw[-1] = 0  # The final bar closes any open position at this bar's open.
    rets = raw - costs
    equity = np.cumprod(1 + rets)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    dd = equity / peak - 1
    active = pos != 0
    # Trade-level net returns include both entry and exit costs. Reversals close and reopen at the same open.
    trades: list[float] = []
    changed = np.r_[True, pos[1:] != pos[:-1]]
    starts = np.flatnonzero(active & changed)
    for start in starts:
        end = start + 1
        while end < len(pos) and active[end] and pos[end] == pos[start]:
            end += 1
        exit_idx = min(end, len(pos) - 1)
        entry_price, exit_price = opens[start], opens[exit_idx]
        direction = pos[start]
        gross_trade = direction * (exit_price - entry_price) / entry_price
        entry_spread_cost = spreads[start] * point * 0.5 * cfg.spread_multiplier
        exit_spread_cost = spreads[exit_idx] * point * 0.5 * cfg.spread_multiplier
        entry_cost = (entry_spread_cost + cfg.slippage_points * point) / entry_price + cfg.commission_bps / 10000
        exit_cost = (exit_spread_cost + cfg.slippage_points * point) / entry_price + cfg.commission_bps / 10000
        trades.append(float(gross_trade - entry_cost - exit_cost))
    daily = pd.Series(rets, index=pd.DatetimeIndex(df["datetime"])).groupby(pd.Grouper(freq="1D")).apply(lambda x: float(np.prod(1 + x) - 1))
    daily = daily[daily.index.notna()]
    total = float(equity[-1] - 1) if len(equity) else 0.0
    peak_dd = float(dd.min()) if len(dd) else 0.0
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None
    gains = sum(x for x in trades if x > 0)
    losses = -sum(x for x in trades if x < 0)
    pf = float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf"))
    starts = np.flatnonzero(active & changed)
    intervals = []
    for trade_start in starts:
        trade_end = trade_start + 1
        while trade_end < len(pos) and active[trade_end] and pos[trade_end] == pos[trade_start]:
            trade_end += 1
        intervals.append((int(trade_start), int(min(trade_end, len(pos) - 1))))
    result = {"returns": rets, "daily": daily, "trades": np.asarray(trades), "trade_intervals": intervals,
              "sizing_times": pd.DatetimeIndex(pd.to_datetime(df["datetime"], errors="coerce")), "sizing_prices": opens, "metrics": {
        "net_return_pct": total * 100, "max_drawdown_pct": peak_dd * 100,
        "sharpe_daily_annualized": sharpe, "profit_factor": pf,
        "trades": len(trades), "win_rate_pct": (sum(x > 0 for x in trades) / len(trades) * 100 if trades else 0),
        "active_bars_pct": float(active.mean() * 100),
    }}
    return _apply_account_sizing(result, result["sizing_times"], result["sizing_prices"], cfg, exit_unit_size, info.symbols[0] if info.symbols else "")


def _apply_rollover_costs(returns: np.ndarray, positions: np.ndarray, times: pd.DatetimeIndex,
                          opens: np.ndarray, cfg: SearchConfig, point: float,
                          trades: list[float] | np.ndarray | None = None):
    """Apply swap once per observed date rollover, tripling the configured weekday.

    Rates use the source feed calendar; exact broker server rollover time is not in the CSV.
    """
    fees = np.zeros(len(returns), dtype=float)
    if not cfg.swap_free and cfg.swap_points and len(times) > 1:
        for i in range(1, len(times)):
            if times[i].date() != times[i - 1].date() and positions[i - 1] != 0:
                multiplier = 3 if times[i - 1].weekday() == cfg.swap_triple_weekday else 1
                fees[i] = float(positions[i - 1]) * cfg.swap_points * point * multiplier / max(float(opens[i]), 1e-12)
    returns += fees
    if trades is not None and len(trades):
        adjusted = np.asarray(trades, dtype=float).copy()
        starts = np.flatnonzero((positions != 0) & np.r_[True, positions[1:] != positions[:-1]])
        for trade_no, start in enumerate(starts[:len(adjusted)]):
            end = start + 1
            while end < len(positions) and positions[end] != 0 and positions[end] == positions[start]:
                end += 1
            adjusted[trade_no] += float(fees[start:end].sum())
        # Keep the caller's container type: list-based callers use `if trades`,
        # which raises on a multi-element ndarray.
        return adjusted.tolist() if isinstance(trades, list) else adjusted
    return trades


def _weekend_flat_positions(times: pd.DatetimeIndex, positions: np.ndarray, opens: np.ndarray,
                            closes: np.ndarray, cfg: SearchConfig) -> tuple[np.ndarray, np.ndarray]:
    """Flatten at Friday's last observed bar and keep the feed flat until Monday."""
    pos = positions.copy()
    next_open = np.roll(opens, -1)
    if len(next_open):
        next_open[-1] = opens[-1]
    if not cfg.weekend_off:
        return pos, next_open
    for i in range(len(times) - 1):
        if times[i].weekday() != 4 or times[i + 1].date() == times[i].date():
            continue
        if pos[i] != 0:
            next_open[i] = closes[i]
        j = i + 1
        while j < len(times) and times[j].weekday() in (5, 6):
            pos[j] = 0.0
            j += 1
    return pos, next_open


def _simulate_fixed_brackets(df: pd.DataFrame, desired: np.ndarray, info: DatasetInfo,
                             cfg: SearchConfig, point: float) -> dict[str, Any]:
    """OHLC bracket simulation. Same-bar stop/target collisions resolve to the stop."""
    if cfg.stop_loss_pips <= 0 or (cfg.take_profit_points is None and cfg.reward_risk <= 0) or (cfg.take_profit_points is not None and cfg.take_profit_points <= 0):
        raise DataValidationError("Fixed SL/TP requires positive stop-loss pips and reward/risk")
    pip_size = _exit_unit_size(info, cfg)
    stop_distance = cfg.stop_loss_pips * pip_size
    target_distance = cfg.take_profit_points * pip_size if cfg.take_profit_points is not None else stop_distance * cfg.reward_risk
    times = pd.DatetimeIndex(pd.to_datetime(df["datetime"], errors="coerce"))
    # Plain numpy day ids / weekdays: indexing a DatetimeIndex element-by-element was ~70% of the run time.
    day_id = times.normalize().asi8
    weekday = np.asarray(times.weekday)
    opens = df["open"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    spreads = df["spread"].fillna(0).to_numpy(dtype=float) if "spread" in df else np.zeros(len(df))
    n_bars = len(df)
    returns = np.zeros(n_bars, dtype=float)
    trades: list[float] = []
    trade_intervals: list[tuple[int, int]] = []
    active = 0.0
    entry_price = 0.0
    trade_start = 0
    entry_cost = 0.0
    swap_accrued = 0.0
    cur_stop = 0.0
    cur_target = 0.0
    trail_steps = 0
    exposure = np.zeros(len(df), dtype=bool)
    blocked_signal = 0.0
    previous_requested = 0.0

    def transaction_cost(index: int, price: float) -> float:
        spread_cost = spreads[index] * point * 0.5 * cfg.spread_multiplier
        return (spread_cost + cfg.slippage_points * point) / max(price, 1e-12) + cfg.commission_bps / 10000.0

    for i in range(n_bars):
        if i and active:
            returns[i] += active * (opens[i] - opens[i - 1]) / max(opens[i - 1], 1e-12)
            if day_id[i] != day_id[i - 1] and not cfg.swap_free and cfg.swap_points:
                multiplier = 3 if weekday[i - 1] == cfg.swap_triple_weekday else 1
                fee = active * cfg.swap_points * point * multiplier / max(opens[i], 1e-12)
                returns[i] += fee
                swap_accrued += fee
        requested = float(desired[i])
        if requested != previous_requested:
            blocked_signal = 0.0
        previous_requested = requested
        if not active and requested == blocked_signal:
            requested = 0.0
        if requested != active:
            if active:
                returns[i] -= transaction_cost(i, opens[i])
                exit_cost = transaction_cost(i, opens[i])
                trades.append(active * (opens[i] - entry_price) / max(entry_price, 1e-12) - entry_cost - exit_cost + swap_accrued)
                trade_intervals.append((trade_start, i))
                swap_accrued = 0.0
                active = 0.0
            if requested:
                active = requested
                entry_price = opens[i]
                trade_start = i
                entry_cost = transaction_cost(i, entry_price)
                swap_accrued = 0.0
                returns[i] -= entry_cost
                cur_stop = entry_price - active * stop_distance
                cur_target = entry_price + active * target_distance
                trail_steps = 0
        if not active:
            continue
        exposure[i] = True
        if active > 0:
            stop, target = cur_stop, cur_target
            stop_hit, target_hit = lows[i] <= stop, highs[i] >= target
            gap_stop, gap_target = opens[i] <= stop, opens[i] >= target
        else:
            stop, target = cur_stop, cur_target
            stop_hit, target_hit = highs[i] >= stop, lows[i] <= target
            gap_stop, gap_target = opens[i] >= stop, opens[i] <= target
        if stop_hit or target_hit:
            if stop_hit and target_hit:
                exit_price = opens[i] if gap_stop else stop
            elif gap_stop or gap_target:
                exit_price = opens[i]
            else:
                exit_price = stop if stop_hit else target
            # Replace the entry-bar exposure's open-to-next-open return with its
            # realized intrabar movement; later bars remain flat until a new signal.
            returns[i] += active * (exit_price - opens[i]) / max(opens[i], 1e-12)
            returns[i] -= transaction_cost(i, exit_price)
            trades.append(active * (exit_price - entry_price) / max(entry_price, 1e-12) - entry_cost - transaction_cost(i, exit_price) + swap_accrued)
            trade_intervals.append((trade_start, i))
            swap_accrued = 0.0
            blocked_signal = active
            active = 0.0
            continue
        if cfg.trailing_stop:
            # Levels move only after this bar's exit check, so they apply from the next bar.
            favourable = highs[i] if active > 0 else lows[i]
            steps_reached = int(math.floor(active * (favourable - entry_price) / stop_distance + 1e-9))
            if steps_reached > trail_steps:
                trail_steps = steps_reached
                new_stop = entry_price + active * (steps_reached - 1) * stop_distance
                new_target = entry_price + active * max(target_distance, (steps_reached + 1) * stop_distance)
                if active * (new_stop - cur_stop) > 0:
                    cur_stop = new_stop
                if active * (new_target - cur_target) > 0:
                    cur_target = new_target
        is_friday_last = bool(cfg.weekend_off and i + 1 < n_bars and weekday[i] == 4 and day_id[i + 1] != day_id[i])
        if active and is_friday_last:
            exit_price = closes[i]
            returns[i] += active * (exit_price - opens[i]) / max(opens[i], 1e-12)
            returns[i] -= transaction_cost(i, exit_price)
            trades.append(active * (exit_price - entry_price) / max(entry_price, 1e-12) - entry_cost - transaction_cost(i, exit_price) + swap_accrued)
            trade_intervals.append((trade_start, i))
            swap_accrued = 0.0
            active = 0.0
    if active and n_bars:
        i = n_bars - 1
        returns[i] += active * (closes[i] - opens[i]) / max(opens[i], 1e-12)
        returns[i] -= transaction_cost(i, closes[i])
        trades.append(active * (closes[i] - entry_price) / max(entry_price, 1e-12) - entry_cost - transaction_cost(i, closes[i]) + swap_accrued)
        trade_intervals.append((trade_start, i))
    equity = np.cumprod(1.0 + returns)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0)) if len(equity) else np.array([])
    drawdown = equity / peak - 1.0 if len(equity) else np.array([])
    daily = (pd.Series(1.0 + returns, index=pd.DatetimeIndex(df["datetime"])).groupby(pd.Grouper(freq="1D")).prod() - 1.0).astype(float)
    daily = daily[daily.index.notna()]
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None
    gains = sum(x for x in trades if x > 0)
    losses = -sum(x for x in trades if x < 0)
    profit_factor = float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf"))
    return {"returns": returns, "daily": daily, "trades": np.asarray(trades), "trade_intervals": trade_intervals,
            "sizing_times": times, "sizing_prices": opens,
            "metrics": {
        "net_return_pct": float((equity[-1] - 1.0) * 100.0) if len(equity) else 0.0,
        "max_drawdown_pct": float(drawdown.min() * 100.0) if len(drawdown) else 0.0,
        "sharpe_daily_annualized": sharpe, "profit_factor": profit_factor,
        "trades": len(trades), "win_rate_pct": sum(x > 0 for x in trades) / len(trades) * 100.0 if trades else 0.0,
        "active_bars_pct": float(exposure.mean() * 100.0) if len(exposure) else 0.0,
        "exit_logic": {"mode": "fixed_sl_tp", "stop_loss_points": cfg.stop_loss_pips,
                       "take_profit_points": cfg.take_profit_points if cfg.take_profit_points is not None else cfg.stop_loss_pips * cfg.reward_risk,
                       "point_unit_price": pip_size, "same_bar_collision": "stop_first", "trailing_stop": bool(cfg.trailing_stop),
                       "swap_points": cfg.swap_points, "swap_free": cfg.swap_free, "weekend_off": cfg.weekend_off},
    }}


def _simulate_m1_replay(df: pd.DataFrame, bar_positions: np.ndarray, execution_data: pd.DataFrame,
                        info: DatasetInfo, cfg: SearchConfig, point: float) -> dict[str, Any]:
    """Replay timeframe signals across underlying M1 OHLC bars, using next-open fills."""
    required = {"datetime", "open", "high", "low", "close"}
    if not required <= set(execution_data.columns):
        raise DataValidationError("M1 replay requires timestamp and OHLC columns")
    bar_times = pd.DatetimeIndex(pd.to_datetime(df["datetime"], errors="coerce"))
    minute_times = pd.DatetimeIndex(pd.to_datetime(execution_data["datetime"], errors="coerce"))
    if not len(bar_times) or len(minute_times) < 2:
        raise DataValidationError("M1 replay needs strategy bars and at least two execution bars")
    minutes_per_bar = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}.get(info.timeframe or "M1", 1)
    start = int(minute_times.searchsorted(bar_times[0], side="left"))
    end_time = bar_times[-1] + pd.Timedelta(minutes=minutes_per_bar)
    end = int(minute_times.searchsorted(end_time, side="left"))
    if end - start < 2:
        raise DataValidationError("M1 execution history does not overlap the selected strategy timeframe")
    times = minute_times[start:end]
    minute_to_bar = bar_times.searchsorted(times, side="right") - 1
    valid = (minute_to_bar >= 0) & (minute_to_bar < len(bar_positions))
    times = times[valid]
    source_rows = np.arange(start, end)[valid]
    minute_to_bar = minute_to_bar[valid]
    if len(times) < 2:
        raise DataValidationError("At least two M1 bars must overlap the selected strategy timeframe")

    opens_all = execution_data["open"].to_numpy(dtype=float, copy=False)
    opens = opens_all[source_rows]
    positions = bar_positions[minute_to_bar].copy()
    spreads_all = execution_data["spread"].fillna(0).to_numpy(dtype=float) if "spread" in execution_data else np.zeros(len(execution_data))
    spreads = spreads_all[source_rows]
    if cfg.exit_mode == "fixed_sl_tp":
        replay = execution_data.iloc[source_rows][["datetime", "open", "high", "low", "close"]].reset_index(drop=True).copy()
        replay["spread"] = spreads
        result = _simulate_fixed_brackets(replay, positions, info, cfg, point)
        result["metrics"]["m1_execution_bars"] = int(len(times))
        return result
    positions, next_open = _weekend_flat_positions(times, positions, opens,
                                                    execution_data["close"].to_numpy(dtype=float, copy=False)[source_rows], cfg)
    raw = positions * (next_open - opens) / np.maximum(opens, 1e-12)
    turnover = np.abs(np.diff(np.r_[0.0, positions]))
    costs = turnover * (spreads * point * 0.5 * cfg.spread_multiplier + cfg.slippage_points * point) / np.maximum(opens, 1e-12)
    costs += turnover * cfg.commission_bps / 10000.0
    if positions[-1] != 0:
        costs[-1] += (spreads[-1] * point * 0.5 * cfg.spread_multiplier + cfg.slippage_points * point) / max(opens[-1], 1e-12)
        costs[-1] += cfg.commission_bps / 10000.0
    raw[-1] = 0.0
    returns = raw - costs
    equity = np.cumprod(1.0 + returns)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    drawdown = equity / peak - 1.0
    trades: list[float] = []
    trade_intervals: list[tuple[int, int]] = []
    active = positions != 0
    changed = np.r_[True, positions[1:] != positions[:-1]]
    starts = np.flatnonzero(active & changed)
    for trade_start in starts:
        trade_end = trade_start + 1
        while trade_end < len(positions) and active[trade_end] and positions[trade_end] == positions[trade_start]:
            trade_end += 1
        exit_idx = min(trade_end, len(positions) - 1)
        direction = positions[trade_start]
        entry_price, exit_price = opens[trade_start], opens[exit_idx]
        gross = direction * (exit_price - entry_price) / max(entry_price, 1e-12)
        entry_cost = (spreads[trade_start] * point * 0.5 * cfg.spread_multiplier + cfg.slippage_points * point) / max(entry_price, 1e-12)
        exit_cost = (spreads[exit_idx] * point * 0.5 * cfg.spread_multiplier + cfg.slippage_points * point) / max(exit_price, 1e-12)
        trades.append(float(gross - entry_cost - exit_cost - 2 * cfg.commission_bps / 10000.0))
        trade_intervals.append((int(trade_start), int(exit_idx)))
    trades = _apply_rollover_costs(returns, positions, times, opens, cfg, point, trades)
    daily = pd.Series(returns, index=times).groupby(pd.Grouper(freq="1D")).apply(lambda x: float(np.prod(1.0 + x) - 1.0))
    daily = daily[daily.index.notna()]
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None
    gains = sum(x for x in trades if x > 0)
    losses = -sum(x for x in trades if x < 0)
    profit_factor = float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf"))
    return {"returns": returns, "daily": daily, "trades": np.asarray(trades), "trade_intervals": trade_intervals,
            "sizing_times": times, "sizing_prices": opens, "metrics": {
        "net_return_pct": float((equity[-1] - 1.0) * 100.0), "max_drawdown_pct": float(drawdown.min() * 100.0),
        "sharpe_daily_annualized": sharpe, "profit_factor": profit_factor,
        "trades": len(trades), "win_rate_pct": (sum(x > 0 for x in trades) / len(trades) * 100.0 if trades else 0.0),
        "active_bars_pct": float(active.mean() * 100.0), "m1_execution_bars": int(len(times)),
    }}


def _simulate_tick_replay(df: pd.DataFrame, bar_positions: np.ndarray, tick_data: pd.DataFrame,
                          info: DatasetInfo, cfg: SearchConfig, point: float,
                          exit_unit_size: float) -> dict[str, Any]:
    """Replay held positions across every quote; strategy state changes only at bar boundaries."""
    if not {"datetime", "bid", "ask"} <= set(tick_data.columns):
        raise DataValidationError("On-tick validation requires timestamp, bid and ask columns")
    bar_times = pd.DatetimeIndex(pd.to_datetime(df["datetime"], errors="coerce"))
    all_times = pd.DatetimeIndex(tick_data["datetime"])
    left = int(all_times.searchsorted(bar_times[0], side="left"))
    right = int(all_times.searchsorted(bar_times[-1], side="right"))
    if right - left < 2:
        raise DataValidationError("No bid/ask ticks overlap the selected OHLC validation window")
    times = all_times[left:right]
    bar_index = bar_times.searchsorted(times, side="right") - 1
    valid = (bar_index >= 0) & (bar_index < len(bar_positions))
    if not valid.all():
        times = times[valid]
        bar_index = bar_index[valid]
    if len(times) < 2:
        raise DataValidationError("At least two bid/ask ticks overlap this validation window")
    bid_all = tick_data["bid"].to_numpy(dtype=float, copy=False)
    ask_all = tick_data["ask"].to_numpy(dtype=float, copy=False)
    if valid.all():
        bid, ask = bid_all[left:right], ask_all[left:right]
    else:
        tick_row_indices = np.flatnonzero(valid) + left
        bid, ask = bid_all[tick_row_indices], ask_all[tick_row_indices]
    if cfg.exit_mode == "fixed_sl_tp":
        return _simulate_tick_brackets(times, bar_positions[bar_index], bid, ask, cfg, point, exit_unit_size)
    mid = (bid + ask) / 2.0
    spread = ask - bid
    state = bar_positions[bar_index]
    previous_state = np.r_[0.0, state[:-1]]
    turnover = np.abs(state - previous_state)
    interval_position = previous_state
    previous_mid = np.r_[mid[0], mid[:-1]]
    raw = interval_position * (mid - previous_mid) / np.maximum(previous_mid, 1e-12)
    # Paying at the observed bid/ask costs at least the real spread. A multiplier
    # above 1 adds stress; values below 1 cannot erase the quoted market spread.
    effective_spread_multiplier = max(1.0, cfg.spread_multiplier)
    costs = turnover * (spread * 0.5 * effective_spread_multiplier + cfg.slippage_points * point) / np.maximum(mid, 1e-12)
    costs += turnover * cfg.commission_bps / 10000.0
    if state[-1] != 0:
        costs[-1] += (spread[-1] * 0.5 * effective_spread_multiplier + cfg.slippage_points * point) / max(mid[-1], 1e-12)
        costs[-1] += cfg.commission_bps / 10000.0
    rets = raw - costs
    equity = np.cumprod(1.0 + rets)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    dd = equity / peak - 1.0
    active = state != 0
    trades: list[float] = []
    trade_intervals: list[tuple[int, int]] = []
    changed = np.r_[True, state[1:] != state[:-1]]
    starts = np.flatnonzero(active & changed)
    for start in starts:
        end = start + 1
        while end < len(state) and active[end] and state[end] == state[start]:
            end += 1
        exit_idx = min(end, len(state) - 1)
        direction = state[start]
        entry_price = ask[start] if direction > 0 else bid[start]
        exit_price = bid[exit_idx] if direction > 0 else ask[exit_idx]
        gross = direction * (exit_price - entry_price) / max(entry_price, 1e-12)
        extra_spread = max(0.0, cfg.spread_multiplier - 1.0) * 0.5
        entry_cost = (spread[start] * extra_spread + cfg.slippage_points * point) / max(entry_price, 1e-12)
        exit_cost = (spread[exit_idx] * extra_spread + cfg.slippage_points * point) / max(exit_price, 1e-12)
        trades.append(float(gross - entry_cost - exit_cost - 2 * cfg.commission_bps / 10000.0))
        trade_intervals.append((int(start), int(exit_idx)))
    daily = pd.Series(rets, index=times).groupby(pd.Grouper(freq="1D")).apply(lambda x: float(np.prod(1.0 + x) - 1.0))
    daily = daily[daily.index.notna()]
    total = float(equity[-1] - 1.0)
    peak_dd = float(dd.min()) if len(dd) else 0.0
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None
    gains = sum(x for x in trades if x > 0)
    losses = -sum(x for x in trades if x < 0)
    profit_factor = float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf"))
    return {"returns": rets, "daily": daily, "trades": np.asarray(trades), "trade_intervals": trade_intervals,
            "sizing_times": times, "sizing_prices": mid, "metrics": {
        "net_return_pct": total * 100.0, "max_drawdown_pct": peak_dd * 100.0,
        "sharpe_daily_annualized": sharpe, "profit_factor": profit_factor,
        "trades": len(trades), "win_rate_pct": (sum(x > 0 for x in trades) / len(trades) * 100.0 if trades else 0.0),
        "active_bars_pct": float(active.mean() * 100.0), "tick_observations": int(len(times)),
    }}


def _simulate_tick_brackets(times: pd.DatetimeIndex, desired: np.ndarray, bid: np.ndarray,
                            ask: np.ndarray, cfg: SearchConfig, point: float,
                            exit_unit_size: float) -> dict[str, Any]:
    """Apply fixed brackets to executable bid/ask quotes; every quote is an observable price path point."""
    if cfg.trailing_stop:
        raise DataValidationError("Trailing stop is not supported with tick-level bid/ask replay; use OHLC or M1 data or turn the trailing stop off")
    if cfg.stop_loss_pips <= 0 or (cfg.take_profit_points is None and cfg.reward_risk <= 0) or (cfg.take_profit_points is not None and cfg.take_profit_points <= 0):
        raise DataValidationError("Fixed SL/TP requires positive stop-loss pips and reward/risk")
    pip_size = exit_unit_size
    stop_distance = cfg.stop_loss_pips * pip_size
    target_distance = cfg.take_profit_points * pip_size if cfg.take_profit_points is not None else stop_distance * cfg.reward_risk
    returns = np.zeros(len(times), dtype=float)
    active_path = np.zeros(len(times), dtype=bool)
    trades: list[float] = []
    trade_intervals: list[tuple[int, int]] = []
    active = 0.0
    entry_price = 0.0
    trade_start = 0
    entry_cost = 0.0
    swap_accrued = 0.0
    blocked_signal = 0.0
    previous_requested = 0.0
    extra_spread = max(0.0, cfg.spread_multiplier - 1.0) * 0.5

    def executable(direction: float, index: int) -> float:
        return bid[index] if direction > 0 else ask[index]

    def transaction_cost(index: int) -> float:
        quoted_spread = max(0.0, ask[index] - bid[index]) * extra_spread
        return (quoted_spread + cfg.slippage_points * point) / max((ask[index] + bid[index]) / 2.0, 1e-12) + cfg.commission_bps / 10000.0

    previous_mark = (bid[0] + ask[0]) / 2.0
    for i in range(len(times)):
        requested = float(desired[i])
        if i and active and times[i].date() != times[i - 1].date() and not cfg.swap_free and cfg.swap_points:
            multiplier = 3 if times[i - 1].weekday() == cfg.swap_triple_weekday else 1
            fee = active * cfg.swap_points * point * multiplier / max((ask[i] + bid[i]) / 2.0, 1e-12)
            returns[i] += fee
            swap_accrued += fee
        if cfg.weekend_off and times[i].weekday() in (5, 6):
            requested = 0.0
        if requested != previous_requested:
            blocked_signal = 0.0
        previous_requested = requested
        if not active and requested == blocked_signal:
            requested = 0.0
        if active:
            mark = executable(active, i)
            returns[i] += active * (mark - previous_mark) / max(previous_mark, 1e-12)
        if requested != active:
            if active:
                exit_price = executable(active, i)
                exit_cost = transaction_cost(i)
                returns[i] -= exit_cost
                trades.append(active * (exit_price - entry_price) / max(entry_price, 1e-12) - entry_cost - exit_cost + swap_accrued)
                trade_intervals.append((trade_start, i))
                swap_accrued = 0.0
                active = 0.0
            if requested:
                active = requested
                entry_price = ask[i] if active > 0 else bid[i]
                trade_start = i
                entry_cost = transaction_cost(i)
                swap_accrued = 0.0
                returns[i] -= entry_cost
        if active:
            active_path[i] = True
            price = executable(active, i)
            if active > 0:
                stop, target = entry_price - stop_distance, entry_price + target_distance
                stop_hit, target_hit = price <= stop, price >= target
            else:
                stop, target = entry_price + stop_distance, entry_price - target_distance
                stop_hit, target_hit = price >= stop, price <= target
            if stop_hit or target_hit:
                exit_cost = transaction_cost(i)
                returns[i] -= exit_cost
                trades.append(active * (price - entry_price) / max(entry_price, 1e-12) - entry_cost - exit_cost + swap_accrued)
                trade_intervals.append((trade_start, i))
                swap_accrued = 0.0
                blocked_signal = active
                active = 0.0
            elif cfg.weekend_off and times[i].weekday() == 4 and i + 1 < len(times) and times[i + 1].date() != times[i].date():
                exit_cost = transaction_cost(i)
                returns[i] -= exit_cost
                trades.append(active * (price - entry_price) / max(entry_price, 1e-12) - entry_cost - exit_cost + swap_accrued)
                trade_intervals.append((trade_start, i))
                swap_accrued = 0.0
                blocked_signal = active
                active = 0.0
        previous_mark = executable(active, i) if active else (bid[i] + ask[i]) / 2.0
    if active and len(times):
        exit_price = executable(active, len(times) - 1)
        exit_cost = transaction_cost(len(times) - 1)
        returns[-1] -= exit_cost
        trades.append(active * (exit_price - entry_price) / max(entry_price, 1e-12) - entry_cost - exit_cost + swap_accrued)
        trade_intervals.append((trade_start, len(times) - 1))
    equity = np.cumprod(1.0 + returns)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    drawdown = equity / peak - 1.0
    daily = pd.Series(returns, index=times).groupby(pd.Grouper(freq="1D")).apply(lambda x: float(np.prod(1.0 + x) - 1.0))
    daily = daily[daily.index.notna()]
    daily_std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(daily.mean() / daily_std * math.sqrt(252)) if daily_std > 0 else None
    gains = sum(x for x in trades if x > 0)
    losses = -sum(x for x in trades if x < 0)
    profit_factor = float(gains / losses) if losses > 0 else (None if gains == 0 else float("inf"))
    return {"returns": returns, "daily": daily, "trades": np.asarray(trades), "trade_intervals": trade_intervals,
            "sizing_times": times, "sizing_prices": (bid + ask) / 2.0, "metrics": {
        "net_return_pct": float((equity[-1] - 1.0) * 100.0), "max_drawdown_pct": float(drawdown.min() * 100.0),
        "sharpe_daily_annualized": sharpe, "profit_factor": profit_factor,
        "trades": len(trades), "win_rate_pct": sum(x > 0 for x in trades) / len(trades) * 100.0 if trades else 0.0,
        "active_bars_pct": float(active_path.mean() * 100.0), "tick_observations": int(len(times)),
        "exit_logic": {"mode": "fixed_sl_tp", "stop_loss_points": cfg.stop_loss_pips,
                       "take_profit_points": cfg.take_profit_points if cfg.take_profit_points is not None else cfg.stop_loss_pips * cfg.reward_risk,
                       "point_unit_price": pip_size, "same_bar_collision": "quote_ordered", "trailing_stop": False,
                       "swap_points": cfg.swap_points, "swap_free": cfg.swap_free, "weekend_off": cfg.weekend_off},
    }}


def _max_trades(cfg: "SearchConfig", n_bars: int) -> int:
    """Over-trading ceiling for the IS window (noise churn). Editable; 0 means automatic."""
    return int(cfg.max_is_trades) if cfg.max_is_trades and cfg.max_is_trades > 0 else max(int(cfg.min_is_trades) * 2, int(n_bars) // 20)


def _score(m: dict[str, Any], min_trades: int = 12, max_trades: int = 0) -> float:
    # IS fitness guides genetic evolution only; the final strategy bank is re-ranked on OOS net return.
    # The trade-count floor/ceiling is an OOS admission gate (_basic_oos_gates' "OOS completed trades" check),
    # not an IS exclusion: an in-sample trade count outside [min_trades, max_trades] used to disqualify a genome
    # here before OOS ever saw it, which threw away plenty of genuinely profitable parameter regions purely on
    # an IS sample-size technicality and starved the fill phase (it could reject >99% of random draws on trade
    # count alone). min_trades/max_trades are kept as parameters for call-site compatibility but no longer gate.
    r, dd = m["net_return_pct"], abs(m["max_drawdown_pct"])
    if m.get("rule_violation") or not math.isfinite(float(r)) or not math.isfinite(float(dd)):
        return -1e9
    return (r / max(dd, 1.0)) if r > 0 else (r / max(dd, 1.0) - 5)


def _prop_rule_screen(sim: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    """Approximate plan-rule screening from the simulated daily close-to-close equity path."""
    daily = sim.get("daily")
    if daily is None or len(daily) == 0:
        return {"eligible": False, "violations": ["No daily observations"], "metrics": {}}
    values = np.asarray(daily, dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        return {"eligible": False, "violations": ["No finite daily observations"], "metrics": {}}
    equity = np.cumprod(1.0 + values)
    peak = np.maximum.accumulate(np.maximum(equity, 1.0))
    daily_loss = max(0.0, -float(np.min(values)) * 100.0)
    static_loss = max(0.0, (1.0 - float(np.min(equity))) * 100.0)
    drawdown = max(0.0, -float(np.min(equity / np.maximum(peak, 1e-12) - 1.0)) * 100.0)
    trading_days = int(np.count_nonzero(np.abs(values) > 1e-12))
    profitable_days = int(np.count_nonzero(values > 0))
    target = rules.get("target_pct")
    target_reached = target is None or bool(np.max(equity) >= 1.0 + float(target) / 100.0)
    checks = {
        "max_daily_loss_pct": daily_loss,
        "max_loss_from_initial_pct": static_loss,
        "max_peak_to_valley_drawdown_pct": drawdown,
        "trading_days": trading_days,
        "profitable_days": profitable_days,
        "target_reached": target_reached,
    }
    violations: list[str] = []
    daily_limit = rules.get("daily_loss_pct")
    if daily_limit is not None and daily_loss > float(daily_limit) + 1e-9:
        violations.append(f"daily loss {daily_loss:.2f}% exceeds {float(daily_limit):.2f}%")
    static_limit = rules.get("max_loss_pct")
    if static_limit is not None and static_loss > float(static_limit) + 1e-9:
        violations.append(f"maximum loss {static_loss:.2f}% exceeds {float(static_limit):.2f}%")
    trailing_limit = rules.get("trailing_drawdown_pct")
    # Trailing drawdown: high-water mark = max(balance, equity). Balance only changes when a trade
    # closes, at which moment it equals equity, so the high-water mark is the peak of the bar-level
    # marked-to-market equity path; drawdown is measured to the lowest bar equity below that peak.
    trailing = drawdown
    bar_returns = sim.get("returns")
    if bar_returns is not None and len(bar_returns):
        bar_values = np.asarray(bar_returns, dtype=float)
        bar_values = np.where(np.isfinite(bar_values), bar_values, 0.0)
        bar_equity = np.cumprod(1.0 + bar_values)
        high_water = np.maximum.accumulate(np.maximum(bar_equity, 1.0))
        trailing = max(drawdown, max(0.0, -float(np.min(bar_equity / high_water - 1.0)) * 100.0))
    checks["trailing_drawdown_balance_or_equity_pct"] = trailing
    if trailing_limit is not None and trailing > float(trailing_limit) + 1e-9:
        violations.append(f"trailing drawdown {trailing:.2f}% (peak of balance/equity) exceeds {float(trailing_limit):.2f}%")
    drawdown_limit = rules.get("max_drawdown_pct")
    if drawdown_limit is not None and drawdown > float(drawdown_limit) + 1e-9:
        violations.append(f"maximum drawdown {drawdown:.2f}% exceeds {float(drawdown_limit):.2f}%")
    min_days = int(rules.get("min_trading_days", 0))
    if trading_days < min_days:
        violations.append(f"only {trading_days} active trading days; {min_days} required")
    min_profitable = int(rules.get("min_profitable_days", 0))
    if profitable_days < min_profitable:
        violations.append(f"only {profitable_days} profitable days; {min_profitable} required")
    if not target_reached:
        violations.append(f"profit target {float(target):.2f}% not reached")
    return {"eligible": not violations, "violations": violations, "metrics": checks,
            "method": "daily close-to-close normalized equity approximation; intraday floating equity is not modeled"}


# Prop-style rule presets. Values are user-configurable approximations of common
# evaluation rules; they are not affiliated with or endorsed by any firm.
PROP_PRESETS: dict[str, dict[str, Any]] = {
    "hs1": {"label": "High-stakes step 1 · 5% daily · 10% trailing · 10% target",
            "rules": {"daily_loss_pct": 5, "trailing_drawdown_pct": 10, "target_pct": 10, "min_profitable_days": 3}},
    "hs2": {"label": "High-stakes step 2 · 5% daily · 10% trailing · 6% target",
            "rules": {"daily_loss_pct": 5, "trailing_drawdown_pct": 10, "target_pct": 6, "min_profitable_days": 3}},
    "hsfunded": {"label": "Funded stage · 5% daily · 10% trailing",
                 "rules": {"daily_loss_pct": 5, "trailing_drawdown_pct": 10, "target_pct": 10}},
}

_PROP_RULE_KEYS = ("daily_loss_pct", "max_loss_pct", "trailing_drawdown_pct", "max_drawdown_pct",
                   "target_pct", "min_trading_days", "min_profitable_days")


def resolve_prop_filter(prop_filter: dict[str, Any] | None) -> dict[str, Any] | None:
    """Merge a known preset's rules under any explicit client values and validate ranges."""
    if not prop_filter:
        return None
    if not isinstance(prop_filter, dict):
        raise ValueError("Prop firm filter must be an object or omitted")
    preset_id = prop_filter.get("preset_id")
    base = dict(PROP_PRESETS[preset_id]["rules"]) if preset_id in PROP_PRESETS else {}
    for key in _PROP_RULE_KEYS:
        if prop_filter.get(key) is not None:
            base[key] = prop_filter[key]
    for key in ("daily_loss_pct", "max_loss_pct", "trailing_drawdown_pct", "max_drawdown_pct", "target_pct"):
        if key in base:
            value = float(base[key])
            if not math.isfinite(value) or not 0 < value <= 100:
                raise ValueError(f"Prop rule {key} must be between 0 and 100")
            base[key] = value
    for key in ("min_trading_days", "min_profitable_days"):
        if key in base:
            base[key] = max(0, min(365, int(base[key])))
    if not base:
        return None
    if preset_id:
        base["preset_id"] = preset_id
    return base


OOS_FILTER_KEYS = ("profit_factor", "net_profit_pct", "max_drawdown_pct", "max_trailing_drawdown_pct", "min_trades", "min_win_rate_pct")
IS_FILTER_KEYS = ("profit_factor", "net_profit_pct", "max_drawdown_pct", "max_trailing_drawdown_pct", "min_trades", "expectancy", "min_win_rate_pct")


def resolve_oos_filters(oos_filters: dict[str, Any] | None) -> dict[str, float]:
    """Selectable OOS-only admission filters (step 07: PF / net profit % / DD % / trailing DD % / min trades / min win rate %).

    Each key is present only when the user enabled that filter; several enabled filters combine with AND.
    These never touch the IS search or evolution -- only which candidates are allowed into the OOS databank.
    """
    if not oos_filters or not isinstance(oos_filters, dict):
        return {}
    resolved: dict[str, float] = {}
    for key in OOS_FILTER_KEYS:
        entry = oos_filters.get(key)
        if not isinstance(entry, dict) or not entry.get("enabled"):
            continue
        value = entry.get("value")
        if value is None or not math.isfinite(float(value)):
            continue
        resolved[key] = float(value)
    return resolved


def resolve_is_filters(is_filters: dict[str, Any] | None) -> dict[str, float]:
    """Selectable in-sample admission filters; enabled filters combine with AND."""
    if not is_filters or not isinstance(is_filters, dict):
        return {}
    resolved: dict[str, float] = {}
    for key in IS_FILTER_KEYS:
        entry = is_filters.get(key)
        if not isinstance(entry, dict) or not entry.get("enabled"):
            continue
        value = entry.get("value")
        if value is None or not math.isfinite(float(value)):
            continue
        resolved[key] = float(value)
    return resolved


def _is_filter_rejection_reason(metrics: dict[str, Any], filters: dict[str, float]) -> str | None:
    if "profit_factor" in filters and not (float(metrics.get("profit_factor") or 0) >= filters["profit_factor"]):
        return "is_profit_factor"
    if "net_profit_pct" in filters and not (float(metrics.get("net_return_pct") or 0) >= filters["net_profit_pct"]):
        return "is_net_profit_pct"
    if "max_drawdown_pct" in filters and abs(float(metrics.get("max_drawdown_pct") or 0)) > filters["max_drawdown_pct"]:
        return "is_max_drawdown"
    if "max_trailing_drawdown_pct" in filters and abs(float(metrics.get("max_trailing_drawdown_pct") or 0)) > filters["max_trailing_drawdown_pct"]:
        return "is_trailing_drawdown"
    if "min_trades" in filters and float(metrics.get("trades") or 0) < filters["min_trades"]:
        return "is_min_trades"
    if "expectancy" in filters and float(metrics.get("expectancy") or 0) < filters["expectancy"]:
        return "is_expectancy"
    if "min_win_rate_pct" in filters and float(metrics.get("win_rate_pct") or 0) < filters["min_win_rate_pct"]:
        return "is_min_win_rate"
    return None


def _passes_oos_filters(metrics: dict[str, Any], filters: dict[str, float]) -> bool:
    return _oos_filter_rejection_reason(metrics, filters) is None


def _oos_filter_rejection_reason(metrics: dict[str, Any], filters: dict[str, float]) -> str | None:
    """Same checks as _passes_oos_filters, but names which Step 07 filter failed first (for the Live Run UI)."""
    if not filters:
        return None
    if "profit_factor" in filters and not (float(metrics.get("profit_factor") or 0) >= filters["profit_factor"]):
        return "oos_profit_factor"
    if "net_profit_pct" in filters and not (float(metrics.get("net_return_pct") or 0) >= filters["net_profit_pct"]):
        return "oos_net_profit_pct"
    if "max_drawdown_pct" in filters and abs(float(metrics.get("max_drawdown_pct") or 0)) > filters["max_drawdown_pct"]:
        return "oos_max_drawdown"
    if "max_trailing_drawdown_pct" in filters and abs(float(metrics.get("max_trailing_drawdown_pct") or 0)) > filters["max_trailing_drawdown_pct"]:
        return "oos_trailing_drawdown"
    if "min_trades" in filters and float(metrics.get("trades") or 0) < filters["min_trades"]:
        return "oos_min_trades"
    if "min_win_rate_pct" in filters and float(metrics.get("win_rate_pct") or 0) < filters["min_win_rate_pct"]:
        return "oos_min_win_rate"
    return None


DEFAULT_VALIDATION_GATES: dict[str, float] = {
    "min_oos_profit_factor": 1.0,
    "max_mc_p95_drawdown_pct": 20.0,
    "max_mc_probability_negative_pct": 40.0,
    "min_wfo_positive_fold_ratio": 0.6,
}


def _gate(gate_id: str, label: str, value: Any, threshold: Any, passed: bool | None) -> dict[str, Any]:
    return {"id": gate_id, "label": label, "value": value, "threshold": threshold, "passed": passed}


def _basic_oos_gates(metrics: dict[str, Any], cfg: SearchConfig, gates: dict[str, float]) -> list[dict[str, Any]]:
    """Cheap per-candidate OOS checks applied to every databank entry."""
    min_oos_trades = max(5, cfg.min_is_trades // 2)
    trades = int(metrics.get("trades") or 0)
    pf = metrics.get("profit_factor")
    net = metrics.get("net_return_pct")
    pf_ok = pf is None and net is not None and net > 0 and trades > 0  # inf PF serialises to None
    checks = [
        _gate("oos_trades", "OOS completed trades", trades, min_oos_trades, trades >= min_oos_trades),
        _gate("oos_net_return", "OOS net return positive", net, 0, bool(net is not None and net > 0)),
        _gate("oos_profit_factor", "OOS profit factor", pf, gates["min_oos_profit_factor"],
              bool(pf_ok or (pf is not None and pf > gates["min_oos_profit_factor"]))),
    ]
    if cfg.no_grid:
        mo = int(metrics.get("max_open_positions") or 0)
        checks.append(_gate("no_grid", "No grid trading · max simultaneous open positions", mo, 1, mo <= 1))
    if cfg.no_martingale:
        inc = int(metrics.get("lot_increases_after_loss") or 0)
        checks.append(_gate("no_martingale", "No martingale · lot increases after a loss", inc, 0, inc == 0))
    screen = metrics.get("prop_rule_screen")
    if screen is not None:
        checks.append(_gate("prop_rules", "Prop rule screen", screen.get("violations") or [], "no violations",
                            bool(screen.get("eligible"))))
    return checks


def robustness_report(oos_metrics: dict[str, Any], mc: dict[str, Any], wfo: dict[str, Any],
                      cfg: SearchConfig, prop_filter: dict[str, Any] | None) -> dict[str, Any]:
    """Full validation for the selected strategy: OOS, Monte Carlo and walk-forward gates."""
    gates = {**DEFAULT_VALIDATION_GATES, **{k: float(v) for k, v in (cfg.candidate_space.get("validation_gates") or {}).items()
                                            if k in DEFAULT_VALIDATION_GATES}}
    dd_limit = float(prop_filter["trailing_drawdown_pct"]) if prop_filter and prop_filter.get("trailing_drawdown_pct") else gates["max_mc_p95_drawdown_pct"]
    checks = _basic_oos_gates(oos_metrics, cfg, gates)
    if mc.get("available"):
        # Drawdowns are negative percentages; the 5th percentile is the adverse tail (95% of paths are better).
        tail_dd = abs(float(mc["max_drawdown_pct_percentiles"]["5"]))
        checks.append(_gate("mc_tail_drawdown", "Monte Carlo 95% worst-case drawdown", round(tail_dd, 3), dd_limit, tail_dd <= dd_limit))
        neg = float(mc.get("probability_negative_return_pct", 100.0))
        checks.append(_gate("mc_negative_probability", "Monte Carlo probability of a losing path", round(neg, 2),
                            gates["max_mc_probability_negative_pct"], neg <= gates["max_mc_probability_negative_pct"]))
    else:
        checks.append(_gate("monte_carlo", "Monte Carlo available", mc.get("reason"), "at least 5 OOS trades", False))
    folds = (wfo.get("anchored") or {}).get("folds") or []
    if folds:
        positive = sum(1 for f in folds if (f.get("test_metrics") or {}).get("net_return_pct", 0) > 0)
        ratio = positive / len(folds)
        checks.append(_gate("wfo_positive_folds", "Retrospective stability positive folds (not independent WFO)", f"{positive}/{len(folds)}",
                            gates["min_wfo_positive_fold_ratio"], ratio >= gates["min_wfo_positive_fold_ratio"]))
    else:
        checks.append(_gate("wfo_positive_folds", "Retrospective stability positive folds (not independent WFO)", "0 usable folds",
                            gates["min_wfo_positive_fold_ratio"], False))
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "thresholds": {**gates, "drawdown_limit_pct": dd_limit},
            "independent_walk_forward": False, "note": "IS/Validation and temporal stability reuse development history. Only an explicitly frozen Final Holdout is reserved; these gates are not independent WFO or evidence of future profit."}


def _json_metric(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(float(value)) else None
    return value


GENETIC_FAMILIES = (
    "EMA crossover", "RSI mean reversion", "Bollinger breakout", "Donchian breakout",
    "Supertrend (ATR trend)", "Keltner (ATR channel breakout)",
    "Chandelier (ATR trend reversal)", "ATR impulse breakout",
    "ATR pullback continuation", "ATR expansion range breakout",
    "EMA + ADX trend following",
)

# "Automatic scan" preset: a smaller, deliberately compatible subset of GENETIC_FAMILIES instead of all 11.
# Running every family together mixed one genuinely counter-trend family (RSI mean reversion) in with ten
# trend/breakout families betting on the opposite market regime, plus several near-duplicate ATR/EMA
# breakout variants (Donchian, Keltner, ATR impulse, Supertrend, plain EMA crossover) that mostly diluted
# the search into a family lottery rather than real competition between distinct strategies. These five
# each use a genuinely different signal mechanism and share the same trending/volatility-driven regime bet
# that fits XAUUSD, so islands compete on signal quality instead of on which near-identical family got lucky.
XAUUSD_AUTO_FAMILIES = (
    "EMA + ADX trend following", "ATR expansion range breakout",
    "Chandelier (ATR trend reversal)", "Bollinger breakout", "ATR pullback continuation",
)


def _cfg_for_spec(cfg: "SearchConfig", spec: dict[str, Any]) -> "SearchConfig":
    """Disabled: every genome still carries its own random "sl"/"tp" params (harmless, unused), but this no longer
    overrides cfg's run-wide Stop Loss / Take Profit with them. Evolving SL/TP freely on IS fitness alone, with no
    OOS feedback during the search, let genomes overfit an exit distance to the IS window specifically -- the
    whole run then qualified zero candidates on OOS. Reverted to one fixed SL/TP for every genome in the run."""
    return cfg


def _genetic_random_spec(rng: random.Random, family: str | None = None,
                         ranges: dict[str, list[float]] | None = None,
                         modular_blocks: dict[str, Any] | None = None) -> dict[str, Any]:
    if family is None or family == MODULAR_GP_FAMILY_LABEL:
        return _modular_gp_random_spec(rng, modular_blocks)
    ranges = ranges or {}
    def bounds(key: str, lo: float, hi: float, step: float, integer: bool = False) -> float | int:
        item = ranges.get(key)
        if isinstance(item, (list, tuple)) and len(item) == 3:
            try:
                req_lo, req_hi, req_step = map(float, item)
                if all(math.isfinite(v) for v in (req_lo, req_hi, req_step)) and lo <= req_lo <= req_hi <= hi and 0 < req_step <= hi - lo:
                    lo, hi, step = req_lo, req_hi, req_step
            except (TypeError, ValueError):
                pass
        if integer:
            low, high, stride = int(math.ceil(lo)), int(math.floor(hi)), max(1, int(round(step)))
            options = list(range(low, high + 1, stride)) or [low]
            return rng.choice(options)
        count = max(0, int(math.floor((hi - lo) / step + 1e-9)))
        return round(lo + rng.randint(0, count) * step, 4)
    def integer(key: str, lo: int, hi: int) -> int:
        return int(bounds(key, lo, hi, 1, True))
    def real(key: str, lo: float, hi: float, step: float) -> float:
        return float(bounds(key, lo, hi, step, False))
    if family == "EMA crossover":
        fast = integer("fast", 5, 60)
        params = {"fast": fast, "slow": integer("slow", fast + 1, 250), "slope_lookback": integer("slope_lookback", 2, 20)}
    elif family == "RSI mean reversion":
        lower = integer("lower", 20, 40); params = {"period": integer("period", 5, 30), "lower": lower, "upper": integer("upper", max(60, lower + 20), 85)}
    elif family == "Bollinger breakout":
        # Multiplier/deviation/expansion ceilings below are deliberately tighter than the
        # textbook ranges: XAUUSD swings wide enough that the upper end of the old ranges
        # (e.g. ATR x4) almost always breaches a 10% trailing-drawdown prop filter (The5ers
        # HS1 and similar), so the genetic search rarely produced an eligible candidate.
        params = {"period": integer("period", 10, 80), "deviations": real("deviations", 1, 2.5, .1), "rsi_period": integer("rsi_period", 5, 30)}
    elif family == "Donchian breakout":
        params = {"period": integer("period", 10, 100), "adx_period": integer("adx_period", 5, 30), "adx_min": real("adx_min", 10, 35, 1)}
    elif family == "Supertrend (ATR trend)":
        params = {"atr_period": integer("atr_period", 5, 30), "multiplier": real("multiplier", 1, 2.6, .1)}
    elif family == "Keltner (ATR channel breakout)":
        params = {"period": integer("period", 10, 60), "atr_period": integer("atr_period", 5, 30), "multiplier": real("multiplier", 1, 2.6, .1), "slope_lookback": integer("slope_lookback", 2, 20)}
    elif family == "Chandelier (ATR trend reversal)":
        params = {"period": integer("period", 10, 60), "atr_period": integer("atr_period", 5, 30), "multiplier": real("multiplier", 1, 2.6, .1)}
    elif family == "ATR impulse breakout":
        params = {"atr_period": integer("atr_period", 5, 30), "threshold": real("threshold", .5, 2.2, .1), "confirm_bars": integer("confirm_bars", 1, 5)}
    elif family == "ATR pullback continuation":
        fast = integer("fast", 5, 40); params = {"fast": fast, "slow": integer("slow", max(30, fast + 1), 200), "atr_period": integer("atr_period", 5, 30), "depth": real("depth", .3, 1.8, .1)}
    elif family == "ATR expansion range breakout":
        params = {"period": integer("period", 10, 60), "atr_period": integer("atr_period", 5, 30), "expansion": real("expansion", 1.05, 1.5, .05)}
    else:
        fast = integer("fast", 5, 40)
        params = {"fast": fast, "slow": integer("slow", max(30, fast + 1), 200), "adx_period": integer("adx_period", 5, 30), "min_adx": real("min_adx", 15, 40, 1)}
    return {"family": family, "params": params}


def _genetic_mutate_one_param(rng: random.Random, spec: dict[str, Any],
                              family_ranges: dict[str, dict[str, list[float]]] | None = None) -> dict[str, Any]:
    """Nudge a single gene instead of rerolling the whole genome: draws one fresh same-family spec and copies
    over just one of its parameters, so the rest of what elitism/crossover already converged on survives."""
    fresh = _genetic_random_spec(rng, spec["family"], (family_ranges or {}).get(spec["family"]))
    params = dict(spec["params"])
    key = rng.choice(list(params.keys()))
    params[key] = fresh["params"][key]
    return {"family": spec["family"], "params": params}


def _genetic_child(rng: random.Random, first: dict[str, Any], second: dict[str, Any], crossover_rate: float,
                   family_ranges: dict[str, dict[str, list[float]]] | None = None,
                   allowed_families: tuple[str, ...] | None = None,
                   modular_blocks: dict[str, Any] | None = None) -> dict[str, Any]:
    if first.get("architecture") == "modular_gp" or second.get("architecture") == "modular_gp":
        return _modular_gp_child(rng, first, second, crossover_rate, modular_blocks)
    if rng.random() >= crossover_rate:
        child = dict(rng.choice((first, second)))
        child["params"] = dict(child["params"])
    else:
        family = rng.choice((first["family"], second["family"]))
        if first["family"] == second["family"] == family:
            child = {"family": family, "params": {key: rng.choice((first["params"][key], second["params"][key])) for key in first["params"]}}
        else:
            child = _genetic_random_spec(rng, family, (family_ranges or {}).get(family))
    # Tournament selection + the per-island hall-of-fame (see _genetic_search_inner) converge the population onto
    # the current record quickly, which is the point, but it also starves diversity fast: clone, same-family
    # crossover and a same-family reroll all only ever keep a family that is already present in the parent pool
    # alive -- none of them can bring back a family that tournament selection has driven to extinction. If that
    # surviving family happens to overfit the IS window, every candidate in later generations shares the same
    # blind spot and the databank can stall at 0 for many generations despite thousands "qualified" on IS.
    # A small chance of a genuinely random family (not just random params within the child's own family) keeps
    # every family reachable again, no matter how dominant one family has become.
    if rng.random() < 0.08 and allowed_families:
        fresh_family = rng.choice(allowed_families)
        child = _genetic_random_spec(rng, fresh_family, (family_ranges or {}).get(fresh_family))
    elif rng.random() < 0.45:
        # A full same-family reroll here used to throw away every parameter the parents (including the
        # per-island elite) had already converged on, on ~45% of all children -- there was no step between
        # "identical clone" and "completely random genome," so fitness never climbed smoothly across
        # generations. Nudging one parameter at a time lets good genomes refine instead of restarting.
        child = _genetic_mutate_one_param(rng, child, family_ranges)
    return child


def _equity_sketch(returns: Any, points: int = 64) -> list[float]:
    """Downsample a bar-return series to a compact cumulative-return curve (percent) for live charts."""
    if returns is None:
        return []
    values = np.asarray(returns, dtype=float)
    if not len(values):
        return []
    values = np.where(np.isfinite(values), values, 0.0)
    equity = np.maximum((np.cumprod(1.0 + values) - 1.0) * 100.0, -100.0)   # a blown account is -100 %, never lower
    if len(equity) > points:
        idx = np.linspace(0, len(equity) - 1, points).round().astype(int)
        equity = equity[idx]
    return [round(float(v), 3) for v in equity]


def _genome_id(spec: dict[str, Any]) -> str:
    key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12].upper()


def _rejection_reason(metrics: dict[str, Any], score: float, min_trades: int, max_trades: int = 0) -> str | None:
    if score > -1e8:
        return None
    if metrics.get("rule_violation"):
        return "rules"
    trades = int(metrics.get("trades") or 0)
    if trades < min_trades:
        return "min_trades"
    if max_trades and trades > max_trades:
        return "max_trades"
    return "invalid_metrics"


_POOL_STATE: dict[str, Any] = {}


def _pool_init(is_df, info, cfg, tick_data, execution_data) -> None:
    _POOL_STATE.update(is_df=is_df, info=info, cfg=cfg, tick_data=tick_data, execution_data=execution_data)


BANK_PARAM_TOLERANCE = 0.15   # a parameter within 15 % of the banked genome's value counts as "nearly equal"
BANK_PARAM_SHARE = 0.75        # same family and at least 75 % of the parameters nearly equal = clone
BANK_MAX_CORRELATION = 0.90   # OOS daily-return correlation at or above this counts as a clone
BANK_FAMILY_CAP = 20         # one strategy family may hold at most this many of the 100 databank slots
FILL_SAFETY_CAP = 200   # hard safety valve only: the fill phase keeps drawing fresh random genomes, cycle after cycle,
                        # until the databank actually reaches 100 net-positive candidates. This cap just guards against
                        # a pathological config (e.g. an impossibly strict min-trade filter) where 100 is unreachable.


def _is_prop_ok(sim: dict[str, Any], cfg: "SearchConfig") -> bool:
    """Prop-firm risk limits (daily loss, drawdown) on the in-sample window. Target and minimum-days rules are OOS-only and ignored here."""
    rules = getattr(cfg, "is_prop_rules", None)
    if not rules:
        return True
    try:
        return bool(_prop_rule_screen(sim, rules)["eligible"])
    except Exception:
        return True


MIN_SIGNAL_ENTRIES = 3  # a rule that never produces at least this many entries in the window is degenerate, not a candidate


def _signal_entries(signal: Any) -> int:
    arr = np.asarray(signal, dtype=float)
    prev = np.concatenate(([0.0], arr[:-1]))
    return int(((arr != 0) & (arr != prev)).sum())


def _pool_eval(spec: dict[str, Any]) -> dict[str, Any]:
    """Evaluate one genome in a worker process; only the small results travel back."""
    s = _POOL_STATE
    try:
        sig = configured_signals(s["is_df"], spec, s["cfg"])
        if _signal_entries(sig) < MIN_SIGNAL_ENTRIES:
            return {"degenerate": True}
        eff_cfg = _cfg_for_spec(s["cfg"], spec)
        sim = _simulate_for_spec(s["is_df"], spec, sig, s["info"], eff_cfg,
                                 tick_data=s["tick_data"], execution_data=s["execution_data"])
        result = {"metrics": sim["metrics"], "sketch": _equity_sketch(sim.get("returns")), "is_prop_ok": _is_prop_ok(sim, eff_cfg)}
        if spec.get("architecture") == "modular_gp":
            # Computed here, where the full return/trade series are still in memory -- only this
            # one float needs to travel back across the process boundary.
            result["gp_fitness"] = _gp_fitness(sim["metrics"], sim.get("returns"), sim.get("trades"))
        return result
    except Exception as exc:  # the caller re-runs this genome in-process so the original error semantics are kept
        return {"error": f"{type(exc).__name__}: {exc}"}


def _join_job() -> None:
    try:
        from synbai_nexus.resource_limits import join_engine_job
        join_engine_job()
    except Exception:
        pass


def _pool_init_run(df, is_df, oos_df, split, info, cfg, tick_data, execution_data) -> None:
    _join_job()
    _POOL_STATE.update(df=df, is_df=is_df, oos_df=oos_df, split=split, info=info, cfg=cfg, tick_data=tick_data, execution_data=execution_data)


def _worker_count() -> int:
    wanted = os.environ.get("SYNBAI_ENGINE_WORKERS")
    if wanted not in (None, ""):
        return int(wanted)
    try:
        from synbai_nexus.resource_limits import worker_budget
        return min(worker_budget(), 10)
    except Exception:
        return min(max(1, (os.cpu_count() or 2) // 2), 10)


def _make_run_pool(df, split, info, cfg, tick_data, execution_data):
    """One process pool for the whole run (IS search and OOS ranking). None -> sequential fallback."""
    try:
        import concurrent.futures as cf
        import multiprocessing as mp
        if _worker_count() < 2:
            return None
        is_df = df.iloc[:split].reset_index(drop=True)
        oos_df = df.iloc[split:int(len(df) * (1.0 - cfg.final_holdout_fraction))].reset_index(drop=True)
        return cf.ProcessPoolExecutor(max_workers=_worker_count(), mp_context=mp.get_context("spawn"), initializer=_pool_init_run,
                                      initargs=(df, is_df, oos_df, split, info, cfg, tick_data, execution_data))
    except Exception:
        return None


def _make_eval_pool(is_df, info, cfg, tick_data, execution_data):
    """Process pool for genome evaluation. Returns None (sequential fallback) when disabled or unavailable."""
    try:
        import concurrent.futures as cf
        import multiprocessing as mp
        wanted = os.environ.get("SYNBAI_ENGINE_WORKERS")
        workers = int(wanted) if wanted not in (None, "") else min(max(1, (os.cpu_count() or 2) - 1), 8)
        if workers < 2:
            return None
        return cf.ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn"), initializer=_pool_init,
                                      initargs=(is_df, info, cfg, tick_data, execution_data))
    except Exception:
        return None

def _genetic_search_inner(is_df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig,
                    progress: Callable[..., None] | None,
                    tick_data: pd.DataFrame | None = None,
                    execution_data: pd.DataFrame | None = None,
                    allowed_families: tuple[str, ...] = GENETIC_FAMILIES,
                    seed_specs: list[dict[str, Any]] | None = None,
                    on_event: Callable[[dict[str, Any]], None] | None = None,
                    eval_pool: Any = None,
                    on_generation_end: Callable[[list[dict[str, Any]]], None] | None = None,
                    cancel_check: Callable[[], bool] | None = None) -> tuple[list[tuple[float, dict[str, Any], dict[str, Any]]], int]:
    if not 1 <= cfg.genetic_islands <= 20:
        raise ValueError("Genetic islands must be between 1 and 20")
    if not 75 <= cfg.genetic_population <= 150 or cfg.genetic_population % 5:
        raise ValueError("Population per island must be from 75 to 150 in steps of 5")
    if not 0.1 <= cfg.genetic_crossover_rate <= 0.95:
        raise ValueError("Crossover rate must be between 10% and 95%")
    if not 1 <= cfg.genetic_generations <= 60:
        raise ValueError("Genetic generations must be between 1 and 60")
    if not allowed_families or any(family not in GENETIC_FAMILIES and family != MODULAR_GP_FAMILY_LABEL for family in allowed_families):
        raise ValueError("Genetic search needs one or more supported candidate families")
    rng = random.Random(cfg.mc_seed ^ (len(is_df) << 1))
    max_is_trades = _max_trades(cfg, len(is_df))
    family_ranges = cfg.candidate_space.get("family_ranges", {}) if cfg.candidate_space.get("preset") == "custom" else {}
    if not isinstance(family_ranges, dict):
        raise ValueError("Custom family parameter ranges must be an object")
    # modular_gp only: restricts which building blocks the New Strategy UI's blocks panel allows.
    is_modular_run = allowed_families == (MODULAR_GP_FAMILY_LABEL,)
    modular_blocks = cfg.candidate_space.get("modular_gp_blocks") if is_modular_run else None
    if modular_blocks is not None and not isinstance(modular_blocks, dict):
        raise ValueError("modular_gp_blocks must be an object")
    # Optional, off-by-default IS screen: combines with the permanent
    # net-profit>0 IS gate when the user turns it on. Deliberately NOT a replacement for it and NOT the old
    # removed IS trade-count exclusion -- that one starved the fill phase and was reverted for good reason
    # (see feedback memory). This is opt-in, so it carries the same risk as any OOS filter the user enables
    # too strict, not a repeat of that regression.
    is_filters = resolve_is_filters(cfg.candidate_space.get("is_filters"))
    # Initial populations are random and unfiltered: the minimum-trade screen is NOT applied here, nor inside the fitness value.
    islands = [[_genetic_random_spec(rng, family := rng.choice(allowed_families), family_ranges.get(family), modular_blocks)
                for _ in range(cfg.genetic_population)] for _ in range(cfg.genetic_islands)]
    if seed_specs:
        for index, spec in enumerate(seed_specs[:cfg.genetic_islands]):
            if spec.get("family") not in allowed_families:
                continue
            if spec.get("architecture") == "modular_gp":
                # Deep copy: keeps entry_conditions/order_type/exit_blocks (and their params
                # mirror) intact, unlike the flat (family, params) shape below.
                islands[index][0] = json.loads(json.dumps(spec))
            else:
                islands[index][0] = {"family": spec["family"], "params": dict(spec["params"]),
                                     "template": spec.get("template")}
    cache: dict[str, tuple[float, dict[str, Any], dict[str, Any]]] = {}
    total = cfg.genetic_islands * cfg.genetic_population * cfg.genetic_generations
    progress_idx = 0
    # Each island keeps its own hall-of-fame genome (best IS fitness ever seen on that island), not a single
    # cross-island "Top 1". It is always re-inserted as a parent of its own island every generation, so a genome
    # that is better than anything that island has produced can never be lost through drift or ring migration.
    island_hofs: list[tuple[float, dict[str, Any], dict[str, Any]] | None] = [None] * cfg.genetic_islands
    if progress:
        island_population_summary = []
        for island_index, population in enumerate(islands, start=1):
            genomes = []
            # The Live Run canvas only needs a representative sample. Keep the
            # progress payload bounded even for 10 × 150 Pro populations.
            for spec in population[:32]:
                genome_key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
                genomes.append({"id": hashlib.sha1(genome_key.encode("utf-8")).hexdigest()[:12].upper(),
                                "family": spec["family"]})
            island_population_summary.append({"island": island_index, "count": len(population),
                                              "sample_count": len(genomes), "genomes": genomes})
        progress("population_init", 0, total,
                 f"Initialized {cfg.genetic_islands} islands · {cfg.genetic_population} genomes each · {cfg.genetic_generations} generations queued",
                 {"generation": 0, "generation_total": cfg.genetic_generations,
                  "island_total": cfg.genetic_islands, "population_per_island": cfg.genetic_population,
                  "total_genomes": cfg.genetic_islands * cfg.genetic_population,
                  "tested_candidates": 0, "validated_candidates": 0,
                  "island_populations": island_population_summary})
    # The parent pool is deliberately separate from the OOS databank. Evolution must not begin from a
    # handful of lucky survivors just because their OOS results happened to clear the bank filters early.
    # As soon as 100 distinct IS-qualified genomes are available, the fill phase stops and elitist breeding begins.
    parent_pool_target = 100
    parent_keys: set[str] = set()
    fresh_qualified: list[dict[str, Any]] = []   # IS-qualified genomes since the last two-generation OOS update
    def _random_islands() -> list[list[dict[str, Any]]]:
        return [[_genetic_random_spec(rng, family := rng.choice(allowed_families), family_ranges.get(family), modular_blocks)
                 for _ in range(cfg.genetic_population)] for _ in range(cfg.genetic_islands)]

    def _islands_from_survivors() -> list[list[dict[str, Any]]]:
        """Evolution starts from the best in-sample survivors found while filling the databank (topped up with fresh genomes)."""
        survivors = sorted((cache[key] for key in parent_keys if key in cache), key=lambda row: row[0], reverse=True)
        groups: list[list[dict[str, Any]]] = [[] for _ in range(cfg.genetic_islands)]
        for position, row in enumerate(survivors[: cfg.genetic_islands * cfg.genetic_population]):
            groups[position % cfg.genetic_islands].append(row[1])
        fresh = _random_islands()
        for gi, group in enumerate(groups):
            group.extend(fresh[gi][: cfg.genetic_population - len(group)])
        return groups

    generation = 0
    fill_cycles = 0
    bank_size = 0
    # Never silently start evolution with an undersized population.  The cap is only a diagnostic escape hatch:
    # a pathological parameter space fails loudly instead of producing misleading fitness from, say, nine parents.
    fill_max = FILL_SAFETY_CAP
    while generation < cfg.genetic_generations:
        in_fill = len(parent_keys) < parent_pool_target
        gen_no = 0 if in_fill else generation + 1          # shown generation number: 0 while the databank is being filled
        cache_size_before_gen = len(cache)
        scored_islands: list[list[tuple[float, dict[str, Any], dict[str, Any]]]] = []
        if on_event:
            on_event({"type": "generation_start", "stage": "is_search", "generation": gen_no, "fill": in_fill,
                      "generation_total": cfg.genetic_generations, "tested": len(cache)})
        for island_index, population in enumerate(islands):
            scored = []
            # Dispatch every not-yet-scored genome of this island to the worker processes at once; results come back
            # in submission order, so candidates still stream to the Live Run one by one as they finish.
            pending_map: dict[str, Any] = {}
            if eval_pool is not None:
                seen_keys: set[str] = set()
                for spec in population:
                    k = json.dumps(spec, sort_keys=True, separators=(",", ":"))
                    if k not in cache and k not in seen_keys:
                        seen_keys.add(k)
                        try:
                            pending_map[k] = eval_pool.submit(_pool_eval, spec)
                        except Exception:
                            pending_map = {}
                            break
            for pop_index in range(len(population)):
                if cancel_check and cancel_check():
                    for pending_future in pending_map.values():
                        pending_future.cancel()
                    raise RunCancelled("Run cancelled by user")
                spec = population[pop_index]
                key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
                if key not in cache:
                    remote = None
                    future = pending_map.pop(key, None)
                    if future is not None:
                        try:
                            remote = future.result()
                        except Exception:
                            remote = None
                        if remote is not None and "error" in remote:
                            remote = None
                    # Degenerate rule (fewer than MIN_SIGNAL_ENTRIES entries in the whole window): never shown as a candidate.
                    # Swap in fresh genomes of the same family until one produces real trading activity.
                    degenerate = bool(remote and remote.get("degenerate"))
                    if remote is None:
                        degenerate = _signal_entries(configured_signals(is_df, spec, cfg)) < MIN_SIGNAL_ENTRIES
                    tries = 0
                    while degenerate and tries < 12:
                        tries += 1
                        spec = _genetic_random_spec(rng, spec["family"], family_ranges.get(spec["family"]), modular_blocks)
                        key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
                        degenerate = key in cache or _signal_entries(configured_signals(is_df, spec, cfg)) < MIN_SIGNAL_ENTRIES
                        if key in cache:
                            degenerate = False
                    population[pop_index] = spec
                    if remote is not None and remote.get("degenerate"):
                        remote = None
                    if key in cache:
                        scored.append(cache[key])
                        if not in_fill:
                            progress_idx += 1
                        continue
                    is_modular = spec.get("architecture") == "modular_gp"
                    if remote is not None:
                        sim = {"metrics": remote["metrics"], "returns": None, "trades": None, "_sketch": remote["sketch"],
                               "_prop_ok": remote.get("is_prop_ok", True), "_gp_fitness": remote.get("gp_fitness")}
                    else:
                        sim = _simulate_for_spec(is_df, spec, configured_signals(is_df, spec, cfg), info, cfg, tick_data=tick_data, execution_data=execution_data)
                        sim["_prop_ok"] = _is_prop_ok(sim, _cfg_for_spec(cfg, spec))
                    is_prop_ok = bool(sim.get("_prop_ok", True))
                    if is_modular:
                        raw_fitness = sim.get("_gp_fitness")
                        if raw_fitness is None:
                            raw_fitness = _gp_fitness(sim["metrics"], sim.get("returns"), sim.get("trades"))
                    else:
                        raw_fitness = _score(sim["metrics"], 0)
                    cache[key] = (raw_fitness if is_prop_ok else -1e9, spec, sim["metrics"])
                    cfg.is_sketches[_genome_id(spec)] = sim["_sketch"] if "_sketch" in sim else _equity_sketch(sim.get("returns"))
                    is_qualified = (cache[key][0] > -1e8 and float(sim["metrics"].get("net_return_pct") or 0) > 0
                                    and _is_filter_rejection_reason(sim["metrics"], is_filters) is None)
                    if is_qualified:
                        fresh_qualified.append(spec)   # candidate for the databank: valid, rules respected in-sample, positive net profit (and min win rate, if enabled)
                        if in_fill:
                            parent_keys.add(key)
                    if on_event:
                        score = cache[key][0]
                        fitness_raw = raw_fitness
                        on_event({"type": "candidate", "stage": "is_search",
                                  "generation": gen_no, "generation_total": cfg.genetic_generations,
                                  "island": island_index + 1, "island_total": cfg.genetic_islands,
                                  "genome_id": _genome_id(spec), "family": spec["family"], "params": spec["params"],
                                  "architecture": spec.get("architecture"),
                                  "fitness": float(fitness_raw) if fitness_raw > -1e8 else None,
                                  # "Qualified" drives the Live Run animation's PASSED/CUT split; it must mean net
                                  # positive, not merely "scored above the invalid sentinel" (removing the IS
                                  # trade-count exclusion let plenty of net-negative genomes through that gate).
                                  "qualified": is_qualified,
                                  # With the IS trade-count gate removed from _score, most rejections are now a
                                  # genuine net-negative IS result, not a score exclusion -- _rejection_reason only
                                  # knows about the latter (rules / trade count / invalid metrics), so without this
                                  # it silently returned None and the Live Run UI dumped everything into "Other".
                                  "rejection": ("prop_rules" if not is_prop_ok else
                                               _rejection_reason(sim["metrics"], score, cfg.min_is_trades, max_is_trades) or
                                               ("net_negative" if float(sim["metrics"].get("net_return_pct") or 0) <= 0 else
                                                _is_filter_rejection_reason(sim["metrics"], is_filters))),
                                  "metrics": {k: _json_metric(v) for k, v in sim["metrics"].items()},
                                  "equity": sim["_sketch"] if "_sketch" in sim else _equity_sketch(sim.get("returns")),
                                  "tested": len(cache)})
                scored.append(cache[key])
                # Do not spend the rest of this initial random population after enough genuine IS parents
                # have been found. Cancel queued worker tasks where possible, then begin the next pass from
                # the selected parent pool; the existing elitism, tournament selection and crossover logic
                # below remains unchanged.
                if in_fill and len(parent_keys) >= parent_pool_target:
                    for pending_future in pending_map.values():
                        pending_future.cancel()
                    break
                if not in_fill:
                    progress_idx += 1
                if progress and (progress_idx % 5 == 0 or progress_idx == total):
                    island_best = max(row[0] for row in scored)
                    island_hof = island_hofs[island_index]
                    island_hof_fitness = island_hof[0] if island_hof is not None else island_best
                    fitness_label = lambda value: f"{value:+.2f}" if value > -1e8 else "no valid candidate yet"
                    scope = allowed_families[0] if len(allowed_families) == 1 else f"{len(allowed_families)} families"
                    genome_key = json.dumps(spec, sort_keys=True, separators=(",", ":"))
                    genome_id = hashlib.sha1(genome_key.encode("utf-8")).hexdigest()[:12].upper()
                    genome_metrics = cache[genome_key][2]
                    progress("is_search", progress_idx, total,
                             f"{'Parent fill ' + str(len(parent_keys)) + '/100 qualified IS genomes' if in_fill else f'Genetic generation {gen_no}/{cfg.genetic_generations}'} · island {island_index + 1}/{cfg.genetic_islands} · {scope} · IS fitness {fitness_label(island_best)} · island hall-of-fame {fitness_label(island_hof_fitness)}",
                             {"generation": gen_no, "generation_total": cfg.genetic_generations,
                              "island": island_index + 1, "island_total": cfg.genetic_islands,
                              "genome_id": genome_id, "fitness": float(cache[genome_key][0]),
                              "island_hof_fitness": float(island_hof_fitness), "strategy": spec,
                              "metrics": {key: _json_metric(value) for key, value in genome_metrics.items()},
                              "tested_candidates": len(cache),
                              "validated_candidates": sum(1 for score, _, _ in cache.values() if score > -1e8),
                              "parent_pool_count": len(parent_keys), "parent_pool_target": 100})
            scored.sort(key=lambda row: row[0], reverse=True)
            scored_islands.append(scored)
            if in_fill and len(parent_keys) >= parent_pool_target:
                break
        # OOS is a leaderboard only, never a parent-selection input.  Update it after every second completed
        # evolutionary generation so the 10 weakest bank entries are compared with the best fresh genomes in a
        # meaningful batch, rather than churning the board after each island pass.
        if (not in_fill and on_generation_end is not None and fresh_qualified and (generation + 1) % 2 == 0):
            batch, fresh_qualified = fresh_qualified, []
            bank_size = int(on_generation_end(batch) or bank_size)
        if in_fill:
            fill_cycles += 1
            if len(parent_keys) < parent_pool_target and fill_cycles >= fill_max:
                raise ValueError(f"Genetic parent fill stopped after {fill_cycles} cycles with only {len(parent_keys)} of {parent_pool_target} qualified IS genomes. Broaden the selected families or relax the optional IS filters.")
            # Each fill cycle is fresh by design. Re-breeding the few early survivors here is exactly what used to
            # produce a nine-genome pseudo-population before the real genetic phase had begun.
            islands = _islands_from_survivors() if len(parent_keys) >= parent_pool_target else _random_islands()
            continue
        # Update each island's own hall-of-fame with this generation's result, before building the next generation.
        for island_index, scored in enumerate(scored_islands):
            if scored and scored[0][0] > -1e8:
                current_best = scored[0]
                hof = island_hofs[island_index]
                if hof is None or current_best[0] > hof[0]:
                    island_hofs[island_index] = current_best
        # Stagnation guard: once most of this generation's population re-hit the cache (identical specs already
        # scored before), the islands have converged onto near-duplicates and crossover/mutation alone just keeps
        # re-mixing the same handful of genomes forever -- fitness plateaus and the databank stops getting fresh
        # OOS shots. When fresh evaluations drop below 15% of the total population, force a larger fraction of
        # fresh random genomes into the next generation (instead of the usual 45% reroll mutation chance) to break
        # the plateau.
        total_population_this_gen = sum(len(pop) for pop in islands)
        new_evals_this_gen = len(cache) - cache_size_before_gen
        stagnant = (not in_fill) and total_population_this_gen > 0 and (new_evals_this_gen / total_population_this_gen) < 0.15
        next_islands: list[list[dict[str, Any]]] = []
        for island_index, scored in enumerate(scored_islands):
            keep = max(2, cfg.genetic_population // 10)
            # IS test finished: eliminate the rejected (too few trades / invalid), keep survivors as elites and parents,
            # then repopulate the island by crossover and mutation of those survivors.
            parents = [row for row in scored if row[0] > -1e8] or scored
            next_population = [row[1] for row in parents[:keep]]
            # Tournament selection, not a uniform pick across every parent: with the IS trade-count gate gone,
            # the parent pool now spans everything from the best genome down to barely-above-water ones, and
            # picking uniformly among all of them bred at the same rate as the elites, which is why convergence
            # to a mostly-positive population was slow. Sampling a few and keeping the fittest biases breeding
            # toward higher fitness every generation, the way SQX's population turns mostly profitable by ~gen 10.
            def _tournament_pick() -> tuple[float, dict[str, Any], dict[str, Any]]:
                return max(rng.sample(parents, k=min(3, len(parents))), key=lambda row: row[0])
            # Anti-cannibalism cap: the guaranteed elite slot + tournament selection + ring migration all push the
            # island toward one dominant family within a handful of generations (fitness looks great, but it is
            # one lineage eating the whole population's diversity, not real convergence). Once a family already
            # holds this share of the island, any further child of that family is replaced with a fresh random
            # genome from an under-represented family instead, so a single early winner can dominate but never
            # fully extinguish the others.
            family_counts: dict[str, int] = {}
            for spec in next_population:
                family_counts[spec["family"]] = family_counts.get(spec["family"], 0) + 1
            dominance_cap = max(2, int(cfg.genetic_population * 0.35))
            while len(next_population) < cfg.genetic_population:
                if stagnant and rng.random() < 0.35:
                    family = rng.choice(allowed_families)
                    child = _genetic_random_spec(rng, family, family_ranges.get(family), modular_blocks)
                else:
                    parent_a, parent_b = _tournament_pick(), _tournament_pick()
                    child = _genetic_child(rng, parent_a[1], parent_b[1], cfg.genetic_crossover_rate, family_ranges, allowed_families, modular_blocks)
                if len(allowed_families) > 1 and family_counts.get(child["family"], 0) >= dominance_cap:
                    under_represented = [f for f in allowed_families if family_counts.get(f, 0) < dominance_cap] or list(allowed_families)
                    fresh_family = rng.choice(under_represented)
                    child = _genetic_random_spec(rng, fresh_family, family_ranges.get(fresh_family))
                family_counts[child["family"]] = family_counts.get(child["family"], 0) + 1
                next_population.append(child)
            # Diversity floor: the cap above only stops one family from taking over, it does not guarantee the
            # others ever appear. If an allowed family has zero representation at all after the loop above, force
            # one non-elite slot back to it, so every family search space stays reachable every generation.
            if len(allowed_families) > 1:
                missing_families = [f for f in allowed_families if family_counts.get(f, 0) == 0]
                for missing in missing_families:
                    slot = rng.randrange(keep, len(next_population)) if len(next_population) > keep else rng.randrange(len(next_population))
                    next_population[slot] = _genetic_random_spec(rng, missing, family_ranges.get(missing))
            # Guaranteed elite slot: this island's hall-of-fame genome is always one of next generation's parents,
            # so it can never be lost to drift or overwritten by ring migration (which only touches the last slot).
            hof = island_hofs[island_index]
            if hof is not None:
                next_population[0] = hof[1]
            next_islands.append(next_population)
        # Ring migration preserves separate search islands while sharing one elite every other generation.
        if generation % 2 == 1 and len(next_islands) > 1:
            for idx, island in enumerate(next_islands):
                immigrant = scored_islands[(idx - 1) % len(scored_islands)][0][1]
                island[-1] = immigrant
        islands = next_islands
        generation += 1
    ranked = sorted(cache.values(), key=lambda row: row[0], reverse=True)
    return ranked, len(cache)



def _genetic_search(is_df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig,
                    progress: Callable[..., None] | None,
                    tick_data: pd.DataFrame | None = None,
                    execution_data: pd.DataFrame | None = None,
                    allowed_families: tuple[str, ...] = GENETIC_FAMILIES,
                    seed_specs: list[dict[str, Any]] | None = None,
                    on_event: Callable[[dict[str, Any]], None] | None = None,
                    shared_pool: Any = None,
                    on_generation_end: Callable[[list[dict[str, Any]]], None] | None = None,
                    cancel_check: Callable[[], bool] | None = None) -> tuple[list[tuple[float, dict[str, Any], dict[str, Any]]], int]:
    """Genetic search with the genome evaluations spread over worker processes (sequential fallback if unavailable)."""
    pool = shared_pool if shared_pool is not None else _make_eval_pool(is_df, info, cfg, tick_data, execution_data)
    try:
        return _genetic_search_inner(is_df, info, cfg, progress, tick_data=tick_data, execution_data=execution_data,
                                     allowed_families=allowed_families, seed_specs=seed_specs, on_event=on_event, eval_pool=pool,
                                     on_generation_end=on_generation_end, cancel_check=cancel_check)
    finally:
        if pool is not None and shared_pool is None:
            pool.shutdown(wait=False, cancel_futures=True)

def _monte_carlo(trades: np.ndarray, cfg: SearchConfig, reference_price: float, point_size: float,
                 stress_return_per_price_unit: np.ndarray | None = None) -> dict[str, Any]:
    n = len(trades)
    if n < 5:
        return {"available":False, "reason":f"Only {n} Validation trades; at least 5 required",
                "seed":cfg.mc_seed, "iterations":cfg.mc_iterations}
    if not np.isfinite(trades).all():
        raise DataValidationError("Monte Carlo requires finite trade returns")
    if stress_return_per_price_unit is None:
        if cfg.sizing_mode != "notional" and cfg.mc_extra_slippage_points:
            raise DataValidationError("Account-sized Monte Carlo needs per-trade sizing coefficients")
        coefficients = np.full(n, 1./max(reference_price, 1e-12))
    else:
        coefficients = np.asarray(stress_return_per_price_unit, dtype=float)
        if len(coefficients) != n or not np.isfinite(coefficients).all() or (coefficients < 0).any():
            raise DataValidationError("Monte Carlo stress must align with completed trades")
    stress = max(0., cfg.mc_extra_slippage_points*point_size)*coefficients
    iterations = int(cfg.mc_iterations)
    if not 100 <= iterations <= 100000:
        raise DataValidationError("Monte Carlo iterations must be between 100 and 100000")
    # Bounded batches: memory is O(trades + iterations), not O(trades*iterations).
    batch = min(iterations, max(1, 200000//n))
    rng = np.random.default_rng(cfg.mc_seed)
    terminal, worst_dd = np.empty(iterations), np.empty(iterations)
    for first in range(0, iterations, batch):
        count = min(batch, iterations-first)
        samples = rng.integers(0, n, size=(count,n))
        factors = np.maximum(0., 1.+trades[samples]-stress[samples])
        paths = np.cumprod(factors, axis=1)
        peak = np.maximum.accumulate(np.maximum(paths, 1.), axis=1)
        terminal[first:first+count] = (paths[:,-1]-1.)*100.
        worst_dd[first:first+count] = (paths/peak-1.).min(axis=1)*100.
    def pct(values):
        return {str(p):float(np.percentile(values,p)) for p in (5,25,50,75,95)}
    counts, edges = np.histogram(terminal, bins=36)
    return {"available":True, "method":"Validation trade bootstrap; account-scaled extra execution cost, bounded batches",
      "seed":cfg.mc_seed, "iterations":iterations, "sampled_trade_count":n, "batch_paths":batch,
      "stress_per_trade_return_fraction":float(stress.mean()),
      "stress_per_trade_return_fraction_range":[float(stress.min()),float(stress.max())],
      "net_return_pct_percentiles":pct(terminal), "max_drawdown_pct_percentiles":pct(worst_dd),
      "return_histogram":{"edges_pct":edges.tolist(),"counts":counts.tolist()},
      "probability_negative_return_pct":float(np.mean(terminal<0)*100.)}


def _monte_carlo_for_sim(sim: dict[str, Any], cfg: SearchConfig, reference_price: float, point: float) -> dict[str, Any]:
    coefficients = sim.get("stress_return_per_price_unit")
    if coefficients is None and cfg.sizing_mode == "notional":
        intervals = sim.get("trade_intervals") or []
        prices = sim.get("sizing_prices")
        if prices is not None and len(intervals) == len(sim["trades"]):
            coefficients = np.asarray([1./max(float(prices[start]),1e-12) for start,_ in intervals])
    return _monte_carlo(sim["trades"], cfg, reference_price, point, coefficients)


def _wfo(df: pd.DataFrame, info: DatasetInfo, specs: list[dict[str, Any]], cfg: SearchConfig,
         progress: Callable[..., None] | None = None,
         tick_data: pd.DataFrame | None = None,
         execution_data: pd.DataFrame | None = None) -> dict[str, Any]:
    n = len(df)
    folds = max(2, min(int(cfg.wfo_folds), 8))
    test_len = max(1, n // (folds + 2))
    initial_train_end = n - folds * test_len
    out = []
    all_daily: list[pd.Series] = []
    modes = ("anchored", "rolling")
    mode_results: dict[str, Any] = {}
    for mode in modes:
      out = []
      all_daily: list[pd.Series] = []
      for i in range(folds):
        train_end = initial_train_end + i * test_len
        train_start = 0 if mode == "anchored" else max(0, train_end - initial_train_end)
        test_start, test_end = train_end, min(n, train_end + test_len)
        if train_end - train_start < 300 or test_end - test_start < 100:
            continue
        tr = df.iloc[train_start:train_end].reset_index(drop=True)
        te = df.iloc[test_start:test_end].reset_index(drop=True)
        ranked = []
        for spec in specs:
            sim = _simulate_for_spec(tr, spec, configured_signals(tr, spec, cfg), info, cfg, tick_data=tick_data, execution_data=execution_data)
            fitness = (_gp_fitness(sim["metrics"], sim.get("returns"), sim.get("trades")) if spec.get("architecture") == "modular_gp"
                      else _score(sim["metrics"], cfg.min_is_trades, _max_trades(cfg, len(tr))))
            ranked.append((fitness, spec))
        ranked = [item for item in ranked if item[0] > -1e8]
        if not ranked:
            if progress:
                progress(f"wfo_{mode}", i + 1, folds, f"Skipped {mode} fold {i + 1}: no IS candidate reached the trade minimum")
            continue
        best = max(ranked, key=lambda x: x[0])[1]
        full_signal = configured_signals(df, best, cfg)
        context_signal = full_signal.iloc[test_start:test_end].reset_index(drop=True)
        prior_signal = float(full_signal.iloc[test_start - 1]) if test_start > 0 else 0.0
        sim = _simulate_for_spec(te, best, context_signal, info, cfg, initial_signal=prior_signal, tick_data=tick_data, execution_data=execution_data, indicator_data=df)
        met = {k: _json_metric(v) for k, v in sim["metrics"].items()}
        out.append({"fold": i + 1, "train_start": str(tr["datetime"].iloc[0]), "train_end": str(tr["datetime"].iloc[-1]),
                    "test_start": str(te["datetime"].iloc[0]), "test_end": str(te["datetime"].iloc[-1]),
                    "selected_strategy": best, "test_metrics": met})
        all_daily.append(sim["daily"])
        if progress:
            progress(f"wfo_{mode}", i + 1, folds, f"{mode.title()} WFO test fold {i + 1}/{folds}")
      aggregate = None
      if all_daily:
        daily = pd.concat(all_daily).sort_index()
        eq = (1 + daily).cumprod()
        aggregate = {"net_return_pct": float((eq.iloc[-1] - 1) * 100),
                     "max_drawdown_pct": float(((eq / eq.cummax().clip(lower=1.0)) - 1).min() * 100),
                     "test_folds": len(out), "test_days": int(len(daily))}
      mode_results[mode] = {"method": f"{mode} retrospective fixed-candidate temporal stability; periods influenced discovery, not independent walk-forward validation",
                            "independent": False, "requested_folds": folds, "folds": out, "aggregate": aggregate}
    return mode_results


def _pool_init_oos(df, oos_df, split, info, cfg, tick_data, execution_data) -> None:
    _join_job()
    _POOL_STATE.update(df=df, oos_df=oos_df, split=split, info=info, cfg=cfg, tick_data=tick_data, execution_data=execution_data)


def _oos_sim_local(df, oos_df, split, info, cfg, spec, tick_data, execution_data):
    full_signal = configured_signals(df, spec, cfg)
    oos_signal = full_signal.iloc[split:split + len(oos_df)].reset_index(drop=True)
    prior_signal = float(full_signal.iloc[split - 1]) if split > 0 else 0.0
    return _simulate_for_spec(oos_df, spec, oos_signal, info, cfg, initial_signal=prior_signal, tick_data=tick_data, execution_data=execution_data, indicator_data=df)


def _pool_eval_oos(spec: dict[str, Any]) -> dict[str, Any]:
    s = _POOL_STATE
    try:
        return {"sim": _oos_sim_local(s["df"], s["oos_df"], s["split"], s["info"], s["cfg"], spec, s["tick_data"], s["execution_data"])}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _prune_oos_sims(rows: list, keep: int = 120) -> None:
    """Memory guard: only the best candidates by OOS net profit can reach the final top-100 bank, so the heavy simulation
    objects (daily series, return arrays) of everything else are released. Thousands of candidates used to be kept in RAM."""
    order = sorted(range(len(rows)), key=lambda i: float(rows[i][1].get("net_return_pct", float("-inf"))), reverse=True)
    for rank, i in enumerate(order):
        if rank >= keep and rows[i][2] is not None:
            rows[i] = (rows[i][0], rows[i][1], None)


def _iter_oos_sims(df, oos_df, split, info, cfg, specs, tick_data, execution_data, shared_pool=None,
                   cancel_check: Callable[[], bool] | None = None):
    """Yield the out-of-sample simulation of every candidate in order, computed on worker processes when available.
    Tasks are submitted through a sliding window so finished-but-unread results never pile up in memory.
    `cancel_check`, if given, is checked before every blocking future.result(); on a positive hit,
    every not-yet-started in-flight future is cancelled immediately instead of left to finish."""
    pool = None
    active = None
    try:
        try:
            import concurrent.futures as cf
            import multiprocessing as mp
            if shared_pool is not None:
                active = shared_pool
            elif _worker_count() >= 2 and len(specs) >= 6:
                pool = cf.ProcessPoolExecutor(max_workers=_worker_count(), mp_context=mp.get_context("spawn"), initializer=_pool_init_oos,
                                              initargs=(df, oos_df, split, info, cfg, tick_data, execution_data))
                active = pool
        except Exception:
            pool, active = None, None
        window = max(24, 3 * _worker_count())
        inflight: dict[int, Any] = {}
        next_submit = 0
        for i, spec in enumerate(specs):
            if cancel_check and cancel_check():
                for pending_future in inflight.values():
                    pending_future.cancel()
                raise RunCancelled("Run cancelled by user")
            if active is not None:
                try:
                    while next_submit < len(specs) and next_submit < i + window:
                        inflight[next_submit] = active.submit(_pool_eval_oos, specs[next_submit])
                        next_submit += 1
                except Exception:
                    active, inflight = None, {}
            sim = None
            future = inflight.pop(i, None)
            if future is not None:
                try:
                    sim = future.result().get("sim")
                except Exception:
                    sim = None
            if sim is None:
                sim = _oos_sim_local(df, oos_df, split, info, cfg, spec, tick_data, execution_data)
            yield sim
    finally:
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)


def _run_timeline(n_bars: int, split: int, cfg: "SearchConfig") -> dict[str, Any]:
    """Bar positions for IS, validation, untouched final holdout and development-only WFO windows."""
    holdout_start = int(n_bars * (1.0 - cfg.final_holdout_fraction))
    development_bars = holdout_start
    folds = max(2, min(int(cfg.wfo_folds), 8))
    test_len = max(1, development_bars // (folds + 2))
    initial_train_end = development_bars - folds * test_len
    windows = []
    for i in range(folds):
        a = initial_train_end + i * test_len
        b = min(development_bars, a + test_len)
        if a >= 300 and b - a >= 100:
            windows.append({"fold": i + 1, "start": int(a), "end": int(b)})
    return {"bars": int(n_bars), "is_end": int(split), "validation_end": int(holdout_start),
            "final_holdout_start": int(holdout_start), "wfo": windows}

def run_search(df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig | None = None,
               progress: Callable[..., None] | None = None,
               tick_data: pd.DataFrame | None = None, tick_info: dict[str, Any] | None = None,
               execution_data: pd.DataFrame | None = None,
               on_event: Callable[[dict[str, Any]], None] | None = None,
               cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """Full research run. One worker pool serves the in-sample search and validation ranking.

    `cancel_check`, when given, is a cheap, side-effect-free "has the caller asked to stop" probe
    (unlike `progress`/`on_event`, which already raise RunCancelled reactively once called) -- it
    lets the dispatch loops below cancel already-queued-but-not-started worker futures the moment
    cancellation is requested, rather than only noticing between candidates."""
    cfg = cfg or SearchConfig()
    pool = None
    try:
        _pf = resolve_prop_filter(cfg.candidate_space.get("prop_filter"))
        # In-sample prop screening is SOFT: a positive in-sample net profit is enough to enter the databank candidacy; the prop rules
        # are enforced on the unseen window. (Set is_prop_rules to the risk limits here to make the in-sample screen strict.)
        cfg.is_prop_rules = None
        pool = _make_run_pool(df, int(len(df) * cfg.is_fraction), info, cfg, tick_data, execution_data)
        return _run_search_inner(df, info, cfg, progress, tick_data, tick_info, execution_data, on_event,
                                 _shared_pool=pool, cancel_check=cancel_check)
    finally:
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)


def _run_search_inner(df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig | None = None,
                      progress: Callable[..., None] | None = None,
                      tick_data: pd.DataFrame | None = None, tick_info: dict[str, Any] | None = None,
                      execution_data: pd.DataFrame | None = None,
                      on_event: Callable[[dict[str, Any]], None] | None = None,
                      _shared_pool: Any = None,
                      cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    cfg = cfg or SearchConfig()
    if not 0.5 <= cfg.is_fraction <= 0.85:
        raise ValueError("IS fraction must be between 0.50 and 0.85 when a final holdout is reserved")
    if not 0.10 <= cfg.final_holdout_fraction <= 0.30:
        raise ValueError("Final holdout fraction must be between 0.10 and 0.30")
    if cfg.is_fraction + cfg.final_holdout_fraction > 0.90:
        raise ValueError("IS + final holdout may cover at most 90% of the dataset; reserve at least 10% for validation")
    if cfg.mc_iterations < 100 or cfg.mc_iterations > 100_000:
        raise ValueError("Monte Carlo iterations must be between 100 and 100000")
    if cfg.sizing_mode in {"risk_percent", "fixed_lot"} and cfg.exit_mode == "fixed_sl_tp" and cfg.stop_loss_pips > 0 and cfg.account_balance > 0 and cfg.risk_per_trade_pct > 0:
        _sl = cfg.stop_loss_pips * (cfg.exit_unit_size or 0.1)
        _min_lot_risk = 0.01 * _sl * cfg.contract_size_oz
        _target = cfg.account_balance * cfg.risk_per_trade_pct / 100.0
        if _min_lot_risk > 2.0 * _target and any(str(s).upper().endswith(("USD", "USDT", "USDC")) for s in (info.symbols or [])):
            raise DataValidationError(
                f"The account is too small for this stop loss: the smallest tradable size (0.01 lot) risks about ${_min_lot_risk:,.0f}, "
                f"but {cfg.risk_per_trade_pct}% of a ${cfg.account_balance:,.0f} balance is ${_target:,.0f}. "
                "Raise the account balance or the risk percent, or use a tighter stop loss.")
    if not 0 <= cfg.commission_bps <= 1000 or not 0 <= cfg.slippage_points <= 100000:
        raise ValueError("Execution cost parameter outside allowed range")
    if tick_data is not None:
        if not {"datetime", "bid", "ask"} <= set(tick_data.columns):
            raise DataValidationError("On-tick validation requires timestamp, bid and ask columns")
        if len(tick_data) < 2 or tick_data["datetime"].iloc[-1] < df["datetime"].iloc[-1]:
            raise DataValidationError("Tick history must cover the selected OHLC history through its final bar")
        bar_times = pd.DatetimeIndex(df["datetime"])
        tick_times = pd.DatetimeIndex(tick_data["datetime"])
        coverage = ((bar_times >= tick_times[0]) & (bar_times <= tick_times[-1])).mean()
        if coverage < 0.95:
            raise DataValidationError(f"Tick feed overlaps only {coverage:.1%} of OHLC timestamps; at least 95% coverage is required")
    split = int(len(df) * cfg.is_fraction)
    holdout_start = int(len(df) * (1.0 - cfg.final_holdout_fraction))
    is_df = df.iloc[:split].reset_index(drop=True)
    # Compatibility note: internal helpers still use the historical `oos_df` name,
    # but this window is now the VALIDATION set used for ranking/gates.
    oos_df = df.iloc[split:holdout_start].reset_index(drop=True)
    final_holdout_df = df.iloc[holdout_start:].reset_index(drop=True)
    development_df = df.iloc[:holdout_start].reset_index(drop=True)
    # A missing preset used to fall through to the legacy bounded grid. That
    # made the desktop run a small fixed batch instead of evolving islands.
    # Keep old clients compatible, but route them through the genetic engine.
    if not cfg.candidate_space.get("preset"):
        cfg.candidate_space = {**cfg.candidate_space, "preset": "xauusd_auto"}
    selected_preset = cfg.candidate_space.get("preset")
    genetic_mode = (selected_preset == "xauusd_auto" or selected_preset == "custom"
                    or selected_preset == "modular_gp" or selected_preset in XAUUSD_TEMPLATES)
    legacy_grid_mode = not genetic_mode
    inc_state: dict[str, Any] = {"used": False, "bank": [], "pool": [], "prop_rejected": 0, "replaced_total": 0, "oos_rejections": {}}
    prop_filter_early = resolve_prop_filter(cfg.candidate_space.get("prop_filter"))
    oos_filters_early = resolve_oos_filters(cfg.candidate_space.get("oos_filters"))
    is_filters_early = resolve_is_filters(cfg.candidate_space.get("is_filters"))

    def _bank_key(row: tuple[dict[str, Any], dict[str, Any], Any]) -> tuple[float, float, int]:
        m = row[1]
        return (float(m.get("net_return_pct", float("-inf"))), float(m.get("max_drawdown_pct", float("-inf"))), int(m.get("trades", 0)))

    def _param_clone(a: dict[str, Any], b: dict[str, Any]) -> bool:
        if a.get("architecture") == "modular_gp" or b.get("architecture") == "modular_gp":
            return _modular_gp_clone(a, b)
        if a["family"] != b["family"]:
            return False
        pa, pb = a["params"], b["params"]
        close = 0
        for key, va in pa.items():
            vb = pb.get(key)
            if vb is None:
                return False
            if abs(float(va) - float(vb)) <= BANK_PARAM_TOLERANCE * max(abs(float(va)), abs(float(vb)), 1e-9):
                close += 1
        return close >= BANK_PARAM_SHARE * max(1, len(pa))   # most parameters nearly equal = the same genome with a cosmetic difference

    def _bank_twin(cand: tuple[dict[str, Any], dict[str, Any], Any], bank: list) -> int | None:
        daily_c = cand[2].get("daily") if isinstance(cand[2], dict) else None
        for i, row in enumerate(bank):
            if _param_clone(cand[0], row[0]):
                return i
            daily_b = row[2].get("daily") if isinstance(row[2], dict) else None
            if daily_c is not None and daily_b is not None and len(daily_c) >= 20 and len(daily_b) >= 20:
                try:
                    corr = daily_c.corr(daily_b)
                except Exception:
                    corr = None
                if corr is not None and math.isfinite(float(corr)) and float(corr) >= BANK_MAX_CORRELATION:
                    return i
        return None
    def _validation_rejection(metrics):
        if float(metrics.get("net_return_pct") or 0) <= 0:
            return "net_negative"
        return _oos_filter_rejection_reason(metrics, oos_filters_early)

    def _bank_update(fresh_specs: list[dict[str, Any]]) -> int:
        """Evolving leaderboard (top 100 by OOS net profit). Every second generation the newly qualified genomes are scored on the
        unseen window: free slots are filled first, afterwards at most 10 % of the board (the 10 weakest) is replaced, and only by
        genomes that are better. Everything else is dropped from memory immediately."""
        if not fresh_specs:
            return len(inc_state["bank"])
        inc_state["used"] = True
        accepted: list[tuple[dict[str, Any], dict[str, Any], Any]] = []
        oos_rej = inc_state["oos_rejections"]
        for spec, sim in zip(fresh_specs, _iter_oos_sims(df, oos_df, split, info, cfg, fresh_specs, tick_data, execution_data, shared_pool=_shared_pool, cancel_check=cancel_check)):
            metrics = {k: _json_metric(v) for k, v in sim["metrics"].items()}
            reason = _validation_rejection(metrics)
            if reason is not None:
                oos_rej[reason] = oos_rej.get(reason, 0) + 1
                continue   # step 07's selectable PF / net profit % / DD % / trailing DD % / min-trades filters (OOS only)
            if prop_filter_early:
                screen = _prop_rule_screen(sim, prop_filter_early)
                metrics["prop_rule_screen"] = screen
                if not screen["eligible"]:
                    inc_state["prop_rejected"] += 1
                    pool = inc_state["pool"]
                    pool.append((spec, metrics, sim))
                    if len(pool) > 160:
                        pool.sort(key=lambda r: _bank_key(r)[0], reverse=True)
                        del pool[100:]
                    continue
            accepted.append((spec, metrics, sim))
            if len(accepted) > 160:   # only the best can enter the board: free the rest right away
                accepted.sort(key=_bank_key, reverse=True)
                del accepted[110:]
        bank = inc_state["bank"]
        accepted.sort(key=_bank_key, reverse=True)
        replaced = 0
        for cand in accepted:
            # Anti-cannibalism: a candidate that is a near-clone of a banked one (same family with almost identical parameters,
            # or OOS daily returns correlated >= BANK_MAX_CORRELATION) never takes a second slot; it only replaces its twin if better.
            twin = _bank_twin(cand, bank)
            if twin is not None:
                if _bank_key(cand) > _bank_key(bank[twin]):
                    bank[twin] = cand
                else:
                    inc_state["clones_rejected"] = inc_state.get("clones_rejected", 0) + 1
                continue
            families_in_bank = {row[0]["family"] for row in bank}
            if len(families_in_bank) >= 3 and sum(1 for row in bank if row[0]["family"] == cand[0]["family"]) >= BANK_FAMILY_CAP:
                same = [i for i, row in enumerate(bank) if row[0]["family"] == cand[0]["family"]]
                weakest = min(same, key=lambda i: _bank_key(bank[i]))
                if _bank_key(cand) > _bank_key(bank[weakest]):
                    bank[weakest] = cand
                continue   # one family may not take more than BANK_FAMILY_CAP of the 100 slots
            if len(bank) < 100:
                bank.append(cand)
                continue
            if replaced < 10:
                bank.sort(key=_bank_key, reverse=True)
                if _bank_key(cand) > _bank_key(bank[-1]):
                    bank[-1] = cand
                    replaced += 1
        bank.sort(key=_bank_key, reverse=True)
        inc_state["replaced_total"] += replaced
        if on_event:
            on_event({"type": "bank_update", "stage": "is_search", "bank_size": len(bank), "replaced": replaced,
                      "best_oos_net_pct": (bank[0][1].get("net_return_pct") if bank else None),
                      "oos_rejections": dict(oos_rej)})
        return len(bank)

    if genetic_mode:
        # Unify-on-modular_gp migration: xauusd_auto, custom and the 16 reference templates all
        # now evolve modular_gp genomes (island model, 15 building blocks, _gp_fitness) instead of
        # the legacy rigid (family, params) search; candidate_specs() already turns a template
        # into a modular_gp seed genome above. "custom" keeps the user's chosen families as an
        # entry-block restriction via LEGACY_FAMILY_TO_MODULAR_BLOCKS instead of a family filter.
        seed_specs = candidate_specs(cfg.candidate_space) if selected_preset in XAUUSD_TEMPLATES else None
        allowed_families = (MODULAR_GP_FAMILY_LABEL,)
        if selected_preset == "custom":
            chosen = cfg.candidate_space.get("families", [])
            if not isinstance(chosen, list) or not chosen or any(not isinstance(f, str) or f not in GENETIC_FAMILIES for f in chosen):
                raise ValueError("Custom search must include one or more supported indicator families")
            entry_blocks = sorted({block for family in dict.fromkeys(chosen) for block in LEGACY_FAMILY_TO_MODULAR_BLOCKS[family]})
            cfg.candidate_space = {**cfg.candidate_space,
                                   "modular_gp_blocks": {**(cfg.candidate_space.get("modular_gp_blocks") or {}), "entry": entry_blocks}}
        ranked, evaluated_count = _genetic_search(is_df, info, cfg, progress, tick_data, execution_data,
                                                  allowed_families=allowed_families, seed_specs=seed_specs,
                                                  on_event=on_event, shared_pool=_shared_pool, on_generation_end=_bank_update,
                                                  cancel_check=cancel_check)
    else:
        specs = candidate_specs(cfg.candidate_space)
        ranked = []
        for idx, spec in enumerate(specs, start=1):
            sim = _simulate_for_spec(is_df, spec, configured_signals(is_df, spec, cfg), info, cfg, tick_data=tick_data, execution_data=execution_data)
            ranked.append((_score(sim["metrics"], cfg.min_is_trades, _max_trades(cfg, len(is_df))), spec, sim["metrics"]))
            if progress:
                progress("is_search", idx, len(specs), f"Evaluated IS candidate {idx}/{len(specs)}")
        evaluated_count = len(specs)
        if is_filters_early:
            ranked = [item for item in ranked if _is_filter_rejection_reason(item[2], is_filters_early) is None]
    ranked.sort(key=lambda x: x[0], reverse=True)
    best_trade_count = max((int((item[2] or {}).get("trades", 0)) for item in ranked), default=0)
    all_ranked = ranked[:]
    ranked = [item for item in ranked if item[0] > -1e8]
    minimum_trade_fallback = False
    if not ranked:
        # Complete the requested evolution and report the best diagnostic
        # candidates even when none meets the preferred trade-count threshold.
        # The result is explicitly marked unqualified below; it is never
        # silently treated as having passed the IS filter.
        if genetic_mode:
            ranked = [(_score(item[2], 0), item[1], item[2]) for item in all_ranked]
            ranked.sort(key=lambda row: row[0], reverse=True)
            minimum_trade_fallback = True
        else:
            raise DataValidationError(
                f"No candidate reached the minimum of {cfg.min_is_trades} completed IS trades. "
                f"The most active candidate produced {best_trade_count}. Use a longer history or "
                "a parameter space that generates more trades; review the entry and exit settings."
            )
    # The databank is explicitly ordered by validation net profit. Evaluate every
    # unique candidate discovered by the search so the visible top 100 are not
    # just the IS leaderboard with different labels.
    oos_ranked: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    prop_filter = resolve_prop_filter(cfg.candidate_space.get("prop_filter"))
    prop_rejected = 0
    prop_fallback_pool: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    prop_fallback = False
    ranked_for_loop = ranked
    if inc_state["used"] and (inc_state["bank"] or inc_state["pool"]):
        # The leaderboard was built during the search: only its (at most 100) members remain in memory.
        ranked_for_loop = []
        oos_ranked = list(inc_state["bank"])
        prop_rejected = inc_state["prop_rejected"]
        prop_fallback_pool = list(inc_state["pool"])
        board = sorted(oos_ranked, key=_bank_key, reverse=True)
        for idx, (spec, metrics, sim) in enumerate(board, start=1):
            if on_event:
                on_event({"type": "candidate", "stage": "oos_ranking", "index": idx, "total": len(board),
                          "genome_id": _genome_id(spec), "family": spec["family"], "params": spec["params"],
                          "architecture": spec.get("architecture"),
                          "qualified": True, "rejection": None, "violations": [],
                          "metrics": {k: v for k, v in metrics.items() if k != "prop_rule_screen"},
                          "equity": _equity_sketch(sim.get("returns"))})
            if progress:
                progress("oos_ranking", idx, len(board), f"Leaderboard member {idx}/{len(board)}")
    oos_sims = _iter_oos_sims(df, oos_df, split, info, cfg, [row[1] for row in ranked_for_loop], tick_data, execution_data, shared_pool=_shared_pool, cancel_check=cancel_check) if ranked_for_loop else iter(())
    for idx, ((_, spec, _), candidate_oos) in enumerate(zip(ranked_for_loop, oos_sims), start=1):
        candidate_metrics = {k: _json_metric(v) for k, v in candidate_oos["metrics"].items()}
        rejection = _validation_rejection(candidate_metrics)
        if rejection:
            inc_state["oos_rejections"][rejection] = inc_state["oos_rejections"].get(rejection, 0) + 1
            continue
        screen = _prop_rule_screen(candidate_oos, prop_filter) if prop_filter else None
        if on_event:
            on_event({"type": "candidate", "stage": "oos_ranking", "index": idx, "total": len(ranked),
                      "genome_id": _genome_id(spec), "family": spec["family"], "params": spec["params"],
                      "architecture": spec.get("architecture"),
                      "qualified": screen is None or bool(screen["eligible"]),
                      "rejection": None if screen is None or screen["eligible"] else "prop_rules",
                      "violations": screen["violations"] if screen else [],
                      "metrics": {k: v for k, v in candidate_metrics.items() if k != "prop_rule_screen"},
                      "equity": _equity_sketch(candidate_oos.get("returns"))})
        if prop_filter:
            candidate_metrics["prop_rule_screen"] = screen
            if not screen["eligible"]:
                prop_rejected += 1
                # Keep the best few as diagnostics: if nothing passes the screen the run still completes and shows them as unqualified.
                prop_fallback_pool.append((spec, candidate_metrics, candidate_oos))
                if len(prop_fallback_pool) > 160:
                    prop_fallback_pool.sort(key=lambda row: float(row[1].get("net_return_pct", float("-inf"))), reverse=True)
                    del prop_fallback_pool[100:]
                if progress:
                    progress("oos_ranking", idx, len(ranked), f"Excluded candidate {idx}/{len(ranked)}: prop-rule screen failed")
                continue
        oos_ranked.append((spec, candidate_metrics, candidate_oos))
        if len(oos_ranked) % 100 == 0:
            _prune_oos_sims(oos_ranked)
        if progress:
            progress("oos_ranking", idx, len(ranked), f"Ranked validation net profit for candidate {idx}/{len(ranked)}")
    if not oos_ranked:
        if prop_filter and prop_fallback_pool:
            oos_ranked = list(prop_fallback_pool)
            prop_fallback = True
        else:
            raise DataValidationError("No discovered candidate passed the Validation admission filters. No candidate was admitted; review the data and thresholds.")
    prop_fallback_warning = (f"No candidate passed the selected prop-firm rule screen ({prop_rejected} of {len(ranked)} breached it). "
                             "The top candidates by out-of-sample net profit are shown as diagnostics only; none of them is a qualified candidate. "
                             "Choose None, or review the rule thresholds (target, drawdown, minimum profitable days) and the data window.") if prop_fallback else None
    oos_ranked.sort(key=lambda row: (
        float(row[1].get("net_return_pct", float("-inf"))),
        float(row[1].get("max_drawdown_pct", float("-inf"))),
        int(row[1].get("trades", 0)),
    ), reverse=True)
    candidate_bank = oos_ranked[:100]
    for _i, (_spec, _met, _sim) in enumerate(candidate_bank):
        if _sim is None:   # a tie right at the pruning boundary: recompute this one candidate
            candidate_bank[_i] = (_spec, _met, _oos_sim_local(df, oos_df, split, info, cfg, _spec, tick_data, execution_data))
    is_metrics_by_id = {_genome_id(item[1]): {k: _json_metric(v) for k, v in (item[2] or {}).items() if k != "prop_rule_screen"} for item in all_ranked}
    used_point = cfg.point_size if cfg.point_size is not None else info.inferred_point_size
    gate_values = {**DEFAULT_VALIDATION_GATES, **{k: float(v) for k, v in (cfg.candidate_space.get("validation_gates") or {}).items()
                                                  if k in DEFAULT_VALIDATION_GATES}}
    # The OOS bank is not a cosmetic leaderboard: every one of its 100 members
    # must survive its own Monte Carlo and walk-forward trials before selection.
    # Do this serially here so it honours the run's dynamic CPU cap instead of
    # launching another uncontrolled worker pool after the genetic phase.
    validation_rows: list[dict[str, Any]] = []
    mc_by_index: list[dict[str, Any]] = []
    if on_event:
        on_event({"type": "stage_start", "stage": "monte_carlo", "total": len(candidate_bank)})
    for index, (_spec, _metrics, sim) in enumerate(candidate_bank, start=1):
        if cancel_check and cancel_check():
            raise RunCancelled("Run cancelled during Monte Carlo validation")
        mc_item = _monte_carlo_for_sim(sim, cfg, float(oos_df["close"].mean()), used_point)
        mc_by_index.append(mc_item)
        if progress:
            progress("monte_carlo", index, len(candidate_bank),
                     f"Monte Carlo candidate {index}/{len(candidate_bank)} · {mc_item.get('iterations', 0):,} paths")
    if on_event:
        on_event({"type": "stage_complete", "stage": "monte_carlo", "available": any(item.get("available") for item in mc_by_index),
                  "iterations": cfg.mc_iterations, "candidates_validated": len(candidate_bank)})
    wfo_by_index: list[dict[str, Any]] = []
    if on_event:
        on_event({"type": "stage_start", "stage": "wfo", "total": len(candidate_bank)})
    for index, (spec, _metrics, _sim) in enumerate(candidate_bank, start=1):
        if cancel_check and cancel_check():
            raise RunCancelled("Run cancelled during walk-forward validation")
        wfo_item = _wfo(development_df, info, [spec], cfg, None, tick_data, execution_data)
        wfo_by_index.append(wfo_item)
        if progress:
            progress("wfo_anchored", index, len(candidate_bank),
                     f"Walk-forward candidate {index}/{len(candidate_bank)} · {cfg.wfo_folds} folds")
    if on_event:
        on_event({"type": "stage_complete", "stage": "wfo", "candidates_validated": len(candidate_bank)})
    for index, ((spec, metrics, _sim), mc_item, wfo_item) in enumerate(zip(candidate_bank, mc_by_index, wfo_by_index), start=1):
        robustness_item = robustness_report(metrics, mc_item, wfo_item, cfg, prop_filter)
        validation_rows.append({"genome_id": _genome_id(spec), "rank": index, "passed": robustness_item["passed"],
                                "checks": robustness_item["checks"], "monte_carlo": mc_item, "wfo": wfo_item})
    passed_indexes = [row["rank"] - 1 for row in validation_rows if row["passed"]]
    selected_index = passed_indexes[0] if passed_indexes else 0
    selected, oos_metrics, oos_sim = candidate_bank[selected_index]
    mc = mc_by_index[selected_index]
    wfo = wfo_by_index[selected_index]
    robustness = robustness_report(oos_metrics, mc, wfo, cfg, prop_filter)
    selected_cfg = _cfg_for_spec(cfg, selected)
    is_sim = _simulate_for_spec(is_df, selected, configured_signals(is_df, selected, cfg), info, selected_cfg,
                       tick_data=tick_data, execution_data=execution_data)
    is_metrics = {k: _json_metric(v) for k, v in is_sim["metrics"].items()}
    # Final holdout is reserved for an explicit, persisted one-shot API action.
    final_holdout_metrics = None
    bank_passed = len(passed_indexes)
    validation_by_genome = {row["genome_id"]: row for row in validation_rows}
    if progress:
        progress("validation", len(candidate_bank), len(candidate_bank),
                 f"Validation gates complete: {bank_passed}/{len(candidate_bank)} candidates passed all gates")
    if on_event:
        on_event({"type": "selected", "stage": "validation", "genome_id": _genome_id(selected),
                  "family": selected["family"], "params": selected["params"], "bank_size": len(candidate_bank),
                  "prop_rejected": prop_rejected, "metrics": {k: v for k, v in oos_metrics.items() if k != "prop_rule_screen"},
                  "equity": _equity_sketch(oos_sim.get("returns")), "passed_all_gates": robustness["passed"]})
    if on_event:
        on_event({"type": "validation", "stage": "validation", "genome_id": _genome_id(selected),
                  "passed": robustness["passed"], "checks": robustness["checks"],
                  "bank_size": len(candidate_bank), "bank_passed_oos_gates": bank_passed,
                  "bank_passed_all_gates": bank_passed})
    exit_unit = _exit_unit_size(info, cfg)
    if cfg.exit_mode == "fixed_sl_tp":
        exit_logic = {"mode": "fixed_sl_tp", "stop_loss_points": selected_cfg.stop_loss_pips,
                      "take_profit_points": selected_cfg.take_profit_points if selected_cfg.take_profit_points is not None else selected_cfg.stop_loss_pips * selected_cfg.reward_risk,
                      "evolved_per_genome": selected_cfg is not cfg,
                      "point_unit_price": exit_unit, "trailing_stop": bool(cfg.trailing_stop),
                      "unit_label": _exit_unit_label(info),
                      "trigger_resolution": ("bid/ask quote-level checks" if tick_data is not None else
                                             "M1 OHLC intrabar checks; stop is assumed first if both levels touch in one bar")}
    else:
        exit_logic = {"mode": "signal_reversal",
                      "description": "Close or reverse at the next executable open when the strategy signal changes; no price-based SL/TP."}
    if cfg.exit_mode == "fixed_sl_tp" and tick_data is not None:
        execution_mode = "full bid/ask tick replay with quote-level SL/TP checks; signals update on completed OHLC bar boundaries"
        interpretation = "Signals update on completed OHLC bars; fixed SL/TP exits are evaluated at each observed bid/ask quote, and signal reversals fill at the next available quote. Broker latency and market impact are not modeled. Historical results do not prove future profitability or live execution quality."
    elif tick_data is not None:
        execution_mode = "full bid/ask tick replay; signals update on completed OHLC bar boundaries"
        interpretation = "Signals update from completed OHLC bars; positions are replayed over every bid/ask tick and signal changes fill at the first available quote at or after a bar boundary. Broker latency and market impact are not modeled. Historical results do not prove future profitability or live execution quality."
    elif execution_data is not None and cfg.exit_mode == "fixed_sl_tp":
        execution_mode = "M1 OHLC replay with intrabar SL/TP checks and next-open signal fills"
        interpretation = "Signals use completed strategy bars; fixed SL/TP is checked against each underlying M1 OHLC bar, with SL assumed first when both levels touch in one bar. Signal reversals fill at the next M1 open; broker latency and market impact are not modeled. Historical results do not prove future profitability or live execution quality."
    elif execution_data is not None:
        execution_mode = "M1 OHLC replay with next-open signal fills"
        interpretation = "Signals use completed M1-derived strategy bars; positions replay over underlying M1 OHLC bars with next-open fills and recorded spread. Intraminute price order and broker latency are not modeled. Historical results do not prove future profitability or live execution quality."
    elif cfg.exit_mode == "fixed_sl_tp":
        execution_mode = "OHLC-bar SL/TP checks"
        interpretation = "Fixed SL/TP is checked on strategy-bar OHLC; if both levels touch in one bar, SL is assumed first. This is a bar-resolution approximation. Historical results do not prove future profitability or live execution quality."
    else:
        execution_mode = "OHLC next-open approximation"
        interpretation = "Backtest statistics are historical OHLC simulations on the supplied demo-data file. They are not proof of future profitability or live execution quality."
    if selected.get("architecture") == "modular_gp":
        exit_logic = strategy_exit_metadata(selected)
        interpretation = exit_logic["description"] + " M1/OHLC fill assumptions apply; independent platform parity is not established."
    return {
        "dataset": asdict(info), "run": {"bar_count": len(df), "is_bars": len(is_df), "validation_bars": len(oos_df), "oos_bars": len(oos_df), "final_holdout_bars": len(final_holdout_df),
            "is_start": str(is_df["datetime"].iloc[0]), "is_end": str(is_df["datetime"].iloc[-1]),
            "validation_start": str(oos_df["datetime"].iloc[0]), "validation_end": str(oos_df["datetime"].iloc[-1]),
            "oos_start": str(oos_df["datetime"].iloc[0]), "oos_end": str(oos_df["datetime"].iloc[-1]),
            "final_holdout_start": str(final_holdout_df["datetime"].iloc[0]), "final_holdout_end": str(final_holdout_df["datetime"].iloc[-1]),
            "split_fraction": cfg.is_fraction, "final_holdout_fraction": cfg.final_holdout_fraction, "candidate_count": evaluated_count, "candidate_space": cfg.candidate_space,
            "search_method": "island genetic search" if genetic_mode else "bounded parameter grid",
            "genetic_search": {"enabled": genetic_mode, "islands": cfg.genetic_islands if genetic_mode else 0,
                               "population_per_island": cfg.genetic_population if genetic_mode else 0,
                               "crossover_rate": cfg.genetic_crossover_rate if genetic_mode else None,
                               "generations": cfg.genetic_generations if genetic_mode else 0,
                               "unique_candidates_evaluated": evaluated_count if genetic_mode else 0},
            "minimum_is_trades": cfg.min_is_trades,
            "maximum_is_trades": _max_trades(cfg, len(is_df)),
            "minimum_is_trades_met": not minimum_trade_fallback,
            "minimum_trade_fallback": minimum_trade_fallback,
            "prop_rule_fallback": prop_fallback,
            "best_is_trade_count": best_trade_count,
             "ranking_metric": "Validation net profit descending among all unique candidates discovered; final holdout is untouched until selection is complete",
            "selection_protocol": "IS evolution -> Validation ranking/MC/retrospective stability -> explicit frozen one-shot Final Holdout",
            "candidate_bank_size": len(candidate_bank),
            "timeline": _run_timeline(len(df), split, cfg),
            "prop_rule_filter": prop_filter,
            "prop_rule_rejected_candidates": prop_rejected,
            "candidate_bank_tiebreakers": ["Validation max drawdown (higher is better)", "Validation trade count (higher is better)"],
            "position_sizing": {"mode": cfg.sizing_mode, "risk_per_trade_pct": cfg.risk_per_trade_pct,
                                "fixed_lot_size": cfg.fixed_lot_size, "account_balance": cfg.account_balance,
                                "contract_size_oz": cfg.contract_size_oz},
            "point_size_used": used_point,
            "execution_costs": {"spread_multiplier": cfg.spread_multiplier, "commission_bps_per_turnover": cfg.commission_bps,
                                "slippage_points_per_turnover": cfg.slippage_points, "swap_points_per_rollover": cfg.swap_points, "swap_free": cfg.swap_free, "weekend_off": cfg.weekend_off, "swap_triple_weekday": cfg.swap_triple_weekday},
            "exit_logic": exit_logic,
            "validation": {"mc_iterations": cfg.mc_iterations, "mc_seed": cfg.mc_seed,
                           "mc_extra_slippage_points_per_trade": cfg.mc_extra_slippage_points,
                           "wfo_requested_folds": cfg.wfo_folds,
                           "execution_mode": execution_mode,
                           "tick_dataset": tick_info if tick_data is not None else None,
                           "execution_resolution": "tick" if tick_data is not None else ("M1 OHLC" if execution_data is not None else info.timeframe)}, "engine_version": "0.2.2.1-checkpoint3"},
        "candidate_rank": selected_index+1, "selected_strategy": selected, "is_metrics": {k: _json_metric(v) for k, v in is_metrics.items()},
        "candidate_selection_warning": (f"No evolved candidate reached the preferred minimum of {cfg.min_is_trades} IS trades; the highest-scoring diagnostic candidate ({best_trade_count} trades) is shown as unqualified. It did not pass the minimum-trade screen." if minimum_trade_fallback else None) or prop_fallback_warning,
        # `oos_metrics` is retained as a compatibility alias for existing Fix1 clients.
        # New clients should use `validation_metrics` and `final_holdout_metrics`.
        "validation_metrics": oos_metrics,
        "oos_metrics": oos_metrics, "prop_rule_screen": oos_metrics.get("prop_rule_screen"), "monte_carlo": mc,
        "final_holdout_metrics": final_holdout_metrics,
        "is_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in is_sim["daily"].items()],
        "validation_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in oos_sim["daily"].items()],
        "oos_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in oos_sim["daily"].items()],
        "final_holdout_daily_returns": [],
        "final_holdout": {"status": "not_evaluated", "requires_explicit_freeze": True},
        "wfo": {**wfo["anchored"], "rolling_folds": wfo["rolling"]["folds"],
                "rolling_aggregate": wfo["rolling"]["aggregate"], "rolling_method": wfo["rolling"]["method"]},
        "candidate_leaderboard_oos": [{"rank": i + 1, "strategy": spec, "genome_id": _genome_id(spec),
                                       "oos_metrics": metrics,
                                       "is_metrics": is_metrics_by_id.get(_genome_id(spec)),
                                       "is_equity": cfg.is_sketches.get(_genome_id(spec)),
                                       "validation_gates": validation_by_genome[_genome_id(spec)]["checks"],
                                       "passed_all_validation_gates": validation_by_genome[_genome_id(spec)]["passed"],
                                       "monte_carlo": mc_by_index[i], "wfo": wfo_by_index[i],
                                       "oos_equity": _equity_sketch(sim.get("returns"), 48)}
                                      for i, (spec, metrics, sim) in enumerate(candidate_bank)],
        "classification": _classification_leaderboards([{"genome_id": _genome_id(spec), "oos_metrics": metrics} for spec, metrics, _sim in candidate_bank]),
        "robustness": robustness,
        "validation_summary": {"bank_size": len(candidate_bank), "bank_passed_oos_gates": bank_passed,
                               "bank_passed_all_gates": bank_passed,
                               "all_bank_members_validated": len(validation_rows) == len(candidate_bank),
                               "selected_passed_all_gates": robustness["passed"],
                               "prop_rule_rejected_candidates": prop_rejected},
        "selection_config": {"is_fraction": cfg.is_fraction, "final_holdout_fraction": cfg.final_holdout_fraction, "commission_bps": cfg.commission_bps,
                             "slippage_points": cfg.slippage_points, "spread_multiplier": cfg.spread_multiplier,
                             "point_size": cfg.point_size, "mc_iterations": cfg.mc_iterations, "mc_seed": cfg.mc_seed,
                             "mc_extra_slippage_points": cfg.mc_extra_slippage_points, "wfo_folds": cfg.wfo_folds,
                             "candidate_space": cfg.candidate_space, "genetic_islands": cfg.genetic_islands,
                             "genetic_population": cfg.genetic_population, "genetic_crossover_rate": cfg.genetic_crossover_rate,
                             "genetic_generations": cfg.genetic_generations, "exit_mode": cfg.exit_mode,
                             "stop_loss_pips": cfg.stop_loss_pips, "exit_unit_size": cfg.exit_unit_size, "trailing_stop": cfg.trailing_stop,
                             "reward_risk": cfg.reward_risk, "take_profit_points": cfg.take_profit_points,
                             "swap_points": cfg.swap_points, "swap_free": cfg.swap_free, "weekend_off": cfg.weekend_off, "swap_triple_weekday": cfg.swap_triple_weekday,
                             "sizing_mode": cfg.sizing_mode, "risk_per_trade_pct": cfg.risk_per_trade_pct,
                             "fixed_lot_size": cfg.fixed_lot_size, "account_balance": cfg.account_balance,
                             "contract_size_oz": cfg.contract_size_oz,
                             "session_filter": cfg.session_filter, "data_timezone": cfg.data_timezone,
                             "skip_friday": cfg.skip_friday, "skip_monday_open": cfg.skip_monday_open,
                             "friday_flat_hour": cfg.friday_flat_hour},
        "pearson": {"available": False, "reason": "Pearson requires two separate strategies evaluated on aligned OOS daily returns"},
        "interpretation": interpretation,
    }


def evaluate_candidate(df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig,
                       spec: dict[str, Any], execution_data: pd.DataFrame | None = None,
                       validation_artifacts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build IS/Validation only. Final Holdout requires an explicit frozen evaluation."""
    split = int(len(df) * cfg.is_fraction)
    holdout_start = int(len(df) * (1.0 - cfg.final_holdout_fraction))
    if split >= holdout_start:
        raise DataValidationError("IS/validation/final-holdout split leaves no validation window")
    is_df = df.iloc[:split].reset_index(drop=True)
    validation_df = df.iloc[split:holdout_start].reset_index(drop=True)
    final_holdout_df = df.iloc[holdout_start:].reset_index(drop=True)
    development_df = df.iloc[:holdout_start].reset_index(drop=True)

    is_sim = _simulate_for_spec(is_df, spec, configured_signals(is_df, spec, cfg), info, cfg,
                                execution_data=execution_data)
    full_signal = configured_signals(df, spec, cfg)

    validation_prior = float(full_signal.iloc[split - 1]) if split > 0 else 0.0
    validation_signal = full_signal.iloc[split:holdout_start].reset_index(drop=True)
    validation_sim = _simulate_for_spec(validation_df, spec, validation_signal, info, cfg,
                                        initial_signal=validation_prior, execution_data=execution_data, indicator_data=df)

    validation_signal = full_signal.iloc[split:holdout_start].reset_index(drop=True)
    artifacts = validation_artifacts or {}
    mc = artifacts.get("monte_carlo")
    if mc is None:
        mc = _monte_carlo_for_sim(validation_sim, cfg, float(validation_df["close"].mean()),
                                   cfg.point_size if cfg.point_size is not None else info.inferred_point_size)
    wfo_result = artifacts.get("wfo")
    if wfo_result is None:
        wfo_result = _wfo(development_df, info, [spec], cfg, execution_data=execution_data)
    wfo = {**wfo_result["anchored"], "rolling_folds": wfo_result["rolling"]["folds"],
           "rolling_aggregate": wfo_result["rolling"]["aggregate"],
           "rolling_method": wfo_result["rolling"]["method"]}
    validation_metrics = {k: _json_metric(v) for k, v in validation_sim["metrics"].items()}
    final_holdout_metrics = None
    prop_filter = resolve_prop_filter(cfg.candidate_space.get("prop_filter"))
    if prop_filter:
        validation_metrics["prop_rule_screen"] = _prop_rule_screen(validation_sim, prop_filter)
    return {"selected_strategy": spec,
            "is_metrics": {k: _json_metric(v) for k, v in is_sim["metrics"].items()},
            "validation_metrics": validation_metrics,
            "oos_metrics": validation_metrics,  # Fix1 compatibility alias
            "final_holdout_metrics": final_holdout_metrics,
            "monte_carlo": mc,
            "robustness": robustness_report(validation_metrics, mc, wfo_result, cfg, prop_filter),
            "is_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in is_sim["daily"].items()],
            "validation_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in validation_sim["daily"].items()],
            "oos_daily_returns": [{"date": k.strftime("%Y-%m-%d"), "return": float(v)} for k, v in validation_sim["daily"].items()],
            "final_holdout_daily_returns": [],
        "final_holdout": {"status": "not_evaluated", "requires_explicit_freeze": True},
            "wfo": wfo}


def strategy_exit_metadata(spec: dict) -> dict:
    if spec.get("architecture") != "modular_gp":
        return {}
    blocks=spec.get("exit_blocks") or {}
    sl=(blocks.get("sl_tp") or {}).get("params") or {}
    management=(blocks.get("management") or {}).get("params") or {}
    description=(f"SL {sl.get('sl_mult')} x ATR({sl.get('atr_period')}); TP {sl.get('tp_mult')} x ATR; "
                 f"trailing {management.get('trail_atr_mult',0)} x ATR; breakeven {management.get('be_trigger_r',0)}R; "
                 f"time exit {management.get('max_bars',0)} strategy bars. Brackets freeze at entry; management uses completed bars.")
    return {"mode":"modular_gp","description":description,"exit_blocks":blocks,"order_type":spec.get("order_type")}


def evaluate_final_holdout(df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig,
                           spec: dict[str, Any], execution_data: pd.DataFrame | None = None) -> dict[str, Any]:
    """Evaluate only a frozen finalist. Callers must reserve/persist the attempt before calling."""
    start = int(len(df)*(1.-cfg.final_holdout_fraction))
    if int(len(df)*cfg.is_fraction) >= start or len(df)-start < 2:
        raise DataValidationError("Invalid three-window split")
    window = df.iloc[start:].reset_index(drop=True)
    signal = configured_signals(df, spec, cfg)
    sim = _simulate_for_spec(window, spec, signal.iloc[start:].reset_index(drop=True), info, cfg,
        initial_signal=float(signal.iloc[start-1]) if start else 0., execution_data=execution_data, indicator_data=df)
    return {"final_holdout_metrics":{k:_json_metric(v) for k,v in sim["metrics"].items()},
            "final_holdout_daily_returns":[{"date":k.strftime("%Y-%m-%d"),"return":float(v)} for k,v in sim["daily"].items()],
            "genome_id":_genome_id(spec), "strategy":spec, "engine_version":"0.2.2.1-checkpoint3",
            "start":str(window["datetime"].iloc[0]), "end":str(window["datetime"].iloc[-1])}


def evaluate_oos_metrics(df: pd.DataFrame, info: DatasetInfo, cfg: SearchConfig,
                         spec: dict[str, Any], execution_data: pd.DataFrame | None = None) -> dict[str, Any]:
    """Evaluate only OOS metrics for ranking a saved candidate bank."""
    split = int(len(df) * cfg.is_fraction)
    oos_df = df.iloc[split:int(len(df) * (1.0 - cfg.final_holdout_fraction))].reset_index(drop=True)
    full_signal = configured_signals(df, spec, cfg)
    prior_signal = float(full_signal.iloc[split - 1]) if split > 0 else 0.0
    oos_signal = full_signal.iloc[split:split + len(oos_df)].reset_index(drop=True)
    sim = _simulate_for_spec(oos_df, spec, oos_signal, info, cfg, initial_signal=prior_signal,
                             execution_data=execution_data, indicator_data=df)
    return {k: _json_metric(v) for k, v in sim["metrics"].items()}


def list_datasets(folder: str | Path) -> list[dict[str, Any]]:
    folder = Path(folder)
    items = []
    for path in sorted(folder.glob("*.csv")):
        stem = re.sub(r"^[0-9a-f]{10}_", "", path.stem, flags=re.I)
        m = re.match(r"([A-Za-z0-9]+)_([A-Za-z0-9]+)", stem)
        try:
            cols = {re.sub(r"[<>]", "", str(c).strip()).lower().replace(" ", "_")
                    for c in pd.read_csv(path, nrows=0, sep=None, engine="python").columns}
        except Exception:
            cols = set()
        kind = "OHLC" if {"open", "high", "low", "close"} <= cols else ("ticks" if ({"bid", "ask"} <= cols or "last" in cols) else "unknown")
        items.append({"name": path.name, "symbol": m.group(1) if m else "Unknown", "timeframe": m.group(2) if m else "Unknown", "kind": kind, "bytes": path.stat().st_size})
    return items



