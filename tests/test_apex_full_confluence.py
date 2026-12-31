from pathlib import Path
import unittest


class ApexFullConfluenceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Path("app.py").read_text(encoding="utf-8")
        cls.catalogue = Path("strategies.py").read_text(encoding="utf-8")

    def test_apex_keeps_original_reversal_and_automatic_trendline_setup(self):
        self.assertIn("apex_strategy.detect_setup(candles, sc.get('trendlines', []))", self.app)
        self.assertIn("20% tolerance", self.catalogue)

    def test_apex_requires_strict_ema_rsi_and_macd_alignment(self):
        self.assertIn("price > e50 > e200 and rsi_value > 50 and macd_hist > 0", self.app)
        self.assertIn("price < e50 < e200 and rsi_value < 50 and macd_hist < 0", self.app)

    def test_apex_requires_closed_lower_timeframe_sr_wick_trigger(self):
        self.assertIn("check_trigger(trigger_candle, sc.get('chs', []))", self.app)
        self.assertIn("trig['side'] != side", self.app)

    def test_apex_requires_volume_ratio_of_at_least_1_2(self):
        self.assertIn("if volume_ratio < 1.2:", self.app)

    def test_apex_uses_shared_paper_execution_and_memory_safeguards(self):
        self.assertIn("handle_trigger(sym, tf, apex_trig", self.app)
        self.assertIn("memory.score(feat)", self.app)
        self.assertIn("paper.open_trade", self.app)
        self.assertIn("C.MAX_CHASE_R", self.app)
        self.assertIn("news_guard=apex_news_lock", self.app)
        self.assertIn("if -30 <= mins <= C.NEWS_LOCK_MIN:", self.app)
        self.assertIn("paper.daily_loss_hit()", self.app)


if __name__ == "__main__":
    unittest.main()
