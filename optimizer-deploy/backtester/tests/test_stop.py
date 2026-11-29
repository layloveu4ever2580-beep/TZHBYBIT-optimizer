import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import options as opt  # noqa: E402
from src import pipeline  # noqa: E402


class Stop(unittest.TestCase):
    def test_tick_raises_once_stop_is_set(self):
        flag = {"stop": False}
        tick = pipeline._offset_tick(0, lambda: flag["stop"])
        tick(1, 10)  # no stop yet, so no error
        flag["stop"] = True
        with self.assertRaises(pipeline.StopRequested):
            tick(2, 10)

    def test_run_coin_stops_before_downloading_when_already_stopped(self):
        o = opt.defaults()
        with self.assertRaises(pipeline.StopRequested):
            pipeline.run_coin("BTCUSDT", o, lambda: True)


if __name__ == "__main__":
    unittest.main()
