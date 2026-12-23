"""Optimizer web page: every option, the run buttons, progress and results in one place.

Start:  python -m src.webapp --port 8090
Serves on 127.0.0.1 only. On the droplet, open a tunnel:
    ssh -L 8090:localhost:8090 root@YOUR_DROPLET_IP
then open http://localhost:8090 on your PC.
"""
import argparse
import html
import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HCM = timezone(timedelta(hours=7))
DAY_MS = 86_400_000
HISTORY_MIN_DAYS = 365

from src import bybit_data, monthly, pages, pipeline, reports
from src import options as opt

LOOPBACK = ("127.0.0.1", "localhost")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATIC_FILES = {
    "/static/my-melody.png": "my-melody.png",
    "/static/hello-kitty.png": "hello-kitty.png",
    "/static/favicon.svg": "favicon.svg",
}
CONTENT_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}
MAX_BODY = 20_000
ACTION_ROUTES = ("/save", "/run-coin", "/run-all", "/stop", "/refresh-coins", "/leverage", "/quick-test",
                 "/reset", "/save-settings", "/monthly-build", "/use-row", "/report-delete", "/reports-clear")
SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}USDT$")

# Option groups shown as cards on the page. Field names must match options.FIELDS.
GROUPS = [
    ("Coin and timeframe", "☁", ["exchange", "symbol", "interval", "min_resolved", "rank_by", "rank_dir"]),
    ("Reward and fees", "🎀", ["rr", "fees", "fee_percent"]),
    ("Session and dates", "🌙", ["session", "session_start", "session_end", "date_start", "date_end"]),
    ("ADX filter", "📈", ["use_adx", "adx_len", "adx_min", "run_adx_search", "adx_len_start", "adx_len_end",
                                 "adx_len_step"]),
    ("Fix or sweep each EMA", "📌", ["fix_ema1", "fixed_ema1", "fix_ema2", "ema2", "fix_ema3", "ema3",
                                    "fix_ema4", "ema4_during_a"]),
    ("Search style", "🧭", ["search_mode", "dedup", "combo_cap"]),
    ("EMA sweep ranges", "🍭", ["a_start", "a_end", "a_step", "b_start", "b_end", "b_step",
                               "c_start", "c_end", "c_step", "d_start", "d_end", "d_step"]),
    ("Fib for the EMA sweep", "🌸", ["fib_entry_start", "fib_sl_start", "fib_tp_start", "run_fib_search"]),
    ("Fib search ranges", "🫧", ["entry_min", "entry_max", "entry_step", "sl_min", "sl_max", "sl_step"]),
]

CSS = """
:root {
  --sky: #bfe6ff; --sky-deep: #6fb8ea; --pink: #ffc4da; --pink-deep: #ef8fb4;
  --cream: #fffaf6; --lilac: #e9dcff; --mint: #d4f5e8; --ink: #4d3a43; --cocoa: #8c6a5e;
}
* { box-sizing: border-box; }
body {
  margin: 0; min-height: 100vh; color: var(--ink);
  font-family: "Trebuchet MS", "Segoe UI", Arial, sans-serif;
  background: linear-gradient(180deg, #dff1ff 0%, #fff1f7 60%, #fff8fc 100%);
}
.wrap { max-width: 1180px; margin: 0 auto; padding: 24px 18px 60px; }
.hero {
  display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
  background: #fff; border-radius: 32px; padding: 22px 28px;
  box-shadow: 0 8px 0 #ffd6e6; border: 3px solid #fff;
}
.hero h1 { margin: 0; font-size: 30px; letter-spacing: .5px; color: var(--sky-deep); }
.hero p { margin: 4px 0 0; color: var(--cocoa); font-size: 15px; }
.hero .spacer { flex: 1; }
.banner-wrap { margin: 0; }
.ombre-banner {
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 18px 34px; border-radius: 40px; border: 3px solid #fff;
  background: linear-gradient(90deg, #bfe6ff 0%, #e9dcff 50%, #ffc4da 100%);
  box-shadow: 0 8px 0 #ffd6e6;
}
.kitty { height: 130px; width: auto; flex: 0 0 auto; filter: drop-shadow(0 4px 0 rgba(77,58,67,.12)); }
.kitty-right { transform: scaleX(-1); }
.titles { text-align: center; flex: 1; }
.titles h1 { margin: 0; font-size: 52px; color: #4f9bd3; text-shadow: 0 3px 0 #ffffff; letter-spacing: .5px; }
.titles p { margin: 6px 0 0; font-size: 18px; color: #6a4f5c; }
@media (max-width: 720px) {
  .kitty { height: 80px; }
  .titles h1 { font-size: 36px; }
  .titles p { font-size: 14px; }
}
.status-row { display: flex; justify-content: flex-end; margin-top: 12px; }
.pill {
  display: inline-block; padding: 6px 14px; border-radius: 999px;
  background: var(--mint); color: #2f7a5f; font-weight: bold; font-size: 14px;
}
.pill.busy { background: var(--pink); color: #9b2e5a; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; margin-top: 18px; }
.card {
  background: #fff; border-radius: 26px; padding: 18px 20px;
  box-shadow: 0 6px 0 #e7f2fb; border: 3px solid #fff;
}
.card h2 { margin: 0 0 12px; font-size: 18px; color: var(--cocoa); }
.card h2 span { margin-right: 6px; }
.field { display: block; margin: 10px 0; font-size: 14px; color: var(--cocoa); }
.field input, .field select {
  display: block; width: 100%; margin-top: 4px; padding: 8px 12px;
  border: 2px solid var(--sky); border-radius: 14px; background: #fbfdff;
  font: inherit; color: var(--ink);
}
.field input:focus, .field select:focus { outline: none; border-color: var(--pink-deep); background: #fff; }
.toggle {
  display: flex; align-items: center; gap: 10px; padding: 10px 12px; margin: 10px 0;
  border-radius: 16px; background: var(--lilac); cursor: pointer; font-size: 14px; color: var(--ink);
}
.toggle input { width: 18px; height: 18px; accent-color: var(--pink-deep); }
.actions {
  margin-top: 18px; display: flex; gap: 12px; flex-wrap: wrap; align-items: center;
  background: #fff; border-radius: 26px; padding: 16px 20px; box-shadow: 0 6px 0 #ffe3ee; border: 3px solid #fff;
}
button {
  font: inherit; font-weight: bold; padding: 11px 20px; border: 0; border-radius: 999px;
  cursor: pointer; color: #fff; box-shadow: 0 4px 0 rgba(0,0,0,.08);
  transition: transform .08s ease;
}
button:hover { transform: translateY(-1px); }
button:active { transform: translateY(2px); }
.b-save { background: var(--sky-deep); }
.b-coin { background: var(--pink-deep); }
.b-all { background: #a98be0; }
.b-stop { background: #c7ccd6; color: #3f4450; }
.notice { margin: 14px 0 0; padding: 12px 16px; border-radius: 18px; font-weight: bold; }
.notice.ok { background: var(--mint); color: #2f7a5f; }
.notice.err { background: #ffe0ea; color: #9b2e5a; }
pre {
  background: #fbfdff; border: 2px dashed var(--sky); border-radius: 18px; padding: 12px;
  max-height: 240px; overflow: auto; font-size: 13px; color: var(--ink); margin: 0;
  white-space: pre-wrap; word-break: break-word;
}
.table-wrap { overflow: auto; border-radius: 18px; }
.progress-card { margin: 16px 0 0; }
.card-actions { display: flex; flex-direction: column; gap: 10px; margin-top: 14px; }
button.block { display: block; width: 100%; }
button.small { padding: 8px 14px; font-size: 14px; }
.status-row { display: flex; justify-content: flex-end; align-items: center; gap: 12px; margin-top: 12px; }
.save-row { display: flex; justify-content: flex-end; margin: 18px 4px 0; }
.lev { margin: 4px 0 0; font-size: 44px; font-weight: bold; color: #ff1493; }
.lev-card { margin-top: 14px; background: #fff7fb; box-shadow: 0 4px 0 #ffe3ee; }
.bar { height: 22px; background: #fff; border: 2px solid var(--sky); border-radius: 999px; overflow: hidden; }
.fill { height: 100%; background: #ff1493; box-shadow: 0 0 10px #ff1493, 0 0 18px #ff69b4; transition: width .4s ease; }
.bar-text { margin: 8px 0 0; color: var(--cocoa); font-size: 14px; }
a { color: #4f9bd3; font-weight: bold; text-decoration: none; }
a:hover { text-decoration: underline; }
table { border-collapse: separate; border-spacing: 0; width: 100%; font-size: 17px; }
th { font-size: 16px; }
td { padding: 11px 10px; }
th {
  position: sticky; top: 0; background: var(--sky); color: #35607f;
  padding: 10px 8px; text-align: right; white-space: nowrap;
}
th:first-child, td:first-child { text-align: left; }
th:first-child { border-top-left-radius: 14px; }
th:last-child { border-top-right-radius: 14px; }
td { padding: 8px; text-align: right; border-bottom: 1px solid #f5e6ee; white-space: nowrap; }
tr:nth-child(even) td { background: #fff8fb; }
td.good { color: #2f7a5f; font-weight: bold; }
.empty { color: var(--cocoa); padding: 16px 4px; }
.footer { text-align: center; margin-top: 22px; color: var(--cocoa); font-size: 13px; }
@media (max-width: 640px) {
  .hero h1 { font-size: 24px; }
  .hero .spacer { display: none; }
}
"""

