"""Monthly trade report: wins and losses per month, per coin, as a grid and an Excel workbook.

Same rules as the Chrome extension's report:
  - One column per month in the date range from the options, in UTC+7 (Vietnam time).
  - A trade belongs to the month its confirmation candle closed (or opened) in. Not the month it
    filled or closed in.
  - Only executed trades count: the fib entry was reached. Cancelled and never-filled signals are left out.
  - The workbook has a WIN LOSS grid, every trade, and the settings used for each coin.
"""
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from src import pipeline, xlsx
from src.strategy import run

HOUR_MS = 3_600_000
VN_OFFSET_MS = 7 * HOUR_MS      # Vietnam is UTC+7 all year
MAX_MONTHS = 240
MAX_SYMBOLS = 40
LAST_PATH = Path("data") / "monthly" / "last.json"
S = xlsx.STYLE


def wall(utc_ms):
    """The calendar digits a UTC+7 clock shows, encoded as if they were UTC. Used for months and Excel dates."""
    return utc_ms + VN_OFFSET_MS


def fmt_wall(wall_ms, with_time=True):
    if wall_ms is None:
        return ""
    d = datetime.fromtimestamp(wall_ms / 1000, tz=timezone.utc)
    return d.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")


def month_key(wall_ms):
    d = datetime.fromtimestamp(wall_ms / 1000, tz=timezone.utc)
    return d.year * 12 + d.month - 1


