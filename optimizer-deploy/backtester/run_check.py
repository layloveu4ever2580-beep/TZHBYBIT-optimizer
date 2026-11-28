"""Run the Python strategy on one Bybit USDT perpetual and print the summary.

Example (the chart settings from the 2026-11-27 screenshots, 30m):
  python run_check.py AVNTUSDT 30 --ema 257 550 550 772 --fib 0.836 6.068 -1.665

Data uses Bybit's linear category, which is the perpetual contract (not spot).
Chart dates are read in UTC+7, the timezone shown on your TradingView clock.
"""
import argparse
from datetime import datetime, timedelta, timezone

from src import bybit_data
from src.strategy import Params, run

HCM = timezone(timedelta(hours=7))
DEFAULT_START = (2025, 11, 1, 1, 0)   # chart start date, UTC+7
DEFAULT_END = (2030, 1, 1, 7, 0)      # chart end date, UTC+7


def hcm_to_ms(y, mo, d, h, mi):
    return int(datetime(y, mo, d, h, mi, tzinfo=HCM).timestamp() * 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="AVNTUSDT")
    ap.add_argument("interval", nargs="?", default="30", help="minutes: 30, 60, ...")
    ap.add_argument("--ema", nargs=4, type=int, default=[20, 50, 100, 200])
    ap.add_argument("--fib", nargs=3, type=float, default=[0.786, 1.638, -0.315])
    ap.add_argument("--start", nargs=5, type=int, default=DEFAULT_START)
    ap.add_argument("--end", nargs=5, type=int, default=DEFAULT_END)
    ap.add_argument("--no-session", action="store_true", help="turn the session filter off")
    ap.add_argument("--session", nargs=2, default=["0800", "2100"], metavar=("START", "END"),
                    help="session as HHMM in UTC+7, for example 2100 1900")
    args = ap.parse_args()

    warmup_start = int(datetime(2025, 6, 1, tzinfo=timezone.utc).timestamp() * 1000)
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    bars = bybit_data.cached(args.symbol, warmup_start, now, interval=args.interval)
    p = Params(
        ema1=args.ema[0], ema2=args.ema[1], ema3=args.ema[2], ema4=args.ema[3],
        fib_entry=args.fib[0], fib_tp=args.fib[1], fib_sl=args.fib[2],
        start_ms=hcm_to_ms(*args.start), end_ms=hcm_to_ms(*args.end),
        use_session=not args.no_session,
        session_start=int(args.session[0][:2]) * 60 + int(args.session[0][2:]),
        session_end=int(args.session[1][:2]) * 60 + int(args.session[1][2:]),
    )
    trades, s = run(bars, p)
    print(f"{args.symbol} perp, {args.interval}m, {len(bars)} bars, EMA {args.ema}, fib {args.fib}")
    print(s)
    print("first trades (dir, signal bar, entry, tp, sl, outcome):")
    for t in trades[:5]:
        print(" ", t.direction, t.signal_bar, round(t.entry, 6), round(t.tp, 6), round(t.sl, 6), t.outcome)


if __name__ == "__main__":
    main()
