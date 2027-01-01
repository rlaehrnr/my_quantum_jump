import pandas as pd
import streamlit as st
from datetime import datetime, timedelta

from utils.kr_index import load_kr_index
from utils.kr_inverse import KOSPI_INVERSE_FIRST_MONTH, KOSPI_INVERSE_NAME, fetch_inverse_daily, read_inverse_daily

# ==========================================
# 🇰🇷 한국 주식 전용 함수
# ==========================================

# 대통령 사이클 모델: 임기 N년차에 위험한 달 (참고용 시그널)
# 키 = 사이클 연차(1~8), 값 = 위험한 월(들)
PRESIDENTIAL_DANGEROUS_MONTHS = {
    1: [2, 9], 2: [2, 4, 6, 9, 12], 3: [8, 9], 4: [3],
    5: [], 6: [7], 7: [6, 8, 11, 12], 8: [1, 6, 9, 10, 11]
}

def get_cycle_year(current_year):
    """2021년 기준으로 사이클 연차 계산 (1~8 순환)."""
    years_since = current_year - 2021
    return (years_since % 8) + 1


# ==========================================
# 💡 KOSPI 지수 데이터 캐싱
# Streamlit의 @st.cache_data로 6시간마다 갱신.
# 전역 변수 _CACHE 대신 사용 → 사용자별 격리 + 자동 만료.
# ==========================================
@st.cache_data(ttl="6h", show_spinner=False)
def _load_kospi_index():
    """KOSPI 일별 종가 데이터를 받아서 캐시. 6시간마다 갱신."""
    return load_kr_index('KOSPI', '2000-01-01', datetime.today())


def _kospi_ma_values(target_date_str, market):
    """특정 날짜 기준 KOSPI/KOSDAQ 현재가와 이동평균선. 실패하면 예외를 던진다."""
    target_date = pd.to_datetime(target_date_str)
    start_date = target_date - timedelta(days=450)
    df = load_kr_index(market, start_date, target_date)
    if df.empty:
        raise ValueError(f"{market} 지수 데이터가 비어 있습니다")
    curr_p = df['Close'].iloc[-1]
    mas = {
        4: round(df['Close'].rolling(80).mean().iloc[-1], 2),
        5: round(df['Close'].rolling(100).mean().iloc[-1], 2),
        # 6개월선만 기존 동작 유지: KOSPI는 반올림 없이, KOSDAQ은 2자리 반올림
        6: (round(df['Close'].rolling(120).mean().iloc[-1], 2) if market == 'KOSDAQ'
            else df['Close'].rolling(120).mean().iloc[-1]),
        10: round(df['Close'].rolling(200).mean().iloc[-1], 2),
        12: round(df['Close'].rolling(240).mean().iloc[-1], 2),
    }
    return curr_p, mas


# ⚠️ 실패(예외)는 st.cache_data가 저장하지 않는다. 조회 실패를 0.00으로 캐시해
#    한 시간 내내 0.00이 보이는 일이 없도록, 캐시되는 함수는 실패 시 예외를 던지고
#    아래 공개 함수(get_*_all / get_idx_kr)가 그 예외를 받아 (0, {})로 바꿔 준다.
@st.cache_data(ttl=3600, show_spinner=False)
def _get_kospi_ma_all_cached(target_date_str):
    return _kospi_ma_values(target_date_str, 'KOSPI')


@st.cache_data(ttl=3600, show_spinner=False)
def _get_kosdaq_ma_all_cached(target_date_str):
    return _kospi_ma_values(target_date_str, 'KOSDAQ')


def get_kospi_ma_all(target_date_str):
    """
    특정 날짜 기준 KOSPI 현재가와 여러 이동평균선 값을 반환.

    Returns:
        (현재가, {4: 80일선, 5: 100일선, 6: 120일선, 10: 200일선, 12: 240일선})
        에러 시 (0, {}) — 이 실패 결과는 캐시하지 않는다.
    """
    try:
        return _get_kospi_ma_all_cached(target_date_str)
    except Exception as e:
        print(f"⚠️ get_kospi_ma_all({target_date_str}) 오류: {e}")
        return 0, {}


# 💡 [중복 제거] page1, page2에 각각 정의되어 있던 KOSDAQ MA 계산을 utils로 이동.
def get_kosdaq_ma_all(target_date_str):
    """
    특정 날짜 기준 KOSDAQ 현재가와 이동평균선 값들을 반환.
    get_kospi_ma_all과 동일한 구조 (대상 지수만 KOSDAQ). 에러 시 (0, {}).
    """
    try:
        return _get_kosdaq_ma_all_cached(target_date_str)
    except Exception as e:
        print(f"⚠️ get_kosdaq_ma_all({target_date_str}) 오류: {e}")
        return 0, {}


def _idx_kr_returns(target_date_str):
    """
    KOSPI 지수의 1개월/3개월 수익률 계산. 실패하면 예외를 던진다.

    정의:
    - 1개월 수익률: 전월 말일 종가 대비 (예: 5월 21일 기준 → 4월 말 대비)
    - 3개월 수익률: "3개월 전 월말" 종가 대비
      예) 5월 21일 기준 → 2월 말일 종가 대비 (2월, 3월, 4월 → 3개월 흐른 시점)
          1월 21일 기준 → 10월 말일 종가 대비
    """
    target_date = pd.to_datetime(target_date_str)
    # 3개월 전 월말까지 커버하려면 약 5개월 = 150일 이상 데이터 필요
    start_date = target_date - timedelta(days=180)
    df = load_kr_index('KOSPI', start_date, target_date)
    if df.empty:
        raise ValueError("KOSPI 지수 데이터가 비어 있습니다")

    curr_p = df['Close'].iloc[-1]
    first_day_of_this_month = target_date.replace(day=1)

    # 1M 기준: 전월 말일 (이번 달 1일 직전 거래일)
    df_1m_ref = df[df.index < first_day_of_this_month]
    if df_1m_ref.empty:
        raise ValueError("전월 말 종가가 없습니다")
    ret_1m = round(((curr_p / df_1m_ref['Close'].iloc[-1]) - 1) * 100, 2)

    # 3M 기준: "3개월 전 월말 거래일"을 정확히 잡으려면
    #   = (이번달 1일 - 2개월) 직전 거래일
    # 예: 5월 기준 → 5/1 - 2개월 = 3/1 → 3/1 직전 거래일 = 2월 말 거래일 ✓
    # ※ 5/1 - 3개월 = 2/1 → 2/1 직전 거래일 = 1월 말. 1월 말은 4개월 전이므로 틀림.
    ref_anchor = first_day_of_this_month - pd.DateOffset(months=2)
    df_3m_ref = df[df.index < ref_anchor]
    if df_3m_ref.empty:
        raise ValueError("3개월 전 월말 종가가 없습니다")
    ret_3m = round(((curr_p / df_3m_ref['Close'].iloc[-1]) - 1) * 100, 2)

    return ret_1m, ret_3m


@st.cache_data(ttl=3600, show_spinner=False)
def _get_idx_kr_cached(target_date_str):
    return _idx_kr_returns(target_date_str)


