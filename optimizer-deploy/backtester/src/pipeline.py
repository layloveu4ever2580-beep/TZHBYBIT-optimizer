"""Run one coin end to end, or the whole watchlist, using the saved options.

Per coin:
  1. EMA sweep A then B, with the entry, stop and take profit fib levels from the options.
  2. Optional fib search on the best EMA set (only when run_fib_search is on).
     Take profit then follows the fixed reward to risk.
Results go to data/results/<interval>m/<SYMBOL>.json. Runs skip coins that already have a result.
After each letter finishes, the top 3 coins go to reports/<interval>m-<letter>.md.
"""
import json
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import binance_data, bybit_data, reports, sweep_run
from src.strategy import Params

HCM = timezone(timedelta(hours=7))
DAY_MS = 86_400_000
WARMUP_DAYS = 90
WATCHLIST = Path("..") / "sweep-runner" / "data" / "watchlist.json"
RESULTS = Path("data") / "results"
REPORTS = Path("reports")


def hcm_ms(text):
    dt = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=HCM)
    return int(dt.timestamp() * 1000)


def hhmm(text):
    return int(text[:2]) * 60 + int(text[2:])


def base_params(o):
    """Fixed fib levels for the EMA sweep. rr is None so take profit stays at fib_tp_start."""
    return Params(
        fib_entry=o["fib_entry_start"],
        fib_sl=o["fib_sl_start"],
        fib_tp=o["fib_tp_start"],
        rr=None,
        use_session=o["session"],
        session_start=hhmm(o["session_start"]),
        session_end=hhmm(o["session_end"]),
        start_ms=hcm_ms(o["date_start"]),
        end_ms=hcm_ms(o["date_end"]),
        fees=o["fees"],
        fee_rate=o["fee_percent"] / 100,
        use_adx=o["use_adx"],
        adx_len=o["adx_len"],
        adx_min=o["adx_min"],
    )


def sweep_cfg(o):
    return {
        "a_range": (o["a_start"], o["a_end"], o["a_step"]),
        "b_range": (o["b_start"], o["b_end"], o["b_step"]),
        "ema2": o["ema2"],
        "ema3": o["ema3"],
        "ema4_during_a": o["ema4_during_a"],
        "min_resolved": o["min_resolved"],
        "rank_by": o["rank_by"],
    }


def ema_cfg(o):
    """Which EMAs to sweep (in order 1, 2, 3, 4), their ranges, and the fixed values for the rest."""
    fixed = {1: o["fixed_ema1"], 2: o["ema2"], 3: o["ema3"], 4: o["ema4_during_a"]}
    ranges = {1: (o["a_start"], o["a_end"], o["a_step"]), 2: (o["c_start"], o["c_end"], o["c_step"]),
              3: (o["d_start"], o["d_end"], o["d_step"]), 4: (o["b_start"], o["b_end"], o["b_step"])}
    order = [k for k in (1, 2, 3, 4) if not o[f"fix_ema{k}"]]
    return {"order": order, "ranges": ranges, "fixed": fixed,
            "rank_by": o["rank_by"], "rank_dir": o["rank_dir"], "min_resolved": o["min_resolved"]}


def fib_cfg(o):
    return {
        "entry_range": (o["entry_min"], o["entry_max"], o["entry_step"]),
        "sl_range": (o["sl_min"], o["sl_max"], o["sl_step"]),
        "rr": o["rr"],
        "min_resolved": o["min_resolved"],
        "rank_by": o["rank_by"],
        "rank_dir": o["rank_dir"],
    }


def adx_cfg(o):
    return {
        "len_range": (o["adx_len_start"], o["adx_len_end"], o["adx_len_step"]),
        "min_resolved": o["min_resolved"],
        "rank_by": o["rank_by"],
        "rank_dir": o["rank_dir"],
    }


def adx_search_on(o):
    return bool(o["use_adx"] and o["run_adx_search"])


