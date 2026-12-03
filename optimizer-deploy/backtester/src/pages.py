"""Page bodies for the Reports, Monthly and Settings pages, plus the sound code every page shares.

webapp.py owns the page frame (banner, menu, styles). These functions return the inside of a page.
"""
import html
import json
from datetime import datetime

from src import monthly, reports
from src import options as opt

NAV = [("/", "🎀 Optimize"), ("/reports", "📚 Reports"), ("/monthly", "📅 Monthly"), ("/settings", "⚙️ Settings")]

CSS_EXTRA = """
.nav { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
.nav a {
  padding: 8px 18px; border-radius: 999px; background: #fff; color: #6a4f5c; font-weight: bold;
  border: 3px solid #fff; box-shadow: 0 4px 0 #e7f2fb; text-decoration: none;
}
.nav a.on { background: var(--pink); color: #9b2e5a; box-shadow: 0 4px 0 #ffe3ee; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 12px 0; }
.tile { background: #fff7fb; border-radius: 18px; padding: 10px 14px; border: 2px solid #ffe3ee; }
.tile .k { display: block; font-size: 13px; color: var(--cocoa); }
.tile .v { display: block; font-size: 20px; font-weight: bold; color: var(--ink); word-break: break-word; }
.tile .v.good { color: #2f7a5f; }
.tile .v.small { font-size: 14px; }
.hint { color: var(--cocoa); font-size: 14px; margin: 6px 0; }
.rcard {
  display: flex; justify-content: space-between; gap: 12px; align-items: center; padding: 12px 16px; margin: 10px 0;
  border-radius: 20px; background: #fff7fb; border: 2px solid #ffe3ee; color: var(--ink); text-decoration: none;
}
.rcard:hover { background: #fff; text-decoration: none; border-color: var(--pink-deep); }
.rcard .t { font-weight: bold; font-size: 18px; }
.rcard .s { color: var(--cocoa); font-size: 14px; }
.rcard .r { text-align: right; }
.rcard .r b { display: block; font-size: 20px; color: #2f7a5f; }
.controls { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin: 10px 0; }
.controls input[type=search], .controls select, textarea, .field textarea {
  padding: 8px 12px; border: 2px solid var(--sky); border-radius: 14px; background: #fbfdff; font: inherit; color: var(--ink);
}
textarea { width: 100%; }
button.link { background: var(--sky-deep); padding: 8px 16px; font-size: 14px; }
button.danger { background: #d9779b; padding: 8px 16px; font-size: 14px; }
button.use { padding: 4px 12px; font-size: 13px; background: var(--pink-deep); }
th.sortable { cursor: pointer; }
th.sorted { background: var(--pink); color: #9b2e5a; }
tr.best td { background: #e6f8ee !important; }
.pager { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-top: 10px; color: var(--cocoa); }
.pager button { padding: 4px 11px; background: #fff; color: var(--ink); border: 2px solid var(--sky); box-shadow: none; }
.pager button.on { background: var(--pink); color: #9b2e5a; border-color: var(--pink); }
.row-form { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; }
.range { width: 100%; accent-color: var(--pink-deep); }
.danger-text { color: #b02a5b; font-weight: bold; }
pre.diag { margin-top: 12px; }
.combo { margin: 10px 0 0; padding: 8px 14px; border-radius: 16px; background: var(--mint); color: #2f7a5f; font-weight: bold; }
.combo.big { background: #ffe0ea; color: #9b2e5a; }
"""

