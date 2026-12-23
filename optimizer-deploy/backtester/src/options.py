"""Every optimize option in one place. The web page reads and writes these values.

Times are chart times in UTC+7, the timezone on your TradingView clock.
"""
import json
from pathlib import Path

OPTIONS_PATH = Path("data/options.json")

# (name, type, default, label). Types: text, int, float, bool, select (choices in SELECTS).
FIELDS = [
    ("exchange", "select", "bybit", "Exchange"),
    ("symbol", "text", "AVNTUSDT", "Coin (perpetual, for a single run)"),
    ("interval", "select", "30", "Timeframe, minutes"),
    ("rr", "float", 2.0, "Reward to risk, kept fixed"),
    ("fees", "bool", False, "Include trading fees in expectancy"),
    ("fee_percent", "float", 0.055, "Fee per fill, percent"),
    ("rank_by", "select", "win_rate", "Rank by"),
    ("min_resolved", "int", 30, "Minimum resolved trades"),
    ("session", "bool", False, "Enable session filter"),
    ("session_start", "text", "0800", "Session start, HHMM"),
    ("session_end", "text", "2100", "Session end, HHMM"),
    ("date_start", "text", "2025-11-01 01:00", "Start date, UTC+7"),
    ("date_end", "text", "2030-01-01 07:00", "End date, UTC+7"),
    ("use_adx", "bool", True, "Enable ADX filter"),
    ("adx_len", "int", 14, "ADX length"),
    ("adx_min", "float", 25.0, "Minimum ADX"),
    ("run_adx_search", "bool", True, "Search the ADX length after the EMA and fib searches"),
    ("adx_len_start", "int", 7, "ADX length search, from"),
    ("adx_len_end", "int", 21, "ADX length search, to"),
    ("adx_len_step", "int", 1, "ADX length search, step"),
    ("fib_entry_start", "float", 0.825, "Entry fib, for the EMA sweep"),
    ("fib_sl_start", "float", -1.885, "Stop loss fib, for the EMA sweep"),
    ("fib_tp_start", "float", 6.488, "Take profit fib, for the EMA sweep"),
    ("run_fib_search", "bool", False, "Run the fib search after the EMA sweep"),
    ("ema2", "int", 550, "EMA 2, fixed"),
    ("ema3", "int", 550, "EMA 3, fixed"),
    ("fix_ema1", "bool", False, "Fix EMA 1 (no sweep)"),
    ("fixed_ema1", "int", 20, "EMA 1 fixed value"),
    ("fix_ema2", "bool", True, "Fix EMA 2 (no sweep)"),
    ("fix_ema3", "bool", True, "Fix EMA 3 (no sweep)"),
    ("fix_ema4", "bool", False, "Fix EMA 4 (no sweep)"),
    ("ema4_during_a", "int", 1000, "EMA 4 fixed value (used when EMA 4 is not swept)"),
    ("a_start", "int", 50, "Sweep A (EMA 1) start"),
    ("a_end", "int", 550, "Sweep A (EMA 1) end"),
    ("a_step", "int", 1, "Sweep A (EMA 1) step"),
    ("b_start", "int", 600, "Sweep B (EMA 4) start"),
    ("b_end", "int", 1800, "Sweep B (EMA 4) end"),
    ("b_step", "int", 3, "Sweep B (EMA 4) step"),
    ("c_start", "int", 50, "Sweep C (EMA 2) start, if EMA 2 is not fixed"),
    ("c_end", "int", 550, "Sweep C (EMA 2) end"),
    ("c_step", "int", 1, "Sweep C (EMA 2) step"),
    ("d_start", "int", 50, "Sweep D (EMA 3) start, if EMA 3 is not fixed"),
    ("d_end", "int", 550, "Sweep D (EMA 3) end"),
    ("d_step", "int", 1, "Sweep D (EMA 3) step"),
    ("entry_min", "float", 0.50, "Fib entry search, from"),
    ("entry_max", "float", 0.95, "Fib entry search, to"),
    ("entry_step", "float", 0.01, "Fib entry search, step"),
    ("sl_min", "float", -0.01, "Fib stop loss search, from"),
    ("sl_max", "float", -1.99, "Fib stop loss search, to"),
    ("sl_step", "float", -0.01, "Fib stop loss search, step"),
    # Goal, search style and size limit (Optimize page)
    ("rank_dir", "select", "max", "Goal"),
    ("search_mode", "select", "chain", "How to search the EMAs"),
    ("dedup", "bool", True, "Skip reordered duplicates (all-together search)"),
    ("combo_cap", "int", 20000, "Test cap (a run above this is refused)"),
    # Run behaviour and notifications (Settings page)
    ("apply_best", "bool", False, "When a coin run ends, put its best values into the fixed fields"),
    ("sound", "bool", True, "Ring a chime when a run finishes"),
    ("volume", "float", 0.6, "Volume, 0 to 1"),
    ("repeat", "int", 2, "Chime repeats, 1 to 5"),
    # Trade sizing for the monthly report (Monthly page)
    ("trade_amount", "float", 100.0, "Trade amount, USD"),
    ("leverage", "float", 1.0, "Leverage used for sizing"),
]