def get_idx_kr(target_date_str):
    """KOSPI 1개월/3개월 수익률(%). 에러 시 (0.0, 0.0) — 실패 결과는 캐시하지 않는다."""
    try:
        return _get_idx_kr_cached(target_date_str)
    except Exception as e:
        print(f"⚠️ get_idx_kr({target_date_str}) 오류: {e}")
        return 0.0, 0.0


# ==========================================
# 📊 KOSPI 지수 자체의 Buy & Hold 성과 (전략 백테스트 비교 기준용)
#
# 목적: '전략 조합 백테스트' 탭의 마켓타이밍/금투자 체크박스를 켜고 끄더라도
# 백테스트 대상 '투자월' 범위(start_year~end_year) 자체는 바뀌지 않으므로,
# 이 함수는 오직 그 투자월 범위(첫 달~마지막 달)만 인자로 받아 계산한다.
# → 체크박스 상태와 무관하게 항상 동일한 기준(같은 기간의 KOSPI 지수 Buy&Hold)으로 비교 가능.
#
# start_month_str, end_month_str: 'YYYY-MM' (투자월 기준, 둘 다 포함)
# 시작가: 첫 투자월 '직전' 월의 마지막 거래일 종가 (전략의 매수 시점과 동일한 기준)
# 종료가: 마지막 투자월의 마지막 거래일 종가
# ==========================================
@st.cache_data(ttl="6h", show_spinner=False)
def get_kospi_benchmark_stats(start_month_str, end_month_str):
    """
    KOSPI 지수 Buy&Hold 성과 (CAGR, 누적수익률, MDD).
    반환: {'cagr': float|None, 'total_ret': float, 'mdd': float} 또는 데이터 없으면 None.
    """
    try:
        df = _load_kospi_index().copy()
        if df.empty:
            return None

        start_dt = pd.to_datetime(start_month_str + '-01')
        end_dt = pd.to_datetime(end_month_str + '-01') + pd.offsets.MonthEnd(1)

        # 시작가: 첫 투자월 직전의 마지막 거래일 종가 (그 달 초에 매수한다고 가정)
        before = df[df.index < start_dt]
        if before.empty:
            return None
        start_price = before['Close'].iloc[-1]

        window = df[(df.index >= start_dt) & (df.index <= end_dt)]
        if window.empty:
            return None
        end_price = window['Close'].iloc[-1]

        if start_price <= 0 or end_price <= 0:
            return None

        total_ret = (end_price / start_price - 1) * 100

        n_months = ((pd.to_datetime(end_month_str + '-01').year - pd.to_datetime(start_month_str + '-01').year) * 12
                    + (pd.to_datetime(end_month_str + '-01').month - pd.to_datetime(start_month_str + '-01').month) + 1)
        years = n_months / 12
        cagr = ((end_price / start_price) ** (1 / years) - 1) * 100 if years > 0 else None

        cummax = window['Close'].cummax()
        mdd = ((window['Close'] / cummax) - 1).min() * 100

        return {'cagr': cagr, 'total_ret': total_ret, 'mdd': mdd}
    except Exception as e:
        print(f"⚠️ get_kospi_benchmark_stats({start_month_str}~{end_month_str}) 오류: {e}")
        return None


# ==========================================
# 🥇 금(KRX 금시장, 환노출) 일별 가격 (원/g 상당)
#
# 미래에셋 금현물계좌(KRX 금시장, 환노출)와 동일 성격.
# 1순위: data/krx_gold_price.csv (실제 KRX 금현물 일별 종가, 원/g — 가장 정확한 과거 히스토리)
# 연장(CSV 마지막일 이후) 우선순위 — 접합점 레벨 비율보정 후 이어붙임:
#   (a) data/krx_gold_recent.csv = 411060(ACE KRX금현물, 환노출) 일별 종가.
#       GitHub Actions(update_gold_kr.py)가 매일 갱신·커밋 → raw URL로 읽어 라이브 최신 유지.
#       실제 KRX 금시장에 연동된 실물 ETF라, 아래 국제금 프록시보다 KRX 금값을 훨씬 정확히 추종.
#   (b) 폴백: FDR 국제금 GC=F × USD/KRW ÷ 31.1035 (411060을 못 받을 때만).
# ※ 전략은 '수익률'만 쓰므로 스팟(원/g) vs ETF(원/좌) 단위 차이는 접합 factor로 흡수됨(무영향).
# ⚠️ 반드시 '환노출' 금. 환헤지(H) 금 ETF(132030 등)는 성격이 다름 → 411060(환노출) 사용.
# 반환: pd.Series(index=DatetimeIndex). 데이터 없으면 빈 Series.
# ==========================================
_GOLD_RECENT_RAW = ("https://raw.githubusercontent.com/rlaehrnr/my_quantum_jump/main/"
                    "data/krx_gold_recent.csv")

@st.cache_data(ttl="6h", show_spinner=False)
def get_gold_krw_daily():
    """KRX 금(환노출) 일별 종가 Series. KRX 스팟 CSV(과거) + 411060(KRX 금현물 ETF) 연장."""
    import os, io, urllib.request

    def _read_gold_csv_text(text):
        r = pd.read_csv(io.StringIO(text))
        r['날짜'] = pd.to_datetime(r['날짜'])
        s = r.set_index('날짜')['종가'].astype(float).sort_index()
        return s[s > 0].dropna()

    # ── KRX 실제 스팟 일별 CSV (과거 정확, 원/g) ──
    csv_daily = None
    try:
        path = 'data/krx_gold_price.csv'
        if os.path.exists(path):
            with open(path, encoding='utf-8-sig') as f:
                csv_daily = _read_gold_csv_text(f.read())
    except Exception as e:
        print(f"⚠️ get_gold_krw_daily 스팟 CSV 오류: {e}")

    # ── 연장 소스 1순위: 411060(ACE KRX금현물, 환노출) — raw URL(라이브) → 로컬 폴백 ──
    ext = None
    try:
        txt = urllib.request.urlopen(_GOLD_RECENT_RAW, timeout=10).read().decode('utf-8-sig')
        ext = _read_gold_csv_text(txt)
    except Exception:
        ext = None
    if ext is None or ext.empty:
        try:
            p2 = 'data/krx_gold_recent.csv'
            if os.path.exists(p2):
                with open(p2, encoding='utf-8-sig') as f:
                    ext = _read_gold_csv_text(f.read())
        except Exception:
            ext = None

    # ── 연장 소스 2순위(폴백): FDR 국제금 × 원달러 프록시 (411060 못 받을 때만) ──
    if ext is None or ext.empty:
        try:
            import FinanceDataReader as fdr
            gold = fdr.DataReader('GC=F', '2003-01-01')['Close'].dropna()   # USD/oz
            fx = fdr.DataReader('USD/KRW', '2003-01-01')['Close'].dropna()  # 원/달러
            if not gold.empty and not fx.empty:
                gd = pd.DataFrame({'g': gold, 'fx': fx})
                gd.index = pd.to_datetime(gd.index)
                gd = gd.sort_index().ffill().dropna()
                ext = (gd['g'] * gd['fx'] / 31.1035).dropna()
        except Exception as e:
            print(f"⚠️ get_gold_krw_daily FDR 폴백 오류: {e}")
            ext = None

    # ── 결합: 스팟 CSV(과거) + 연장(접합점 레벨 비율보정) ──
    if csv_daily is not None and not csv_daily.empty:
        if ext is not None and not ext.empty:
            last = csv_daily.index.max()
            ref = ext[ext.index <= last]
            tail = ext[ext.index > last]
            if not tail.empty and not ref.empty and ref.iloc[-1] > 0:
                factor = csv_daily.iloc[-1] / ref.iloc[-1]  # 접합점 레벨 정합
                csv_daily = pd.concat([csv_daily, tail * factor])
        return csv_daily.sort_index()

    if ext is not None and not ext.empty:
        return ext.sort_index()
    return pd.Series(dtype=float)


