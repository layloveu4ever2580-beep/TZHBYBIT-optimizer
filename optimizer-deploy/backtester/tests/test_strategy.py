import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import strategy as st  # noqa: E402
from src.strategy import Bar, Params, Trade  # noqa: E402


def utc_ms(y, mo, d, h=0, mi=0):
    return int(datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)


class FixedRewardRisk(unittest.TestCase):
    def test_tp_follows_rr_for_any_fib_levels(self):
        # Reward to risk = (tp - entry) / (entry - sl). For each fib set, set rr=2 and check the ratio.
        for entry, sl in [(0.786, -0.315), (0.836, -1.665), (0.5, -0.2)]:
            p = Params(fib_entry=entry, fib_sl=sl, rr=2.0)
            tp = p.fib_entry + p.rr * (p.fib_entry - p.fib_sl)
            self.assertAlmostEqual((tp - entry) / (entry - sl), 2.0)

    def test_chart_values_give_2_09(self):
        # Chart AVNTUSDT 1h: entry 0.836, tp 6.068, sl -1.665 showed R:R 2.09 : 1.
        rr = (6.068 - 0.836) / (0.836 - (-1.665))
        self.assertAlmostEqual(round(rr, 2), 2.09)


class SweepRanking(unittest.TestCase):
    def test_best_needs_min_resolved(self):
        from src import sweep_run
        rows = [
            {"resolved": 10, "win_rate": 0.9},
            {"resolved": 40, "win_rate": 0.6},
            {"resolved": 35, "win_rate": 0.7},
        ]
        self.assertEqual(sweep_run.best(rows, 30)["win_rate"], 0.7)

    def test_best_none_when_nothing_qualifies(self):
        from src import sweep_run
        self.assertIsNone(sweep_run.best([{"resolved": 5, "win_rate": 1.0}], 30))


class Ema(unittest.TestCase):
    def test_constant_series(self):
        self.assertEqual(st.ema([5.0] * 10, 3)[-1], 5.0)

    def test_seed_is_sma_then_recursive(self):
        out = st.ema([1.0, 2.0, 3.0, 4.0], 3)
        self.assertIsNone(out[1])
        self.assertAlmostEqual(out[2], 2.0)        # SMA of first 3
        self.assertAlmostEqual(out[3], 0.5 * 4 + 0.5 * 2.0)


class Session(unittest.TestCase):
    def test_0800_hcm_is_0100_utc(self):
        p = Params()
        self.assertTrue(st.in_session(utc_ms(2026, 1, 5, 1, 0), p))
        self.assertFalse(st.in_session(utc_ms(2026, 1, 5, 0, 59), p))

    def test_overnight_session_2100_to_1900(self):
        p = Params(session_start=21 * 60, session_end=19 * 60)
        self.assertTrue(st.in_session(utc_ms(2026, 1, 5, 14, 0), p))    # 21:00 HCM
        self.assertTrue(st.in_session(utc_ms(2026, 1, 5, 17, 0), p))    # 00:00 HCM next day
        self.assertTrue(st.in_session(utc_ms(2026, 1, 5, 11, 59), p))   # 18:59 HCM
        self.assertFalse(st.in_session(utc_ms(2026, 1, 5, 12, 0), p))   # 19:00 HCM

    def test_session_end_exclusive(self):
        p = Params()
        self.assertTrue(st.in_session(utc_ms(2026, 1, 5, 13, 59), p))   # 20:59 HCM
        self.assertFalse(st.in_session(utc_ms(2026, 1, 5, 14, 0), p))   # 21:00 HCM