BOW = (
    '<svg width="54" height="34" viewBox="0 0 54 34" aria-hidden="true">'
    '<path d="M27 17 L3 3 L3 31 Z" fill="#ffc4da" stroke="#ef8fb4" stroke-width="2"/>'
    '<path d="M27 17 L51 3 L51 31 Z" fill="#ffc4da" stroke="#ef8fb4" stroke-width="2"/>'
    '<circle cx="27" cy="17" r="6" fill="#ef8fb4"/></svg>'
)

CLOUD = (
    '<svg width="110" height="64" viewBox="0 0 120 70" aria-hidden="true">'
    '<g fill="#ffffff" stroke="#6fb8ea" stroke-width="4">'
    '<circle cx="35" cy="42" r="21"/><circle cx="64" cy="30" r="26"/>'
    '<circle cx="92" cy="44" r="19"/><rect x="30" y="42" width="66" height="20" rx="10"/></g>'
    '<circle cx="50" cy="44" r="2.6" fill="#4d3a43"/><circle cx="72" cy="44" r="2.6" fill="#4d3a43"/>'
    '<path d="M55 50 Q61 55 67 50" fill="none" stroke="#ef8fb4" stroke-width="2.4" stroke-linecap="round"/>'
    '</svg>'
)


MELODY = (
    '<svg width="110" height="82" viewBox="0 0 120 90" aria-hidden="true">'
    # ears and hood
    '<ellipse cx="26" cy="20" rx="16" ry="20" fill="#ffc4da" stroke="#ef8fb4" stroke-width="3"/>'
    '<ellipse cx="94" cy="20" rx="16" ry="20" fill="#ffc4da" stroke="#ef8fb4" stroke-width="3"/>'
    '<ellipse cx="26" cy="22" rx="8" ry="11" fill="#ffffff"/>'
    '<ellipse cx="94" cy="22" rx="8" ry="11" fill="#ffffff"/>'
    '<ellipse cx="60" cy="50" rx="50" ry="40" fill="#ffc4da" stroke="#ef8fb4" stroke-width="3"/>'
    # white face
    '<ellipse cx="60" cy="58" rx="34" ry="26" fill="#ffffff"/>'
    # eyes, blush, nose, smile
    '<circle cx="47" cy="54" r="4" fill="#4d3a43"/>'
    '<circle cx="73" cy="54" r="4" fill="#4d3a43"/>'
    '<ellipse cx="38" cy="63" rx="5" ry="3" fill="#ffb3c9"/>'
    '<ellipse cx="82" cy="63" rx="5" ry="3" fill="#ffb3c9"/>'
    '<ellipse cx="60" cy="61" rx="3.5" ry="2.5" fill="#ef8fb4"/>'
    '<path d="M54 67 Q60 72 66 67" fill="none" stroke="#4d3a43" stroke-width="2" stroke-linecap="round"/>'
    '</svg>'
)


class Jobs:
    """One background job at a time. Progress lines are kept for the page to show."""

    def __init__(self):
        self.thread = None
        self.stop_event = threading.Event()
        self.lines = []
        self.name = ""
        self.done_seq = 0      # counts finished jobs, so the page can ring once per finish
        self.last_name = ""
        self.last_failed = False   # the last job ended with an error, so the page rings the failed sound
        self.started_at = 0.0

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, name, fn):
        if self.running():
            return False
        self.stop_event.clear()
        self.lines = []
        self.name = name
        self.started_at = time.time()
        self.last_failed = False
        self.thread = threading.Thread(target=self._run, args=(fn,), daemon=True)
        self.thread.start()
        return True

    def log(self, msg):
        self.lines.append(f"{time.strftime('%H:%M:%S')}  {msg}")
        self.lines = self.lines[-200:]

    def _run(self, fn):
        failed = False
        try:
            fn(self.log, self.stop_event.is_set)
        except Exception as exc:
            failed = True
            self.log(f"error: {exc}")
        finally:
            self.last_failed = failed
            self.log(f"finished: {self.name}")
            self.last_name = self.name
            self.done_seq += 1

    def stop(self):
        self.stop_event.set()


