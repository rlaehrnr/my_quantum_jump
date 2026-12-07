"""기존 전략 엔진으로 종합 화면의 현재월과 이후 확정월을 계산."""
from dataclasses import dataclass
from pathlib import Path

import FinanceDataReader as fdr
import pandas as pd
import streamlit as st

from update_snowball_kr import MONTHLY_DIR, SMALLCAP_CASH_TICKER, TICKER_NAMES, csv_filename
from utils import calculator as ca, snowball as sb
from utils.data_loader import get_folder_hash, load_archive_data
from utils.kr_inverse import KOSPI_INVERSE_CODE, KOSPI_INVERSE_NAME
from utils.momentum_daily import holding_performance, kospi_holding_weights, load_holding_closes
from utils.return_attribution import K200_STOCK_STRATEGIES
from utils.snowball_daily import (
    SNAPSHOTS, combine_month_performance, holding_weights, month_performance, read_snapshot, signal_for_month,
)
from utils.three_strategy import LEGS, LEG_LABELS, SNOW, VERIFIED_HISTORY_END
from utils.three_strategy_store import smallcap_positions


KOSPI_RANK_P = (1, 6)
KOSPI_RANK_S = (1, 2)
KOSPI_CUT = 30
KOSPI_TIMING_MONTHS = 6
KOSPI_COST_PCT = .25
KOSPI_ENSEMBLE_COLUMN = "앙상블 (50:50 전략)"
LEDGER_RETURN_TOLERANCE = .00005
SMALLCAP_CASH_NAME = TICKER_NAMES[SMALLCAP_CASH_TICKER]
KOSPI_DEFENSE = {"금": ("GOLD_KRW", "국내 금"), "현금": ("CASH", "현금"),
                 "인버스": (KOSPI_INVERSE_CODE, KOSPI_INVERSE_NAME)}
SNOW_HOLDING_NAMES = {
    "mam_isa": sb.PEN_TICKER_NAMES,
    "ddo_pension": sb.MAMTAX_TICKER_NAMES,
    "sso_pension": sb.SSOPEN_TICKER_NAMES,
}


@dataclass
class CurrentHoldings:
    holdings: pd.DataFrame
    performance: pd.DataFrame
    note: str = ""


def kospi_records():
    path = "archive_kospi"
    records = load_archive_data(path, get_folder_hash(path))
    if records.empty:
        return records
    records = records.assign(종목코드=records["종목코드"].astype(str).str.zfill(6))
    records = records[records["종목코드"].str.endswith("0")].copy()
    for col in ["시가총액", "종가", "거래량", "1개월(%)", "3개월(%)", "6개월(%)", "12개월(%)",
                "다음달수익률(%)", "이번달수익률"]:
        if col in records:
            records[col] = pd.to_numeric(records[col], errors="coerce").fillna(0)
    if "시가총액" in records and records["시가총액"].max() > 1e9:
        records["시가총액"] /= 1e8
    return records


def _kospi_holding_labels(trades, details):
    names_by_group = {}
    if not trades.empty:
        stocks = trades.loc[trades["전략"].isin(K200_STOCK_STRATEGIES)]
        for key, group in stocks.groupby(["투자월", "전략"], sort=False):
            names = group["종목명"].fillna(group["종목코드"]).astype(str)
            names_by_group[key] = ", ".join(names)

    labels = {}
    for row in details.to_dict("records"):
        month = row["투자월"]
        if row["invested"]:
            parts = [
                f"{name} {names_by_group.get((month, strategy), '현금')}"
                for strategy, name in K200_STOCK_STRATEGIES.items()
            ]
            labels[month] = "공격 · " + " / ".join(parts)
        elif row["방어자산"] in KOSPI_DEFENSE:
            labels[month] = "방어 · " + KOSPI_DEFENSE[row["방어자산"]][1]
    return pd.Series(labels, dtype="object")


