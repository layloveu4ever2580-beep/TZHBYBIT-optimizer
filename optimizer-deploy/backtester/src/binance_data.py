"""Download candles from Binance USDT-M futures (public API, no key) and cache them on disk.

Same functions as bybit_data, so the optimizer can use either exchange.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from src.bybit_data import CACHE_DIR, DAY_MS
from src.strategy import Bar

BASE_URL = "https://fapi.binance.com"
PAGE = 1500
HOUR_MS = 3_600_000

# Optimizer timeframe (minutes) -> Binance interval. 180 has no Binance candle, so it is built from 1h.
INTERVALS = {"15": "15m", "30": "30m", "60": "1h", "120": "2h", "180": "1h", "240": "4h"}


def _get(path, params=None):
    url = f"{BASE_URL}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (418, 451):
            raise RuntimeError("Binance blocks this server's location (HTTP %d)" % exc.code) from None
        raise RuntimeError(f"Binance error HTTP {exc.code}") from None


def _perps():
    info = _get("/fapi/v1/exchangeInfo")
    return [s for s in info.get("symbols", [])
            if s.get("contractType") == "PERPETUAL" and s.get("quoteAsset") == "USDT"
            and s.get("status") == "TRADING"]


def list_usdt_perp_symbols():
    """Every tradable USDT perpetual on Binance futures, sorted alphabetically."""
    return sorted(s["symbol"] for s in _perps())


def get_max_leverage(symbol):
    """Binance only gives leverage to signed requests, so max is None. Listing time is public."""
    for s in _perps():
        if s["symbol"] == symbol:
            return {"symbol": symbol, "status": s.get("status", ""), "max": None, "min": 1.0, "step": "",
                    "launch": int(s.get("onboardDate", 0) or 0)}
    raise ValueError(f"{symbol} is not a Binance USDT perpetual")


def get_first_candle_ms(symbol, launch_ms):
    """Open time of the oldest daily candle. None if Binance has none."""
    rows = _get("/fapi/v1/klines", {"symbol": symbol, "interval": "1d", "startTime": 0, "limit": 1})
    return int(rows[0][0]) if rows else None


def _to_3h(bars):
    """Join hourly bars into 3 hour bars that open at 00, 03, 06 ... UTC. Incomplete groups are dropped."""
    groups = {}
    for b in bars:
        groups.setdefault(b.t // (3 * HOUR_MS), []).append(b)
    out = []
    for key in sorted(groups):
        g = groups[key]
        if len(g) < 3:
            continue
        out.append(Bar(t=key * 3 * HOUR_MS, o=g[0].o, h=max(x.h for x in g), l=min(x.l for x in g), c=g[-1].c))
    return out


def fetch(symbol, start_ms, end_ms, interval="30"):
    """Return Bars from start_ms to end_ms, oldest first. Binance pages go forwards."""
    code = INTERVALS[str(interval)]
    rows = {}
    cur = start_ms
    while cur <= end_ms:
        batch = _get("/fapi/v1/klines", {"symbol": symbol, "interval": code,
                                         "startTime": cur, "endTime": end_ms, "limit": PAGE})
        if not batch:
            break
        for r in batch:
            rows[int(r[0])] = r
        last = int(batch[-1][0])
        if len(batch) < PAGE or last <= cur:
            break
        cur = last + 1
    bars = [Bar(t=t, o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]))
            for t, r in sorted(rows.items()) if start_ms <= t <= end_ms]
    return _to_3h(bars) if str(interval) == "180" else bars


def cached(symbol, start_ms, end_ms, interval="30"):
    """Like fetch, but reuses a JSON cache file in data/."""
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"binance_{symbol}_{interval}_{start_ms}_{end_ms}.json"
    if path.exists():
        return [Bar(*r) for r in json.loads(path.read_text(encoding="utf-8"))]
    bars = fetch(symbol, start_ms, end_ms, interval)
    path.write_text(json.dumps([[b.t, b.o, b.h, b.l, b.c] for b in bars]), encoding="utf-8")
    return bars
