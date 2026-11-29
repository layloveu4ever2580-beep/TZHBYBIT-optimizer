import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import options as opt  # noqa: E402
from src import pipeline  # noqa: E402


def row(ema1, win, resolved=40):
    return {"ema1": ema1, "ema2": 550, "ema3": 550, "ema4": 1000, "entry": 0.825, "sl": -1.885, "tp": 6.488,
            "resolved": resolved, "wins": int(resolved * win), "losses": resolved - int(resolved * win),
            "live": 0, "win_rate": win, "expectancy_r": win * 2 - 1}


def result(win, rows, ema1=100):
    return {"symbol": "TESTUSDT", "interval": "30", "status": "ok",
            "ema": {"ema1": ema1, "ema2": 550, "ema3": 550, "ema4": 1000},
            "fib": {"entry": 0.825, "sl": -1.885, "tp": 6.488}, "fib_search": False,
            "result": {"resolved": 40, "wins": int(40 * win), "losses": 40 - int(40 * win), "live": 0,
                       "cancelled": 0, "win_rate": win, "expectancy_r": win * 2 - 1,
                       "expectancy_gross": win * 2 - 1},
            "top10": rows}


class Merge(unittest.TestCase):
    def test_best_result_is_kept_across_tests(self):
        o = opt.defaults()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "TESTUSDT.json"
            first = pipeline._merge_with_previous(path, result(0.6, [row(1, 0.6)], ema1=1), o)
            path.write_text(json.dumps(first), encoding="utf-8")
            second = pipeline._merge_with_previous(path, result(0.5, [row(2, 0.5)], ema1=2), o)
        self.assertEqual(second["ema"]["ema1"], 1)                      # the better earlier run stays on top
        self.assertAlmostEqual(second["result"]["win_rate"], 0.6)
        self.assertEqual(len(second["runs"]), 2)                       # every run is kept as history
        self.assertEqual({t["ema1"] for t in second["top10"]}, {2})     # top 10 is the latest run only

    def test_better_new_run_becomes_top_level(self):
        o = opt.defaults()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "TESTUSDT.json"
            first = pipeline._merge_with_previous(path, result(0.5, [row(1, 0.5)], ema1=1), o)
            path.write_text(json.dumps(first), encoding="utf-8")
            second = pipeline._merge_with_previous(path, result(0.7, [row(2, 0.7)], ema1=2), o)
        self.assertEqual(second["ema"]["ema1"], 2)
        self.assertEqual(len(second["runs"]), 2)


if __name__ == "__main__":
    unittest.main()
