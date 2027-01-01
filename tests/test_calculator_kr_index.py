import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from utils import calculator, kr_index


def _index_history(end_date, close, periods=240):
    index = pd.bdate_range(end=end_date, periods=periods)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close,
            "Low": close,
            "Close": close,
            "Volume": 100_000,
            "Change": 0.0,
        },
        index=index,
    )


def _ramp_history(end_date, close, periods=240):
    index = pd.bdate_range(end=end_date, periods=periods)
    closes = np.linspace(close * 0.8, close, periods)
    return pd.DataFrame(
        {
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": 100_000,
            "Change": 0.0,
        },
        index=index,
    )


class LoadKrIndexSourceTests(unittest.TestCase):
    def test_naver_chart_is_tried_first(self):
        expected = _index_history("2026-12-30", 5177.8)
        with patch.object(kr_index, "fetch_naver_index_daily", return_value=expected) as naver, \
             patch.object(kr_index, "fetch_fdr_krx_index_daily") as fdr_fetch, \
             patch.object(kr_index, "fetch_yahoo_index_daily") as yahoo:
            df = kr_index.load_kr_index("KOSPI", "2025-10-06", "2026-12-30")

        self.assertEqual(5177.8, df["Close"].iloc[-1])
        self.assertEqual(1, naver.call_count)
        self.assertEqual(0, fdr_fetch.call_count)
        self.assertEqual(0, yahoo.call_count)

    def test_falls_back_to_fdr_krx_index_when_naver_fails(self):
        expected = _index_history("2026-12-30", 5177.8)
        with patch.object(kr_index, "fetch_naver_index_daily", side_effect=RuntimeError("403")), \
             patch.object(kr_index, "fetch_fdr_krx_index_daily", return_value=expected) as fdr_fetch, \
             patch.object(kr_index, "fetch_yahoo_index_daily") as yahoo:
            df = kr_index.load_kr_index("KOSPI", "2025-10-06", "2026-12-30")

        self.assertEqual(5177.8, df["Close"].iloc[-1])
        self.assertEqual(1, fdr_fetch.call_count)
        self.assertEqual(0, yahoo.call_count)

    def test_falls_back_to_yahoo_when_naver_and_fdr_fail(self):
        expected = _index_history("2026-12-30", 779.11)
        with patch.object(kr_index, "fetch_naver_index_daily", side_effect=RuntimeError("403")), \
             patch.object(kr_index, "fetch_fdr_krx_index_daily", side_effect=RuntimeError("empty")), \
             patch.object(kr_index, "fetch_yahoo_index_daily", return_value=expected) as yahoo:
            df = kr_index.load_kr_index("KOSDAQ", "2025-10-06", "2026-12-30")

        self.assertEqual(779.11, df["Close"].iloc[-1])
        self.assertEqual(1, yahoo.call_count)

    def test_raises_instead_of_returning_empty_when_every_source_fails(self):
        with patch.object(kr_index, "fetch_naver_index_daily", side_effect=RuntimeError("403")), \
             patch.object(kr_index, "fetch_fdr_krx_index_daily", side_effect=RuntimeError("empty")), \
             patch.object(kr_index, "fetch_yahoo_index_daily", side_effect=RuntimeError("timeout")):
            with self.assertRaises(RuntimeError):
                kr_index.load_kr_index("KOSPI", "2025-10-06", "2026-12-30")

    def test_empty_fdr_response_is_rejected(self):
        # fdr의 NAVER: 경로처럼 예외 없이 빈 DataFrame이 오면 실패로 본다.
        with patch("utils.kr_index.fdr.DataReader", return_value=pd.DataFrame()):
            with self.assertRaises(ValueError):
                kr_index.fetch_fdr_krx_index_daily(
                    "KOSPI", pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-30")
                )

    def test_fdr_krx_fetch_uses_the_krx_index_symbol(self):
        with patch("utils.kr_index.fdr.DataReader",
                   return_value=_index_history("2026-12-30", 5177.8)) as reader:
            df = kr_index.fetch_fdr_krx_index_daily(
                "KOSPI", pd.Timestamp("2025-10-06"), pd.Timestamp("2026-12-30")
            )

        reader.assert_called_once_with("KS11", "2025-10-06", "2026-12-30")
        self.assertEqual(
            ["Open", "High", "Low", "Close", "Volume", "Change"], list(df.columns)
        )


class KoreaIndexCacheTests(unittest.TestCase):
    def setUp(self):
        calculator._get_kospi_ma_all_cached.clear()
        calculator._get_kosdaq_ma_all_cached.clear()
        calculator._get_idx_kr_cached.clear()

    def test_kospi_current_price_uses_the_index_history(self):
        with patch.object(calculator, "load_kr_index",
                          return_value=_index_history("2026-09-28", 6889.74)):
            current, mas = calculator.get_kospi_ma_all("2026-09-28")

        self.assertEqual(6889.74, current)
        self.assertEqual(6889.74, mas[4])

    def test_kosdaq_current_price_uses_the_index_history(self):
        with patch.object(calculator, "load_kr_index",
                          return_value=_index_history("2026-09-28", 846.58)):
            current, _ = calculator.get_kosdaq_ma_all("2026-09-28")

        self.assertEqual(846.58, current)

    def test_kospi_failure_is_not_cached_as_zero(self):
        with patch.object(calculator, "load_kr_index", side_effect=RuntimeError("down")):
            self.assertEqual((0, {}), calculator.get_kospi_ma_all("2026-09-28"))
        with patch.object(calculator, "load_kr_index",
                          return_value=_index_history("2026-09-28", 6889.74)):
            current, _ = calculator.get_kospi_ma_all("2026-09-28")

        self.assertEqual(6889.74, current)

    def test_kosdaq_failure_is_not_cached_as_zero(self):
        with patch.object(calculator, "load_kr_index", side_effect=RuntimeError("down")):
            self.assertEqual((0, {}), calculator.get_kosdaq_ma_all("2026-09-28"))
        with patch.object(calculator, "load_kr_index",
                          return_value=_index_history("2026-09-28", 846.58)):
            current, _ = calculator.get_kosdaq_ma_all("2026-09-28")

        self.assertEqual(846.58, current)

    def test_idx_kr_failure_is_not_cached_as_zero(self):
        with patch.object(calculator, "load_kr_index", side_effect=RuntimeError("down")):
            self.assertEqual((0.0, 0.0), calculator.get_idx_kr("2026-09-28"))
        with patch.object(calculator, "load_kr_index",
                          return_value=_ramp_history("2026-09-28", 6889.74)):
            ret_1m, ret_3m = calculator.get_idx_kr("2026-09-28")

        self.assertNotEqual((0.0, 0.0), (ret_1m, ret_3m))


if __name__ == "__main__":
    unittest.main()
