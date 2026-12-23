"""
update_snowball.py — 스노우볼 포트 데이터 자동 업데이트
========================================================

매월 말 실행되어 다음을 갱신:
1. ETF 11종 월봉 → data/snowball/monthly/{TICKER}_과거_데이터.csv
   - fdr 우선, 실패 시 yfinance 폴백
2. S&P 500 배당수익률 → data/snowball/monthly/SP500_DIV.csv
   - 여러 소스 폴백 체인. 전부 실패하면 기존 파일 보존.

설계 원칙:
- 안전 우선: 새 데이터를 못 받으면 기존 파일을 절대 덮어쓰지 않음.
- 기존 형식 유지: investing.com KR 형식("날짜","종가",...)과 호환.
- 멱등성: 같은 달 여러 번 실행해도 결과 동일 (해당 월 행 갱신/추가).
"""

import os
import re
import sys
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

from utils.snowball_dividend import (
    MAX_DIVIDEND_YIELD_PCT, SLICKCHARTS_DIVIDEND_CSV, SLICKCHARTS_DIVIDEND_URL,
    parse_slickcharts_observation, read_slickcharts_observation,
)

MONTHLY_DIR = 'data/snowball/monthly'

# 스노우볼 자산
#  · 또 메리츠:   TIP, VWO, VEA, VIXY, TQQQ, USD, GLD, TLT, SQQQ, SLV, SPY
#  · 맘·쏘 삼성:  EWY, FDN, IBB, LIT, SMH, XLE, XLF, QQQ + 방어 IEF (SPY, GLD는 공유)
#
# ⚠️ 폐지된 '맘 삼성'(레버리지)이 쓰던 FAS·SOXL·TMF·TBT는 2026-08-14에 뺐다.
#    앱이 읽지 않는 파일을 매일 만들고 있었다. IEF는 맘·쏘 삼성 방어자산이라 남긴다.
#    (기존 CSV는 지우지 않았다 — 갱신만 멈춘다)
CORE_TICKERS   = ['TIP', 'VWO', 'VEA', 'VIXY', 'TQQQ', 'USD', 'GLD', 'TLT', 'SQQQ', 'SLV', 'SPY']
# 맘·쏘 삼성 공격 유니버스 (SPY는 CORE와 공유) + 방어 IEF. QQQ는 벤치마크로 이미
# 저장소에 있으나 공격 후보이기도 하므로 자동 갱신 대상에 포함해 최신 조정종가로 관리한다.
SO_TICKERS      = ['EWY', 'FDN', 'IBB', 'LIT', 'SMH', 'XLE', 'XLF', 'QQQ', 'IEF']
# 벤치마크 전용 (전략이 보유하진 않지만 snowball.BENCHMARKS가 읽어 차트·성과표에 쓴다).
# ⚠️ 여기 빠지면 파일이 영원히 안 갱신돼 벤치마크 선만 조용히 과거에 멈춘다.
#    (실제로 SOXX가 누락돼 2026-06 이후 멈춰 있었다 — 2026-08 수정)
BENCHMARK_TICKERS = ['SOXX']

# 중복 제거하며 순서 유지한 전체 수집 대상
ALL_TICKERS = list(dict.fromkeys(
    CORE_TICKERS + SO_TICKERS + BENCHMARK_TICKERS))

# 💡 수정주가(배당·분할 반영 종가)로 받을 티커.
#    수정주가는 배당/분할 발생 시 과거 전체가 소급 재계산되므로 append가 아닌
#    "전체 재구성"이 맞다 (이 스크립트는 원래 매월 전 기간을 새로 받아 덮어씀).
#    자산배분 백테스트는 총수익(배당 재투자) 기준이 표준이고, 레버리지 ETF는
#    분할 미반영 시 가짜 급락이 생기므로 전 종목을 수정주가로 통일한다.
#    (배당·분할 없는 GLD/SLV는 수정가로 받아도 값이 사실상 동일 → 무해)
ADJUSTED_TICKERS = set(ALL_TICKERS)

