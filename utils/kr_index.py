"""한국 주요 지수 데이터의 단일 출처.

FinanceDataReader의 축약 티커(KS11·KQ11)는 GitHub 연도별 캐시를 읽는다.
캐시 갱신이 멈추면 앱과 로봇이 모두 오래된 지수를 쓰게 되므로,
날짜별 원시세를 제공하는 Naver 경로를 명시적으로 사용한다.

2027-01-01: fchart.stock.naver.com(sise.nhn)이 GitHub Actions 러너에서 빈 응답을
돌려주어 월간 아카이브·계절성이 실패했다. 일별 시세를 그대로 주는
api.stock.naver.com 차트 API를 먼저 쓰고, 실패하면 기존 FinanceDataReader
경로로 폴백한다.
"""

import pandas as pd
import requests

import FinanceDataReader as fdr


KR_INDEX_SYMBOLS = {
    "KOSPI": "NAVER:KOSPI",
    "KOSDAQ": "NAVER:KOSDAQ",
}

NAVER_INDEX_CHART_URL = "https://api.stock.naver.com/chart/domestic/index/{market}/day"
NAVER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Referer": "https://m.stock.naver.com/",
}
COLUMNS = ["Open", "High", "Low", "Close", "Volume", "Change"]


def _normalize_timestamp(value, default=None):
    if value is None:
        return default
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts.normalize()


def fetch_naver_index_daily(market, start, end):
    """api.stock.naver.com 차트 API에서 지수 일별 시세를 읽는다.

    FinanceDataReader('NAVER:...')와 같은 컬럼(Open/High/Low/Close/Volume/Change),
    DatetimeIndex(name='Date'), 날짜 구간 [start, end] 포함을 맞춘다.
    """
    params = {
        "startDateTime": start.strftime("%Y%m%d") + "0000",
        "endDateTime": end.strftime("%Y%m%d") + "2359",
    }
    response = requests.get(
        NAVER_INDEX_CHART_URL.format(market=market),
        params=params,
        headers=NAVER_HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    rows = response.json()
    if not rows:
        raise ValueError(f"Naver 지수 응답이 비어 있습니다: {market}")

    raw = pd.DataFrame(rows)
    index = pd.to_datetime(raw["localDate"], format="%Y%m%d")
    df = pd.DataFrame(
        {
            "Open": pd.to_numeric(raw["openPrice"], errors="coerce").to_numpy(),
            "High": pd.to_numeric(raw["highPrice"], errors="coerce").to_numpy(),
            "Low": pd.to_numeric(raw["lowPrice"], errors="coerce").to_numpy(),
            "Close": pd.to_numeric(raw["closePrice"], errors="coerce").to_numpy(),
            "Volume": pd.to_numeric(raw["accumulatedTradingVolume"], errors="coerce").to_numpy(),
        },
        index=pd.DatetimeIndex(index, name="Date"),
    )
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df["Change"] = df["Close"].pct_change()
    df = df.loc[(df.index >= start) & (df.index <= end)]
    if df.empty:
        raise ValueError(
            f"Naver 지수 응답에 {start.date()}~{end.date()} 구간이 없습니다: {market}"
        )
    return df[COLUMNS]


def load_kr_index(market, start, end=None):
    """KOSPI 또는 KOSDAQ 일별 지수를 최신 Naver 경로에서 읽는다."""
    market = str(market).upper()
    if market not in KR_INDEX_SYMBOLS:
        raise ValueError(f"지원하지 않는 한국 지수: {market}")

    end_ts = _normalize_timestamp(end, pd.Timestamp.today().normalize())
    try:
        start_ts = _normalize_timestamp(start, pd.Timestamp("1990-01-01"))
        return fetch_naver_index_daily(market, start_ts, end_ts)
    except Exception as exc:
        print(f"⚠️ Naver 지수 API 실패({market}: {exc}) → FinanceDataReader 폴백")
        return fdr.DataReader(KR_INDEX_SYMBOLS[market], start, end)
