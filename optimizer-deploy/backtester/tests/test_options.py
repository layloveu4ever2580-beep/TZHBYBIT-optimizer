import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import options as opt  # noqa: E402
from src import sweep_run  # noqa: E402


def form(**overrides):
    base = {name: [str(default)] for name, kind, default, _ in opt.FIELDS if kind != "bool"}
    base["fees"] = ["on"]          # checkbox present means on
    base.update({k: [str(v)] for k, v in overrides.items()})
    return base


class Options(unittest.TestCase):
    def test_defaults_parse(self):
        o = opt.parse(form())
        self.assertTrue(o["fees"])
        self.assertFalse(o["session"])    # checkbox missing means off
        self.assertEqual(o["rr"], 2.0)

    def test_missing_checkbox_is_off(self):
        f = form()
        f.pop("fees")
        self.assertFalse(opt.parse(f)["fees"])

    def test_bad_number_is_refused(self):
        with self.assertRaises(ValueError):
            opt.parse(form(rr="abc"))

    def test_sl_step_must_be_negative(self):
        with self.assertRaises(ValueError):
            opt.parse(form(sl_step=0.05))

    def test_select_must_be_known(self):
        with self.assertRaises(ValueError):
            opt.parse(form(rank_by="sharpe"))

    def test_session_must_be_hhmm(self):
        with self.assertRaises(ValueError):
            opt.parse(form(session_start="8am"))


class Grids(unittest.TestCase):
    def test_entry_grid_size(self):
        self.assertEqual(len(sweep_run.grid(0.50, 0.95, 0.01)), 46)

    def test_sl_grid_size_and_ends(self):
        g = sweep_run.grid(-0.50, -2.00, -0.05)
        self.assertEqual(len(g), 31)
        self.assertEqual((g[0], g[-1]), (-0.5, -2.0))

    def test_fib_stage_run_count(self):
        # 46 entries times 31 stops = 1,426 runs per coin in the fib search
        self.assertEqual(len(sweep_run.grid(0.50, 0.95, 0.01)) * len(sweep_run.grid(-0.50, -2.00, -0.05)), 1426)

    def test_best_ranks_by_chosen_key(self):
        rows = [
            {"resolved": 40, "win_rate": 0.6, "expectancy_r": 0.1},
            {"resolved": 40, "win_rate": 0.5, "expectancy_r": 0.4},
        ]
        self.assertEqual(sweep_run.best(rows, 30, "win_rate")["win_rate"], 0.6)
        self.assertEqual(sweep_run.best(rows, 30, "expectancy_r")["expectancy_r"], 0.4)


if __name__ == "__main__":
    unittest.main()