# ==========================================
# 🥇 금(환노출) 월말 가격 · 수익률 (일별에서 월말 집계)
# 반환: DataFrame(index='YYYY-MM', columns=['price','ret'])
# ==========================================
@st.cache_data(ttl="6h", show_spinner=False)
def get_gold_krw_monthly():
    """금(환노출, 원/g) 월말 가격·수익률(%) DataFrame 반환."""
    daily = get_gold_krw_daily()
    if daily is None or daily.empty:
        return pd.DataFrame(columns=['price', 'ret'])
    monthly = daily.groupby(daily.index.to_period('M')).last()
    out = monthly.to_frame('price')
    out.index = out.index.astype(str)  # 'YYYY-MM'
    out['ret'] = out['price'].pct_change() * 100.0
    return out


# ==========================================
# 🥇 금 월별 수익률 (필터 없음 — 방어 시 무조건 금 보유)
#
# 정렬(미래참조 없음):
#   ret[m] = '투자월 m' 한 달 동안의 금 수익률(%) = price[m] / price[m-1] - 1
#   주식 '이번달수익률'과 동일 기간(m-1 월말 매수 → m 월말)에 맞춰져 있음.
#   ※ 절대 .shift(-1)/.shift(+1) 추가 금지 — 그 자체로 한 달 어긋남.
# 반환: {'YYYY-MM': 월수익률(%) or None}
# ==========================================
@st.cache_data(ttl="6h", show_spinner=False)
def get_gold_returns():
    """금(KRX 환노출) 월별 수익률(%) dict. ret[m] = 그 달(m) 보유 시 수익률."""
    gdf = get_gold_krw_monthly()  # DataFrame[price, ret], ret = price.pct_change()*100
    if gdf is None or gdf.empty:
        return {}
    out = {}
    for ym, r in gdf['ret'].items():
        out[str(ym)] = (None if pd.isna(r) else float(r))
    return out


# ==========================================
# 🥇 금 N개월 이동평균선 마켓타이밍 (백테스트용)
#
# 목적: 방어(투자중지) 구간에서 '무조건 금 보유' 대신,
#       금이 N개월 이동평균선 아래이면 금 매수를 중지하고 현금(0%)을 보유.
#
# 정렬(미래참조 없음):
#   투자월 m의 판단 기준 = 직전 월(m-1) 월말 종가 vs 그 시점까지의 N개월 이동평균.
#   → m월 금수익률이 발생하기 '전', m-1월말 정보만으로 결정 (look-ahead 없음).
#   ※ below를 shift(1) 하는 이유: below[m]은 m월말 종가로 계산되므로,
#     m월 진입 판단에는 m-1월말 시점 값 below[m-1]을 써야 한다.
# 반환: {'YYYY-MM': True/False}. True = 금이 MA 아래 → 금 대신 현금 보유 신호.
# ==========================================
def _gold_month_end_prices():
    gold = get_gold_krw_monthly()
    if gold is None or gold.empty:
        return pd.Series(dtype=float)
    price = gold["price"].astype(float).sort_index()
    months = pd.period_range(price.index[0], price.index[-1], freq="M").astype(str)
    return price.reindex(months)


@st.cache_data(ttl="6h", show_spinner=False)
def get_gold_timing_for_backtest(gold_ma_months, *, require_consecutive=False):
    """금(KRX 환노출) N개월선 이탈 여부 dict."""
    if require_consecutive:
        price = _gold_month_end_prices()
    else:
        gold = get_gold_krw_monthly()
        price = gold["price"].astype(float) if gold is not None and not gold.empty else pd.Series(dtype=float)
    if price.empty:
        return {}
    ma = price.rolling(int(gold_ma_months)).mean()
    below = price < ma  # 각 월말 종가가 그 시점 N개월 MA 아래인가 (MA=NaN이면 False)
    below_shifted = below.shift(1)  # 투자월 m의 신호 = 직전 월(m-1) 시점 값
    if require_consecutive:
        next_month = str(pd.Period(below.index[-1], freq="M") + 1)
        below_shifted.loc[next_month] = below.iloc[-1]  # 새 달 금 종가 없이도 전달 말로 판정
    out = {}
    for ym, v in below_shifted.items():
        out[str(ym)] = (False if pd.isna(v) else bool(v))
    return out


def get_gold_month_end_ma(target_date, *, use_daily_close=False):
    """월말 종가와 이동평균. 미리보기에는 기준일 종가를 월말 값으로 가정한다."""
    target_date = pd.Timestamp(target_date)
    month = target_date.strftime("%Y-%m")
    price = _gold_month_end_prices()
    if use_daily_close:
        price.loc[month] = get_gold_krw_daily().get(target_date.normalize(), float("nan"))
    if month not in price.index or pd.isna(price.loc[month]):
        return 0.0, {}
    price = price.loc[:month]
    return price.iloc[-1], {n: price.rolling(n).mean().iloc[-1] for n in (4, 5, 6, 10, 12)}


@st.cache_data(ttl=3600, show_spinner=False)
def get_kospi_inverse_daily():
    """로봇 CSV를 우선 사용하고 최신 시세가 필요할 때 원천을 조회한다."""
    try:
        local = read_inverse_daily()
    except (OSError, KeyError, ValueError):
        local = pd.Series(dtype=float)
    if not local.empty:
        recent = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None).normalize() - pd.Timedelta(days=1)
        if local.index[-1] >= recent:
            return local
    try:
        fresh = fetch_inverse_daily()
        if not fresh.empty and local.index.isin(fresh.index).all():
            return fresh
    except (OSError, ValueError, SyntaxError, IndexError, TypeError) as exc:
        print(f"⚠️ KODEX 인버스 시세 조회 실패: {exc}")
    return local


