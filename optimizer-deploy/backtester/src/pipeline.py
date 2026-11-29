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

from src import bybit_data, sweep_run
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
            "rank_by": o["rank_by"], "min_resolved": o["min_resolved"]}


def fib_cfg(o):
    return {
        "entry_range": (o["entry_min"], o["entry_max"], o["entry_step"]),
        "sl_range": (o["sl_min"], o["sl_max"], o["sl_step"]),
        "rr": o["rr"],
        "min_resolved": o["min_resolved"],
        "rank_by": o["rank_by"],
    }


def _bars(symbol, o):
    warm = hcm_ms(o["date_start"]) - WARMUP_DAYS * DAY_MS
    now = int(time.time() * 1000)
    return bybit_data.cached(symbol, warm, now, interval=o["interval"])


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
PROGRESS = {"label": "", "run_done": 0, "run_total": 1, "coins_done": 0, "coins_total": 1}


def reset_progress(coins_total=1):
    PROGRESS.update(label="", run_done=0, run_total=1, coins_done=0, coins_total=coins_total)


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


def _top10(rows, o, ema):
    """The best TOP_N runs of a coin, ranked by the chosen metric, with at least min_resolved trades.

    ema: {1: .., 2: .., 3: .., 4: ..} used for rows that do not carry their own EMA values.
    """
    key = o["rank_by"]
    eligible = [r for r in rows if r["resolved"] >= o["min_resolved"] and r.get(key) is not None]
    eligible.sort(key=lambda r: (r[key], r["resolved"]), reverse=True)
    out = []
    for r in eligible[:TOP_N]:
        if "entry" in r:
            entry, sl = r["entry"], r["sl"]
            tp = round(entry + o["rr"] * (entry - sl), 6)
        else:
            entry, sl, tp = o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]
        out.append({
            "ema1": r.get("ema1", ema[1]), "ema2": r.get("ema2", ema[2]),
            "ema3": r.get("ema3", ema[3]), "ema4": r.get("ema4", ema[4]),
            "entry": entry, "sl": sl, "tp": tp,
            "resolved": r["resolved"], "wins": r["wins"], "losses": r["losses"], "live": r["live"],
            "win_rate": r["win_rate"], "expectancy_r": r["expectancy_r"],
        })
    return out


def run_coin(symbol, o, should_stop=None):
    """Run the EMA sweep, then the fib search if it is on. Returns the result dict (also saved).

    Raises StopRequested if should_stop() turns true during the run.
    """
    if should_stop and should_stop():
        raise StopRequested()
    cfg = ema_cfg(o)
    ema_total = sum(len(sweep_run.grid(*cfg["ranges"][k])) for k in cfg["order"]) or 1
    fib_total = 0
    if o["run_fib_search"]:
        fc = fib_cfg(o)
        fib_total = len(sweep_run.grid(*fc["entry_range"])) * len(sweep_run.grid(*fc["sl_range"]))
    PROGRESS.update(label=symbol, run_done=0, run_total=ema_total + fib_total)
    PROGRESS["label"] = f"{symbol} · downloading candles"
    bars = _bars(symbol, o)
    base = base_params(o)
    PROGRESS["label"] = f"{symbol} · testing EMAs"
    best_emas, chosen, all_rows = sweep_run.sweep_chain(bars, base, cfg,
                                                        tick=_offset_tick(0, should_stop))
    PROGRESS["run_done"] = ema_total
    if best_emas is None:
        result = {"symbol": symbol, "interval": o["interval"], "status": "no EMA set has enough resolved trades"}
        _save(result, o)
        return result

    ema = {f"ema{j}": best_emas[j] for j in range(1, 5)}
    if o["run_fib_search"]:
        stage2_base = replace(base, ema1=ema["ema1"], ema2=ema["ema2"], ema3=ema["ema3"], ema4=ema["ema4"])
        best_fib, fib_rows = sweep_run.sweep_fib(bars, stage2_base, fib_cfg(o),
                                                 tick=_offset_tick(ema_total, should_stop))
        if best_fib is None:
            result = {"symbol": symbol, "interval": o["interval"], "status": "no fib set has enough resolved trades"}
            _save(result, o)
            return result
        entry, sl = best_fib["entry"], best_fib["sl"]
        tp = round(entry + o["rr"] * (entry - sl), 6)
        block = _result_block(best_fib)
        top10 = _top10(fib_rows, o, best_emas)
    else:
        entry, sl, tp = o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]
        block = _result_block(chosen)
        top10 = _top10(all_rows, o, best_emas)

    result = {
        "symbol": symbol,
        "interval": o["interval"],
        "status": "ok",
        "ema": ema,
        "fib": {"entry": entry, "sl": sl, "tp": tp},
        "fib_search": bool(o["run_fib_search"]),
        "result": block,
        "top10": top10,
        "options": {k: o[k] for k in ("fees", "fee_percent", "rank_by", "rr", "session",
                                       "session_start", "session_end", "date_start", "date_end")},
    }
    _save(result, o)
    return result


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
    """Keep the best result for the coin across all its tests, plus a history of every run.

    The top level of the file is the best run across all tests (the ranking board reads it).
    top10 is the top 10 of the latest run only, so the page can show that run's own list.
    """
    key, min_res = o["rank_by"], o["min_resolved"]
    new = dict(new)
    new["runs"] = [_summary(new)]
    if not path.exists():
        return new
    old = json.loads(path.read_text(encoding="utf-8"))
    if old.get("status") != "ok":
        return new

    best = new if _score(new, key, min_res) >= _score(old, key, min_res) else old
    merged = dict(best)
    merged["runs"] = (old.get("runs") or [_summary(old)]) + new["runs"]
    merged["top10"] = new.get("top10") or []
    return merged


def _save(result, o):
    folder = RESULTS / f"{o['interval']}m"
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
    ok.sort(key=lambda r: (r["result"][key] or 0, r["result"]["resolved"]), reverse=True)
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
    coins = load_watchlist()
    folder = RESULTS / f"{o['interval']}m"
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