# Sound, ported from the extension: a struck bell with two quieter partials. Two notes for done, a lower pair for failed.
CHIME_JS = """
<script>
window.soChime = (function () {
  var ctx = null;
  function context() {
    var Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) { return null; }
    if (!ctx) { try { ctx = new Ctor(); } catch (e) { return null; } }
    if (ctx.state === 'suspended') { ctx.resume().catch(function () {}); }
    return ctx;
  }
  function clamp(v, lo, hi) { v = Number(v); return isNaN(v) ? lo : Math.min(hi, Math.max(lo, v)); }
  function strike(ac, at, freq, peak, decay) {
    var env = ac.createGain();
    env.gain.setValueAtTime(0.0001, at);
    env.gain.exponentialRampToValueAtTime(Math.max(peak, 0.0002), at + 0.006);
    env.gain.exponentialRampToValueAtTime(0.0001, at + decay);
    env.connect(ac.destination);
    [[1, 1], [2.76, 0.26], [5.4, 0.08]].forEach(function (p) {
      var osc = ac.createOscillator(), g = ac.createGain();
      osc.type = 'sine'; osc.frequency.setValueAtTime(freq * p[0], at);
      g.gain.value = p[1]; osc.connect(g); g.connect(env);
      osc.start(at); osc.stop(at + decay + 0.05);
    });
  }
  function playDone(o) {
    var ac = context(); if (!ac) { return false; }
    var vol = clamp(o && o.volume !== undefined ? o.volume : 0.6, 0, 1) * 0.5;
    if (vol <= 0) { return true; }
    var times = Math.round(clamp(o && o.repeat !== undefined ? o.repeat : 2, 1, 5)), t0 = ac.currentTime + 0.03;
    for (var i = 0; i < times; i++) {
      strike(ac, t0 + i * 0.85, 1046.5, vol, 1.1);
      strike(ac, t0 + i * 0.85 + 0.13, 1396.9, vol * 0.85, 1.35);
    }
    return true;
  }
  function playFailed(o) {
    var ac = context(); if (!ac) { return false; }
    var vol = clamp(o && o.volume !== undefined ? o.volume : 0.6, 0, 1) * 0.45;
    if (vol <= 0) { return true; }
    var t0 = ac.currentTime + 0.03;
    strike(ac, t0, 466.16, vol, 0.55);
    strike(ac, t0 + 0.18, 349.23, vol, 0.75);
    return true;
  }
  var arm = function () {
    context();
    window.removeEventListener('pointerdown', arm, true);
    window.removeEventListener('keydown', arm, true);
  };
  window.addEventListener('pointerdown', arm, {capture: true, passive: true});
  window.addEventListener('keydown', arm, true);
  return {playDone: playDone, playFailed: playFailed, unlock: context};
})();
</script>
"""


def nav(active):
    links = "".join(f'<a href="{href}"{" class=on" if href == active else ""}>{label}</a>' for href, label in NAV)
    return f'<nav class="nav">{links}</nav>'


def duration_text(ms):
    if not ms or ms < 0:
        return "—"
    s = round(ms / 1000)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


# ---- Settings ------------------------------------------------------------------------------

SETTINGS_JS = """<script>
(function () {
  var vol = document.querySelector('input[name=volume]'), out = document.getElementById('vol-out');
  function paint() { out.textContent = Math.round(vol.value * 100) + '%'; }
  vol.addEventListener('input', function () { paint(); soChime.unlock(); }); paint();
  function opts() { return {volume: Number(vol.value), repeat: Number(document.querySelector('[name=repeat]').value)}; }
  var st = document.getElementById('sound-status');
  function say(ok) { st.textContent = ok ? 'Chime played.' : 'No audio output available in this browser.'; }
  document.getElementById('test-sound').addEventListener('click', function () { say(soChime.playDone(opts())); });
  document.getElementById('test-fail').addEventListener('click', function () { say(soChime.playFailed(opts())); });
})();
</script>"""


def settings_body(o, field_html):
    """field_html(name) gives the input for one option."""
    return f"""
<form method="post" action="/save-settings">
<div class="grid">
  <section class="card"><h2><span>🏃</span>Run behaviour</h2>
    {field_html("apply_best")}
    <p class="hint">Off by default. When on, a finished single-coin run writes its best EMAs and fib levels into the
    fixed fields on the Optimize page, so the next run starts from them.</p>
  </section>
  <section class="card"><h2><span>🔔</span>Notifications</h2>
    {field_html("sound")}
    <label class="field">Volume <span id="vol-out"></span>
      <input class="range" type="range" name="volume" min="0" max="1" step="0.05" value="{o['volume']}"></label>
    {field_html("repeat")}
    <p class="hint">How many times the two-note ding rings. Raise it if you step away.</p>
    <div class="card-actions">
      <button class="b-all block" type="button" id="test-sound">🔊 Test sound</button>
      <button class="b-stop block" type="button" id="test-fail">🔉 Test the failed sound</button>
    </div>
    <p class="hint" id="sound-status"></p>
  </section>
  <section class="card"><h2><span>📖</span>How it reads results</h2>
    <p class="hint">Every number comes from the Python strategy, which replays the same signal rules and trade
    tracker as the TradingView script on Bybit's public candles. It matched TradingView exactly on four coins and
    timeframes. Nothing is read from a chart, so there is no step delay or settle time to tune.</p>
  </section>
</div>
<div class="save-row"><button class="b-save" type="submit">💾 Save settings</button></div>
</form>
{SETTINGS_JS}
"""