def plan_counts(o):
    """How many tests a coin run will do. Used for the page and for the test cap.

    Returns {mode, ema_total, fib_total, total, raw, exact}. In the all-together search, ema_total
    is the number of mixes left after reordered duplicates are removed (an estimate when exact is False).
    """
    cfg = ema_cfg(o)
    exact = True
    raw = None
    if o["search_mode"] == "grid" and cfg["order"]:
        raw = sweep_run.raw_count(cfg)
        if o["dedup"] and len(cfg["order"]) > 1:
            ema_total, exact = sweep_run.estimate_unique(cfg)
        else:
            ema_total = raw
    else:
        ema_total = sum(len(sweep_run.grid(*cfg["ranges"][k])) for k in cfg["order"]) or 1
    fib_total = 0
    if o["run_fib_search"]:
        fc = fib_cfg(o)
        fib_total = len(sweep_run.grid(*fc["entry_range"])) * len(sweep_run.grid(*fc["sl_range"]))
    adx_total = len(sweep_run.grid(*adx_cfg(o)["len_range"])) if adx_search_on(o) else 0
    return {"mode": o["search_mode"], "ema_total": ema_total, "fib_total": fib_total, "adx_total": adx_total,
            "total": ema_total + fib_total + adx_total, "raw": raw, "exact": exact}


def check_plan(o):
    """Raise ValueError (a readable message) when the run is too big for the test cap."""
    try:
        plan = plan_counts(o)
    except ValueError as exc:       # a search too large to list at all
        raise ValueError(str(exc)) from None
    if plan["total"] > o["combo_cap"]:
        raise ValueError(f"That run is {plan['total']:,} tests, above the cap of {o['combo_cap']:,}. "
                         f"Narrow the ranges or raise the cap.")
    return plan


def source(o):
    """The candle source for the chosen exchange."""
    return binance_data if o.get("exchange") == "binance" else bybit_data


def result_dir(o):
    """Folder for saved results. Binance gets its own, so the two exchanges never overwrite each other."""
    return RESULTS / (f"{o['interval']}m-binance" if o.get("exchange") == "binance" else f"{o['interval']}m")


def _bars(symbol, o):
    warm = hcm_ms(o["date_start"]) - WARMUP_DAYS * DAY_MS
    now = int(time.time() * 1000)
    return source(o).cached(symbol, warm, now, interval=o["interval"])


def _result_block(row):
    return {
        "resolved": row["resolved"],
        "wins": row["wins"],
        "losses": row["losses"],
        "live": row["live"],
        "cancelled": row["cancelled"],
        "win_rate": row["win_rate"],
        "expectancy_r": row["expectancy_r"],
        "expectancy_gross": row["expectancy_gross"],
    }


TOP_N = 10

# Live progress for the page. The page reads this while a job runs.
PROGRESS = {"label": "", "run_done": 0, "run_total": 1, "coins_done": 0, "coins_total": 1,
            "best": None, "current": ""}


def reset_progress(coins_total=1):
    PROGRESS.update(label="", run_done=0, run_total=1, coins_done=0, coins_total=coins_total,
                    best=None, current="")


class StopRequested(Exception):
    """Raised inside a coin when the user presses Stop. A stopped coin is not saved."""


def _offset_tick(offset, should_stop=None):
    """Progress callback for one stage. Adds the runs of earlier stages, so the count only goes up.

    It also checks the Stop flag after every run, so Stop takes effect within one run.
    """
    def tick(done, total):
        PROGRESS["run_done"] = offset + done
        if should_stop and should_stop():
            raise StopRequested()
    return tick


def metric_text(key, value):
    """A metric as the page shows it."""
    if value is None:
        return "n/a"
    if key == "win_rate":
        return f"{value * 100:.2f}%"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _row_text(r):
    text = f"EMA {r.get('ema1')}/{r.get('ema2')}/{r.get('ema3')}/{r.get('ema4')}"
    if "entry" in r:
        text += f" · entry {r['entry']} · stop {r['sl']}"
    return text


def _track(row, o):
    """Remember the row just tested, and keep the best so far, for the progress card."""
    PROGRESS["current"] = _row_text(row)
    key = o["rank_by"]
    if row["resolved"] < o["min_resolved"] or row.get(key) is None:
        return
    cur = PROGRESS.get("best")
    if cur is None or sweep_run.is_better(row[key], cur["score"], o["rank_dir"]):
        PROGRESS["best"] = {"score": row[key], "text": f"{metric_text(key, row[key])} · {_row_text(row)}"}