def get_kospi_inverse_returns():
    """직전 월말 종가가 있는 월의 실제 ETF 가격수익률(%)."""
    daily = get_kospi_inverse_daily()
    if daily.empty:
        return {}
    monthly = daily.groupby(daily.index.to_period("M")).last()
    last_day = daily.index[-1]
    if monthly.index[-1] < pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None).to_period("M"):
        try:
            market = _load_kospi_index()
            sessions = market.index[market.index.to_period("M") == monthly.index[-1]]
            if len(sessions) and sessions.max() > last_day:
                monthly.iloc[-1] = float("nan")
        except Exception:
            pass
    full_index = pd.period_range(monthly.index[0], monthly.index[-1], freq="M")
    returns = monthly.reindex(full_index).pct_change(fill_method=None).dropna() * 100
    return {str(month): ret for month, ret in returns.items()}


# ==========================================
# 🥇 국내 금(KRX 환노출) 현재가·이동평균선 (실시간/월별 상세 표시용)
#
# get_kospi_ma_all / get_kosdaq_ma_all과 동일한 구조·거래일 기준.
#   4개월=80, 5=100, 6=120, 10=200, 12=240 거래일 rolling.
# 데이터는 get_gold_krw_daily()(KRX 스팟 CSV + 411060 연장, 원/g 상당) 사용.
# 반환: (현재가, {4,5,6,10,12: MA값}). 에러/무데이터 시 (0, {}).
# ==========================================
@st.cache_data(ttl=3600, show_spinner=False)
def get_gold_ma_all(target_date_str):
    """특정 날짜 기준 국내 금(환노출) 현재가와 이동평균선 값들."""
    try:
        daily = get_gold_krw_daily()  # pd.Series(index=DatetimeIndex)
        if daily is None or daily.empty:
            return 0, {}
        target_date = pd.to_datetime(target_date_str)
        s = daily[daily.index <= target_date]
        if s.empty:
            return 0, {}
        curr_p = float(s.iloc[-1])
        mas = {
            4: round(s.rolling(80).mean().iloc[-1], 2),
            5: round(s.rolling(100).mean().iloc[-1], 2),
            6: round(s.rolling(120).mean().iloc[-1], 2),
            10: round(s.rolling(200).mean().iloc[-1], 2),
            12: round(s.rolling(240).mean().iloc[-1], 2),
        }
        return curr_p, mas
    except Exception as e:
        print(f"⚠️ get_gold_ma_all({target_date_str}) 오류: {e}")
        return 0, {}


# ==========================================
# KOSPI 마켓타이밍 (백테스트용)
# 
# 핵심 수정 사항 (look-ahead bias 제거):
# 1. 전역 _CACHE 대신 @st.cache_data 사용 (위 _load_kospi_index)
# 2. df_korea가 주어지면 실제 종목선정일 기준으로 정확히 MA 비교
# 3. df_korea 없으면 폴백 — 매 달 마지막 거래일 기준
# ==========================================
def get_kospi_timing_for_backtest(ma_months, df_korea=None):
    """
    KOSPI 이동평균선 이탈 여부를 timing_dict로 반환.
    
    Args:
        ma_months: 이동평균 기간 (월). 6 → 120거래일 (6*20)
        df_korea: 한국 데이터프레임 (옵션). 있으면 실제 종목선정일에 맞춰 정확히 계산.
    
    Returns:
        dict: {'YYYY-MM': True/False}. True면 MA 이탈 = 현금 보유 신호.
    """
    try:
        df = _load_kospi_index().copy()
        if df.empty: return {}
        
        ma_days = ma_months * 20  # 한 달 ≈ 20거래일
        df['MA'] = df['Close'].rolling(ma_days).mean()
        df['Is_Below'] = df['Close'] < df['MA']
        
        timing_dict = {}
        
        # === Path A: df_korea에 '종목선정일' 컬럼 있으면 정확히 매칭 ===
        if df_korea is not None and '종목선정일' in df_korea.columns:
            for ym in sorted(df_korea['투자월'].dropna().unique()):
                month_data = df_korea[df_korea['투자월'] == ym]
                if month_data.empty:
                    timing_dict[ym] = False
                    continue
                
                sel_date = pd.to_datetime(month_data['종목선정일'].iloc[0])
                avail = df[df.index <= sel_date]
                if len(avail) < ma_days:
                    timing_dict[ym] = False
                    continue
                
                price = avail['Close'].iloc[-1]
                ma = avail['MA'].iloc[-1]
                timing_dict[ym] = False if pd.isna(ma) else bool(price < ma)
            return timing_dict
        
        # === Path B: 폴백 — 매 달의 마지막 거래일 기준 ===
        # 각 거래일을 보고 "다음 거래일이 다른 달이면 이 날이 그 달의 마지막 거래일"
        next_dates = pd.Series(df.index).shift(-1)
        for i in range(len(df) - 1):
            curr_date = df.index[i]
            next_date = next_dates.iloc[i]
            if pd.isna(next_date):
                continue
            if next_date.month != curr_date.month or next_date.year != curr_date.year:
                # curr_date가 그 달의 마지막 거래일 → 다음 달의 종목선정일
                target_ym = next_date.strftime('%Y-%m')
                price = df['Close'].iloc[i]
                ma = df['MA'].iloc[i]
                if pd.notna(ma):
                    timing_dict[target_ym] = bool(price < ma)
        
        return timing_dict
    
    except Exception as e:
        print(f"⚠️ get_kospi_timing_for_backtest 오류: {e}")
        return {}


def get_strategy_stocks_korea(df):
    """
    현재 시점 전략 종목 선정 (실시간 데이터에 적용).
    
    Returns:
        (전체 df, 퍼펙트 종목, 달리는말 종목)
    
    NaN 처리: NaN >= 분위수는 False, NaN > 0도 False 이므로 자동 제외됨.
    별도 dropna 없이도 신규 상장 종목은 마스크에서 자연스럽게 빠짐.
    """
    q30 = {c: df[c].quantile(0.7) for c in ['1개월(%)', '3개월(%)', '6개월(%)', '12개월(%)']}
    
    # 퍼펙트 상승: 1/3/6/12개월 모두 상위 30% & 모두 양수
    perf_mask = (df['1개월(%)'] >= q30['1개월(%)']) & (df['1개월(%)'] > 0) & \
                (df['3개월(%)'] >= q30['3개월(%)']) & (df['3개월(%)'] > 0) & \
                (df['6개월(%)'] >= q30['6개월(%)']) & (df['6개월(%)'] > 0) & \
                (df['12개월(%)'] >= q30['12개월(%)']) & (df['12개월(%)'] > 0)
    df_perf = df[perf_mask].sort_values('3개월(%)', ascending=False).copy()
    
    # 달리는 말: 12개월 상위 30% & 1개월 상위 10%
    spec_mask = (df['12개월(%)'] >= q30['12개월(%)']) & \
                (df['1개월(%)'] >= df['1개월(%)'].quantile(0.9))
    df_spec = df[spec_mask].sort_values('1개월(%)', ascending=False).copy()
    
    return df.copy(), df_perf, df_spec


KOREA_GOLD_DEFENSE_MA_MONTHS = 6
KOSPI_USE_INVERSE = True  # 라이브와 백테스트 화면의 공통 기본값
GOLD_CHART_URL = "https://m.stock.naver.com/fchart/marketindex/metals/M04020000"


