import io
import unittest
from unittest.mock import patch

import pandas as pd
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from utils import three_strategy_live as live, three_strategy_view as view
from utils.snowball_allocation import portfolio_stats
from utils.three_strategy import Allocation, LEGS, combine


class ThreeStrategyReportTest(unittest.TestCase):
    def setUp(self):
        self.history = pd.DataFrame(
            [[.10, -.02, .06, None, None, None], [-.02, .08, .02, None, None, .004]],
            index=["2026-10", "2026-11"], columns=LEGS, dtype=float,
        )
        self.allocation = Allocation((50, 30, 20), (2, 1, 0, 0))
        self.result = portfolio_stats(combine(self.history, self.allocation.weights()))

    def test_workbook_reconciles_the_screen_and_keeps_unavailable_returns_blank(self):
        from utils.three_strategy_report import build_report

        small_assets = {"2026-11": [("00104K", "=1+1", 1., .004)]}
        with (
            patch.object(live, "kospi_report_assets", return_value={}),
            patch.object(live, "snowball_report_assets", return_value={
                ("meritz", "2026-11"): [("방어 · 재현", "TLT", "TLT", 1., None)],
            }),
        ):
            file = build_report(self.history, self.result, self.allocation, small_assets)
        book = load_workbook(io.BytesIO(file), data_only=True)
        self.assertEqual(book.sheetnames, ["요약", "월별 성과", "전략별 월간", "종목별 월간"])
        monthly = book["월별 성과"]
        self.assertEqual(monthly["A6"].value.strftime("%Y-%m"), "2026-11")
        for row, (month, expected) in enumerate(self.result["ret"].iloc[::-1].items(), 6):
            self.assertAlmostEqual(monthly[f"B{row}"].value, expected)
            self.assertAlmostEqual(sum(monthly.cell(row, col).value for col in (3, 5, 7)), expected)
        self.assertEqual(monthly["I7"].value, .20)
        self.assertEqual(monthly["H6"].value, "=1+1")
        self.assertIn("=1+1", monthly["H6"].comment.text)
        self.assertEqual(monthly["D6"].value, "미확인")
        self.assertIn("TLT (재현)", monthly["F6"].value)
        detail = list(book["전략별 월간"].values)[5:]
        small_missing = next(row for row in detail if row[0].month == 10 and row[1] == "소형주 퀀트")
        self.assertEqual(small_missing[2:6], (.2, None, 0, "이력 없음 · 현금"))
        self.assertFalse(any(row[1] in {"또 연금", "쏘 연금"} for row in detail))
        assets = list(book["종목별 월간"].values)[5:]
        self.assertEqual(next(row for row in assets if row[3] == "TLT")[7:9], (None, None))
        assets = [row for row in assets if row[3] != "TLT"]
        self.assertEqual(assets[0][3:7], ("00104K", "=1+1", 1., .2))
        self.assertAlmostEqual(assets[0][7], .004)
        chart = book["요약"]._charts[0]
        self.assertEqual(chart.series[0].cat.numRef.f, "'월별 성과'!$M$6:$M$7")
        self.assertEqual(monthly["M6"].value.strftime("%Y-%m"), "2026-10")
        self.assertAlmostEqual(monthly["N7"].value, self.result["cum"])

    def test_backtest_section_registers_download_with_the_displayed_snapshot(self):
        positions = live.CurrentHoldings(pd.DataFrame(), pd.DataFrame())
        with (
            patch.object(view, "current_month", return_value="2026-12"),
            patch.object(view, "load_history", return_value=self.history),
            patch.object(view, "current_allocation", return_value=self.allocation),
            patch.object(live, "extend_history", return_value=(self.history, {})),
            patch.object(view, "_read_current", return_value=positions),
            patch.object(live, "kospi_monthly_holdings", return_value=pd.Series(dtype=object)),
            patch.object(view, "build_report", return_value=b"workbook") as builder,
            patch("streamlit.delta_generator.DeltaGenerator.download_button") as download,
        ):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            self.assertFalse(app.exception)
            self.assertEqual(download.call_args.args[0], "종합 엑셀 리포트 다운로드")
            self.assertEqual(download.call_args.kwargs["data"](), b"workbook")
            self.assertTrue(builder.call_args.args[1]["ret"].equals(self.result["ret"]))

    def test_snowball_displays_the_priced_proxy_and_checks_meritz_in_won(self):
        months = ["2026-10", "2026-11"]
        results = pd.DataFrame({
            "hold_month": months, "ret_strategy": [.10, .12], "defensive": [False, True],
            "asset_returns": [(("TQQQ", 1., .1025),), (("TLT", 1., .1225),)],
        })
        pension = results.assign(asset_returns=[(("133690", 1., .1025),), (("411060", 1., .1225),)])
        used = pd.DataFrame({"meritz": [.111, .12], "ddo_pension": [.10, .12]}, index=months)
        with (
            patch.object(live, "snowball_inputs", return_value={"meritz": (), "ddo_pension": ()}),
            patch.object(live, "fx_monthly", return_value=pd.Series([.01, .02], index=pd.PeriodIndex(months, freq="M"))),
            patch.object(live.sb, "run_backtest", return_value=results),
            patch.object(live.sb, "run_backtest_mamtax", return_value=pension),
        ):
            assets = live.snowball_report_assets(used)
        self.assertAlmostEqual(assets["meritz", months[0]][0][-1], 1.1025 * 1.01 - 1)
        self.assertEqual(assets["meritz", months[1]], [("방어 · 재현", "TLT", "TLT", 1., None)])
        self.assertEqual(assets["ddo_pension", months[0]][0][1], "133690")

    def test_kospi_accounts_for_both_baskets_and_filters_mismatched_months(self):
        month = "2026-10"
        other = "2026-11"
        engine = pd.DataFrame({live.KOSPI_ENSEMBLE_COLUMN: [4.5, 1.]}, index=[month, other])
        details = pd.DataFrame({"투자월": [month, other], "invested": [True, False], "방어자산": [None, "금"]})
        trades = pd.DataFrame([[month, "퍼펙트", "005930", "삼성전자", 10.]],
                              columns=["투자월", "전략", "종목코드", "종목명", "수익률(%)"])
        with patch.object(live, "_kospi_backtest", return_value=(engine, pd.Series(dtype=object), trades, details)):
            assets = live.kospi_report_assets(pd.Series({month: .045, other: .02}))
        self.assertEqual(assets, {month: [
            ("퍼펙트 상승", "005930", "삼성전자", .5, .10),
            ("달리는 말", "CASH", "현금", .5, 0.),
        ]})