def _top10(rows, o, ema):
    """The best TOP_N runs of a coin, ranked by the chosen metric, with at least min_resolved trades.

    ema: {1: .., 2: .., 3: .., 4: ..} used for rows that do not carry their own EMA values.
    """
    key = o["rank_by"]
    eligible = [r for r in rows if r["resolved"] >= o["min_resolved"] and r.get(key) is not None]
    eligible = sweep_run.sort_best_first(eligible, key, o.get("rank_dir", "max"))
    out = []
    for r in eligible[:TOP_N]:
        if "tp" in r:
            entry, sl, tp = r["entry"], r["sl"], r["tp"]
        elif "entry" in r:
            entry, sl = r["entry"], r["sl"]
            tp = round(entry + o["rr"] * (entry - sl), 6)
        else:
            entry, sl, tp = o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]
        out.append({
            "adx_len": r.get("adx_len"),
            "ema1": r.get("ema1", ema[1]), "ema2": r.get("ema2", ema[2]),
            "ema3": r.get("ema3", ema[3]), "ema4": r.get("ema4", ema[4]),
            "entry": entry, "sl": sl, "tp": tp,
            "resolved": r["resolved"], "wins": r["wins"], "losses": r["losses"], "live": r["live"],
            "win_rate": r["win_rate"], "expectancy_r": r["expectancy_r"],
        })
    return out


STAGE_LABELS = {"grid": "All together", "fib": "Fib"}


def _report_row(r, o):
    """One tested row as the list stored in a report (order of reports.COLUMN_KEYS)."""
    if "tp" in r:
        entry, sl, tp = r["entry"], r["sl"], r["tp"]
    elif "entry" in r:
        entry, sl = r["entry"], r["sl"]
        tp = round(entry + o["rr"] * (entry - sl), 6)
    else:
        entry, sl, tp = o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]
    stage = r.get("stage")
    label = f"EMA {stage}" if isinstance(stage, int) else STAGE_LABELS.get(stage, "Fixed values")
    if stage == "adx":
        label = f"ADX {r.get('adx_len')}"
    return [label, r.get("ema1"), r.get("ema2"), r.get("ema3"), r.get("ema4"), entry, sl, tp,
            r["resolved"], r["wins"], r["losses"], r["live"], r["cancelled"],
            r["win_rate"], r["expectancy_r"], r["expectancy_gross"]]


def _save_report(symbol, o, collected, started, stopped, dedup=None):
    """Save every tested row of this run as a report. Returns the report id (None when nothing ran)."""
    if not collected:
        return None
    pick = sweep_run.best(collected, o["min_resolved"], o["rank_by"], o["rank_dir"])
    best = None
    if pick is not None:
        best = {"score": pick[o["rank_by"]], "index": collected.index(pick)}
    return reports.save({
        "created_at": int(time.time() * 1000),
        "duration_ms": int((time.time() - started) * 1000),
        "symbol": symbol,
        "interval": o["interval"],
        "rank_by": o["rank_by"],
        "rank_dir": o["rank_dir"],
        "min_resolved": o["min_resolved"],
        "stopped": bool(stopped),
        "mode": o["search_mode"],
        "fib_search": bool(o["run_fib_search"]),
        "rr": o["rr"],
        "dedup": dedup,
        "best": best,
        "options": {k: o[k] for k in ("fees", "fee_percent", "session", "session_start", "session_end",
                                       "date_start", "date_end")},
        "rows": [_report_row(r, o) for r in collected],
    })


