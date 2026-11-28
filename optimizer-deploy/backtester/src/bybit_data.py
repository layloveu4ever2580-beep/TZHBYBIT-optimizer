"""Download 30m candles from Bybit's public API and cache them on disk.

Uses only public market data, so no API key is needed.
"""
import json
import urllib.parse
import urllib.request
from pathlib import Path

from src.strategy import Bar

BASE_URL = "https://api.bybit.com"
CACHE_DIR = Path("data")
PAGE = 1000


def _get(path, params):
    url = f"{BASE_URL}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit error {data.get('retCode')}: {data.get('retMsg')}")
    return data["result"]


DAY_MS = 86_400_000


def get_max_leverage(symbol):
    """Leverage limits and listing time for one Bybit linear perpetual, from its public instrument info."""
    items = _get("/v5/market/instruments-info", {"category": "linear", "symbol": symbol}).get("list", [])
    if not items:
        raise ValueError(f"{symbol} is not a Bybit linear perpetual")
    inst = items[0]
    lf = inst.get("leverageFilter", {})
    return {
        "symbol": symbol,
        "status": inst.get("status", ""),
        "max": float(lf.get("maxLeverage", 0) or 0),
        "min": float(lf.get("minLeverage", 0) or 0),
        "step": lf.get("leverageStep", ""),
        "launch": int(inst.get("launchTime", 0) or 0),
    }


def get_first_candle_ms(symbol, launch_ms):
    """Open time of the oldest daily candle near the listing date. None if Bybit has none there."""
    if not launch_ms:
        return None
    result = _get("/v5/market/kline", {
        "category": "linear", "symbol": symbol, "interval": "D",
        "start": launch_ms - 7 * DAY_MS, "end": launch_ms + 14 * DAY_MS, "limit": 1000,
    })
    times = [int(r[0]) for r in result.get("list", [])]
    return min(times) if times else None


def list_usdt_perp_symbols():
    """Every tradable USDT linear perpetual on Bybit, sorted alphabetically."""
    symbols = set()
    cursor = ""
    while True:
        params = {"category": "linear", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        result = _get("/v5/market/instruments-info", params)
        page = result.get("list", [])
        for inst in page:
            if (inst.get("quoteCoin") == "USDT" and inst.get("contractType") == "LinearPerpetual"
                    and inst.get("status") == "Trading"):
                symbols.add(inst["symbol"])
        cursor = result.get("nextPageCursor", "")
        if not cursor or not page:
            break
    return sorted(symbols)


def fetch(symbol, start_ms, end_ms, interval="30"):
    """Return Bars from start_ms to end_ms, oldest first. Bybit returns newest first, so pages go backwards."""
    rows = {}
    end = end_ms
    while True:
        batch = _get("/v5/market/kline", {
            "category": "linear", "symbol": symbol, "interval": interval,
            "start": start_ms, "end": end, "limit": PAGE,
        })["list"]
        if not batch:
            break
        for r in batch:
            rows[int(r[0])] = r
        oldest = int(batch[-1][0])
        if oldest <= start_ms or len(batch) < PAGE:
            break
        end = oldest - 1
    return [
        Bar(t=t, o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]))
        for t, r in sorted(rows.items()) if start_ms <= t <= end_ms
    ]


def cached(symbol, start_ms, end_ms, interval="30"):
    """Like fetch, but reuses a JSON cache file in data/."""
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"{symbol}_{interval}_{start_ms}_{end_ms}.json"
    if path.exists():
        rows = json.loads(path.read_text(encoding="utf-8"))
        return [Bar(*r) for r in rows]
    bars = fetch(symbol, start_ms, end_ms, interval)
    path.write_text(json.dumps([[b.t, b.o, b.h, b.l, b.c] for b in bars]), encoding="utf-8")
    return bars
