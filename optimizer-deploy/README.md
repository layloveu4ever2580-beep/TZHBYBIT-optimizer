# Optimizer

A tool that tests a trading strategy on Bybit USDT perpetual coins and finds the EMA and Fibonacci settings that work best for each coin.

It has two parts:

- **backtester**: the strategy engine, a web page to set options and run sweeps, and tests.
- **sweep-runner**: builds the watchlist of Bybit coins to test.

## What it does

1. Downloads public 30-minute (or other interval) candles from Bybit for each coin. No API key is needed.
2. Runs the strategy with chosen EMA lengths, Fibonacci levels and session hours (times in UTC+7).
3. Sweeps EMA ranges in four letters (A to D), keeps the top 3 coins after each letter, and writes reports.
4. Shows progress and results on a web page.

Reports go to `reports/` and saved options go to `data/`. Both folders are created at run time and are not stored in git.

## Requirements

- Python 3.10 or newer.
- Pillow, only if you want to run `backtester/tools/cutout.py`. Install with `pip install pillow`.
- No other packages are needed. The rest uses the Python standard library.

## Run the web page

```
cd backtester
python -m src.webapp --port 8090
```

Open http://localhost:8090 in a browser. The server listens on 127.0.0.1 only, so other computers cannot reach it.

On a remote server, open a private tunnel from your PC:

```
ssh -L 8090:localhost:8090 root@YOUR_SERVER_IP
```

Then open http://localhost:8090 on your PC.

## Check one coin from the command line

```
cd backtester
python run_check.py AVNTUSDT 30 --ema 257 550 550 772 --fib 0.836 6.068 -1.665
```

Arguments:

- First: the Bybit symbol, for example `AVNTUSDT`.
- Second: the candle interval in minutes.
- `--ema`: four EMA lengths.
- `--fib`: entry, take-profit and stop-loss Fibonacci values.
- `--start` and `--end`: date range as `year month day hour minute` in UTC+7.
- `--session`: trading session as `HHMM HHMM` in UTC+7, or `--no-session` to turn it off.

## Build the coin watchlist

```
cd sweep-runner
python -m src.coins
```

This writes `data/watchlist.json`. Add `--no-history` to skip the history check, which is faster but keeps newer coins.

The watchlist keeps coins that:

- trade as a USDT linear perpetual with status Trading,
- allow at least 20x leverage,
- were listed at least 365 days ago,
- have candles on the day 365 days ago.

## Run the tests

```
cd backtester
python -m unittest discover tests
```

## Project layout

```
optimizer-deploy/
├── backtester/
│   ├── run_check.py        One-coin check from the command line
│   ├── src/
│   │   ├── strategy.py     Strategy rules and trade simulation
│   │   ├── bybit_data.py   Candle download and cache
│   │   ├── options.py      Saved options (data/options.json)
│   │   ├── sweep_run.py    Runs one sweep
│   │   ├── pipeline.py     Runs the full A-to-D sweep and writes reports
│   │   └── webapp.py       Web page and server
│   ├── static/             Images and favicon for the page
│   ├── tests/              Unit tests
│   └── tools/cutout.py     Makes transparent PNGs from JPEG images
└── sweep-runner/
    └── src/coins.py        Builds the Bybit coin watchlist
```

## Notes

- Bybit data comes from public endpoints. The tool never places trades.
- Chart dates use UTC+7, the timezone shown on the TradingView clock.
- Results depend on the candle data Bybit returns and on the options you choose. Past results do not guarantee future results.