def run_coin(symbol, o, should_stop=None):
    """Run the EMA sweep, then the fib search if it is on. Returns the result dict (also saved).

    Raises StopRequested if should_stop() turns true during the run (the tests done so far are
    still saved as a report). Raises ValueError if the run is above the test cap.
    """
    if should_stop and should_stop():
        raise StopRequested()
    plan = check_plan(o)
    cfg = ema_cfg(o)
    grid_mode = o["search_mode"] == "grid"
    state = {"ema_total": plan["ema_total"]}
    fib_total = plan["fib_total"]
    adx_total = plan["adx_total"]
    PROGRESS.update(label=symbol, run_done=0, run_total=plan["total"], best=None, current="")
    started = time.time()
    collected, dedup_info = [], None

    def on_row(row):
        collected.append(dict(row))
        _track(row, o)

    def on_plan(total, info):
        state["ema_total"] = total
        PROGRESS["run_total"] = total + fib_total + adx_total

    try:
        PROGRESS["label"] = f"{symbol} · downloading candles"
        bars = _bars(symbol, o)
        base = base_params(o)
        PROGRESS["label"] = f"{symbol} · testing EMAs"
        if grid_mode:
            best_emas, chosen, all_rows, dedup_info = sweep_run.sweep_grid(
                bars, base, cfg, tick=_offset_tick(0, should_stop), on_row=on_row,
                dedup=o["dedup"], on_plan=on_plan)
        else:
            best_emas, chosen, all_rows = sweep_run.sweep_chain(
                bars, base, cfg, tick=_offset_tick(0, should_stop), on_row=on_row)
        ema_total = state["ema_total"]
        PROGRESS["run_done"] = ema_total
        if best_emas is None:
            result = {"symbol": symbol, "interval": o["interval"],
                      "status": "no EMA set has enough resolved trades"}
            _save(result, o)
            _save_report(symbol, o, collected, started, False, dedup_info)
            return result

        ema = {f"ema{j}": best_emas[j] for j in range(1, 5)}
        if o["run_fib_search"]:
            stage2_base = replace(base, ema1=ema["ema1"], ema2=ema["ema2"], ema3=ema["ema3"],
                                  ema4=ema["ema4"])
            PROGRESS["label"] = f"{symbol} · testing fib levels"

            def on_fib_row(row):
                on_row({**ema, **row, "stage": "fib"})

            best_fib, fib_rows = sweep_run.sweep_fib(bars, stage2_base, fib_cfg(o),
                                                     tick=_offset_tick(ema_total, should_stop),
                                                     on_row=on_fib_row)
            if best_fib is None:
                result = {"symbol": symbol, "interval": o["interval"],
                          "status": "no fib set has enough resolved trades"}
                _save(result, o)
                _save_report(symbol, o, collected, started, False, dedup_info)
                return result
            entry, sl = best_fib["entry"], best_fib["sl"]
            tp = round(entry + o["rr"] * (entry - sl), 6)
            block = _result_block(best_fib)
            top10 = _top10(fib_rows, o, best_emas)
        else:
            entry, sl, tp = o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]
            block = _result_block(chosen)
            if grid_mode:
                last_rows = all_rows
            else:
                # Only the last swept EMA, so an earlier sweep (for example EMA 1) cannot fill the list.
                last = cfg["order"][-1] if cfg["order"] else None
                last_rows = [r for r in all_rows if r.get("stage") == last] or all_rows
            top10 = _top10(last_rows, o, best_emas)

        best_adx_len = o["adx_len"]
        if adx_search_on(o):
            PROGRESS["label"] = f"{symbol} - testing ADX lengths"
            adx_base = replace(base, ema1=ema["ema1"], ema2=ema["ema2"], ema3=ema["ema3"], ema4=ema["ema4"],
                               fib_entry=entry, fib_sl=sl, fib_tp=tp, rr=None)

            def on_adx_row(row):
                on_row({**ema, "entry": entry, "sl": sl, "tp": tp, **row, "stage": "adx"})

            best_adx, adx_rows = sweep_run.sweep_adx(bars, adx_base, adx_cfg(o),
                                                     tick=_offset_tick(ema_total + fib_total, should_stop),
                                                     on_row=on_adx_row)
            if best_adx is None:
                result = {"symbol": symbol, "interval": o["interval"],
                          "status": "no ADX length has enough resolved trades"}
                _save(result, o)
                _save_report(symbol, o, collected, started, False, dedup_info)
                return result
            best_adx_len = best_adx["adx_len"]
            block = _result_block(best_adx)
            top10 = _top10([{**r, "entry": entry, "sl": sl, "tp": tp} for r in adx_rows], o, best_emas)
    except StopRequested:
        _save_report(symbol, o, collected, started, True, dedup_info)
        raise

    result = {
        "symbol": symbol,
        "interval": o["interval"],
        "status": "ok",
        "ema": ema,
        "fib": {"entry": entry, "sl": sl, "tp": tp},
        "fib_search": bool(o["run_fib_search"]),
        "search_mode": o["search_mode"],
        "adx_len": best_adx_len,
        "adx_search": adx_search_on(o),
        "result": block,
        "top10": top10,
        "options": {k: o[k] for k in ("fees", "fee_percent", "rank_by", "rank_dir", "rr", "session",
                                       "session_start", "session_end", "date_start", "date_end", "use_adx", "adx_min",
                                       "run_adx_search")},
    }
    result["report_id"] = _save_report(symbol, o, collected, started, False, dedup_info)
    _save(result, o)
    return result