JOBS = Jobs()
FLASH = {"message": "", "error": ""}  # shown once on the next page load after a button press
LEVERAGE = {}                        # last leverage check, shown until the next check
LEVERAGE_MIN = 20.0                  # the minimum leverage the coin filter asks for

SYMBOL_CACHE = {"at": 0.0, "symbols": []}
SYMBOL_TTL = 3600  # seconds


def _watchlist_symbols():
    """Fallback when Bybit can't be reached: the symbols in the saved watchlist."""
    try:
        return sorted(r["symbol"] for r in pipeline.load_watchlist())
    except Exception:
        return []


def symbol_choices(o, force=False):
    """All USDT perpetuals on the chosen exchange, alphabetical. Cached for an hour unless force is set."""
    now = time.time()
    ex = o.get("exchange", "bybit")
    if not force and SYMBOL_CACHE.get("exchange") == ex and SYMBOL_CACHE["symbols"] and now - SYMBOL_CACHE["at"] < SYMBOL_TTL:
        return SYMBOL_CACHE["symbols"]
    try:
        symbols = pipeline.source(o).list_usdt_perp_symbols()
    except Exception:
        symbols = []
    if symbols:
        SYMBOL_CACHE.update(at=now, symbols=symbols, exchange=ex)
        return symbols
    return _watchlist_symbols() if ex == "bybit" else []


def _rows(o):
    folder = pipeline.result_dir(o)
    rows = []
    if folder.exists():
        for p in folder.glob("*.json"):
            r = json.loads(p.read_text(encoding="utf-8"))
            if r.get("status") == "ok":
                rows.append(r)
    key = o["rank_by"]
    sign = -1 if o["rank_dir"] == "min" else 1
    rows = [r for r in rows if r["result"]["resolved"] >= o["min_resolved"]]
    rows.sort(key=lambda r: (sign * (r["result"].get(key) or 0), r["result"]["resolved"]), reverse=True)
    return rows


def _pct(v):
    return "n/a" if v is None else f"{v * 100:.2f}%"


def _num(v, digits=3):
    return "n/a" if v is None else f"{v:.{digits}f}"


def _field_html(name, o, labels):
    kind, label = labels[name]
    val = o[name]
    if name == "symbol":
        choices = sorted(symbol_choices(o))
        if val and val not in choices:
            choices = sorted(set(choices) | {val})
        opts = "".join(
            f'<option value="{html.escape(c)}"{" selected" if c == val else ""}>{html.escape(c)}</option>'
            for c in choices)
        return f'<label class="field">{html.escape(label)}<select name="symbol">{opts}</select></label>'
    if kind == "bool":
        checked = " checked" if val else ""
        return (f'<label class="toggle"><input type="checkbox" name="{name}"{checked}>'
                f'<span>{html.escape(label)}</span></label>')
    if kind == "select":
        shown = opt.SELECT_LABELS.get(name, {})
        opts = "".join(f'<option value="{c}"{" selected" if c == val else ""}>{html.escape(shown.get(c, c))}</option>'
                       for c in opt.SELECTS[name])
        return f'<label class="field">{html.escape(label)}<select name="{name}">{opts}</select></label>'
    return (f'<label class="field">{html.escape(label)}'
            f'<input name="{name}" value="{html.escape(str(val))}"></label>')


def coin_actions(o):
    """Coin card buttons. The run button names the timeframe it will use."""
    return f"""
<div class="card-actions">
  <button class="b-coin block" type="submit" formaction="/run-coin">🍓 Run this coin ({html.escape(o['interval'])}m{' + Fib search' if o['run_fib_search'] else ''})</button>
  <button class="b-save block" type="submit" formaction="/leverage">📏 Check leverage and history</button>
  <button class="b-save block" type="submit" formaction="/refresh-coins">🔄 Refresh coin list</button>
</div>
"""

WATCHLIST_CARD = """
<section class="card"><h2><span>🌈</span>Full watchlist</h2>
  <p class="bar-text">Runs every coin on the watchlist, one after another. Finished coins are skipped.</p>
  <div class="card-actions">
    <button class="b-all block" type="submit" formaction="/run-all">🌈 Run full watchlist</button>
    <button class="b-stop block" type="submit" formaction="/stop">🛑 Stop the run</button>
  </div>
</section>
"""


TOOLS_CARD = """
<section class="card"><h2><span>🧰</span>Tools</h2>
  <p class="bar-text">Quick test runs one backtest at the fixed EMA values and the starting fib levels, and writes
  the numbers in the log below. Diagnostics shows facts about this install.</p>
  <div class="card-actions">
    <button class="b-save block" type="submit" formaction="/quick-test">🔬 Quick test of this coin</button>
    <button class="b-all block" type="button" id="diag-btn">🩺 Diagnostics</button>
    <button class="b-stop block" type="submit" formaction="/reset"
      onclick="return confirm('Put every option on this page back to its default? The Settings page is not touched.');">♻️ Reset options</button>
  </div>
  <pre id="diag-out" class="diag" style="display:none"></pre>
</section>
"""


def _combo_note(o):
    """How many tests the saved options will run. The page updates this as you type."""
    try:
        plan = pipeline.plan_counts(o)
    except ValueError as exc:
        return f'<p id="combo-count" class="combo big">{html.escape(str(exc))}</p>'
    if plan["mode"] == "grid" and plan["raw"] is not None:
        if plan["ema_total"] < plan["raw"]:
            text = (f"{'' if plan['exact'] else '~'}{plan['ema_total']:,} of {plan['raw']:,} EMA mixes "
                    f"after reordered duplicates")
        else:
            text = f"{plan['raw']:,} EMA mixes"
    else:
        text = f"{plan['ema_total']:,} EMA tests"
    if plan["fib_total"]:
        text += f" + {plan['fib_total']:,} fib tests"
    if plan["adx_total"]:
        text += f" + {plan['adx_total']:,} ADX tests"
    text += f" = {plan['total']:,} tests"
    big = plan["total"] > o["combo_cap"]
    if big:
        text += f". Above the cap of {o['combo_cap']:,}, so the run would be refused."
    return f'<p id="combo-count" class="combo{" big" if big else ""}">{html.escape(text)}</p>'