def get_gold_defense_allocation(gold_curr, gold_ma_6):
    """금이 6개월선 아래면 현금 100, 그 외에는 금 100."""
    gold_below_6 = (gold_curr > 0) and (gold_curr < gold_ma_6)
    return "현금 100" if gold_below_6 else "금 100"


def _kospi200_universe(frame):
    cap = '시가총액(억)' if '시가총액(억)' in frame.columns else '시가총액'
    return frame.sort_values(cap, ascending=False).head(200) if cap in frame.columns else frame


def _kospi_breadth_counts(frame):
    return tuple(int(pd.to_numeric(frame[col], errors="coerce").lt(0).sum())
                 if col in frame.columns else 0 for col in ('1개월(%)', '3개월(%)'))


def _kospi_breadth_is_weak(counts):
    return min(counts) >= 100


def _kospi_defense_asset(gold_below, is_extension, inverse_available):
    """직접 방어 중 금선 아래에서만 1배 인버스를 허용한다."""
    if not gold_below:
        return '금'
    return '인버스' if inverse_available and not is_extension else '현금'


def get_gold_chart_link(display_value):
    """네이버 국내 금 현재가 차트 링크에 화면 표시값을 붙인다."""
    return f"{GOLD_CHART_URL}#{display_value}"


def get_korea_market_status(df_month, df_previous=None, *, preview_date=None):
    """월간 운용 및 데일리 순위 미리보기에 같은 투자/중지 기준을 적용한다.

    월간 운용 판정은 직전 월말 종목선정일 기준으로 한 달 내내 고정된다.
    데일리 미리보기는 순위 기준일을 다음 달의 종목선정일로 가정한다.
      - 하락장:      1개월 & 3개월 수익률이 음수인 종목이 각각 100개 이상
      - 6개월선 이탈: KOSPI 종가 < 120일(6개월) 이동평균
      - 둘 중 하나라도 참이면 투자 중지
    직접 방어의 금선 이탈에 1배 인버스를 사용하고, 하락장 후 연장에는 현금을 사용한다.

    Args:
        df_month: 한 투자월치 월간 데이터 또는 미리보기 기준일의 데일리 순위
        df_previous: 연장 판단에 사용할 직전 투자월 데이터
        preview_date: 데일리 순위 기준일. 지정하면 다음 달의 운용을 미리 판정한다.

    Returns:
        dict 또는 None(빈 입력). 키:
          stop(bool), reason(str), status(str), defense_alloc(str),
          is_bad_market, is_below_ma, neg_1m, neg_3m, base_date,
          kospi_curr, kospi_mas(dict)
    """
    if df_month is None or df_month.empty:
        return None
    if preview_date is not None:
        base_date = preview_date
    else:
        base_date = (df_month['종목선정일'].iloc[0] if '종목선정일' in df_month.columns
                     and not pd.isna(df_month['종목선정일'].iloc[0])
                     else datetime.today().strftime('%Y-%m-%d'))

    neg_1m, neg_3m = _kospi_breadth_counts(_kospi200_universe(df_month))
    is_bad_market = _kospi_breadth_is_weak((neg_1m, neg_3m))

    kospi_curr, kospi_mas = get_kospi_ma_all(base_date)
    is_below_ma = (kospi_curr > 0) and (kospi_curr < kospi_mas.get(6, 0))

    selection_month = pd.Period(base_date, freq="M")
    month = str(selection_month + 1)
    if preview_date is None and '투자월' in df_month:
        month = df_month['투자월'].iloc[0]
    prev_breadth = (
        df_previous is not None and not df_previous.empty and '투자월' in df_previous
        and df_previous['투자월'].eq(str(pd.Period(month, freq="M") - 1)).all()
        and _kospi_breadth_is_weak(_kospi_breadth_counts(_kospi200_universe(df_previous)))
    )
    is_direct = is_bad_market or is_below_ma
    is_extension = not is_direct and prev_breadth
    stop = is_direct or is_extension
    if preview_date is not None:
        gold_curr, gold_mas = get_gold_month_end_ma(base_date, use_daily_close=True)
    else:
        gold_curr, gold_mas = get_gold_month_end_ma(selection_month.end_time)
    gold_ma = gold_mas.get(KOREA_GOLD_DEFENSE_MA_MONTHS, float("nan"))
    gold_below = gold_curr > 0 and gold_curr < gold_ma
    asset = _kospi_defense_asset(
        gold_below, is_extension, KOSPI_USE_INVERSE and str(month) >= KOSPI_INVERSE_FIRST_MONTH,
    ) if gold_curr > 0 else '현금'
    if preview_date is not None and pd.isna(gold_ma):
        asset = None
    defense_alloc = f"{asset} 100" if asset else "금 자료 대기"

    reason = (("하락장" if is_bad_market else "")
              + (" + " if is_bad_market and is_below_ma else "")
              + ("6개월선 이탈" if is_below_ma else "")) or ("하락장 연장" if is_extension else "안전")
    status = f"🛑 투자 중지 ({defense_alloc})" if stop else "✅ 투자 진행"

    return {
        'stop': stop, 'reason': reason, 'status': status, 'defense_alloc': defense_alloc,
        'defense_asset': asset if stop else None, 'is_extension': is_extension,
        'is_bad_market': is_bad_market, 'is_below_ma': is_below_ma,
        'neg_1m': neg_1m, 'neg_3m': neg_3m, 'base_date': base_date,
        'kospi_curr': kospi_curr, 'kospi_mas': kospi_mas,
        'gold_curr': gold_curr, 'gold_mas': gold_mas,
    }


