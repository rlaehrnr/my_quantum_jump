import unittest
from datetime import datetime
from unittest.mock import patch

import pandas as pd

import update_daily_kr


class FixedDateTime(datetime):
    @classmethod
    def today(cls):
        return cls(2026, 9, 29, 9, 41)


def listing(valid=True):
    return pd.DataFrame({
        "Code": [f"{n * 10:06d}" for n in range(350)],
        "Name": ["종목"] * 350,
        "MarketId": ["STK"] * 200 + ["KSQ"] * 150,
        "Marcap": [1_000_000 if valid else None] * 350,
        "Close": [100.0 if valid else "-"] * 350,
    })


class LastBusinessDayTests(unittest.TestCase):
    def test_ignores_intraday_krx_cache_even_when_ks11_is_stale(self):
        stale_index = pd.DataFrame(
            {"Volume": [1_000_001]},
            index=pd.to_datetime(["2026-09-17"]),
        )

        def read_cache(url, *args, **kwargs):
            if url.endswith(("/2026-09-29.csv", "/2026-09-28.csv")):
                return listing()
            raise AssertionError(f"예상하지 않은 캐시 조회: {url}")

        with (
            patch.object(update_daily_kr, "datetime", FixedDateTime),
            patch.object(update_daily_kr.fdr, "DataReader", return_value=stale_index),
            patch.object(update_daily_kr.pd, "read_csv", side_effect=read_cache),
        ):
            actual = update_daily_kr.get_last_business_day_kr()

        self.assertEqual("2026-09-28", actual)


    def test_skips_weekend_and_nonempty_invalid_listing(self):
        class Monday(datetime):
            @classmethod
            def today(cls):
                return cls(2026, 12, 21, 18, 43)

        def read_cache(url, *args, **kwargs):
            if url.endswith("/2026-12-21.csv"):
                return listing(False)
            if url.endswith("/2026-12-18.csv"):
                return listing()
            raise AssertionError(f"주말은 조회하지 않아야 함: {url}")

        with (
            patch.object(update_daily_kr, "datetime", Monday),
            patch.object(update_daily_kr.pd, "read_csv", side_effect=read_cache),
        ):
            self.assertEqual("2026-12-18", update_daily_kr.get_last_business_day_kr())

    def test_rejects_invalid_exact_listing_without_falling_back(self):
        with patch.object(update_daily_kr.pd, "read_csv", return_value=listing(False)) as read:
            with self.assertRaises(RuntimeError):
                update_daily_kr.fetch_krx_listing("KOSPI", "2026-12-21")
        self.assertEqual(1, read.call_count)

    def test_preserves_valid_market_listing(self):
        with patch.object(update_daily_kr.pd, "read_csv", return_value=listing()):
            df = update_daily_kr.fetch_krx_listing("KOSPI", "2026-12-18")
        self.assertEqual(200, len(df))
        self.assertTrue(df["Marcap"].gt(0).all())



class ProcessTickerTests(unittest.TestCase):
    def test_ignores_price_rows_after_the_reported_base_date(self):
        history = pd.DataFrame(
            {
                "Close": [100.0, 200.0],
                "Volume": [1_000, 2_000],
            },
            index=pd.to_datetime(["2026-09-28", "2026-09-29"]),
        )
        row = pd.Series(
            {
                "Code": "005930",
                "Name": "삼성전자",
                "시장": "KOSPI",
                "Marcap": 1_000_000,
            }
        )
        dates = {
            "1개월": pd.Timestamp("2026-08-31"),
            "3개월": pd.Timestamp("2026-06-30"),
            "6개월": pd.Timestamp("2026-03-31"),
            "12개월": pd.Timestamp("2025-09-30"),
        }

        with patch.object(update_daily_kr.fdr, "DataReader", return_value=history):
            _, record, trimmed_history = update_daily_kr.process_ticker_kr(
                row,
                pd.Timestamp("2025-09-15"),
                datetime(2026, 9, 29, 9, 41),
                dates,
                "2026-09-28",
            )

        self.assertEqual(100.0, record["종가"])
        self.assertEqual(pd.Timestamp("2026-09-28"), trimmed_history.index[-1])


if __name__ == "__main__":
    unittest.main()