# ---- Reports -------------------------------------------------------------------------------

def _best_text(s):
    b = s.get("best")
    if not b or b.get("score") is None:
        return "—"
    key = s.get("rank_by") or "win_rate"
    v = b["score"]
    if key == "win_rate":
        return f"{v * 100:.2f}%"
    return f"{v:.3f}" if isinstance(v, float) else str(v)


def reports_body():
    items = reports.list_summaries()
    cards = []
    for s in items:
        when = datetime.fromtimestamp((s.get("created_at") or 0) / 1000).strftime("%Y-%m-%d %H:%M")
        mode = "all together" if s.get("mode") == "grid" else "one at a time"
        sub = [f"{s.get('interval')}m", when, f"{s.get('row_count', 0):,} tests", duration_text(s.get("duration_ms")),
               mode + (" + fib" if s.get("fib_search") else "")]
        if s.get("stopped"):
            sub.append("stopped early")
        label = opt.SELECT_LABELS["rank_by"].get(s.get("rank_by"), s.get("rank_by") or "")
        text = html.escape(f"{s.get('symbol')} {' '.join(sub)} {label}").lower()
        cards.append(
            f'<a class="rcard" href="/report?id={html.escape(s["id"])}" data-text="{text}">'
            f'<div><div class="t">{html.escape(str(s.get("symbol")))}</div>'
            f'<div class="s">{html.escape(" · ".join(sub))}</div></div>'
            f'<div class="r"><span class="s">Best {html.escape(label.lower())}</span><b>{html.escape(_best_text(s))}</b>'
            f'</div></a>')
    body = "".join(cards) or '<p class="empty">No reports yet. Run a coin and its report appears here.</p>'
    return f"""
<section class="card" style="margin-top:18px;">
  <h2><span>📚</span>Run reports</h2>
  <div class="controls">
    <input type="search" id="rsearch" placeholder="Search reports..." size="28">
    <a class="rcard" style="padding:8px 16px;margin:0;" href="/reports-export.json">⬇ Export all</a>
    <form method="post" action="/reports-clear" style="margin:0"
          onsubmit="return confirm('Delete every saved report? This cannot be undone.');">
      <button class="danger" type="submit">🗑 Clear all</button></form>
  </div>
  <p class="hint">Every test of a run is kept here, so you can sort, filter, export and reuse any row.
  The newest {reports.MAX_REPORTS} reports are kept.</p>
  <div id="rlist">{body}</div>
</section>
<script>
document.getElementById('rsearch').addEventListener('input', function (e) {{
  var q = e.target.value.trim().toLowerCase();
  document.querySelectorAll('#rlist .rcard').forEach(function (c) {{
    c.style.display = !q || c.getAttribute('data-text').indexOf(q) >= 0 ? '' : 'none';
  }});
}});
</script>
"""


