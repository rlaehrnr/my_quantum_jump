import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from update_snowball_daily import main, update_daily_snapshot
from utils.snowball_daily import read_snapshot


class UpdateSnowballDailyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "daily.csv"
        paths = patch("update_snowball_daily.SNAPSHOTS", {"KR": self.path, "US": self.path})
        paths.start()
        self.addCleanup(paths.stop)
        self.dates = pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-02"])
        self.closes = pd.Series([100., 101., 102.], index=self.dates)

    def update(self, market, now, *fetchers):
        timestamp = pd.Timestamp(now)
        with patch("update_snowball_daily.pd.Timestamp.now", side_effect=timestamp.tz_convert):
            return update_daily_snapshot(market, ["A"], fetchers)

    def test_us_winter_close_is_available_for_month_start_run(self):
        self.assertTrue(self.update("US", "2026-12-03 06:17+09:00", lambda *_: self.closes))
        self.assertEqual(read_snapshot(self.path).index[-1], self.dates[-1])

    def test_kr_does_not_save_session_before_market_close(self):
        self.assertTrue(self.update("KR", "2026-12-02 14:53+09:00", lambda *_: self.closes))
        self.assertEqual(read_snapshot(self.path).index[-1], self.dates[-2])

    def test_stale_primary_is_retried_with_secondary_source(self):
        self.assertTrue(self.update(
            "KR", "2026-12-02 17:21+09:00", lambda *_: self.closes.iloc[:-1], lambda *_: self.closes,
        ))
        self.assertEqual(read_snapshot(self.path).index[-1], self.dates[-1])

    def test_primary_with_hole_in_recent_history_is_retried(self):
        incomplete = self.closes.drop(self.dates[1])
        self.assertTrue(self.update(
            "KR", "2026-12-02 17:21+09:00", lambda *_: incomplete, lambda *_: self.closes,
        ))
        self.assertEqual(read_snapshot(self.path)["A"].tolist(), self.closes.tolist())

    def test_incomplete_source_does_not_remove_a_stored_close(self):
        self.closes.iloc[:-1].to_frame("A").to_csv(self.path, index_label="날짜")
        stored = self.path.read_bytes()
        self.assertFalse(self.update(
            "KR", "2026-12-02 17:21+09:00", lambda *_: self.closes.drop(self.dates[1]),
        ))
        self.assertEqual(self.path.read_bytes(), stored)

    def test_readiness_detects_missing_session_even_when_latest_is_present(self):
        timestamp = pd.Timestamp("2026-12-02 17:21+09:00")
        with (
            patch("update_snowball_daily.pd.Timestamp.now", side_effect=timestamp.tz_convert),
            patch("update_snowball_kr.ALL_TICKERS", ["A"]),
            patch("sys.argv", ["update_snowball_daily.py", "KR"]),
        ):
            self.closes.drop(self.dates[1]).to_frame("A").to_csv(self.path, index_label="날짜")
            self.assertEqual(main(), 1)
            self.closes.to_frame("A").to_csv(self.path, index_label="날짜")
            self.assertEqual(main(), 0)

    def test_waiting_log_reports_the_last_close_the_sources_gave(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertFalse(self.update(
                "KR", "2026-12-02 17:21+09:00", lambda *_: self.closes.iloc[:-1],
            ))
        self.assertIn("공급처가 마지막으로 준 종가 2026-12-01 (1종)", buffer.getvalue())

    def test_stale_sources_preserve_previous_csv_and_report_failure(self):
        self.assertTrue(self.update("KR", "2026-12-01 17:21+09:00", lambda *_: self.closes))
        stored = self.path.read_bytes()
        self.assertFalse(self.update("KR", "2026-12-02 17:21+09:00", lambda *_: self.closes.iloc[:-1]))
        self.assertEqual(self.path.read_bytes(), stored)

    def test_us_early_close_and_holiday_use_the_latest_trading_session(self):
        prices = pd.Series([100., 101., 102.], index=pd.to_datetime([
            "2026-11-25", "2026-11-26", "2026-11-27",
        ]))
        self.assertTrue(self.update("US", "2026-11-26 17:30-05:00", lambda *_: prices))
        self.assertEqual(read_snapshot(self.path).index[-1], prices.index[0])
        self.assertTrue(self.update("US", "2026-11-27 13:15-05:00", lambda *_: prices))
        self.assertEqual(read_snapshot(self.path).index[-1], prices.index[-1])


if __name__ == "__main__":
    unittest.main()