COMBO_JS = """
<script>
(function () {
  var form = document.querySelector('form[action="/save"]'), note = document.getElementById('combo-count');
  if (!form || !note) { return; }
  function q(n) { return form.querySelector('[name=' + n + ']'); }
  function num(n) { return Number(q(n).value); }
  function len(s, e, st) { return st === 0 || isNaN(s + e + st) ? 0 : Math.max(0, Math.round((e - s) / st) + 1); }
  function update() {
    var p = {1: 'a', 2: 'c', 3: 'd', 4: 'b'}, lens = [], k;
    for (k = 1; k <= 4; k++) {
      if (!q('fix_ema' + k).checked) { var x = p[k]; lens.push(len(num(x + '_start'), num(x + '_end'), num(x + '_step'))); }
    }
    var grid = q('search_mode').value === 'grid', ema;
    if (grid) { ema = lens.reduce(function (a, b) { return a * b; }, 1); }
    else { ema = lens.reduce(function (a, b) { return a + b; }, 0) || 1; }
    var fib = q('run_fib_search').checked
      ? len(num('entry_min'), num('entry_max'), num('entry_step')) * len(num('sl_min'), num('sl_max'), num('sl_step')) : 0;
    var adx = q('use_adx').checked && q('run_adx_search').checked
      ? len(num('adx_len_start'), num('adx_len_end'), num('adx_len_step')) : 0;
    var total = ema + fib + adx, cap = num('combo_cap');
    var text = (grid && lens.length > 1 && q('dedup').checked ? 'Up to ' : '') + ema.toLocaleString() +
      (grid ? ' EMA mixes' : ' EMA tests') + (fib ? ' + ' + fib.toLocaleString() + ' fib tests' : '') +
      (adx ? ' + ' + adx.toLocaleString() + ' ADX tests' : '') +
      ' = ' + total.toLocaleString() + ' tests' +
      (grid && lens.length > 1 && q('dedup').checked ? ' (reordered duplicates are removed when the run starts)' : '');
    if (total > cap) { text += '. Above the cap of ' + cap.toLocaleString() + ', so the run would be refused.'; }
    note.textContent = text; note.className = 'combo' + (total > cap ? ' big' : '');
  }
  form.addEventListener('input', update); form.addEventListener('change', update);
  var diag = document.getElementById('diag-btn'), out = document.getElementById('diag-out');
  if (diag) {
    diag.addEventListener('click', function () {
      out.style.display = 'block'; out.textContent = 'Checking...';
      fetch('/diagnostics.json', {cache: 'no-store'}).then(function (r) { return r.json(); })
        .then(function (d) { out.textContent = JSON.stringify(d, null, 2); })
        .catch(function (e) { out.textContent = 'Diagnostics failed: ' + e; });
    });
  }
})();
</script>
"""


def _cards(o):
    labels = {name: (kind, label) for name, kind, _, label in opt.FIELDS}
    placed = set()
    out = []
    for title, icon, names in GROUPS:
        body = "".join(_field_html(n, o, labels) for n in names)
        if title == "Coin and timeframe":
            body += coin_actions(o) + _leverage_card()
        if title == "Search style":
            body += _combo_note(o)
        placed.update(names)
        out.append(f'<section class="card"><h2><span>{icon}</span>{html.escape(title)}</h2>{body}</section>')
    out.append(WATCHLIST_CARD)
    out.append(TOOLS_CARD)
    leftover = [n for n in opt.OPTIMIZE_FIELDS if n not in placed]
    if leftover:
        body = "".join(_field_html(n, o, labels) for n in leftover)
        out.append(f'<section class="card"><h2><span>✨</span>Other</h2>{body}</section>')
    return "".join(out)


def _results_table(o):
    rows = _rows(o)
    if not rows:
        return '<p class="empty">No results yet for this timeframe. Run a coin to see one here.</p>'
    body = []
    for r in rows[:50]:
        e, f, s = r["ema"], r["fib"], r["result"]
        wr = s["win_rate"]
        good = " class=\"good\"" if wr is not None and wr >= 0.5 else ""
        sym = html.escape(r["symbol"])
        body.append(
            f"<tr><td><a href=\"/?coin={sym}\">{sym}</a></td><td>{e['ema1']}</td><td>{e['ema2']}</td>"
            f"<td>{e['ema3']}</td><td>{e['ema4']}</td>"
            f"<td>{f['entry']}</td><td>{f['sl']}</td><td>{f['tp']}</td>"
            f"<td>{s['resolved']}</td><td>{s['wins']}</td><td>{s['losses']}</td><td>{s['live']}</td>"
            f"<td{good}>{_pct(wr)}</td><td>{_num(s['expectancy_r'])}</td></tr>")
    return ('<div class="table-wrap"><table><tr><th>Coin</th><th>EMA 1</th><th>EMA 2</th><th>EMA 3</th><th>EMA 4</th><th>Entry</th>'
            '<th>Stop</th><th>TP</th><th>Resolved</th><th>Wins</th><th>Losses</th><th>Live</th>'
            '<th>Win %</th><th>Expect R</th></tr>' + "".join(body) + "</table></div>")


BATCH_JOBS = ("full watchlist", "monthly report")   # jobs that count coins, not tests


def _progress_fraction():
    """0 to 1. A single coin shows its own runs. A batch adds the coins finished so far."""
    p = pipeline.PROGRESS
    within = p["run_done"] / max(p["run_total"], 1)
    if JOBS.running() and JOBS.name.startswith(BATCH_JOBS):
        frac = (p["coins_done"] + within) / max(p["coins_total"], 1)
    else:
        frac = within
    return max(0.0, min(1.0, frac))


def _progress_percent():
    return round(_progress_fraction() * 100)


def _progress_stats():
    """Text for the Done, Elapsed, ETA and Best tiles."""
    p = pipeline.PROGRESS
    elapsed = max(0.0, time.time() - JOBS.started_at) if JOBS.started_at else 0.0
    frac = _progress_fraction()
    eta = elapsed * (1 - frac) / frac if frac > 0.01 else None
    done = f"{p['run_done']:,} / {p['run_total']:,}"
    if JOBS.name.startswith(BATCH_JOBS):
        done = f"coin {min(p['coins_done'] + 1, p['coins_total'])} of {p['coins_total']} · {done}"
    best = p.get("best")
    return {"done": done, "elapsed": pages.duration_text(elapsed * 1000),
            "eta": pages.duration_text(eta * 1000) if eta is not None else "—",
            "best": best["text"] if best else "—", "current": p.get("current") or ""}