@st.cache_data(ttl=900, show_spinner=False)
def _kospi_backtest():
    records = kospi_records()
    if records.empty:
        return pd.DataFrame(), pd.Series(dtype="object"), pd.DataFrame(), pd.DataFrame()
    yrs = records["투자연도"].astype(int)
    output, trades, details = ca.run_backtest_k200(
        records, yrs.min(), yrs.max(), KOSPI_TIMING_MONTHS, True,
        KOSPI_RANK_P, KOSPI_RANK_S, KOSPI_CUT, KOSPI_CUT,
        trading_cost_pct=KOSPI_COST_PCT, gold_returns=ca.get_gold_returns(),
        use_gold=True, use_gold_ma=True, gold_ma_months=ca.KOREA_GOLD_DEFENSE_MA_MONTHS,
        use_inverse=ca.KOSPI_USE_INVERSE,
        inverse_returns=ca.get_kospi_inverse_returns() if ca.KOSPI_USE_INVERSE else {},
    )
    if not output.empty:
        output = output.set_index("투자월")
    return output, _kospi_holding_labels(trades, details), trades, details


def kospi_results():
    return _kospi_backtest()[0]


def _matching_months(replayed, ledger):
    # 원장에 소수 둘째 자리까지 표시된 월수익률의 반올림 오차를 허용한다.
    matched = (replayed.reindex(ledger.index) - ledger).abs().le(LEDGER_RETURN_TOLERANCE)
    return matched.index[matched]


def _matched_kospi(returns):
    results, labels, trades, details = _kospi_backtest()
    if KOSPI_ENSEMBLE_COLUMN not in results:
        return labels.iloc[:0], trades.iloc[:0], details.iloc[:0], pd.Series(dtype=float)
    net = results[KOSPI_ENSEMBLE_COLUMN] / 100
    months = _matching_months(net, returns)
    if not trades.empty:
        trades = trades.loc[trades["투자월"].isin(months)]
    return labels.reindex(months), trades, details.loc[details["투자월"].isin(months)], net.loc[months]


def kospi_monthly_holdings(returns):
    """조합 수익률에 사용한 코스피 월수익률과 같은 백테스트의 보유 내역."""
    if returns.notna().any():
        try:
            return _matched_kospi(returns)[0].reindex(returns.index)
        except (OSError, KeyError, ValueError):
            pass
    return pd.Series(index=returns.index, dtype="object")


def kospi_report_assets(returns):
    _, trades, details, net = _matched_kospi(returns)
    if details.empty:
        return {}
    assets = {}
    stock_groups = {} if trades.empty else dict(tuple(trades.groupby(["투자월", "전략"])))
    for month, invested, defense in details[["투자월", "invested", "방어자산"]].itertuples(index=False, name=None):
        if invested:
            positions = []
            for key, label in K200_STOCK_STRATEGIES.items():
                group = stock_groups.get((month, key))
                if group is None:
                    positions.append((label, "CASH", "현금", .5, 0.))
                    continue
                weight = .5 / len(group)
                for code, name, ret in group[["종목코드", "종목명", "수익률(%)"]].itertuples(index=False, name=None):
                    positions.append((label, code, name if pd.notna(name) else code, weight, ret / 100))
            assets[month] = positions
        elif defense in KOSPI_DEFENSE:
            code, name = KOSPI_DEFENSE[defense]
            gross = 0. if code == "CASH" else net.loc[month] + KOSPI_COST_PCT * 2 / 100
            assets[month] = [("방어", code, name, 1., gross)]
    return assets


@st.cache_data(ttl=900, show_spinner=False)
def snowball_inputs():
    us = sb.load_monthly_prices()
    mom = sb.load_pen_prices()
    ddo = sb.load_mamtax_prices()
    sso = sb.load_ssopen_prices()
    return {
        "meritz": (us, sb.compute_signals(us, sb.load_dividend_yield())),
        "mam_isa": (mom, sb.compute_signals_pension(mom)),
        "ddo_pension": (ddo, sb.compute_signals_mamtax(ddo, us)),
        "sso_pension": (sso, sb.compute_signals_ssopen(sso, us)),
    }


def _snowball_monthly_backtests():
    return dict(zip(SNOW, (sb.run_backtest, sb.run_backtest_pension, sb.run_backtest_mamtax, sb.run_backtest_ssopen)))