# ==========================================
# 💡 백테스트: KOSPI 200 전용
# 
# K200 모드의 특징:
# - 매월 시총 상위 200위만 사용 (m_data.sort_values(...).head(200))
# - 하락 종목 100개 이상이면 현금 (방어기제 OR 마켓타이밍 조건)
# 
# 거래비용:
# - trading_cost_pct: 편도 거래비용 (%). 기본 0.25%.
# - 풀 리밸런싱 가정 → 매월 매수+매도 양방향 발생 = 비용 × 2
# - 현금 보유 달에는 비용 0 (단, 진입/이탈 시 한 번은 발생하나 단순화 위해 무시)
# ==========================================
def run_backtest_k200(df, start_year, end_year, ma_months, apply_timing, 
                     rank_p, rank_s, perf_pct, spec_12m_pct,
                     trading_cost_pct=0.25, gold_returns=None, use_gold=False,
                     use_gold_ma=False, gold_ma_months=KOREA_GOLD_DEFENSE_MA_MONTHS, *,
                     use_inverse=False, inverse_returns=None):
    """
    Args:
        df: 한국 데이터프레임
        start_year, end_year: 백테스트 기간
        ma_months: MA 기간 (월)
        apply_timing: 마켓타이밍 적용 여부
        rank_p: 퍼펙트 종목 순위 범위 (예: (1, 5) = 1~5위)
        rank_s: 달리는말 종목 순위 범위
        perf_pct: 퍼펙트 컷오프 (%) — 30 = 상위 30%
        spec_12m_pct: 달리는말 12개월 컷오프 (%)
        trading_cost_pct: 편도 거래비용 (%). 기본 0.25%. 0이면 비용 무시.
        gold_returns: {'YYYY-MM': 월수익률(%)} get_gold_returns() 결과.
        use_gold: True면 '방어(투자중지)' 구간을 현금(0%) 대신 금으로 보유.
                  추가로, 직전 달이 '하락장' 포함 사유로 방어였으면 재개 첫 달도 금 1개월 연장.
        use_gold_ma: True면(그리고 use_gold=True) 방어 구간이라도 금이 N개월 이동평균선
                     아래이면 금 매수를 중지하고 현금(0%)을 보유.
        gold_ma_months: 금 이동평균 기간(월). use_gold_ma=True일 때만 사용.
        use_inverse: 금선 이탈로 인한 직접 방어 현금을 1배 인버스로 대체.
        inverse_returns: 월별 실제 ETF 수익률(%). 미상장·결측 월은 현금.

    Returns:
        (df_res, df_trades, df_counterfactual)
        df_counterfactual: 각 전략별로 '실제 수익률' 옆에 '방어 대신 공격했다면의 수익률'과
                            '공격−방어 차이' 컬럼을 추가한 확장 월별 DataFrame (엑셀 리포트용).
    """
    timing_dict = get_kospi_timing_for_backtest(ma_months, df_korea=df) if apply_timing else {}
    records, trade_logs, records_full = [], [], []
    
    # 거래비용: 매월 풀 리밸런싱 가정 → 왕복 = 편도 × 2
    cost_pct = trading_cost_pct * 2.0  # 매월 차감되는 비용 (%)

    # 🥇 금 오버레이용: 직전 '처리된' 달의 원시(raw) 신호 추적
    #    (raw = 금 오버레이 적용 전의 순수 마켓타이밍 신호)
    gold_ret_map = gold_returns if isinstance(gold_returns, dict) else {}
    use_inverse = use_inverse and apply_timing and use_gold and use_gold_ma
    inverse_ret_map = inverse_returns if isinstance(inverse_returns, dict) else {}
    previous_breadth = False
    previous_month = None
    if use_inverse:
        previous_month = f"{start_year - 1}-12"
        warmup = _kospi200_universe(df[df['투자월'] == previous_month])
        previous_breadth = _kospi_breadth_is_weak(_kospi_breadth_counts(warmup))

    # 🥇 금 N개월선 이탈 신호 맵 (use_gold_ma=True일 때만). True면 방어 구간에서 금 대신 현금.
    gold_below_map = {}
    if use_gold and use_gold_ma:
        gold_below_map = (get_gold_timing_for_backtest(gold_ma_months, require_consecutive=True) if use_inverse
                          else get_gold_timing_for_backtest(gold_ma_months))

    for m in sorted(df['투자월'].dropna().unique()):
        m_yr = int(m.split('-')[0])
        if not (start_year <= m_yr <= end_year): continue
        m_data = df[df['투자월'] == m].copy()
        if m_data.empty: continue

        # [K200 전용] 시총 상위 200위 자르기
        m_data = _kospi200_universe(m_data)

        ret_col = '다음달수익률(%)' if '다음달수익률(%)' in m_data.columns else '이번달수익률'
        is_below_ma = timing_dict.get(m, False)
        
        # [K200 전용] 하락 종목 100개 이상 시 현금 방어
        is_bad_market = _kospi_breadth_is_weak(_kospi_breadth_counts(m_data))
        
        mult = 0.0 if (apply_timing and (is_bad_market or is_below_ma)) else 1.0
        q_p, q_s = 1.0 - (perf_pct / 100.0), 1.0 - (spec_12m_pct / 100.0)

        # 퍼펙트 상승: 1/3/6/12개월 모두 상위 (1-q_p) & 모두 양수
        cond_p = (m_data['1개월(%)']>=m_data['1개월(%)'].quantile(q_p)) & (m_data['3개월(%)']>=m_data['3개월(%)'].quantile(q_p)) & \
                 (m_data['6개월(%)']>=m_data['6개월(%)'].quantile(q_p)) & (m_data['12개월(%)']>=m_data['12개월(%)'].quantile(q_p)) & \
                 (m_data['1개월(%)']>0) & (m_data['3개월(%)']>0) & (m_data['6개월(%)']>0) & (m_data['12개월(%)']>0)

        # 달리는 말: 12개월 상위 + 1개월 상위 10%
        cond_s = (m_data['12개월(%)']>=m_data['12개월(%)'].quantile(q_s)) & (m_data['1개월(%)']>=m_data['1개월(%)'].quantile(0.9))

        target_p = m_data[cond_p].sort_values('3개월(%)', ascending=False).iloc[rank_p[0]-1 : rank_p[1]]
        target_s = m_data[cond_s].sort_values('1개월(%)', ascending=False).iloc[rank_s[0]-1 : rank_s[1]]

        # 각 전략 수익률 (마켓타이밍 mult 적용)
        ret_p = (target_p[ret_col].mean() * mult) if not target_p.empty else 0.0
        ret_s = (target_s[ret_col].mean() * mult) if not target_s.empty else 0.0

        # 💡 거래비용 차감 (투자 중인 달만)
        if mult > 0:
            ret_p -= cost_pct
            ret_s -= cost_pct

        # 달리는말 우선 앙상블 (B 50% + B와 중복 안 되는 A 50%)
        s_codes = target_s['종목코드'].tolist()
        target_p_unique = target_p[~target_p['종목코드'].isin(s_codes)]
        ret_p_unique = (target_p_unique[ret_col].mean() * mult) if not target_p_unique.empty else 0.0
        if mult > 0:
            ret_p_unique -= cost_pct
        ret_ensemble_priority = (ret_s + ret_p_unique) / 2

        # 통합 1/N (A∪B): 중복 제거 후 동일가중
        combined_codes_unique = list(set(target_p['종목코드'].tolist() + target_s['종목코드'].tolist()))
        ret_total_unique = (m_data[m_data['종목코드'].isin(combined_codes_unique)][ret_col].mean() * mult) if combined_codes_unique else 0.0
        if mult > 0:
            ret_total_unique -= cost_pct
        
        # 통합 1/N (A+B): 중복 허용 (같은 종목이 양쪽에 들어가면 2배 비중)
        combined_series_dup = pd.concat([target_p[ret_col], target_s[ret_col]])
        ret_total_dup = (combined_series_dup.mean() * mult) if not combined_series_dup.empty else 0.0
        if mult > 0:
            ret_total_dup -= cost_pct

        # ===== 🆚 카운터팩추얼: "이 달에 방어(금/현금) 대신 무조건 공격했다면" 수익률 =====
        # 종목 선정(target_p/target_s)은 mult와 무관하게 동일 → mult=1로 강제 대입해 원래 공식을 그대로 재사용.
        # (원래 공식의 '거래비용은 mult>0이면 무조건 차감' 특성까지 동일하게 재현해야
        #  실제 공격 달의 '공격시_수익률'이 실제값과 정확히 일치함 — 차이 0 검증에 필수)
        atk_mult = 1.0
        atk_ret_p = (target_p[ret_col].mean() * atk_mult) if not target_p.empty else 0.0
        atk_ret_s = (target_s[ret_col].mean() * atk_mult) if not target_s.empty else 0.0
        atk_ret_p -= cost_pct
        atk_ret_s -= cost_pct

        atk_ret_p_unique = (target_p_unique[ret_col].mean() * atk_mult) if not target_p_unique.empty else 0.0
        atk_ret_p_unique -= cost_pct
        atk_ret_ensemble_priority = (atk_ret_s + atk_ret_p_unique) / 2

        atk_ret_total_unique = (m_data[m_data['종목코드'].isin(combined_codes_unique)][ret_col].mean() * atk_mult) if combined_codes_unique else 0.0
        atk_ret_total_unique -= cost_pct

        atk_ret_total_dup = (combined_series_dup.mean() * atk_mult) if not combined_series_dup.empty else 0.0
        atk_ret_total_dup -= cost_pct

        # 💡 중지 사유 텍스트 생성 (엑셀 리포트용) — 금 오버레이 전의 '원시(raw)' 사유
        if not apply_timing:
            raw_reason = ""
        elif mult > 0:
            raw_reason = ""
        else:
            parts = []
            if is_bad_market: parts.append("하락장")
            if is_below_ma: parts.append(f"{ma_months}개월선 이탈")
            raw_reason = " + ".join(parts) if parts else ""

        # ===== 🥇 금 방어 오버레이 =====
        raw_invested = (mult > 0)                       # 순수 주식 투자 신호
        is_defense = (not raw_invested)                 # 이번 달 방어(투자중지)?
        # 직전 달이 '하락장' 포함 사유로 방어였고, 이번 달은 재개 신호 → 금 1개월 연장
        consecutive = not use_inverse or previous_month == str(pd.Period(m, freq="M") - 1)
        is_extension = use_gold and raw_invested and previous_breadth and consecutive
        is_gold = use_gold and (is_defense or is_extension)

        # 전략별 수익(%) 묶음
        strat_vals = {
            f'🔥 퍼펙트 상승 ({rank_p[0]}~{rank_p[1]}위)': ret_p,
            f'🐎 달리는 말 ({rank_s[0]}~{rank_s[1]}위)': ret_s,
            '앙상블 (50:50 전략)': (ret_p + ret_s) / 2,
            '앙상블 (달리는말 우선 50:50)': ret_ensemble_priority,
            '통합 전략 (중복 제외 1/N)': ret_total_unique,
            '통합 전략 (중복 인정 1/N)': ret_total_dup,
        }

        # 💡 카운터팩추얼 값 (gold 오버레이 전에 미리 스냅샷 — strat_vals는 아래서 gold로 덮어써질 수 있음)
        atk_strat_vals = {
            f'🔥 퍼펙트 상승 ({rank_p[0]}~{rank_p[1]}위)': atk_ret_p,
            f'🐎 달리는 말 ({rank_s[0]}~{rank_s[1]}위)': atk_ret_s,
            '앙상블 (50:50 전략)': (atk_ret_p + atk_ret_s) / 2,
            '앙상블 (달리는말 우선 50:50)': atk_ret_ensemble_priority,
            '통합 전략 (중복 제외 1/N)': atk_ret_total_unique,
            '통합 전략 (중복 인정 1/N)': atk_ret_total_dup,
        }

        if is_gold:
            # 🥇 금 N개월선 이탈 시 현금 보유 (use_gold_ma=True일 때만 판단)
            gold_below = bool(gold_below_map.get(m, False)) if use_gold_ma else False

            if gold_below:
                inverse_ret = inverse_ret_map.get(m)
                inverse_requested = use_inverse and not is_extension
                defense_asset = _kospi_defense_asset(
                    gold_below, is_extension,
                    inverse_requested and m >= KOSPI_INVERSE_FIRST_MONTH and pd.notna(inverse_ret),
                )
                net_ret = float(inverse_ret) - cost_pct if defense_asset == '인버스' else 0.0
                for kc in strat_vals:
                    strat_vals[kc] = net_ret
                target = defense_asset
                if inverse_requested and defense_asset == '현금':
                    target = "현금(인버스 종가 없음)"
                _ma_tag = f"(금 {gold_ma_months}M선이탈→{target})"
                if is_extension:
                    rec_reason = f"하락장 연장 {_ma_tag}"
                else:
                    rec_reason = (raw_reason + f" {_ma_tag}") if raw_reason else f"방어 {_ma_tag}"
                gold_log = (KOSPI_INVERSE_NAME, round(net_ret, 2)) if defense_asset == '인버스' else ('현금(금 MA이탈)', 0.0)
            else:
                gv = gold_ret_map.get(m)
                g_ret = None if (gv is None or pd.isna(gv)) else float(gv)

                if g_ret is not None:
                    # 방어 = 금 보유 (금이 MA 위 또는 MA필터 미사용)
                    gold_ret = g_ret - cost_pct  # 금 매매도 동일 비용(편도 × 왕복) 차감
                    for kc in strat_vals:
                        strat_vals[kc] = gold_ret
                    defense_asset = '금'
                    if is_extension:
                        rec_reason = "하락장 연장 (금 투자)"
                    else:
                        rec_reason = (raw_reason + " (금 투자)") if raw_reason else "방어 (금 투자)"
                    gold_log = ('금 보유(GOLD)', round(gold_ret, 2))
                else:
                    # 금 데이터 없음(아주 초기 구간 등) → 현금(0%), 비용 없음
                    for kc in strat_vals:
                        strat_vals[kc] = 0.0
                    defense_asset = '현금'
                    if is_extension:
                        rec_reason = "하락장 연장 (금 데이터없음)"
                    else:
                        rec_reason = (raw_reason + " (금 데이터없음)") if raw_reason else "방어 (금 데이터없음)"
                    gold_log = ('현금(금데이터없음)', 0.0)
            record_invested = False  # 방어(금/현금) 달은 '주식 투자월'에서 제외
        else:
            record_invested = raw_invested
            rec_reason = raw_reason
            gold_log = None
            # 금 미사용(use_gold=False)인데 방어 달이면 현금 방어, 아니면 공격
            defense_asset = '현금' if is_defense else None

        rec = {'투자월': m, 'invested': record_invested, '중지 사유': rec_reason}
        rec.update(strat_vals)
        records.append(rec)

        # 💡 [카운터팩추얼] 엑셀 리포트용 확장 레코드: 전략명 실제 수익률 옆에
        #    '공격시(방어 대신 공격했다면) 수익률'과 '공격−방어 차이'를 함께 기록.
        #    방어(금)가 아니었던 달은 실제 = 공격시 값이라 차이는 자연스럽게 0이 됨.
        rec_full = {'투자월': m, 'invested': record_invested, '중지 사유': rec_reason, '방어_금투자여부': is_gold, '방어자산': defense_asset}
        for kc in strat_vals:
            rec_full[kc] = strat_vals[kc]
            rec_full[f'{kc} · 공격시_수익률(%)'] = atk_strat_vals[kc]
            rec_full[f'{kc} · 공격-방어_차이(%)'] = atk_strat_vals[kc] - strat_vals[kc]
        records_full.append(rec_full)

        # 거래 로그
        if is_gold:
            trade_logs.append({'투자월': m, '전략': '인버스 방어' if defense_asset == '인버스' else '금 방어', '순위': '-',
                              '종목명': gold_log[0], '수익률(%)': gold_log[1]})
        elif record_invested:
            for i, (_, r) in enumerate(target_p.iterrows()):
                trade_logs.append({'투자월': m, '전략': '퍼펙트', '순위': f"{i+rank_p[0]}위", 
                                  '종목코드': r['종목코드'], '종목명': r.get('종목명', r['종목코드']),
                                  '수익률(%)': r[ret_col]})
            for i, (_, r) in enumerate(target_s.iterrows()):
                trade_logs.append({'투자월': m, '전략': '달리는말', '순위': f"{i+rank_s[0]}위", 
                                  '종목코드': r['종목코드'], '종목명': r.get('종목명', r['종목코드']),
                                  '수익률(%)': r[ret_col]})
        else:
            trade_logs.append({'투자월': m, '전략': '마켓타이밍', '순위': '-', 
                              '종목명': '현금보유(CASH)', '수익률(%)': 0.0})

        # 다음 달 연장 판정을 위해 '원시 신호' 기준으로 갱신 (연장 달은 raw_invested=True라 체인 안 됨)
        previous_breadth = apply_timing and is_bad_market
        previous_month = m

    return pd.DataFrame(records), pd.DataFrame(trade_logs), pd.DataFrame(records_full)


