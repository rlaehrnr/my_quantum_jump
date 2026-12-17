"""기존 스노우볼 로봇에서 호출하는 일봉 스냅샷 수집기."""

import argparse

import pandas as pd
from exchange_calendars import get_calendar

from update_monthly_readiness import MARKETS
from utils.snowball_daily import SNAPSHOTS, read_snapshot


def recent_closed_sessions(market, now):
    """거래소 마감 후 10분이 지난 최근 3거래일."""
    calendar = get_calendar(MARKETS[market])
    local_date = now.tz_convert(calendar.tz).date()
    session = calendar.date_to_session(local_date, direction="previous")
    if now < calendar.session_close(session) + pd.Timedelta(minutes=10):
        session = calendar.previous_session(session)
    return calendar.sessions_window(session, -3)


def missing_session_closes(daily, tickers, session):
    quotes = daily.reindex(index=[session], columns=tickers).iloc[0]
    valid = pd.to_numeric(quotes, errors="coerce").between(0, float("inf"), inclusive="neither")
    return valid.index[~valid].tolist()


def missing_recent_closes(daily, tickers, sessions):
    gaps = {}
    for session in sessions:
        missing = missing_session_closes(daily, tickers, session)
        if missing:
            gaps[session] = missing
    return gaps


def update_daily_snapshot(market, tickers, fetchers):
    try:
        return _write_daily_snapshot(market, tickers, fetchers)
    except (OSError, ValueError) as exc:
        print(f"::warning::{market} 일봉 저장 실패 ({type(exc).__name__})")
        return False


def _write_daily_snapshot(market, tickers, fetchers):
    sessions = recent_closed_sessions(market, pd.Timestamp.now(tz="UTC"))
    cutoff = sessions[-1]
    start = (cutoff.to_period("M") - 1).start_time
    path = SNAPSHOTS[market]
    previous = read_snapshot(path).loc[start:cutoff]
    updated = {}
    # 공급처가 실제로 준 마지막 종가. '아직 게시 전'과 '우리 코드가 못 받음'을
    # 로그에서 구분하려고 남긴다 (2026-12-17 추가).
    published = {}
    for ticker in tickers:
        old = previous[ticker].dropna() if ticker in previous else pd.Series(dtype=float)
        old_recent = sessions.intersection(old.index)
        best_coverage = 0
        for fetch in fetchers:
            try:
                close = fetch(ticker, start.strftime("%Y-%m-%d"))
                if close is None or close.empty:
                    continue
                close = close.loc[start:cutoff].dropna().sort_index()
                close = close[close.between(0, float("inf"), inclusive="neither")]
                if cutoff not in close.index:
                    if not close.empty:
                        published[ticker] = max(published.get(ticker, close.index[-1]), close.index[-1])
                    continue
                if not old.empty and close.index[0] > old.index[0]:
                    continue
                # 수정종가의 기준이 섞이지 않도록 한 공급처의 시계열을 고른다.
                if not old_recent.isin(close.index).all():
                    continue
                coverage = int(sessions.isin(close.index).sum())
                if coverage <= best_coverage:
                    continue
                updated[ticker] = close
                best_coverage = coverage
                if coverage == len(sessions):
                    break
            except Exception as exc:
                print(f"  일봉 {ticker} 수집 실패 ({type(exc).__name__})")

    missing = [ticker for ticker in tickers if ticker not in updated]
    if not updated:
        waiting = missing_recent_closes(previous, tickers, sessions)
        for session, tickers_waiting in waiting.items():
            print(f"::warning::{market} {session.date()} 종가 대기: {', '.join(tickers_waiting)}")
        if published:
            newest = max(published.values())
            print(f"::warning::{market} 공급처가 마지막으로 준 종가 {newest.date()} ({len(published)}종) — 아직 게시 전")
        return not waiting
    data = pd.concat([pd.DataFrame(updated), previous.reindex(columns=missing)], axis=1, sort=False)
    data = data.reindex(columns=tickers).sort_index().dropna(how="all")
    path.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(path, index_label="날짜", date_format="%Y-%m-%d", encoding="utf-8-sig")
    print(f"{market} {cutoff.date()} 일봉 수집: {len(updated)}/{len(tickers)}종")
    return True


def main():
    parser = argparse.ArgumentParser(description="스노우볼 최근 마감 일봉 확인")
    parser.add_argument("market", choices=MARKETS)
    parser.add_argument("--probe", action="store_true", help="누락 시 복구 요청 상태 코드 3 반환")
    args = parser.parse_args()
    market = args.market
    if market == "KR":
        from update_snowball_kr import ALL_TICKERS
    else:
        from update_snowball import ALL_TICKERS

    sessions = recent_closed_sessions(market, pd.Timestamp.now(tz="UTC"))
    missing = missing_recent_closes(read_snapshot(SNAPSHOTS[market]), ALL_TICKERS, sessions)
    if missing:
        annotation = "" if args.probe else "::error::"
        for session, tickers in missing.items():
            print(f"{annotation}{market} {session.date()} 종가 누락: {', '.join(tickers)}")
        return 3 if args.probe else 1
    print(f"{market} {sessions[0].date()}~{sessions[-1].date()} 종가 {len(ALL_TICKERS)}종 확인")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