def snowball_report_assets(returns):
    if not returns.notna().any().any():
        return {}
    assets = {}
    sources = snowball_inputs()
    for key, backtest in _snowball_monthly_backtests().items():
        if key not in returns or key not in sources or not returns[key].notna().any():
            continue
        replay = backtest(*sources[key], with_attribution=True)
        if replay.empty:
            continue
        replay = replay.set_index("hold_month")
        net = replay["ret_strategy"]
        fx = pd.Series(0., index=net.index)
        if key == "meritz":
            valid = returns[key].dropna().index.intersection(net.index)
            if valid.empty:
                continue
            months = pd.PeriodIndex(valid, freq="M")
            quotes = fx_monthly((months[0] - 1).start_time, months[-1].end_time.normalize())
            fx = quotes.reindex(months).set_axis(valid)
            net = (1 + net) * (1 + fx) - 1
        matched = _matching_months(net, returns[key])
        names = SNOW_HOLDING_NAMES.get(key, {})
        shown = valid if key == "meritz" else matched
        for month, defensive, positions in replay.loc[shown, ["defensive", "asset_returns"]].itertuples():
            regime = "방어" if defensive else "공격"
            confirmed = month in matched
            if not confirmed:
                regime += " · 재현"
            items = []
            for ticker, weight, gross in positions:
                name = "현금" if ticker == "CASH" else names.get(ticker, ticker)
                gross_krw = (1 + gross) * (1 + fx[month]) - 1 if confirmed else None
                items.append((regime, ticker, name, weight, gross_krw))
            assets[key, month] = items
    return assets


@st.cache_data(ttl=900, show_spinner=False)
def fx_monthly(start, end):
    try:
        # 공급처의 종료일은 제외될 수 있다. 다음 날까지 요청하고 확정 범위만 사용한다.
        fx = fdr.DataReader("USD/KRW", start, end + pd.Timedelta(days=1))["Close"]
        fx = fx.sort_index().loc[start:end].where(lambda close: close.gt(0)).dropna()
        closes = fx.groupby(pd.DatetimeIndex(fx.index).to_period("M")).last()
        months = pd.period_range(start, end, freq="M")
        return closes.reindex(months).pct_change(fill_method=None)
    except (OSError, KeyError, ValueError, IndexError):
        return pd.Series(dtype=float)


def combine_daily(curves, amounts):
    """모든 양수 비중이 관측된 종가일을 사용한다."""
    selected = {key: value for key, value in amounts.items() if value > 0}
    if not selected or not selected.keys() <= curves.keys():
        return pd.DataFrame()
    common = pd.concat({key: curves[key] for key in selected}, axis=1, join="inner").dropna()
    return combine_month_performance(dict(common.items()), selected)


def kospi_current(month):
    records = kospi_records()
    if records.empty:
        return CurrentHoldings(pd.DataFrame(), pd.DataFrame())
    rows = records.loc[records["투자월"].eq(str(month))]
    previous = records.loc[records["투자월"].eq(str(month - 1))]
    status = ca.get_korea_market_status(rows, previous)
    if status is None:
        return CurrentHoldings(pd.DataFrame(), pd.DataFrame())
    if status["stop"]:
        ticker, name = KOSPI_DEFENSE[status["defense_asset"]]
        weights, names = {ticker: 1.0}, {ticker: name}
    else:
        _, perfect, running = ca.get_strategy_stocks_korea(rows)
        perfect = perfect.iloc[KOSPI_RANK_P[0] - 1:KOSPI_RANK_P[1]]
        running = running.iloc[KOSPI_RANK_S[0] - 1:KOSPI_RANK_S[1]]
        weights, _ = kospi_holding_weights(perfect["종목코드"], running["종목코드"])
        names = dict(zip(rows["종목코드"], rows["종목명"])) | {"CASH": "현금"}
    holdings = pd.DataFrame([
        {"종목명": names[ticker], "종목코드": ticker if ticker != "CASH" else "",
         "보유 비중": weight}
        for ticker, weight in weights.items()
    ])
    performance = holding_performance("KR", tuple(weights), month, weights=weights)
    return CurrentHoldings(holdings, performance[["포트 일간", "포트 누적"]] if not performance.empty else performance)