# ==========================================
# 💡 백테스트: KOREA 통합 (시총 컷오프 없음)
# 
# KOREA 모드 특징:
# - 데이터에 들어있는 종목 그대로 사용 (시총 200위 자르기 X)
# - 하락 종목 100개 방어기제 없음
# - 오직 KOSPI 120일선 이탈만 마켓타이밍으로 사용
# ==========================================
def run_backtest_korea(df, start_year, end_year, ma_months, apply_timing, 
                      rank_p, rank_s, perf_pct, spec_12m_pct,
                      trading_cost_pct=0.25):
    """
    KOREA 통합 백테스트. 인자는 run_backtest_k200과 동일.
    trading_cost_pct: 편도 거래비용 (%). 기본 0.25%.
    """
    timing_dict = get_kospi_timing_for_backtest(ma_months, df_korea=df) if apply_timing else {}
    records, trade_logs = [], []
    cost_pct = trading_cost_pct * 2.0
    
    for m in sorted(df['투자월'].dropna().unique()):
        m_yr = int(m.split('-')[0])
        if not (start_year <= m_yr <= end_year): continue
        m_data = df[df['투자월'] == m].copy()
        if m_data.empty: continue

        ret_col = '다음달수익률(%)' if '다음달수익률(%)' in m_data.columns else '이번달수익률'
        is_below_ma = timing_dict.get(m, False)
        
        # [KOREA 전용] 오직 KOSPI 이평선만 마켓타이밍으로 사용
        mult = 0.0 if (apply_timing and is_below_ma) else 1.0
        q_p, q_s = 1.0 - (perf_pct / 100.0), 1.0 - (spec_12m_pct / 100.0)

        cond_p = (m_data['1개월(%)']>=m_data['1개월(%)'].quantile(q_p)) & (m_data['3개월(%)']>=m_data['3개월(%)'].quantile(q_p)) & \
                 (m_data['6개월(%)']>=m_data['6개월(%)'].quantile(q_p)) & (m_data['12개월(%)']>=m_data['12개월(%)'].quantile(q_p)) & \
                 (m_data['1개월(%)']>0) & (m_data['3개월(%)']>0) & (m_data['6개월(%)']>0) & (m_data['12개월(%)']>0)

        cond_s = (m_data['12개월(%)']>=m_data['12개월(%)'].quantile(q_s)) & (m_data['1개월(%)']>=m_data['1개월(%)'].quantile(0.9))

        target_p = m_data[cond_p].sort_values('3개월(%)', ascending=False).iloc[rank_p[0]-1 : rank_p[1]]
        target_s = m_data[cond_s].sort_values('1개월(%)', ascending=False).iloc[rank_s[0]-1 : rank_s[1]]

        ret_p = (target_p[ret_col].mean() * mult) if not target_p.empty else 0.0
        ret_s = (target_s[ret_col].mean() * mult) if not target_s.empty else 0.0

        if mult > 0:
            ret_p -= cost_pct
            ret_s -= cost_pct

        s_codes = target_s['종목코드'].tolist()
        target_p_unique = target_p[~target_p['종목코드'].isin(s_codes)]
        ret_p_unique = (target_p_unique[ret_col].mean() * mult) if not target_p_unique.empty else 0.0
        if mult > 0:
            ret_p_unique -= cost_pct
        ret_ensemble_priority = (ret_s + ret_p_unique) / 2

        combined_codes_unique = list(set(target_p['종목코드'].tolist() + target_s['종목코드'].tolist()))
        ret_total_unique = (m_data[m_data['종목코드'].isin(combined_codes_unique)][ret_col].mean() * mult) if combined_codes_unique else 0.0
        if mult > 0:
            ret_total_unique -= cost_pct
        
        combined_series_dup = pd.concat([target_p[ret_col], target_s[ret_col]])
        ret_total_dup = (combined_series_dup.mean() * mult) if not combined_series_dup.empty else 0.0
        if mult > 0:
            ret_total_dup -= cost_pct

        records.append({
            '투자월': m, 'invested': mult > 0, 
            f'🔥 퍼펙트 상승 ({rank_p[0]}~{rank_p[1]}위)': ret_p, 
            f'🐎 달리는 말 ({rank_s[0]}~{rank_s[1]}위)': ret_s, 
            '앙상블 (50:50 전략)': (ret_p+ret_s)/2, 
            '앙상블 (달리는말 우선 50:50)': ret_ensemble_priority,
            '통합 전략 (중복 제외 1/N)': ret_total_unique,
            '통합 전략 (중복 인정 1/N)': ret_total_dup
        })

        if mult > 0:
            for i, (_, r) in enumerate(target_p.iterrows()):
                trade_logs.append({'투자월': m, '전략': '퍼펙트', '순위': f"{i+rank_p[0]}위", 
                                  '종목명': r.get('종목명', r['종목코드']), '수익률(%)': r[ret_col]})
            for i, (_, r) in enumerate(target_s.iterrows()):
                trade_logs.append({'투자월': m, '전략': '달리는말', '순위': f"{i+rank_s[0]}위", 
                                  '종목명': r.get('종목명', r['종목코드']), '수익률(%)': r[ret_col]})
        else:
            trade_logs.append({'투자월': m, '전략': '마켓타이밍', '순위': '-', 
                              '종목명': '현금보유(CASH)', '수익률(%)': 0.0})
            
    return pd.DataFrame(records), pd.DataFrame(trade_logs)
