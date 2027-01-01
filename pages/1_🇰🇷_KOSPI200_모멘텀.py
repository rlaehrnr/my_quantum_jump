import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import datetime
import os

st.set_page_config(page_title="KOSPI 200 모멘텀", layout="wide")

from utils.calculator import (
    KOREA_GOLD_DEFENSE_MA_MONTHS, KOSPI_USE_INVERSE, PRESIDENTIAL_DANGEROUS_MONTHS,
    get_cycle_year, get_gold_chart_link, get_gold_returns, get_idx_kr,
    get_korea_market_status, get_kosdaq_ma_all, get_kospi_benchmark_stats, get_kospi_inverse_returns,
    get_strategy_stocks_korea, run_backtest_k200,
)
from utils.ui_components import inject_custom_css, apply_korea_styling, style_kospi_ma, get_styled_stats, get_mdd_history, get_monthly_heatmap, ma_cfg, main_cfg, generate_excel_report_cached, render_vix_widget, style_ma_with_gold, ma_cfg_gold
from utils.ui_components import render_return_attribution
from utils.return_attribution import k200_attribution
from utils.data_loader import load_daily_data
from utils.kr_inverse import KOSPI_INVERSE_CODE, KOSPI_INVERSE_NAME

from utils.momentum_daily import kospi_holding_weights, render_holding_performance
from utils.three_strategy_live import (
    KOSPI_COST_PCT, KOSPI_CUT, KOSPI_ENSEMBLE_COLUMN, KOSPI_RANK_P, KOSPI_RANK_S,
    KOSPI_TIMING_MONTHS, kospi_records,
)
from utils.three_strategy_preferences import PAGE, STRATEGY_TAB_PARAM

inject_custom_css()

def _fmt_ma(v, is_gold=False):
    """MA·현재가 표시 문자열. 금(원/g)은 자연수, 지수(코스피/코스닥)는 소수 2자리.
    값이 없거나 0 이하(조회 실패)면 '-' — 0.00으로 보이지 않게 한다."""
    if v is None:
        return "-"
    try:
        num = float(v)
    except (TypeError, ValueError):
        return "-"
    if pd.isna(num) or num <= 0:
        return "-"
    return f"{num:,.0f}" if is_gold else f"{num:,.2f}"

def _idx_base_price(v):
    """MA 표 색상 비교용 현재가. 조회 실패(0 이하·NaN)면 NaN → 색칠 없음."""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return float("nan")
    return round(num, 2) if pd.notna(num) and num > 0 else float("nan")

def _fmt_ret(v):
    """KOSPI 1M/3M 표시. 조회 실패(0·NaN)는 '0.0%' 대신 '-'."""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return "-"
    return f"{v}%" if pd.notna(num) and num != 0 else "-"

# 💡 [중복 제거] get_kosdaq_ma_all, generate_excel_report_cached, render_vix_widget 모두 utils로 이동됨


st.markdown('''<style>
[data-testid="stPageLink-NavLink"] { padding:0 !important; margin:4px 0 20px 0 !important; }
[data-testid="stPageLink-NavLink"] p { font-size:2.2rem !important; font-weight:800 !important; line-height:1.2 !important; margin:0 !important; word-break:keep-all; }
[data-testid="stPageLink-NavLink"]:hover p { color:#93C5FD !important; }
</style>''', unsafe_allow_html=True)
st.page_link(PAGE, label="🎯 KOSPI 200 모멘텀 터미널", query_params={STRATEGY_TAB_PARAM: "kospi"})

df_master = kospi_records()

if df_master.empty:
    st.error("🚨 archive_kospi 폴더에 데이터가 없습니다!")
    st.stop()

years_list = sorted(df_master['투자연도'].unique().astype(int))
min_y, max_y = min(years_list), max(years_list)

@st.cache_data(show_spinner=False)
def cached_run_backtest_korea(df, start_year, end_year, ma_months, apply_timing, rank_p, rank_s, perf_pct,
                              spec_12m_pct, trading_cost_pct, use_gold, use_gold_ma, gold_ma_months,
                              gold_returns, use_inverse, inverse_returns):
    return run_backtest_k200(
        df, start_year, end_year, ma_months, apply_timing, rank_p, rank_s, perf_pct, spec_12m_pct,
        trading_cost_pct=trading_cost_pct, gold_returns=gold_returns, use_gold=use_gold,
        use_gold_ma=use_gold_ma, gold_ma_months=gold_ma_months, use_inverse=use_inverse,
        inverse_returns=inverse_returns,
    )


def _monthly_status(month):
    previous = str(pd.Period(month, freq="M") - 1)
    return get_korea_market_status(df_master[df_master['투자월'] == month],
                                   df_master[df_master['투자월'] == previous])

tab1, tab2, tab3 = st.tabs(["📅 월별 상세 분석", "🕒 실시간 데일리 순위", "📈 전략 조합 백테스트"])

