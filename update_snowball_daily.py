"""기존 스노우볼 로봇에서 호출하는 일봉 스냅샷 수집기."""

import argparse

import pandas as pd
from exchange_calendars import get_calendar

from update_monthly_readiness import MARKETS
from utils.snowball_daily import SNAPSHOTS, read_snapshot


def latest_closed_session(market, now):
    """거래소 마감 후 10분이 지난 가장 최근 거래일."""
    calendar = get_calendar(MARKETS[market])
    local_date = now.tz_convert(calendar.tz).date()
    session = calendar.date_to_session(local_date, direction="previous")
    if now < calendar.session_close(session) + pd.Timedelta(minutes=10):
        session = calendar.previous_session(session)
    return session


def missing_session_closes(daily, tickers, session):
    quotes = daily.reindex(index=[session], columns=tickers).iloc[0]
    valid = pd.to_numeric(quotes, errors="coerce").between(0, float("inf"), inclusive="neither")
    return valid.index[~valid].tolist()


def update_daily_snapshot(market, tickers, fetchers):
    try:
        return _write_daily_snapshot(market, tickers, fetchers)
    except (OSError, ValueError) as exc:
        print(f"::warning::{market} 일봉 저장 실패 ({type(exc).__name__})")
        return False


def _write_daily_snapshot(market, tickers, fetchers):
    cutoff = latest_closed_session(market, pd.Timestamp.now(tz="UTC"))
    start = (cutoff.to_period("M") - 1).start_time
    path = SNAPSHOTS[market]
    previous = read_snapshot(path).loc[start:cutoff]
    updated = {}
    for ticker in tickers:
        for fetch in fetchers:
            try:
                close = fetch(ticker, start.strftime("%Y-%m-%d"))
                if close is None or close.empty:
                    continue
                close = close.loc[start:cutoff].dropna().sort_index()
                close = close[close.between(0, float("inf"), inclusive="neither")]
                if cutoff not in close.index:
                    continue
                old = previous[ticker].dropna() if ticker in previous else pd.Series(dtype=float)
                if not old.empty and close.index[0] > old.index[0]:
                    continue
                updated[ticker] = close
                break
            except Exception as exc:
                print(f"  일봉 {ticker} 수집 실패 ({type(exc).__name__})")

    missing = [ticker for ticker in tickers if ticker not in updated]
    if not updated:
        waiting = missing_session_closes(previous, tickers, cutoff)
        if waiting:
            print(f"::warning::{market} {cutoff.date()} 종가 대기: {', '.join(waiting)}")
        return not waiting
    data = pd.concat([pd.DataFrame(updated), previous.reindex(columns=missing)], axis=1)
    data = data.reindex(columns=tickers).sort_index().dropna(how="all")
    path.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(path, index_label="날짜", date_format="%Y-%m-%d", encoding="utf-8-sig")
    print(f"{market} {cutoff.date()} 일봉 수집: {len(updated)}/{len(tickers)}종")
    return True


def main():
    parser = argparse.ArgumentParser(description="스노우볼 최신 마감 일봉 확인")
    parser.add_argument("market", choices=MARKETS)
    market = parser.parse_args().market
    if market == "KR":
        from update_snowball_kr import ALL_TICKERS
    else:
        from update_snowball import ALL_TICKERS

    session = latest_closed_session(market, pd.Timestamp.now(tz="UTC"))
    missing = missing_session_closes(read_snapshot(SNAPSHOTS[market]), ALL_TICKERS, session)
    if missing:
        print(f"::error::{market} {session.date()} 종가 누락: {', '.join(missing)}")
        return 1
    print(f"{market} {session.date()} 종가 {len(ALL_TICKERS)}종 확인")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