def apply_best_values(o, result):
    """The options with the best EMAs and fib of a finished coin run put into the fixed fields."""
    out = dict(o)
    if result.get("status") != "ok":
        return out
    e, f = result["ema"], result["fib"]
    if result.get("adx_len"):
        out["adx_len"] = result["adx_len"]
    out.update(fixed_ema1=e["ema1"], ema2=e["ema2"], ema3=e["ema3"], ema4_during_a=e["ema4"],
               fib_entry_start=f["entry"], fib_sl_start=f["sl"], fib_tp_start=f["tp"])
    return out


def quick_test(symbol, o, log):
    """One backtest at the fixed EMA values and the starting fib levels, with plain numbers in the log."""
    log(f"quick test of {symbol} at {o['interval']}m")
    bars = _bars(symbol, o)
    if not bars:
        log("no candles came back")
        return None
    fmt = "%d/%m/%Y %H:%M"
    first = datetime.fromtimestamp(bars[0].t / 1000, tz=HCM).strftime(fmt)
    last = datetime.fromtimestamp(bars[-1].t / 1000, tz=HCM).strftime(fmt)
    log(f"candles: {len(bars)} from {first} to {last} (UTC+7)")
    cfg = ema_cfg(o)
    vals = cfg["fixed"]
    log(f"EMA {vals[1]} / {vals[2]} / {vals[3]} / {vals[4]}, fib entry {o['fib_entry_start']}, "
        f"stop {o['fib_sl_start']}, take profit {o['fib_tp_start']}")
    row = sweep_run.evaluate(bars, replace(base_params(o), ema1=vals[1], ema2=vals[2], ema3=vals[3],
                                           ema4=vals[4]))
    log(f"signals resolved {row['resolved']}, wins {row['wins']}, losses {row['losses']}, "
        f"live {row['live']}, cancelled {row['cancelled']}")
    log(f"win rate {metric_text('win_rate', row['win_rate'])}, expectancy R {metric_text('x', row['expectancy_r'])}")
    return row


def diagnostics():
    """Facts about this install, for the Diagnostics button. No network call except one short ping."""
    import platform
    import sys
    import urllib.request

    def folder(path, pattern):
        files = list(Path(path).glob(pattern)) if Path(path).exists() else []
        return {"files": len(files), "mb": round(sum(f.stat().st_size for f in files) / 1e6, 2)}

    results = {}
    if RESULTS.exists():
        for d in sorted(RESULTS.iterdir()):
            if d.is_dir():
                ok = 0
                files = list(d.glob("*.json"))
                for f in files:
                    try:
                        ok += json.loads(f.read_text(encoding="utf-8")).get("status") == "ok"
                    except ValueError:
                        pass
                results[d.name] = {"coins": len(files), "ok": ok}
    try:
        with urllib.request.urlopen(bybit_data.BASE_URL + "/v5/market/time", timeout=5) as resp:
            bybit = f"reachable (HTTP {resp.status})"
    except Exception as exc:
        bybit = f"not reachable: {exc}"
    try:
        watch = len(load_watchlist())
    except Exception:
        watch = "missing"
    return {
        "time_utc7": datetime.now(HCM).strftime("%Y-%m-%d %H:%M:%S"),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "bybit": bybit, "watchlist_coins": watch,
        "saved_results": results,
        "candle_cache": folder(bybit_data.CACHE_DIR, "*_*_*_*.json"),
        "reports": folder(reports.REPORTS_DIR, "rep_*.json"),
        "options_file": str(Path("data/options.json").resolve()),
    }


def _score(r, key, min_res):
    """The ranking value of a saved result. -1 when it has too few trades or no value."""
    res = r.get("result") or {}
    if (res.get("resolved") or 0) < min_res or res.get(key) is None:
        return -1.0
    return float(res[key])