def _tile(key, label, value, cls=""):
    return (f'<div class="tile"><span class="k">{label}</span>'
            f'<span id="p-{key}" class="v {cls}">{html.escape(value)}</span></div>')


def _progress_card():
    if not JOBS.running():
        return ""
    pct = _progress_percent()
    p = pipeline.PROGRESS
    label = html.escape(p["label"] or "starting")
    detail = f"{p['run_done']} of {p['run_total']} runs"
    if JOBS.name.startswith(BATCH_JOBS):
        detail = f"coin {p['coins_done'] + 1} of {p['coins_total']} · " + detail
    st = _progress_stats()
    return (
        '<section id="progress-card" class="card progress-card"><h2><span>⏳</span>Testing progress</h2>'
        f'<div class="bar"><div id="pfill" class="fill" style="width:{pct}%"></div></div>'
        f'<p id="ptext" class="bar-text">{pct}% · {label} · {html.escape(detail)}</p>'
        '<div class="tiles">'
        + _tile("done", "Done", st["done"]) + _tile("elapsed", "Elapsed", st["elapsed"])
        + _tile("eta", "ETA", st["eta"]) + _tile("best", "Best so far", st["best"], "good small")
        + '</div>'
        f'<p id="p-current" class="bar-text">{html.escape(st["current"])}</p></section>'
    )


def _progress_info():
    """Live numbers for the page's progress bar. Read by the browser every two seconds."""
    running = JOBS.running()
    pct = _progress_percent() if running else 100
    p = pipeline.PROGRESS
    detail = f"{p['run_done']} of {p['run_total']} runs"
    text = f"{pct}% · {p['label'] or 'starting'} · {detail}" if running else "finished"
    return {"running": running, "pct": pct, "text": text, "stats": _progress_stats(),
            "done_seq": JOBS.done_seq, "last_name": JOBS.last_name, "last_failed": JOBS.last_failed}


PROGRESS_JS = """
<script>
(function () {
  var KEY = 'optimizerDoneSeq', PENDING = 'optimizerBanner';
  var fill = document.getElementById('pfill'), text = document.getElementById('ptext');
  var wasRunning = __RUNNING__;

  var SO = window.SO || {sound: true, volume: 0.6, repeat: 2};
  function ring(force, failed) {
    if (!force && !SO.sound) { return; }
    if (failed) { soChime.playFailed(SO); } else { soChime.playDone(SO); }
  }

  // Refresh only the results and status after a run, so the form keeps what you picked.
  function refreshAreas() {
    if (!document.getElementById('results-area')) { return; }
    fetch('/', {cache: 'no-store'}).then(function (r) { return r.text(); }).then(function (t) {
      var doc = new DOMParser().parseFromString(t, 'text/html');
      ['results-area', 'top10-area'].forEach(function (id) {
        var fresh = doc.getElementById(id), cur = document.getElementById(id);
        if (fresh && cur) { cur.innerHTML = fresh.innerHTML; }
      });
      var pill = doc.getElementById('statepill'), oldPill = document.getElementById('statepill');
      if (pill && oldPill) { oldPill.outerHTML = pill.outerHTML; }
      var pc = document.getElementById('progress-card');
      if (pc) { pc.remove(); }
    }).catch(function () { /* the next poll will try again */ });
  }

  function notify(name) {
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification('Optimizer: run finished', {body: name + ' is done'}); } catch (e) { /* ignore */ }
    }
  }

  var bell = document.getElementById('bellbtn');
  if (bell) {
    bell.addEventListener('click', function () {
      ring(true);
      if ('Notification' in window) {
        Notification.requestPermission().then(function (p) {
          bell.textContent = p === 'granted' ? '🔔 Bell is on' : '🔕 Bell blocked';
        });
      }
    });
  }

  // Always on: ask for notification permission on the first click anywhere on the page.
  if ('Notification' in window) {
    if (Notification.permission === 'granted' && bell) { bell.textContent = '🔔 Bell is on'; }
    if (Notification.permission === 'default') {
      var askOnce = function () {
        Notification.requestPermission().then(function (p) {
          if (bell) { bell.textContent = p === 'granted' ? '🔔 Bell is on' : '🔕 Bell blocked'; }
        });
        document.removeEventListener('click', askOnce);
      };
      document.addEventListener('click', askOnce);
    }
  }

  var pending = sessionStorage.getItem(PENDING);
  if (pending) { sessionStorage.removeItem(PENDING); banner(pending); }

  function banner(name) {
    var box = document.createElement('div');
    box.textContent = 'Run finished: ' + name;
    box.style.cssText = 'position:fixed;top:16px;right:16px;padding:14px 20px;border-radius:999px;' +
      'background:#ffc4da;color:#9b2e5a;font-weight:bold;box-shadow:0 6px 0 #ffe3ee;z-index:9;';
    document.body.appendChild(box);
    setTimeout(function () { box.remove(); }, 8000);
  }

  function poll() {
    fetch('/progress.json', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (d) {
      if (fill && text) { fill.style.width = d.pct + '%'; text.textContent = d.text; }
      if (d.stats) {
        [['done', 'done'], ['elapsed', 'elapsed'], ['eta', 'eta'], ['best', 'best'], ['current', 'current']].forEach(function (k) {
          var n = document.getElementById('p-' + k[0]); if (n) { n.textContent = d.stats[k[1]]; }
        });
      }
      var seen = localStorage.getItem(KEY);
      if (seen === null) {
        localStorage.setItem(KEY, String(d.done_seq));
      } else if (d.done_seq > parseInt(seen, 10)) {
        localStorage.setItem(KEY, String(d.done_seq));
        sessionStorage.setItem(PENDING, d.last_name);
        ring(false, d.last_failed);
        notify(d.last_name);
      }
      if (wasRunning && !d.running) {
        refreshAreas();
      }
      wasRunning = d.running;
    }).catch(function () { /* try again on the next tick */ });
  }
  setInterval(poll, 2000);
})();
</script>
"""


def history_verdict(first_ms, now_ms):
    """(text, meets) for the 1 year rule. first_ms is the oldest candle, or None."""
    if not first_ms:
        return "no candles found, skip it", False
    days = (now_ms - first_ms) / DAY_MS
    started = datetime.fromtimestamp(first_ms / 1000, tz=HCM).strftime("%d/%m/%Y")
    if days >= HISTORY_MIN_DAYS:
        return f"oldest candle {started} ({int(days)} days ago), meets the 1 year rule", True
    return f"oldest candle {started} ({int(days)} days ago), under 1 year, skip it", False