with tab1:
    holding_performance = st.container()
    holding_heading = holding_performance.empty()
    avail_years = sorted(df_master['투자연도'].unique().astype(str), reverse=True)
    c_y, c_m = holding_performance.columns([1.2, 8.8])
    with c_y: 
        st.markdown("<div style='margin-bottom: 5px; font-size:0.95rem; font-weight:600;'><b>📅 투자 연도</b></div>", unsafe_allow_html=True)
        selected_year = st.selectbox("투자 연도", avail_years, format_func=lambda x: f"{x}년", key="t1_y", label_visibility="collapsed")
    m_list = sorted(df_master[df_master['투자연도'] == int(selected_year)]['투자월'].apply(lambda x: x.split('-')[1]).unique())
    default_m_index = len(m_list) - 1 
    with c_m:
        month_label = st.empty()
        selected_month = st.radio("투자 월", m_list, horizontal=True, format_func=lambda x: f"{x}월", key="t1_m", label_visibility="collapsed", index=default_m_index)

    target_month_str = f"{selected_year}-{selected_month}"
    df_monthly = df_master[df_master['투자월'] == target_month_str].copy()
    
    if not df_monthly.empty:
        base_date = df_monthly['종목선정일'].iloc[0]
        month_label.markdown(f"<div style='margin-bottom: 5px; font-size:0.95rem; font-weight:600;'><b>🌙 투자 월</b> <span style='font-size: 0.85rem; color: #9ca3af; font-weight:normal;'>&nbsp;&nbsp;💡 선정일: {base_date}</span></div>", unsafe_allow_html=True)

        mkt = _monthly_status(target_month_str)
        kospi_curr, kospi_mas = mkt['kospi_curr'], mkt['kospi_mas']
        kosdaq_curr, kosdaq_mas = get_kosdaq_ma_all(base_date)
        gold_curr, gold_mas = mkt['gold_curr'], mkt['gold_mas']
        ma_df = pd.DataFrame([
            {'지수_L': "https://m.stock.naver.com/domestic/index/KOSPI/total#KOSPI", '현재가_L': f"https://m.stock.naver.com/fchart/domestic/index/KOSPI#{_fmt_ma(kospi_curr)}", 'base_price': _idx_base_price(kospi_curr), '4개월선': _fmt_ma(kospi_mas.get(4)), '5개월선': _fmt_ma(kospi_mas.get(5)), '6개월선': _fmt_ma(kospi_mas.get(6)), '10개월선': _fmt_ma(kospi_mas.get(10)), '12개월선': _fmt_ma(kospi_mas.get(12))},
            {'지수_L': "https://m.stock.naver.com/domestic/index/KOSDAQ/total#KOSDAQ", '현재가_L': f"https://m.stock.naver.com/fchart/domestic/index/KOSDAQ#{_fmt_ma(kosdaq_curr)}", 'base_price': _idx_base_price(kosdaq_curr), '4개월선': _fmt_ma(kosdaq_mas.get(4)), '5개월선': _fmt_ma(kosdaq_mas.get(5)), '6개월선': _fmt_ma(kosdaq_mas.get(6)), '10개월선': _fmt_ma(kosdaq_mas.get(10)), '12개월선': _fmt_ma(kosdaq_mas.get(12))},
            {'지수_L': "https://m.stock.naver.com/marketindex/metals/M04020000#국내 금(KRX)", '현재가_L': get_gold_chart_link(f"{gold_curr:,.0f}"), 'base_price': round(gold_curr, 0), '4개월선': _fmt_ma(gold_mas.get(4, 0), True), '5개월선': _fmt_ma(gold_mas.get(5, 0), True), '6개월선': _fmt_ma(gold_mas.get(6, 0), True), '10개월선': _fmt_ma(gold_mas.get(10, 0), True), '12개월선': _fmt_ma(gold_mas.get(12, 0), True)}
        ])
        st.dataframe(style_ma_with_gold(ma_df), use_container_width=True, hide_index=True, column_config=ma_cfg_gold)
        st.caption("금 이동평균은 월말 종가 기준입니다.")
        if kospi_curr <= 0 or kosdaq_curr <= 0:
            st.warning("⚠️ KOSPI/KOSDAQ 지수를 불러오지 못해 '-'로 표시했습니다. 새로고침하면 다시 조회합니다.")
        
        df_korea_t1, df_perf_t1, df_spec_t1 = get_strategy_stocks_korea(df_monthly)
        kospi_1m, kospi_3m = get_idx_kr(base_date)
        neg_1m_cnt, neg_3m_cnt = mkt['neg_1m'], mkt['neg_3m']
        
        df_perf_t1['순위'] = range(1, len(df_perf_t1) + 1)
        df_spec_t1['순위'] = range(1, len(df_spec_t1) + 1)
        if '시가총액' in df_korea_t1.columns:
            df_korea_t1 = df_korea_t1.sort_values('시가총액', ascending=False)
        df_korea_t1['순위'] = range(1, len(df_korea_t1) + 1)

        cycle_year_t1 = get_cycle_year(int(selected_year))
        bad_m_str_t1 = ", ".join(f"{m}월" for m in PRESIDENTIAL_DANGEROUS_MONTHS.get(cycle_year_t1, [])) or "없음"
        
        # 투자/중지 판정은 공통 함수 하나로 계산한다 (홈 대시보드와 동일 결과 보장).
        status, reason_desc = mkt['status'], mkt['reason']
        box_c, text_c = ("#FFEBEE", "#C62828") if mkt['stop'] else ("#E8F5E9", "#2E7D32")

        col1, col2, col3, col4, col5, col6 = st.columns([0.9, 0.9, 1.0, 1.0, 1.4, 1.6])
        with col1: st.metric("📈 KOSPI 1M", _fmt_ret(kospi_1m))
        with col2: st.metric("📈 KOSPI 3M", _fmt_ret(kospi_3m))
        with col3: st.metric("📉 1개월 하락", f"{neg_1m_cnt}개")
        with col4: st.metric("📉 3개월 하락", f"{neg_3m_cnt}개")
        with col5: st.markdown(f'<div style="background-color: #f0f2f6; padding: 10px; border-radius: 10px; text-align: center; border: 1px solid #d1d5db; height: 95px; display: flex; flex-direction: column; justify-content: center;"><div style="font-size: 12px; font-weight: bold; color: #64748b; margin-bottom: 2px;">🇺🇸대통령 <span style="color:#0047AB;">{cycle_year_t1}년차</span> ({selected_year}년)</div><div style="font-size: 16px; color: #D84315; font-weight:900;">🚨 위험달: {bad_m_str_t1}</div></div>', unsafe_allow_html=True)
        with col6: st.markdown(f'<div style="background-color: {box_c}; padding: 10px; border-radius: 10px; text-align: center; border: 1px solid {text_c}; height: 95px; display: flex; flex-direction: column; justify-content: center;"><p style="margin: 0; font-size: 12px; color: {text_c}; font-weight: bold;">최종 판단 ({reason_desc})</p><div style="margin: 4px 0 0 0; font-size: 1.5rem; font-weight: 900; color: {text_c};">{status}</div></div>', unsafe_allow_html=True)
        st.markdown("<hr style='margin: 1rem 0;'>", unsafe_allow_html=True)

        for df in [df_perf_t1, df_spec_t1, df_korea_t1]:
            df['통합티커_L'] = df.apply(lambda r: f"https://finance.naver.com/item/main.naver?code={r['종목코드']}#KOSPI:{r['종목코드']}", axis=1)
            df['종목명_L'] = df.apply(lambda r: f"https://m.stock.naver.com/fchart/domestic/stock/{r['종목코드']}#{r['종목명']}", axis=1)

        c_l, c_r = st.columns(2)
        count_p, count_s = len(df_perf_t1), len(df_spec_t1)
        with c_l:
            col_t1, col_i1, col_r1 = st.columns([4, 2, 4])
            with col_t1: st.markdown(f"<h4 style='margin:0;'>🔥 퍼펙트 상승 <span style='font-size:13px; color:gray;'>({count_p}개)</span></h4>", unsafe_allow_html=True)
            with col_i1: top_n_p = st.number_input("p_n", 1, max(1, count_p), min(6, count_p) if count_p > 0 else 1, key="calc_p", label_visibility="collapsed")
            with col_r1:
                avg_ret_p = df_perf_t1.head(top_n_p)['이번달수익률'].mean() if count_p > 0 else 0
                st.markdown(f"<div style='margin-top:8px; font-size:0.85rem; font-weight:bold;'>상위 {top_n_p}개 평균: <span style='color:{'#D32F2F' if avg_ret_p>0 else '#1976D2'};'>{avg_ret_p:+.2f}%</span></div>", unsafe_allow_html=True)
            st.markdown('<p class="strategy-desc">1,3,6,12M 수익률 모두 상위 30% 이내 & 0보다 큰 종목 (3M 순)</p>', unsafe_allow_html=True)
            
        with c_r:
            col_t2, col_i2, col_r2 = st.columns([4, 2, 4])
            with col_t2: st.markdown(f"<h4 style='margin:0;'>🐎 달리는 말 <span style='font-size:13px; color:gray;'>({count_s}개)</span></h4>", unsafe_allow_html=True)
            with col_i2: top_n_s = st.number_input("s_n", 1, max(1, count_s), min(2, count_s) if count_s > 0 else 1, key="calc_s", label_visibility="collapsed")
            with col_r2:
                avg_ret_s = df_spec_t1.head(top_n_s)['이번달수익률'].mean() if count_s > 0 else 0
                st.markdown(f"<div style='margin-top:8px; font-size:0.85rem; font-weight:bold;'>상위 {top_n_s}개 평균: <span style='color:{'#D32F2F' if avg_ret_s>0 else '#1976D2'};'>{avg_ret_s:+.2f}%</span></div>", unsafe_allow_html=True)
            st.markdown('<p class="strategy-desc">12M 수익률 상위 30% 이내 & 1M 수익률 상위 10% 이내 (1M 순)</p>', unsafe_allow_html=True)

        overlap_codes = set(df_perf_t1.head(top_n_p)['종목코드']).intersection(set(df_spec_t1.head(top_n_s)['종목코드']))
        
        with c_l:
            st.dataframe(df_perf_t1.style.apply(apply_korea_styling, highlight_codes=df_perf_t1.head(top_n_p)['종목코드'].tolist(), overlap_codes=overlap_codes, axis=1), use_container_width=True, hide_index=True, column_order=['순위', '통합티커_L', '종목명_L', '1개월(%)', '3개월(%)', '6개월(%)', '12개월(%)', '이번달수익률'], column_config=main_cfg)
        with c_r:
            st.dataframe(df_spec_t1.style.apply(apply_korea_styling, highlight_codes=df_spec_t1.head(top_n_s)['종목코드'].tolist(), overlap_codes=overlap_codes, axis=1), use_container_width=True, hide_index=True, column_order=['순위', '통합티커_L', '종목명_L', '1개월(%)', '12개월(%)', '이번달수익률'], column_config=main_cfg)

        holding_month = pd.Period(target_month_str, freq="M")
        holding_heading.subheader(f"📈 {holding_month.month}월 일별 보유 성과")
        holding_performance.caption("전월 마지막 거래일 종가 대비 · 원화 기준 · 거래비용 미포함")
        perfect_picks = df_perf_t1.head(top_n_p)
        running_picks = df_spec_t1.head(top_n_s)
        perfect = dict(zip(perfect_picks["종목코드"], perfect_picks["종목명"]))
        running = dict(zip(running_picks["종목코드"], running_picks["종목명"]))
        ensemble, integrated = kospi_holding_weights(perfect, running)
        names = perfect | running | {"CASH": "현금"}
        strategies = [
            ("🔥 퍼펙트 상승", "kospi_perfect", perfect, None),
            ("🐎 달리는 말", "kospi_running", running, None),
            ("앙상블 50:50", "kospi_ensemble", ensemble, "두 전략에 50%씩 배분 · 중복 종목 비중 합산"),
            ("통합 전략 (중복 제외 1/N)", "kospi_integrated", integrated, "고유 종목 전체에 월초 동일 비중 배분"),
        ]
        strategy_labels = [label for label, *_ in strategies]
        if mkt["stop"]:
            defense = {
                "금": {"GOLD_KRW": "국내 금"},
                "현금": {"CASH": "현금"},
                "인버스": {KOSPI_INVERSE_CODE: KOSPI_INVERSE_NAME},
            }[mkt["defense_asset"]]
            holding_performance.caption("방어월의 주식 전략 탭은 매수를 가정한 성과입니다.")
            defense_tab, *strategy_tabs = holding_performance.tabs(["🛡️ 방어 보유", *strategy_labels])
            with defense_tab:
                render_holding_performance("KR", defense, holding_month, "kospi_defense")
        else:
            strategy_tabs = holding_performance.tabs(strategy_labels)
        for tab, (_, key, holdings, allocation) in zip(strategy_tabs, strategies):
            with tab:
                if allocation:
                    st.caption(allocation)
                    labels = {ticker: f"{names[ticker]} {weight:.2%}" for ticker, weight in holdings.items()}
                    render_holding_performance("KR", labels, holding_month, key, weights=holdings)
                else:
                    render_holding_performance("KR", holdings, holding_month, key)

        holding_performance.markdown("---")

        st.markdown("---")
        st.markdown(f"### 🏆 전체 시가총액 순위 <span style='font-size: 0.85rem; color: #9ca3af; font-weight:normal;'>&nbsp;&nbsp;💡 선정일: {base_date}</span>", unsafe_allow_html=True)
        cols_m = ['순위'] + [c for c in ['통합티커_L', '종목명_L', '시가총액', '종가', '1개월(%)', '3개월(%)', '6개월(%)', '12개월(%)', '이번달수익률'] if c in df_korea_t1.columns]
        st.dataframe(df_korea_t1.style.apply(apply_korea_styling, axis=1), use_container_width=True, height=600, hide_index=True, column_order=cols_m, column_config=main_cfg)