@st.cache_data(ttl=900, show_spinner=False)
def fx_daily(start, end):
    try:
        close = pd.to_numeric(fdr.DataReader("USD/KRW", start, end)["Close"], errors="coerce")
    except Exception:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    close.index = pd.DatetimeIndex(close.index).tz_localize(None).normalize()
    return close[close.gt(0) & ~close.index.duplicated(keep="last")].sort_index()


def usd_curve_to_krw(curve, fx, base_date):
    anchor = fx.loc[:base_date]
    if anchor.empty:
        return curve.iloc[:0]
    return (curve.add(1) * fx.reindex(curve.index) / anchor.iloc[-1] - 1).dropna()


def snowball_current(month):
    snapshots = {m: read_snapshot(path) for m, path in SNAPSHOTS.items()}
    curves, holdings = {}, []
    for name, (_, signals) in snowball_inputs().items():
        market = "US" if name == "meritz" else "KR"
        alias = sb.mamtax_live_ticker if name == "ddo_pension" else str
        signal = signal_for_month(signals, month - 1)
        weights = holding_weights(signal, alias)
        if not weights:
            continue
        names = SNOW_HOLDING_NAMES.get(name, {})
        holdings.extend(
            {"전략": LEG_LABELS[name], "국면": "방어" if signal.get("defensive") else "공격",
             "종목명": "현금" if ticker == "CASH" else names.get(ticker, ticker),
             "종목코드": ticker if ticker != "CASH" else "", "보유 비중": weight}
            for ticker, weight in weights.items()
        )
        daily = snapshots[market]
        performance = month_performance(daily, weights, month)
        if performance.empty:
            continue
        curve = performance["포트 누적"]
        if market == "US":
            base_date = daily.index[daily.index.to_period("M") == month - 1][-1]
            fx = fx_daily((month - 1).start_time, curve.index[-1] + pd.Timedelta(days=1))
            curve = usd_curve_to_krw(curve, fx, base_date)
        if not curve.empty:
            curves[name] = curve
    return curves, pd.DataFrame(holdings)


def smallcap_current(month, *, cash_if_empty=False):
    positions, unread = smallcap_positions()
    holdings = positions[["계좌", "종목명", "종목코드"]]
    if unread:
        return CurrentHoldings(holdings, pd.DataFrame(), "보유 자료를 읽지 못한 계좌 · " + ", ".join(unread))
    tickers = tuple(holdings["종목코드"].unique())
    if not tickers and cash_if_empty:
        tickers = (SMALLCAP_CASH_TICKER,)
    performance = holding_performance("KR", tickers, month)
    return CurrentHoldings(holdings, performance[["포트 일간", "포트 누적"]] if not performance.empty else performance)


def _archive_sessions(records):
    """보유월별 진입 기준일. 다음 달 진입 기준일은 이번 달 마지막 영업일이다."""
    if records.empty:
        return pd.Series(dtype="datetime64[ns]")
    dates = records[["투자월", "종목선정일"]].drop_duplicates()
    dates = dates.loc[~dates["투자월"].duplicated(keep=False)].set_index("투자월")["종목선정일"]
    dates = pd.to_datetime(dates, errors="coerce").dropna()
    expected = pd.PeriodIndex(dates.index, freq="M") - 1
    return dates.loc[dates.dt.to_period("M").eq(expected)]


def _cash_etf_monthly(months):
    """월초 로봇이 마지막 거래일을 확인하고 저장한 현금 대용 ETF 월봉."""
    path = Path(MONTHLY_DIR) / csv_filename(SMALLCAP_CASH_TICKER)
    try:
        frame = pd.read_csv(path, parse_dates=["날짜"])
        closes = frame.set_index(pd.PeriodIndex(frame["날짜"], freq="M"))["종가"]
        closes = closes.where(closes.gt(0))
        return closes.reindex(months).div(closes.reindex(months - 1).to_numpy()).sub(1)
    except (OSError, ValueError, KeyError):
        return pd.Series(dtype=float)