# Fields that live on the Settings and Monthly pages, so the Optimize form does not post them.
SETTINGS_FIELDS = ["apply_best", "sound", "volume", "repeat"]
MONTHLY_FIELDS = ["trade_amount", "leverage"]
OPTIMIZE_FIELDS = [name for name, _, _, _ in FIELDS if name not in SETTINGS_FIELDS + MONTHLY_FIELDS]

SELECTS = {
    "exchange": ["bybit", "binance"],
    "interval": ["15", "30", "60", "120", "180", "240"],
    "rank_by": ["win_rate", "expectancy_r", "expectancy_gross", "wins", "losses", "resolved", "live"],
    "rank_dir": ["max", "min"],
    "search_mode": ["chain", "grid"],
}

# Words shown in a drop-down in place of the stored value.
SELECT_LABELS = {
    "exchange": {"bybit": "Bybit", "binance": "Binance"},
    "rank_by": {"win_rate": "Win rate", "expectancy_r": "Expectancy R (after fees if on)",
                "expectancy_gross": "Expectancy R (before fees)", "wins": "Wins", "losses": "Losses",
                "resolved": "Resolved trades", "live": "Live trades"},
    "rank_dir": {"max": "Highest", "min": "Lowest"},
    "search_mode": {"chain": "One EMA at a time, in order", "grid": "All swept EMAs together"},
}

LIMITS = {"int": (1, 5000), "float": (-10.0, 10.0)}


def defaults():
    return {name: default for name, _, default, _ in FIELDS}


def parse(form, names=None):
    """Turn posted form values (dict of str to list of str) into typed options.

    names limits the parse to those fields; every other option keeps its saved value.
    Checkboxes that are missing from the form mean False. Raises ValueError with a readable message.
    """
    out = load() if names is not None else {}
    for name, kind, default, label in FIELDS:
        if names is not None and name not in names:
            continue
        raw = form.get(name, [""])[0]
        if kind == "bool":
            out[name] = name in form
            continue
        raw = (raw or "").strip()
        if raw == "":
            raise ValueError(f"{label} is required")
        if kind == "int":
            try:
                out[name] = int(raw)
            except ValueError:
                raise ValueError(f"{label} must be a whole number") from None
        elif kind == "float":
            try:
                out[name] = float(raw)
            except ValueError:
                raise ValueError(f"{label} must be a number") from None
        elif kind == "select":
            if raw not in SELECTS[name]:
                raise ValueError(f"{label} must be one of {', '.join(SELECTS[name])}")
            out[name] = raw
        else:
            out[name] = raw
    validate(out)
    return out


def validate(o):
    for p in ("a", "b", "c", "d"):
        if o[f"{p}_start"] > o[f"{p}_end"]:
            raise ValueError(f"Sweep {p.upper()} start must not be above its end")
        if o[f"{p}_step"] < 1:
            raise ValueError(f"Sweep {p.upper()} step must be at least 1")
    if o["entry_min"] >= o["entry_max"] or o["entry_step"] <= 0:
        raise ValueError("Entry search needs entry_min below entry_max and a positive step")
    if o["sl_step"] >= 0 or o["sl_min"] <= o["sl_max"]:
        raise ValueError("Stop loss search must go from a higher value down to a lower one with a negative step")
    if o["adx_len"] < 1:
        raise ValueError("ADX length must be at least 1")
    if o["adx_min"] < 0:
        raise ValueError("Minimum ADX cannot be negative")
    if o["adx_len_start"] < 1 or o["adx_len_end"] < 1 or o["adx_len_step"] < 1:
        raise ValueError("ADX length search values must be at least 1")
    if o["adx_len_start"] > o["adx_len_end"]:
        raise ValueError("ADX length search start must not be above its end")
    if o["rr"] <= 0:
        raise ValueError("Reward to risk must be above 0")
    if o["fee_percent"] < 0:
        raise ValueError("Fee cannot be negative")
    if o["min_resolved"] < 1:
        raise ValueError("Minimum resolved trades must be at least 1")
    if o["combo_cap"] < 1:
        raise ValueError("The test cap must be at least 1")
    if not 0 <= o["volume"] <= 1:
        raise ValueError("Volume must be between 0 and 1")
    if not 1 <= o["repeat"] <= 5:
        raise ValueError("Chime repeats must be between 1 and 5")
    if o["trade_amount"] <= 0:
        raise ValueError("Trade amount must be above 0")
    if o["leverage"] <= 0:
        raise ValueError("Leverage must be above 0")
    for key in ("session_start", "session_end"):
        if len(o[key]) != 4 or not o[key].isdigit():
            raise ValueError(f"{key} must be HHMM, for example 0800")
    return o


def load():
    if OPTIONS_PATH.exists():
        saved = json.loads(OPTIONS_PATH.read_text(encoding="utf-8"))
        merged = defaults()
        merged.update({k: v for k, v in saved.items() if k in merged})
        return merged
    return defaults()


def save(o):
    validate(o)
    OPTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OPTIONS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, indent=2), encoding="utf-8")
    tmp.replace(OPTIONS_PATH)
