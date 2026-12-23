"""Python port of the signal logic and trade tracker in pinescript/4ema_fib_strategy.pine.

Follows Pine sections 3 to 8.5. Each choice that could differ from TradingView is marked
"CHECK" so the parity test can confirm it against the chart.

Bars: Bar(t, o, h, l, c). t is the bar open time in milliseconds, UTC.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

HCM = timezone(timedelta(hours=7))  # Asia/Ho_Chi_Minh, no daylight saving


@dataclass
class Bar:
    t: int
    o: float
    h: float
    l: float
    c: float


@dataclass
class Params:
    ema1: int = 20
    ema2: int = 50
    ema3: int = 100
    ema4: int = 200
    fib_entry: float = 0.786
    fib_tp: float = 1.638
    fib_sl: float = -0.315
    rr: float = None              # if set, take profit = entry + rr * risk, ignoring fib_tp
    use_session: bool = True
    session_start: int = 8 * 60   # minutes after midnight, Asia/Ho_Chi_Minh
    session_end: int = 21 * 60
    use_dates: bool = True
    start_ms: int = 0             # CHECK: UTC ms, see run_check.py for the UTC+7 conversion
    end_ms: int = 2 ** 62
    cancel_on_tp: bool = True     # pending entry cancelled when TP is reached first
    same_bar_loss: bool = True    # TP and SL in one bar counts as a loss
    expiry_bars: int = 0          # 0 means a pending entry never expires
    fees: bool = False            # subtract trading fees from expectancy (win rate is unchanged)
    fee_rate: float = 0.00055     # per fill, same as the Pine script's 0.055 percent
    use_adx: bool = True          # ADX trend-strength filter, same as the Pine script
    adx_len: int = 14
    adx_min: float = 25.0


@dataclass
class Trade:
    direction: int                # 1 long, -1 short
    signal_bar: int
    entry: float
    tp: float
    sl: float
    fill_bar: int = None
    close_bar: int = None
    outcome: str = "pending"      # pending, open, win, loss, cancelled
    setup_bar: int = None         # the setup candle the swing was measured from
    swing_from: float = None      # fib 0 (low of the setup candle for a long)
    swing_to: float = None        # fib 1 (the confirmation candle's extreme)


@dataclass
class _Side:
    active: bool = False
    awaiting: bool = True
    lock: bool = False
    high: float = 0.0
    low: float = 0.0
    idx: int = -1


def ema(values, n):
    """EMA seeded with the SMA of the first n values (CHECK: matches Pine's ta.ema)."""
    out = [None] * len(values)
    if n < 1 or len(values) < n:
        return out
    k = 2.0 / (n + 1)
    seed = sum(values[:n]) / n
    out[n - 1] = seed
    prev = seed
    for i in range(n, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rma(values, n):
    """Wilder's smoothing, same shape as Pine's ta.rma."""
    out = [None] * len(values)
    if n < 1 or len(values) < n:
        return out
    seed = sum(values[:n]) / n
    out[n - 1] = seed
    prev = seed
    for i in range(n, len(values)):
        prev = (prev * (n - 1) + values[i]) / n
        out[i] = prev
    return out


def adx(highs, lows, closes, n):
    """Wilder ADX, matching Pine's ta.dmi(n, n). None until enough bars exist."""
    size = len(closes)
    if size == 0:
        return []
    tr = [0.0] * size
    plus_dm = [0.0] * size
    minus_dm = [0.0] * size
    for i in range(1, size):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        if up > down and up > 0:
            plus_dm[i] = up
        if down > up and down > 0:
            minus_dm[i] = down
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    tr[0] = highs[0] - lows[0]

    atr = rma(tr, n)
    plus_rma = rma(plus_dm, n)
    minus_rma = rma(minus_dm, n)

    dx = [None] * size
    for i in range(size):
        if atr[i] is None:
            continue
        if atr[i] == 0:
            dx[i] = 0.0
            continue
        plus_di = 100.0 * plus_rma[i] / atr[i]
        minus_di = 100.0 * minus_rma[i] / atr[i]
        total = plus_di + minus_di
        dx[i] = 100.0 * abs(plus_di - minus_di) / total if total else 0.0

    # ADX is an RMA of DX. DX begins at n-1, so its seed needs another n bars.
    out = [None] * size
    start = n - 1
    seed_end = start + n
    if seed_end > size:
        return out
    seed_values = dx[start:seed_end]
    if any(v is None for v in seed_values):
        return out
    seed = sum(seed_values) / n
    out[seed_end - 1] = seed
    prev = seed
    for i in range(seed_end, size):
        prev = (prev * (n - 1) + dx[i]) / n
        out[i] = prev
    return out


def in_session(t, p):
    if not p.use_session:
        return True
    local = datetime.fromtimestamp(t / 1000, tz=HCM)
    minute = local.hour * 60 + local.minute
    if p.session_start <= p.session_end:
        return p.session_start <= minute < p.session_end
    # Overnight session, for example 2100-1900: from 21:00 through to 19:00 the next day.
    return minute >= p.session_start or minute < p.session_end


def in_dates(t, p):
    return (not p.use_dates) or (p.start_ms <= t <= p.end_ms)


def _step_buy(s, b, i, mx, sess_ok, adx_ok=True):
    """Pine section 6. Returns True when a long is confirmed on this bar."""
    above = mx is not None and b.l > mx and b.c > b.o and adx_ok
    if s.lock:
        if mx is not None and b.l <= mx:
            s.lock, s.awaiting, s.active = False, True, False
    else:
        if not s.awaiting and ((mx is not None and b.l <= mx) or b.c < s.low):
            s.awaiting = True
        if s.active:
            if mx is not None and b.l <= mx:
                s.active, s.awaiting = False, True
            elif b.c < s.low:
                s.active, s.awaiting = False, True
    new_setup = above and not s.active and s.awaiting and not s.lock
    if new_setup:
        s.active, s.high, s.low, s.idx, s.awaiting = True, b.h, b.l, i, False
    if s.active and i > s.idx and b.c > s.high and above:
        s.active, s.lock = False, True
        return sess_ok
    return False


def _step_sell(s, b, i, mn, sess_ok, adx_ok=True):
    """Pine section 7. Returns True when a short is confirmed on this bar."""
    below = mn is not None and b.h < mn and b.c < b.o and adx_ok
    if s.lock:
        if mn is not None and b.h >= mn:
            s.lock, s.awaiting, s.active = False, True, False
    else:
        if not s.awaiting and ((mn is not None and b.h >= mn) or b.c > s.high):
            s.awaiting = True
        if s.active:
            if mn is not None and b.h >= mn:
                s.active, s.awaiting = False, True
            elif b.c > s.high:
                s.active, s.awaiting = False, True
    new_setup = below and not s.active and s.awaiting and not s.lock
    if new_setup:
        s.active, s.high, s.low, s.idx, s.awaiting = True, b.h, b.l, i, False
    if s.active and i > s.idx and b.c < s.low and below:
        s.active, s.lock = False, True
        return sess_ok
    return False


def _advance(tr, b, i, p):
    """Pine section 8.5 per-bar lifecycle for one trade."""
    if tr.outcome == "pending":
        d = tr.direction
        tp_ran_away = b.h >= tr.tp if d == 1 else b.l <= tr.tp
        expired = p.expiry_bars > 0 and (i - tr.signal_bar) >= p.expiry_bars
        if (p.cancel_on_tp and tp_ran_away) or expired:
            tr.outcome, tr.close_bar = "cancelled", i
            return
        if (d == 1 and b.l <= tr.entry) or (d == -1 and b.h >= tr.entry):
            tr.outcome, tr.fill_bar = "open", i
        else:
            return
    if tr.outcome == "open":
        d = tr.direction
        hit_sl = b.l <= tr.sl if d == 1 else b.h >= tr.sl
        hit_tp = b.h >= tr.tp if d == 1 else b.l <= tr.tp
        if hit_sl and hit_tp:
            tr.outcome = "loss" if p.same_bar_loss else "win"
        elif hit_sl:
            tr.outcome = "loss"
        elif hit_tp:
            tr.outcome = "win"
        if tr.outcome in ("win", "loss"):
            tr.close_bar = i


def run(bars, p):
    """Run the strategy over bars. Returns (trades, stats)."""
    closes = [b.c for b in bars]
    highs = [b.h for b in bars]
    lows = [b.l for b in bars]
    emas = [ema(closes, n) for n in (p.ema1, p.ema2, p.ema3, p.ema4)]
    adx_vals = adx(highs, lows, closes, p.adx_len) if p.use_adx else None
    # Reward to risk in fib units: (tp - entry) / (entry - sl). With rr set, tp follows it.
    fib_tp = p.fib_tp if p.rr is None else p.fib_entry + p.rr * (p.fib_entry - p.fib_sl)
    buy, sell = _Side(), _Side()
    trades, live = [], []

    for i, b in enumerate(bars):
        vals = [e[i] for e in emas]
        has_all = None not in vals
        mx = max(vals) if has_all else None
        mn = min(vals) if has_all else None
        sess_ok = in_session(b.t, p) and in_dates(b.t, p)
        adx_ok = adx_vals is None or (adx_vals[i] is not None and adx_vals[i] >= p.adx_min)

        for tr in live:
            _advance(tr, b, i, p)
        live = [tr for tr in live if tr.outcome in ("pending", "open")]

        if _step_buy(buy, b, i, mx, sess_ok, adx_ok):
            rng = b.h - buy.low
            trade = Trade(
                direction=1,
                signal_bar=i,
                entry=buy.low + rng * p.fib_entry,
                tp=buy.low + rng * fib_tp,
                sl=buy.low + rng * p.fib_sl,
                setup_bar=buy.idx, swing_from=buy.low, swing_to=b.h,
            )
            trades.append(trade)
            live.append(trade)

        if _step_sell(sell, b, i, mn, sess_ok, adx_ok):
            rng = sell.high - b.l
            trade = Trade(
                direction=-1,
                signal_bar=i,
                entry=sell.high - rng * p.fib_entry,
                tp=sell.high - rng * fib_tp,
                sl=sell.high - rng * p.fib_sl,
                setup_bar=sell.idx, swing_from=sell.high, swing_to=b.l,
            )
            trades.append(trade)
            live.append(trade)

    return trades, stats(trades, p.fee_rate if p.fees else None)


def _net_r(t, fee_rate=None):
    """Result of one resolved trade in R (1 R = the risk distance).

    Win: +rr, Loss: -1. With fee_rate, each fill costs fee_rate times its price,
    so the cost in R is fee_rate * (entry + exit price) / risk price.
    """
    risk = abs(t.entry - t.sl)
    if t.outcome == "win":
        gross, exit_px = abs(t.tp - t.entry) / risk, t.tp
    else:
        gross, exit_px = -1.0, t.sl
    if fee_rate is None:
        return gross
    return gross - fee_rate * (t.entry + exit_px) / risk


def stats(trades, fee_rate=None):
    wins = sum(1 for t in trades if t.outcome == "win")
    losses = sum(1 for t in trades if t.outcome == "loss")
    cancelled = sum(1 for t in trades if t.outcome == "cancelled")
    open_now = sum(1 for t in trades if t.outcome in ("pending", "open"))
    resolved = wins + losses
    closed = [t for t in trades if t.outcome in ("win", "loss")]
    gross = [_net_r(t) for t in closed]
    net = [_net_r(t, fee_rate) for t in closed]
    return {
        "signals": len(trades),
        "wins": wins,
        "losses": losses,
        "resolved": resolved,
        "cancelled": cancelled,
        "open": open_now,
        "win_rate": (wins / resolved) if resolved else None,
        "expectancy_gross": (sum(gross) / resolved) if resolved else None,
        "expectancy_r": (sum(net) / resolved) if resolved else None,
    }