def _leverage_card():
    if not LEVERAGE:
        return ""
    sym = html.escape(LEVERAGE["symbol"])
    mx, mn = LEVERAGE["max"], LEVERAGE["min"]
    no_lev = mx is None  # Binance does not publish leverage without a key
    if no_lev:
        mx = 0.0
    if no_lev:
        lev_verdict = "is not shown by Binance without an API key"
    elif mx >= LEVERAGE_MIN:
        lev_verdict = f"meets the {LEVERAGE_MIN:g}x minimum"
    else:
        lev_verdict = f"is below the {LEVERAGE_MIN:g}x minimum"
    hist_text, _ = history_verdict(LEVERAGE.get("first_candle"), int(time.time() * 1000))
    return (
        '<section class="card lev-card"><h2><span>📏</span>' f"Leverage and history for {sym}</h2>"
        f'<p class="lev">{"n/a" if no_lev else format(mx, "g") + "x"}</p>'
        f'<p class="bar-text">Max leverage {lev_verdict}. Min {mn:g}x · step {html.escape(str(LEVERAGE["step"]))}x '
        f'· status {html.escape(LEVERAGE["status"])}</p>'
        f'<p class="bar-text">{html.escape(hist_text)}</p></section>'
    )


def _focus_coin(coin):
    """The coin whose top 10 is shown: the one picked in the link, else the last coin run."""
    if coin:
        return coin.upper()
    path = pipeline.RESULTS / "current.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")).get("symbol")
    return None


def _top10_section(o, coin):
    head = "<h2><span>🏆</span>Top 10 for {}</h2>"
    if not coin:
        body = '<p class="empty">Run a coin to see its top 10 here.</p>'
        return f'<section class="card" style="grid-column: 1 / -1;">{head.format("no coin yet")}{body}</section>'
    path = pipeline.result_dir(o) / f"{coin}.json"
    title = html.escape(coin)
    if not path.exists():
        body = f'<p class="empty">No saved results for {title} at {o["interval"]}m yet.</p>'
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        top = data.get("top10")
        if not top:
            body = (f'<p class="empty">{title} was saved before the top 10 was added. '
                    f'Run it again to save its top 10.</p>')
        else:
            rows = []
            for i, t in enumerate(top, 1):
                good = " class=\"good\"" if t["win_rate"] is not None and t["win_rate"] >= 0.5 else ""
                ema = data.get("ema", {})
                rows.append(
                    f"<tr><td>{i}</td><td>{t['ema1']}</td><td>{t.get('ema2', ema.get('ema2', ''))}</td>"
                    f"<td>{t.get('ema3', ema.get('ema3', ''))}</td><td>{t['ema4']}</td><td>{t['entry']}</td>"
                    f"<td>{t['sl']}</td><td>{t['tp']}</td><td>{t['resolved']}</td><td>{t['wins']}</td>"
                    f"<td>{t['losses']}</td><td>{t['live']}</td><td{good}>{_pct(t['win_rate'])}</td>"
                    f"<td>{_num(t['expectancy_r'])}</td></tr>")
            body = ('<div class="table-wrap"><table><tr><th>#</th><th>EMA 1</th><th>EMA 2</th><th>EMA 3</th>'
                    '<th>EMA 4</th><th>Entry</th>'
                    '<th>Stop</th><th>TP</th><th>Resolved</th><th>Wins</th><th>Losses</th><th>Live</th>'
                    '<th>Win %</th><th>Expect R</th></tr>' + "".join(rows) + "</table></div>")
    return f'<section class="card" style="grid-column: 1 / -1;">{head.format(title)}{body}</section>'


def page(title, inner, active, o, message="", error="", running=None):
    """The frame every page shares: banner, menu, notice, sound and progress script."""
    if error:
        notice = f'<p class="notice err">{html.escape(error)}</p>'
    elif message:
        notice = f'<p class="notice ok">{html.escape(message)}</p>'
    else:
        notice = ""
    running = JOBS.running() if running is None else running
    state_text = f"Running: {JOBS.name}" if running else "Ready"
    pill_class = "pill busy" if running else "pill"
    settings = json.dumps({"sound": bool(o["sound"]), "volume": o["volume"], "repeat": o["repeat"]})
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="icon" type="image/png" href="/static/my-melody.png">
<style>{CSS}{pages.CSS_EXTRA}</style></head>
<body><div class="wrap">
<header class="banner-wrap">
  <div class="ombre-banner">
    <img class="kitty" src="/static/my-melody.png" alt="">
    <div class="titles">
      <h1>Optimizer</h1>
      <p>EMA and fib sweeps on Bybit perpetuals, with a reward to risk you set.</p>
    </div>
    <img class="kitty kitty-right" src="/static/hello-kitty.png" alt="">
  </div>
  {pages.nav(active)}
  <div class="status-row">
    <button id="bellbtn" class="b-all small" type="button">🔔 Turn on bell</button>
    <span id="statepill" class="{pill_class}">{html.escape(state_text)}</span>
  </div>
</header>
{notice}
{inner}
<p class="footer">Made for Cinnamoroll and My Melody fans · results are from the full-year history you set</p>
<script>window.SO = {settings};</script>
{pages.CHIME_JS}
{PROGRESS_JS.replace("__RUNNING__", "true" if running else "false")}
</div></body></html>"""


def render(o, message="", error="", coin=None):
    focus = _focus_coin(coin)
    running = JOBS.running()
    log_text = html.escape("\n".join(JOBS.lines[-40:])) or "No job yet. Press a run button to start."
    rank_label = opt.SELECT_LABELS["rank_by"].get(o["rank_by"], o["rank_by"])
    direction = "lowest first" if o["rank_dir"] == "min" else "highest first"
    inner = f"""
{_progress_card()}
<form method="post" action="/save">
  <div class="grid">{_cards(o)}</div>
  <div class="save-row">
    <button class="b-save" type="submit">💾 Save options</button>
  </div>
</form>
<div class="grid">
  <section class="card" style="grid-column: 1 / -1;"><h2><span>📋</span>Progress</h2><pre>{log_text}</pre></section>
  <section class="card" style="grid-column: 1 / -1;">
    <h2><span>🎀</span>Results, ranked by {html.escape(rank_label.lower())} ({direction})</h2>
    <div id="results-area">{_results_table(o)}</div>
  </section>
  <div id="top10-area" style="grid-column: 1 / -1;">{_top10_section(o, focus)}</div>