def _summary(r):
    return {"at": time.strftime("%Y-%m-%d %H:%M"), "ema": r.get("ema"), "fib": r.get("fib"),
            "fib_search": r.get("fib_search"), "result": r.get("result")}


def _merge_with_previous(path, new, o):
    """The top level of the file is the latest run, so the page shows what you just ran.
    runs keeps a short summary of every run, oldest first.
    """
    new = dict(new)
    new["runs"] = [_summary(new)]
    if not path.exists():
        return new
    old = json.loads(path.read_text(encoding="utf-8"))
    if old.get("status") != "ok":
        return new
    new["runs"] = (old.get("runs") or [_summary(old)]) + new["runs"]
    return new
def _save(result, o):
    folder = result_dir(o)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{result['symbol']}.json"
    if result.get("status") == "ok":
        result = _merge_with_previous(path, result, o)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
    tmp.replace(path)
    # The page shows this coin's top 10 when no coin is picked.
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "current.json").write_text(
        json.dumps({"symbol": result["symbol"], "interval": result["interval"]}), encoding="utf-8")


def load_watchlist():
    return json.loads(WATCHLIST.read_text(encoding="utf-8"))


def _letter_report(letter, rows, o):
    """Top 3 coins in a letter group, by the ranking chosen in the options."""
    key = o["rank_by"]
    ok = [r for r in rows if r.get("status") == "ok" and r["result"]["resolved"] >= o["min_resolved"]]
    sign = -1 if o.get("rank_dir") == "min" else 1
    ok.sort(key=lambda r: (sign * (r["result"][key] or 0), r["result"]["resolved"]), reverse=True)
    REPORTS.mkdir(exist_ok=True)
    lines = [f"# {o['interval']}m, letter {letter}", "",
             f"Ranked by {key}, minimum {o['min_resolved']} resolved trades, "
             f"fib search {'on' if o['run_fib_search'] else 'off'}, fees {'on' if o['fees'] else 'off'}.", "",
             "| Coin | EMA 1 | EMA 4 | Entry | Stop | TP | Resolved | Wins | Losses | Live | Win % | Expect R |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in ok[:3]:
        e, f, s = r["ema"], r["fib"], r["result"]
        wr = f"{s['win_rate'] * 100:.2f}%" if s["win_rate"] is not None else "n/a"
        lines.append(f"| {r['symbol']} | {e['ema1']} | {e['ema4']} | {f['entry']} | {f['sl']} | {f['tp']} | "
                     f"{s['resolved']} | {s['wins']} | {s['losses']} | {s['live']} | {wr} | "
                     f"{s['expectancy_r']:.3f} |")
    if not ok:
        lines.append("| no coin qualified | | | | | | | | | | | |")
    path = REPORTS / f"{o['interval']}m-{letter}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_watchlist(o, should_stop, log):
    """Run every coin in watchlist order. Skips coins already done. Writes a report per letter."""
    if o.get("exchange") == "binance":
        coins = [{"symbol": s, "group": s[0] if s[0].isalpha() else "#"} for s in binance_data.list_usdt_perp_symbols()]
    else:
        coins = load_watchlist()
    folder = result_dir(o)
    reset_progress(coins_total=len(coins))
    current_letter, letter_rows = None, []
    for i, c in enumerate(coins, 1):
        PROGRESS["coins_done"] = i - 1
        if should_stop():
            log("stopped by user")
            break
        letter = c["group"]
        if current_letter is not None and letter != current_letter:
            _letter_report(current_letter, letter_rows, o)
            letter_rows = []
        current_letter = letter
        path = folder / f"{c['symbol']}.json"
        if path.exists():
            letter_rows.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        log(f"[{i}/{len(coins)}] {c['symbol']} (group {letter})")
        try:
            letter_rows.append(run_coin(c["symbol"], o, should_stop))
        except StopRequested:
            log("stopped by user")
            break
        except Exception as exc:  # keep going; the error is logged for this coin
            log(f"{c['symbol']} failed: {exc}")
    if current_letter is not None and letter_rows:
        _letter_report(current_letter, letter_rows, o)
    log("finished")
