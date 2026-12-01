"""기존 월별 성과를 자산별 수익과 거래비용으로 분해한다."""
import pandas as pd

from utils.data_loader import normalize_stock_code


ASSET = '자산'
MONTH = '투자월'
WEIGHT = '반영 비중'
RETURN = '월수익률'
MONTHLY = '월 기여도'
LINKED = '원금 대비 기여도'
CUMULATIVE = '누적 기여도'
HELD, WIN_MONTHS, WIN_RATE = '보유 개월', '수익월', '승률'
BEST, WORST = '최고 월수익률', '최저 월수익률'
BEST_MONTH, WORST_MONTH = '최고 월', '최저 월'
COST = '거래비용'
ENSEMBLE = '앙상블 (50:50 전략)'
K200_ASSETS = ('퍼펙트 상승', '달리는 말', '금', '인버스')
K200_STOCK_STRATEGIES = dict(zip(('퍼펙트', '달리는말'), K200_ASSETS[:2]))
K200_STOCK_CONTRIBUTIONS = {
    key: f'{label} 기여도' for key, label in K200_STOCK_STRATEGIES.items()
}
ATTRIBUTION_NOTE = (
    '누적 기여도는 월초 자산배수에 월 기여도를 곱한 값의 합입니다. '
    '수익월은 보유월 중 수익률이 0%를 초과한 달이며, 승률은 수익월 ÷ 보유 개월입니다. '
    '자산별 수익률은 비용 차감 전, 합계 행은 비용 차감 후 기준입니다.'
)
STOCK_ATTRIBUTION_NOTE = (
    '전략별 50%를 수익률이 있는 종목에 균등 배분합니다. '
    '중복 종목은 코드로 합산하고 보유월은 한 번만 셉니다. 거래비용은 수익 기여도 시트에 있습니다.'
)


def _equity_at_open(net):
    return (1 + net).cumprod().shift(fill_value=1)


def _summarize(net, positions, costs, assets=()):
    net = net.dropna().sort_index()
    costs = costs.reindex(net.index).fillna(0)
    detail = pd.DataFrame(positions, columns=[MONTH, ASSET, WEIGHT, RETURN])
    detail = detail.loc[detail[MONTH].isin(net.index)]
    detail[MONTHLY] = detail[WEIGHT] * detail[RETURN]
    detail = detail.groupby([MONTH, ASSET], as_index=False)[[WEIGHT, MONTHLY]].sum()
    detail[RETURN] = detail[MONTHLY] / detail[WEIGHT]

    equity_at_open = _equity_at_open(net)
    detail[LINKED] = detail[MONTHLY] * detail[MONTH].map(equity_at_open)
    groups = dict(tuple(detail.groupby(ASSET, sort=False)))
    labels = list(assets) or sorted(groups, key=lambda asset: -groups[asset][LINKED].sum())
    rows = []

    def summary_row(asset, returns, linked):
        held_months = len(returns)
        wins = int(returns.gt(0).sum())
        return {
            ASSET: asset, HELD: held_months, WIN_MONTHS: wins,
            WIN_RATE: wins / held_months if held_months else None, CUMULATIVE: linked,
            BEST: returns.max() if held_months else None,
            BEST_MONTH: returns.idxmax() if held_months else None,
            WORST: returns.min() if held_months else None,
            WORST_MONTH: returns.idxmin() if held_months else None,
        }

    for asset in labels:
        if asset in groups:
            held = groups[asset].set_index(MONTH)
            rows.append(summary_row(asset, held[RETURN], held[LINKED].sum()))
        else:
            rows.append(summary_row(asset, pd.Series(dtype=float), 0))

    cost_detail = pd.DataFrame({
        MONTH: net.index, ASSET: COST, WEIGHT: float('nan'), RETURN: float('nan'),
        MONTHLY: -costs.to_numpy(), LINKED: (-costs * equity_at_open).to_numpy(),
    })
    rows.append({ASSET: COST, CUMULATIVE: cost_detail[LINKED].sum()})
    rows.append(summary_row('합계', net, (1 + net).prod() - 1))
    detail = pd.concat([detail, cost_detail], ignore_index=True).sort_values(MONTH, kind='stable')
    return pd.DataFrame(rows), detail[[MONTH, ASSET, WEIGHT, RETURN, MONTHLY, LINKED]]


def _k200_stock_trades(result, trades):
    if trades.empty:
        return trades
    attack_months = result.index[result['invested']]
    return trades.loc[
        trades[MONTH].isin(attack_months)
        & trades['전략'].isin(K200_STOCK_STRATEGIES)
        & trades['수익률(%)'].notna()
    ]


def k200_attribution(counterfactual, trades, trading_cost_pct):
    """50:50 앙상블에서 실제 공격/방어 분기와 동일한 월을 집계한다."""
    result = counterfactual.set_index(MONTH)
    net = result[ENSEMBLE] / 100
    round_trip_pct = trading_cost_pct * 2
    costs = (result['invested'] | result['방어자산'].isin(K200_ASSETS[2:])) * (round_trip_pct / 100)
    positions = []
    traded = _k200_stock_trades(result, trades)
    if not traded.empty:
        returns = traded.groupby([MONTH, '전략'])['수익률(%)'].mean()
        for (month, strategy), ret in returns.items():
            positions.append((month, K200_STOCK_STRATEGIES[strategy], 0.5, ret / 100))
    for asset in K200_ASSETS[2:]:
        for month, ret in result.loc[result['방어자산'] == asset, ENSEMBLE].items():
            positions.append((month, asset, 1., (ret + round_trip_pct) / 100))
    return _summarize(net, positions, costs, K200_ASSETS)