with tab2:
    latest_month = df_master['투자월'].max()
    live_monthly = _monthly_status(latest_month)
    st.caption(f"{latest_month} 월간 운용 · {live_monthly['status']} · {live_monthly['reason']}")
    df_daily = load_daily_data("momentum_data_daily.csv")
    if not df_daily.empty:
        df_daily['종목코드'] = df_daily['종목코드'].astype(str).str.zfill(6)
        b_date_d = df_daily['기준일'].iloc[0] if '기준일' in df_daily.columns else "오늘"
        safe_date = b_date_d if b_date_d != "오늘" else datetime.today().strftime('%Y-%m-%d')
        
        for col in ['시가총액', '종가', '거래량']:
            if col in df_daily.columns:
                df_daily[col] = pd.to_numeric(df_daily[col], errors='coerce').fillna(0)
                
        if '시가총액' in df_daily.columns and df_daily['시가총액'].max() > 10000000:
            df_daily['시가총액'] = df_daily['시가총액'] / 100000000
        
        col_hd, col_rf = st.columns([8, 1.2], vertical_alignment="center")
        with col_hd:
            st.markdown(f"<div style='font-size:0.95rem; font-weight:600;'><b>🕒 실시간 데일리 순위</b> <span style='font-size: 0.85rem; color: #9ca3af; font-weight:normal;'>&nbsp;&nbsp;💡 기준일: {b_date_d}</span></div>", unsafe_allow_html=True)
        with col_rf:
            if st.button("🔄 새로고침", key="daily_refresh_k200", use_container_width=True):
                st.cache_data.clear()
                st.rerun()
        
        selection_month_d = pd.Period(safe_date, freq="M")
        preview_month_d = selection_month_d + 1
        previous_d = df_master[df_master['투자월'] == str(selection_month_d)]
        mkt_d = get_korea_market_status(df_daily, previous_d, preview_date=safe_date)
        kospi_curr_d, kospi_mas_d = mkt_d['kospi_curr'], mkt_d['kospi_mas']
        kosdaq_curr_d, kosdaq_mas_d = get_kosdaq_ma_all(safe_date)
        gold_curr_d, gold_mas_d = mkt_d['gold_curr'], mkt_d['gold_mas']
        ma_df_d = pd.DataFrame([
            {'지수_L': "https://m.stock.naver.com/domestic/index/KOSPI/total#KOSPI", '현재가_L': f"https://m.stock.naver.com/fchart/domestic/index/KOSPI#{_fmt_ma(kospi_curr_d)}", 'base_price': _idx_base_price(kospi_curr_d), '4개월선': _fmt_ma(kospi_mas_d.get(4)), '5개월선': _fmt_ma(kospi_mas_d.get(5)), '6개월선': _fmt_ma(kospi_mas_d.get(6)), '10개월선': _fmt_ma(kospi_mas_d.get(10)), '12개월선': _fmt_ma(kospi_mas_d.get(12))},
            {'지수_L': "https://m.stock.naver.com/domestic/index/KOSDAQ/total#KOSDAQ", '현재가_L': f"https://m.stock.naver.com/fchart/domestic/index/KOSDAQ#{_fmt_ma(kosdaq_curr_d)}", 'base_price': _idx_base_price(kosdaq_curr_d), '4개월선': _fmt_ma(kosdaq_mas_d.get(4)), '5개월선': _fmt_ma(kosdaq_mas_d.get(5)), '6개월선': _fmt_ma(kosdaq_mas_d.get(6)), '10개월선': _fmt_ma(kosdaq_mas_d.get(10)), '12개월선': _fmt_ma(kosdaq_mas_d.get(12))},
            {'지수_L': "https://m.stock.naver.com/marketindex/metals/M04020000#국내 금(KRX)", '현재가_L': get_gold_chart_link(f"{gold_curr_d:,.0f}"), 'base_price': round(gold_curr_d, 0), '4개월선': _fmt_ma(gold_mas_d.get(4, 0), True), '5개월선': _fmt_ma(gold_mas_d.get(5, 0), True), '6개월선': _fmt_ma(gold_mas_d.get(6, 0), True), '10개월선': _fmt_ma(gold_mas_d.get(10, 0), True), '12개월선': _fmt_ma(gold_mas_d.get(12, 0), True)}
        ])
        st.dataframe(style_ma_with_gold(ma_df_d), use_container_width=True, hide_index=True, column_config=ma_cfg_gold)
        st.caption("금 이동평균은 데일리 기준일의 종가를 이번 달 월말 종가로 가정해 계산합니다.")
        if kospi_curr_d <= 0 or kosdaq_curr_d <= 0:
            st.warning("⚠️ KOSPI/KOSDAQ 지수를 불러오지 못해 '-'로 표시했습니다. 새로고침하면 다시 조회합니다.")
        
        df_korea_d, df_perf_d, df_spec_d = get_strategy_stocks_korea(df_daily)
        kospi_1m_d, kospi_3m_d = get_idx_kr(safe_date)
        neg_1m_d, neg_3m_d = mkt_d['neg_1m'], mkt_d['neg_3m']
        
        df_perf_d['순위'] = range(1, len(df_perf_d) + 1)
        df_spec_d['순위'] = range(1, len(df_spec_d) + 1)
        cap_col_d = '시가총액(억)' if '시가총액(억)' in df_korea_d.columns else '시가총액'
        if cap_col_d in df_korea_d.columns:
            df_korea_d = df_korea_d.sort_values(cap_col_d, ascending=False)
        df_korea_d['순위'] = range(1, len(df_korea_d) + 1)

        status_d, reason_desc_d = mkt_d['status'], mkt_d['reason']
        box_d, text_d = ("#FFEBEE", "#C62828") if mkt_d['stop'] else ("#E8F5E9", "#2E7D32")

        col1d, col2d, col3d, col4d, col5d, col6d = st.columns([0.9, 0.9, 1.0, 1.0, 1.4, 1.6])
        with col1d: st.metric("📈 KOSPI 1M", _fmt_ret(kospi_1m_d))
        with col2d: st.metric("📈 KOSPI 3M", _fmt_ret(kospi_3m_d))
        with col3d: st.metric("📉 1개월 하락", f"{neg_1m_d}개")
        with col4d: st.metric("📉 3개월 하락", f"{neg_3m_d}개")
        with col5d: st.markdown(render_vix_widget(safe_date), unsafe_allow_html=True)
        with col6d: st.markdown(f'<div style="background-color: {box_d}; padding: 10px; border-radius: 10px; text-align: center; border: 1px solid {text_d}; height: 95px; display: flex; flex-direction: column; justify-content: center;"><p style="margin: 0; font-size: 12px; color: {text_d}; font-weight: bold;">{preview_month_d.month}월 잠정 판단 ({reason_desc_d})</p><div style="margin: 4px 0 0 0; font-size: 1.2rem; font-weight: 900; color: {text_d};">{status_d}</div></div>', unsafe_allow_html=True)
        st.markdown("<hr style='margin: 1rem 0;'>", unsafe_allow_html=True)

        for df in [df_perf_d, df_spec_d, df_korea_d]:
            df['통합티커_L'] = df.apply(lambda r: f"https://finance.naver.com/item/main.naver?code={r['종목코드']}#KOSPI:{r['종목코드']}", axis=1)
            df['종목명_L'] = df.apply(lambda r: f"https://m.stock.naver.com/fchart/domestic/stock/{r['종목코드']}#{r['종목명']}", axis=1)

        c_d1, c_d2 = st.columns(2)
        overlap_d = set(df_perf_d.head(top_n_p)['종목코드']).intersection(set(df_spec_d.head(top_n_s)['종목코드']))
        
        with c_d1:
            st.markdown(f"<h4 style='margin:0;'>🔥 퍼펙트 상승 <span style='font-size:13px; color:gray;'>({len(df_perf_d)}개)</span></h4>", unsafe_allow_html=True)
            st.markdown('<p class="strategy-desc">1,3,6,12M 수익률 모두 상위 30% 이내 & 0보다 큰 종목 (3M 순)</p>', unsafe_allow_html=True)
            st.dataframe(df_perf_d.style.apply(apply_korea_styling, highlight_codes=df_perf_d.head(top_n_p)['종목코드'].tolist(), overlap_codes=overlap_d, axis=1), use_container_width=True, hide_index=True, column_order=['순위', '통합티커_L', '종목명_L', '1개월(%)', '3개월(%)', '6개월(%)', '12개월(%)'], column_config=main_cfg)
        with c_d2:
            st.markdown(f"<h4 style='margin:0;'>🐎 달리는 말 <span style='font-size:13px; color:gray;'>({len(df_spec_d)}개)</span></h4>", unsafe_allow_html=True)
            st.markdown('<p class="strategy-desc">12M 수익률 상위 30% 이내 & 1M 수익률 상위 10% 이내 (1M 순)</p>', unsafe_allow_html=True)
            st.dataframe(df_spec_d.style.apply(apply_korea_styling, highlight_codes=df_spec_d.head(top_n_s)['종목코드'].tolist(), overlap_codes=overlap_d, axis=1), use_container_width=True, hide_index=True, column_order=['순위', '통합티커_L', '종목명_L', '1개월(%)', '12개월(%)'], column_config=main_cfg)
            
        st.markdown("---")
        st.markdown(f"### 🏆 전체 시가총액 순위 <span style='font-size: 0.85rem; color: #9ca3af; font-weight:normal;'>&nbsp;&nbsp;💡 기준일: {b_date_d}</span>", unsafe_allow_html=True)
        cols_d = ['순위'] + [c for c in ['통합티커_L', '종목명_L', '시가총액', '종가', '거래량', '1개월(%)', '3개월(%)', '6개월(%)', '12개월(%)'] if c in df_korea_d.columns]
        st.dataframe(df_korea_d.style.apply(apply_korea_styling, axis=1), use_container_width=True, height=600, hide_index=True, column_order=cols_d, column_config=main_cfg)
    else:
        st.info("데일리 데이터 파일이 아직 생성되지 않았습니다.")

