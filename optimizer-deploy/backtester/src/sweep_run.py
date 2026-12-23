"""EMA sweep and fib search for one coin, on the full year, with fixed reward to risk.

Stage 1, EMA sweep (fib starts at cfg fib_entry and fib_sl, take profit set by rr):
  Sweep A: EMA 1 over the sweep A range. EMA 4 fixed at ema4_during_a. EMA 2 and EMA 3 fixed.
  Sweep B: EMA 4 over the sweep B range. EMA 1 = best EMA 1 from sweep A.
Stage 2, fib search on the best EMA set:
  Entry and stop loss over their grids. Take profit = entry + rr * risk, so rr stays fixed.

Ranking uses cfg rank_by ("win_rate" or "expectancy_r"), with at least cfg min_resolved resolved trades.
Each result carries Resolved, Wins, Losses, Live (open or pending) and Cancelled.
"""
from dataclasses import replace

from src.strategy import run


def grid(start, stop, step):
    """Inclusive grid from start to stop with a signed step. Rounded to avoid float drift."""
    n = round((stop - start) / step) + 1
    return [round(start + i * step, 6) for i in range(n)]


def evaluate(bars, p):
    _, s = run(bars, p)
    return {
        "resolved": s["resolved"],
        "wins": s["wins"],
        "losses": s["losses"],
        "live": s["open"],
        "cancelled": s["cancelled"],
        "win_rate": s["win_rate"],
        "expectancy_gross": s["expectancy_gross"],
        "expectancy_r": s["expectancy_r"],
    }


def best(rows, min_resolved, rank_by="win_rate", rank_dir="max"):
    """The best eligible row. rank_dir "max" takes the highest value, "min" the lowest.

    A tie goes to the row with more resolved trades.
    """
    eligible = [r for r in rows if r["resolved"] >= min_resolved and r.get(rank_by) is not None]
    if not eligible:
        return None
    sign = -1 if rank_dir == "min" else 1
    return max(eligible, key=lambda r: (sign * r[rank_by], r["resolved"]))


def sort_best_first(rows, rank_by, rank_dir="max"):
    """Rows ordered best first (highest or lowest value, then more resolved trades)."""
    sign = -1 if rank_dir == "min" else 1
    return sorted(rows, key=lambda r: (sign * r[rank_by], r["resolved"]), reverse=True)


def is_better(value, other, rank_dir="max"):
    """True when value beats other. A missing value never wins."""
    if value is None:
        return False
    if other is None:
        return True
    return value < other if rank_dir == "min" else value > other


def sweep_emas(bars, base, cfg, tick=None):
    """Stage 1. Returns (best_a, best_b, rows_a, rows_b).

    tick(done, total), if given, is called after each run so the page can show progress.
    """
    a_lo, a_hi, a_step = cfg["a_range"]
    b_lo, b_hi, b_step = cfg["b_range"]
    rank_by, min_res = cfg["rank_by"], cfg["min_resolved"]
    a_vals, b_vals = grid(a_lo, a_hi, a_step), grid(b_lo, b_hi, b_step)
    total, done = len(a_vals) + len(b_vals), 0

    rows_a = []
    for e1 in a_vals:
        p = replace(base, ema1=int(e1), ema2=cfg["ema2"], ema3=cfg["ema3"], ema4=cfg["ema4_during_a"])
        rows_a.append({"ema1": int(e1), "ema4": cfg["ema4_during_a"], **evaluate(bars, p)})
        done += 1
        if tick:
            tick(done, total)
    best_a = best(rows_a, min_res, rank_by)
    if best_a is None:
        if tick:
            tick(total, total)
        return None, None, rows_a, []

    rows_b = []
    for e4 in b_vals:
        p = replace(base, ema1=best_a["ema1"], ema2=cfg["ema2"], ema3=cfg["ema3"], ema4=int(e4))
        rows_b.append({"ema1": best_a["ema1"], "ema4": int(e4), **evaluate(bars, p)})
        done += 1
        if tick:
            tick(done, total)
    best_b = best(rows_b, min_res, rank_by)
    return best_a, best_b, rows_a, rows_b


def _with_emas(base, vals):
    return replace(base, ema1=vals[1], ema2=vals[2], ema3=vals[3], ema4=vals[4])


