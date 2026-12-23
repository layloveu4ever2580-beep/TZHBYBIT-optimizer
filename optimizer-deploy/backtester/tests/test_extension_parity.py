"""Tests for the features ported from the Chrome extension: goal, search styles, test cap, reports, monthly."""
import io
import math
import random
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import monthly, pipeline, reports, sweep_run, webapp, xlsx  # noqa: E402
from src import options as opt  # noqa: E402
from src.strategy import Bar, Params  # noqa: E402


def wavy_bars(n=3000, start=1_756_684_800_000):
    """A price series that crosses its EMAs, so the strategy produces trades."""
    rnd = random.Random(3)
    bars, price = [], 100.0
    for i in range(n):
        price *= 1 + rnd.gauss(0.0002 * math.sin(i / 400), 0.006)
        o = price
        c = price * (1 + rnd.gauss(0, 0.003))
        h = max(o, c) * (1 + abs(rnd.gauss(0, 0.002)))
        low = min(o, c) * (1 - abs(rnd.gauss(0, 0.002)))
        bars.append(Bar(start + i * 1_800_000, o, h, low, c))
        price = c
    return bars


class Goal(unittest.TestCase):
    ROWS = [{"resolved": 40, "win_rate": 0.6, "losses": 5}, {"resolved": 40, "win_rate": 0.3, "losses": 9},
            {"resolved": 20, "win_rate": 0.1, "losses": 1}]

    def test_lowest_wins_when_goal_is_min(self):
        self.assertEqual(sweep_run.best(self.ROWS, 30, "win_rate", "min")["win_rate"], 0.3)
        self.assertEqual(sweep_run.best(self.ROWS, 30, "losses", "min")["losses"], 5)

    def test_default_goal_is_highest(self):
        self.assertEqual(sweep_run.best(self.ROWS, 30, "win_rate")["win_rate"], 0.6)

    def test_sort_best_first_respects_direction(self):
        self.assertEqual(sweep_run.sort_best_first(self.ROWS, "win_rate", "min")[0]["win_rate"], 0.1)

    def test_new_rank_choices_parse(self):
        f = {n: [str(d)] for n, k, d, _ in opt.FIELDS if k != "bool"}
        f["rank_by"], f["rank_dir"] = ["wins"], ["min"]
        o = opt.parse(f)
        self.assertEqual((o["rank_by"], o["rank_dir"]), ("wins", "min"))


class PartialParse(unittest.TestCase):
    def test_only_named_fields_change(self):
        with tempfile.TemporaryDirectory() as d:
            old = opt.OPTIONS_PATH
            opt.OPTIONS_PATH = Path(d) / "options.json"
            try:
                base = opt.defaults()
                base["symbol"] = "SOLUSDT"
                opt.save(base)
                o = opt.parse({"volume": ["0.2"], "repeat": ["3"]}, opt.SETTINGS_FIELDS)
            finally:
                opt.OPTIONS_PATH = old
        self.assertEqual(o["symbol"], "SOLUSDT")
        self.assertEqual((o["volume"], o["repeat"]), (0.2, 3))
        self.assertFalse(o["sound"])        # a settings checkbox that was not posted is off

    def test_settings_validate(self):
        with self.assertRaises(ValueError):
            opt.parse({"volume": ["2"], "repeat": ["2"]}, opt.SETTINGS_FIELDS)