REPORT_JS = """
<script>
(function () {
  var ID = __ID__, LABELS = __LABELS__, BETTER = __BETTER__, RANK_LABELS = __RANK_LABELS__, PER = 50;
  var S = {rep: null, rows: [], cols: [], key: null, dir: 'desc', filter: '', heat: false, page: 0};
  function el(t, c, x) { var n = document.createElement(t); if (c) { n.className = c; } if (x !== undefined) { n.textContent = x; } return n; }
  function $(id) { return document.getElementById(id); }
  function fmt(k, v) {
    if (v === null || v === undefined) { return '—'; }
    if (k === 'win_rate') { return (v * 100).toFixed(2) + '%'; }
    if (k === 'expectancy_r' || k === 'expectancy_gross') { return Number(v).toFixed(3); }
    return String(v);
  }
  function dur(ms) {
    var s = Math.round(ms / 1000); if (s < 60) { return s + 's'; }
    var m = Math.floor(s / 60); if (m < 60) { return m + 'm ' + (s % 60) + 's'; }
    return Math.floor(m / 60) + 'h ' + (m % 60) + 'm';
  }
  function tile(host, k, v, cls) {
    var t = el('div', 'tile'); t.appendChild(el('span', 'k', k)); t.appendChild(el('span', 'v' + (cls ? ' ' + cls : ''), v)); host.appendChild(t);
  }
  function visibleCols() {
    return S.cols.filter(function (c) { return c === 'stage' || S.rows.some(function (r) { return r[c] !== null && r[c] !== undefined; }); });
  }
  function filtered() {
    var q = S.filter.trim().toLowerCase(), rows = S.rows.slice();
    if (q) { rows = rows.filter(function (r) { return S.cols.map(function (c) { return fmt(c, r[c]); }).join(' ').toLowerCase().indexOf(q) >= 0; }); }
    var dir = S.dir === 'asc' ? 1 : -1, k = S.key;
    rows.sort(function (a, b) {
      var x = a[k], y = b[k], xn = x === null || x === undefined, yn = y === null || y === undefined;
      if (xn && yn) { return 0; } if (xn) { return 1; } if (yn) { return -1; }
      return (x > y ? 1 : x < y ? -1 : 0) * dir;
    });
    return rows;
  }
  function render() {
    var rep = S.rep, cols = visibleCols(), rows = filtered();
    var tiles = $('tiles'); tiles.innerHTML = '';
    var label = RANK_LABELS[rep.rank_by] || rep.rank_by;
    tile(tiles, 'Best ' + label.toLowerCase(), rep.best ? fmt(rep.rank_by, rep.best.score) : '—', 'good');
    var d = rep.dedup, skipped = d && d.removed > 0;
    tile(tiles, 'Tests', skipped ? S.rows.length.toLocaleString() + ' of ' + d.raw.toLocaleString() : String(S.rows.length), skipped ? 'small' : '');
    tile(tiles, 'Duration', dur(rep.duration_ms));
    tile(tiles, 'Coin', rep.symbol + '\\n' + rep.interval + 'm' + (rep.stopped ? ' · stopped early' : ''), 'small');
    var note = [];
    if (rep.mode === 'grid') {
      if (d && d.dedup) { note.push('Checked that the order of the EMA values does not matter, so ' + d.removed.toLocaleString() + ' reordered duplicates were skipped.'); }
      else if (d && d.rejected) { note.push('Ran every mix in full: ' + d.rejected + '.'); }
    }
    $('dedupnote').textContent = note.join(' '); $('dedupnote').style.display = note.length ? '' : 'none';
    var sel = $('sortsel'); sel.innerHTML = '';
    cols.forEach(function (c) { var o = el('option', null, LABELS[c]); o.value = c; sel.appendChild(o); });
    sel.value = S.key; $('sortdir').textContent = S.dir === 'asc' ? '↑' : '↓';
    var pages = Math.max(1, Math.ceil(rows.length / PER)); if (S.page >= pages) { S.page = 0; }
    var start = S.page * PER, pageRows = rows.slice(start, start + PER), ranges = {};
    if (S.heat) {
      cols.forEach(function (c) {
        if (!BETTER[c]) { return; }
        var vals = rows.map(function (r) { return r[c]; }).filter(function (v) { return typeof v === 'number'; });
        if (vals.length) { ranges[c] = {min: Math.min.apply(null, vals), max: Math.max.apply(null, vals), dir: BETTER[c]}; }
      });
    }
    var table = $('rtable'); table.innerHTML = '';
    var hr = el('tr'); hr.appendChild(el('th', null, '#'));
    cols.forEach(function (c) {
      var th = el('th', 'sortable' + (S.key === c ? ' sorted' : ''), LABELS[c]);
      th.addEventListener('click', function () {
        if (S.key === c) { S.dir = S.dir === 'asc' ? 'desc' : 'asc'; } else { S.key = c; S.dir = 'desc'; }
        render();
      });
      hr.appendChild(th);
    });
    hr.appendChild(el('th', null, '')); table.appendChild(hr);
    pageRows.forEach(function (r) {
      var tr = el('tr'); if (rep.best && r._i === rep.best.index) { tr.className = 'best'; }
      tr.appendChild(el('td', null, String(r._i + 1)));
      cols.forEach(function (c) {
        var td = el('td', null, fmt(c, r[c])), g = ranges[c], v = r[c];
        if (g && typeof v === 'number' && g.max !== g.min) {
          var t = (v - g.min) / (g.max - g.min); if (g.dir === 'min') { t = 1 - t; }
          td.style.background = 'rgba(' + Math.round(255 - 210 * t) + ',' + Math.round(70 + 140 * t) + ',' + Math.round(90 + 70 * t) + ',0.22)';
        }
        tr.appendChild(td);
      });
      var td = el('td'), b = el('button', 'use', 'Use'); b.type = 'button';
      b.title = 'Put these EMA and fib values into the fixed fields on the Optimize page';
      b.addEventListener('click', function () { use(r, b); });
      td.appendChild(b); tr.appendChild(td); table.appendChild(tr);
    });
    $('pinfo').textContent = rows.length ? (start + 1) + '-' + Math.min(start + PER, rows.length) + ' of ' + rows.length : 'no rows';
    var pg = $('pbtn'); pg.innerHTML = '';
    var shown = [0, pages - 1, S.page, S.page - 1, S.page + 1], last = -1;
    for (var i = 0; i < pages; i++) {
      if (shown.indexOf(i) < 0) { continue; }
      if (last >= 0 && i - last > 1) { pg.appendChild(el('span', null, '…')); }
      (function (n) {
        var b = el('button', n === S.page ? 'on' : '', String(n + 1)); b.type = 'button';
        b.addEventListener('click', function () { S.page = n; render(); }); pg.appendChild(b);
      })(i);
      last = i;
    }
  }
  function use(r, b) {
    b.textContent = '...';
    var body = new URLSearchParams();
    ['ema1', 'ema2', 'ema3', 'ema4', 'entry', 'sl', 'tp'].forEach(function (k) { body.set(k, r[k]); });
    fetch('/use-row', {method: 'POST', body: body, headers: {'Content-Type': 'application/x-www-form-urlencoded'}})
      .then(function (x) { return x.json(); })
      .then(function (j) { b.textContent = j.ok ? 'Applied' : 'Failed'; if (!j.ok) { $('usemsg').textContent = j.error; } })
      .catch(function () { b.textContent = 'Failed'; })
      .then(function () { setTimeout(function () { b.textContent = 'Use'; }, 1500); });
  }
  function csv() {
    var cols = visibleCols(), esc = function (v) { if (v === null || v === undefined) { return ''; } var s = String(v); return /[",\\r\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
    var lines = [['#'].concat(cols.map(function (c) { return LABELS[c]; })).map(esc).join(',')];
    filtered().forEach(function (r) { lines.push([r._i + 1].concat(cols.map(function (c) { return r[c]; })).map(esc).join(',')); });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([lines.join('\\r\\n')], {type: 'text/csv'}));
    a.download = 'optimizer_' + S.rep.symbol + '_' + S.rep.interval + 'm_' + new Date(S.rep.created_at).toISOString().slice(0, 10) + '.csv';
    a.click();
  }
  fetch('/report-data.json?id=' + ID, {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (rep) {
    S.rep = rep; S.cols = rep.columns;
    S.rows = rep.rows.map(function (arr, i) { var o = {_i: i}; rep.columns.forEach(function (c, j) { o[c] = arr[j]; }); return o; });
    S.key = rep.rank_by; S.dir = rep.rank_dir === 'min' ? 'asc' : 'desc';
    $('rtitle').textContent = rep.symbol + ' · ' + rep.interval + 'm';
    render();
  }).catch(function () { $('rtitle').textContent = 'Could not load this report.'; });
  $('rfilter').addEventListener('input', function (e) { S.filter = e.target.value; S.page = 0; render(); });
  $('sortsel').addEventListener('change', function (e) { S.key = e.target.value; render(); });
  $('sortdir').addEventListener('click', function () { S.dir = S.dir === 'asc' ? 'desc' : 'asc'; render(); });
  $('heat').addEventListener('change', function (e) { S.heat = e.target.checked; render(); });
  $('csvbtn').addEventListener('click', csv);
})();
</script>
"""