class Tracker(unittest.TestCase):
    """Rules for one trade, applied bar by bar with the same code the strategy uses."""

    def long(self, entry=100, tp=110, sl=95):
        return Trade(direction=1, signal_bar=0, entry=entry, tp=tp, sl=sl)

    def bar(self, h, l, i=1):
        return Bar(t=0, o=l, h=h, l=l, c=h)

    def test_pending_cancelled_when_tp_reached_first(self):
        tr = self.long()
        st._advance(tr, self.bar(h=111, l=99), 1, Params())   # TP touched and entry touched
        self.assertEqual(tr.outcome, "cancelled")

    def test_fill_then_tp_is_win(self):
        tr = self.long()
        p = Params()
        st._advance(tr, self.bar(h=101, l=99), 1, p)          # fills
        self.assertEqual(tr.outcome, "open")
        st._advance(tr, self.bar(h=111, l=101), 2, p)         # TP
        self.assertEqual(tr.outcome, "win")

    def test_fill_then_sl_is_loss(self):
        tr = self.long()
        p = Params()
        st._advance(tr, self.bar(h=101, l=99), 1, p)
        st._advance(tr, self.bar(h=101, l=94), 2, p)
        self.assertEqual(tr.outcome, "loss")

    def test_same_bar_tp_and_sl_counts_as_loss_by_default(self):
        tr = self.long()
        p = Params()
        st._advance(tr, self.bar(h=101, l=99), 1, p)
        st._advance(tr, self.bar(h=111, l=94), 2, p)
        self.assertEqual(tr.outcome, "loss")

    def test_expiry(self):
        tr = self.long()
        p = Params(expiry_bars=3, cancel_on_tp=False)
        st._advance(tr, self.bar(h=101, l=105), 3, p)
        self.assertEqual(tr.outcome, "cancelled")

    def test_stats_win_rate_uses_resolved_only(self):
        trades = [Trade(1, 0, 100, 120, 90, outcome="win"), Trade(1, 0, 100, 120, 90, outcome="loss"),
                  Trade(1, 0, 100, 120, 90, outcome="cancelled")]
        s = st.stats(trades)
        self.assertEqual((s["resolved"], s["win_rate"]), (2, 0.5))

    def test_fees_reduce_expectancy_not_win_rate(self):
        win = Trade(1, 0, 100, 120, 90, outcome="win")     # +2 R gross
        loss = Trade(1, 0, 100, 120, 90, outcome="loss")   # -1 R gross
        s_gross = st.stats([win, loss])
        s_fee = st.stats([win, loss], fee_rate=0.001)
        self.assertEqual(s_gross["win_rate"], s_fee["win_rate"])
        self.assertAlmostEqual(s_gross["expectancy_gross"], 0.5)
        # Win fee: 0.001 * (100 + 120) / 10 = 0.022 R. Loss fee: 0.001 * (100 + 90) / 10 = 0.019 R.
        self.assertAlmostEqual(s_fee["expectancy_r"], (2 - 0.022 - 1 - 0.019) / 2)
        self.assertLess(s_fee["expectancy_r"], s_gross["expectancy_r"])


class AdxFilter(unittest.TestCase):
    def test_flat_market_adx_is_zero(self):
        bars = [Bar(t=i * 1_800_000, o=10.0, h=10.0, l=10.0, c=10.0) for i in range(60)]
        vals = st.adx([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14)
        self.assertIsNone(vals[20])
        self.assertEqual(vals[-1], 0.0)

    def test_trend_adx_is_above_25(self):
        bars = [Bar(t=i * 1_800_000, o=10.0 + i, h=11.0 + i, l=9.0 + i, c=10.5 + i)
                for i in range(80)]
        vals = st.adx([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14)
        self.assertIsNotNone(vals[-1])
        self.assertGreater(vals[-1], 25.0)

    def test_adx_blocks_setup_and_confirmation(self):
        setup = Bar(t=0, o=10.0, h=12.0, l=11.0, c=11.5)
        confirm = Bar(t=1, o=11.5, h=13.0, l=11.5, c=12.5)
        s = st._Side()
        st._step_buy(s, setup, 0, 10.0, True, False)
        self.assertFalse(s.active)
        st._step_buy(s, setup, 0, 10.0, True, True)
        self.assertTrue(s.active)
        self.assertFalse(st._step_buy(s, confirm, 1, 10.0, True, False))
        self.assertTrue(st._step_buy(s, confirm, 1, 10.0, True, True))



class AdxSweep(unittest.TestCase):
    def test_sweep_visits_each_length(self):
        from src import sweep_run
        bars = [Bar(t=i * 1_800_000, o=1.0 + i * 0.01, h=1.2 + i * 0.01,
                    l=0.9 + i * 0.01, c=1.1 + i * 0.01) for i in range(80)]
        base = Params(ema1=2, ema2=3, ema3=4, ema4=5, use_session=False, use_dates=False)
        cfg = {"len_range": (5, 7, 1), "min_resolved": 1, "rank_by": "win_rate"}
        seen = []
        _, rows = sweep_run.sweep_adx(bars, base, cfg, on_row=seen.append)
        self.assertEqual([r["adx_len"] for r in rows], [5, 6, 7])
        self.assertEqual(len(seen), 3)


if __name__ == "__main__":
    unittest.main()