# 수집 시작일: 기본 2005. 단 QQQ·SPY는 상장이 일러(SPY 1993, QQQ 1999) 더 길게 받는다.
#   (다른 자산은 그대로 2005 — 전략들은 TQQQ·VIXY 등 2010~2011 상장 자산에 묶여 있어
#    QQQ/SPY 연장이 전략 백테스트엔 영향 없고, 외부 용도(SP500 페이지 등)에만 도움된다.)
#   1990-01-01을 주면 소스가 실제 상장일부터 클램프해 반환한다.
DEFAULT_START = '2005-01-01'
EARLY_START = {'QQQ': '1990-01-01', 'SPY': '1990-01-01'}

# 일봉 대체 공급처. yfinance 일봉이 실제 거래일을 null 행으로 돌려줄 때(2026-12-22
# 미국 전 종목) 그 거래일 종가만 채운다. 페이지 안 표의 'a'열(수정종가)을 쓴다.
STOCKANALYSIS_HISTORY_URL = 'https://stockanalysis.com/etf/{ticker}/history/'
# 대체 공급처 값은 기본 공급처와 겹치는 날의 값이 이 오차 안에서 같을 때만 받는다.
# 두 곳의 배당 조정 방식이 다르면 배당락 이전 구간이 0.4% 넘게 어긋난다.
STOCKANALYSIS_MATCH_TOLERANCE = 0.0005


# ==========================================
# ETF 월봉 수집
# ==========================================

def fetch_etf_fdr(ticker, start='2005-01-01', adjusted=False, *, daily=False):
    """FinanceDataReader로 ETF 일봉 받아 월봉(월말 종가)으로 변환.

    adjusted=True면 'Adj Close'(수정종가)를 사용. FDR이 수정종가를 제공하지
    않으면 None을 반환해 상위 fetch_etf가 yfinance(auto_adjust) 폴백을 타게 한다.
    """
    import FinanceDataReader as fdr
    df = fdr.DataReader(ticker, start)
    if df is None or df.empty:
        return None
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    if adjusted:
        # 수정종가 컬럼이 있어야만 사용 (없으면 수정주가 보장 불가 → None 폴백)
        if 'Adj Close' in df.columns:
            col = 'Adj Close'
        else:
            return None
    else:
        if 'Close' not in df.columns:
            return None
        col = 'Close'
    if daily:
        return df[col].dropna()
    # 월말 종가로 리샘플
    monthly = df[col].resample('ME').last().dropna()
    return monthly


def fetch_etf_yfinance(ticker, start='2005-01-01', adjusted=False, *, daily=False):
    """yfinance 폴백. adjusted=True면 auto_adjust로 수정종가를 'Close'에 반영."""
    import yfinance as yf
    df = yf.download(ticker, start=start, progress=False, auto_adjust=adjusted)
    if df is None or df.empty:
        return None
    # auto_adjust=True → 'Close'가 이미 수정종가. False → 원시 종가.
    close = df['Close']
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    if getattr(close.index, 'tz', None) is not None:
        close.index = close.index.tz_localize(None)
    if daily:
        return close.dropna()
    monthly = close.resample('ME').last().dropna()
    return monthly