def report_detail_body(rep_id):
    labels = {k: v for k, v in reports.COLUMNS}
    js = (REPORT_JS.replace("__ID__", json.dumps(rep_id))
          .replace("__LABELS__", json.dumps(labels))
          .replace("__BETTER__", json.dumps(reports.BETTER))
          .replace("__RANK_LABELS__", json.dumps(opt.SELECT_LABELS["rank_by"])))
    return f"""
<section class="card" style="margin-top:18px;">
  <h2><span>📖</span><span id="rtitle">Report</span></h2>
  <div class="controls">
    <a class="rcard" style="padding:8px 16px;margin:0;" href="/reports">← Back</a>
    <button class="link" type="button" id="csvbtn">⬇ CSV</button>
    <a class="rcard" style="padding:8px 16px;margin:0;"
       href="/report-data.json?id={html.escape(rep_id)}&download=1">⬇ JSON</a>
    <form method="post" action="/report-delete" style="margin:0" onsubmit="return confirm('Delete this report?');">
      <input type="hidden" name="id" value="{html.escape(rep_id)}"><button class="danger" type="submit">🗑 Delete</button></form>
  </div>
  <div class="tiles" id="tiles"></div>
  <p class="hint" id="dedupnote" style="display:none"></p>
  <p class="hint" id="usemsg"></p>
  <div class="controls">
    <input type="search" id="rfilter" placeholder="Filter results..." size="26">
    <select id="sortsel"></select>
    <button class="link" type="button" id="sortdir" title="Toggle sort direction">↓</button>
    <label><input type="checkbox" id="heat"> Heatmap</label>
  </div>
  <div class="table-wrap"><table id="rtable"></table></div>
  <div class="pager"><span id="pinfo"></span><span id="pbtn"></span></div>
</section>
{js}
"""


