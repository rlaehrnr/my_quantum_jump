from datetime import date, datetime

import pandas as pd
import pytest

from update_monthly_readiness import (
    SEOUL,
    archive_ready,
    checked_monthly_prices,
    completed_market_session,
    has_close,
    market_month_end,
    monitored_targets,
)


def test_month_end_uses_local_exchange_holidays_and_year_boundary():
    assert market_month_end("KR", date(2027, 1, 1)) == date(2026, 12, 30)
    assert market_month_end("US", date(2027, 1, 1)) == date(2026, 12, 31)
    assert market_month_end("US", date(2026, 6, 1)) == date(2026, 5, 29)


def test_pool_waits_for_us_winter_close_but_accepts_summer_close():
    with pytest.raises(ValueError, match="장 마감 자료 대기"):
        completed_market_session("US", datetime(2026, 12, 1, 6, 9, tzinfo=SEOUL))
    assert completed_market_session("US", datetime(2026, 12, 1, 6, 10, tzinfo=SEOUL)) == date(2026, 11, 30)
    assert completed_market_session("US", datetime(2026, 10, 1, 5, 10, tzinfo=SEOUL)) == date(2026, 9, 30)


def test_a_month_label_cannot_hide_a_missing_final_close():
    daily = pd.Series([110.0, 120.0], index=pd.to_datetime(["2026-11-27", "2026-12-01"]))
    assert checked_monthly_prices(daily, "2026-11-30") is None
    daily.loc[pd.Timestamp("2026-11-30")] = 115.0
    closed = checked_monthly_prices(daily, "2026-11-30")
    assert closed.to_dict() == {pd.Timestamp("2026-11-30"): 115.0}


def test_archive_requires_the_current_month_and_exchange_close(tmp_path):
    archive = tmp_path / "only_kospi_2026_12.csv"
    archive.write_text("투자월,종목선정일,종목코드\n2026-12,2026-11-27,005930\n", encoding="utf-8")
    assert not archive_ready(archive, date(2026, 12, 1), date(2026, 11, 30))
    archive.write_text("투자월,종목선정일,종목코드\n2026-12,2026-11-30,005930\n", encoding="utf-8")
    assert archive_ready(archive, date(2026, 12, 1), date(2026, 11, 30))


def test_gold_requires_a_valid_close_on_the_exact_day(tmp_path):
    path = tmp_path / "gold.csv"
    path.write_text("날짜,종가\n2026-11-27,100\n2026-11-30,NaN\n2026-12-01,120\n", encoding="utf-8")
    assert not has_close(path, date(2026, 11, 30))
    path.write_text("날짜,종가\n2026-11-30,110\n2026-12-01,120\n", encoding="utf-8")
    assert has_close(path, date(2026, 11, 30))


def test_disabled_usa500_page_does_not_fail_the_visible_signals_check(tmp_path):
    page = tmp_path / "4_🇺🇸_USA500_모멘텀"
    page.touch()
    assert "us-archive" not in monitored_targets(tmp_path)
    page.rename(page.with_suffix(".py"))
    assert "us-archive" in monitored_targets(tmp_path)