def _bracket_slice(text, start):
    """text[start]가 '['일 때 짝이 맞는 ']'까지 자른다."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '[':
            depth += 1
        elif text[i] == ']':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def parse_stockanalysis_history(html):
    """stockanalysis.com ETF 시세 페이지의 내장 표를 일별 (수정)종가로 읽는다.

    페이지에는 {cols:["t",...,"a","v"],v:[[날짜...],[시가...],...]} 형태의
    JSON이 들어 있다. 'a'(수정종가)가 없으면 'c'(종가)를 쓴다 — 최근 구간은
    두 값이 같다. 읽지 못하면 None.
    """
    import json
    start = html.find('cols:["t"')
    if start < 0:
        return None
    cols_json = _bracket_slice(html, html.find('[', start))
    v_key = html.find('v:[', start + len(cols_json or ''))
    if cols_json is None or v_key < 0:
        return None
    v_json = _bracket_slice(html, html.find('[', v_key))
    if v_json is None:
        return None
    try:
        cols = json.loads(cols_json)
        values = json.loads(v_json)
    except (ValueError, TypeError):
        return None
    if len(cols) != len(values) or 't' not in cols:
        return None
    table = dict(zip(cols, values))
    prices = table.get('a', table.get('c'))
    if prices is None:
        return None
    dates = pd.to_datetime(pd.Series(table['t']), errors='coerce')
    series = pd.Series(pd.to_numeric(pd.Series(prices), errors='coerce').values, index=dates)
    series = series.dropna()
    series = series[series > 0]
    return series[~series.index.duplicated(keep='last')].sort_index()


def fetch_etf_stockanalysis_daily(ticker, start='2005-01-01'):
    """stockanalysis.com 과거 시세 페이지에서 일별 수정종가를 읽는다."""
    html = _http_get(STOCKANALYSIS_HISTORY_URL.format(ticker=ticker.lower()), timeout=20)
    series = parse_stockanalysis_history(html)
    if series is None or series.empty:
        return None
    series = series.loc[pd.Timestamp(start):]
    return series if not series.empty else None


def fill_missing_daily(primary, alternative, tolerance=STOCKANALYSIS_MATCH_TOLERANCE):
    """기본 공급처가 비운 날짜만 대체 공급처 값으로 메운다.

    한 공급처의 시계열을 통째로 바꾸면 배당 조정 방식 차이로 배당락 구간이
    어긋난다. 그래서 비어 있는 날짜만, 그리고 그 날 바로 앞뒤의 겹치는 날 값이
    기본 공급처와 일치할 때만 채운다.
    """
    if primary is None or len(primary) == 0 or alternative is None or len(alternative) == 0:
        return primary
    merged = primary.copy()
    common = merged.index.intersection(alternative.index).sort_values()
    if common.empty:
        return merged

    def agrees(day):
        return abs(float(alternative[day]) / float(merged[day]) - 1) <= tolerance

    filled = []
    for day in alternative.index:
        if day in merged.index:
            continue
        before = common[common < day]
        after = common[common > day]
        refs = ([before[-1]] if len(before) else []) + ([after[0]] if len(after) else [])
        if not refs or not all(agrees(day_ref) for day_ref in refs):
            continue
        merged.loc[day] = float(alternative[day])
        filled.append(day)
    if filled:
        print(f"  일봉 {len(filled)}일 대체 공급처(stockanalysis)로 보완: "
              f"{', '.join(day.date().isoformat() for day in filled)}")
    return merged.sort_index()


def fetch_etf_us_daily(ticker, start='2005-01-01', adjusted=True):
    """미국 일봉: yfinance 우선, 최근 3거래일이 비면 stockanalysis 값으로 메운다.

    yfinance 일봉이 실제 거래일에 null 행을 돌려주면(2026-12-22) auto_adjust
    종가는 그 날을 빼고 돌아온다. 그럴 때만 대체 공급처를 조회한다.
    """
    from update_snowball_daily import recent_closed_sessions

    try:
        primary = fetch_etf_yfinance(ticker, start=start, adjusted=adjusted, daily=True)
    except Exception as exc:
        print(f"  ⚠️ {ticker}: yfinance 일봉 실패 ({type(exc).__name__}) → stockanalysis 확인")
        primary = None
    sessions = recent_closed_sessions("US", pd.Timestamp.now(tz="UTC"))
    if primary is not None and sessions.isin(primary.index).all():
        return primary
    try:
        alternative = fetch_etf_stockanalysis_daily(ticker, start=start)
    except Exception as exc:
        print(f"  ⚠️ {ticker}: stockanalysis 대체 조회 실패 ({type(exc).__name__})")
        alternative = None
    if primary is None or len(primary) == 0:
        return alternative
    return fill_missing_daily(primary, alternative)


def fetch_etf(ticker):
    """fdr 우선, 실패 시 yfinance. 둘 다 실패하면 None.

    수정주가 티커(ADJUSTED_TICKERS)는 수정 여부가 확실한 yfinance(auto_adjust)를
    우선 시도하고, FDR('Adj Close')을 폴백으로 둔다.
    """
    adjusted = ticker in ADJUSTED_TICKERS
    start = EARLY_START.get(ticker, DEFAULT_START)
    kind = '수정주가' if adjusted else '원시주가'
    session = os.environ.get("MONTH_END_SESSION")
    if adjusted:
        order = [('yfinance', fetch_etf_yfinance), ('fdr', fetch_etf_fdr)]
    else:
        order = [('fdr', fetch_etf_fdr), ('yfinance', fetch_etf_yfinance)]
    for name, fn in order:
        try:
            s = fn(ticker, start=start, adjusted=adjusted, daily=bool(session))
            if session:
                from update_monthly_readiness import checked_monthly_prices

                s = checked_monthly_prices(s, session)
            s = _drop_incomplete_month(s)   # 진행 중인 현재 달 제거 (완성월까지만)
            if s is not None and len(s) > 12:
                print(f"  ✅ {ticker}: {name}({kind})로 {len(s)}개월 수집 (최근 {s.index[-1].date()})")
                return s
            else:
                print(f"  ⚠️ {ticker}: {name} 결과 부족")
        except Exception as e:
            print(f"  ⚠️ {ticker}: {name} 실패 ({type(e).__name__}: {e})")
    return None


def _drop_incomplete_month(monthly_series, today=None):
    """진행 중(미완성)인 현재 달 행을 제거한다.

    resample('ME')는 각 달의 마지막 거래일 값을 '그 달 말일' 날짜로 라벨링한다.
    예: 7월 2일에 실행하면 7/1~7/2 부분 데이터가 '2026-07-31' 행으로 저장됨 →
    아직 끝나지 않은 달이 '완성월'인 것처럼 들어가 신호·백테스트를 왜곡할 수 있다.

    규칙: '완전히 종료된 달'(월말 라벨이 이번 달 1일보다 이전)만 유지.
          → 실행 시점이 속한 현재 달은 항상 버린다. 매월 1일에 실행하면
            직전 달이 자동으로 최신 완성월이 된다.
    """
    if monthly_series is None or len(monthly_series) == 0:
        return monthly_series
    if today is None:
        today = pd.Timestamp.today()
    current_month_start = today.normalize().replace(day=1)
    return monthly_series[monthly_series.index < current_month_start]


def save_etf_csv(ticker, monthly_series):
    """
    월봉 Series를 CSV로 저장. 형식: "날짜","종가"

    snowball.py는 종가만 사용하므로 시가/고가/저가/거래량/변동% 더미 컬럼은
    저장하지 않는다(파일 경량화, 혼동 방지).
    """
    df = pd.DataFrame({
        '날짜': monthly_series.index.strftime('%Y-%m-%d'),
        '종가': monthly_series.values.round(2),
    })
    # 최신이 위로 (investing.com 관행 유지)
    df = df.iloc[::-1].reset_index(drop=True)
    path = os.path.join(MONTHLY_DIR, f"{ticker}_과거_데이터.csv")
    df.to_csv(path, index=False, encoding='utf-8-sig')
    return path


def update_all_etfs():
    """모든 ETF 갱신. 실패한 ticker는 기존 파일 유지."""
    print("📈 ETF 월봉 데이터 수집 시작...")
    ok, fail = [], []
    for ticker in ALL_TICKERS:
        s = fetch_etf(ticker)
        if s is not None:
            save_etf_csv(ticker, s)
            ok.append(ticker)
        else:
            fail.append(ticker)
            print(f"  ❌ {ticker}: 수집 실패 → 기존 파일 유지")
    print(f"📈 ETF 완료: 성공 {len(ok)}개, 실패 {len(fail)}개")
    if fail:
        print(f"   실패 목록: {fail}")
    return ok, fail


# ==========================================
# S&P 500 배당수익률 수집 (폴백 체인)
# ==========================================

def _http_get(url, timeout=20):
    import requests
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': 'https://www.google.com/',
    }
    r = requests.get(url, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.text


def select_dividend_monthly_observations(raw_series, completed_through):
    """완료된 관측치만 월별 배당수익률로 고른다.

    multpl은 월말이 휴장일일 때 마지막 거래일 값과 달력 월말 추정치를 함께
    싣는다. 전자를 우선하되, 과거 월봉처럼 월말 행 하나만 있는 경우에는 그
    값을 보존한다. 아직 도래하지 않은 날짜의 추정치는 사용하지 않는다.
    """
    if raw_series is None or raw_series.empty:
        return pd.Series(dtype=float)

    s = raw_series.copy()
    s.index = pd.to_datetime(s.index)
    s = s[~s.index.duplicated(keep='last')].sort_index()
    cutoff = pd.Timestamp(completed_through).normalize()
    s = s[s.index.normalize() <= cutoff]
    if s.empty:
        return pd.Series(dtype=float)

    selected = {}
    for month, values in s.groupby(s.index.to_period('M'), sort=True):
        weekday_values = values[values.index.day_of_week < 5]
        # 같은 달에 거래일 값이 있으면 달력 월말 추정치보다 그것을 쓴다.
        chosen = weekday_values.iloc[-1] if not weekday_values.empty else values.iloc[-1]
        selected[month] = chosen
    return pd.Series(selected, dtype=float).sort_index()


def fetch_div_multpl(completed_through=None):
    """
    multpl.com에서 월별 배당수익률 테이블 파싱.
    Returns: Series(index=Period(월), values=배당%) 또는 None
    """
    from bs4 import BeautifulSoup
    html = _http_get("https://www.multpl.com/s-p-500-dividend-yield/table/by-month")
    soup = BeautifulSoup(html, 'lxml')
    table = soup.find('table', id='datatable')
    if not table:
        return None
    records = []
    for tr in table.find_all('tr'):
        cells = [td.get_text(strip=True) for td in tr.find_all('td')]
        if len(cells) >= 2:
            date_str, val_str = cells[0], cells[1]
            try:
                date = pd.to_datetime(date_str)
                val = float(val_str.replace('%', '').replace('†', '').replace('estimate', '').strip())
                records.append((date, val))
            except (ValueError, TypeError):
                continue
    if not records:
        return None
    s = pd.Series({d: v for d, v in records}).sort_index()
    if completed_through is None:
        completed_through = datetime.now().date() - timedelta(days=1)
    return select_dividend_monthly_observations(s, completed_through)


def fetch_div_dqydj(completed_through=None):
    """DQYDJ의 월별 표에서 퍼센트로 표시된 배당수익률을 읽는다."""
    from bs4 import BeautifulSoup
    html = _http_get("https://dqydj.com/sp-500-dividend-yield/")
    soup = BeautifulSoup(html, 'lxml')
    for table in soup.find_all('table'):
        for row in (table.find('thead') or table).find_all('tr'):
            columns = [cell.get_text(' ', strip=True).casefold() for cell in row.find_all('th')]
            if 'month' in columns and 'dividend yield' in columns:
                break
        else:
            continue
        date_col = columns.index('month')
        yield_col = columns.index('dividend yield')
        records = []
        for tr in table.find_all('tr'):
            cells = [td.get_text(strip=True) for td in tr.find_all('td')]
            if len(cells) > max(date_col, yield_col) and cells[yield_col].endswith('%'):
                try:
                    date = pd.to_datetime(cells[date_col], format='%m-%Y') + pd.offsets.MonthEnd(0)
                    records.append((date, float(cells[yield_col][:-1])))
                except (ValueError, TypeError):
                    continue
        if len(records) > 12:  # 충분한 데이터가 있는 테이블
            s = pd.Series({d: v for d, v in records}).sort_index()
            if completed_through is None:
                completed_through = datetime.now().date() - timedelta(days=1)
            return select_dividend_monthly_observations(s, completed_through)
    return None


def fetch_div_slickcharts():
    """S&P 500 배당률과 같은 화면에 표시된 거래일을 함께 읽는다."""
    from bs4 import BeautifulSoup
    from requests import RequestException

    for url in (SLICKCHARTS_DIVIDEND_URL, f"https://r.jina.ai/{SLICKCHARTS_DIVIDEND_URL}"):
        try:
            page = BeautifulSoup(_http_get(url, timeout=12), 'lxml').get_text('\n', strip=True)
        except RequestException as exc:
            print(f"  ⚠️ Slickcharts 조회 실패 ({type(exc).__name__})")
            continue
        match = re.search(
            r"^(?:#+[ \t]+)?S&P 500 Dividend Yield\s+"
            r"(?:#+[ \t]+)?(\d+(?:\.\d+)?)%\s+As of (\d{4}-\d{2}-\d{2})\s*$",
            page, re.MULTILINE,
        )
        if match and (quote := parse_slickcharts_observation(match[2], match[1])):
            return quote
    return None


def update_slickcharts_observation(today, completed_through, primary_months):
    """최신 일별값을 저장하고, 관측일이 직전 월 마지막 거래일인 값만 월봉에 제공한다."""
    path = os.path.join(MONTHLY_DIR, SLICKCHARTS_DIVIDEND_CSV)
    try:
        saved = read_slickcharts_observation(pd.read_csv(path, encoding='utf-8-sig'))
    except (OSError, ValueError):
        saved = None
    prior_month = pd.Period(today, freq='M') - 1
    cutoff_month = pd.Period(completed_through, freq='M')
    missing_month = prior_month not in primary_months or cutoff_month not in primary_months
    quote = fetch_div_slickcharts() if missing_month else None
    if quote and (quote[0] > completed_through or pd.Period(quote[0], freq='M') in primary_months):
        quote = None
    retire_saved = bool(saved and pd.Period(saved[0], freq='M') in primary_months)
    if quote and (not saved or (quote[0] >= saved[0] and quote != saved)):
        pd.DataFrame([{'날짜': quote[0].isoformat(), '종가': quote[1]}]).to_csv(
            path, index=False, encoding='utf-8-sig',
        )
        retire_saved = False
        print(f"  ✅ Slickcharts {quote[0]} 관측값 {quote[1]}% 저장")

    if (quote or saved) and prior_month not in primary_months:
        from update_monthly_readiness import market_month_end

        session = market_month_end('US', today)
        for observation in (quote, saved):
            if observation and observation[0] == session and session <= completed_through:
                return quote is not None, pd.Series({prior_month: observation[1]}), retire_saved
    return quote is not None, None, retire_saved


def update_dividend(*, today=None):
    """
    배당수익률 갱신. 폴백 체인으로 시도.
    전부 실패하면 기존 파일 보존 (False 반환).
    성공하면 기존 데이터와 병합 후 저장 (True 반환).
    """
    print("💰 S&P 500 배당수익률 수집 시작...")
    
    # 매일 KST 07:01에 실행한다. 직전 KST 날짜까지는 미국 장 마감이 끝난
    # 상태이므로, 그 뒤 날짜(소스가 미리 제시한 월말 추정치)는 제외한다.
    today = today or datetime.now().date()
    completed_through = today - timedelta(days=1)
    new_series = None
    for name, fn in [('multpl', fetch_div_multpl), ('dqydj', fetch_div_dqydj)]:
        try:
            s = fn(completed_through=completed_through)
            if s is not None and len(s) > 0:
                if not s.between(0, MAX_DIVIDEND_YIELD_PCT, inclusive='right').all():
                    print(f"  ⚠️ {name}: 배당수익률 허용 범위 초과")
                    continue
                latest_date = s.index[-1].to_timestamp(how='end').date()
                print(f"  ✅ {name}로 {len(s)}개 데이터 수집 (최근 {latest_date}={s.iloc[-1]}%)")
                new_series = s
                break
            else:
                print(f"  ⚠️ {name}: 데이터 없음")
        except Exception as e:
            print(f"  ⚠️ {name} 실패 ({type(e).__name__}: {e})")
    
    primary_months = new_series.index if new_series is not None and name == 'multpl' else ()
    slick_ok, slick_month_end, retire_slick = update_slickcharts_observation(today, completed_through, primary_months)
    if slick_month_end is not None:
        if new_series is None:
            new_series = slick_month_end
        elif name == 'multpl':
            new_series = new_series.combine_first(slick_month_end)
        else:
            new_series = slick_month_end.combine_first(new_series)
    if new_series is None:
        print("  ⚠️ 새 월말 배당률 없음 → 기존 SP500_DIV.csv 보존")
        return slick_ok
    
    # 기존 파일과 병합 (기존 과거 데이터 보존 + 새 데이터로 갱신)
    path_csv = os.path.join(MONTHLY_DIR, 'SP500_DIV.csv')
    path_xlsx = os.path.join(MONTHLY_DIR, 'SP500_DIV.xlsx')
    
    existing = None
    try:
        if os.path.isfile(path_xlsx):
            edf = pd.read_excel(path_xlsx)
            existing = _parse_existing_div(edf)
        elif os.path.isfile(path_csv):
            edf = pd.read_csv(path_csv, encoding='utf-8-sig')
            existing = _parse_existing_div(edf)
    except Exception as e:
        print(f"  ⚠️ 기존 배당 파일 읽기 실패 ({e}) — 새 데이터만 사용")
    
    # 월 단위로 병합
    new_monthly = new_series.copy()
    if isinstance(new_monthly.index, pd.PeriodIndex):
        new_monthly.index = new_monthly.index.asfreq('M')
    else:
        new_monthly.index = pd.to_datetime(new_monthly.index).to_period('M')
    new_monthly = new_monthly[~new_monthly.index.duplicated(keep='last')]
    
    if existing is not None and len(existing) > 0:
        existing.index = pd.to_datetime(existing.index).to_period('M')
        existing = existing[~existing.index.duplicated(keep='last')]
        existing = existing[existing.between(0, MAX_DIVIDEND_YIELD_PCT, inclusive='right')]
        # 이전 로직이 현월의 미래 추정치를 저장했을 수 있다. 이번 수집값으로
        # 현월을 다시 만들기 위해 기존 현월·미래월 값은 베이스에서 제거한다.
        existing = existing[existing.index < pd.Period(completed_through, freq='M')]
        # DQYDJ는 지수 월평균을 기준으로 산출한다. 주 소스 이력의 빈 달만 채운다.
        if name == 'dqydj':
            merged = existing.combine_first(new_monthly).sort_index()
        else:
            merged = new_monthly.combine_first(existing).sort_index()
    else:
        merged = new_monthly.sort_index()
    
    # 저장 (CSV, 간단 형식: 날짜, 종가)
    out = pd.DataFrame({
        '날짜': merged.index.to_timestamp('M').strftime('%Y-%m-%d'),
        '종가': merged.values.round(2),
    })
    out = out.iloc[::-1].reset_index(drop=True)  # 최신이 위로
    out.to_csv(path_csv, index=False, encoding='utf-8-sig')
    if retire_slick:
        Path(MONTHLY_DIR, SLICKCHARTS_DIVIDEND_CSV).unlink(missing_ok=True)
    print(f"  ✅ SP500_DIV.csv 저장 ({len(out)}개월, 최신 {out['날짜'].iloc[0]}={out['종가'].iloc[0]}%)")
    return True


def _parse_existing_div(df):
    """기존 배당 파일(xlsx/csv)에서 (월말 날짜, 값) Series 추출."""
    import re
    # 날짜 컬럼
    date_col = '날짜' if '날짜' in df.columns else ('Date' if 'Date' in df.columns else df.columns[0])
    # 값 컬럼: Unnamed:2(깨끗한 숫자) 우선
    val_col = None
    for c in ['Unnamed: 2', '종가', 'Value', 'value', 'DividendYield']:
        if c in df.columns:
            val_col = c
            break
    if val_col is None and len(df.columns) >= 2:
        val_col = df.columns[1]
    
    def parse_pct(x):
        if pd.isna(x):
            return np.nan
        if isinstance(x, (int, float)):
            return float(x)
        m = re.search(r'([\d.]+)', str(x))
        return float(m.group(1)) if m else np.nan
    
    dates = pd.to_datetime(df[date_col], errors='coerce')
    vals = df[val_col].apply(parse_pct)
    s = pd.Series(vals.values, index=dates).dropna()
    return s


# ==========================================
# 메인
# ==========================================

def update_us_daily():
    from functools import partial

    from update_snowball_daily import update_daily_snapshot

    return update_daily_snapshot("US", ALL_TICKERS, (
        partial(fetch_etf_us_daily, adjusted=True),
        partial(fetch_etf_fdr, adjusted=True, daily=True),
    ))


def main():
    if "--daily-only" in sys.argv:
        sys.exit(0 if update_us_daily() else 1)

    print("=" * 60)
    print(f"🚀 스노우볼 데이터 자동 업데이트 시작 — {datetime.now()}")
    print("=" * 60)

    os.makedirs(MONTHLY_DIR, exist_ok=True)
    
    etf_ok, etf_fail = update_all_etfs()
    print()
    div_ok = update_dividend()
    if not update_us_daily():
        print("::warning::미국 스노우볼 일봉 수집 실패")
    
    print()
    print("=" * 60)
    print(f"📊 요약: ETF {len(etf_ok)}/{len(ALL_TICKERS)} 성공, 배당 {'성공' if div_ok else '실패(기존 유지)'}")
    print("=" * 60)
    
    # ETF가 절반 이상 실패하면 비정상 종료 (Actions에서 알림)
    if len(etf_fail) > len(ALL_TICKERS) // 2:
        print("❌ ETF 수집 실패가 과반 — 비정상 상황")
        sys.exit(1)


if __name__ == "__main__":
    main()
