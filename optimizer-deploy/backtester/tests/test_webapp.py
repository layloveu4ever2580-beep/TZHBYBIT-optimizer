import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import options as opt  # noqa: E402
from src import webapp  # noqa: E402


class Page(unittest.TestCase):
    def test_every_option_appears_once(self):
        pages_for = [(webapp.render(opt.defaults()), opt.OPTIMIZE_FIELDS),
                     (webapp.render_settings(opt.defaults()), opt.SETTINGS_FIELDS),
                     (webapp.render_monthly(opt.defaults()), opt.MONTHLY_FIELDS)]
        for html, names in pages_for:
            for name in names:
                self.assertEqual(html.count(f'name="{name}"'), 1, name)
        every = {n for n, _, _, _ in opt.FIELDS}
        self.assertEqual(every, set(opt.OPTIMIZE_FIELDS) | set(opt.SETTINGS_FIELDS) | set(opt.MONTHLY_FIELDS))

    def test_every_group_field_exists(self):
        names = {n for n, _, _, _ in opt.FIELDS}
        for _, _, fields in webapp.GROUPS:
            for f in fields:
                self.assertIn(f, names)

    def test_favicon_and_header_files_exist_and_are_linked(self):
        html = webapp.render(opt.defaults())
        self.assertIn('href="/static/my-melody.png"', html)
        self.assertIn('src="/static/hello-kitty.png"', html)
        for name in webapp.STATIC_FILES.values():
            self.assertTrue((webapp.STATIC_DIR / name).exists(), name)

    def test_coin_dropdown_is_alphabetical(self):
        import time
        webapp.SYMBOL_CACHE.update(at=time.time(), symbols=["ZZZUSDT", "AAAUSDT", "MMMUSDT"])
        html = webapp.render(opt.defaults())
        start = html.index('<select name="symbol">')
        block = html[start:html.index("</select>", start)]
        order = [s for s in ("AAAUSDT", "MMMUSDT", "ZZZUSDT") if f">{s}<" in block]
        self.assertEqual(order, ["AAAUSDT", "MMMUSDT", "ZZZUSDT"])
        self.assertLess(block.index("AAAUSDT"), block.index("ZZZUSDT"))
        webapp.SYMBOL_CACHE.update(at=0.0, symbols=[])

    def test_top10_section_without_a_coin(self):
        section = webapp._top10_section(opt.defaults(), None)
        self.assertIn("Top 10", section)
        self.assertIn("Run a coin", section)

    def test_top10_keeps_best_ten_only(self):
        from src import pipeline
        rows = [{"ema1": i, "ema4": 1000, "resolved": 40, "wins": i, "losses": 40 - i, "live": 0,
                 "cancelled": 0, "win_rate": i / 40, "expectancy_r": 0.1} for i in range(1, 25)]
        top = pipeline._top10(rows, opt.defaults(), {1: 0, 2: 0, 3: 0, 4: 0})
        self.assertEqual(len(top), 10)
        self.assertEqual(top[0]["ema1"], 24)
        self.assertEqual(top[-1]["ema1"], 15)

    def test_only_ema4_swept_keeps_ema1_fixed(self):
        from src import sweep_run
        from src.strategy import Bar, Params
        bars = [Bar(t=i * 1_800_000, o=1.0 + i * 0.01, h=1.2 + i * 0.01, l=0.9 + i * 0.01,
                    c=1.1 + i * 0.01) for i in range(120)]
        base = Params(use_session=False, use_dates=False)
        cfg = {"order": [4], "ranges": {4: (5, 8, 1)}, "fixed": {1: 3, 2: 6, 3: 7, 4: 5},
               "rank_by": "win_rate", "min_resolved": 1}
        best_emas, final, rows = sweep_run.sweep_chain(bars, base, cfg)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["ema1"] == 3 for r in rows))
        if best_emas is not None:
            self.assertEqual(best_emas[1], 3)

    def test_no_sweep_runs_once_with_fixed_values(self):
        from src import sweep_run
        from src.strategy import Bar, Params
        bars = [Bar(t=i * 1_800_000, o=1.0, h=1.2, l=0.9, c=1.1) for i in range(30)]
        cfg = {"order": [], "ranges": {}, "fixed": {1: 3, 2: 6, 3: 7, 4: 9},
               "rank_by": "win_rate", "min_resolved": 1}
        best_emas, final, rows = sweep_run.sweep_chain(bars, Params(use_session=False, use_dates=False), cfg)
        self.assertEqual(best_emas, {1: 3, 2: 6, 3: 7, 4: 9})
        self.assertEqual(len(rows), 1)

    def test_leverage_parsed_from_instrument_info(self):
        from src import bybit_data
        fake = {"list": [{"symbol": "ZORAUSDT", "status": "Trading",
                          "leverageFilter": {"minLeverage": "1", "maxLeverage": "25.00", "leverageStep": "0.01"}}]}
        original = bybit_data._get
        bybit_data._get = lambda path, params: fake
        try:
            info = bybit_data.get_max_leverage("ZORAUSDT")
        finally:
            bybit_data._get = original
        self.assertEqual((info["max"], info["min"], info["step"]), (25.0, 1.0, "0.01"))

    def test_leverage_card_shows_verdict(self):
        webapp.LEVERAGE.clear()
        webapp.LEVERAGE.update({"symbol": "ZORAUSDT", "status": "Trading", "max": 25.0, "min": 1.0, "step": "0.01"})
        try:
            card = webapp._leverage_card()
        finally:
            webapp.LEVERAGE.clear()
        self.assertIn("25x", card)
        self.assertIn("meets the 20x minimum", card)

    def test_one_year_rule(self):
        now = 1_795_000_000_000
        day = 86_400_000
        self.assertTrue(webapp.history_verdict(now - 400 * day, now)[1])
        self.assertFalse(webapp.history_verdict(now - 100 * day, now)[1])
        self.assertFalse(webapp.history_verdict(None, now)[1])

    def test_progress_card_hidden_when_idle(self):
        self.assertEqual(webapp._progress_card(), "")

    def test_fib_sweep_reports_every_run(self):
        from src import sweep_run
        from src.strategy import Bar, Params
        bars = [Bar(t=i * 1_800_000, o=1.0 + i * 0.01, h=1.2 + i * 0.01, l=0.9 + i * 0.01,
                    c=1.1 + i * 0.01) for i in range(80)]
        base = Params(ema1=2, ema2=3, ema3=4, ema4=5, use_session=False, use_dates=False)
        cfg = {"entry_range": (0.5, 0.6, 0.05), "sl_range": (-0.5, -0.6, -0.05),
               "rr": 2.0, "min_resolved": 1, "rank_by": "win_rate"}
        calls = []
        sweep_run.sweep_fib(bars, base, cfg, tick=lambda d, t: calls.append((d, t)))
        self.assertEqual(calls[-1], (9, 9))
        self.assertEqual(len(calls), 9)

    def test_run_buttons_post_to_their_routes(self):
        html = webapp.render(opt.defaults())
        for route in ("/run-coin", "/run-all", "/stop"):
            self.assertIn(f'formaction="{route}"', html)



class OneLetterCoin(unittest.TestCase):
    def test_one_letter_coins_are_accepted(self):
        for sym in ("WUSDT", "AVNTUSDT", "1000PEPEUSDT"):
            self.assertTrue(webapp.SYMBOL_RE.match(sym), sym)
        for sym in ("USDT", "wusdt", "W-USDT", "WUSDC"):
            self.assertFalse(webapp.SYMBOL_RE.match(sym), sym)


if __name__ == "__main__":
    unittest.main()