def k200_stock_attribution(counterfactual, trades):
    """같은 종목의 두 공격 바스켓 기여를 합산한다."""
    code = '종목코드'
    columns = [code, '종목명', HELD, WIN_MONTHS, WIN_RATE, CUMULATIVE,
               *K200_STOCK_CONTRIBUTIONS.values()]
    result = counterfactual.set_index(MONTH)
    net = result[ENSEMBLE].dropna().sort_index() / 100
    stocks = _k200_stock_trades(result.loc[net.index], trades).copy()
    if stocks.empty or code not in stocks:
        return pd.DataFrame(columns=columns)

    valid_counts = stocks.groupby([MONTH, '전략'])['수익률(%)'].transform('size')
    stocks[MONTHLY] = 0.5 / valid_counts * stocks['수익률(%)'] / 100
    stocks[LINKED] = stocks[MONTHLY] * stocks[MONTH].map(_equity_at_open(net))
    stocks[code] = stocks[code].map(normalize_stock_code)
    stocks = stocks.loc[stocks[code].ne('')].sort_values(MONTH, kind='stable')

    monthly = stocks.groupby([code, MONTH])[MONTHLY].sum()
    held = monthly.groupby(level=code).size()
    wins = monthly.gt(0).groupby(level=code).sum()
    names = stocks.groupby(code)['종목명'].last().fillna(held.index.to_series())
    summary = pd.DataFrame({'종목명': names, HELD: held, WIN_MONTHS: wins, WIN_RATE: wins / held})
    by_strategy = stocks.groupby([code, '전략'])[LINKED].sum().unstack()
    by_strategy = by_strategy.reindex(columns=list(K200_STOCK_STRATEGIES)).fillna(0)
    summary[CUMULATIVE] = by_strategy.sum(axis=1)
    summary = summary.join(by_strategy.rename(columns=K200_STOCK_CONTRIBUTIONS))
    return summary.sort_values(CUMULATIVE, ascending=False, kind='stable').reset_index()[columns]


def _snowball_positions(bt, effective, names):
    positions = []
    for month, assets in bt[['hold_month', 'asset_returns']].itertuples(index=False, name=None):
        allocation = effective.get(month, 0.)
        if allocation > 0:
            for code, weight, ret in assets:
                label = f'{code} · {names[code]}' if code in names else code
                positions.append((month, label, weight * allocation, ret))
    return positions


def snowball_attribution(bt, names=None):
    by_month = bt.set_index('hold_month')
    positions = _snowball_positions(bt, pd.Series(1., index=by_month.index), names or {})
    return _summarize(by_month['ret_strategy'], positions, by_month['cost'])


def combined_snowball_attribution(backtests, net, effective, names):
    positions = []
    costs = pd.Series(0., index=net.index)
    for key in effective:
        bt = backtests[key]
        positions.extend(_snowball_positions(bt, effective[key], names))
        costs += bt.set_index('hold_month')['cost'].reindex(net.index).fillna(0) * effective[key]
    return _summarize(net, positions, costs)


def write_attribution_sheets(writer, attribution, scope, *, stock_summary=None):
    summary, detail = attribution
    book = writer.book
    header = book.add_format({'bold': True, 'font_color': '#FFFFFF', 'bg_color': '#27374D',
                              'align': 'center', 'valign': 'vcenter'})
    title = book.add_format({'bold': True, 'font_size': 14})
    note = book.add_format({'italic': True, 'font_color': '#475569'})
    percent = book.add_format({'num_format': '0.00%'})
    points = book.add_format({'num_format': '+#,##0.00" %p";-#,##0.00" %p";0.00" %p"'})
    month_format = book.add_format({'num_format': 'yyyy-mm'})
    code_format = book.add_format({'num_format': '@', 'align': 'left'})
    month_cols = {MONTH, BEST_MONTH, WORST_MONTH}
    point_cols = {CUMULATIVE, MONTHLY, LINKED, *K200_STOCK_CONTRIBUTIONS.values()}
    rate_cols = {WEIGHT, RETURN, BEST, WORST, WIN_RATE}
    widths = {ASSET: 42, '종목명': 32, '종목코드': 14, HELD: 12, WIN_MONTHS: 12, WIN_RATE: 12}
    sheets = [(summary, '수익 기여도', ATTRIBUTION_NOTE), (detail, '월별 자산 기여도', None)]
    if stock_summary is not None:
        sheets.append((stock_summary, '종목별 누적 기여도', STOCK_ATTRIBUTION_NOTE))

    for frame, name, description in sheets:
        header_row = 3 if description else 0
        export = frame.copy()
        for col in point_cols.intersection(export.columns):
            export[col] *= 100
        export.to_excel(writer, sheet_name=name, startrow=header_row, index=False)
        sheet = writer.sheets[name]
        for i, col in enumerate(export):
            sheet.write(header_row, i, col, header)
            fmt = points if col in point_cols else percent if col in rate_cols else None
            sheet.set_column(i, i, widths.get(col, 19), fmt)
            if col in month_cols:
                for row, label in enumerate(export[col], header_row + 1):
                    if pd.notna(label):
                        sheet.write_datetime(row, i, pd.Timestamp(label).to_pydatetime(), month_format)
            elif col == '종목코드':
                for row, label in enumerate(export[col], header_row + 1):
                    sheet.write_string(row, i, label, code_format)
        sheet.set_row(header_row, 24)
        sheet.freeze_panes(header_row + 1, 1)
        sheet.autofilter(header_row, 0, header_row + len(export), len(export.columns) - 1)
        sheet.hide_gridlines(2)
        if header_row:
            sheet.write('A1', f'{scope} {name}', title)
            sheet.write('A2', f"집계 기간 · {detail[MONTH].min()} ~ {detail[MONTH].max()}", note)
            sheet.write('A3', description, note)