</div>
{COMBO_JS}"""
    return page("Optimizer", inner, "/", o, message, error, running)


def render_reports(o, message="", error=""):
    return page("Optimizer reports", pages.reports_body(), "/reports", o, message, error)


def render_report(o, rep_id, message="", error=""):
    return page("Optimizer report", pages.report_detail_body(rep_id), "/reports", o, message, error)


def render_settings(o, message="", error=""):
    labels = {name: (kind, label) for name, kind, _, label in opt.FIELDS}
    inner = pages.settings_body(o, lambda n: _field_html(n, o, labels))
    return page("Optimizer settings", inner, "/settings", o, message, error)


MONTHLY_SYMBOLS = {"text": ""}   # the coins typed last time, so the box keeps them


def render_monthly(o, message="", error=""):
    labels = {name: (kind, label) for name, kind, _, label in opt.FIELDS}
    running = JOBS.running() and JOBS.name.startswith("monthly report")
    text = MONTHLY_SYMBOLS["text"] or o["symbol"]
    failed = JOBS.name.startswith("monthly report") and JOBS.last_failed and not running
    inner = pages.monthly_body(o, monthly.load_last(), running, JOBS.lines, text,
                               lambda n: _field_html(n, o, labels), show_log=failed)
    return page("Optimizer monthly report", inner, "/monthly", o, message, error)

def make_handler(port):
    allowed = {f"http://{h}:{port}" for h in LOOPBACK}
    # Extra origins when a reverse proxy (nginx) serves the page, e.g. "http://203.0.113.5,https://opt.example.com"
    allowed |= {o.strip() for o in os.environ.get("OPTIMIZER_ALLOWED_ORIGINS", "").split(",") if o.strip()}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body, ctype="text/html; charset=utf-8", extra=None):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, status=200, extra=None):
            self._send(status, json.dumps(obj), "application/json", extra)

        def _redirect(self, to="/"):
            self.send_response(303)
            self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _flash(self, message="", error="", to="/"):
            """Keep the message for the next page load, then send the browser to the page with GET."""
            FLASH.update(message=message, error=error)
            self._redirect(to)

        def _take_flash(self):
            message, error = FLASH["message"], FLASH["error"]
            FLASH.update(message="", error="")
            return message, error

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if route in ACTION_ROUTES:
                self._redirect()
                return
            if route == "/progress.json":
                self._json(_progress_info())
                return
            if route in STATIC_FILES:
                data = (STATIC_DIR / STATIC_FILES[route]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", CONTENT_TYPES[Path(STATIC_FILES[route]).suffix])
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if route == "/diagnostics.json":
                info = pipeline.diagnostics()
                info["job"] = {"running": JOBS.running(), "name": JOBS.name}
                self._json(info)
                return
            if route == "/reports-export.json":
                self._json(reports.export_all(), extra={
                    "Content-Disposition": 'attachment; filename="optimizer_reports.json"'})
                return
            if route == "/report-data.json":
                rep = reports.get(query.get("id", [""])[0])
                if rep is None:
                    self._json({"error": "No such report"}, 404)
                    return
                extra = None
                if query.get("download"):
                    extra = {"Content-Disposition":
                             f'attachment; filename="optimizer_{rep["symbol"]}_{rep["interval"]}m_{rep["id"]}.json"'}
                self._json(rep, extra=extra)
                return
            if route in ("/monthly.xlsx", "/monthly.csv"):
                last = monthly.load_last()
                if not last:
                    self._send(404, "No monthly report yet. Build one first.")
                    return
                if route.endswith("xlsx"):
                    body, ctype = monthly.to_xlsx(last), \
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                else:
                    body, ctype = monthly.to_csv(last), "text/csv; charset=utf-8"
                self._send(200, body, ctype, {
                    "Content-Disposition": f'attachment; filename="{monthly.slug(last)}.{route[-4:].strip(".")}"'})
                return
            o = opt.load()
            message, error = self._take_flash()
            if route in ("/", ""):
                self._send(200, render(o, message=message, error=error, coin=query.get("coin", [None])[0]))
            elif route == "/reports":
                self._send(200, render_reports(o, message, error))
            elif route == "/report":
                rep_id = query.get("id", [""])[0]
                if reports.get(rep_id) is None:
                    self._flash(error="That report is not there. It may have been deleted.", to="/reports")
                    return
                self._send(200, render_report(o, rep_id, message, error))
            elif route == "/monthly":
                self._send(200, render_monthly(o, message, error))
            elif route == "/settings":
                self._send(200, render_settings(o, message, error))
            else:
                self._send(404, "Not found")

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and origin not in allowed:
                self._send(403, "Forbidden")
                return
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length > MAX_BODY:
                self._send(413, "Too large")
                return
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            route = self.path
            # These are handled before the main form is parsed, so a bad field elsewhere cannot block them.
            if route == "/stop":
                JOBS.stop()
                self._flash(message="Stop requested. The run stops after the current test.",
                            to="/monthly" if JOBS.name.startswith("monthly report") else "/")
                return
            if route == "/save-settings":
                try:
                    o = opt.parse(form, opt.SETTINGS_FIELDS)
                except ValueError as exc:
                    self._flash(error=str(exc), to="/settings")
                    return
                opt.save(o)
                self._flash(message="Settings saved. ✨", to="/settings")
                return
            if route == "/use-row":
                self._use_row(form)
                return
            if route == "/report-delete":
                reports.delete(form.get("id", [""])[0])
                self._flash(message="Report deleted.", to="/reports")
                return
            if route == "/reports-clear":
                count = reports.clear_all()
                self._flash(message=f"Deleted {count} reports.", to="/reports")
                return
            if route == "/monthly-build":
                self._monthly_build(form)
                return
            try:
                o = opt.parse(form, opt.OPTIMIZE_FIELDS)
            except ValueError as exc:
                self._flash(error=str(exc))
                return

            if route == "/save":
                opt.save(o)
                self._flash(message="Saved. ✨")
            elif route == "/reset":
                fresh = opt.defaults()
                for name in opt.OPTIMIZE_FIELDS:
                    if name not in ("symbol", "interval"):
                        o[name] = fresh[name]
                opt.save(o)
                self._flash(message="Options are back to their defaults. The coin and timeframe were kept.")
            elif route == "/run-coin":
                symbol = o["symbol"].strip().upper()
                if not SYMBOL_RE.match(symbol):
                    self._flash(error="Coin must look like AVNTUSDT")
                    return
                o["symbol"] = symbol
                opt.save(o)
                try:
                    plan = pipeline.check_plan(o)
                except ValueError as exc:
                    self._flash(error=str(exc))
                    return
                if not JOBS.start(f"{symbol} {o['interval']}m",
                                  lambda log, stop: _run_one(symbol, o, log, stop)):
                    self._flash(error="A job is already running. Stop it first.")
                    return
                self._flash(message=f"Started {symbol}: {plan['total']:,} tests. "
                                    f"The progress bar shows how far it has got.")
            elif route == "/run-all":
                opt.save(o)
                try:
                    pipeline.check_plan(o)
                except ValueError as exc:
                    self._flash(error=str(exc))
                    return
                if not JOBS.start(f"full watchlist {o['interval']}m",
                                  lambda log, stop: pipeline.run_watchlist(o, stop, log)):
                    self._flash(error="A job is already running. Stop it first.")
                    return
                self._flash(message="Started the full watchlist. The progress bar shows how far it has got.")
            elif route == "/quick-test":
                symbol = o["symbol"].strip().upper()
                if not SYMBOL_RE.match(symbol):
                    self._flash(error="Coin must look like AVNTUSDT")
                    return
                o["symbol"] = symbol
                opt.save(o)
                if not JOBS.start(f"quick test {symbol} {o['interval']}m",
                                  lambda log, stop: pipeline.quick_test(symbol, o, log)):
                    self._flash(error="A job is already running. Stop it first.")
                    return
                self._flash(message=f"Quick test of {symbol} started. The numbers appear in the log below.")
            elif route == "/leverage":
                symbol = o["symbol"].strip().upper()
                if not SYMBOL_RE.match(symbol):
                    self._flash(error="Coin must look like AVNTUSDT")
                    return
                o["symbol"] = symbol
                opt.save(o)  # keep the coin and checkboxes on the page after the check
                try:
                    src = pipeline.source(o)
                    info = src.get_max_leverage(symbol)
                    info["first_candle"] = src.get_first_candle_ms(symbol, info["launch"])
                except Exception as exc:
                    LEVERAGE.clear()
                    self._flash(error=f"Leverage check failed for {symbol}: {exc}")
                    return
                LEVERAGE.clear()
                LEVERAGE.update(info)
                self._flash(message=f"Checked leverage and history for {symbol}.")
            elif route == "/refresh-coins":
                count = len(symbol_choices(o, force=True))
                self._flash(message=f"Coin list refreshed: {count} coins from {o['exchange'].title()}.")
            else:
                self._send(404, "Not found")

        def _use_row(self, form):
            """Put one report row's EMAs and fib levels into the fixed fields. Answers JSON for the page."""
            try:
                emas = [int(form[f"ema{j}"][0]) for j in (1, 2, 3, 4)]
                entry, sl, tp = (float(form[k][0]) for k in ("entry", "sl", "tp"))
            except (KeyError, ValueError, IndexError):
                self._json({"ok": False, "error": "That row has no complete EMA and fib values."}, 400)
                return
            o = opt.load()
            o.update(fixed_ema1=emas[0], ema2=emas[1], ema3=emas[2], ema4_during_a=emas[3],
                     fib_entry_start=entry, fib_sl_start=sl, fib_tp_start=tp)
            try:
                opt.save(o)
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json({"ok": True})

        def _monthly_build(self, form):
            try:
                o = opt.parse(form, opt.MONTHLY_FIELDS)
            except ValueError as exc:
                self._flash(error=str(exc), to="/monthly")
                return
            symbols = monthly.parse_symbols(form.get("symbols", [""])[0])
            bad = [s for s in symbols if not SYMBOL_RE.match(s)]
            if not symbols or bad:
                self._flash(error="Coins must look like AVNTUSDT, separated by commas or new lines."
                                  + (f" Not understood: {', '.join(bad[:3])}" if bad else ""), to="/monthly")
                return
            attribution = "open" if form.get("attribution", ["close"])[0] == "open" else "close"
            source = "fixed" if form.get("source", ["saved"])[0] == "fixed" else "saved"
            opt.save(o)
            MONTHLY_SYMBOLS["text"] = ", ".join(symbols)
            if not JOBS.start(f"monthly report {o['interval']}m",
                              lambda log, stop: _build_monthly(symbols, o, attribution, source, log, stop)):
                self._flash(error="A job is already running. Stop it first.", to="/monthly")
                return
            self._flash(message=f"Building the report for {len(symbols)} coin(s). This page reloads when it is done.",
                        to="/monthly")

        def log_message(self, fmt, *args):
            pass

    return Handler


