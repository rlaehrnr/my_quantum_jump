import unittest
from unittest.mock import patch

import pandas as pd

from update_snowball import (
    fetch_etf_us_daily, fill_missing_daily, parse_stockanalysis_history,
)


def page(cols, dates, closes, adjusted=None):
    import json
    adjusted = adjusted if adjusted is not None else closes
    values = [dates if col == 't' else adjusted if col == 'a' else closes for col in cols]
    columns = ",".join(f'"{col}"' for col in cols)
    body = json.dumps(values)
    return (
        '<script>{type:"data",data:{data:{cols:[' + columns + '],v:' + body + '}}}</script>'
    )


class StockAnalysisParseTests(unittest.TestCase):
    def test_reads_adjusted_close_column_when_present(self):
        html = page(
            ["t", "o", "h", "l", "c", "a", "v"],
            ["2026-12-23", "2026-12-22", "2026-12-21"],
            [734.44, 728.70, 731.48],
            [734.44, 728.70, 731.48],
        )
        series = parse_stockanalysis_history(html)
        self.assertEqual(series.index[-1], pd.Timestamp("2026-12-23"))
        self.assertAlmostEqual(series.loc[pd.Timestamp("2026-12-22")], 728.70)

    def test_adjusted_column_wins_over_close(self):
        html = page(
            ["t", "o", "h", "l", "c", "a", "v"],
            ["2026-12-21"],
            [700.0],
            [690.0],
        )
        series = parse_stockanalysis_history(html)
        self.assertAlmostEqual(series.loc[pd.Timestamp("2026-12-21")], 690.0)

    def test_uses_close_column_when_adjusted_is_absent(self):
        html = page(
            ["t", "o", "h", "l", "c", "v"],
            ["2026-12-22", "2026-12-21"],
            [329.68, 331.29],
        )
        series = parse_stockanalysis_history(html)
        self.assertAlmostEqual(series.loc[pd.Timestamp("2026-12-22")], 329.68)

    def test_page_without_history_table_returns_none(self):
        self.assertIsNone(parse_stockanalysis_history("<html>no table</html>"))


class FillMissingDailyTests(unittest.TestCase):
    def setUp(self):
        dates = pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-23"])
        self.primary = pd.Series([727.39, 731.48, 734.44], index=dates)

    def test_fills_a_gap_when_neighbouring_values_agree(self):
        alt = pd.Series(
            [727.39, 731.48, 728.70, 734.44],
            index=pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"]),
        )
        merged = fill_missing_daily(self.primary, alt)
        self.assertEqual(len(merged), 4)
        self.assertAlmostEqual(merged.loc[pd.Timestamp("2026-12-22")], 728.70)

    def test_does_not_fill_when_sources_use_a_different_adjustment_basis(self):
        # TIP처럼 배당락 이전 구간이 0.43% 어긋나는 공급처는 받지 않는다.
        alt = (
            pd.Series(
                [724.27, 728.34], index=pd.to_datetime(["2026-12-18", "2026-12-21"])
            )
        )
        gap = pd.Series([725.6], index=pd.to_datetime(["2026-12-22"]))
        alt = pd.concat([alt, gap]).sort_index()
        merged = fill_missing_daily(self.primary, alt)
        self.assertEqual(len(merged), 3)
        self.assertNotIn(pd.Timestamp("2026-12-22"), merged.index)

    def test_keeps_primary_values_untouched(self):
        alt = pd.Series(
            [731.48, 728.70, 734.44],
            index=pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]),
        )
        merged = fill_missing_daily(self.primary, alt)
        self.assertEqual(merged.loc[pd.Timestamp("2026-12-21")], 731.48)
        self.assertEqual(merged.loc[pd.Timestamp("2026-12-23")], 734.44)


class FetchUsDailyTests(unittest.TestCase):
    def setUp(self):
        self.sessions = pd.DatetimeIndex(pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]))
        patcher = patch("update_snowball_daily.recent_closed_sessions", return_value=self.sessions)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_uses_alternative_only_for_the_missing_session(self):
        primary = pd.Series(
            [731.48, 734.44], index=pd.to_datetime(["2026-12-21", "2026-12-23"])
        )
        alt = pd.Series(
            [731.48, 728.70, 734.44],
            index=pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]),
        )
        with (
            patch("update_snowball.fetch_etf_yfinance", return_value=primary),
            patch("update_snowball.fetch_etf_stockanalysis_daily", return_value=alt),
        ):
            series = fetch_etf_us_daily("SPY", "2026-11-01", adjusted=True)
        self.assertEqual(len(series), 3)
        self.assertAlmostEqual(series.loc[pd.Timestamp("2026-12-22")], 728.70)

    def test_skips_alternative_when_recent_sessions_are_complete(self):
        primary = pd.Series(
            [731.48, 728.70, 734.44],
            index=pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]),
        )
        with (
            patch("update_snowball.fetch_etf_yfinance", return_value=primary),
            patch("update_snowball.fetch_etf_stockanalysis_daily") as alt,
        ):
            series = fetch_etf_us_daily("SPY", "2026-11-01", adjusted=True)
        alt.assert_not_called()
        self.assertEqual(len(series), 3)

    def test_falls_back_to_alternative_series_when_primary_fails(self):
        alt = pd.Series(
            [731.48, 728.70, 734.44],
            index=pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]),
        )
        with (
            patch("update_snowball.fetch_etf_yfinance", side_effect=RuntimeError("rate limit")),
            patch("update_snowball.fetch_etf_stockanalysis_daily", return_value=alt),
        ):
            series = fetch_etf_us_daily("SPY", "2026-11-01", adjusted=True)
        self.assertEqual(len(series), 3)
        self.assertAlmostEqual(series.loc[pd.Timestamp("2026-12-22")], 728.70)

    def test_alternative_error_keeps_primary(self):
        primary = pd.Series(
            [731.48, 734.44], index=pd.to_datetime(["2026-12-21", "2026-12-23"])
        )
        with (
            patch("update_snowball.fetch_etf_yfinance", return_value=primary),
            patch("update_snowball.fetch_etf_stockanalysis_daily", side_effect=OSError("blocked")),
        ):
            series = fetch_etf_us_daily("SPY", "2026-11-01", adjusted=True)
        self.assertEqual(len(series), 2)


if __name__ == "__main__":
    unittest.main()