class AllTogether(unittest.TestCase):
    def cfg(self, order=(1, 2), rng=(10, 14, 2)):
        return {"order": list(order), "ranges": {k: rng for k in (1, 2, 3, 4)},
                "fixed": {1: 5, 2: 6, 3: 7, 4: 9}, "rank_by": "win_rate", "min_resolved": 1}

    def test_reordered_pairs_are_dropped(self):
        combos, raw = sweep_run.grid_plan(self.cfg(), True)
        self.assertEqual(raw, 9)
        self.assertEqual(len(combos), 6)        # C(3 + 2 - 1, 2) unordered pairs
        self.assertEqual(len(sweep_run.grid_plan(self.cfg(), False)[0]), 9)

    def test_estimate_matches_exact_for_small_searches(self):
        self.assertEqual(sweep_run.estimate_unique(self.cfg()), (6, True))

    def test_estimate_for_large_searches_is_flagged_inexact(self):
        n, exact = sweep_run.estimate_unique(self.cfg(rng=(1, 1000, 1)))
        self.assertFalse(exact)
        self.assertEqual(n, math.comb(1000 + 1, 2))

    def test_too_big_to_list_is_refused(self):
        with self.assertRaises(ValueError):
            sweep_run.grid_plan(self.cfg(order=(1, 2, 3), rng=(1, 500, 1)), True)

    def test_dedup_gives_the_same_best_as_the_full_grid(self):
        bars = wavy_bars(1500)
        base = Params(use_session=False, use_dates=False)
        cfg = self.cfg(rng=(8, 14, 3))
        cfg["fixed"] = {1: 5, 2: 6, 3: 60, 4: 90}
        a = sweep_run.sweep_grid(bars, base, cfg, dedup=True)
        b = sweep_run.sweep_grid(bars, base, cfg, dedup=False)
        self.assertTrue(a[3]["dedup"])
        self.assertLess(len(a[2]), len(b[2]))
        self.assertEqual(a[1]["win_rate"], b[1]["win_rate"])

    def test_stats_do_not_depend_on_ema_order(self):
        bars = wavy_bars(1500)
        base = Params(use_session=False, use_dates=False)
        s1 = sweep_run.evaluate(bars, Params(ema1=8, ema2=11, ema3=60, ema4=90, use_session=False, use_dates=False))
        s2 = sweep_run.evaluate(bars, Params(ema1=90, ema2=60, ema3=11, ema4=8, use_session=False, use_dates=False))
        self.assertEqual(s1, s2)
        self.assertIsNotNone(base)

    def test_on_row_sees_every_test(self):
        bars = wavy_bars(800)
        seen = []
        cfg = {"order": [1], "ranges": {1: (5, 9, 2)}, "fixed": {1: 5, 2: 20, 3: 30, 4: 40},
               "rank_by": "win_rate", "min_resolved": 1}
        sweep_run.sweep_chain(bars, Params(use_session=False, use_dates=False), cfg, on_row=seen.append)
        self.assertEqual(len(seen), 3)


class Cap(unittest.TestCase):
    def test_chain_count_is_a_sum_and_grid_count_is_a_product(self):
        o = opt.defaults()
        chain = pipeline.plan_counts(o)
        self.assertEqual(chain["ema_total"], 501 + 401)
        self.assertEqual(chain["adx_total"], 15)
        self.assertEqual(chain["total"], 501 + 401 + 15)
        o["search_mode"], o["dedup"] = "grid", False
        self.assertEqual(pipeline.plan_counts(o)["ema_total"], 501 * 401)
        o["run_adx_search"] = False
        self.assertEqual(pipeline.plan_counts(o)["adx_total"], 0)

    def test_run_above_the_cap_is_refused_with_a_message(self):
        o = opt.defaults()
        o["combo_cap"] = 100
        with self.assertRaises(ValueError) as ctx:
            pipeline.check_plan(o)
        self.assertIn("above the cap of 100", str(ctx.exception))

    def test_run_coin_refuses_before_downloading(self):
        o = opt.defaults()
        o["combo_cap"] = 10
        with self.assertRaises(ValueError):
            pipeline.run_coin("BTCUSDT", o)


