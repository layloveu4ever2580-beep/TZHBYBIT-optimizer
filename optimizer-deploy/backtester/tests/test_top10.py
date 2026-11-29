import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import options as opt  # noqa: E402
from src import pipeline  # noqa: E402


def _run(win_rate, ema1, resolved=50):
    row = {"ema1": ema1, "ema2": 2, "ema3": 3, "ema4": 4, "entry": 1.0, "sl": 0.9, "tp": 1.1,
           "resolved": resolved, "wins": 1, "losses": 1, "live": 0,
           "win_rate": win_rate, "expectancy_r": 0.1}
    return {"symbol": "BTCUSDT", "interval": "30", "status": "ok", "ema": {"ema1": ema1},
            "result": {"resolved": resolved, "win_rate": win_rate, "expectancy_r": 0.1,
                       "wins": 1, "losses": 1, "live": 0},
            "top10": [row]}


class Top10PerRun(unittest.TestCase):
    def test_top10_is_the_latest_run_and_best_stays_on_top_level(self):
        o = opt.defaults()
        o["rank_by"], o["min_resolved"] = "win_rate", 1
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "BTCUSDT.json"
            path.write_text(json.dumps(_run(0.8, ema1=10)), encoding="utf-8")
            merged = pipeline._merge_with_previous(path, _run(0.4, ema1=20), o)
        self.assertEqual(merged["result"]["win_rate"], 0.8)     # all-time best kept
        self.assertEqual([t["ema1"] for t in merged["top10"]], [20])  # only the latest run's list


if __name__ == "__main__":
    unittest.main()