# ---- Monthly -------------------------------------------------------------------------------

def _count(n):
    return "" if not n else str(n)


def monthly_grid_html(r):
    head = "".join(f"<th>{html.escape(c['label'])}</th>" for c in r["columns"])
    body = []
    for s in r["symbols"]:
        name = html.escape(s.get("short") or s["requested"])
        if s.get("error"):
            body.append(f"<tr><td>{name} (failed)</td>{'<td></td>' * len(r['columns'])}<td></td></tr>")
            continue
        for kind, key in (("WIN", "wins"), ("LOSS", "losses")):
            cells = "".join(f"<td>{_count(m[key])}</td>" for m in s["monthly"])
            body.append(f"<tr><td><b>{name} {kind}</b></td>{cells}<td>{s['totals'][key]}</td></tr>")
    return (f'<div class="table-wrap"><table><tr><th>CRYPTO</th>{head}<th>TOTAL</th></tr>{"".join(body)}</table></div>')


def monthly_notes(r):
    notes = []
    rg = r["range"]
    text = (f"Months from the date range in the options: {monthly.fmt_wall(rg['start_wall'])} → "
            f"{monthly.fmt_wall(rg['end_wall'])} (UTC+7)")
    if rg["clamped"]:
        text += f", trimmed to {monthly.fmt_wall(rg['effective_end_wall'], False)} where the candles end"
    notes.append((text + f". Each trade is filed by its confirmation candle {r['attribution']}.", False))
    ok = [s for s in r["symbols"] if not s.get("error")]
    if ok:
        s = ok[0]
        notes.append((f"Settings in use ({s['short']}, {s['timeframe']}m): EMA {' / '.join(str(v) for v in s['ema'])} · "
                      f"fib {s['fib']['entry']} / {s['fib']['tp']} / {s['fib']['sl']} "
                      f"({'saved best of each coin' if r['source'] == 'saved' else 'fixed values on the Optimize page'}).",
                      False))
    t = r["totals"]
    if t["cancelled"] or t["never_filled"]:
        notes.append((f"Left out: {t['cancelled']} cancelled before filling (TP reached first), "
                      f"{t['never_filled']} confirmed but never filled.", False))
    for s in r["symbols"]:
        if s.get("error"):
            notes.append((f"{s['requested']} failed: {s['error']}", True))
        elif s["outside_range"]:
            notes.append((f"{s['requested']}: {s['outside_range']} executed trades fall outside the date range "
                          f"and are not in the grid.", False))
        c = s.get("check", {})
        if c.get("comparable"):
            if c["match"]:
                notes.append((f"{s['requested']}: wins and losses match the saved result "
                              f"({c['wins']}W / {c['losses']}L).", False))
            else:
                notes.append((f"{s['requested']}: saved result says {c['saved_wins']}W / {c['saved_losses']}L, this "
                              f"report has {c['wins']}W / {c['losses']}L. Newer candles were added since that run.",
                              True))
    return "".join(f'<p class="hint{" danger-text" if bad else ""}">{html.escape(t)}</p>' for t, bad in notes)


