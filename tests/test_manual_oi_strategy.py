import unittest
import pandas as pd

from market_cards import calculate_manual_market_breadth
from options_dashboard import analyse_manual_oi_strategy


class ManualBreadthTests(unittest.TestCase):
    def _data(self, price):
        names = ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150"]
        return {name: {"price": price, "today_open": 100, "previous_close": 101} for name in names}

    def test_all_buy(self):
        result = calculate_manual_market_breadth(self._data(102))
        self.assertEqual(result["overall"], "BUY")

    def test_all_sell(self):
        result = calculate_manual_market_breadth(self._data(98))
        self.assertEqual(result["overall"], "SELL")

    def test_mixed_and_missing(self):
        data = self._data(102)
        data["SENSEX"]["price"] = 99
        self.assertEqual(calculate_manual_market_breadth(data)["overall"], "MIXED")
        del data["SENSEX"]
        self.assertEqual(calculate_manual_market_breadth(data)["overall"], "DATA INCOMPLETE")


class ManualOIStrategyTests(unittest.TestCase):
    def sample_chain(self):
        rows = []
        for strike in [22000, 22050, 22100, 22150, 22200, 22250, 22300, 22350, 22400]:
            distance = abs(strike - 22200)
            rows.append({
                "Strike": strike,
                "CE OI": 10000 - abs(strike - 22300) * 2, "CE Prev OI": 9000,
                "CE Vol": 1000, "CE IV": 15, "CE LTP": 180 - (strike - 22200) * 0.2,
                "CE Bid": 179 - (strike - 22200) * 0.2, "CE Ask": 181 - (strike - 22200) * 0.2,
                "CE Bid Qty": 100, "CE Ask Qty": 100,
                "PE OI": 10000 - abs(strike - 22100) * 2, "PE Prev OI": 9000,
                "PE Vol": 1000, "PE IV": 15, "PE LTP": 180 + (strike - 22200) * 0.2,
                "PE Bid": 179 + (strike - 22200) * 0.2, "PE Ask": 181 + (strike - 22200) * 0.2,
                "PE Bid Qty": 100, "PE Ask Qty": 100,
            })
        return pd.DataFrame(rows)

    def test_manual_directions_select_defined_risk_strategy_types(self):
        chain = self.sample_chain()
        expected = {
            "BUY SIDE": "Bull Put Credit Spread",
            "SELL SIDE": "Bear Call Credit Spread",
            "NEUTRAL SIDE": "Iron Condor",
        }
        for direction, strategy in expected.items():
            with self.subTest(direction=direction):
                result = analyse_manual_oi_strategy(chain, 22200, direction, "2099-12-31")
                self.assertEqual(result["status"], "ready")
                self.assertIn(strategy, {item["name"] for item in result["ranked"]})

    def test_breakout_uses_defined_risk_long_straddle(self):
        result = analyse_manual_oi_strategy(self.sample_chain(), 22200, "BREAKOUT", "2099-12-31")
        self.assertEqual(result["status"], "ready")
        self.assertIn("Long Straddle", {item["name"] for item in result["ranked"]})
        self.assertGreater(result["best"]["max_loss"], 0)
        self.assertIsNone(result["best"]["max_profit"])


    def test_restores_three_candidates_in_each_category(self):
        chain = self.sample_chain()
        expected = {
            "BUY SIDE": {"Bull Put Credit Spread", "Buy Call", "Bull Call Debit Spread"},
            "SELL SIDE": {"Bear Call Credit Spread", "Buy Put", "Bear Put Debit Spread"},
            "NEUTRAL SIDE": {"Iron Condor", "Iron Butterfly", "Long Call Butterfly"},
            "BREAKOUT": {"Long Straddle", "Long Strangle", "Call Ratio Backspread"},
        }
        for direction, names in expected.items():
            with self.subTest(direction=direction):
                result = analyse_manual_oi_strategy(chain, 22200, direction, "2099-12-31")
                self.assertEqual(result["status"], "ready")
                self.assertTrue(names.issubset({item["name"] for item in result["ranked"]}))

    def test_missing_liquidity_data_rejects_candidate(self):
        chain = self.sample_chain()
        chain.loc[chain["Strike"] == 22200, "CE Bid Qty"] = None
        result = analyse_manual_oi_strategy(chain, 22200, "BREAKOUT", "2099-12-31")
        self.assertEqual(result["status"], "ready")
        names = {item["name"] for item in result["ranked"]}
        self.assertNotIn("Long Straddle", names)
        self.assertNotIn("Long Call", names)

    def test_missing_iv_does_not_invent_pop(self):
        chain = self.sample_chain()
        chain["CE IV"] = None
        chain["PE IV"] = None
        result = analyse_manual_oi_strategy(chain, 22200, "BUY SIDE", "2099-12-31")
        self.assertEqual(result["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