class Reports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = reports.REPORTS_DIR
        reports.REPORTS_DIR = Path(self.tmp.name) / "reports"

    def tearDown(self):
        reports.REPORTS_DIR = self.old
        self.tmp.cleanup()

    def rep(self, symbol="AAAUSDT"):
        return {"created_at": 1, "duration_ms": 5, "symbol": symbol, "interval": "30", "rank_by": "win_rate",
                "rank_dir": "max", "mode": "chain", "rows": [["EMA 1"] + [1] * 15]}

    def test_save_list_get_delete(self):
        rid = reports.save(self.rep())
        self.assertEqual([s["id"] for s in reports.list_summaries()], [rid])
        self.assertEqual(reports.get(rid)["symbol"], "AAAUSDT")
        reports.delete(rid)
        self.assertIsNone(reports.get(rid))
        self.assertEqual(reports.list_summaries(), [])

    def test_clear_all_and_newest_first(self):
        a = reports.save(self.rep("AAAUSDT"))
        b = reports.save(self.rep("BBBUSDT"))
        self.assertEqual([s["id"] for s in reports.list_summaries()], [b, a])
        self.assertEqual(reports.clear_all(), 2)
        self.assertEqual(reports.list_summaries(), [])

    def test_only_the_newest_are_kept(self):
        old = reports.MAX_REPORTS
        reports.MAX_REPORTS = 2
        try:
            ids = [reports.save(self.rep(f"C{i}USDT")) for i in range(3)]
        finally:
            reports.MAX_REPORTS = old
        self.assertEqual(len(reports.list_summaries()), 2)
        self.assertIsNone(reports.get(ids[0]))

    def test_bad_ids_cannot_reach_other_files(self):
        self.assertIsNone(reports.get("../options"))
        self.assertFalse(reports.delete("../../x"))

    def test_index_is_rebuilt_when_missing(self):
        rid = reports.save(self.rep())
        reports._index_path().unlink()
        self.assertEqual([s["id"] for s in reports.list_summaries()], [rid])

    def test_report_row_has_every_column(self):
        o = opt.defaults()
        row = {"ema1": 1, "ema2": 2, "ema3": 3, "ema4": 4, "stage": 1, "resolved": 40, "wins": 20, "losses": 20,
               "live": 0, "cancelled": 1, "win_rate": 0.5, "expectancy_r": 0.1, "expectancy_gross": 0.1}
        out = pipeline._report_row(row, o)
        self.assertEqual(len(out), len(reports.COLUMN_KEYS))
        self.assertEqual(out[0], "EMA 1")

    def test_stopped_run_saves_a_partial_report(self):
        o = opt.defaults()
        rows = [{"ema1": 1, "ema2": 2, "ema3": 3, "ema4": 4, "stage": 1, "resolved": 40, "wins": 20,
                 "losses": 20, "live": 0, "cancelled": 0, "win_rate": 0.5, "expectancy_r": 0.0,
                 "expectancy_gross": 0.0}]
        rid = pipeline._save_report("AAAUSDT", o, rows, 0.0, True)
        self.assertTrue(reports.get(rid)["stopped"])


class ApplyBest(unittest.TestCase):
    def test_best_goes_into_the_fixed_fields(self):
        res = {"status": "ok", "ema": {"ema1": 11, "ema2": 22, "ema3": 33, "ema4": 44},
               "fib": {"entry": 0.7, "sl": -1.0, "tp": 3.4}}
        o = pipeline.apply_best_values(opt.defaults(), res)
        self.assertEqual((o["fixed_ema1"], o["ema2"], o["ema3"], o["ema4_during_a"]), (11, 22, 33, 44))
        self.assertEqual((o["fib_entry_start"], o["fib_sl_start"], o["fib_tp_start"]), (0.7, -1.0, 3.4))

    def test_failed_run_changes_nothing(self):
        self.assertEqual(pipeline.apply_best_values(opt.defaults(), {"status": "no EMA set"}), opt.defaults())


