import os
import tempfile
import unittest

import apex_strategy
import strategies
import trendlines


def candle(t, o, h, l, c):
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": 1.0}


class ApexPatternTests(unittest.TestCase):
    def setUp(self):
        self.candles = [
            candle(10000, 101.0, 101.2, 98.8, 99.0),
            candle(20000, 99.1, 101.3, 99.75, 101.0),
            candle(30000, 101.0, 102.0, 100.0, 101.5),
        ]

    def test_opposite_similar_closed_pair_sets_direction_from_second_candle(self):
        result = apex_strategy.detect_opposite_similar_pair(self.candles)
        self.assertIsNotNone(result)
        self.assertEqual(result["side"], "long")
        self.assertAlmostEqual(result["similarity"], 0.05, places=2)

    def test_same_colour_pair_is_rejected(self):
        rows = [self.candles[0], candle(20000, 99.0, 102.0, 98.9, 101.0), self.candles[2]]
        self.assertIsNone(apex_strategy.detect_opposite_similar_pair(rows))

    def test_body_size_outside_tolerance_is_rejected(self):
        rows = [self.candles[0], candle(20000, 99.0, 101.0, 98.9, 100.0), self.candles[2]]
        self.assertIsNone(apex_strategy.detect_opposite_similar_pair(rows))

    def test_setup_requires_confirmed_three_touch_support_and_wick_rejection(self):
        line = {
            "kind": "support", "confirmed": True, "touches": 3,
            "t1": 5000, "p1": 99.0, "t2": 15000, "p2": 99.5,
            "tolerance": 0.2,
        }
        result = apex_strategy.detect_setup(self.candles, [line])
        self.assertIsNotNone(result)
        self.assertEqual(result["side"], "long")
        self.assertEqual(result["trendline_touches"], 3)
        self.assertAlmostEqual(result["stop"], 99.75 - 101.0 * 0.0003, places=6)

    def test_setup_rejects_unconfirmed_wrong_side_or_future_trendline(self):
        support = {
            "kind": "support", "confirmed": True, "touches": 3,
            "t1": 5000, "p1": 99.0, "t2": 15000, "p2": 99.5,
            "tolerance": 0.2,
        }
        self.assertIsNone(apex_strategy.detect_setup(self.candles, [{**support, "confirmed": False}]))
        self.assertIsNone(apex_strategy.detect_setup(self.candles, [{**support, "touches": 2}]))
        self.assertIsNone(apex_strategy.detect_setup(self.candles, [{**support, "t2": 25000}]))
        self.assertIsNone(apex_strategy.detect_setup(self.candles, [{**support, "kind": "resistance"}]))


class TrendlineTests(unittest.TestCase):
    def test_pivot_is_only_confirmed_after_right_hand_candles(self):
        lows = [12, 11, 10, 9, 8, 9, 10, 11, 12]
        rows = [candle(i * 1000, 10, 20, low, 15) for i, low in enumerate(lows)]
        pivots = trendlines._pivots(rows, "support", left=3, right=3)
        self.assertEqual(len(pivots), 1)
        self.assertEqual(pivots[0][0], 4)
        self.assertEqual(pivots[0][2], 8)

    def test_best_line_requires_three_ascending_support_touches(self):
        rows = [candle(i * 1000, 15, 20, 10.5, 20) for i in range(15)]
        rows[3]["l"] = 10.0
        rows[7]["l"] = 11.0
        rows[11]["l"] = 12.0
        pivots = [(3, 3000, 10.0), (7, 7000, 11.0), (11, 11000, 12.0)]
        result = trendlines._best_line(rows, pivots, "support", 0.1)
        self.assertIsNotNone(result)
        self.assertEqual(result["touches"], 3)
        self.assertGreater(result["p2"], result["p1"])

    def test_line_price_uses_millisecond_timestamp_projection(self):
        line = {"t1": 1000, "p1": 10.0, "t2": 3000, "p2": 12.0}
        self.assertAlmostEqual(trendlines.line_price(line, 2000), 11.0)


class StrategySelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_path = strategies.PATH
        strategies.PATH = os.path.join(self.temp.name, "runtime", "strategies.json")

    def tearDown(self):
        strategies.PATH = self.original_path
        self.temp.cleanup()

    def test_default_strategy_is_existing_baseline(self):
        state = strategies.get_state()
        self.assertEqual(state["selected"], "baseline_2r")

    def test_ready_strategy_selection_persists_without_touching_trade_data(self):
        selected = strategies.select_strategy("apex_confluence_2r")
        self.assertEqual(selected, "apex_confluence_2r")
        self.assertEqual(strategies.get_state()["selected"], "apex_confluence_2r")

    def test_planned_strategy_cannot_be_selected(self):
        with self.assertRaises(ValueError):
            strategies.select_strategy("trend_pullback")


if __name__ == "__main__":
    unittest.main()
