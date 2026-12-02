import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import update_snowball


class DividendObservationSelectionTests(unittest.TestCase):
    def test_uses_fridays_quote_instead_of_the_following_saturday_estimate(self):
        raw = pd.Series(
            [1.06, 1.07, 1.05],
            index=pd.to_datetime(["2026-09-30", "2026-10-30", "2026-10-31"]),
        )

        actual = update_snowball.select_dividend_monthly_observations(
            raw, pd.Timestamp("2026-10-31")
        )

        self.assertEqual(
            {pd.Period("2026-09", "M"): 1.06, pd.Period("2026-10", "M"): 1.07},
            actual.to_dict(),
        )

    def test_excludes_future_month_estimates_before_their_observation_date(self):
        raw = pd.Series(
            [1.06, 1.05],
            index=pd.to_datetime(["2026-09-30", "2026-10-31"]),
        )

        actual = update_snowball.select_dividend_monthly_observations(
            raw, pd.Timestamp("2026-10-03")
        )

        self.assertEqual({pd.Period("2026-09", "M"): 1.06}, actual.to_dict())

    def test_keeps_a_weekend_month_end_when_no_trade_day_quote_exists(self):
        raw = pd.Series([1.16], index=pd.to_datetime(["2026-02-28"]))

        actual = update_snowball.select_dividend_monthly_observations(
            raw, pd.Timestamp("2026-03-01")
        )

        self.assertEqual({pd.Period("2026-02", "M"): 1.16}, actual.to_dict())

    def test_update_writes_the_selected_current_month_value(self):
        selected = pd.Series({pd.Period("2026-10", "M"): 1.07})
        with tempfile.TemporaryDirectory(dir=".") as directory:
            with (
                patch.object(update_snowball, "MONTHLY_DIR", directory),
                patch.object(update_snowball, "fetch_div_multpl", return_value=selected),
                patch.object(update_snowball, "fetch_div_slickcharts", return_value=None),
                patch("builtins.print"),
            ):
                self.assertTrue(update_snowball.update_dividend())

            written = pd.read_csv(f"{directory}/SP500_DIV.csv", encoding="utf-8-sig")
        self.assertEqual("2026-10-31", written.loc[0, "날짜"])
        self.assertEqual(1.07, written.loc[0, "종가"])

    def test_dqydj_fallback_preserves_existing_yields_and_fills_missing_months(self):
        history = pd.period_range("2025-09", "2026-10", freq="M")
        historical_rows = "".join(
            f"<tr><td>{month.strftime('%m-%Y')}</td><td>7726.69</td><td>$83.09</td>"
            "<td>1.08%</td></tr>"
            for month in history
        )
        html = (
            "<table><thead><tr><th colspan='4'>Data last updated</th></tr>"
            "<tr><th>Month</th><th>Index Average</th>"
            "<th>Dividend/Sh</th><th>Dividend Yield</th></tr></thead>"
            f"<tbody>{historical_rows}</tbody></table>"
        )
        with tempfile.TemporaryDirectory(dir=".") as directory:
            path = Path(directory) / "SP500_DIV.csv"
            path.write_text("날짜,종가\n2026-10-31,1.06\n", encoding="utf-8-sig")
            with (
                patch.object(update_snowball, "MONTHLY_DIR", directory),
                patch.object(update_snowball, "fetch_div_multpl", return_value=None),
                patch.object(update_snowball, "_http_get", return_value=html),
                patch("builtins.print"),
            ):
                self.assertTrue(update_snowball.update_dividend())

            written = pd.read_csv(path, index_col="날짜")["종가"]
        self.assertEqual(1.06, written.loc["2026-10-31"])
        self.assertEqual(1.08, written.loc["2026-09-30"])
        self.assertEqual(len(history), len(written))

    def test_invalid_primary_yield_does_not_overwrite_existing_file(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            path = Path(directory) / "SP500_DIV.csv"
            old = "날짜,종가\n2026-10-31,1.06\n"
            path.write_text(old, encoding="utf-8-sig")
            invalid = pd.Series({pd.Period("2026-10", "M"): 7726.69})
            with (
                patch.object(update_snowball, "MONTHLY_DIR", directory),
                patch.object(update_snowball, "fetch_div_multpl", return_value=invalid),
                patch.object(update_snowball, "fetch_div_dqydj", return_value=None),
                patch.object(update_snowball, "fetch_div_slickcharts", return_value=None),
                patch("builtins.print"),
            ):
                self.assertFalse(update_snowball.update_dividend())

            self.assertEqual(old, path.read_text(encoding="utf-8-sig"))

    def test_slickcharts_reader_extracts_the_dated_yield_after_direct_refusal(self):
        import requests

        page = "# S&P 500 Dividend Yield\n\n## 1.11%\n\nAs of 2026-12-01\n"
        with patch.object(update_snowball, "_http_get", side_effect=[requests.HTTPError(), page]):
            self.assertEqual((date(2026, 12, 1), 1.11), update_snowball.fetch_div_slickcharts())

    def test_slickcharts_current_observation_does_not_fill_the_previous_month(self):
        with (
            tempfile.TemporaryDirectory(dir=".") as directory,
            patch.object(update_snowball, "MONTHLY_DIR", directory),
            patch.object(update_snowball, "fetch_div_multpl", return_value=None),
            patch.object(update_snowball, "fetch_div_dqydj", return_value=None),
            patch.object(update_snowball, "fetch_div_slickcharts", return_value=(date(2026, 12, 1), 1.11)),
        ):
            monthly = Path(directory) / "SP500_DIV.csv"
            history = "날짜,종가\n2026-10-31,1.06\n"
            monthly.write_text(history, encoding="utf-8-sig")
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 12, 2)))
            self.assertEqual(history, monthly.read_text(encoding="utf-8-sig"))
            snapshot = pd.read_csv(Path(directory) / "SP500_DIV_SLICKCHARTS.csv")
            self.assertEqual({"날짜": "2026-12-01", "종가": 1.11}, snapshot.iloc[0].to_dict())

    def test_saved_month_end_is_promoted_and_multpl_replaces_each_covered_month(self):
        with (
            tempfile.TemporaryDirectory(dir=".") as directory,
            patch.object(update_snowball, "MONTHLY_DIR", directory),
            patch.object(update_snowball, "fetch_div_dqydj", return_value=None),
            patch.object(update_snowball, "fetch_div_multpl") as multpl,
            patch.object(update_snowball, "fetch_div_slickcharts") as slickcharts,
        ):
            monthly = Path(directory) / "SP500_DIV.csv"
            monthly.write_text("날짜,종가\n2026-09-30,1.07\n", encoding="utf-8-sig")
            multpl.return_value = None
            slickcharts.return_value = (date(2026, 10, 30), 1.13)
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 10, 31)))
            slickcharts.return_value = (date(2026, 11, 2), 1.12)
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 11, 3)))
            slickcharts.return_value = (date(2026, 11, 30), 1.11)
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 12, 1)))
            snapshot = pd.read_csv(monthly, index_col="날짜")["종가"]
            self.assertEqual(1.13, snapshot.loc["2026-10-31"])
            self.assertEqual(1.11, snapshot.loc["2026-11-30"])

            multpl.return_value = pd.Series({pd.Period("2026-10", "M"): 1.06, pd.Period("2026-11", "M"): 1.08})
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 12, 2)))
            snapshot = pd.read_csv(monthly, index_col="날짜")["종가"]
            self.assertEqual({"2026-11-30": 1.08, "2026-10-31": 1.06, "2026-09-30": 1.07}, snapshot.to_dict())
            self.assertFalse((Path(directory) / "SP500_DIV_SLICKCHARTS.csv").exists())

            # 12월 자료가 아직 없으면 11월까지 복구됐어도 일별 대체값을 받는다.
            slickcharts.return_value = (date(2026, 12, 1), 1.12)
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 12, 2)))
            snapshot = Path(directory) / "SP500_DIV_SLICKCHARTS.csv"
            self.assertEqual(1.12, pd.read_csv(snapshot).loc[0, "종가"])

            multpl.return_value.loc[pd.Period("2026-12", "M")] = 1.09
            self.assertTrue(update_snowball.update_dividend(today=date(2026, 12, 2)))
            self.assertFalse(snapshot.exists())
            self.assertEqual(1.09, pd.read_csv(monthly, index_col="날짜").loc["2026-12-31", "종가"])


if __name__ == "__main__":
    unittest.main()
