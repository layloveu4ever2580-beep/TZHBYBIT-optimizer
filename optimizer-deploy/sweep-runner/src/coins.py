"""Build the Bybit USDT perpetual watchlist used by the sweep runner.

Filters, in order:
1. Quote coin USDT, linear perpetual, status Trading.
2. Max leverage at least 20x.
3. Listed at least 365 days ago.
4. Has 30m candles on the day 365 days ago (confirms real history).

Only public market endpoints are used, so no API key is needed.
"""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://api.bybit.com"
MIN_LEVERAGE = 20.0
MIN_HISTORY_DAYS = 365
DAY_MS = 86_400_000
CANDLES_PER_DAY_30M = 48
MIN_CANDLES_FOR_HISTORY = 40  # allow a few missing candles in the check day


def _get(path, params):
    url = f"{BASE_URL}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit error {data.get('retCode')}: {data.get('retMsg')}")
    return data["result"]


def fetch_linear_instruments():
    """Return every linear instrument, following Bybit's cursor pages."""
    items = []
    cursor = ""
    while True:
        params = {"category": "linear", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        result = _get("/v5/market/instruments-info", params)
        page = result.get("list", [])
        items.extend(page)
        cursor = result.get("nextPageCursor", "")
        if not cursor or not page:
            break
    return items


def is_usdt_perp(inst):
    return (
        inst.get("quoteCoin") == "USDT"
        and inst.get("contractType") == "LinearPerpetual"
        and inst.get("status") == "Trading"
    )


def max_leverage(inst):
    return float(inst.get("leverageFilter", {}).get("maxLeverage", 0) or 0)


def listed_before(inst, cutoff_ms):
    return int(inst.get("launchTime", 0) or 0) <= cutoff_ms


def has_history_on_day(symbol, day_start_ms):
    """True when the 30m chart had candles on the day starting at day_start_ms."""
    result = _get(
        "/v5/market/kline",
        {
            "category": "linear",
            "symbol": symbol,
            "interval": "30",
            "start": day_start_ms,
            "end": day_start_ms + DAY_MS,
            "limit": 1000,
        },
    )
    return len(result.get("list", [])) >= MIN_CANDLES_FOR_HISTORY


def group_for(base_coin):
    """Letter group. Names starting with a digit or symbol go to '#', which runs first."""
    first = base_coin[:1].upper()
    return first if first.isalpha() else "#"


def build_watchlist(now_ms=None, check_history=True, pause_s=0.1):
    now_ms = now_ms or int(time.time() * 1000)
    cutoff = now_ms - MIN_HISTORY_DAYS * DAY_MS
    rows = []
    for inst in fetch_linear_instruments():
        if not is_usdt_perp(inst):
            continue
        leverage = max_leverage(inst)
        if leverage < MIN_LEVERAGE:
            continue
        if not listed_before(inst, cutoff):
            continue
        if check_history:
            time.sleep(pause_s)
            if not has_history_on_day(inst["symbol"], cutoff):
                continue
        rows.append(
            {
                "symbol": inst["symbol"],
                "base": inst["baseCoin"],
                "group": group_for(inst["baseCoin"]),
                "max_leverage": leverage,
                "launch_time": int(inst["launchTime"]),
            }
        )
    rows.sort(key=lambda r: (r["group"] != "#", r["group"], r["base"], r["symbol"]))
    return rows


def save_watchlist(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    import sys

    check = "--no-history" not in sys.argv
    out = Path("data/watchlist.json")
    rows = build_watchlist(check_history=check)
    save_watchlist(rows, out)
    print(f"{len(rows)} coins written to {out}")