def _first_of(year, month0):
    return int(datetime(year, month0 + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def month_columns(start_wall, end_wall):
    """One column per calendar month. The first keeps the exact start instant as its lower bound."""
    first, last = month_key(start_wall), max(month_key(start_wall), month_key(end_wall))
    if last - first >= MAX_MONTHS:
        raise ValueError(f"The date range covers {last - first + 1} months, more than this report builds. "
                         f"Narrow the start and end dates.")
    out = []
    for k in range(first, last + 1):
        y, m0 = divmod(k, 12)
        nxt = _first_of(y + 1, 0) if m0 == 11 else _first_of(y, m0 + 1)
        out.append({
            "key": k, "year": y, "month": m0 + 1, "label": f"{m0 + 1:02d}/{y % 100:02d}",
            "first_wall": _first_of(y, m0),
            "start_wall": start_wall if k == first else _first_of(y, m0),
            "end_wall": min(end_wall, nxt) if k == last else nxt,
        })
    return out


def parse_symbols(text):
    seen, out = set(), []
    for part in (text or "").replace(";", ",").replace("\n", ",").split(","):
        s = part.strip().upper()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def summarise(rows):
    wins = [r for r in rows if r["outcome"] == "WIN"]
    losses = [r for r in rows if r["outcome"] == "LOSS"]
    open_ = [r for r in rows if r["outcome"] == "OPEN"]
    closed = len(wins) + len(losses)
    total = lambda key: sum((r.get(key) or 0) for r in rows)  # noqa: E731
    return {
        "executed": len(rows), "wins": len(wins), "losses": len(losses), "open": len(open_),
        "closed": closed, "win_rate": (len(wins) / closed * 100) if closed else None,
        "total_r": sum((r["r_multiple"] or 0) for r in wins + losses),
        "gross_pnl": total("gross_pnl"), "net_pnl": total("net_pnl"),
        "longs": sum(1 for r in rows if r["side"] == "LONG"),
        "shorts": sum(1 for r in rows if r["side"] == "SHORT"),
    }


def _saved_result(symbol, o):
    path = pipeline.RESULTS / f"{o['interval']}m" / f"{symbol}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if data.get("status") == "ok" else None


def _params_for(symbol, o, source):
    """(Params, ema dict, fib dict, saved result or None, error text)."""
    saved = _saved_result(symbol, o)
    base = pipeline.base_params(o)
    if source == "saved":
        if saved is None:
            return None, None, None, None, f"no saved result for {symbol} at {o['interval']}m. Run the coin first."
        e, f = saved["ema"], saved["fib"]
        ema = {j: e[f"ema{j}"] for j in (1, 2, 3, 4)}
        fib = dict(f)
    else:
        ema = dict(pipeline.ema_cfg(o)["fixed"])
        fib = {"entry": o["fib_entry_start"], "sl": o["fib_sl_start"], "tp": o["fib_tp_start"]}
    p = replace(base, ema1=ema[1], ema2=ema[2], ema3=ema[3], ema4=ema[4],
                fib_entry=fib["entry"], fib_sl=fib["sl"], fib_tp=fib["tp"], rr=None)
    return p, ema, fib, saved, None


def analyse_symbol(symbol, o, attribution, source, bars=None):
    """Run the strategy for one coin and turn every signal into a record. Returns a dict."""
    p, ema, fib, saved, err = _params_for(symbol, o, source)
    if err:
        return {"requested": symbol, "error": err}
    bars = bars if bars is not None else pipeline._bars(symbol, o)
    if not bars:
        return {"requested": symbol, "error": "no candles came back"}
    trades, stats = run(bars, p)
    dur = int(o["interval"]) * 60_000
    by_close = attribution != "open"
    amount, lev = o["trade_amount"], o["leverage"]
    fee_pct = o["fee_percent"] if o["fees"] else 0.0

    def stamp(bar_index):
        if bar_index is None:
            return None
        return wall(bars[bar_index].t)

    records = []
    for n, t in enumerate(trades, 1):
        open_utc = bars[t.signal_bar].t
        outcome = {"win": "WIN", "loss": "LOSS", "open": "OPEN", "cancelled": "CANCELLED"}.get(t.outcome, "UNFILLED")
        risk = abs(t.entry - t.sl)
        rr = abs(t.tp - t.entry) / risk if risk else None
        exit_price = t.tp if t.outcome == "win" else t.sl if t.outcome == "loss" else None
        qty = (amount * lev) / t.entry if t.entry > 0 else None
        notional = qty * t.entry if qty is not None else None
        gross = None if exit_price is None or qty is None else (exit_price - t.entry) * t.direction * qty
        fees = 0.0 if notional is None or not fee_pct else notional * (fee_pct / 100) * 2
        records.append({
            "number": n, "side": "LONG" if t.direction == 1 else "SHORT", "outcome": outcome,
            "executed": t.outcome in ("win", "loss", "open"),
            "mark_wall": wall(open_utc + dur) if by_close else wall(open_utc),
            "setup": stamp(t.setup_bar), "confirm_open": wall(open_utc), "confirm_close": wall(open_utc + dur),
            "fill": stamp(t.fill_bar),
            "exit": stamp(t.close_bar) if t.outcome in ("win", "loss") else None,
            "swing_from": t.swing_from, "swing_to": t.swing_to,
            "entry": t.entry, "tp": t.tp, "sl": t.sl, "exit_price": exit_price,
            "bars_to_fill": None if t.fill_bar is None else t.fill_bar - t.signal_bar,
            "bars_held": (t.close_bar - t.fill_bar) if t.outcome in ("win", "loss") and t.fill_bar is not None
            else None,
            "qty": qty, "notional": notional,
            "r_multiple": (round(rr, 3) if rr is not None else None) if t.outcome == "win"
            else (-1 if t.outcome == "loss" else None),
            "gross_pnl": gross, "net_pnl": None if gross is None else gross - fees,
        })

    check = {"comparable": False}
    if saved is not None and source == "saved":
        so, res = saved.get("options", {}), saved.get("result", {})
        keys = ("date_start", "date_end", "session", "session_start", "session_end")
        if all(so.get(k) == o[k] for k in keys):
            check = {"comparable": True, "saved_wins": res.get("wins"), "saved_losses": res.get("losses"),
                     "wins": stats["wins"], "losses": stats["losses"],
                     "match": res.get("wins") == stats["wins"] and res.get("losses") == stats["losses"]}

    return {
        "requested": symbol, "symbol": symbol, "short": symbol.replace("USDT", ""),
        "timeframe": o["interval"], "bar_count": len(bars),
        "history_from_wall": wall(bars[0].t), "history_to_wall": wall(bars[-1].t),
        "ema": [ema[1], ema[2], ema[3], ema[4]], "fib": fib, "rr": round(abs(fib["tp"] - fib["entry"]) / abs(fib["entry"] - fib["sl"]), 3)
        if fib["entry"] != fib["sl"] else None,
        "source": source, "records": records, "check": check,
        "tracker": {"wins": stats["wins"], "losses": stats["losses"], "resolved": stats["resolved"],
                    "cancelled": stats["cancelled"], "open": stats["open"]},
    }


def build_report(symbols, o, attribution="close", source="saved", log=print, should_stop=None, analyse=None,
                 progress=None):
    """Build the whole report for these coins. analyse is for tests; it replaces analyse_symbol.

    progress(done, total, symbol) is called before each coin starts.
    """
    if not symbols:
        raise ValueError("Type at least one coin")
    if len(symbols) > MAX_SYMBOLS:
        raise ValueError(f"That is {len(symbols)} coins. Keep it to {MAX_SYMBOLS} or fewer.")
    analyse = analyse or analyse_symbol
    results = []
    for i, sym in enumerate(symbols, 1):
        if should_stop and should_stop():
            log("stopped by user")
            break
        log(f"[{i}/{len(symbols)}] {sym}")
        if progress:
            progress(i - 1, len(symbols), sym)
        try:
            r = analyse(sym, o, attribution, source)
        except Exception as exc:
            r = {"requested": sym, "error": str(exc)}
        if r.get("error"):
            log(f"{sym}: {r['error']}")
        results.append(r)

    good = [r for r in results if not r.get("error")]
    if not good:
        raise ValueError("Nothing could be built. " + " | ".join(f"{r['requested']}: {r['error']}" for r in results))

    start = wall(pipeline.hcm_ms(o["date_start"]))
    end = wall(pipeline.hcm_ms(o["date_end"]))
    data_to = max(r["history_to_wall"] for r in good)
    eff_end = max(start, min(end, data_to))
    columns = month_columns(start, eff_end)
    index = {c["key"]: i for i, c in enumerate(columns)}
    blank = lambda: {"wins": 0, "losses": 0, "open": 0, "executed": 0, "cancelled": 0,  # noqa: E731
                     "never_filled": 0, "longs": 0, "shorts": 0, "total_r": 0.0, "gross_pnl": 0.0, "net_pnl": 0.0}

    for r in results:
        if r.get("error"):
            continue
        r["monthly"] = [blank() for _ in columns]
        r["rows"] = []
        for rec in r.pop("records"):
            idx = index.get(month_key(rec["mark_wall"]))
            if idx is None:
                continue
            col = columns[idx]
            if rec["mark_wall"] < col["start_wall"] or rec["mark_wall"] >= col["end_wall"]:
                continue
            cell = r["monthly"][idx]
            if not rec["executed"]:
                cell["cancelled" if rec["outcome"] == "CANCELLED" else "never_filled"] += 1
                continue
            cell["executed"] += 1
            cell[{"WIN": "wins", "LOSS": "losses"}.get(rec["outcome"], "open")] += 1
            cell["longs" if rec["side"] == "LONG" else "shorts"] += 1
            cell["total_r"] += rec["r_multiple"] or 0
            cell["gross_pnl"] += rec["gross_pnl"] or 0
            cell["net_pnl"] += rec["net_pnl"] or 0
            r["rows"].append({**rec, "month": col["label"], "symbol": r["symbol"], "short": r["short"]})
        key = "confirm_open" if attribution == "open" else "confirm_close"
        r["rows"].sort(key=lambda x: (x[key], x["number"]))
        r["totals"] = {**summarise(r["rows"]),
                       "cancelled": sum(c["cancelled"] for c in r["monthly"]),
                       "never_filled": sum(c["never_filled"] for c in r["monthly"])}
        r["outside_range"] = r["tracker"]["wins"] + r["tracker"]["losses"] + r["tracker"]["open"] \
            - r["totals"]["executed"]

    all_rows = [row for r in good for row in r["rows"]]
    totals = {**summarise(all_rows),
              "cancelled": sum(r["totals"]["cancelled"] for r in good),
              "never_filled": sum(r["totals"]["never_filled"] for r in good)}
    return {
        "built_at": int(datetime.now(timezone.utc).timestamp() * 1000),
        "generated_wall": wall(int(datetime.now(timezone.utc).timestamp() * 1000)),
        "attribution": "open" if attribution == "open" else "close",
        "source": source, "interval": o["interval"],
        "strategy": "4 EMA + fib strategy (Python engine)",
        "range": {"start_wall": start, "end_wall": end, "effective_end_wall": eff_end,
                  "clamped": eff_end != end, "data_from_wall": min(r["history_from_wall"] for r in good),
                  "data_to_wall": data_to},
        "columns": columns, "symbols": results, "totals": totals,
        "sizing": {"trade_amount": o["trade_amount"], "leverage": o["leverage"],
                   "fee_percent_per_side": o["fee_percent"] if o["fees"] else 0.0},
        "rules": {"same_bar_loss": True, "cancel_on_tp": True, "expiry_bars": 0},
    }


def save_last(report):
    LAST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LAST_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    tmp.replace(LAST_PATH)


def load_last():
    if not LAST_PATH.exists():
        return None
    try:
        return json.loads(LAST_PATH.read_text(encoding="utf-8"))
    except ValueError:
        return None


# ---- the workbook --------------------------------------------------------------------------

def _col_letter(i):
    return xlsx.col_name(i)


def grid_sheet(r):
    n = len(r["columns"])
    first, last = _col_letter(1), _col_letter(n)
    rows = [[{"v": "CRYPTO", "s": S["HEAD"]}] +
            [{"d": c["first_wall"], "s": S["MONTH"]} for c in r["columns"]] +
            [{"v": "TOTAL WIN & LOSS", "s": S["HEAD"]}]]

    def pair(name, sym):
        for kind in ("WIN", "LOSS"):
            excel_row = len(rows) + 1
            values = ([""] * n if sym.get("error")
                      else [(m["wins"] if kind == "WIN" else m["losses"]) or "" for m in sym["monthly"]])
            rows.append([{"v": f"{name} {kind}", "s": S["BOLD"]}, *values,
                         {"f": f"SUM({first}{excel_row}:{last}{excel_row})"}])

    for sym in r["symbols"]:
        pair(sym.get("short") or sym["requested"], sym)
    ok = [s for s in r["symbols"] if not s.get("error")]
    if len(r["symbols"]) > 1:
        rows.append([])
        for kind in ("WIN", "LOSS"):
            excel_row = len(rows) + 1
            values = [sum((m["wins"] if kind == "WIN" else m["losses"]) for m in (s["monthly"][i] for s in ok)) or ""
                      for i in range(n)]
            rows.append([{"v": f"ALL {kind}", "s": S["BOLD"]}, *values,
                         {"f": f"SUM({first}{excel_row}:{last}{excel_row})"}])
    return {"name": "WIN LOSS", "rows": rows, "widths": [16] + [9] * n + [18], "freeze_row": 1}


def _price(v):
    return {"v": v, "s": S["PRICE"]}


def _n2(v):
    return {"v": v, "s": S["NUM2"]}


def _date(v):
    return {"d": v}


TRADE_COLUMNS = [
    ("Month", lambda t: t["month"]), ("Symbol", lambda t: t["symbol"]), ("#", lambda t: t["number"]),
    ("Side", lambda t: t["side"]), ("Outcome", lambda t: t["outcome"]),
    ("Setup candle (UTC+7)", lambda t: _date(t["setup"])),
    ("Confirm open (UTC+7)", lambda t: _date(t["confirm_open"])),
    ("Confirm close (UTC+7)", lambda t: _date(t["confirm_close"])),
    ("Entry filled (UTC+7)", lambda t: _date(t["fill"])),
    ("Closed (UTC+7)", lambda t: _date(t["exit"])),
    ("Swing from (fib 0)", lambda t: _price(t["swing_from"])),
    ("Swing to (fib 1)", lambda t: _price(t["swing_to"])),
    ("Entry price", lambda t: _price(t["entry"])), ("Take profit", lambda t: _price(t["tp"])),
    ("Stop loss", lambda t: _price(t["sl"])), ("Exit price", lambda t: _price(t["exit_price"])),
    ("Bars to fill", lambda t: t["bars_to_fill"]), ("Bars held", lambda t: t["bars_held"]),
    ("Qty", lambda t: _price(t["qty"])), ("Notional (USD)", lambda t: _n2(t["notional"])),
    ("R multiple", lambda t: _n2(t["r_multiple"])), ("Gross PnL (USD)", lambda t: _n2(t["gross_pnl"])),
    ("Net PnL (USD)", lambda t: _n2(t["net_pnl"])),
]
TRADE_WIDTHS = [9, 15, 5, 7, 9, 17, 17, 17, 17, 17, 15, 15, 12, 12, 12, 12, 11, 10, 12, 14, 11, 15, 14]


def trades_sheet(r):
    rows = [[{"v": label, "s": S["HEAD"]} for label, _ in TRADE_COLUMNS]]
    for s in r["symbols"]:
        if s.get("error"):
            continue
        for t in s["rows"]:
            rows.append([get(t) for _, get in TRADE_COLUMNS])
    if len(rows) == 1:
        rows.append([{"v": "No executed trades in the date range.", "s": S["PLAIN"]}])
    return {"name": "Trades", "rows": rows, "widths": TRADE_WIDTHS, "freeze_row": 1, "filter_row": 1}


def parameters_sheet(r):
    rows = []
    title = lambda t: rows.append([{"v": t, "s": S["BOLD"]}])  # noqa: E731
    pair = lambda k, v: rows.append([k, v])  # noqa: E731
    rg = r["range"]
    title("Monthly trade report")
    pair("Generated (UTC+7)", _date(r["generated_wall"]))
    pair("Strategy", r["strategy"])
    pair("Range start (UTC+7)", _date(rg["start_wall"]))
    pair("Range end (UTC+7)", _date(rg["end_wall"]))
    if rg["clamped"]:
        pair("Last candle (UTC+7)", _date(rg["effective_end_wall"]))
        rows.append([{"v": "The end date is past the last candle, so later months have no column.", "s": S["PLAIN"]}])
    pair("Month a trade belongs to", f"The month its confirmation candle {r['attribution']} falls in (UTC+7)")
    pair("Settings used", "Each coin's saved best values" if r["source"] == "saved"
         else "The fixed values on the Optimize page")
    pair("Columns", "  ".join(c["label"] for c in r["columns"]))
    rows.append([])
    rows.append([{"v": "Executed trades only: a confirmed signal whose fib entry was never reached is not counted.",
                  "s": S["PLAIN"]}])
    rows.append([])
    title("Per coin")
    head = ["Coin", "Timeframe", "EMA 1", "EMA 2", "EMA 3", "EMA 4", "Fib entry", "Fib TP", "Fib SL", "R:R",
            "Executed", "Wins", "Losses", "Open", "Win %", "Total R", "Net PnL", "Cancelled", "Unfilled",
            "Candles", "Saved wins", "Wins now", "Saved losses", "Losses now", "Match", "Note"]
    rows.append([{"v": h, "s": S["HEAD"]} for h in head])
    for s in r["symbols"]:
        if s.get("error"):
            rows.append([s["requested"]] + [""] * (len(head) - 3) + ["FAILED", s["error"]])
            continue
        t, c = s["totals"], s["check"]
        notes = []
        if s["outside_range"]:
            notes.append(f"{s['outside_range']} executed trades outside the date range")
        if c["comparable"] and not c["match"]:
            notes.append("counts differ from the saved result (new candles since the run)")
        rows.append([
            s["short"], s["timeframe"] + "m", s["ema"][0], s["ema"][1], s["ema"][2], s["ema"][3],
            _price(s["fib"]["entry"]), _price(s["fib"]["tp"]), _price(s["fib"]["sl"]), _n2(s["rr"]),
            t["executed"], t["wins"], t["losses"], t["open"],
            "" if t["win_rate"] is None else _n2(t["win_rate"]), _n2(t["total_r"]), _n2(t["net_pnl"]),
            t["cancelled"], t["never_filled"], s["bar_count"],
            c.get("saved_wins", ""), c.get("wins", ""), c.get("saved_losses", ""), c.get("losses", ""),
            "" if not c["comparable"] else ("yes" if c["match"] else "NO"), "; ".join(notes)])
    rows.append([])
    title("Rules and sizing")
    pair("Same candle hits TP and SL", "counted as a loss")
    pair("Cancel pending entry if TP is reached first", "yes")
    pair("Cancel pending entry after N candles", "never")
    pair("Trade amount (USD)", _n2(r["sizing"]["trade_amount"]))
    pair("Leverage", r["sizing"]["leverage"])
    pair("Fee per side (%)", _price(r["sizing"]["fee_percent_per_side"]))
    rows.append([])
    rows.append([{"v": "All times are UTC+7 (Vietnam).", "s": S["PLAIN"]}])
    return {"name": "Parameters", "rows": rows,
            "widths": [16, 10, 8, 8, 8, 8, 10, 10, 10, 8, 10, 7, 8, 7, 9, 9, 10, 10, 9, 9, 10, 9, 11, 10, 7, 60]}


def slug(r):
    who = (f"{len(r['symbols'])}coins" if len(r["symbols"]) > 1
           else (r["symbols"][0].get("short") or r["symbols"][0]["requested"]))
    span = (r["columns"][0]["label"].replace("/", "-") + "_to_" + r["columns"][-1]["label"].replace("/", "-")
            if r["columns"] else "range")
    return f"monthly_{who}_{r['interval']}m_{span}"


def to_xlsx(r):
    return xlsx.build([grid_sheet(r), trades_sheet(r), parameters_sheet(r)])


def _csv_cell(v):
    if v is None:
        return ""
    if isinstance(v, dict):
        if v.get("d") is not None:
            v = fmt_wall(v["d"])
        elif v.get("f"):
            v = ""
        else:
            v = v.get("v", "")
    s = "" if v is None else str(v)
    return '"' + s.replace('"', '""') + '"' if any(ch in s for ch in ',"\r\n') else s


def to_csv(r):
    """The grid, not the trade list: it is the sheet people paste elsewhere."""
    lines = [",".join(_csv_cell(c) for c in ["CRYPTO", *[c["label"] for c in r["columns"]], "TOTAL WIN & LOSS"])]
    for s in r["symbols"]:
        name = s.get("short") or s["requested"]
        for kind in ("WIN", "LOSS"):
            if s.get("error"):
                vals, total = [""] * len(r["columns"]), ""
            else:
                vals = [(m["wins"] if kind == "WIN" else m["losses"]) or "" for m in s["monthly"]]
                total = s["totals"]["wins" if kind == "WIN" else "losses"]
            lines.append(",".join(_csv_cell(c) for c in [f"{name} {kind}", *vals, total]))
    return "\r\n".join(lines)
