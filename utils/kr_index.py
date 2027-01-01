"""한국 주요 지수 데이터의 단일 출처.

FinanceDataReader의 축약 티커(KS11·KQ11)는 GitHub 연도별 캐시를 읽는다.
캐시 갱신이 멈추면 앱과 로봇이 모두 오래된 지수를 쓰게 되므로,
날짜별 원시세를 제공하는 Naver 경로를 명시적으로 사용한다.

2027-01-01: fchart.stock.naver.com(sise.nhn)이 GitHub Actions 러너에서 빈 응답을
돌려주어 월간 아카이브·계절성이 실패했다. 일별 시세를 그대로 주는
api.stock.naver.com 차트 API를 먼저 쓰고, 실패하면 기존 FinanceDataReader
경로로 폴백한다.

2027-01-01 2차: fchart는 HTTP 403 + 빈 본문을 돌려주고 FinanceDataReader의
'NAVER:...' 경로는 그때 예외 없이 빈 DataFrame을 내놓는다. 그 빈 결과가
화면의 KOSPI/KOSDAQ 0.00으로 굳지 않도록 아래 순서로 폴백하고, 모든 경로가
실패하면 빈 DataFrame 대신 예외를 던진다(호출부는 실패를 캐시하지 않는다).
  1) api.stock.naver.com 차트 API
  2) FinanceDataReader KRX 지수(KS11/KQ11) — FDR GitHub 캐시
  3) Yahoo Finance(^KS11/^KQ11)
"""

import pandas as pd
import requests

import FinanceDataReader as fdr


KR_INDEX_SYMBOLS = {
    "KOSPI": "NAVER:KOSPI",
    "KOSDAQ": "NAVER:KOSDAQ",
}
FDR_KRX_SYMBOLS = {
    "KOSPI": "KS11",
    "KOSDAQ": "KQ11",
}
YAHOO_INDEX_SYMBOLS = {
    "KOSPI": "^KS11",
    "KOSDAQ": "^KQ11",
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


def _clean_index_frame(raw, start, end, market, source):
    """소스별 응답을 공통 형식(COLUMNS, DatetimeIndex 'Date')으로 맞추고 검증한다."""
    if raw is None or len(raw) == 0:
        raise ValueError(f"{source} 응답이 비어 있습니다: {market}")
    frame = raw.copy()
    index = pd.DatetimeIndex(pd.to_datetime(frame.index))
    if index.tz is not None:
        index = index.tz_localize(None)
    frame.index = index.normalize()
    frame.index.name = "Date"
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()

    out = pd.DataFrame(index=frame.index)
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col in frame.columns:
            out[col] = pd.to_numeric(frame[col], errors="coerce").to_numpy()
        else:
            out[col] = float("nan")
    out["Volume"] = out["Volume"].fillna(0.0)
    out = out.loc[(out.index >= start) & (out.index <= end)]
    out = out[out["Close"].gt(0)]
    if out.empty:
        raise ValueError(
            f"{source} 응답에 {start.date()}~{end.date()} 구간 종가가 없습니다: {market}"
        )
    out["Change"] = out["Close"].pct_change()
    return out[COLUMNS]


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
    raw.index = pd.to_datetime(raw["localDate"].astype(str), format="%Y%m%d")
    raw = raw.rename(columns={
        "openPrice": "Open",
        "highPrice": "High",
        "lowPrice": "Low",
        "closePrice": "Close",
        "accumulatedTradingVolume": "Volume",
    })
    return _clean_index_frame(raw, start, end, market, "Naver 차트 API")


def fetch_fdr_krx_index_daily(market, start, end):
    """FinanceDataReader의 KRX 지수(KS11/KQ11) 경로.

    fdr의 'NAVER:KOSPI' 경로(fchart.stock.naver.com)는 403 빈 본문에도 예외 없이
    빈 DataFrame을 돌려주므로 쓰지 않는다. KS11/KQ11은 FDR의 GitHub 연도별 캐시를
    읽어 최신 거래일까지 정상적으로 나온다.
    """
    raw = fdr.DataReader(
        FDR_KRX_SYMBOLS[market],
        start.strftime("%Y-%m-%d"),
        end.strftime("%Y-%m-%d"),
    )
    return _clean_index_frame(raw, start, end, market, "FinanceDataReader")


def fetch_yahoo_index_daily(market, start, end):
    """Yahoo Finance(^KS11/^KQ11) 마지막 폴백."""
    import yfinance as yf

    raw = yf.download(
        YAHOO_INDEX_SYMBOLS[market],
        start=start.strftime("%Y-%m-%d"),
        # yfinance의 end는 배타적이므로 하루 더 잡는다.
        end=(end + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
        progress=False, auto_adjust=False, threads=False, timeout=15,
    )
    if isinstance(getattr(raw, "columns", None), pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    return _clean_index_frame(raw, start, end, market, "Yahoo Finance")


def _index_sources():
    """시도 순서(우선순위)대로 (이름, 조회 함수)를 돌려준다."""
    return (
        ("Naver 차트 API", fetch_naver_index_daily),
        ("FinanceDataReader", fetch_fdr_krx_index_daily),
        ("Yahoo Finance", fetch_yahoo_index_daily),
    )


def load_kr_index(market, start, end=None):
    """KOSPI 또는 KOSDAQ 일별 지수를 읽는다.

    Naver 차트 API → FinanceDataReader KRX(KS11/KQ11) → Yahoo(^KS11/^KQ11) 순서로
    시도하고, 모두 실패하면 RuntimeError를 던진다.
    (빈 DataFrame을 돌려주면 호출부가 0.00으로 표시·캐시해 버리므로 던진다.)
    """
    market = str(market).upper()
    if market not in KR_INDEX_SYMBOLS:
        raise ValueError(f"지원하지 않는 한국 지수: {market}")

    end_ts = _normalize_timestamp(end, pd.Timestamp.today().normalize())
    start_ts = _normalize_timestamp(start, pd.Timestamp("1990-01-01"))

    errors = []
    for name, fetch in _index_sources():
        try:
            return fetch(market, start_ts, end_ts)
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            print(f"⚠️ {name} 지수 조회 실패({market} {start_ts.date()}~{end_ts.date()}): {exc}")
    raise RuntimeError(
        f"{market} 지수를 어떤 경로로도 받지 못했습니다 ({start_ts.date()}~{end_ts.date()}) — "
        + " | ".join(errors)
    )
