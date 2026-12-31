from pathlib import Path
import unittest


class DashboardIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = Path("dashboard.html").read_text(encoding="utf-8")
        cls.script = cls.html.split("<script>", 1)[1].split("</script>", 1)[0]

    def test_dashboard_has_one_complete_script_block(self):
        self.assertEqual(self.html.count("<script>"), 1)
        self.assertEqual(self.html.count("</script>"), 1)

    def test_workspace_renderers_are_not_duplicated(self):
        for function in (
            "function renderWorkspace(",
            "function renderStrategyCenter(",
            "function renderBacktesting(",
            "function renderBT(",
            "function poll(",
            "function btPoll(",
        ):
            with self.subTest(function=function):
                self.assertEqual(self.script.count(function), 1)

    def test_backtest_run_button_is_connected_to_progress_handler(self):
        self.assertIn("run.id='btrun';", self.script)
        self.assertIn("run=$('btrun')", self.script)

    def test_trendline_chart_sets_timeframe_before_projecting_line(self):
        block = self.script.split("// Automatic trendlines", 1)[1].split("x.lineWidth=1;", 1)[0]
        self.assertRegex(block, r"tfm=TF\[sel\.tf\],start=.*?/tfm")

    def test_usdt_currency_is_not_prefixed_twice(self):
        self.assertIn("cur==='USD'?'$':cur==='USDT'?'':cur+' '", self.script)


if __name__ == "__main__":
    unittest.main()
