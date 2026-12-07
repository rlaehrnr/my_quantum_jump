"""3전략 조합 홈의 배분, 월중 보유 성과와 확정월 백테스트."""
import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils import three_strategy_live as live
from utils.snowball_allocation import portfolio_stats
from utils.three_strategy import (
    Allocation, DEFAULT_ALLOCATION, LEG_LABELS, LEGS, SNOW, VERIFIED_HISTORY_END,
    backtest_window, combine, current_month,
)
from utils.three_strategy_preferences import (
    HOME_ICON, HOME_TITLE, STRATEGY_PAGES, STRATEGY_TAB_PARAM, current_allocation, save_preferences, share_url,
)
from utils.three_strategy_report import build_report
from utils.three_strategy_store import load_history
from utils.ui_components import (
    format_trading_date, get_mdd_history, get_monthly_heatmap, inject_custom_css, render_daily_performance,
)


OUTER_LABELS = ("코스피200", "스노우볼", "소형주 퀀트")
INNER_LABELS = tuple(LEG_LABELS[key] for key in SNOW)
PCT = st.column_config.NumberColumn(format="percent")


def _allocation_form(allocation):
    with st.container(border=True):
        st.subheader("현재 투자비율")
        total = sum(allocation.outer)
        for column, label, part in zip(st.columns(3), OUTER_LABELS, allocation.outer):
            column.metric(label, f"{part / total:.1%}")
        with st.form(f"three_ratio_form_{allocation.encode()}", border=False):
            st.markdown("**3전략 비율**")
            outer = tuple(column.number_input(label, min_value=0.0, value=float(part), step=1.0)
                          for column, label, part in zip(st.columns(3), OUTER_LABELS, allocation.outer))
            st.markdown("**스노우볼 내부 비율**")
            inner = tuple(column.number_input(label, min_value=0.0, value=float(part), step=1.0)
                          for column, label, part in zip(st.columns(4), INNER_LABELS, allocation.inner))
            with st.container(horizontal=True):
                submitted = st.form_submit_button("비율 저장", type="primary")
                restored = st.form_submit_button("기본값 복원")
        if submitted or restored:
            try:
                edited = DEFAULT_ALLOCATION if restored else Allocation(outer, inner)
            except ValueError as exc:
                st.error(str(exc))
            else:
                save_preferences(edited)
                st.rerun()
        url = share_url(allocation)
        if url:
            st.markdown(f"[현재 비율 공유 링크]({url})")


def _read_current(key, month, allocation, *, cash_if_empty=False):
    try:
        if key == "snowball":
            curves, holdings = live.snowball_current(month)
            performance = live.combine_daily(curves, dict(zip(SNOW, allocation.inner)))
            return live.CurrentHoldings(holdings, performance)
        if key == "kospi":
            return live.kospi_current(month)
        return live.smallcap_current(month, cash_if_empty=cash_if_empty)
    except Exception:
        return live.CurrentHoldings(pd.DataFrame(), pd.DataFrame(), "보유 자료를 불러오지 못했습니다.")


def _daily_panel(performance, key, labels, note, *, common_dates=False):
    if performance.empty:
        st.info(note)
        return
    st.metric("이번 달 누적", f"{performance['포트 누적'].iloc[-1]:+.2%}")
    first_row = " · 첫 행은 전월 말 대비" if common_dates else ""
    st.caption(f"{format_trading_date(performance.index[-1])} 종가까지{first_row}")
    if common_dates:
        labels = labels | {"포트 일간": "직전 공통일 대비"}
    render_daily_performance(performance, key, labels, date_label="공통 종가일" if common_dates else "거래일")


@st.fragment(run_every="60s")
def _strategy_panel(key, allocation):
    _, page, title = STRATEGY_PAGES[key]
    with st.container(key=f"three-strategy-detail-title-{key}"):
        st.page_link(page, label=title, icon=":material/arrow_outward:")
    month = pd.Period(current_month(), freq="M")
    current = _read_current(key, month, allocation)
    if current.note:
        st.warning(current.note)
    if current.holdings.empty:
        if current.note:
            return
        st.info("상세 페이지의 엑셀 업로드에서 종목명과 종목코드를 등록하면 성과가 표시됩니다."
                if key == "small" else "이번 달의 확정 보유 자료를 기다리고 있습니다.")
        return
    st.markdown("**등록 종목**" if key == "small" else "**현재 보유**")
    st.dataframe(current.holdings, hide_index=True, width="stretch", column_config={"보유 비중": PCT})
    if current.note:
        return
    if key == "small":
        st.caption("현재 등록 종목에 월초 동일 금액을 배분한 가격 수익률입니다. 같은 종목코드는 한 번만 반영합니다.")
    labels = {f"{sleeve} 누적": f"{LEG_LABELS[sleeve]} 누적" for sleeve in SNOW} if key == "snowball" else {}
    _daily_panel(current.performance, key, labels, "전월 말과 이번 달의 보유 종목 종가가 준비되면 표시됩니다.",
                 common_dates=key == "snowball")


