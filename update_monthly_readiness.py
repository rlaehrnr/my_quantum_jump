"""월초 보유 신호에 쓰이는 운영 파일의 거래일 검사와 누락 수집 재실행."""

import argparse
import csv
from datetime import datetime, timedelta
import json
from math import isfinite
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo


SEOUL = ZoneInfo("Asia/Seoul")
MARKETS = {"KR": "XKRX", "US": "XNYS"}
WORKFLOWS = {
    "kr-archive": "kr_monthly_update.yml",
    "kr-gold": "kr_gold_update.yml",
    "kr-snowball": "snowball_kr_monthly.yml",
    "us-archive": "us_monthly_update.yml",
    "us-snowball": "snowball_monthly_update.yml",
}


def _market_month_end(market, today):
    from exchange_calendars import get_calendar

    end = today.replace(day=1) - timedelta(days=1)
    calendar = get_calendar(MARKETS[market])
    session = calendar.date_to_session(end, direction="previous")
    return session.date(), calendar.session_close(session)


def market_month_end(market, today):
    return _market_month_end(market, today)[0]


def completed_market_session(market, now):
    session, closed = _market_month_end(market, now.astimezone(SEOUL).date())
    if now < closed + timedelta(minutes=10):
        raise ValueError(f"{market}: {session} 장 마감 자료 대기 중")
    return session


def checked_monthly_prices(daily, session):
    """실제 마지막 거래일 종가를 받은 경우에만 해당 월봉을 만든다."""
    if daily is None or daily.empty:
        return None
    closed = daily.sort_index().loc[:session]
    if closed.empty or closed.index[-1].date().isoformat() != session:
        return None
    if not isfinite(closed.iloc[-1]) or closed.iloc[-1] <= 0:
        return None
    return closed.resample("ME").last().dropna()


def archive_ready(path, today, session):
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        return bool(rows) and all(
            row["투자월"] == today.strftime("%Y-%m")
            and row["종목선정일"] == session.isoformat()
            and row["종목코드"]
            for row in rows
        )
    except (OSError, UnicodeError, csv.Error, KeyError):
        return False


def has_close(path, day):
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                if row["날짜"] == day.isoformat():
                    value = float(row["종가"])
                    return isfinite(value) and value > 0
    except (OSError, UnicodeError, csv.Error, KeyError, ValueError, TypeError):
        return False
    return False


def monitored_targets(pages_dir=Path("pages")):
    """Streamlit 메뉴에 공개된 전략의 자료만 월초 마감 검사에 넣는다."""
    usa500_visible = any(pages_dir.glob("4_*USA500*.py"))
    return tuple(target for target in WORKFLOWS if target != "us-archive" or usa500_visible)


def missing_inputs(target, today):
    market = target[:2].upper()
    session = market_month_end(market, today)
    monthly_label = today.replace(day=1) - timedelta(days=1)
    year_month = today.strftime("%Y_%m")
    if target == "kr-archive":
        path = Path("archive_kospi") / f"only_kospi_{year_month}.csv"
        return [] if archive_ready(path, today, session) else [path]
    if target == "us-archive":
        path = Path("archive_usa") / f"only_usa500_{year_month}.csv"
        return [] if archive_ready(path, today, session) else [path]
    if target == "kr-gold":
        path = Path("data/krx_gold_recent.csv")
        return [] if has_close(path, session) else [path]
    if target == "kr-snowball":
        from update_snowball_kr import ALL_TICKERS, MONTHLY_DIR, csv_filename

        paths = [Path(MONTHLY_DIR) / csv_filename(ticker) for ticker in ALL_TICKERS]
    else:
        from update_snowball import ALL_TICKERS, MONTHLY_DIR

        paths = [Path(MONTHLY_DIR) / f"{ticker}_과거_데이터.csv" for ticker in ALL_TICKERS]
    return [path for path in paths if not has_close(path, monthly_label)]


def dispatch_missing(targets):
    failed = False
    for target in targets:
        workflow = WORKFLOWS[target]
        args = ["gh", "run", "list", "--workflow", workflow, "--branch", "main",
                "--limit", "10", "--json", "status"]
        result = subprocess.run(args, capture_output=True, text=True, check=False)
        if result.returncode:
            print(f"::error::{workflow} 실행 상태 조회 실패")
            failed = True
            continue
        if any(run["status"] != "completed" for run in json.loads(result.stdout)):
            print(f"{workflow}: 이미 실행 또는 대기 중")
            continue
        result = subprocess.run(["gh", "workflow", "run", workflow, "--ref", "main"], check=False)
        if result.returncode:
            print(f"::error::{workflow} 재실행 요청 실패")
            failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("session", "check", "retry", "deadline"))
    parser.add_argument("target", nargs="?", choices=(*WORKFLOWS, *MARKETS))
    args = parser.parse_args()
    now = datetime.now(SEOUL)
    today = now.date()
    if args.mode == "session":
        if args.target not in MARKETS:
            parser.error("session 모드에는 KR 또는 US가 필요합니다.")
        print(completed_market_session(args.target, now))
        return 0
    if args.target in MARKETS:
        parser.error("check/retry 모드에는 수집 대상 이름이 필요합니다.")
    if args.mode in {"retry", "deadline"} and args.target is not None:
        parser.error("재실행 모드는 모든 수집 대상을 검사합니다.")

    targets = (args.target,) if args.target else monitored_targets()
    missing = []
    for target in targets:
        paths = missing_inputs(target, today)
        if paths:
            missing.append(target)
            print(f"{target}: 준비 대기 · {', '.join(map(str, paths))}")
        else:
            print(f"{target}: 준비 완료")
    if args.target is None and not has_close(
        Path("data/snowball/monthly/SP500_DIV.csv"), today.replace(day=1) - timedelta(days=1)
    ):
        print("::warning::또 메리츠 S&P 500 전월 배당수익률이 아직 반영되지 않았습니다.")
    if args.mode in {"retry", "deadline"}:
        retry_failed = dispatch_missing(missing)
        if args.mode == "retry":
            return retry_failed
    return int(bool(missing))


if __name__ == "__main__":
    raise SystemExit(main())
