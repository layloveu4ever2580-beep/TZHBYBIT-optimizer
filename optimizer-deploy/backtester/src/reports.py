"""Saved run reports: every test of a run, kept so you can sort, filter, export and reuse them later.

A report is one file, data/reports/<id>.json. data/reports/index.json lists the summaries,
newest first, so the Reports page opens fast. The newest MAX_REPORTS are kept.
"""
import json
import re
import secrets
import time
from pathlib import Path

REPORTS_DIR = Path("data") / "reports"
MAX_REPORTS = 500
ID_RE = re.compile(r"^rep_[a-z0-9]{6,24}$")

# Report row columns. Each row is a list in this order (compact on disk).
COLUMNS = [
    ("stage", "Stage"), ("ema1", "EMA 1"), ("ema2", "EMA 2"), ("ema3", "EMA 3"), ("ema4", "EMA 4"),
    ("entry", "Entry"), ("sl", "Stop"), ("tp", "TP"),
    ("resolved", "Resolved"), ("wins", "Wins"), ("losses", "Losses"), ("live", "Live"),
    ("cancelled", "Cancelled"), ("win_rate", "Win %"), ("expectancy_r", "Expect R"),
    ("expectancy_gross", "Expect R before fees"),
]
COLUMN_KEYS = [k for k, _ in COLUMNS]
# Which way is better in each metric column, for the heatmap.
BETTER = {"win_rate": "max", "expectancy_r": "max", "expectancy_gross": "max", "wins": "max",
          "resolved": "max", "losses": "min", "live": "max", "cancelled": "min"}


def _index_path():
    return REPORTS_DIR / "index.json"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def new_id():
    return "rep_" + format(int(time.time() * 1000), "x") + secrets.token_hex(2)


def is_valid_id(rep_id):
    return bool(ID_RE.match(rep_id or ""))


def _summary(rep):
    return {k: rep.get(k) for k in (
        "id", "created_at", "duration_ms", "symbol", "interval", "rank_by", "rank_dir",
        "stopped", "mode", "fib_search", "best", "row_count")}


def _load_index():
    path = _index_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    # Rebuild from the report files if the index is missing or damaged.
    items = []
    if REPORTS_DIR.exists():
        for p in REPORTS_DIR.glob("rep_*.json"):
            try:
                items.append(_summary(json.loads(p.read_text(encoding="utf-8"))))
            except ValueError:
                continue
    items.sort(key=lambda s: s.get("created_at") or 0, reverse=True)
    return items


def save(rep):
    """Write a report and trim the oldest beyond MAX_REPORTS. rep needs symbol, rows and the like."""
    rep = dict(rep)
    rep["id"] = rep.get("id") or new_id()
    rep["row_count"] = len(rep.get("rows", []))
    rep["columns"] = COLUMN_KEYS
    _write(REPORTS_DIR / f"{rep['id']}.json", rep)
    index = [s for s in _load_index() if s.get("id") != rep["id"]]
    index.insert(0, _summary(rep))
    for old in index[MAX_REPORTS:]:
        (REPORTS_DIR / f"{old['id']}.json").unlink(missing_ok=True)
    _write(_index_path(), index[:MAX_REPORTS])
    return rep["id"]


def list_summaries():
    return _load_index()


def get(rep_id):
    if not is_valid_id(rep_id):
        return None
    path = REPORTS_DIR / f"{rep_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete(rep_id):
    if not is_valid_id(rep_id):
        return False
    (REPORTS_DIR / f"{rep_id}.json").unlink(missing_ok=True)
    index = [s for s in _load_index() if s.get("id") != rep_id]
    _write(_index_path(), index)
    return True


def clear_all():
    count = 0
    if REPORTS_DIR.exists():
        for p in REPORTS_DIR.glob("rep_*.json"):
            p.unlink(missing_ok=True)
            count += 1
    _write(_index_path(), [])
    return count


def export_all():
    """Every report in full, newest first, as one list."""
    out = []
    for s in _load_index():
        rep = get(s["id"])
        if rep:
            out.append(rep)
    return out
