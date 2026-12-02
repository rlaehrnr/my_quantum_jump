import json
import unittest

from streamlit.testing.v1 import AppTest


class DailyPerformanceDateTests(unittest.TestCase):
    def test_single_session_displays_the_trading_date_without_year_or_time(self):
        app = AppTest.from_string("""
import pandas as pd

from utils.ui_components import render_daily_performance

performance = pd.DataFrame(
    {"포트 누적": [0.02]},
    index=pd.to_datetime(["2026-12-01 15:30"]),
)
render_daily_performance(performance, "test", {}, date_label="공통 종가일")
""").run()

        self.assertFalse(app.exception)
        table = app.dataframe[0].value
        self.assertEqual(list(table.index), ["12월 1일"])
        self.assertEqual(table.index.name, "공통 종가일")
        figure = json.loads(app.get("plotly_chart")[0].proto.spec)
        self.assertEqual(figure["layout"]["xaxis"]["ticktext"], ["12월 1일"])
        self.assertEqual(figure["data"][0]["customdata"], ["12월 1일"])
        self.assertIn("%{customdata}", figure["data"][0]["hovertemplate"])


if __name__ == "__main__":
    unittest.main()