@st.fragment(run_every="60s")
def _combined_month(allocation):
    month = pd.Period(current_month(), freq="M")
    st.subheader(f"📈 {month.month}월 일별 수익률")
    st.caption("월초 투자비율로 합산 · 공통 종가일의 원화 기준 · 거래비용 제외")
    amounts = dict(zip(STRATEGY_PAGES, allocation.outer))
    names = dict(zip(STRATEGY_PAGES, OUTER_LABELS))
    curves = {}
    for key, amount in amounts.items():
        if amount <= 0:
            continue
        current = _read_current(key, month, allocation, cash_if_empty=True)
        if key == "small":
            if current.holdings.empty and not current.note:
                names[key] = live.SMALLCAP_CASH_NAME
                weight = amount / sum(allocation.outer)
                st.caption(f"소형주 미등록 · 배정 비중 {weight:.1%}를 {names[key]}에 투자한 가정")
            elif not current.performance.empty:
                st.caption("소형주는 현재 등록 종목에 월초 동일 금액을 배분한 기준")
        if not current.performance.empty:
            curves[key] = current.performance["포트 누적"]
    labels = {f"{key} 누적": f"{title} 누적" for key, title in names.items()}
    unavailable = [names[key] for key, amount in amounts.items() if amount > 0 and key not in curves]
    note = ("수익률 대기 · " + ", ".join(unavailable) if unavailable else
            "비중이 있는 전략의 공통 종가일 자료가 준비되면 표시됩니다.")
    combined = live.combine_daily(curves, amounts)
    _daily_panel(combined, "three", labels, note, common_dates=True)


@st.cache_data(show_spinner=False)
def _backtest_result(history, last_closed, allocation):
    weights = allocation.weights()
    active = [key for key in LEGS if weights[key] > 0]
    window = backtest_window(history, active, last_closed, common=False, verified_end=VERIFIED_HISTORY_END)
    return portfolio_stats(combine(window, weights)) if not window.empty else None