def smallcap_monthly(dates, sessions, *, report_assets=None):
    """원장 빈 달의 소형주 가격수익률을 현재 등록 자료로 추정한다."""
    try:
        positions, unread = smallcap_positions()
    except (OSError, KeyError, ValueError):
        return pd.Series(dtype=float), ""
    if unread:
        return pd.Series(dtype=float), ""
    tickers = tuple(sorted(positions["종목코드"].unique()))
    basis = "현재 등록 종목 동일 비중"
    result = pd.Series(dtype=float)
    if not tickers:
        tickers = (SMALLCAP_CASH_TICKER,)
        basis = SMALLCAP_CASH_NAME
        result = _cash_etf_monthly(pd.PeriodIndex(dates, freq="M")).dropna()
        result.index = result.index.astype(str)
        if report_assets is not None:
            for month, ret in result.items():
                report_assets[month] = [(SMALLCAP_CASH_TICKER, SMALLCAP_CASH_NAME, 1., ret)]

    pending = [month for month in dates if month not in result.index]
    boundaries = {
        month: (sessions.get(month), sessions.get(str(pd.Period(month, freq="M") + 1)))
        for month in pending
    }
    boundaries = {month: (start, end) for month, (start, end) in boundaries.items()
                  if pd.notna(start) and pd.notna(end)}
    if boundaries:
        names = {}
        if report_assets is not None and "종목명" in positions:
            names = dict(zip(positions["종목코드"], positions["종목명"].fillna("")))
        starts, ends = zip(*boundaries.values())
        quotes = load_holding_closes("KR", tickers, min(starts), max(ends)).reindex(columns=tickers)
        for month, (start, end) in boundaries.items():
            close = quotes.reindex([start, end])
            if close.gt(0).to_numpy().all():
                returns = close.iloc[1] / close.iloc[0] - 1
                result.loc[month] = returns.mean()
                if report_assets is not None:
                    report_assets[month] = [
                        (code, names.get(code) or TICKER_NAMES.get(code, code), 1. / len(returns), ret)
                        for code, ret in returns.items()
                    ]
    return result, basis


def extend_history(history, last_closed, *, smallcap_assets=None):
    """달력으로 확정 후보월을 만든 뒤 원장 빈값을 운영 가격으로 채운다."""
    calendar = pd.period_range(pd.Period(VERIFIED_HISTORY_END, freq="M") + 1, last_closed, freq="M")
    dates = calendar.astype(str)
    if not len(dates):
        return history, {}
    history = history.reindex(history.index.union(dates)).sort_index()
    pending = history.loc[dates, list(LEGS)].isna().any(axis=1)
    if not pending.any():
        return history, {}
    sessions = _archive_sessions(kospi_records())
    dates = dates[pending.to_numpy() & (calendar + 1).astype(str).isin(sessions.index)]
    if not len(dates):
        return history, {}

    def fill(key, values):
        history.loc[dates, key] = history.loc[dates, key].fillna(values.reindex(dates))

    if history.loc[dates, "kospi"].isna().any():
        engine = kospi_results()
        if KOSPI_ENSEMBLE_COLUMN in engine:
            fill("kospi", engine[KOSPI_ENSEMBLE_COLUMN] / 100)

    snow_missing = history.loc[dates, list(SNOW)].isna().any()
    sources = snowball_inputs() if snow_missing.any() else {}
    for key, backtest in _snowball_monthly_backtests().items():
        if not snow_missing[key] or key not in sources:
            continue
        bt = backtest(*sources[key])
        if bt.empty:
            continue
        values = bt.set_index("hold_month")["ret_strategy"].reindex(dates)
        if key == "meritz":
            fx = fx_monthly((pd.Period(dates[0], freq="M") - 1).start_time,
                            pd.Period(dates[-1], freq="M").end_time.normalize())
            fx_return = fx.reindex(pd.PeriodIndex(dates, freq="M")).set_axis(dates)
            values = (1 + values) * (1 + fx_return) - 1
        fill(key, values)

    missing_small = history.loc[dates, "small"].isna()
    if not missing_small.any():
        return history, {}
    model, basis = smallcap_monthly(dates[missing_small.to_numpy()], sessions, report_assets=smallcap_assets)
    fill("small", model)
    return history, dict.fromkeys(model.index, basis)