RELOAD_JS = """<script>
(function () {
  var t = setInterval(function () {
    fetch('/progress.json', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (d) {
      if (!d.running) { clearInterval(t); location.reload(); }
    });
  }, 2000);
})();
</script>"""


def monthly_body(o, last, running, log_lines, form_symbols, field_html, show_log=None):
    """last: the last built report or None. running: a monthly job is in progress."""
    tiles = ""
    result = ""
    if last:
        t = last["totals"]
        wr = "—" if t["win_rate"] is None else f"{t['win_rate']:.2f}%"
        span = (last["columns"][0]["label"] if len(last["columns"]) == 1
                else f"{last['columns'][0]['label']} – {last['columns'][-1]['label']}")
        tiles = (
            '<div class="tiles">'
            f'<div class="tile"><span class="k">Executed</span><span class="v">{t["executed"]}</span></div>'
            f'<div class="tile"><span class="k">Wins / Losses</span><span class="v">{t["wins"]} / {t["losses"]}</span></div>'
            f'<div class="tile"><span class="k">Win rate</span><span class="v good">{wr}</span></div>'
            f'<div class="tile"><span class="k">Net PnL</span><span class="v">{t["net_pnl"]:.2f} USD</span></div>'
            '</div>')
        result = (
            f'<p class="hint">{t["executed"]} executed trades · {len(last["columns"])} months ({span}) · '
            f'{len(last["symbols"])} coin{"s" if len(last["symbols"]) != 1 else ""}.</p>'
            + tiles + monthly_grid_html(last) + monthly_notes(last)
            + '<div class="card-actions" style="flex-direction:row;">'
              '<a class="rcard" style="margin:0;padding:8px 16px;" href="/monthly.xlsx">⬇ Download .xlsx</a>'
              '<a class="rcard" style="margin:0;padding:8px 16px;" href="/monthly.csv">⬇ Download .csv</a></div>')
    status = ""
    if running or show_log:
        status = f'<pre id="mlog">{html.escape(chr(10).join(log_lines[-12:]))}</pre>'
    return f"""
<section class="card" style="margin-top:18px;">
  <h2><span>📅</span>Monthly trade report</h2>
  <p class="hint">A win and loss grid with one column per month and two rows per coin, as an Excel workbook. The months
  come from the <b>start and end dates</b> on the Optimize page. A trade belongs to the month its
  <b>confirmation candle</b> landed in, not the month it filled or closed in. Confirmed signals whose fib entry was
  never reached are left out. Times are UTC+7.</p>
  <form method="post" action="/monthly-build">
    <label class="field">Coins (comma or line separated)
      <textarea name="symbols" rows="3" spellcheck="false"
        placeholder="SUNUSDT, PAXGUSDT, WAVESUSDT">{html.escape(form_symbols)}</textarea></label>
    <div class="row-form">
      <label class="field">Count the month by
        <select name="attribution"><option value="close">Confirmation candle close</option>
        <option value="open">Confirmation candle open</option></select></label>
      <label class="field">Use these settings
        <select name="source"><option value="saved">Each coin's saved best (EMA and fib)</option>
        <option value="fixed">The fixed values on the Optimize page</option></select></label>
      {field_html("trade_amount")}{field_html("leverage")}
    </div>
    <p class="hint">Only matters for a candle that crosses midnight on the 1st. Trade amount and leverage size each
    trade for the PnL columns. Fees follow the Optimize page.</p>
    <div class="card-actions" style="flex-direction:row;">
      <button class="b-coin" type="submit"{" disabled" if running else ""}>📅 Build report</button>
      <button class="b-stop" type="submit" formaction="/stop"{"" if running else " disabled"}>🛑 Stop</button>
    </div>
  </form>
  {status}
  {result or '<p class="empty">No report yet. Type some coins and press Build report.</p>'}
</section>
{RELOAD_JS if running else ""}
"""
