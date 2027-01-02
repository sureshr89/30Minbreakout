import unittest
import pandas as pd
from volume_pressure import calculate_three_minute_pressure


class ThreeMinutePressureTests(unittest.TestCase):
    def frame(self, closes, volumes=None, start="2027-01-04 09:12"):
        volumes = volumes or [100] * len(closes)
        idx = pd.date_range(start, periods=len(closes), freq="1min", tz="Asia/Kolkata")
        return pd.DataFrame({
            "open": [c - 0.5 for c in closes], "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes], "close": closes, "volume": volumes,
        }, index=idx)

    def test_tick_rule_equal_close_carries_last_direction(self):
        bars = self.frame([100, 101, 102, 103, 103, 102], [10, 10, 10, 20, 30, 40])
        result = calculate_three_minute_pressure(bars, now="2027-01-04 09:18:00+05:30")
        self.assertEqual(result["buy_volume"], 50)
        self.assertEqual(result["sell_volume"], 40)
        self.assertEqual(result["neutral_volume"], 0)
        self.assertEqual(result["delta"], 10)

    def test_first_candle_without_prior_tick_is_unclassified(self):
        bars = self.frame([100, 101, 100], [10, 20, 30], start="2027-01-04 09:15")
        result = calculate_three_minute_pressure(bars, now="2027-01-04 09:18:00+05:30")
        self.assertEqual(result["buy_volume"], 20)
        self.assertEqual(result["sell_volume"], 30)
        self.assertEqual(result["neutral_volume"], 10)

    def test_missing_minute_fails_closed(self):
        bars = self.frame([100, 101, 102, 103], start="2027-01-04 09:14")
        bars = bars.drop(pd.Timestamp("2027-01-04 09:16", tz="Asia/Kolkata"))
        with self.assertRaisesRegex(RuntimeError, "missing"):
            calculate_three_minute_pressure(bars, now="2027-01-04 09:18:00+05:30")

    def test_incomplete_interval_fails_closed(self):
        bars = self.frame([100, 101, 102], start="2027-01-04 09:15")
        with self.assertRaisesRegex(RuntimeError, "missing"):
            calculate_three_minute_pressure(bars, now="2027-01-04 09:17:30+05:30")


if __name__ == "__main__":
    unittest.main()