def sweep_chain(bars, base, cfg, tick=None, on_row=None):
    """Sweep every EMA that is not fixed, one at a time, in order 1, 2, 3, 4.

    cfg keys:
      order:   EMA numbers to sweep, in order, e.g. [1, 4]. Empty means no sweep.
      ranges:  {ema number: (start, end, step)} for each swept EMA.
      fixed:   {ema number: value} used for every EMA not being swept at that moment.
      rank_by, min_resolved: ranking rule.
    Each sweep keeps its best value for the next sweep.

    Returns (best_emas, final_row, all_rows). best_emas is {1: .., 2: .., 3: .., 4: ..}.
    final_row is the stats row of the last sweep. Both are None when a sweep has no qualifying run.
    """
    order, fixed = cfg["order"], cfg["fixed"]
    if not order:
        vals = dict(fixed)
        row = {f"ema{j}": vals[j] for j in range(1, 5)}
        row.update(evaluate(bars, _with_emas(base, vals)))
        if on_row:
            on_row(row)
        return vals, row, [row]

    total = sum(len(grid(*cfg["ranges"][k])) for k in order)
    done = 0
    current = dict(fixed)
    all_rows, final = [], None
    for k in order:
        rows = []
        for v in grid(*cfg["ranges"][k]):
            vals = dict(current)
            vals[k] = int(v)
            row = {f"ema{j}": vals[j] for j in range(1, 5)}
            row["stage"] = k
            row.update(evaluate(bars, _with_emas(base, vals)))
            rows.append(row)
            done += 1
            if on_row:
                on_row(row)
            if tick:
                tick(done, total)
        all_rows.extend(rows)
        winner = best(rows, cfg["min_resolved"], cfg["rank_by"], cfg.get("rank_dir", "max"))
        if winner is None:
            return None, None, all_rows
        current = {j: winner[f"ema{j}"] for j in range(1, 5)}
        final = winner
    return current, final, all_rows


def sweep_fib(bars, base, cfg, tick=None, on_row=None):
    """Stage 2. base already holds the chosen EMA set. Returns (best_row, rows)."""
    entries, sls = grid(*cfg["entry_range"]), grid(*cfg["sl_range"])
    total, done = len(entries) * len(sls), 0
    rows = []
    for e in entries:
        for s in sls:
            p = replace(base, fib_entry=e, fib_sl=s, rr=cfg["rr"])
            row = {"entry": e, "sl": s, **evaluate(bars, p)}
            rows.append(row)
            done += 1
            if on_row:
                on_row(row)
            if tick:
                tick(done, total)
    return best(rows, cfg["min_resolved"], cfg["rank_by"], cfg.get("rank_dir", "max")), rows


def sweep_adx(bars, base, cfg, tick=None, on_row=None):
    """Last stage. base already holds the chosen EMAs and fib levels. Tries each ADX length."""
    lengths = [int(v) for v in grid(*cfg["len_range"])]
    total, done = len(lengths), 0
    rows = []
    for length in lengths:
        row = {"adx_len": length, **evaluate(bars, replace(base, adx_len=length))}
        rows.append(row)
        done += 1
        if on_row:
            on_row(row)
        if tick:
            tick(done, total)
    return best(rows, cfg["min_resolved"], cfg["rank_by"], cfg.get("rank_dir", "max")), rows


# ---- all-together search -------------------------------------------------------------------
#
# The strategy only uses the four EMAs through their highest and lowest value, so EMA values
# {20, 50, 100, 200} and {200, 100, 50, 20} give the same trades. Dropping the repeats cuts the
# number of tests. The name of this rule is never trusted on its own: verify_symmetric() proves it
# on real candles first, and the full grid runs if the proof fails.

MAX_ENUM = 2_000_000       # the most combinations the page will list before removing repeats
PLAN_EXACT_LIMIT = 200_000  # above this the page shows an estimate instead of an exact count


def _axes(cfg):
    return [(k, grid(*cfg["ranges"][k])) for k in cfg["order"]]


def raw_count(cfg):
    n = 1
    for _, vals in _axes(cfg):
        n *= len(vals)
    return n