# ==========================================
# 탭 3. 전략 조합 백테스트
# ==========================================
with tab3:
    head_c, chk_c = st.columns([1.3, 3.0])
    with head_c:
        st.markdown("<h4 style='margin:0; padding-top:6px;'>⚙️ 시뮬레이션 설정</h4>", unsafe_allow_html=True)
    with chk_c:
        cca, ccb, ccc, ccd = st.columns(4)
        with cca: apply_timing = st.checkbox("🛑 마켓타이밍 적용", value=True, key='t3_chk')
        with ccb: use_gold_t3 = st.checkbox("🥇 방어 시 금 투자 (하락장 1개월 연장)", value=True, key='t3_gold')
        with ccc: use_gold_ma_t3 = st.checkbox("📉 방어 시 금 이동평균 적용", value=True, key='t3_gold_ma')
        inverse_enabled = apply_timing and use_gold_t3 and use_gold_ma_t3
        with ccd:
            inverse_checked = st.checkbox(
                "인버스 추가 (114800)", value=KOSPI_USE_INVERSE, key='t3_inverse',
                disabled=not inverse_enabled,
                help="직접 방어 중 금 이동평균선 아래면 1배 인버스에 투자합니다. 하락장 뒤 연장월은 금선 아래면 현금, 금선 이상이면 금을 보유합니다.",
            )
        use_inverse_t3 = inverse_enabled and inverse_checked

    c1, c_ma, c_gma, c_cost = st.columns([1, 1, 1, 1])
    with c1: start_year, end_year = st.slider("📅 테스트 기간", min_y, max_y, (min_y, max_y), key='t3_yr')
    with c_ma: ma_months_t3 = st.slider("📉 마켓타이밍 (개월선)", 1, 12, KOSPI_TIMING_MONTHS, key='t3_ma')
    with c_gma: gold_ma_months_t3 = st.slider("🥇 금 이동평균 (개월선)", 1, 12, KOREA_GOLD_DEFENSE_MA_MONTHS, key='t3_gold_ma_n', disabled=not (use_gold_t3 and use_gold_ma_t3))
    with c_cost: trading_cost_pct_t3 = st.slider("💰 거래비용(편도%)", 0.0, 0.5, KOSPI_COST_PCT, 0.05, key='t3_cost')

    st.markdown("<hr style='margin: 10px 0px;'>", unsafe_allow_html=True)
    c2, c3, c4, c5 = st.columns([1, 1, 1, 1])
    with c2: perf_pct_t3 = st.slider("🔥 퍼펙트 상위 %", 5, 50, KOSPI_CUT, step=5)
    with c3: rank_p_s, rank_p_e = st.slider("🔥 퍼펙트 매수 순위", 1, 30, KOSPI_RANK_P)
    with c4: spec_12m_pct_t3 = st.slider("🐎 달리는말 상위 %", 5, 50, KOSPI_CUT, step=5)
    with c5: rank_s_s, rank_s_e = st.slider("🐎 달리는말 매수 순위", 1, 30, KOSPI_RANK_S)

    # 🥇 금(KRX 환노출) 월별 수익률 로드 — 방어 구간(무조건 금 보유)용
    gold_returns_t3 = get_gold_returns() if use_gold_t3 else {}
    inverse_returns_t3 = get_kospi_inverse_returns() if use_inverse_t3 else {}
    if use_inverse_t3 and not inverse_returns_t3:
        st.warning("KODEX 인버스 종가를 불러오지 못해 해당 월은 현금으로 계산합니다.")
    if use_gold_t3 and not gold_returns_t3:
        st.warning("⚠️ 금 데이터를 불러오지 못해 방어 구간이 현금(0%)으로 처리됩니다. `data/krx_gold_price.csv`(KRX 일별) 또는 FDR(GC=F·USD/KRW)를 확인하세요.")

    with st.spinner("엔진 구동 중..."):
        df_res, df_trades, df_cf_t3 = cached_run_backtest_korea(
            df_master, start_year, end_year, ma_months_t3, apply_timing, (rank_p_s, rank_p_e),
            (rank_s_s, rank_s_e), perf_pct_t3, spec_12m_pct_t3, trading_cost_pct_t3,
            use_gold_t3, use_gold_t3 and use_gold_ma_t3, gold_ma_months_t3, gold_returns_t3,
            use_inverse_t3, inverse_returns_t3,
        )
        if not df_res.empty:
            s_cols = [c for c in df_res.columns if c not in ['투자월', 'invested', '중지 사유']]
            df_cum = (1 + df_res.set_index('투자월')[s_cols] / 100).cumprod() * 100
            df_cum.loc[(pd.to_datetime(df_res['투자월'].iloc[0]) - pd.DateOffset(months=1)).strftime('%Y-%m')] = 100
            df_cum = df_cum.sort_index()

            stats = []
            for col in s_cols:
                final_val = df_cum[col].iloc[-1]
                years = len(df_res)/12
                cagr = ((final_val/100)**(1/years)-1)*100 if final_val > 0 else -100
                mdd = ((df_cum[col]/df_cum[col].cummax())-1).min()*100
                
                # 💡 투자월 / 총개월 / 승월 카운트
                total_months = len(df_res)
                invested_months = int(df_res['invested'].sum())
                if invested_months > 0:
                    win_months = int((df_res.loc[df_res['invested'], col] > 0).sum())
                    win_rate = win_months / invested_months * 100
                    avg_ret_str = f"{df_res.loc[df_res['invested'], col].mean():.2f}%"
                else:
                    win_months, win_rate, avg_ret_str = 0, 0.0, "0.00%"
                inv_ratio = invested_months / total_months * 100 if total_months > 0 else 0
                # 💡 전체월 승률: 방어(금/현금) 달 포함, 모든 달 중 +수익 비율
                total_win_months = int((df_res[col] > 0).sum())
                total_win_rate = total_win_months / total_months * 100 if total_months > 0 else 0.0
                
                stats.append({
                    "전략명": col, 
                    "CAGR (연평균)": f"{cagr:.1f}%", 
                    "총 누적수익률": f"{final_val-100:,.1f}%", 
                    "MDD (최대낙폭)": f"{mdd:.1f}%", 
                    "투자월 비율": f"{inv_ratio:.1f}% ({invested_months}/{total_months})", 
                    "투자월 승률": f"{win_rate:.1f}% ({win_months}/{invested_months})", 
                    "전체월 승률": f"{total_win_rate:.1f}% ({total_win_months}/{total_months})", 
                    "평균 수익률": avg_ret_str
                })
            
            # 💡 [업그레이드] KOSPI 지수 자체의 Buy&Hold 성과를 비교 기준으로 추가.
            # 이 벤치마크는 '투자월' 범위(start_year~end_year)만으로 계산되며,
            # 마켓타이밍/금투자 체크박스 상태와 무관하게 항상 동일한 기간·값으로 표시됨.
            months_sorted_t3 = sorted(df_res['투자월'].unique())
            kospi_bench_t3 = get_kospi_benchmark_stats(months_sorted_t3[0], months_sorted_t3[-1]) if months_sorted_t3 else None
            if kospi_bench_t3:
                stats.append({
                    "전략명": "📊 KOSPI 지수 (Buy&Hold, 비교기준)",
                    "CAGR (연평균)": f"{kospi_bench_t3['cagr']:.1f}%" if kospi_bench_t3['cagr'] is not None else "-",
                    "총 누적수익률": f"{kospi_bench_t3['total_ret']:,.1f}%",
                    "MDD (최대낙폭)": f"{kospi_bench_t3['mdd']:.1f}%",
                    "투자월 비율": "100.0%",
                    "투자월 승률": "-",
                    "전체월 승률": "-",
                    "평균 수익률": "-"
                })

            stats_df_t3 = pd.DataFrame(stats)
            
            # 💡 [업그레이드] 전략 조합 백테스트 종합 엑셀 리포트 데이터 생성
            settings_dict_t3 = {
                '테스트 시작 연도': f"{start_year}년",
                '테스트 종료 연도': f"{end_year}년",
                '마켓타이밍 (개월선)': f"{ma_months_t3}개월선",
                '마켓타이밍 적용': "적용" if apply_timing else "미적용",
                '방어 자산': ("금(KRX 환노출, 하락장 1개월 연장)" if use_gold_t3 else "현금"),
                '금 이동평균': f"{gold_ma_months_t3}개월선 적용" if use_gold_t3 and use_gold_ma_t3 else "미적용",
                '인버스 추가': KOSPI_INVERSE_NAME + " · 직접 방어에서 금선 이탈 시" if use_inverse_t3 else "미적용",
                '퍼펙트 상위 %': f"상위 {perf_pct_t3}% 이내",
                '퍼펙트 매수 순위': f"{rank_p_s}위 ~ {rank_p_e}위",
                '달리는말 상위 %': f"상위 {spec_12m_pct_t3}% 이내",
                '달리는말 매수 순위': f"{rank_s_s}위 ~ {rank_s_e}위"
            }
            
            attribution = k200_attribution(df_cf_t3, df_trades, trading_cost_pct_t3)
            excel_data_t3 = generate_excel_report_cached(
                tuple(settings_dict_t3.items()), stats_df_t3, df_res, df_cum, df_trades,
                df_counterfactual=df_cf_t3, attribution=attribution,
            )

            col_t, col_b = st.columns([7.5, 2.5])
            with col_t: st.markdown("#### 📊 전략 핵심 통계 (초기 자본 100 기준)")
            with col_b: 
                st.download_button("📥 종합 엑셀 리포트 다운로드", data=excel_data_t3, file_name="KOSPI_조합_백테스트.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)

            st.dataframe(get_styled_stats(stats_df_t3), use_container_width=True, hide_index=True)
            
            st.markdown("#### 🗓️ 상세 분석 (월별 수익률 히트맵 & MDD)")
            analysis_strat_t3 = st.radio(
                "분석할 전략을 선택하세요", s_cols, horizontal=True,
                index=s_cols.index(KOSPI_ENSEMBLE_COLUMN), key="analysis_radio_t3",
            )
            col_hm, col_mdd = st.columns([7.5, 2.5])
            with col_hm: st.dataframe(get_monthly_heatmap(df_res, analysis_strat_t3), use_container_width=True)
            with col_mdd: st.dataframe(get_mdd_history(df_cum[analysis_strat_t3]), use_container_width=True, hide_index=True)
            st.plotly_chart(px.line(df_cum.reset_index().melt(id_vars='투자월'), x='투자월', y='value', color='variable', log_y=True, title="누적 자산 성장 곡선 (Log Scale)"), use_container_width=True)
            with st.expander("📝 월별 전체 상세 기록 보기"): 
                df_show = df_res.drop(columns=['invested']).set_index('투자월')
                # 수익률 컬럼만 % 포맷 (중지 사유는 문자열이라 제외)
                fmt_cols = {c: "{:.2f}%" for c in df_show.columns if c != '중지 사유'}
                st.dataframe(df_show.style.format(fmt_cols), use_container_width=True)
            render_return_attribution(attribution, '코스피200 50:50 앙상블', 'kospi_attribution')