@st.fragment(run_every="60s")
def _backtest(allocation):
    st.subheader("📈 백테스트 성과")
    last = str(pd.Period(current_month(), freq="M") - 1)
    smallcap_assets = {} if allocation.outer[2] > 0 else None
    try:
        history, smallcap_basis = live.extend_history(load_history(), last, smallcap_assets=smallcap_assets)
    except ValueError as exc:
        st.warning(str(exc))
        return
    except Exception:
        st.warning("확정 월수익률 원장을 불러오지 못했습니다.")
        return
    result = _backtest_result(history, last, allocation)
    if result is None:
        st.info("확정 월수익률 자료가 필요합니다.")
        return

    returns, equity = result["ret"], result["equity"]
    st.caption(f"보유월 {returns.index[0]}~{returns.index[-1]} · {result['n']}개월")
    if returns.index[-1] < last:
        pending = str(pd.Period(returns.index[-1], freq="M") + 1)
        row = history.reindex([pending]).iloc[0]
        missing = [LEG_LABELS[key] for key, weight in allocation.weights().items()
                   if weight > 0 and pd.isna(row[key])]
        st.info(f"{pending} 월말 자료 대기 · {', '.join(missing)}")
    metrics = (
        ("CAGR", f"{result['cagr']:.1%}" if result["n"] >= 12 else "—"),
        ("MDD", f"{result['mdd']:.1%}"),
        ("샤프 비율", f"{result['sharpe']:.2f}" if math.isfinite(result["sharpe"]) else "—"),
        ("Sortino", f"{result['sortino']:.2f}" if math.isfinite(result["sortino"]) else "—"),
        ("누적 수익", f"{result['cum']:,.0%}"),
        ("월 승률", f"{result['win']:.1%}"),
    )
    for column, (label, value) in zip(st.columns(6), metrics):
        column.metric(label, value)
    st.caption("월말 수익률 · 매월 현재 비율 적용 · 초기 이력 미가용 비중은 현금으로 가정")
    modeled = {month: basis for month, basis in smallcap_basis.items()
               if month in returns.index and allocation.outer[2] > 0}
    if modeled:
        st.caption("원장 빈 달의 소형주 수익률은 월말 종가로 추정합니다. "
                   "현재 등록 종목에 동일 비중을 적용하며, 미등록 시 머니마켓 ETF를 사용합니다. "
                   "등록 내역이 바뀌면 추정 수익률도 달라질 수 있습니다.")

    heading, download = st.columns([7.2, 2.8], vertical_alignment="center")
    heading.markdown("#### 🗓️ 월별 수익률 히트맵 & MDD TOP 10")
    download.download_button(
        "종합 엑셀 리포트 다운로드",
        data=lambda: build_report(history, result, allocation, smallcap_assets or {}, modeled),
        file_name=f"3전략조합_백테스트_{returns.index[-1]}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:", on_click="ignore", width="stretch",
    )

    heatmap, drawdown = st.columns([7.2, 2.8])
    heatmap_frame = pd.DataFrame({"투자월": returns.index, HOME_TITLE: returns.values * 100})
    heatmap.dataframe(get_monthly_heatmap(heatmap_frame, HOME_TITLE), width="stretch")
    initial = pd.Series([1.0], index=[str(pd.Period(equity.index[0], freq="M") - 1)])
    mdd = get_mdd_history(pd.concat([initial, equity]))
    if mdd.empty:
        drawdown.info("낙폭 구간 없음")
    else:
        drawdown.dataframe(mdd, hide_index=True, width="stretch")

    st.markdown("#### 📋 월별 상세")
    details = pd.DataFrame({"월 수익률": returns, "월말 낙폭": result["dd"], "누적 수익률": equity - 1})
    if allocation.outer[0] > 0:
        holdings = live.kospi_monthly_holdings(history.loc[details.index, "kospi"])
        details["코스피200 투자 내역"] = holdings.fillna("보유 기록 미확인")
    else:
        details["코스피200 투자 내역"] = "배정 없음"
    if modeled:
        details["소형주 수익률 기준"] = [modeled.get(month, "월수익률 원장") for month in details.index]
    details.index.name = "보유월"
    st.dataframe(details.iloc[::-1], width="stretch", height=310,
                 column_config={
                     **{column: PCT for column in ("월 수익률", "월말 낙폭", "누적 수익률")},
                     "코스피200 투자 내역": st.column_config.TextColumn(
                         width=580, help="코스피200 50:50 앙상블의 월별 보유 기록입니다. "
                         "월수익률과 재현 결과가 일치하는 달에 표시됩니다.",
                     ),
                 })

    with st.expander("📉 자산 곡선 (로그) 보기"):
        fig = go.Figure(go.Scatter(x=equity.index, y=equity, mode="lines", name=HOME_TITLE,
                                   line=dict(color="#3B82F6", width=2.5)))
        fig.update_layout(yaxis_type="log", height=420, hovermode="x unified",
                          margin=dict(l=10, r=10, t=10, b=10))
        fig.update_yaxes(title="누적 (1=원금)")
        st.plotly_chart(fig, width="stretch")


def render_combination():
    inject_custom_css()
    st.html("""
        <style>
        [class*="st-key-three-strategy-detail-title-"] [data-testid="stPageLink-NavLink"] p {
            font-size: 1.15rem; font-weight: 700;
        }
        </style>
    """)
    strategy = st.query_params.get(STRATEGY_TAB_PARAM)
    strategy_labels = {key: label for key, (label, _, _) in STRATEGY_PAGES.items()}
    combined, *details = st.tabs([HOME_TITLE, *strategy_labels.values()],
                                 default=strategy_labels.get(strategy, HOME_TITLE),
                                 key="three_strategy_tabs", on_change="rerun")
    allocation = current_allocation()
    if combined.open:
        with combined:
            st.title(f"{HOME_ICON} {HOME_TITLE}")
            _combined_month(allocation)
            st.divider()
            _backtest(allocation)
            st.divider()
            _allocation_form(allocation)
    for key, tab in zip(STRATEGY_PAGES, details):
        if tab.open:
            with tab:
                _strategy_panel(key, allocation)