def _run_one(symbol, o, log, should_stop=None):
    log(f"running {symbol} at {o['interval']}m")
    try:
        result = pipeline.run_coin(symbol, o, should_stop)
    except pipeline.StopRequested:
        log("stopped by user. The coin's result was not saved. The tests done so far are saved as a report.")
        return
    if result.get("status") != "ok":
        log(result["status"])
        return
    s = result["result"]
    log(f"done. EMA 1 {result['ema']['ema1']}, EMA 4 {result['ema']['ema4']}, "
        f"entry {result['fib']['entry']}, stop {result['fib']['sl']}")
    log(f"resolved {s['resolved']}, wins {s['wins']}, losses {s['losses']}, live {s['live']}, "
        f"win % {s['win_rate'] * 100:.2f}")
    if result.get("report_id"):
        log("report saved. Open the Reports page to sort and filter every test.")
    if o["apply_best"]:
        opt.save(pipeline.apply_best_values(opt.load(), result))   # fresh options, so Settings edits survive
        log("best values put into the fixed fields (Settings, run behaviour).")


def _build_monthly(symbols, o, attribution, source, log, should_stop):
    pipeline.reset_progress(coins_total=len(symbols))
    pipeline.PROGRESS["label"] = "monthly report"

    def progress(done, total, symbol):
        pipeline.PROGRESS.update(coins_done=done, label=f"monthly report · {symbol}")

    report = monthly.build_report(symbols, o, attribution, source, log=log, should_stop=should_stop,
                                  progress=progress)
    monthly.save_last(report)
    t = report["totals"]
    log(f"done. {t['executed']} executed trades, {t['wins']} wins, {t['losses']} losses "
        f"across {len(report['columns'])} months.")


def serve(port=8090, host="127.0.0.1"):
    if host not in LOOPBACK:
        raise ValueError("The optimizer page must bind to 127.0.0.1 or localhost only.")
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer((host, port), make_handler(port))
    print(f"Optimizer page on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    serve(port=args.port)
