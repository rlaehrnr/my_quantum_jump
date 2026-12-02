"""
6_❄️_스노우볼_포트.py
─────────────────────
동적 자산배분 전략 페이지 (탭 구성).

전략별 라이브·백테스트 탭과 계좌별 배정 조합을 비교하는 통합 포트.
각 탭 구성은 동일: 공격/방어 현황 → 신호/필터 → 백테스트 성과 + 자산곡선 + 월별 로그.
비노출 전략은 아래 HIDDEN_STRATEGIES에서 관리한다.
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import re
from html import escape

from utils.snowball import (
    load_monthly_prices, load_dividend_yield, load_slickcharts_dividend, compute_div_percentile,
    # 또 메리츠
    compute_signals, run_backtest, compute_performance, filter_backtest_years, rule_active_note,
    SIGNAL_ASSETS, OFFENSE_ASSETS, DEFENSE_ASSETS, BENCHMARKS, VIXY_SPIKE,
    # 맘·쏘 삼성
    compute_signals_so, run_backtest_so, select_so_offense,
    SO_FILTER_ASSET, SO_OFFENSE_ASSETS, SO_DEFENSE_ASSETS, SO_TOPK,
    SIGNAL_ASSETS, C1_RISK_ASSETS, VIXY_SPIKE,
    # 또 ISA (국내)
    load_ko_prices, compute_signals_ko, run_backtest_ko,
    KO_OFFENSE, KO_DEFENSE, KO_TICKER_NAMES, KO_FILTER_ASSET, KO_FILTER_WIN,
    KO_TOPK, KO_DEF_TOPK, KO_BENCHMARKS, KO_ABSMOM_WIN, KO_MOM_WINDOWS, KO_DEF_WIN,
    # 맘 ISA (국내 듀얼모멘텀)
    load_pen_prices, compute_signals_pension, run_backtest_pension,
    PEN_NASDAQ, PEN_KOSPI, PEN_OFFENSE, PEN_DEFENSE, PEN_TICKER_NAMES,
    PEN_OFF_WIN, PEN_DEF_WIN, PEN_FILTER_WIN, PEN_BENCHMARKS,
    # 쏘 연금 (국내 나스닥 단일 + cond1 위험회피)
    load_ssopen_prices, compute_signals_ssopen, run_backtest_ssopen,
    SSOPEN_NASDAQ, SSOPEN_DEFENSE, SSOPEN_DEF_WINDOWS, SSOPEN_TICKER_NAMES, SSOPEN_BENCHMARKS,
    # 또 연금 (국내 글로벌 듀얼모멘텀 + cond1)
    load_mamtax_prices, compute_signals_mamtax, run_backtest_mamtax,
    MAMTAX_OFFENSE, MAMTAX_DEFENSE, MAMTAX_TICKER_NAMES, MAMTAX_BENCHMARKS, MAMTAX_TOP_OFF,
    MAMTAX_LIVE_ALIAS, mamtax_live_ticker, mamtax_live_name, monthly_asset_correlations,
)
from utils.snowball_daily import (
    SNAPSHOTS, combine_month_performance, holding_weights, month_performance,
    preview_monthly, read_snapshot, signal_for_month,
)
from utils.ui_components import (
    format_trading_date, get_mdd_history, get_monthly_heatmap, inject_custom_css,
    render_daily_performance, render_return_attribution,
)
from utils.portfolio_report import build_combined_monthly, build_combined_excel
from utils.return_attribution import (
    combined_snowball_attribution, snowball_attribution, write_attribution_sheets,
)
from utils.snowball_balance_storage import browser_balance_storage, normalize_balance_amounts
from utils.snowball_allocation import (
    allocation_choices, compare_allocations, comparison_window, portfolio_stats,
)

st.set_page_config(page_title="스노우볼 포트", page_icon="❄️", layout="wide")
inject_custom_css()

# ==========================================
# 자산별 색상
# ==========================================
STRATEGY_NAMES = {
    'meritz': '또 메리츠',
    'so': '맘·쏘 삼성',
    'ko': '또 ISA',
    'pen': '맘 ISA',
    'ssopen': '쏘 연금',
    'mamtax': '또 연금',
}

ASSET_COLORS = {
    # 또 메리츠
    'TQQQ': '#10B981', 'USD': '#F59E0B', 'GLD': '#FBBF24', 'TLT': '#3B82F6',
    'SQQQ': '#EF4444', 'SLV': '#71717A', 'CASH': '#6B7280',
    'SPY': '#8B5CF6', 'QQQ': '#8B5CF6', 'SOXX': '#EC4899',
    # 맘 삼성
    'FAS': '#F97316', 'SOXL': '#06B6D4', 'TMF': '#3B82F6',
    'IEF': '#22C55E', 'TBT': '#A855F7', 'TIP': '#EAB308',
    # 쏘 삼성 (SPY/QQQ/GLD/IEF는 위와 공유)
    'EWY': '#F59E0B', 'FDN': '#14B8A6', 'IBB': '#A855F7', 'LIT': '#84CC16',
    'SMH': '#06B6D4', 'XLE': '#EF4444', 'XLF': '#3B82F6',
    # 또 ISA (국내 ETF, 종목코드 키)
    '379810': '#10B981', '309230': '#8B5CF6', '360750': '#6366F1', '102110': '#F59E0B',
    '130730': '#94A3B8', '152380': '#3B82F6', '332620': '#0EA5E9', '411060': '#FBBF24',
    '137610': '#84CC16', '182480': '#14B8A6',
    '217770': '#EF4444', '225130': '#F97316', '455030': '#22C55E',
    # 맘 ISA (133690 나스닥·102110 코스피는 offense, 방어 4종)
    '133690': '#10B981', '305080': '#3B82F6', '261220': '#EF4444', '329200': '#14B8A6',
    # 쏘 연금 (추가 방어: 국고채10년·SOL초단기채)
    '148070': '#0EA5E9', '469830': '#94A3B8',
    # 또 연금 (실운용 티커 기준)
    '379810': '#10B981', '278530': '#3B82F6', '283580': '#EF4444', '453870': '#F97316',
    '241180': '#14B8A6', '229200': '#A855F7', '360750': '#6366F1', '466940': '#F59E0B',
    '371160': '#EC4899', '0189B0': '#94A3B8', '455030': '#64748B',
    '218420': '#D97706', '160580': '#B45309',
}


# ==========================================
# 페이지 헤더
# ==========================================
st.markdown('''<style>
[data-testid="stPageLink-NavLink"] { padding:0 !important; margin:4px 0 20px 0 !important; }
[data-testid="stPageLink-NavLink"] p { font-size:2.2rem !important; font-weight:800 !important; line-height:1.2 !important; margin:0 !important; word-break:keep-all; }
[data-testid="stPageLink-NavLink"]:hover p { color:#93C5FD !important; }
</style>''', unsafe_allow_html=True)
from utils.three_strategy_preferences import PAGE, STRATEGY_TAB_PARAM

st.page_link(PAGE, label="❄️ 스노우볼 포트", query_params={STRATEGY_TAB_PARAM: "snowball"})


# ==========================================
# 데이터 로딩 (탭 공유)
# ==========================================
MONTHLY_DIR = 'data/snowball/monthly'

with st.spinner("데이터 로딩 중..."):
    prices = load_monthly_prices(MONTHLY_DIR)
    div_yield = load_dividend_yield(MONTHLY_DIR)

if prices.empty:
    st.error(
        f"📁 데이터 파일이 없습니다. `{MONTHLY_DIR}/` 폴더에 각 티커의 "
        f"`{{TICKER}}_과거_데이터.csv`(날짜/종가)와 `SP500_DIV.csv`를 넣어주세요."
    )
    st.stop()


# ==========================================
# 네이버 차트 링크 헬퍼
# ==========================================
# 미국 ETF 네이버 해외주식 거래소 접미사 (기본 'O'=나스닥). NYSE 등 안 열리면 여기만 수정.
NAVER_US_EXCH = {}


def naver_kr_url(code):
    return f"https://m.stock.naver.com/domestic/stock/{code}/total"


def naver_us_url(ticker):
    return f"https://m.stock.naver.com/worldstock/stock/{ticker}.{NAVER_US_EXCH.get(ticker, 'O')}/total"


def naver_code(url):
    """네이버 URL에서 코드/티커 추출 (스타일러 매칭용). URL이 아니면 원본 반환."""
    if not isinstance(url, str):
        return url
    m = re.search(r'/stock/([A-Za-z0-9]+)[./]', url)
    return m.group(1) if m else url


def naver_linkcol(df, col, us=False):
    """df[col]의 코드/티커를 네이버 URL로 바꾸고, 그 컬럼용 LinkColumn 설정을 반환."""
    df[col] = df[col].map(naver_us_url if us else naver_kr_url)
    disp = r'stock/([A-Za-z0-9]+)\.' if us else r'stock/([A-Za-z0-9]+)/'
    return {col: st.column_config.LinkColumn(col, display_text=disp)}


# ==========================================
# 공용 렌더 헬퍼
# ==========================================
def _style_asset_table(rows, active, selected_set, value_label):
    """자산 모멘텀 표 Styler. selected_set에 든 티커 행을 모드색으로 강조.

    rows: [{'자산': ticker, value_label: value(비율, 예 0.12=12%)}, ...]
    active=False면 표 전체를 흐리게.
    """
    df = (pd.DataFrame(rows)
          .sort_values(value_label, ascending=False, na_position='last')
          .reset_index(drop=True))
    df['자산'] = df['자산'].map(naver_us_url)   # 네이버 차트 링크용 URL화

    def _row_style(row):
        n = len(row)
        _code = naver_code(row['자산'])
        if active and _code in selected_set:
            c = ASSET_COLORS.get(_code, '#6B7280')
            return [f'background-color: {c}55; font-weight: 800;'] * n
        if not active:
            return ['color: #9CA3AF;'] * n
        return [''] * n

    def _fmt(v):
        return 'N/A' if pd.isna(v) else f"{v*100:+.2f}%"

    def _color(row):
        v = row[value_label]
        if pd.isna(v):
            return 'color: #9CA3AF; font-weight: bold;'
        if v > 0:
            return 'color: #FF5252; font-weight: bold;'
        if v < 0:
            return 'color: #5C9DFF; font-weight: bold;'
        return ''

    def _apply_color(dfi):
        s = pd.DataFrame('', index=dfi.index, columns=dfi.columns)
        for i in dfi.index:
            s.loc[i, value_label] = _color(dfi.loc[i])
        return s

    return (df.style
            .apply(_row_style, axis=1)
            .apply(_apply_color, axis=None)
            .format({value_label: _fmt}))


def _mode_badge(defensive, hold_display):
    """공격/방어 모드 뱃지 (full width)."""
    if defensive:
        text, color = "🛡️ 방어 모드", "#EF4444"
    else:
        text, color = "⚔️ 공격 모드", "#10B981"
    st.markdown(
        f"<div style='width:100%; background:{color}18; border:2px solid {color}; "
        f"border-radius:10px; padding:12px 20px; margin-bottom:14px; text-align:center;'>"
        f"<span style='font-size:22px; font-weight:900; color:{color}; letter-spacing:1px;'>{text}</span>"
        f"<span style='font-size:14px; color:#6B7280; margin-left:12px;'>"
        f"현재 보유: <b style='color:#E5E7EB;'>{hold_display}</b></span></div>",
        unsafe_allow_html=True,
    )


def current_holding_month():
    return pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None).to_period("M")


def preview_summary(signal, strategy, name, alias):
    def scores(values):
        if not isinstance(values, dict):
            return ""
        ranked = sorted(((ticker, score) for ticker, score in values.items() if pd.notna(score)),
                        key=lambda item: item[1], reverse=True)
        return ", ".join(f"{name(alias(ticker))} {score:+.1%}" for ticker, score in ranked)

    def risk_status(flag):
        value = signal.get(flag)
        return ("자료 없음" if pd.isna(value) else "발동" if value else "미발동")

    def values_with(keys):
        return " · ".join(f"{label} {signal[key]:+.1%}" for label, key in keys
                          if pd.notna(signal.get(key)))

    if strategy == "meritz":
        offense = scores({t: signal.get(f"ret12_{t}") for t in OFFENSE_ASSETS})
        defense = scores({t: signal.get(f"disp12_{t}") for t in DEFENSE_ASSETS})
        line = f"공격 (12M 수익률) {offense} / 방어 (12M 이격도) {defense}"
        risk = values_with((t, f"ret6_{t}") for t in SIGNAL_ASSETS)
        percentile, rank = signal.get("div_pct"), signal.get("div_rank")
        dividend = ""
        if pd.notna(percentile) and pd.notna(rank):
            dividend = f" · 하위 {percentile:.1f}% · {rank:.0f}위"
        conditions = (
            f"조건 1 {risk_status('cond1')} · 6M {risk} "
            f"(TIP·VWO·VEA 모두 음수, VIXY 음수 또는 {VIXY_SPIKE:+.0%} 이상)",
            f"조건 2 {risk_status('cond2')}{dividend} (배당수익률 하위 10%, 1위 제외)",
        )
    elif strategy == "pen":
        line = (f"공격 (6M 수익률) {scores(signal.get('offense_scores'))} / "
                f"방어 (3M 이격도) {scores(signal.get('defense_scores'))}")
        filt = values_with((("나스닥", "filt_nasdaq"), ("코스피", "filt_kospi")))
        conditions = (f"위험회피 {risk_status('risk_off')} · 6M 이격도 {filt} (하나라도 음수)",)
    elif strategy in ("ssopen", "mamtax"):
        if strategy == "ssopen":
            line = (f"공격 {name(SSOPEN_NASDAQ)} 100% / "
                    f"방어 (1+3+6+12M 합) {scores(signal.get('defense_scores'))}")
        else:
            line = (f"공격 (12M 수익률) {scores(signal.get('off_scores'))} / "
                    f"방어 (3M 이격도) {scores(signal.get('def_scores'))}")
        filt = values_with((t, f"{t}_6m") for t in SIGNAL_ASSETS)
        conditions = (f"위험회피 {risk_status('risk_off')} · 6M {filt} "
                      f"(TIP·VWO·VEA 모두 음수, VIXY 음수 또는 {VIXY_SPIKE:+.0%} 이상)",)
    else:
        return "", (signal.get("reason", "최근 종가로 계산할 수 있는 신호가 없습니다."),)
    return line, conditions


def render_month_monitor(signals, monthly, compute, tickers, market, *,
                         name=str, alias=str, us_inputs=(), use_dividend=False, strategy=""):

    """현재 보유월은 전월 확정 신호를 읽고, 잠정 월봉은 화면 안에서만 계산한다."""
    month = current_holding_month()
    daily = load_monitor_snapshot(market)
    with st.expander(f"{month.month}월 일별 수익률 · {(month + 1).month}월 선택 미리보기", expanded=True):
        st.markdown(f"**{month.month}월 보유 성과**")
        weights = holding_weights(signal_for_month(signals, month - 1), alias)
        performance = month_performance(daily, weights, month)
        if performance.empty:
            st.caption("전월 확정 신호 또는 보유 종목의 일별 종가가 준비되면 표시됩니다.")
        else:
            latest = performance.iloc[-1]
            st.metric("이번 달 누적", f'{latest["포트 누적"]:+.2%}')
            st.caption(
                f"{format_trading_date(performance.index[-1])} 종가까지 · "
                + " · ".join(f'{name(t)} {w:.0%} ({latest[f"{t} 누적"]:+.2%})' for t, w in weights.items())
            )
            price_basis = "달러 수정종가" if market == "US" else "원화 종가"
            st.caption(f"전월 마지막 거래일 종가 대비 · {price_basis} 기준 · 환율·거래비용 미포함")
            labels = {"포트 누적": "포트 누적", **{f"{t} 누적": f"{name(t)} 누적" for t in weights}}
            columns = {f"{t} 일간": f"{name(t)} 일간" for t in weights}
            render_daily_performance(performance, compute.__name__, labels | columns)

        st.markdown(f"**{(month + 1).month}월 선택 미리보기**")
        arguments = []
        # 또 ISA의 TIP은 국내 월봉 프레임에 포함되지만 가격은 미국 종가를 사용한다.
        if market == "KR" and "TIP" in tickers:
            preview = preview_monthly(monthly, daily, [t for t in tickers if t != "TIP"], month)
            tip = preview_monthly(monthly, load_monitor_snapshot("US"), ["TIP"], month)
            if preview is None or tip is None:
                st.caption("국내 ETF와 미국 TIP의 이번 달 일봉이 모두 준비되면 표시됩니다.")
                return
            provisional, price_date = preview
            provisional.loc[month, "TIP"] = tip[0].loc[month, "TIP"]
            date_label = f"한국 {price_date:%m-%d} · 미국 TIP {tip[1]:%m-%d}"
        else:
            preview = preview_monthly(monthly, daily, tickers, month)
            if preview is None:
                st.caption("전월 월봉과 이번 달 후보·필터 자산의 일봉이 모두 준비되면 표시됩니다.")
                return
            provisional, price_date = preview
            date_label = f"{'미국' if market == 'US' else '한국'} {price_date:%m-%d}"
            if us_inputs:
                us_preview = preview_monthly(prices, load_monitor_snapshot("US"), us_inputs, month)
                if us_preview is None:
                    st.caption("미국 위험회피 자산의 이번 달 일봉이 모두 준비되면 표시됩니다.")
                    return
                us_provisional, us_date = us_preview
                arguments.append(us_provisional)
                date_label += f" · 미국 {us_date:%m-%d}"
            if use_dividend:
                preview_yields = div_yield.loc[div_yield.index <= month].copy()
                quote = load_slickcharts_dividend()
                if quote and quote[0] == price_date.date():
                    day, yield_pct = quote
                    preview_yields.loc[month] = yield_pct
                    st.caption(f"S&P 500 배당수익률 {yield_pct:.2f}% · Slickcharts {day:%Y-%m-%d} 관측")
                elif pd.isna(preview_yields.get(month, np.nan)):
                    st.caption("이번 달 S&P 500 배당수익률 관측값이 들어오면 표시됩니다.")
                    return
                arguments.append(preview_yields)

        signal = signal_for_month(compute(provisional, *arguments), month)
        next_weights = holding_weights(signal, alias)
        if next_weights:
            mode = "방어" if signal["defensive"] else "공격"
            picks = " · ".join(f"{name(t)} {w:.0%}" for t, w in next_weights.items())
            st.markdown(f"**{mode} · {picks}**")
        line, conditions = preview_summary(signal, strategy, name, alias)
        if line:
            st.caption(f'<span style="font-size: calc(1em + 1px)">{escape(line)}</span>',
                       unsafe_allow_html=True)
        for condition in conditions:
            st.caption(condition)
        if next_weights:
            st.caption(f"{date_label} 종가 기준")
        elif line:
            st.caption(signal.get("reason", "선택 종목 없음"))


@st.cache_data(ttl="15m", show_spinner=False)
def load_monitor_snapshot(market):
    return read_snapshot(SNAPSHOTS[market])


def _pct(v):
    return round(v * 100, 2) if pd.notna(v) else np.nan


def build_stats_df(perf, cost_rate):
    """성과 dict → 통계 DataFrame (화면·엑셀 공용)."""
    rows = [
        ('CAGR', f"{perf['cagr']*100:.2f}%"),
        ('MDD', f"{perf['mdd']*100:.2f}%"),
        ('샤프 비율', f"{perf['sharpe']:.2f}"),
        ('Sortino', f"{perf.get('sortino', 0):.2f}"),
        ('변동성(연)', f"{perf['vol']*100:.2f}%"),
        ('누적 수익', f"{perf['cum_return']*100:,.1f}%"),
        ('승률', f"{perf.get('win_rate',0)*100:.1f}%"),
        ('공격 비중', f"{perf['offense_pct']*100:.0f}% ({perf.get('offense_months',0)}/{perf['n_months']}개월)"),
        ('종목 교체 횟수', f"{perf.get('n_switches',0)}회"),
        ('거래비용(누적)', f"{perf.get('total_cost',0)*100:.1f}%"),
        ('비용 0% 시 누적', f"{perf.get('cum_gross_return',0)*100:,.1f}%"),
    ]
    for b, v in perf.get('benchmarks', {}).items():
        rows.append((f'[벤치] {b} CAGR', f"{v['cagr']*100:.2f}%"))
        rows.append((f'[벤치] {b} MDD', f"{v['mdd']*100:.2f}%"))
    return pd.DataFrame(rows, columns=['지표', '값'])


def build_meritz_detail(signals, bt):
    """또 메리츠 월별 상세 근거표."""
    rows = []
    for _, r in bt.iterrows():
        m = pd.Period(r['signal_month'], 'M')
        s = signals.loc[m]
        rows.append({
            '보유월': r['hold_month'],
            '국면': '🛡️방어' if r['defensive'] else '⚔️공격',
            'TIP 6M': _pct(s.get('ret6_TIP')), 'VWO 6M': _pct(s.get('ret6_VWO')),
            'VEA 6M': _pct(s.get('ret6_VEA')), 'VIXY 6M': _pct(s.get('ret6_VIXY')),
            '조건1': '발동' if s.get('cond1') else '-',
            '배당(%)': round(s['div_value'], 2) if pd.notna(s.get('div_value')) else np.nan,
            '배당순위': (f"{int(s['div_rank'])}/{int(s['div_total'])}"
                       if pd.notna(s.get('div_rank')) and pd.notna(s.get('div_total')) else '-'),
            '조건2': '발동' if s.get('cond2') else '-',
            'TQQQ 12M': _pct(s.get('ret12_TQQQ')), 'USD 12M': _pct(s.get('ret12_USD')),
            'GLD 이격': _pct(s.get('disp12_GLD')), 'TLT 이격': _pct(s.get('disp12_TLT')),
            'SQQQ 이격': _pct(s.get('disp12_SQQQ')), 'SLV 이격': _pct(s.get('disp12_SLV')),
            '보유': r['hold'],
            '전략수익률(%)': round(r['ret_strategy']*100, 2),
            '누적(%)': round((r['cum_strategy']-1)*100, 1),
            '낙폭(%)': round(r['dd_strategy']*100, 1),
        })
    return pd.DataFrame(rows)


def build_meritz_detail_excel(signals, bt, prices):
    """엑셀 전용 상세표: build_meritz_detail + '방어가 아니었다면?' 반사실 컬럼.

    방어월마다 '공격이었다면 무엇을(TQQQ/USD) 보유하고 그 달 수익률이 얼마였을지'와,
    실제 방어 수익률과의 차이(방어−공격)를 덧붙인다. 공격월은 '-'.
    """
    base = build_meritz_detail(signals, bt)
    cf_hold, cf_ret, cf_diff = [], [], []
    for _, r in bt.iterrows():
        if not r['defensive']:
            cf_hold.append('-'); cf_ret.append(np.nan); cf_diff.append(np.nan)
            continue
        m = pd.Period(r['signal_month'], 'M'); nm = pd.Period(r['hold_month'], 'M')
        s = signals.loc[m]
        tqqq_v = s.get('ret12_TQQQ', np.nan); usd_v = s.get('ret12_USD', np.nan)
        pick = 'TQQQ' if (pd.notna(tqqq_v) and (pd.isna(usd_v) or tqqq_v >= usd_v)) else 'USD'
        cr = np.nan
        try:
            p0 = prices.loc[m, pick]; p1 = prices.loc[nm, pick]
            if pd.notna(p0) and pd.notna(p1) and p0 != 0:
                cr = p1 / p0 - 1.0
        except Exception:
            cr = np.nan
        cf_hold.append(pick)
        cf_ret.append(round(cr*100, 2) if pd.notna(cr) else np.nan)
        cf_diff.append(round((cr - r['ret_strategy'])*100, 2) if pd.notna(cr) else np.nan)
    base['방어대신_공격보유'] = cf_hold
    base['공격시_수익률(%)'] = cf_ret
    base['공격−방어_차이(%)'] = cf_diff   # +면 공격이 나았음(방어가 그만큼 손해), −면 방어가 이득(손실 회피)
    return base


# ──────────────────────────────────────────────────────────
# 방어월 반사실: '공격이었다면 무엇을·수익률' — 전 전략 공용 (엑셀 전용)
# ──────────────────────────────────────────────────────────
def _cf_so(s):
    scores = {t: s.get(f'score_{t}') for t in SO_OFFENSE_ASSETS if pd.notna(s.get(f'score_{t}'))}
    if not scores:
        return {}
    ranked = pd.Series(scores).sort_values(ascending=False)
    disparity = {t: s.get(f'abs_{t}', np.nan) for t in SO_OFFENSE_ASSETS}
    picks, _ = select_so_offense(ranked, disparity)
    return {t: 1.0/len(picks) for t in picks} if picks else {}


def _cf_ko(s):
    ovalid = s.get('offense_scores') or {}
    oabs = s.get('offense_absmom') or {}
    if not ovalid:
        return {}
    top = sorted(ovalid, key=ovalid.get, reverse=True)[:KO_TOPK]
    picks = [t for t in top if oabs.get(t, -1) >= 0]
    return {t: 1.0/len(picks) for t in picks} if picks else {}


def _cf_pension(s):
    ovalid = s.get('offense_scores') or {}
    return {max(ovalid, key=ovalid.get): 1.0} if ovalid else {}


def _cf_ssopen(s):
    return {SSOPEN_NASDAQ: 1.0}


def _cf_mamtax(s):
    offv = s.get('off_scores') or {}
    if not offv:
        return {}
    ranked = sorted(offv, key=offv.get, reverse=True)[:MAMTAX_TOP_OFF]
    keep = [t for t in ranked if offv[t] >= 0]
    return {t: 1.0/len(keep) for t in keep} if keep else {}


def _build_cf_excel(base_df, signals, bt, prices, cf_fn, name_fn):
    """엑셀 전용: 방어월마다 '공격이었다면 보유(비중)·그 수익률·공격−방어 차이' 3열 추가.

    각 전략 signals에 저장된 점수로 '공격이었다면의 보유'를 재구성하고,
    해당 월→다음 달 수익률을 그 전략의 prices에서 계산한다. 공격월은 '-'.
    """
    sig_by = {str(idx): row for idx, row in signals.iterrows()}
    cf_hold, cf_ret, cf_diff = [], [], []
    for _, r in bt.iterrows():
        if not r['defensive']:
            cf_hold.append('-'); cf_ret.append(np.nan); cf_diff.append(np.nan)
            continue
        s = sig_by.get(str(r['signal_month']))
        cfo = cf_fn(s) if s is not None else {}
        if not cfo:
            cf_hold.append('공격후보없음'); cf_ret.append(np.nan); cf_diff.append(np.nan)
            continue
        m = pd.Period(r['signal_month'], 'M'); nm = pd.Period(r['hold_month'], 'M')
        cr = 0.0; ok = True
        for t, w in cfo.items():
            try:
                p0 = prices.loc[m, t]; p1 = prices.loc[nm, t]
            except Exception:
                ok = False; break
            if pd.isna(p0) or pd.isna(p1) or p0 == 0:
                ok = False; break
            cr += w * (p1 / p0 - 1.0)
        if not ok:
            cf_hold.append('데이터부족'); cf_ret.append(np.nan); cf_diff.append(np.nan)
            continue
        cf_hold.append(', '.join(f"{name_fn(t)} {w*100:.0f}%" for t, w in cfo.items()))
        cf_ret.append(round(cr*100, 2))
        cf_diff.append(round((cr - r['ret_strategy'])*100, 2))
    out = base_df.copy()
    out['방어대신_공격보유'] = cf_hold
    out['공격시_수익률(%)'] = cf_ret
    out['공격−방어_차이(%)'] = cf_diff
    return out


def build_so_detail(signals, bt):
    """쏘 삼성 월별 상세 근거표 (SPY 필터 → 모멘텀 점수 → 보유 → 결과)."""
    rows = []
    for _, r in bt.iterrows():
        m = pd.Period(r['signal_month'], 'M')
        s = signals.loc[m]
        row = {
            '보유월': r['hold_month'],
            '국면': '🛡️방어' if r['defensive'] else '⚔️공격',
            'SPY 필터점수': _pct(s.get('score_SPY_filter')),
            '필터': '통과' if s.get('filter_pass') else '이탈',
            '리스크오프': 'ON' if s.get('riskoff') else '-',
        }
        for t in SO_OFFENSE_ASSETS:
            sc = s.get(f'score_{t}')
            ab = s.get(f'abs_{t}')
            # 모멘텀 점수 (4M MA 이격도) 병기 — 4M<0이면 공격 제외 대상
            row[t] = f"{_pct(sc)} ({_pct(ab)})"
        row['보유'] = r['hold']
        row['원래 상위 순위'] = s.get('rank')
        row['판정 근거'] = r['reason']
        row['전략수익률(%)'] = round(r['ret_strategy']*100, 2)
        row['누적(%)'] = round((r['cum_strategy']-1)*100, 1)
        row['낙폭(%)'] = round(r['dd_strategy']*100, 1)
        rows.append(row)
    return pd.DataFrame(rows)


def _heatmap_pivot_for_excel(df_res, col):
    """엑셀용 연×월 수익률 피벗 (스타일 없는 순수 DataFrame)."""
    t = df_res.copy()
    t['Y'] = t['투자월'].str[:4]
    t['M'] = t['투자월'].str[5:7].astype(int)
    p = t.pivot(index='Y', columns='M', values=col)
    for mm in range(1, 13):
        if mm not in p.columns:
            p[mm] = np.nan
    p = p[list(range(1, 13))]
    p.columns = [f'{mm}월' for mm in range(1, 13)]
    p['연수익률'] = p.apply(
        lambda row: ((1 + row.dropna()/100).prod() - 1) * 100 if len(row.dropna()) else np.nan, axis=1)
    return p.round(2)


def build_report_excel(settings_dict, stats_df, detail_df, df_res, cum_df, mdd_df, strat_name,
                       *, attribution=None):
    """월별 상세근거 + 히트맵 + MDD TOP10 + 누적 다중 시트 엑셀 바이트."""
    import io
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine='xlsxwriter') as w:
        set_df = pd.DataFrame(list(settings_dict.items()), columns=['설정 항목', '값'])
        set_df.to_excel(w, sheet_name='요약_통계', index=False, startrow=0)
        stats_df.to_excel(w, sheet_name='요약_통계', index=False, startrow=len(set_df) + 2)
        detail_df.to_excel(w, sheet_name='월별_상세근거', index=False)
        _heatmap_pivot_for_excel(df_res, strat_name).reset_index().to_excel(
            w, sheet_name='월별_히트맵', index=False)
        if not mdd_df.empty:
            mdd_df.to_excel(w, sheet_name='MDD_TOP10', index=False)
        cum_df.reset_index().to_excel(w, sheet_name='누적_수익', index=False)
        if attribution is not None:
            write_attribution_sheets(w, attribution, f'{strat_name} ETF')
    return out.getvalue()


def render_backtest_controls(key_prefix):
    title_col, years_col, cost_col = st.columns([2.5, 3.0, 1.1], vertical_alignment="center")
    cost_options = range(0, 51, 5)
    with cost_col:
        cost_bps = st.selectbox(
            "거래비용", options=cost_options, index=cost_options.index(25),
            format_func=lambda bps: f"{bps / 100:.2f}%", key=f"{key_prefix}_cost",
            help="새로 매수하는 비중에 적용하는 거래비용입니다.", width=130,
        )
    return title_col, years_col, cost_bps / 100


def render_bt_title(col, rule_active):
    """'📈 백테스트 성과' 제목 + 가동기간 주석을 같은 줄에 렌더.

    bt가 있어야 개월 수를 알 수 있으므로, 호출부는 컬럼을 먼저 만들어 두고
    백테스트를 돌린 뒤 이 함수로 제목을 채운다(Streamlit 컬럼은 나중에 써도 된다).
    """
    with col:
        note = ''
        if rule_active:
            _, n_active, n_total = rule_active
            note = (f" <span style='font-size:12px; font-weight:500; color:#9CA3AF;'>"
                    f"(실제가동 {n_active}개월 / 표시 {n_total}개월)</span>")
        st.markdown(f"### 📈 백테스트 성과{note}", unsafe_allow_html=True)


def select_backtest_years(bt, key_prefix, col):
    years = sorted(bt['hold_month'].str[:4].astype(int).unique())
    with col:
        if len(years) > 1:
            start, end = st.select_slider(
                "백테스트 연도 범위", options=years, value=(years[0], years[-1]),
                format_func=lambda year: f"{year}년", key=f"{key_prefix}_years",
                label_visibility="collapsed", width=460,
            )
            bt = filter_backtest_years(bt, start, end)
    st.caption(f"보유월 {bt['hold_month'].iloc[0]}~{bt['hold_month'].iloc[-1]} · {len(bt)}개월")
    return bt


def render_backtest_section(bt, perf, cost_rate, key_prefix, strat_color, strat_name,
                           detail_df, settings_dict, excel_detail_df=None,
                           rule_active=None, asset_prices=None, asset_names=None):
    """백테스트 카드 + 자산곡선 + 월별 로그 (탭 공용).

    rule_active: snowball.rule_active_note() 반환값 (note, n_active, n_total) 또는 None.
                 후보 자산 상장이 늦어 앞 구간이 '더 작은 유니버스'였던 전략에만 붙는다.
    """
    bms = perf.get('benchmarks', {})
    qqq = bms.get('QQQ')

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("CAGR", f"{perf['cagr']*100:.1f}%",
              delta=(f"vs QQQ {qqq['cagr']*100:.1f}%" if qqq else None))
    c2.metric("MDD", f"{perf['mdd']*100:.1f}%",
              delta=(f"vs QQQ {qqq['mdd']*100:.1f}%" if qqq else None), delta_color="inverse")
    c3.metric("샤프 비율", f"{perf['sharpe']:.2f}",
              delta=(f"vs QQQ {qqq['sharpe']:.2f}" if qqq else None))
    c4.metric("Sortino", f"{perf.get('sortino', 0):.2f}",
              delta=(f"vs QQQ {qqq.get('sortino', 0):.2f}" if qqq else None),
              help="하락 변동성만 위험으로 보는 지표(상승 급등은 벌주지 않음). 레버리지 전략에 더 공정.")
    c5.metric("누적 수익", f"{perf['cum_return']*100:,.0f}%",
              delta=(f"비용 0% 시 {perf['cum_gross_return']*100:,.0f}%" if cost_rate > 0 else None),
              delta_color="off")
    c6.metric("공격 비중", f"{perf['offense_pct']*100:.0f}%",
              delta=f"{perf.get('offense_months', 0)}개월 / {perf['n_months']}개월")

    # 히트맵 + MDD TOP10
    df_res = pd.DataFrame({'투자월': bt['hold_month'].values,
                           strat_name: (bt['ret_strategy'] * 100).values})
    equity = pd.Series(bt['cum_strategy'].values, index=bt['hold_month'].values)
    initial_month = str(pd.Period(equity.index[0], freq='M') - 1)
    mdd_df = get_mdd_history(pd.concat([pd.Series([1.0], index=[initial_month]), equity]))

    st.markdown("#### 🗓️ 월별 수익률 히트맵 & MDD TOP 10")
    col_hm, col_mdd = st.columns([7.2, 2.8])
    with col_hm:
        st.dataframe(get_monthly_heatmap(df_res, strat_name), use_container_width=True,
                     key=f"{key_prefix}_heatmap")
    with col_mdd:
        if not mdd_df.empty:
            st.dataframe(mdd_df, use_container_width=True, hide_index=True, key=f"{key_prefix}_mdd")
        else:
            st.info("낙폭 구간 없음")

    # 월별 상세 근거 + 엑셀
    stats_df = build_stats_df(perf, cost_rate)
    cum_cols = {strat_name: bt['cum_strategy'].values}
    for b in BENCHMARKS:
        if f'cum_{b}' in bt.columns and bt[f'ret_{b}'].notna().sum() > 0:
            cum_cols[b] = bt[f'cum_{b}'].values
    cum_df = pd.DataFrame(cum_cols, index=bt['hold_month'].values)
    cum_df.index.name = '보유월'
    attribution = snowball_attribution(bt, names=asset_names)

    hdr, dl = st.columns([7.5, 2.5])
    with hdr:
        st.markdown("#### 📋 월별 상세 근거")
    with dl:
        _xl_detail = detail_df if excel_detail_df is None else excel_detail_df
        xls = build_report_excel(settings_dict, stats_df, _xl_detail, df_res, cum_df, mdd_df,
                                 strat_name, attribution=attribution)
        st.download_button(
            "📥 종합 엑셀 리포트", data=xls,
            file_name=f"스노우볼_{strat_name}_리포트.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True, key=f"{key_prefix}_xls")

    bms = perf.get('benchmarks', {})
    if bms:
        parts = [f"{b} · CAGR {v['cagr']*100:+.1f}% · MDD {v['mdd']*100:.1f}% · 누적 {v['cum_return']*100:,.0f}%"
                 for b, v in bms.items()]
        st.markdown(
            "<div style='color:#9CA3AF; font-size:13px; margin:0 0 2px 2px;'>"
            "📊 벤치마크 선택 기간 &nbsp;&nbsp;" + " &nbsp;|&nbsp; ".join(parts) + "</div>",
            unsafe_allow_html=True)
    # 최신이 위로
    st.dataframe(detail_df.iloc[::-1], hide_index=True, use_container_width=True,
                 height=560, key=f"{key_prefix}_detail")

    if asset_prices is not None:
        st.markdown("#### 자산별 상관관계")
        st.caption("확정 월말 종가 수익률의 피어슨 상관계수입니다. "
                   "종목 쌍마다 함께 관측된 월을 사용하며 최소 12개월이 필요합니다.")
        corr = monthly_asset_correlations(asset_prices, current_holding_month())
        if asset_names:
            corr = corr.rename(index=lambda code: f"{code} · {asset_names.get(code, code)}")
        st.dataframe(corr.style.format('{:+.2f}', na_rep='—')
                     .map(lambda value: _shade_signed(value, 1)),
                     width="stretch", key=f"{key_prefix}_asset_corr")

    # 자산 곡선 — 맨 아래 접이식 (기본 접힘)
    with st.expander("📉 자산 곡선 (Log Scale) 보기", expanded=False):
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=bt['hold_month'], y=bt['cum_strategy'], mode='lines', name=strat_name,
            line=dict(color=strat_color, width=2.5),
        ))
        for b in BENCHMARKS:
            col = f'cum_{b}'
            if col in bt.columns and bt[f'ret_{b}'].notna().sum() > 0:
                fig.add_trace(go.Scatter(
                    x=bt['hold_month'], y=bt[col], mode='lines', name=f'{b} (Buy & Hold)',
                    line=dict(color=ASSET_COLORS.get(b, '#9CA3AF'), width=2, dash='dash'),
                ))
        fig.update_layout(
            yaxis_type='log', height=420, hovermode='x unified',
            margin=dict(l=10, r=10, t=10, b=10),
            legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        )
        fig.update_yaxes(title='누적 (1=원금)')
        st.plotly_chart(fig, use_container_width=True, key=f"{key_prefix}_curve")
    render_return_attribution(attribution, 'ETF', f'{key_prefix}_attribution')


# ==========================================
# 탭 1: 또 메리츠 (기존 스노우볼)
# ==========================================
def render_meritz_dividend_metrics(value_label, value, percentile, threshold, rank, count, *, provisional=False):
    if pd.isna(percentile):
        st.metric(value_label, f"{value:.2f}%")
        st.caption("5년 배당수익률 순위를 계산할 월별 관측값이 부족합니다.")
        return

    rank_label = "5Y 밸류 순위 (1등=최고가→공격)"
    if provisional:
        rank_label = f"잠정 {rank_label}"
    rank_value = f"{int(rank)}등 / {int(count)}개월" if pd.notna(rank) and pd.notna(count) else f"{percentile:.1f}%"
    is_rank1 = rank == 1
    cond2_trig = percentile <= 10 and not is_rank1
    if is_rank1:
        delta = f"{percentile:.1f}% · 1등(최고가) → 공격 전환"
    elif cond2_trig:
        delta = f"{percentile:.1f}% → 10% 이하 방어"
    else:
        delta = f"{percentile:.1f}% → 안전 구간"

    comparison = None
    if pd.notna(threshold):
        comparison = f"{value:.2f}% {'≤' if percentile <= 10 else '>'} 기준점 {threshold:.2f}%"
        if is_rank1:
            comparison += " · 1등→공격"
    rank_col, value_col = st.columns(2)
    delta_color = "inverse" if cond2_trig else "off"
    rank_col.metric(rank_label, rank_value, delta=delta, delta_color=delta_color)
    value_col.metric(value_label, f"{value:.2f}%", delta=comparison, delta_color=delta_color)


def render_meritz():
    missing_core = [t for t in SIGNAL_ASSETS + OFFENSE_ASSETS + DEFENSE_ASSETS if t not in prices.columns]
    if missing_core:
        st.warning(f"⚠️ 누락된 핵심 ETF: {', '.join(missing_core)}. 정상 동작을 위해 모두 필요합니다.")

    signals = compute_signals(prices, div_yield)

    valid = signals.index[signals['hold'].notna()]
    if len(valid) == 0:
        st.error("유효한 신호월이 없습니다. (데이터 워밍업 부족 또는 ETF 파일 누락)")
        return
    lm = valid[-1]
    last = signals.loc[lm]
    defensive_now = bool(last['defensive'])
    selected_hold = last['hold']

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {lm} 월말)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, f"<span style='color:{ASSET_COLORS.get(selected_hold,'#E5E7EB')};'>{selected_hold}</span>")
    render_month_monitor(signals, prices, compute_signals,
                         SIGNAL_ASSETS + OFFENSE_ASSETS + DEFENSE_ASSETS, "US", use_dividend=True, strategy="meritz")

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        label = "⚔️ 공격 자산 (12개월 수익률)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        rows = [{'자산': t, '수익률': last.get(f'ret12_{t}', np.nan)} for t in OFFENSE_ASSETS]
        sel = {selected_hold} if is_active else set()
        st.dataframe(_style_asset_table(rows, is_active, sel, '수익률'),
                     hide_index=True, use_container_width=True, key="meritz_off",
                     column_config={'자산': st.column_config.LinkColumn('자산', display_text=r'stock/([A-Za-z0-9]+)\.')})
    with col_def:
        is_active = defensive_now
        label = "🛡️ 방어 자산 (12개월 MA 이격도)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        rows = [{'자산': t, '이격도': last.get(f'disp12_{t}', np.nan)} for t in DEFENSE_ASSETS]
        sel = {selected_hold} if is_active else set()
        st.dataframe(_style_asset_table(rows, is_active, sel, '이격도'),
                     hide_index=True, use_container_width=True, key="meritz_def",
                     column_config={'자산': st.column_config.LinkColumn('자산', display_text=r'stock/([A-Za-z0-9]+)\.')})

    # 위험회피 옵션 (조건1 / 조건2)
    st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:18px 0 10px 0;'>위험회피 옵션</div>",
                unsafe_allow_html=True)
    col_c1, col_c2 = st.columns(2)
    with col_c1:
        cond1_on = bool(last['cond1'])
        badge = (f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 발동</span>"
                 if cond1_on else
                 f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>미발동</span>")
        st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>조건1: 모멘텀 신호</b> "
                    f"<span style='font-size:12px; color:#9CA3AF;'>(TIP·VWO·VEA 6M &lt; 0 &amp; VIXY 6M &lt; 0 또는 ≥{VIXY_SPIKE*100:.0f}%)</span></div>",
                    unsafe_allow_html=True)
        data = []
        for t in SIGNAL_ASSETS:
            v = last.get(f'ret6_{t}', np.nan)
            if pd.notna(v):
                if t == 'VIXY':
                    ok = (v < 0) or (v >= VIXY_SPIKE); cond = f"<0 또는 ≥{VIXY_SPIKE*100:.0f}%"
                else:
                    ok = v < 0; cond = "<0"
                data.append({'자산': t, '6M 수익률': f"{v*100:+.2f}%", '조건': cond, '충족?': '✅' if ok else '❌'})
            else:
                data.append({'자산': t, '6M 수익률': 'N/A', '조건': '-', '충족?': '⚠️'})
        if data:
            st.dataframe(pd.DataFrame(data), hide_index=True, use_container_width=True, key="meritz_c1")
    with col_c2:
        div_pct = last['div_pct']
        div_val = last.get('div_value', np.nan)
        month_end_yield_label = f"{lm.month}월 말 배당수익률"
        if pd.isna(div_pct):
            state, color = "판정 대기", "#B45309"
        elif last['cond2']:
            state, color = "🛑 발동", "#EF4444"
        else:
            state, color = "미발동", "#10B981"
        badge = (f"<span style='font-size:13px; font-weight:900; color:{color}; background:{color}18; "
                 f"padding:3px 10px; border-radius:6px;'>{state}</span>")
        st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>조건2: 밸류에이션</b> "
                    f"<span style='font-size:12px; color:#9CA3AF;'>(배당 5Y 백분위 ≤ 10% → 방어 · 단 1등=최고가는 공격)</span></div>",
                    unsafe_allow_html=True)
        if pd.notna(div_val):
            render_meritz_dividend_metrics(
                month_end_yield_label, div_val, div_pct, last['div_threshold'], last['div_rank'], last['div_total'],
            )
        else:
            st.info(f"{month_end_yield_label} 자료 대기")
            quote = load_slickcharts_dividend()
            if quote:
                day, yield_pct = quote
                quote_month = pd.Period(day, freq="M")
                if quote_month >= lm:
                    preview_yields = div_yield.loc[div_yield.index <= quote_month].copy()
                    preview_yields.loc[quote_month] = yield_pct
                    months = pd.period_range(preview_yields.index.min(), quote_month, freq="M")
                    percentiles, thresholds, ranks, counts = compute_div_percentile(preview_yields.reindex(months))
                    render_meritz_dividend_metrics(
                        "Slickcharts 최신 배당수익률", yield_pct, percentiles.loc[quote_month],
                        thresholds.loc[quote_month], ranks.loc[quote_month], counts.loc[quote_month], provisional=True,
                    )
                    st.caption(f"{day:%Y-%m-%d} 관측 · {(quote_month + 1).month}월 선택 미리보기 기준")

    # 배당수익률 출처 (밸류에이션 아래 · 구분선 위, 우측 정렬)
    st.markdown(
        "<div style='text-align:right; font-size:11px; color:#9CA3AF; margin:2px 0 0 0;'>"
        "배당수익률 출처: "
        "<a href='https://www.multpl.com/s-p-500-dividend-yield' target='_blank'>multpl.com</a> · "
        "<a href='https://www.slickcharts.com/sp500/yield' target='_blank'>Slickcharts</a> · "
        "<a href='https://dqydj.com/sp-500-dividend-yield/' target='_blank'>dqydj.com</a></div>",
        unsafe_allow_html=True)

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("meritz")
    cost_rate = cost_pct / 100.0
    bt = run_backtest(prices, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다.")
        return
    bt = select_backtest_years(bt, "meritz", y_col)
    perf = compute_performance(bt)
    detail_df = build_meritz_detail(signals, bt)
    rule_act = rule_active_note(bt, prices,
                                SIGNAL_ASSETS + OFFENSE_ASSETS + DEFENSE_ASSETS)
    settings_dict = {
        '전략': '또 메리츠',
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '공격 자산': ', '.join(OFFENSE_ASSETS),
        '방어 자산': ', '.join(DEFENSE_ASSETS),
        '벤치마크': ', '.join(BENCHMARKS),
    }
    render_bt_title(t_col, rule_act)
    render_backtest_section(bt, perf, cost_rate, key_prefix="meritz",
                            strat_color='#10B981', strat_name='또 메리츠 전략',
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=build_meritz_detail_excel(signals, bt, prices),
                            asset_prices=prices.reindex(columns=OFFENSE_ASSETS + DEFENSE_ASSETS),
                            rule_active=rule_act)


# ==========================================
# [폐지] 맘 삼성 (레버리지 모멘텀) — 2026-08 운용 중단
# ==========================================
# 탭에서 내렸고 통합 포트 후보에서도 뺐다.
# 화면 코드(render_samsung 등)는 2026-08-14에 제거했다 — 되돌리려면 git 히스토리에서
# 이 커밋 직전 판을 꺼내면 된다. 이 메모는 같은 발상을 다시 시도하지 않도록 남긴다.
#
# 폐지 사유 — 레버리지 ETF를 보유 자산으로 쓰는 발상 자체가 문제였다.
#   · 같은 기간 같은 CAGR(36.77%)로 맞추면 쏘 삼성 × 1.28배가 MDD -25.51%인데
#     맘 삼성은 -38.60%였다. 수익은 같고 낙폭만 13%p 큰, 지배당하는 전략.
#   · 일일 재조정의 변동성 끌림 때문에 배수가 올라갈수록 Sharpe가 떨어진다.
#     나스닥100 1x/2x/3x = 1.08/0.95/0.89, 반도체 1x/2x/3x = 1.00/0.93/0.80.
#     반도체는 3배(SOXL)가 2배(USD)보다 변동성 1.6배인데 CAGR이 오히려 낮았다.
#   · 7개 균등 통합 포트에서 이 전략만 빼면 CAGR 45.15%→45.49%,
#     MDD -17.28%→-13.72%, Sharpe 2.01→2.19로 전 지표가 좋아진다.
# 실제 운용은 삼성증권 계좌를 쏘 삼성 하나로 합쳐 '맘·쏘 삼성'으로 굴린다.
def render_so():
    need = [SO_FILTER_ASSET] + SO_OFFENSE_ASSETS + SO_DEFENSE_ASSETS
    missing = [t for t in need if t not in prices.columns]
    if missing:
        st.warning(
            f"⚠️ 누락된 ETF: {', '.join(missing)}. 자동 업데이트(update_snowball.py)가 "
            f"이 종목들을 아직 생성하지 않았을 수 있습니다. Actions에서 워크플로우를 한 번 실행하세요."
        )

    st.session_state.setdefault('so_use_riskoff', True)
    use_riskoff = bool(st.session_state['so_use_riskoff'])
    signals = compute_signals_so(prices, use_riskoff=use_riskoff)
    valid = signals.index[signals['hold'].notna()]
    if len(valid) == 0:
        st.error("유효한 신호월이 없습니다. (데이터 워밍업 부족 또는 신규 ETF 파일 누락)")
        return
    lm = valid[-1]
    last = signals.loc[lm]
    defensive_now = bool(last['defensive'])
    holds = last['holds'] or []
    hold_set = set(holds)
    hold_disp = " · ".join(
        f"<span style='color:{ASSET_COLORS.get(t,'#E5E7EB')};'>{t}</span>" for t in holds)

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {lm} 월말)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, hold_disp)
    render_month_monitor(
        signals, prices, lambda monthly: compute_signals_so(monthly, use_riskoff=use_riskoff),
        [SO_FILTER_ASSET] + SO_OFFENSE_ASSETS + SO_DEFENSE_ASSETS
        + (SIGNAL_ASSETS if use_riskoff else []), "US",
    )

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        label = "⚔️ 공격 자산 (1·3·6·12M 모멘텀 점수)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown("<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>점수 상위 2등 중 4M MA 이격도 &gt; 0 인 것만 50:50 (둘 다 아래면 방어)</div>",
                    unsafe_allow_html=True)
        st.caption("EWY·SMH 동시 보유 금지 · 1위 유지, 4M MA 위인 첫 차순위로 교체 "
                   "· 적격 차순위가 없으면 1위 100%")
        def _fmt_ab(v):
            return 'N/A' if pd.isna(v) else f"{v*100:+.1f}%"
        rows = [{'자산': t,
                 '모멘텀': last.get(f'score_{t}', np.nan),
                 '4M MA': _fmt_ab(last.get(f'abs_{t}', np.nan))} for t in SO_OFFENSE_ASSETS]
        sel = hold_set if is_active else set()
        st.dataframe(_style_asset_table(rows, is_active, sel, '모멘텀'),
                     hide_index=True, use_container_width=True, key="so_off",
                     column_config={'자산': st.column_config.LinkColumn('자산', display_text=r'stock/([A-Za-z0-9]+)\.')})
    with col_def:
        is_active = defensive_now
        label = "🛡️ 방어 자산 (GLD50 · IEF50 고정)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown("<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>금+국채 반반 고정 (모멘텀 무관, 항상 50:50)</div>",
                    unsafe_allow_html=True)
        def_rows = [{'자산': t, '비중': '50%'} for t in SO_DEFENSE_ASSETS]
        ddf = pd.DataFrame(def_rows)
        if is_active:
            def _def_style(row):
                c = ASSET_COLORS.get(naver_code(row['자산']), '#6B7280')
                return [f'background-color: {c}55; font-weight: 800;'] * len(row)
            sty = ddf.style.apply(_def_style, axis=1)
        else:
            sty = ddf.style.apply(lambda row: ['color: #9CA3AF;'] * len(row), axis=1)
        st.dataframe(sty, hide_index=True, use_container_width=True, key="so_def",
                     column_config=naver_linkcol(ddf, '자산', us=True))

    # 회피 필터 (SPY 모멘텀 점수) — 제목 옆에 리스크오프 토글
    rf_col, ro_col = st.columns([2.6, 1.4])
    with rf_col:
        st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:16px 0 0 0;'>회피 필터</div>",
                    unsafe_allow_html=True)
    with ro_col:
        st.toggle("리스크오프(cond1) 사용", key="so_use_riskoff",
                  help="또 메리츠의 매크로 리스크오프 신호(TIP·VWO·VEA 6M 동반하락 + VIXY)를 "
                       "추가 방어 트리거로 사용. 백테스트상 CAGR·MDD·샤프·Sortino 모두 개선.")
    filt_pass = bool(last['filter_pass'])
    riskoff_now = bool(last.get('riskoff', False))
    badge = (f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>✅ 통과 (공격 허용)</span>"
             if filt_pass else
             f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 미통과 (방어)</span>")
    ro_badge = (" &nbsp; <span style='font-size:12px; font-weight:800; color:#F59E0B; background:#F59E0B18; padding:3px 8px; border-radius:6px;'>⚠️ 리스크오프 발동 → 방어</span>"
                if (use_riskoff and riskoff_now) else "")
    st.markdown(f"<div style='margin-bottom:6px;'>{badge}{ro_badge} <b>필터: SPY 추세</b> "
                f"<span style='font-size:12px; color:#9CA3AF;'>(SPY 1+3+6+12개월 수익률 합 &gt; 0 이면 공격)</span></div>",
                unsafe_allow_html=True)
    sv = last.get('score_SPY_filter', np.nan)
    fdata = [{'자산': 'SPY',
              '모멘텀 점수(1+3+6+12M)': (f"{sv*100:+.2f}%" if pd.notna(sv) else 'N/A'),
              '조건': '>0', '충족?': ('✅' if (pd.notna(sv) and sv > 0) else '❌')}]
    st.dataframe(pd.DataFrame(fdata), hide_index=True, use_container_width=True, key="so_filter")

    # 리스크오프(cond1) 4개 구성요소 상세 — 켜져 있을 때만 표시
    if use_riskoff:
        base_neg = all((pd.notna(last.get(f'ro6_{t}')) and last.get(f'ro6_{t}') < 0) for t in C1_RISK_ASSETS)
        vixy6 = last.get('ro6_VIXY', np.nan)
        vixy_trig = pd.notna(vixy6) and (vixy6 < 0 or vixy6 >= VIXY_SPIKE)
        cond1_on = bool(last.get('riskoff', False))
        st.markdown(
            "<div style='font-weight:800; font-size:14px; margin:10px 0 4px 0;'>🛡️ 리스크오프 (cond1) 판정</div>"
            "<div style='font-size:11px; color:#9CA3AF; margin-bottom:4px;'>"
            "TIP·VWO·VEA 6M 수익률이 <b>모두 음수</b>이고, 그와 동시에 VIXY 6M이 "
            f"<b>음수이거나 +{VIXY_SPIKE*100:.0f}% 이상</b>이면 발동 → 방어</div>",
            unsafe_allow_html=True)
        ro_rows = []
        for t in C1_RISK_ASSETS:   # TIP, VWO, VEA
            v = last.get(f'ro6_{t}', np.nan)
            ro_rows.append({'자산': t, '6M 수익률': (f"{v*100:+.2f}%" if pd.notna(v) else 'N/A'),
                            '조건': '< 0 (하락)', '충족?': ('✅' if (pd.notna(v) and v < 0) else '❌')})
        ro_rows.append({'자산': 'VIXY',
                        '6M 수익률': (f"{vixy6*100:+.2f}%" if pd.notna(vixy6) else 'N/A'),
                        '조건': f'< 0 또는 ≥ +{VIXY_SPIKE*100:.0f}%',
                        '충족?': ('✅' if vixy_trig else '❌')})
        st.dataframe(pd.DataFrame(ro_rows), hide_index=True, use_container_width=True, key="so_ro")
        status = ("🛑 발동 → 방어 전환" if cond1_on else "✅ 미발동 (공격 허용)")
        color = '#EF4444' if cond1_on else '#10B981'
        detail = ("TIP·VWO·VEA 모두 하락 + VIXY 조건 동시 충족" if cond1_on
                  else ("TIP·VWO·VEA가 모두 하락은 아님" if not base_neg else "VIXY 조건 미충족"))
        st.markdown(f"<div style='margin:4px 0 2px 0;'><span style='font-weight:900; color:{color};'>{status}</span> "
                    f"<span style='font-size:12px; color:#9CA3AF;'>— {detail}</span></div>",
                    unsafe_allow_html=True)

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("so")
    cost_rate = cost_pct / 100.0
    bt = run_backtest_so(prices, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다. (LIT 상장 시점상 2011년 전후부터 시작)")
        return
    bt = select_backtest_years(bt, "so", y_col)
    perf = compute_performance(bt)
    detail_df = build_so_detail(signals, bt)
    rule_act = rule_active_note(bt, prices,
                                [SO_FILTER_ASSET] + SO_OFFENSE_ASSETS + SO_DEFENSE_ASSETS)
    settings_dict = {
        '전략': '맘·쏘 삼성 (맘 삼성 폐지 후 삼성증권 계좌 통합 운용)',
        '회피 필터': 'SPY 1+3+6+12M 수익률 합 > 0 → 공격'
                    + (' · 리스크오프(cond1) ON' if use_riskoff else ' · 리스크오프 OFF'),
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '공격': ', '.join(SO_OFFENSE_ASSETS) + f' 중 모멘텀 상위 {SO_TOPK} (4M MA>0인 것만, 50:50)',
        '동시 보유 제한': 'EWY·SMH 동시 보유 금지. 1위 유지, 4M MA>0인 첫 차순위로 교체. 없으면 1위100%.',
        '방어': 'GLD 50% · IEF 50% 고정',
        '벤치마크': ', '.join(BENCHMARKS),
    }
    render_bt_title(t_col, rule_act)
    render_backtest_section(bt, perf, cost_rate, key_prefix="so",
                            strat_color='#F59E0B', strat_name='맘·쏘 삼성 전략',
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=_build_cf_excel(detail_df, signals, bt, prices, _cf_so, lambda t: t),
                            rule_active=rule_act)


# ==========================================
# 또 ISA (탭 4) 렌더
# ==========================================
def build_ko_detail(signals, bt):
    """또 ISA 월별 상세 근거 DataFrame."""
    sig_by_month = {str(r['signal_month']): r for _, r in signals.iterrows()}
    rows = []
    for _, b in bt.iterrows():
        s = sig_by_month.get(b['signal_month'], {})
        td = s.get('tip_disp', np.nan)
        rows.append({
            '보유월': b['hold_month'],
            '국면': '🛡️방어' if b['defensive'] else '⚔️공격',
            '보유': b['hold'],
            'TIP 이격도': (f"{td*100:+.2f}%" if pd.notna(td) else 'N/A'),
            '필터': '통과' if s.get('filter_pass') else '이탈',
            '월수익률': f"{b['ret_strategy']*100:+.2f}%",
            '누적': f"{b['cum_strategy']:.2f}",
        })
    return pd.DataFrame(rows)


def render_ko():
    with st.spinner("국내 ETF 데이터 로딩 중..."):
        ko_prices = load_ko_prices()

    if ko_prices.empty:
        st.error(
            "📁 국내 ETF 데이터가 없습니다. `data/snowball_kr/monthly/` 폴더가 비어있거나 "
            "아직 수집되지 않았습니다. GitHub Actions에서 **Snowball KR Monthly Update** "
            "워크플로우를 한 번 실행하세요."
        )
        return

    need = KO_OFFENSE + KO_DEFENSE + [KO_FILTER_ASSET]
    missing = [t for t in need if t not in ko_prices.columns]
    if missing:
        miss_disp = ', '.join(f"{t}({KO_TICKER_NAMES.get(t, t)})" if t in KO_TICKER_NAMES else t
                              for t in missing)
        st.warning(f"⚠️ 누락된 종목: {miss_disp}. 해당 파일이 아직 없을 수 있습니다.")

    signals = compute_signals_ko(ko_prices)
    valid = signals.index[signals['holds'].notna()]
    if len(valid) == 0:
        st.error("유효한 신호월이 없습니다. (데이터 워밍업 부족 또는 파일 누락)")
        return
    lm = valid[-1]
    last = signals.loc[lm]
    defensive_now = bool(last['defensive'])
    holds = last['holds'] or []
    hold_set = set(holds)
    hold_disp = " · ".join(
        f"<span style='color:{ASSET_COLORS.get(t, '#E5E7EB')};'>{KO_TICKER_NAMES.get(t, t)}</span>" for t in holds)

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {lm} 월말 · ISA/연금 매매용)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, hold_disp)
    render_month_monitor(signals, ko_prices, compute_signals_ko, need, "KR",
                         name=lambda t: KO_TICKER_NAMES.get(t, t))

    off_scores = last.get('offense_scores', {}) or {}
    def_scores = last.get('defense_scores', {}) or {}
    off_ranked = sorted(off_scores, key=off_scores.get, reverse=True)

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        win_label = '+'.join(str(w) for w in KO_MOM_WINDOWS)
        label = f"⚔️ 공격 후보 ({win_label}M 모멘텀 점수 합)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>점수 상위 {KO_TOPK}종 중 "
                    f"<b>최근 {KO_ABSMOM_WIN}M MA 이격도 ≥ 0</b>인 것만 동일가중 매수 (음수면 제외, 다 음수면 방어)</div>",
                    unsafe_allow_html=True)
        oabs = last.get('offense_absmom', {}) or {}
        _ot = last.get('offense_top', [])
        top_set = set(_ot) if isinstance(_ot, (list, tuple, set)) else set()
        rows = []
        for code in off_ranked:
            v = off_scores[code]
            am = oabs.get(code, np.nan)
            in_top = code in top_set
            # 상위3 안인데 이격도<0라 빠진 경우 표시
            am_mark = ''
            if in_top and pd.notna(am):
                am_mark = ' ✅' if am >= 0 else ' ❌제외'
            rows.append({'티커': code, '종목명': KO_TICKER_NAMES.get(code, code),
                         '모멘텀 점수': (f"{v*100:+.1f}%" if pd.notna(v) else 'N/A'),
                         f'{KO_ABSMOM_WIN}M 이격도': ((f"{am*100:+.1f}%" if pd.notna(am) else 'N/A') + am_mark)})
        odf = pd.DataFrame(rows)
        def _off_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#10B981')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(odf.style.apply(_off_style, axis=1), hide_index=True,
                     use_container_width=True, key="ko_off",
                     column_config=naver_linkcol(odf, '티커'))
    with col_def:
        is_active = defensive_now
        label = f"🛡️ 방어 후보 ({KO_DEF_WIN}M MA 이격도)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>{len(KO_DEFENSE)}종 중 {KO_DEF_WIN}M MA 이격도 상위 {KO_DEF_TOPK}종 동일가중(50:50)</div>",
                    unsafe_allow_html=True)
        def_ranked = sorted(def_scores, key=def_scores.get, reverse=True)
        rows = []
        for code in def_ranked:
            v = def_scores[code]
            rows.append({'티커': code, '종목명': KO_TICKER_NAMES.get(code, code),
                         f'{KO_DEF_WIN}M 이격도': (f"{v*100:+.1f}%" if pd.notna(v) else 'N/A')})
        ddf = pd.DataFrame(rows)
        def _def_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#EF4444')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(ddf.style.apply(_def_style, axis=1), hide_index=True,
                     use_container_width=True, key="ko_def",
                     column_config=naver_linkcol(ddf, '티커'))

    # 위험회피 필터 (TIP 10M MA 이격도)
    st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:16px 0 8px 0;'>위험회피 필터</div>",
                unsafe_allow_html=True)
    td = last.get('tip_disp', np.nan)
    filt_pass = bool(last['filter_pass'])
    badge = (f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>✅ 통과 (공격 허용)</span>"
             if filt_pass else
             f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 미통과 (방어 전환)</span>")
    st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>필터: TIP 추세</b> "
                f"<span style='font-size:12px; color:#9CA3AF;'>(미국 물가연동채 TIP의 {KO_FILTER_WIN}개월 이동평균 이격도 &gt; 0 이면 공격)</span></div>",
                unsafe_allow_html=True)
    fdata = [{'자산': f'{KO_FILTER_ASSET} (미국 물가연동채)',
              f'{KO_FILTER_WIN}M MA 이격도': (f"{td*100:+.2f}%" if pd.notna(td) else 'N/A'),
              '조건': '> 0', '충족?': ('✅' if filt_pass else '❌')}]
    st.dataframe(pd.DataFrame(fdata), hide_index=True, use_container_width=True, key="ko_filter")

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("ko")
    cost_rate = cost_pct / 100.0
    bt = run_backtest_ko(ko_prices, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다.")
        return
    bt = select_backtest_years(bt, "ko", y_col)
    perf = compute_performance(bt)

    # KOSPI200(102110) 벤치마크 비교 라인
    bench_code = KO_BENCHMARKS[0]
    if f'cum_{bench_code}' in bt.columns and bt[f'ret_{bench_code}'].notna().sum() > 0:
        bcum = bt[f'cum_{bench_code}']
        b_cum = bcum.iloc[-1]
        b_n = len(bt)
        b_cagr = b_cum ** (12.0 / b_n) - 1.0 if b_cum > 0 else -1.0
        b_peak = bcum.cummax().clip(lower=1.0)
        b_mdd = (bcum / b_peak - 1.0).min()
        st.caption(f"📊 참고 벤치마크 — {bench_code} {KO_TICKER_NAMES.get(bench_code,'')} "
                   f"매수후보유 ({bt['hold_month'].iloc[0]}~): 누적 {(b_cum-1)*100:,.0f}% · "
                   f"CAGR {b_cagr*100:.1f}% · MDD {b_mdd*100:.1f}%  "
                   f"→ 전략이 수익↑·낙폭↓")

    detail_df = build_ko_detail(signals, bt)
    rule_act = rule_active_note(bt, ko_prices, KO_OFFENSE + KO_DEFENSE)
    off_list = ', '.join(f"{c}" for c in KO_OFFENSE)
    def_list = ', '.join(f"{c}" for c in KO_DEFENSE)
    settings_dict = {
        '전략': '또 ISA (국내 ETF)',
        '위험회피 필터': f'TIP {KO_FILTER_WIN}M MA 이격도 > 0 → 공격',
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '공격': f'[{off_list}] 중 {"+".join(str(w) for w in KO_MOM_WINDOWS)}M 수익률 합 상위 {KO_TOPK}종 '
                f'(최근 {KO_ABSMOM_WIN}M 수익률 ≥ 0인 것만) 동일가중',
        '방어': f'[{def_list}] 중 {KO_DEF_WIN}M MA 이격도 상위 {KO_DEF_TOPK}종 동일가중(50:50)',
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '벤치마크': f"{bench_code}({KO_TICKER_NAMES.get(bench_code,'')})",
        '주의': '종목별 상장시점이 달라 초기 구간은 가용 종목만으로 순위(동적 유니버스). ISA/연금 매매용.',
    }
    render_bt_title(t_col, rule_act)
    render_backtest_section(bt, perf, cost_rate, key_prefix="ko",
                            strat_color='#0EA5E9', strat_name='또 ISA 전략',
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=_build_cf_excel(detail_df, signals, bt, ko_prices, _cf_ko, lambda t: KO_TICKER_NAMES.get(t, t)),
                            rule_active=rule_act)


# ==========================================
# 맘 ISA 렌더
# ==========================================
def build_pen_detail(signals, bt):
    """맘 ISA 월별 상세 근거."""
    sig_by_month = {str(r['signal_month']): r for _, r in signals.iterrows()}
    rows = []
    for _, b in bt.iterrows():
        s = sig_by_month.get(b['signal_month'], {})
        fn = s.get('filt_nasdaq', np.nan)
        fk = s.get('filt_kospi', np.nan)
        rows.append({
            '보유월': b['hold_month'],
            '국면': '🛡️방어' if b['defensive'] else '⚔️공격',
            '보유': b['hold'],
            '나스닥 6M이격도': (f"{fn*100:+.1f}%" if pd.notna(fn) else 'N/A'),
            'KOSPI 6M이격도': (f"{fk*100:+.1f}%" if pd.notna(fk) else 'N/A'),
            '월수익률': f"{b['ret_strategy']*100:+.2f}%",
            '누적': f"{b['cum_strategy']:.2f}",
        })
    return pd.DataFrame(rows)


def render_pension():
    with st.spinner("국내 ETF 데이터 로딩 중..."):
        pen_prices = load_pen_prices()

    if pen_prices.empty:
        st.error(f"📁 {STRATEGY_NAMES['pen']} 데이터가 없습니다. `data/snowball_kr/monthly/`에 133690·305080·"
                 "261220·329200 등이 수집됐는지 확인하세요.")
        return
    missing = [t for t in (PEN_OFFENSE + PEN_DEFENSE) if t not in pen_prices.columns]
    if missing:
        st.warning(f"⚠️ 누락: {', '.join(f'{t}({PEN_TICKER_NAMES.get(t,t)})' for t in missing)}")

    signals = compute_signals_pension(pen_prices)
    valid = signals.index[signals['holds'].notna()]
    if len(valid) == 0:
        st.error("유효한 신호월이 없습니다.")
        return
    last = signals.loc[valid[-1]]
    defensive_now = bool(last['defensive'])
    holds = last['holds'] or []
    hold_set = set(holds)
    hold_disp = " · ".join(
        f"<span style='color:{ASSET_COLORS.get(t, '#E5E7EB')};'>{PEN_TICKER_NAMES.get(t, t)}</span>"
        for t in holds)

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {valid[-1]} 월말 · 연금/ISA 매매용)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, hold_disp)
    render_month_monitor(signals, pen_prices, compute_signals_pension,
                         PEN_OFFENSE + PEN_DEFENSE, "KR",
                         name=lambda t: PEN_TICKER_NAMES.get(t, t), strategy="pen")

    off_scores = last.get('offense_scores', {}) or {}
    def_scores = last.get('defense_scores', {}) or {}

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        label = f"⚔️ 공격 후보 ({PEN_OFF_WIN}M 수익률 높은 1종)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>나스닥100 vs KOSPI200 중 {PEN_OFF_WIN}개월 수익률 우위 종목 100%</div>",
                    unsafe_allow_html=True)
        off_ranked = sorted(off_scores, key=off_scores.get, reverse=True)
        rows = [{'티커': c, '종목명': PEN_TICKER_NAMES.get(c, c),
                 f'{PEN_OFF_WIN}M 수익률': (f"{off_scores[c]*100:+.1f}%" if pd.notna(off_scores[c]) else 'N/A')}
                for c in off_ranked]
        odf = pd.DataFrame(rows)
        def _off_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#10B981')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(odf.style.apply(_off_style, axis=1), hide_index=True,
                     use_container_width=True, key="pen_off",
                     column_config=naver_linkcol(odf, '티커'))
    with col_def:
        is_active = defensive_now
        label = f"🛡️ 방어 후보 ({PEN_DEF_WIN}M MA 이격도 1위)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>미국채·금·원유·리츠 중 {PEN_DEF_WIN}개월 MA 이격도 1위 종목 100%</div>",
                    unsafe_allow_html=True)
        def_ranked = sorted(def_scores, key=def_scores.get, reverse=True)
        rows = [{'티커': c, '종목명': PEN_TICKER_NAMES.get(c, c),
                 f'{PEN_DEF_WIN}M 이격도': (f"{def_scores[c]*100:+.1f}%" if pd.notna(def_scores[c]) else 'N/A')}
                for c in def_ranked]
        ddf = pd.DataFrame(rows)
        def _def_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#EF4444')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(ddf.style.apply(_def_style, axis=1), hide_index=True,
                     use_container_width=True, key="pen_def",
                     column_config=naver_linkcol(ddf, '티커'))

    # 위험회피 필터
    st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:16px 0 8px 0;'>위험회피 필터</div>",
                unsafe_allow_html=True)
    fn = last.get('filt_nasdaq', np.nan)
    fk = last.get('filt_kospi', np.nan)
    risk_off = bool(last.get('risk_off', False))
    badge = (f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 발동 (방어 전환)</span>"
             if risk_off else
             f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>✅ 통과 (공격 허용)</span>")
    st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>나스닥·KOSPI {PEN_FILTER_WIN}M MA 이격도</b> "
                f"<span style='font-size:12px; color:#9CA3AF;'>(둘 중 하나라도 음수면 방어 전환)</span></div>",
                unsafe_allow_html=True)
    fdata = [
        {'자산': f'{PEN_NASDAQ} 나스닥100', f'{PEN_FILTER_WIN}M MA 이격도': (f"{fn*100:+.2f}%" if pd.notna(fn) else 'N/A'),
         '조건': '≥ 0', '충족?': ('✅' if (pd.notna(fn) and fn >= 0) else '❌')},
        {'자산': f'{PEN_KOSPI} KOSPI200', f'{PEN_FILTER_WIN}M MA 이격도': (f"{fk*100:+.2f}%" if pd.notna(fk) else 'N/A'),
         '조건': '≥ 0', '충족?': ('✅' if (pd.notna(fk) and fk >= 0) else '❌')},
    ]
    st.dataframe(pd.DataFrame(fdata), hide_index=True, use_container_width=True, key="pen_filter")

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("pen")
    cost_rate = cost_pct / 100.0
    bt = run_backtest_pension(pen_prices, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다.")
        return
    bt = select_backtest_years(bt, "pen", y_col)
    perf = compute_performance(bt)

    # 벤치마크 (나스닥·코스피 매수후보유)
    bench_bits = []
    for bc in PEN_BENCHMARKS:
        col = f'cum_{bc}'
        if col in bt.columns and bt[f'ret_{bc}'].notna().sum() > 0:
            bcum = bt[col]
            b_cagr = bcum.iloc[-1] ** (12.0 / len(bt)) - 1.0 if bcum.iloc[-1] > 0 else -1.0
            b_mdd = (bcum / bcum.cummax().clip(lower=1.0) - 1.0).min()
            bench_bits.append(f"{PEN_TICKER_NAMES.get(bc, bc)} 매수후보유 CAGR {b_cagr*100:.1f}%·MDD {b_mdd*100:.1f}%")
    if bench_bits:
        st.caption("📊 참고 벤치마크 — " + " / ".join(bench_bits) + "  → 전략이 수익↑·낙폭↓")

    detail_df = build_pen_detail(signals, bt)
    rule_act = rule_active_note(bt, pen_prices, PEN_OFFENSE + PEN_DEFENSE)
    settings_dict = {
        '전략': f"{STRATEGY_NAMES['pen']} (국내 듀얼모멘텀)",
        '위험회피 필터': f'나스닥·KOSPI {PEN_FILTER_WIN}M MA 이격도 하나라도 < 0 → 방어',
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '공격': f'{PEN_NASDAQ}(나스닥100) vs {PEN_KOSPI}(KOSPI200) 중 {PEN_OFF_WIN}M 수익률 높은 1종',
        '방어': f'[{", ".join(PEN_DEFENSE)}] 중 {PEN_DEF_WIN}M MA 이격도 1위 1종',
        '벤치마크': '나스닥100 · KOSPI200 매수후보유',
        '주의': '단일 종목 보유(집중형). 방어자산 상장시점이 달라 초기는 가용분만 선택. 연금/ISA 매매용.',
    }
    render_bt_title(t_col, rule_act)
    render_backtest_section(bt, perf, cost_rate, key_prefix="pen",
                            strat_color='#8B5CF6', strat_name=f"{STRATEGY_NAMES['pen']} 전략",
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=_build_cf_excel(detail_df, signals, bt, pen_prices, _cf_pension, lambda t: PEN_TICKER_NAMES.get(t, t)),
                            asset_prices=pen_prices.reindex(columns=PEN_OFFENSE + PEN_DEFENSE),
                            asset_names=PEN_TICKER_NAMES,
                            rule_active=rule_act)


# ==========================================
# 쏘 연금 (탭 6) 렌더 — 나스닥 단일 공격 + cond1 위험회피
# ==========================================
def build_ssopen_detail(signals, bt):
    """쏘 연금 월별 상세 근거."""
    sig_by_month = {str(r['signal_month']): r for _, r in signals.iterrows()}
    rows = []
    for _, b in bt.iterrows():
        s = sig_by_month.get(b['signal_month'], {})
        vixy = s.get('VIXY_6m', np.nan)
        rows.append({
            '보유월': b['hold_month'],
            '국면': '🛡️방어' if b['defensive'] else '⚔️공격',
            '보유': b['hold'],
            'cond1': '🛑발동' if s.get('risk_off') else '✅통과',
            'VIXY 6M': (f"{vixy*100:+.1f}%" if pd.notna(vixy) else 'N/A'),
            '월수익률': f"{b['ret_strategy']*100:+.2f}%",
            '누적': f"{b['cum_strategy']:.2f}",
        })
    return pd.DataFrame(rows)


def render_ssopen():
    with st.spinner("국내 ETF 데이터 로딩 중..."):
        ss_prices = load_ssopen_prices()
        us_prices = load_monthly_prices()  # cond1 신호자산(TIP/VWO/VEA/VIXY)

    if ss_prices.empty:
        st.error("📁 쏘 연금 데이터가 없습니다. `data/snowball_kr/monthly/`에 133690·305080·"
                 "148070·411060·469830이 수집됐는지 확인하세요.")
        return
    missing = [t for t in ([SSOPEN_NASDAQ] + SSOPEN_DEFENSE) if t not in ss_prices.columns]
    if missing:
        st.warning(f"⚠️ 누락: {', '.join(f'{t}({SSOPEN_TICKER_NAMES.get(t, t)})' for t in missing)}")

    signals = compute_signals_ssopen(ss_prices, us_prices)
    valid = signals.index[signals['holds'].notna()]
    if len(valid) == 0:
        st.error("유효한 신호월이 없습니다. (cond1 신호자산 TIP/VWO/VEA/VIXY가 로드됐는지 확인)")
        return
    last = signals.loc[valid[-1]]
    defensive_now = bool(last['defensive'])
    holds = last['holds'] or []
    hold_set = set(holds)
    hold_disp = " · ".join(
        f"<span style='color:{ASSET_COLORS.get(t, '#E5E7EB')};'>{SSOPEN_TICKER_NAMES.get(t, t)}</span>"
        for t in holds)

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {valid[-1]} 월말 · 연금/ISA 매매용)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, hold_disp)
    render_month_monitor(signals, ss_prices, compute_signals_ssopen,
                         [SSOPEN_NASDAQ] + SSOPEN_DEFENSE, "KR",
                         name=lambda t: SSOPEN_TICKER_NAMES.get(t, t), us_inputs=SIGNAL_ASSETS, strategy="ssopen")

    def_scores = last.get('defense_scores', {}) or {}

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        label = "⚔️ 공격 (나스닥100 100%)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown("<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>cond1 미발동 시 미국나스닥100 단일 100% 보유</div>",
                    unsafe_allow_html=True)
        odf = pd.DataFrame([{'티커': SSOPEN_NASDAQ, '종목명': SSOPEN_TICKER_NAMES[SSOPEN_NASDAQ], '비중': '100%'}])

        def _off_style(row):
            if is_active:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#10B981')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row]
        st.dataframe(odf.style.apply(_off_style, axis=1), hide_index=True,
                     use_container_width=True, key="ssopen_off",
                     column_config=naver_linkcol(odf, '티커'))
    with col_def:
        is_active = defensive_now
        label = "🛡️ 방어 후보 (1+3+6+12M 수익률 합 1위)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown("<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>미국채10년·국고채10년·금현물·SOL초단기채 중 1+3+6+12M 수익률 합 1위 종목 100%</div>",
                    unsafe_allow_html=True)
        def_ranked = sorted(def_scores, key=def_scores.get, reverse=True)
        rows = [{'티커': c, '종목명': SSOPEN_TICKER_NAMES.get(c, c),
                 '1+3+6+12M 합': (f"{def_scores[c]*100:+.1f}%" if pd.notna(def_scores[c]) else 'N/A')}
                for c in def_ranked]
        ddf = pd.DataFrame(rows)

        def _def_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#EF4444')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(ddf.style.apply(_def_style, axis=1), hide_index=True,
                     use_container_width=True, key="ssopen_def",
                     column_config=naver_linkcol(ddf, '티커'))

    # 위험회피 필터 (cond1)
    st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:16px 0 8px 0;'>위험회피 필터 (cond1)</div>",
                unsafe_allow_html=True)
    risk_off = bool(last.get('risk_off', False))
    badge = (f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 발동 (방어 전환)</span>"
             if risk_off else
             f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>✅ 통과 (공격 허용)</span>")
    st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>또 메리츠와 동일 신호</b> "
                f"<span style='font-size:12px; color:#9CA3AF;'>(TIP·VWO·VEA 6M 모두 음수 <b>AND</b> (VIXY 6M 음수 또는 ≥ +{int(VIXY_SPIKE*100)}%) → 방어)</span></div>",
                unsafe_allow_html=True)
    tip6 = last.get('TIP_6m', np.nan)
    vwo6 = last.get('VWO_6m', np.nan)
    vea6 = last.get('VEA_6m', np.nan)
    vixy6 = last.get('VIXY_6m', np.nan)
    fdata = [
        {'자산': 'TIP', '6M 수익률': (f"{tip6*100:+.2f}%" if pd.notna(tip6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(tip6) and tip6 < 0) else '❌')},
        {'자산': 'VWO', '6M 수익률': (f"{vwo6*100:+.2f}%" if pd.notna(vwo6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(vwo6) and vwo6 < 0) else '❌')},
        {'자산': 'VEA', '6M 수익률': (f"{vea6*100:+.2f}%" if pd.notna(vea6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(vea6) and vea6 < 0) else '❌')},
        {'자산': 'VIXY', '6M 수익률': (f"{vixy6*100:+.2f}%" if pd.notna(vixy6) else 'N/A'),
         '발동조건': f'< 0 또는 ≥ +{int(VIXY_SPIKE*100)}%',
         '충족?': ('✅' if (pd.notna(vixy6) and (vixy6 < 0 or vixy6 >= VIXY_SPIKE)) else '❌')},
    ]
    st.dataframe(pd.DataFrame(fdata), hide_index=True, use_container_width=True, key="ssopen_filter")

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("ssopen")
    cost_rate = cost_pct / 100.0
    bt = run_backtest_ssopen(ss_prices, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다.")
        return
    bt = select_backtest_years(bt, "ssopen", y_col)
    perf = compute_performance(bt)

    # 벤치마크 (나스닥100 매수후보유)
    bench_bits = []
    for bc in SSOPEN_BENCHMARKS:
        col = f'cum_{bc}'
        if col in bt.columns and bt[f'ret_{bc}'].notna().sum() > 0:
            bcum = bt[col]
            b_cagr = bcum.iloc[-1] ** (12.0 / len(bt)) - 1.0 if bcum.iloc[-1] > 0 else -1.0
            b_mdd = (bcum / bcum.cummax().clip(lower=1.0) - 1.0).min()
            bench_bits.append(f"{SSOPEN_TICKER_NAMES.get(bc, bc)} 매수후보유 CAGR {b_cagr*100:.1f}%·MDD {b_mdd*100:.1f}%")
    if bench_bits:
        st.caption("📊 참고 벤치마크 — " + " / ".join(bench_bits) + "  → 전략이 수익↑·낙폭↓")

    detail_df = build_ssopen_detail(signals, bt)
    rule_act = rule_active_note(bt, ss_prices, [SSOPEN_NASDAQ] + SSOPEN_DEFENSE)
    settings_dict = {
        '전략': '쏘 연금 (국내 나스닥 단일 + cond1)',
        '위험회피 필터': f'cond1: TIP·VWO·VEA 6M 음수 AND (VIXY 6M 음수 또는 ≥ +{int(VIXY_SPIKE*100)}%) → 방어',
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '공격': f'{SSOPEN_NASDAQ}(미국나스닥100) 단일 100%',
        '방어': f'[{", ".join(SSOPEN_DEFENSE)}] 중 1+3+6+12M 수익률 합 1위 1종',
        '벤치마크': '나스닥100 매수후보유',
        '주의': '단일 종목 보유(집중형). 방어자산 상장시점이 달라 초기는 가용분만 선택. 연금/ISA 매매용.',
    }
    render_bt_title(t_col, rule_act)
    render_backtest_section(bt, perf, cost_rate, key_prefix="ssopen",
                            strat_color='#EC4899', strat_name='쏘 연금 전략',
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=_build_cf_excel(detail_df, signals, bt, ss_prices, _cf_ssopen, lambda t: SSOPEN_TICKER_NAMES.get(t, t)),
                            asset_prices=ss_prices.reindex(columns=[SSOPEN_NASDAQ] + SSOPEN_DEFENSE),
                            asset_names=SSOPEN_TICKER_NAMES,
                            rule_active=rule_act)


# ==========================================
# 또 연금 렌더 — 글로벌 듀얼모멘텀 + cond1
# ==========================================
def build_mamtax_detail(signals, bt):
    """또 연금 월별 상세 근거."""
    sig_by_month = {str(r['signal_month']): r for _, r in signals.iterrows()}
    rows = []
    for _, b in bt.iterrows():
        s = sig_by_month.get(b['signal_month'], {})
        vixy = s.get('VIXY_6m', np.nan)
        rows.append({
            '보유월': b['hold_month'],
            '국면': '🛡️방어' if b['defensive'] else '⚔️공격',
            '보유(실운용)': b['hold'],
            'cond1': '🛑발동' if s.get('risk_off') else '✅통과',
            'VIXY 6M': (f"{vixy*100:+.1f}%" if pd.notna(vixy) else 'N/A'),
            '월수익률': f"{b['ret_strategy']*100:+.2f}%",
            '누적': f"{b['cum_strategy']:.2f}",
        })
    return pd.DataFrame(rows)


def render_mamtax():
    with st.spinner("국내 ETF 데이터 로딩 중..."):
        mp = load_mamtax_prices()
        us_prices = load_monthly_prices()  # cond1 신호자산(TIP/VWO/VEA/VIXY)

    if mp.empty:
        st.error(f"📁 {STRATEGY_NAMES['mamtax']} 데이터가 없습니다. `data/snowball_kr/monthly/`에 "
                 f"공격 {len(MAMTAX_OFFENSE)}종·방어 {len(MAMTAX_DEFENSE)}종이 수집됐는지 확인하세요.")
        return
    missing = [t for t in (MAMTAX_OFFENSE + MAMTAX_DEFENSE) if t not in mp.columns]
    if missing:
        st.warning(f"⚠️ 누락: {', '.join(f'{t}({MAMTAX_TICKER_NAMES.get(t, t)})' for t in missing)}")

    signals = compute_signals_mamtax(mp, us_prices)
    valid = signals.index[signals['holds'].notna()]
    if len(valid) == 0:
        st.error(f"유효한 신호월이 없습니다. (cond1 자산 TIP/VWO/VEA/VIXY와 공격 12M {MAMTAX_TOP_OFF}종 확인)")
        return
    last = signals.loc[valid[-1]]
    defensive_now = bool(last['defensive'])
    holds = last['holds'] or {}
    hold_set = set(holds)
    held_live = {mamtax_live_ticker(t) for t in hold_set}
    hold_disp = " · ".join(
        f"<span style='color:{ASSET_COLORS.get(mamtax_live_ticker(t), '#E5E7EB')};'>"
        f"{mamtax_live_name(t)} {holds[t]*100:.0f}%</span>"
        for t in holds)

    st.markdown(
        f"<div style='font-size:1.5rem; font-weight:800; margin-bottom:8px;'>공격 · 방어 자산 현황 "
        f"<span style='font-size:12px; color:#9CA3AF; font-weight:500;'>(기준: {valid[-1]} 월말)</span></div>",
        unsafe_allow_html=True)
    _mode_badge(defensive_now, hold_disp)
    render_month_monitor(signals, mp, compute_signals_mamtax,
                         MAMTAX_OFFENSE + MAMTAX_DEFENSE, "KR",
                         name=lambda t: MAMTAX_TICKER_NAMES.get(t, t),
                         alias=mamtax_live_ticker, us_inputs=SIGNAL_ASSETS, strategy="mamtax")
    st.caption("ℹ️ 신호·백테스트는 장수 종목(133690·102110)으로 계산하고, 표시·매매는 실운용 종목"
               "(379810 KODEX 미국나스닥100·278530 KODEX 200TR)으로 안내합니다.")

    off_scores = last.get('off_scores', {}) or {}
    def_scores = last.get('def_scores', {}) or {}

    col_off, col_def = st.columns(2)
    with col_off:
        is_active = not defensive_now
        label = f"⚔️ 공격 (12M 수익률 상위{MAMTAX_TOP_OFF}·양수 균등)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#10B981' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>{len(MAMTAX_OFFENSE)}종 중 12M 수익률 "
                    f"상위 {MAMTAX_TOP_OFF}위 → 12M 음수 제외 → 남은 승자 균등(듀얼모멘텀)</div>",
                    unsafe_allow_html=True)
        ranked = sorted(off_scores, key=off_scores.get, reverse=True)
        rows = []
        for rk, t in enumerate(ranked, 1):
            lt = mamtax_live_ticker(t)
            rows.append({'순위': rk, '실운용': lt, '종목명': mamtax_live_name(t),
                         '12M수익률': f"{off_scores[t]*100:+.1f}%",
                         '보유': (f"{holds[t]*100:.0f}%" if t in hold_set else '—')})
        odf = pd.DataFrame(rows)

        def _off_style(row):
            if is_active and naver_code(row['실운용']) in held_live:
                c = ASSET_COLORS.get(naver_code(row['실운용']), '#10B981')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row]
        st.dataframe(odf.style.apply(_off_style, axis=1), hide_index=True,
                     width="stretch", height="content", key="mamtax_off",
                     column_config=naver_linkcol(odf, '실운용'))
    with col_def:
        is_active = defensive_now
        label = "🛡️ 방어 후보 (3M MA이격도 상위2)" + ("" if is_active else "  · 비활성")
        st.markdown(f"<div style='font-weight:800; font-size:15px; margin-bottom:4px; "
                    f"color:{'#EF4444' if is_active else '#9CA3AF'};'>{label}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:11px; color:#9CA3AF; margin-bottom:2px;'>{len(MAMTAX_DEFENSE)}종 중 "
                    "3M MA이격도 상위 2종, 각 50% (cond1 발동 시)</div>",
                    unsafe_allow_html=True)
        def_ranked = sorted(def_scores, key=def_scores.get, reverse=True)
        rows = [{'티커': c, '종목명': MAMTAX_TICKER_NAMES.get(c, c),
                 '3M MA이격도': (f"{def_scores[c]*100:+.1f}%" if pd.notna(def_scores[c]) else 'N/A'),
                 '보유': (f"{holds[c]*100:.0f}%" if c in hold_set else '—')}
                for c in def_ranked]
        ddf = pd.DataFrame(rows)

        def _def_style(row):
            if is_active and naver_code(row['티커']) in hold_set:
                c = ASSET_COLORS.get(naver_code(row['티커']), '#EF4444')
                return [f'background-color: {c}44; font-weight: 800;' for _ in row]
            return ['color: #9CA3AF;' for _ in row] if not is_active else ['' for _ in row]
        st.dataframe(ddf.style.apply(_def_style, axis=1), hide_index=True,
                     use_container_width=True, key="mamtax_def",
                     column_config=naver_linkcol(ddf, '티커'))

    # 위험회피 필터 (cond1)
    st.markdown("<div style='font-size:1.5rem; font-weight:800; margin:16px 0 8px 0;'>위험회피 필터 (cond1)</div>",
                unsafe_allow_html=True)
    risk_off = bool(last.get('risk_off', False))
    badge = (f"<span style='font-size:13px; font-weight:900; color:#EF4444; background:#EF444418; padding:3px 10px; border-radius:6px;'>🛑 발동 (방어 전환)</span>"
             if risk_off else
             f"<span style='font-size:13px; font-weight:900; color:#10B981; background:#10B98118; padding:3px 10px; border-radius:6px;'>✅ 통과 (공격 허용)</span>")
    st.markdown(f"<div style='margin-bottom:6px;'>{badge} <b>쏘 연금·또 메리츠와 동일 신호</b> "
                f"<span style='font-size:12px; color:#9CA3AF;'>(TIP·VWO·VEA 6M 모두 음수 <b>AND</b> (VIXY 6M 음수 또는 ≥ +{int(VIXY_SPIKE*100)}%) → 방어)</span></div>",
                unsafe_allow_html=True)
    tip6 = last.get('TIP_6m', np.nan)
    vwo6 = last.get('VWO_6m', np.nan)
    vea6 = last.get('VEA_6m', np.nan)
    vixy6 = last.get('VIXY_6m', np.nan)
    fdata = [
        {'자산': 'TIP', '6M 수익률': (f"{tip6*100:+.2f}%" if pd.notna(tip6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(tip6) and tip6 < 0) else '❌')},
        {'자산': 'VWO', '6M 수익률': (f"{vwo6*100:+.2f}%" if pd.notna(vwo6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(vwo6) and vwo6 < 0) else '❌')},
        {'자산': 'VEA', '6M 수익률': (f"{vea6*100:+.2f}%" if pd.notna(vea6) else 'N/A'),
         '발동조건': '< 0', '충족?': ('✅' if (pd.notna(vea6) and vea6 < 0) else '❌')},
        {'자산': 'VIXY', '6M 수익률': (f"{vixy6*100:+.2f}%" if pd.notna(vixy6) else 'N/A'),
         '발동조건': f'< 0 또는 ≥ +{int(VIXY_SPIKE*100)}%',
         '충족?': ('✅' if (pd.notna(vixy6) and (vixy6 < 0 or vixy6 >= VIXY_SPIKE)) else '❌')},
    ]
    st.dataframe(pd.DataFrame(fdata), hide_index=True, use_container_width=True, key="mamtax_filter")

    # 백테스트
    st.markdown("---")
    t_col, y_col, cost_pct = render_backtest_controls("mamtax")
    cost_rate = cost_pct / 100.0
    bt = run_backtest_mamtax(mp, signals, cost=cost_rate, with_attribution=True)
    if bt.empty:
        st.warning("백테스트 데이터가 충분하지 않습니다.")
        return
    bt = select_backtest_years(bt, "mamtax", y_col)
    perf = compute_performance(bt)

    bench_bits = []
    for bc in MAMTAX_BENCHMARKS:
        col = f'cum_{bc}'
        if col in bt.columns and bt[f'ret_{bc}'].notna().sum() > 0:
            bcum = bt[col]
            b_cagr = bcum.iloc[-1] ** (12.0 / len(bt)) - 1.0 if bcum.iloc[-1] > 0 else -1.0
            b_mdd = (bcum / bcum.cummax().clip(lower=1.0) - 1.0).min()
            bench_bits.append(f"{mamtax_live_name(bc)} 매수후보유 CAGR {b_cagr*100:.1f}%·MDD {b_mdd*100:.1f}%")
    if bench_bits:
        st.caption("📊 참고 벤치마크 — " + " / ".join(bench_bits) + "  → 전략이 수익↑·낙폭↓")

    detail_df = build_mamtax_detail(signals, bt)
    rule_act = rule_active_note(bt, mp, MAMTAX_OFFENSE + MAMTAX_DEFENSE)
    settings_dict = {
        '전략': f"{STRATEGY_NAMES['mamtax']} (글로벌 듀얼모멘텀 + cond1)",
        '공격': f'{len(MAMTAX_OFFENSE)}종 중 12M 수익률 상위{MAMTAX_TOP_OFF} → 12M 음수 제외 → 승자 균등(듀얼모멘텀)',
        '방어': f'{len(MAMTAX_DEFENSE)}종 중 3M MA이격도 상위2, 각 50% (cond1 발동 시)',
        '위험회피 필터': f'cond1: TIP·VWO·VEA 6M 음수 AND (VIXY 6M 음수 또는 ≥ +{int(VIXY_SPIKE*100)}%)',
        '거래비용/교체': f"{cost_pct:.2f}%",
        '기간': f"{perf['n_months']}개월 ({bt['hold_month'].iloc[0]} ~ {bt['hold_month'].iloc[-1]})",
        '규칙 실제 가동': f"{rule_act[1]}개월" if rule_act else "전 기간 (후보 전종목 상장 완료 상태로 시작)",
        '벤치마크': '나스닥100·KOSPI200 매수후보유',
        '티커': '신호·백테스트=133690·102110, 실운용=379810·278530. CSI300과 은은 실제 ETF 월봉 사용.',
        '주의': '상장 이력이 짧은 ETF는 선택에 필요한 월봉이 쌓인 시점부터 후보에 포함.',
    }
    render_bt_title(t_col, rule_act)
    live_assets = list(dict.fromkeys(map(mamtax_live_ticker, MAMTAX_OFFENSE + MAMTAX_DEFENSE)))
    alias_prices = load_mamtax_prices(tickers=tuple(MAMTAX_LIVE_ALIAS.values()))
    asset_prices = pd.concat([mp, alias_prices], axis=1).reindex(columns=live_assets)
    render_backtest_section(bt, perf, cost_rate, key_prefix="mamtax",
                            strat_color='#F97316', strat_name=f"{STRATEGY_NAMES['mamtax']} 전략",
                            detail_df=detail_df, settings_dict=settings_dict,
                            excel_detail_df=_build_cf_excel(detail_df, signals, bt, mp, _cf_mamtax, mamtax_live_name),
                            asset_prices=asset_prices, asset_names=MAMTAX_TICKER_NAMES,
                            rule_active=rule_act)


# ==========================================
# 통합 포트 — 계좌별 전략 배정 비교
# ==========================================

STRATEGY_COLORS = {
    'meritz': '#10B981',
    'so': '#F59E0B',
    'ko': '#0EA5E9',
    'pen': '#8B5CF6',
    'ssopen': '#EC4899',
    'mamtax': '#F97316',
}
HIDDEN_STRATEGIES = {'so', 'ko'}


def strategy_sources():
    return {
        'meritz': (lambda: prices, lambda p: compute_signals(p, div_yield), run_backtest),
        'so': (lambda: prices, compute_signals_so, run_backtest_so),
        'ko': (load_ko_prices, compute_signals_ko, run_backtest_ko),
        'pen': (load_pen_prices, compute_signals_pension, run_backtest_pension),
        'ssopen': (load_ssopen_prices, lambda p: compute_signals_ssopen(p, prices), run_backtest_ssopen),
        'mamtax': (load_mamtax_prices, lambda p: compute_signals_mamtax(p, prices), run_backtest_mamtax),
    }



def build_all_strategy_returns(cost_rate, keys, strategy_data):
    """개별 탭과 동일한 백테스트에서 보유월별 순수익·국면·ETF 내역을 가져온다."""
    sources = strategy_sources()
    out, regimes, backtests = {}, {}, {}
    for key in keys:
        px, signals = strategy_data[key]
        backtest = sources[key][2]
        if px.empty:
            continue
        bt = backtest(px, signals, cost=cost_rate, with_attribution=True)
        if not bt.empty:
            backtests[key] = bt
            by_month = bt.set_index('hold_month')
            out[key] = by_month['ret_strategy']
            regimes[key] = by_month['defensive'].astype('boolean')
    return pd.DataFrame(out).sort_index(), pd.DataFrame(regimes).sort_index(), backtests


def _shade_signed(v, cap):
    if pd.isna(v) or cap <= 0:
        return ''
    a = min(abs(v) / cap, 1.0) * 0.55
    return f"background-color: rgba({'239,68,68' if v < 0 else '34,197,94'},{a:.3f})"


def _shade_corr(v):
    if pd.isna(v):
        return ''
    a = min(max(float(v), 0.0), 1.0) * 0.55
    return f"background-color: rgba(239,68,68,{a:.3f})"


def _allocation_default_amounts():
    """개인별 기본 잔액은 Streamlit Secrets에서 읽는다."""
    empty = (0, 0, 0, 0)
    try:
        config = st.secrets.get('snowball_allocation', {})
    except FileNotFoundError:
        return empty
    amounts = config.get('default_amounts_manwon') if hasattr(config, 'get') else None
    return normalize_balance_amounts(amounts) or empty


def _restore_allocation_balances():
    """새 세션에서만 저장한 금액을 폼 위젯에 복원한다."""
    if st.session_state.get('allocation_storage_ready'):
        return
    st.session_state['allocation_storage_ready'] = True
    if 'allocation_submitted_manwon' in st.session_state:
        return
    saved = st.session_state['allocation_balance_storage'].loaded
    amounts = normalize_balance_amounts(saved.get('amounts')) if saved else None
    if amounts is not None:
        for i, amount in enumerate(amounts):
            st.session_state[f'allocation_manwon_{i}'] = amount


def render_allocation_pair(ranked, results, names, amounts, candidate_label):
    """두 조합의 배정과 공통 확정월 성과를 나란히 표시한다."""
    with st.expander("조합 두 개 비교"):
        a_col, b_col = st.columns(2)
        options = range(1, len(results) + 1)
        a = a_col.selectbox("조합 A", options, index=None, format_func=candidate_label,
                            key="allocation_pair_a")
        b = b_col.selectbox("조합 B", options, index=None, format_func=candidate_label,
                            key="allocation_pair_b")
        if a is None or b is None:
            return
        if a == b:
            st.info("서로 다른 조합을 선택해 주세요.")
            return

        labels = {a: f"A · {a}번", b: f"B · {b}번"}
        selected = ranked.set_index('조합').loc[[a, b]]
        allocation = pd.DataFrame({'계좌': names, '잔액 (만원)': amounts})
        account_cols = [f"{i + 1}. {name}" for i, name in enumerate(names)]
        for key, label in labels.items():
            allocation[label] = selected.loc[key, account_cols].tolist()

        formats = {
            '연복리': '{:.2f}%', 'MDD': '{:.2f}%', '샤프': '{:.2f}', '소르티노': '{:.2f}',
            '종합 점수': '{:.1f}', '최악 월': '{:.2f}%', '하위 5% 월 평균': '{:.2f}%',
            '최장 고점 회복(개월)': '{:d}', '미회복 경과(개월)': '{:d}',
        }
        metrics = {'지표': list(formats)}
        for key, label in labels.items():
            metrics[label] = [fmt.format(selected.at[key, metric]) if pd.notna(selected.at[key, metric]) else '—'
                              for metric, fmt in formats.items()]

        allocation_col, metrics_col = st.columns(2)
        with allocation_col:
            st.markdown("**계좌별 배정**")
            st.dataframe(allocation, hide_index=True, width="stretch",
                         column_config={'잔액 (만원)': st.column_config.NumberColumn(format="localized")},
                         key="allocation_pair_accounts")
        with metrics_col:
            st.markdown("**성과 지표**")
            st.dataframe(pd.DataFrame(metrics), hide_index=True, width="stretch", height="content",
                         key="allocation_pair_metrics")

        chart_columns = st.columns(2)
        for chart_col, (field, title, baseline) in zip(
            chart_columns, [('equity', '누적 수익률', 1), ('dd', '고점 대비 낙폭', 0)]
        ):
            chart = go.Figure()
            for (key, label), color, dash in zip(labels.items(), ('#38BDF8', '#F59E0B'), ('solid', 'dot')):
                values = results[key - 1][0][field]
                initial_month = str(pd.Period(values.index[0], freq='M') - 1)
                chart.add_trace(go.Scatter(
                    x=[initial_month, *values.index], y=[0, *(values - baseline)],
                    name=label, line={'color': color, 'width': 2.5, 'dash': dash},
                    hovertemplate='%{y:.2%}',
                ))
            chart.update_layout(
                title=title, height=285, template='plotly_dark', hovermode='x unified',
                yaxis_tickformat='.0%', legend={'orientation': 'h'},
                margin={'l': 10, 'r': 10, 't': 45, 'b': 10},
            )
            chart_col.plotly_chart(chart, width="stretch", key=f"allocation_pair_{field}")


def render_combined_month(by_strategy, nmap, strategy_data):
    month = current_holding_month()
    with st.expander(f"{month.month}월 통합 포트 일별 수익률", expanded=True):
        returns = {}
        for key, amount in by_strategy.items():
            if amount <= 0:
                continue
            _, signals = strategy_data[key]
            market = "US" if key in ("meritz", "so") else "KR"
            alias = mamtax_live_ticker if key == "mamtax" else str
            weights = holding_weights(signal_for_month(signals, month - 1), alias)
            performance = month_performance(load_monitor_snapshot(market), weights, month)
            if not performance.empty:
                returns[key] = performance["포트 누적"]

        performance = combine_month_performance(returns, by_strategy)
        if performance.empty:
            st.caption("선택한 전략들의 전월 확정 신호와 공통 거래일 종가가 들어오면 표시됩니다.")
            return
        st.metric("이번 달 통합 누적", f'{performance["포트 누적"].iloc[-1]:+.2%}')
        total = sum(by_strategy.values())
        mix = " · ".join(f"{nmap[key]} {amount / total:.1%}"
                         for key, amount in by_strategy.items() if amount > 0)
        st.caption(f"{format_trading_date(performance.index[-1])} 종가까지 · {mix}")
        st.caption("입력 금액의 월초 비중으로 합산 · 공통 거래일 기준 · 환율·거래비용 미포함")
        labels = {"포트 누적": "포트 누적",
                  **{f"{key} 누적": f"{nmap[key]} 누적" for key in returns}}
        render_daily_performance(performance, "combined", labels)


def render_combined():
    st.markdown("### 통합 포트 · 계좌별 전략 배정")
    st.caption("계좌마다 잔액 전부를 네 전략 중 하나에 배정합니다. "
               "전략당 한 계좌를 선택하면 전략이 겹치지 않는 24개 조합을 비교합니다.")
    nmap = {key: name for key, name in STRATEGY_NAMES.items() if key not in HIDDEN_STRATEGIES}
    keys = list(nmap)
    names = [f"계좌 {i + 1}" for i in range(4)]
    for i, amount in enumerate(_allocation_default_amounts()):
        st.session_state.setdefault(f'allocation_manwon_{i}', amount)
    with st.form('allocation_balances', enter_to_submit=False):
        *amount_columns, submit_column = st.columns(5, vertical_alignment='bottom')
        amounts = tuple(
            col.number_input(f"{name} (만원)", min_value=0, step=1, key=f"allocation_manwon_{i}")
            for i, (col, name) in enumerate(zip(amount_columns, names))
        )
        distinct = submit_column.checkbox("전략당 한 계좌", key="allocation_distinct")
        submitted = submit_column.form_submit_button("입력완료", type="primary")
        if submitted:
            st.session_state['allocation_submitted_manwon'] = amounts
            st.session_state['allocation_submitted_distinct'] = distinct
            for key in ('allocation_candidate', 'allocation_pair_a', 'allocation_pair_b'):
                st.session_state.pop(key, None)

    storage = browser_balance_storage(
        key='allocation_balance_storage',
        data={'restore': not st.session_state.get('allocation_storage_ready'), 'save': amounts if submitted else None},
        default={'loaded': None, 'write_ok': True},
        on_loaded_change=_restore_allocation_balances,
        on_write_ok_change=lambda: None,
    )
    if storage.write_ok is False:
        st.caption("브라우저에서 저장이 차단되어 이 세션에서만 금액이 유지됩니다.")

    if 'allocation_submitted_manwon' not in st.session_state:
        return
    amounts = st.session_state['allocation_submitted_manwon']
    total = sum(amounts)
    if not total:
        st.info("잔액을 한 계좌 이상 입력해 주세요.")
        return
    distinct = st.session_state.get('allocation_submitted_distinct', False)
    candidates = allocation_choices(amounts, keys, distinct=distinct)
    def candidate_label(candidate):
        assignment = candidates[candidate - 1][0]
        return f"{candidate}번 · " + " / ".join(
            f"{name} → {nmap[key]}" for name, key in zip(names, assignment))

    default_candidate = next(i for i, (assignment, _) in enumerate(candidates)
                             if assignment == tuple(keys))
    picked = st.selectbox("상세히 볼 조합", range(1, len(candidates) + 1), index=default_candidate,
                          format_func=candidate_label, key="allocation_candidate")
    assignment, by_strategy = candidates[picked - 1]
    strategy_data = {}
    for key, (load_prices, compute, _) in strategy_sources().items():
        if key in keys:
            px = load_prices()
            strategy_data[key] = (px, compute(px) if not px.empty else pd.DataFrame())
    render_combined_month(by_strategy, nmap, strategy_data)

    common_only = st.checkbox("2017년부터 보기 · 네 전략 공통 구간", key="allocation_history_2017")
    cost_rate = 0.0025
    with st.spinner("확정월 기준으로 배정 조합을 비교하는 중…"):
        R, regimes, backtests = build_all_strategy_returns(cost_rate, keys, strategy_data)
        unavailable = [nmap[k] for k in keys if k not in R or R[k].isna().all()]
        if unavailable:
            st.warning("수익률 이력이 없는 전략 · " + ", ".join(unavailable))
            return
        # 미국·한국 월말이 모두 지난 뒤 해당 월을 집계한다.
        current_month = pd.Timestamp.now(tz='America/New_York').strftime('%Y-%m')
        last_closed = str(pd.Period(current_month, freq='M') - 1)
        R = R[keys]
        if common_only:
            R = R.loc[R.index >= '2017-01']
        R = comparison_window(R, last_closed, extended=not common_only)
        if len(R) < 2:
            st.info("조합을 비교할 확정 이력이 2개월 이상 필요합니다.")
            return
        comparison_returns = R.fillna(0)
        results = compare_allocations(comparison_returns, candidates)

    span = R.index
    st.markdown("#### 배정 조합 비교")
    period_label = "2017년 이후 공통 구간" if common_only else "장기 구간"
    st.caption(f"{period_label} · 확정월 {span[0]}~{span[-1]} · {len(span)}개월 · 총 {total:,}만원 · "
               f"{len(candidates)}개 조합 · 교체비용 {cost_rate:.2%}")
    if not common_only:
        st.caption("전략 수익률 이력이 없는 달은 해당 배정금을 수익률 0%인 현금으로 계산합니다. "
                   "전략별 첫 확정월 · " + " / ".join(f"{nmap[key]} {R[key].first_valid_index()}" for key in keys))
    st.caption("입력 금액으로 정해진 비중을 매월 유지한다고 가정합니다. 또 메리츠는 달러 수익률, "
               "국내 전략은 원화 수익률로 합산합니다. 환율·세금·계좌 간 비중 조정 비용은 별도입니다.")
    sort_options = {
        '연복리 수익률': ('연복리', False),
        '종합 점수': ('종합 점수', False),
        '샤프': ('샤프', False),
        '소르티노': ('소르티노', False),
        '최대 낙폭 방어': ('MDD', False),
        '최악 월 방어': ('최악 월', False),
        '하위 5% 월 방어': ('하위 5% 월 평균', False),
        '회복기간 단축': ('최장 고점 회복(개월)', True),
    }
    rows = []
    for i, ((assignment, _), (stats, score)) in enumerate(zip(candidates, results), start=1):
        rows.append({
            '조합': i, '종합 점수': score, '연복리': stats['cagr'] * 100,
            '샤프': stats['sharpe'], '소르티노': stats['sortino'],
            'MDD': stats['mdd'] * 100, '최악 월': stats['worst'] * 100,
            '하위 5% 월 평균': stats['tail'] * 100,
            '최장 고점 회복(개월)': stats['longest'],
            '미회복 경과(개월)': stats['periods'][-1]['months']
                if stats['periods'] and stats['periods'][-1]['recovered'] is None else 0,
            **{f"{j + 1}. {name}": nmap.get(key, '—')
               for j, (name, key) in enumerate(zip(names, assignment))},
        })
    sort_by = st.selectbox("우선 비교 기준", sort_options.keys(), key="allocation_sort")
    st.caption("기본 정렬은 연복리 수익률입니다. 종합 점수는 표시된 기간의 후보 조합끼리 다시 매깁니다.")
    metric, ascending = sort_options[sort_by]
    ranked = pd.DataFrame(rows).sort_values([metric, '조합'], ascending=[ascending, True])
    percent = {col: st.column_config.NumberColumn(format="%.2f%%")
               for col in ('연복리', 'MDD', '최악 월', '하위 5% 월 평균')}
    ratios = {col: st.column_config.NumberColumn(format="%.2f") for col in ('종합 점수', '샤프', '소르티노')}
    st.dataframe(ranked, hide_index=True, width="stretch", column_config=percent | ratios,
                 key="allocation_comparison")
    with st.expander("지표와 점수 계산 방식"):
        st.markdown(
            "- **연복리**는 월별 수익률을 복리로 연결한 연환산 수익률입니다. "
            "**샤프**는 월평균 수익을 전체 변동성으로, **소르티노**는 하락 편차로 나눠 연환산합니다. "
            "두 지표의 기준수익률은 0%이고 분모가 0이면 값을 비워둡니다.\n"
            "- **MDD**는 월말 기준 고점 대비 최대 낙폭입니다. **최악 월**은 단일 월 최저 수익률이고, "
            "**하위 5% 월 평균**은 수익률이 낮은 순으로 전체 월의 5%를 올림해 평균합니다. "
            "세 지표 모두 값이 높을수록 양호합니다.\n"
            "- **최장 고점 회복**은 직전 고점에서 다시 그 수준에 닿을 때까지의 최장 기간입니다. "
            "관측 종료일까지 회복하지 못한 구간은 그때까지의 경과월을 포함하며 미회복 열에 표시합니다.\n"
            "- **종합 점수**는 위 일곱 지표의 후보 내 순위 백분율을 같은 비중으로 평균합니다. "
            "동일한 전략별 금액은 순위에 한 번만 반영하며, 계산 불가 지표에는 50점을 적용합니다. "
            "같은 과거 구간에서 고른 순위이므로 이후에도 유지된다는 보장은 없습니다."
        )

    render_allocation_pair(ranked, results, names, amounts, candidate_label)

    W = {key: amount / total for key, amount in by_strategy.items() if amount > 0}
    base, score = results[picked - 1]
    st.dataframe(pd.DataFrame([
        {'계좌': name, '배정 전략': nmap.get(key, '—'), '금액 (만원)': amount,
         '전체 비중': amount / total * 100}
        for name, amount, key in zip(names, amounts, assignment)
    ]), hide_index=True, width="stretch",
        column_config={'금액 (만원)': st.column_config.NumberColumn(format="localized"),
                       '전체 비중': st.column_config.NumberColumn(format="%.2f%%")})
    worst_month = base['ret'].idxmin()
    st.caption(f"종합 {score:.1f}점 · 최악 월 {worst_month} {base['worst']:+.2%} · "
               f"하위 5% 월 평균 {base['tail']:+.2%} · 최장 고점 회복 {base['longest']}개월")
    if base['periods']:
        worst = min(base['periods'], key=lambda period: period['mdd'])
        recovery = (f"{worst['recovered']} 회복 ({worst['months']}개월)"
                    if worst['recovered'] else f"{worst['months']}개월 경과 · 미회복")
        st.caption(f"최대 낙폭 {worst['mdd']:.2%} · 고점 {worst['peak']} → "
                   f"저점 {worst['trough']} → {recovery}")
    monthly, effective, contributions = build_combined_monthly(
        R, regimes, W, missing_as_cash=not common_only)


    st.markdown("#### 선택 조합 성과")
    st.caption("계좌 배정에 따른 고정 비중을 모든 비교 전략의 동일한 확정월 구간에 적용했습니다.")
    latest_month = span[-1]
    monthly = monthly.loc[span].copy()
    monthly['자산배수'] = base['equity']
    monthly['누적수익률'] = base['equity'] - 1
    monthly['낙폭'] = base['dd']
    effective = effective.loc[span]
    contributions = contributions.loc[span]
    offense_ratio = monthly['공격투자비율'].mean()
    defense_ratio = monthly['방어투자비율'].mean()
    cash_ratio = monthly.get('미운용 현금비율')
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("CAGR", f"{base['cagr']*100:.1f}%")
    c2.metric("누적수익률", f"{base['cum']*100:,.1f}%")
    c3.metric("MDD", f"{base['mdd']*100:.1f}%", delta_color="inverse")
    c4.metric("공격투자비율", f"{offense_ratio:.1%}")
    c5.metric("방어투자비율", f"{defense_ratio:.1%}")
    c6.metric("승률", f"{base['win']*100:.0f}%", delta=f"{base['n']}개월")
    if cash_ratio is not None:
        st.caption(f"선택 조합의 평균 미운용 현금 비중 **{cash_ratio.mean():.1%}**")
    extra_stats = pd.DataFrame([{
        '평균 월수익률': base['ret'].mean(), '최고 월수익률': base['ret'].max(),
        '최저 월수익률': base['ret'].min(), 'Sharpe': base['sharpe'], 'Sortino': base['sortino']}])
    st.dataframe(extra_stats.style.format({'평균 월수익률': '{:+.2%}', '최고 월수익률': '{:+.2%}',
                 '최저 월수익률': '{:+.2%}', 'Sharpe': '{:.2f}', 'Sortino': '{:.2f}'}),
                 hide_index=True, width='stretch', key='comb_extra_stats')
    st.caption(f"성과 집계 기간 **{span[0]}~{latest_month}** · {base['n']}개월 · "
               f"최근 확정월 수익률 **{base['ret'].iloc[-1]:+.2%}**")
    st.caption("공격·방어 비율은 월별 전략 국면에 투자 비중을 곱한 기간 평균입니다. "
               "승률과 평균 수익률은 방어월을 포함한 전체 월 기준입니다.")

    heatmap_input = pd.DataFrame({'투자월': span, '종합전략': base['ret'].to_numpy() * 100})
    heatmap = get_monthly_heatmap(heatmap_input, '종합전략')
    initial_month = str(pd.Period(span[0], freq='M') - 1)
    equity_with_initial = pd.concat([pd.Series({initial_month: 1.}), base['equity']])
    mdd_periods = get_mdd_history(equity_with_initial, limit=None)
    summary = pd.DataFrame([
        ('CAGR', base['cagr']), ('누적수익률', base['cum']), ('MDD', base['mdd']),
        ('공격투자비율', offense_ratio), ('방어투자비율', defense_ratio), ('승률', base['win']),
        ('평균 월수익률', base['ret'].mean()), ('최고 월수익률', base['ret'].max()),
        ('최저 월수익률', base['ret'].min()), ('Sharpe', base['sharpe']),
        ('Sortino', base['sortino']), ('집계개월', base['n'])], columns=['지표', '값'])
    if cash_ratio is not None:
        summary.loc[len(summary)] = ['미운용 현금비율', cash_ratio.mean()]
    allocation = pd.DataFrame([{'전략': nmap[k], '입력금액(만원)': by_strategy.get(k, 0), '비중': W.get(k, 0.)}
                               for k in keys])
    asset_names = KO_TICKER_NAMES | PEN_TICKER_NAMES | SSOPEN_TICKER_NAMES | MAMTAX_TICKER_NAMES
    attribution = combined_snowball_attribution(backtests, monthly['종합전략'], effective, asset_names)
    report = build_combined_excel(summary, allocation, monthly, effective, contributions,
                                  R, heatmap.data / 100, mdd_periods, nmap, cost_rate,
                                  attribution=attribution)
    st.download_button('📥 종합 엑셀 리포트 다운로드', data=report,
                       file_name=f'스노우볼_종합전략_{span[0]}_{latest_month}.xlsx',
                       mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                       key='comb_xls')
    st.markdown('#### 🗓️ 상세 분석 · 월별 수익률 히트맵 & 전체 MDD 기간')
    hm_col, mdd_col = st.columns([7, 3])
    with hm_col:
        st.dataframe(heatmap, width='stretch', key='comb_heatmap')
    with mdd_col:
        st.dataframe(mdd_periods, hide_index=True, width='stretch', key='comb_mdd_periods')
    with st.expander('월별 종합전략 상세 기록'):
        st.dataframe(monthly.style.format({col: '{:.2%}' for col in monthly if col != '자산배수'}
                       | {'자산배수': '{:,.3f}'}), width='stretch', key='comb_monthly_detail')

    # ---- 개별 vs 통합 비교표 ----
    st.markdown("#### 3️⃣ 개별 전략 vs 통합 (공통구간, 같은 자로 비교)")
    rows = []
    for key in W:
        s = portfolio_stats(comparison_returns[key])
        rows.append({'전략': nmap[key], '비중': f"{W[key]*100:.1f}%",
                     'CAGR': s['cagr']*100, 'MDD': s['mdd']*100,
                     'Sortino': s['sortino'], 'Sharpe': s['sharpe'],
                     latest_month: R.loc[latest_month, key]*100})
    rows.append({'전략': '★ 통합 포트', '비중': '100%',
                 'CAGR': base['cagr']*100, 'MDD': base['mdd']*100,
                 'Sortino': base['sortino'], 'Sharpe': base['sharpe'],
                 latest_month: base['ret'].iloc[-1]*100})
    cmp_df = pd.DataFrame(rows)
    st.dataframe(
        cmp_df.style.format({'CAGR': '{:.2f}%', 'MDD': '{:.2f}%', 'Sortino': '{:.2f}',
                             'Sharpe': '{:.2f}', latest_month: '{:.2f}%'}, na_rep='—')
        .apply(lambda s: ['font-weight:800; background-color:rgba(59,130,246,.15)'
                          if v == '★ 통합 포트' else '' for v in cmp_df['전략']], axis=0),
        width="stretch", hide_index=True, key="comb_cmp")
    best = cmp_df.iloc[:-1]['Sharpe'].max()
    if base['sharpe'] > best + 1e-10:
        st.success(f"공통 구간에서 선택 조합의 샤프 {base['sharpe']:.2f}는 개별 최고 {best:.2f}보다 높았습니다.")

    # ---- 자산곡선 ----
    st.markdown("#### 4️⃣ 자산곡선 & 낙폭")
    fig = go.Figure()
    for key in W:
        s = portfolio_stats(comparison_returns[key])
        col = STRATEGY_COLORS[key]
        fig.add_trace(go.Scatter(x=list(s['equity'].index), y=s['equity'].values,
                                 name=nmap[key], line=dict(width=1.2, color=col),
                                 opacity=0.45))
    fig.add_trace(go.Scatter(x=list(base['equity'].index), y=base['equity'].values,
                             name='★ 통합 포트', line=dict(width=3.4, color='#FFFFFF')))
    fig.update_layout(height=420, yaxis_type='log', template='plotly_dark',
                      yaxis_title='누적 (로그)', margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation='h', y=1.12))
    st.plotly_chart(fig, width="stretch", key="comb_eq")

    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(x=list(base['dd'].index), y=base['dd'].values*100,
                              fill='tozeroy', name='통합 낙폭',
                              line=dict(color='#EF4444', width=1.5)))
    fig2.update_layout(height=240, template='plotly_dark', yaxis_title='낙폭 (%)',
                       margin=dict(l=10, r=10, t=10, b=10), showlegend=False)
    st.plotly_chart(fig2, width="stretch", key="comb_dd")

    # ---- 기여도 ----
    st.markdown("#### 5️⃣ 특정 달 기여도 — 그달 전체를 누가 끌어내렸나")
    months = list(base['ret'].index)[::-1]
    pick = st.selectbox("월 선택", months, index=0, key="comb_month")
    crows = []
    for key in W:
        r = R.loc[pick, key] if pick in R.index else np.nan
        if pd.isna(r):
            continue
        crows.append({'전략': nmap[key], '비중': effective.loc[pick, key]*100,
                      '그달 수익률': r*100, '기여도(%p)': contributions.loc[pick, key]*100})
    if cash_ratio is not None and cash_ratio.loc[pick] > 1e-12:
        crows.append({'전략': '미운용 현금', '비중': cash_ratio.loc[pick] * 100,
                      '그달 수익률': 0., '기여도(%p)': 0.})
    cdf = pd.DataFrame(crows).sort_values('기여도(%p)')
    cap = cdf['기여도(%p)'].abs().max() if not cdf.empty else 0.0
    st.dataframe(cdf.style.format({'비중': '{:.1f}%', '그달 수익률': '{:.2f}%',
                                   '기여도(%p)': '{:+.2f}'})
                 .map(lambda v: _shade_signed(v, cap), subset=['기여도(%p)']),
                 width="stretch", hide_index=True, key="comb_contrib")
    st.caption(f"**{pick} 통합 수익률 = {base['ret'].get(pick, np.nan)*100:.2f}%** "
               f"(기여도 합계). 개별 탭의 큰 숫자와 전체 영향의 차이를 확인하세요.")

    # ---- 상관관계 ----
    st.markdown("#### 6️⃣ 전략 간 상관관계 (네 전략 공통 실측월)")
    st.caption("낮을수록 분산 효과가 큽니다. 다만 폭락장에서는 상관이 함께 올라가므로, "
               "분산은 구덩이를 얕게 만들 뿐 피하게 해주지는 않습니다.")
    corr = R.dropna().loc[:, list(W)].rename(columns=nmap).corr()
    st.dataframe(corr.style.format('{:.2f}').map(_shade_corr),
                 width="stretch", key="comb_corr")
    render_return_attribution(attribution, '통합 포트 ETF', 'combined_attribution')


# ==========================================
# 탭 배치
# ==========================================
STRATEGY_TABS = [
    ('meritz', '🇺🇸', render_meritz),
    ('so', '🇺🇸', render_so),
    ('ko', '🇰🇷', render_ko),
    ('mamtax', '🇰🇷', render_mamtax),
    ('ssopen', '🇰🇷', render_ssopen),
    ('pen', '🇰🇷', render_pension),
]
visible_tabs = [(f"{flag} {STRATEGY_NAMES[key]}", render) for key, flag, render in STRATEGY_TABS
                if key not in HIDDEN_STRATEGIES]
visible_tabs.append(("📊 통합 포트", render_combined))
for tab, (_, render) in zip(st.tabs([label for label, _ in visible_tabs]), visible_tabs):
    with tab:
        render()
