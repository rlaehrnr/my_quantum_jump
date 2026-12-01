import unittest
from unittest.mock import Mock, patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from utils import momentum_daily, three_strategy_live as live, three_strategy_store as store, three_strategy_view as view
from utils.three_strategy import LEGS, SNOW


class ThreeStrategyHomeTests(unittest.TestCase):
    def test_daily_mix_uses_common_closes_and_previous_displayed_close(self):
        dates = pd.to_datetime(["2026-11-02", "2026-11-03", "2026-11-04"])
        curves = {
            "kospi": pd.Series([.10, .20, .30], index=dates),
            "small": pd.Series([.05, .15], index=dates[[0, 2]]),
        }
        result = live.combine_daily(curves, {"kospi": 3, "snowball": 0, "small": 1})
        self.assertEqual(result.index.tolist(), dates[[0, 2]].tolist())
        self.assertAlmostEqual(result["포트 일간"].iloc[1], 1.2625 / 1.0875 - 1)
        self.assertTrue(live.combine_daily(curves, {"kospi": 3, "snowball": 1}).empty)

    def test_smallcap_uses_equal_weights_for_unique_codes_from_code_only_sheets(self):
        rows = {
            "ddo": [["종목명", "종목코드"], ["예시 우선주", "00104K"], ["예시 보통주", "000002"]],
            "sso": [["종목명", "종목코드"], ["예시 우선주", "00104K"]],
            "mom": [],
        }
        sheet = Mock()
        sheet.worksheet.side_effect = lambda tab: Mock(get_all_values=lambda: rows[tab])
        closes = pd.DataFrame({"00104K": [100, 110, 99], "000002": [300, 300, 330]},
                              index=pd.to_datetime(["2025-10-31", "2025-11-03", "2025-11-04"]))
        store.smallcap_positions.clear()
        self.addCleanup(store.smallcap_positions.clear)
        with (
            patch.object(store, "portfolio_sheet", return_value=sheet),
            patch.object(momentum_daily, "load_holding_closes", return_value=closes),
        ):
            current = live.smallcap_current(pd.Period("2025-11"))
        self.assertEqual(current.holdings["종목코드"].unique().tolist(), ["00104K", "000002"])
        self.assertAlmostEqual(current.performance["포트 누적"].iloc[0], .05)
        self.assertAlmostEqual(current.performance["포트 일간"].iloc[1], 1.045 / 1.05 - 1)

    def test_unread_smallcap_account_keeps_other_holdings_but_blocks_return(self):
        rows = {
            "ddo": [["종목명", "종목코드"], ["예시 우선주", "00104K"]],
            "sso": [["헤더 없이 남은 종목", "000002"]],
            "mom": [["종목명", "종목코드"]],
        }
        sheet = Mock()
        sheet.worksheet.side_effect = lambda tab: Mock(get_all_values=lambda: rows[tab])
        store.smallcap_positions.clear()
        self.addCleanup(store.smallcap_positions.clear)
        with (
            patch.object(store, "portfolio_sheet", return_value=sheet),
            patch.object(momentum_daily, "load_holding_closes") as quotes,
        ):
            current = live.smallcap_current(pd.Period("2026-11"), cash_if_empty=True)
        self.assertEqual(current.holdings["종목코드"].tolist(), ["00104K"])
        self.assertTrue(current.performance.empty)
        self.assertIn("쏘", current.note)
        quotes.assert_not_called()

    def test_combined_month_substitutes_etf_return_at_the_saved_smallcap_weight(self):
        month = pd.Period("2025-11")
        date = pd.Timestamp("2025-11-03")
        holding = live.CurrentHoldings(
            pd.DataFrame([{"종목코드": "000002"}]),
            pd.DataFrame({"포트 누적": [.10]}, index=[date]),
        )
        snow = {"meritz": pd.Series([.02], index=[date])}
        empty = pd.DataFrame(columns=["계좌", "종목명", "종목코드"])
        closes = pd.DataFrame({"488770": [100_000, 100_400]}, index=[pd.Timestamp("2025-10-31"), date])
        with (
            patch.object(view, "current_month", return_value=str(month)),
            patch.object(view, "load_history", side_effect=OSError),
            patch.object(live, "kospi_current", return_value=holding),
            patch.object(live, "snowball_current", return_value=(snow, holding.holdings)),
            patch.object(live, "smallcap_positions", return_value=(empty, [])),
            patch.object(momentum_daily, "load_holding_closes", return_value=closes) as quotes,
        ):
            app = AppTest.from_file("app.py", default_timeout=30)
            app.query_params["ratio"] = "1,1,2,1,0,0,0"
            app.run()
            standalone = live.smallcap_current(month)
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value, "+3.20%")
        self.assertIn("KODEX 머니마켓액티브 누적", app.dataframe[0].value.columns)
        self.assertTrue(standalone.performance.empty)
        quotes.assert_called_once()
        self.assertEqual(quotes.call_args.args[1], ("488770",))

    def test_usd_curve_uses_daily_fx_and_ignores_a_missing_quote(self):
        dates = pd.to_datetime(["2026-10-30", "2026-11-02", "2026-11-03"])
        curve = pd.Series([.1, .2], index=dates[1:])
        fx = pd.Series([1000, 1200], index=dates[[0, 2]])
        converted = live.usd_curve_to_krw(curve, fx, dates[0])
        self.assertEqual(converted.index.tolist(), [dates[2]])
        self.assertAlmostEqual(converted.iloc[0], .44)

    def test_closed_month_rolls_forward_without_an_ledger_row(self):
        history = pd.DataFrame(0., index=["2026-10"], columns=LEGS)
        date = pd.Timestamp("2026-11-30")
        archive = pd.DataFrame({"투자월": ["2026-11", "2026-12"],
                                "종목선정일": ["2026-10-30", date.strftime("%Y-%m-%d")]})
        kospi = pd.DataFrame({live.KOSPI_ENSEMBLE_COLUMN: [2., 999.]},
                             index=["2026-11", "2026-12"])
        backtest = pd.DataFrame({"hold_month": ["2026-11"], "ret_strategy": [.04]})
        sources = dict.fromkeys(SNOW, (pd.DataFrame(), pd.DataFrame()))
        model = pd.Series({"2026-11": .003})
        with (
            patch.object(live, "kospi_records", return_value=archive),
            patch.object(live, "kospi_results", return_value=kospi),
            patch.object(live, "snowball_inputs", return_value=sources),
            patch.object(live, "fx_monthly", return_value=pd.Series([.01], index=pd.PeriodIndex(["2026-11"], freq="M"))),
            patch.object(live, "smallcap_monthly", return_value=(model, live.SMALLCAP_CASH_NAME)) as small,
            patch.multiple(live.sb, run_backtest=Mock(return_value=backtest),
                           run_backtest_pension=Mock(return_value=backtest),
                           run_backtest_mamtax=Mock(return_value=backtest),
                           run_backtest_ssopen=Mock(return_value=backtest)),
        ):
            result, basis = live.extend_history(history, "2026-11")
            self.assertEqual(result.index.tolist(), ["2026-10", "2026-11"])
            self.assertAlmostEqual(result.loc["2026-11", "meritz"], 1.04 * 1.01 - 1)
            self.assertEqual(result.loc["2026-11", "small"], .003)
            self.assertEqual(basis, {"2026-11": live.SMALLCAP_CASH_NAME})
            self.assertEqual(small.call_args.args[1].loc["2026-12"], date)
            history.loc["2026-11", "small"] = -.05
            manual, basis = live.extend_history(history, "2026-11")
            self.assertEqual(manual.loc["2026-11", "small"], -.05)
            self.assertEqual(basis, {})
            small.assert_called_once()

    def test_smallcap_monthly_requires_both_exact_close_dates(self):
        dates = pd.to_datetime(["2026-10-30", "2026-11-30"])
        sessions = pd.Series(dates, index=["2026-11", "2026-12"])
        positions = pd.DataFrame({"종목코드": ["000001", "000001", "00104K"]})
        prices = pd.DataFrame({"000001": [100., 120.], "00104K": [100., 90.]}, index=dates)
        with (
            patch.object(live, "smallcap_positions", return_value=(positions, [])),
            patch.object(live, "load_holding_closes", return_value=prices) as quotes,
        ):
            returns, label = live.smallcap_monthly(["2026-11"], sessions)
            self.assertAlmostEqual(returns.loc["2026-11"], .05)
            self.assertIn("동일 비중", label)
            self.assertEqual(quotes.call_args.args[1], ("000001", "00104K"))
            quotes.return_value = prices.rename(index={dates[1]: pd.Timestamp("2026-11-27")})
            returns, _ = live.smallcap_monthly(["2026-11"], sessions)
            self.assertTrue(returns.empty)

    def test_monthly_fx_fetch_includes_the_last_session_and_excludes_the_next_month(self):
        start, end = pd.Timestamp("2026-10-01"), pd.Timestamp("2026-11-30")
        dates = pd.to_datetime(["2026-10-30", "2026-11-27", "2026-11-30", "2026-12-01"])
        quotes = pd.DataFrame({"Close": [1300., 1340., 1313., 1700.]}, index=dates)
        live.fx_monthly.clear()
        self.addCleanup(live.fx_monthly.clear)
        with patch.object(live.fdr, "DataReader", return_value=quotes) as fetch:
            change = live.fx_monthly(start, end)
        fetch.assert_called_once_with("USD/KRW", start, pd.Timestamp("2026-12-01"))
        self.assertAlmostEqual(change.loc["2026-11"], .01)
        self.assertNotIn(pd.Period("2026-12"), change.index)

    def test_monthly_kospi_holdings_match_the_return_shown_in_the_combination(self):
        months = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
        archive = pd.DataFrame({"투자연도": [2026]})
        output = pd.DataFrame({"투자월": months, live.KOSPI_ENSEMBLE_COLUMN: [2., 3., 1., 0., 4., 5.]})
        details = pd.DataFrame({
            "투자월": months,
            "invested": [True, False, False, False, True, True],
            "방어자산": [None, "금", "인버스", "현금", None, None],
        })
        trades = pd.DataFrame([
            [months[0], "퍼펙트", "삼성전자", "005930"],
            [months[0], "퍼펙트", "SK하이닉스", "000660"],
            [months[0], "달리는말", None, "012340"],
            [months[2], "인버스 방어", "인버스", None],
        ], columns=["투자월", "전략", "종목명", "종목코드"])
        ledger = pd.Series([.02, .03, .01, 0., .04, .08, .12],
                           index=[*months, "2010-01"])
        live._kospi_backtest.clear()
        self.addCleanup(live._kospi_backtest.clear)
        with (
            patch.object(live, "kospi_records", return_value=archive),
            patch.object(live.ca, "run_backtest_k200", return_value=(output, trades, details)),
            patch.object(live.ca, "get_gold_returns", return_value={}),
            patch.object(live.ca, "get_kospi_inverse_returns", return_value={}),
        ):
            holdings = live.kospi_monthly_holdings(ledger)
        self.assertEqual(holdings.loc[months[0]], "공격 · 퍼펙트 상승 삼성전자, SK하이닉스 / 달리는 말 012340")
        self.assertEqual(holdings.loc[months[1]], "방어 · 국내 금")
        self.assertEqual(holdings.loc[months[2]], "방어 · KODEX 인버스 (114800)")
        self.assertEqual(holdings.loc[months[3]], "방어 · 현금")
        self.assertEqual(holdings.loc[months[4]], "공격 · 퍼펙트 상승 현금 / 달리는 말 현금")
        self.assertTrue(pd.isna(holdings.loc[months[5]]))
        self.assertTrue(pd.isna(holdings.loc["2010-01"]))

    def test_default_page_and_strategy_tabs_render_without_sheet_access(self):
        with (
            patch.object(live, "kospi_records", return_value=pd.DataFrame()),
            patch.object(live, "snowball_inputs", return_value={}),
            patch.object(live, "smallcap_positions", side_effect=OSError),
            patch.object(view, "load_history", side_effect=OSError),
        ):
            app = AppTest.from_file("app.py", default_timeout=30).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.title[0].value, "🧩 3전략 조합")
        self.assertEqual([tab.label for tab in app.tabs], ["3전략 조합", "코스피", "스노우볼", "소형주"])
        self.assertEqual([header.value for header in app.tabs[0].get("subheader")][-2:],
                         ["📈 백테스트 성과", "현재 투자비율"])
        self.assertEqual(len(app.tabs[0].get("number_input")), 7)
        self.assertFalse(app.get("popover"))

    def test_returning_to_smallcap_only_loads_the_smallcap_panel(self):
        current = live.CurrentHoldings(pd.DataFrame([{"종목명": "예시"}]), pd.DataFrame())
        with (
            patch.object(live, "smallcap_current", return_value=current),
            patch.object(live, "kospi_current") as kospi,
            patch.object(live, "snowball_current") as snowball,
            patch.object(view, "load_history") as history,
        ):
            app = AppTest.from_file("app.py", default_timeout=30)
            app.query_params["strategy"] = "small"
            app.run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.tabs[-1].get("page_link")), 1)
        self.assertFalse(app.number_input)
        self.assertFalse(app.subheader)
        kospi.assert_not_called()
        snowball.assert_not_called()
        history.assert_not_called()

    def test_saving_ratio_updates_both_current_month_and_backtest(self):
        closes = pd.to_datetime(["2026-11-02", "2026-11-03"])
        result = pd.DataFrame({"포트 일간": [.10, 0], "포트 누적": [.10, .10]}, index=closes)
        holding = live.CurrentHoldings(pd.DataFrame([{"종목명": "예시"}]), result)
        zero = live.CurrentHoldings(holding.holdings, result * 0)
        history = pd.DataFrame(0., index=["2026-09", "2026-10"], columns=LEGS)
        history["kospi"] = [.10, -.01]
        snow = dict.fromkeys(SNOW, zero.performance["포트 누적"])
        with (
            patch.object(view, "current_month", return_value="2026-11"),
            patch.object(view, "load_history", return_value=history),
            patch.object(live, "kospi_current", return_value=holding),
            patch.object(live, "smallcap_current", return_value=zero),
            patch.object(live, "snowball_current", return_value=(snow, holding.holdings)),
            patch.object(live, "kospi_monthly_holdings", return_value=pd.Series({"2026-10": "방어 · 국내 금"})),
        ):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            before = {metric.label: metric.value for metric in app.metric}
            app.number_input[0].set_value(527.0)
            app.number_input[1].set_value(0.0)
            app.number_input[2].set_value(0.0)
            next(button for button in app.button if button.label == "비율 저장").click().run()
        self.assertEqual(len(app.exception), 0)
        after = {metric.label: metric.value for metric in app.metric}
        self.assertEqual(before["코스피200"], "44.0%")
        self.assertEqual(after["코스피200"], "100.0%")
        self.assertNotEqual(before["MDD"], after["MDD"])
        self.assertEqual(after["이번 달 누적"], "+10.00%")
        details = next(item.value for item in app.dataframe if "월말 낙폭" in item.value.columns)
        self.assertEqual(details.loc["2026-10", "코스피200 투자 내역"], "방어 · 국내 금")


if __name__ == "__main__":
    unittest.main()