def grid_plan(cfg, dedup=True):
    """Every EMA mix of the swept EMAs, as dicts {1: .., 2: .., 3: .., 4: ..}. Returns (combos, raw).

    With dedup, a mix whose four values are a reordering of an earlier mix is dropped.
    The first one seen is kept, so every value stays inside the range of the EMA that holds it.
    """
    import itertools
    axes = _axes(cfg)
    raw = raw_count(cfg)
    if raw > MAX_ENUM:
        raise ValueError(f"That search has {raw:,} mixes, more than the {MAX_ENUM:,} the page can list. "
                         f"Narrow the ranges.")
    keys = [k for k, _ in axes]
    seen, out = set(), []
    for picked in itertools.product(*[vals for _, vals in axes]):
        vals = dict(cfg["fixed"])
        for k, v in zip(keys, picked):
            vals[k] = int(v)
        if dedup:
            key = tuple(sorted(vals[j] for j in (1, 2, 3, 4)))
            if key in seen:
                continue
            seen.add(key)
        out.append(vals)
    return out, raw


def estimate_unique(cfg):
    """(count, exact). Exact for small searches. Otherwise the closed form for unordered picks."""
    raw = raw_count(cfg)
    if raw <= PLAN_EXACT_LIMIT:
        return len(grid_plan(cfg, True)[0]), True
    from math import comb
    groups = {}
    for k, vals in _axes(cfg):
        groups.setdefault(tuple(cfg["ranges"][k]), []).append(len(vals))
    total = 1
    for sizes in groups.values():
        total *= comb(sizes[0] + len(sizes) - 1, len(sizes))
    return total, False


def _same_trades(a, b):
    return all(a[k] == b[k] for k in ("resolved", "wins", "losses", "live", "cancelled"))


def verify_symmetric(bars, base, combos, max_probes=6):
    """Swap EMA values around on a few mixes. Returns (ok, reason)."""
    stride = max(1, len(combos) // max_probes)
    for i in range(len(combos) - 1, -1, -stride):
        vals = combos[i]
        seq = [vals[j] for j in (1, 2, 3, 4)]
        if len(set(seq)) < 2:
            continue
        swapped = dict(zip((1, 2, 3, 4), reversed(seq)))
        if list(swapped.values()) == seq:
            continue
        a = evaluate(bars, _with_emas(base, vals))
        if a["resolved"] == 0:
            continue                      # no trades, so any order would match and prove nothing
        b = evaluate(bars, _with_emas(base, swapped))
        return (True, "") if _same_trades(a, b) else (False, "the results changed when the values were swapped")
    return False, "no mix produced trades to test with"


def sweep_grid(bars, base, cfg, tick=None, on_row=None, dedup=True, on_plan=None):
    """Test every mix of the swept EMAs together. Returns (best_emas, final_row, rows, info).

    info: raw (mixes before removing repeats), total (mixes tested), removed, rejected (reason or "").
    best_emas and final_row are None when no mix has enough resolved trades.
    """
    info = {"raw": raw_count(cfg), "total": 0, "removed": 0, "rejected": "", "dedup": False}
    if not cfg["order"]:
        vals = dict(cfg["fixed"])
        row = {f"ema{j}": vals[j] for j in range(1, 5)}
        row["stage"] = "grid"
        row.update(evaluate(bars, _with_emas(base, vals)))
        info["total"] = 1
        if on_row:
            on_row(row)
        return vals, row, [row], info

    combos, raw = grid_plan(cfg, dedup and len(cfg["order"]) > 1)
    if dedup and len(cfg["order"]) > 1:
        ok, why = verify_symmetric(bars, base, combos)
        if ok:
            info["dedup"] = True
        else:
            info["rejected"] = why
            combos, raw = grid_plan(cfg, False)
    info["total"] = len(combos)
    info["removed"] = raw - len(combos)
    if on_plan:
        on_plan(len(combos), info)

    rows = []
    for done, vals in enumerate(combos, 1):
        row = {f"ema{j}": vals[j] for j in range(1, 5)}
        row["stage"] = "grid"
        row.update(evaluate(bars, _with_emas(base, vals)))
        rows.append(row)
        if on_row:
            on_row(row)
        if tick:
            tick(done, len(combos))
    winner = best(rows, cfg["min_resolved"], cfg["rank_by"], cfg.get("rank_dir", "max"))
    if winner is None:
        return None, None, rows, info
    return {j: winner[f"ema{j}"] for j in range(1, 5)}, winner, rows, info