class Monthly(unittest.TestCase):
    def setUp(self):
        self.o = opt.defaults()
        self.o.update(session=False, ema2=60, ema3=90, fixed_ema1=10, ema4_during_a=150,
                      date_start="2025-09-02 01:00", date_end="2030-01-01 07:00")
        self.bars = wavy_bars(3000)

    def analyse(self, sym, o, attr, src):
        return monthly.analyse_symbol(sym, o, attr, "fixed", bars=self.bars)

    def test_months_use_utc7_and_first_column_keeps_the_start_instant(self):
        start = monthly.wall(pipeline.hcm_ms("2025-11-14 10:00"))
        end = monthly.wall(pipeline.hcm_ms("2026-01-03 00:00"))
        cols = monthly.month_columns(start, end)
        self.assertEqual([c["label"] for c in cols], ["11/25", "12/25", "01/26"])
        self.assertEqual(cols[0]["start_wall"], start)
        self.assertEqual(cols[0]["end_wall"], cols[1]["start_wall"])

    def test_midnight_on_the_first_belongs_to_the_new_month(self):
        jan1 = monthly.wall(pipeline.hcm_ms("2026-01-01 00:00"))
        self.assertEqual(monthly.month_key(jan1), 2026 * 12)
        self.assertEqual(monthly.month_key(jan1 - 1), 2025 * 12 + 11)

    def test_too_many_months_is_refused(self):
        with self.assertRaises(ValueError):
            monthly.month_columns(0, monthly.wall(pipeline.hcm_ms("2050-01-01 00:00")))

    def test_symbols_are_split_and_deduplicated(self):
        self.assertEqual(monthly.parse_symbols("sunusdt, PAXGUSDT\nsunusdt;ETHUSDT"),
                         ["SUNUSDT", "PAXGUSDT", "ETHUSDT"])

    def test_grid_matches_strategy_totals(self):
        rep = monthly.build_report(["AAAUSDT", "BBBUSDT"], self.o, "close", "fixed", log=lambda m: None,
                                   analyse=self.analyse)
        for s in rep["symbols"]:
            self.assertEqual(sum(m["wins"] for m in s["monthly"]), s["totals"]["wins"])
            self.assertEqual(s["totals"]["wins"] + s["outside_range"], s["tracker"]["wins"])
            self.assertEqual(s["totals"]["losses"], s["tracker"]["losses"])
        self.assertEqual(rep["totals"]["wins"], sum(s["totals"]["wins"] for s in rep["symbols"]))
        self.assertGreater(rep["totals"]["executed"], 0)

    def test_only_executed_trades_are_counted(self):
        rep = monthly.build_report(["AAAUSDT"], self.o, "close", "fixed", log=lambda m: None, analyse=self.analyse)
        self.assertTrue(all(r["outcome"] in ("WIN", "LOSS", "OPEN") for r in rep["symbols"][0]["rows"]))

    def test_a_failed_coin_does_not_stop_the_others(self):
        def analyse(sym, o, attr, src):
            if sym == "BADUSDT":
                raise RuntimeError("no data")
            return self.analyse(sym, o, attr, src)
        rep = monthly.build_report(["AAAUSDT", "BADUSDT"], self.o, "close", "fixed", log=lambda m: None,
                                   analyse=analyse)
        self.assertEqual(rep["symbols"][1]["error"], "no data")
        self.assertGreater(rep["totals"]["executed"], 0)

    def test_nothing_built_is_an_error(self):
        with self.assertRaises(ValueError):
            monthly.build_report(["BADUSDT"], self.o, "close", "saved", log=lambda m: None,
                                 analyse=lambda *a: {"requested": "BADUSDT", "error": "x"})

    def test_workbook_is_a_valid_zip_with_three_sheets_and_sum_formulas(self):
        import json
        rep = monthly.build_report(["AAAUSDT"], self.o, "close", "fixed", log=lambda m: None, analyse=self.analyse)
        rep = json.loads(json.dumps(rep))             # the page reloads it from disk
        data = monthly.to_xlsx(rep)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            names = z.namelist()
            self.assertEqual(sum(n.startswith("xl/worksheets/") for n in names), 3)
            grid = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("<f>SUM(B2:", grid)
        lines = monthly.to_csv(rep).split("\r\n")
        self.assertTrue(lines[0].startswith("CRYPTO,"))
        self.assertEqual(len(lines), 3)               # header, WIN row, LOSS row

    def test_report_survives_a_save_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            old = monthly.LAST_PATH
            monthly.LAST_PATH = Path(d) / "m" / "last.json"
            try:
                rep = monthly.build_report(["AAAUSDT"], self.o, "open", "fixed", log=lambda m: None,
                                           analyse=self.analyse)
                monthly.save_last(rep)
                self.assertEqual(monthly.load_last()["attribution"], "open")
            finally:
                monthly.LAST_PATH = old


class Xlsx(unittest.TestCase):
    def test_column_names(self):
        self.assertEqual([xlsx.col_name(i) for i in (0, 25, 26, 701)], ["A", "Z", "AA", "ZZ"])

    def test_text_is_escaped_and_blanks_are_skipped(self):
        data = xlsx.build([{"name": "A/B", "rows": [["<&>", None, 1.5, {"v": "x"}, {"d": 0}]]}])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            sheet = z.read("xl/worksheets/sheet1.xml").decode()
            book = z.read("xl/workbook.xml").decode()
        self.assertIn("&lt;&amp;&gt;", sheet)
        self.assertNotIn('r="B1"', sheet)
        self.assertIn('name="A-B"', book)


class Pages(unittest.TestCase):
    def test_every_page_renders(self):
        o = opt.defaults()
        for html in (webapp.render(o), webapp.render_reports(o), webapp.render_settings(o),
                     webapp.render_monthly(o)):
            self.assertIn('href="/reports"', html)
            self.assertIn("soChime", html)

    def test_main_page_shows_the_search_style_and_count(self):
        html = webapp.render(opt.defaults())
        self.assertIn('id="combo-count"', html)
        self.assertIn("902 EMA tests + 15 ADX tests = 917 tests", html)

    def test_new_routes_are_listed_as_actions(self):
        for route in ("/save-settings", "/monthly-build", "/use-row", "/quick-test", "/reset"):
            self.assertIn(route, webapp.ACTION_ROUTES)

    def test_stats_text_has_elapsed_and_eta(self):
        st = webapp._progress_stats()
        for key in ("done", "elapsed", "eta", "best", "current"):
            self.assertIn(key, st)


if __name__ == "__main__":
    unittest.main()
