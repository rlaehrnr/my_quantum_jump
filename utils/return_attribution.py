"""기존 월별 성과를 자산별 수익과 거래비용으로 분해한다."""
import pandas as pd


ASSET = '자산'
MONTH = '투자월'
WEIGHT = '반영 비중'
RETURN = '월수익률'
MONTHLY = '월 기여도'
LINKED = '원금 대비 기여도'
CUMULATIVE = '누적 기여도'
BEST, WORST = '최고 월수익률', '최저 월수익률'
BEST_MONTH, WORST_MONTH = '최고 월', '최저 월'
COST = '거래비용'
ENSEMBLE = '앙상블 (50:50 전략)'
K200_ASSETS = ('퍼펙트 상승', '달리는 말', '금', '인버스')
ATTRIBUTION_NOTE = (
    '누적 기여도는 월초 자산배수에 월 기여도를 곱한 값의 합입니다. '
    '최고·최저는 보유월의 거래비용 차감 전 수익률입니다. 합계 행은 비용 차감 후 포트폴리오 수익률입니다.'
)


def _summarize(net, positions, costs, assets=()):
    net = net.dropna().sort_index()
    costs = costs.reindex(net.index).fillna(0)
    detail = pd.DataFrame(positions, columns=[MONTH, ASSET, WEIGHT, RETURN])
    detail = detail.loc[detail[MONTH].isin(net.index)]
    detail[MONTHLY] = detail[WEIGHT] * detail[RETURN]
    detail = detail.groupby([MONTH, ASSET], as_index=False)[[WEIGHT, MONTHLY]].sum()
    detail[RETURN] = detail[MONTHLY] / detail[WEIGHT]

    equity_at_open = (1 + net).cumprod().shift(fill_value=1)
    detail[LINKED] = detail[MONTHLY] * detail[MONTH].map(equity_at_open)
    groups = dict(tuple(detail.groupby(ASSET, sort=False)))
    labels = list(assets) or sorted(groups, key=lambda asset: -groups[asset][LINKED].sum())
    rows = []

    def summary_row(asset, returns, linked):
        return {
            ASSET: asset, '보유 개월': len(returns), CUMULATIVE: linked,
            BEST: returns.max() if len(returns) else None,
            BEST_MONTH: returns.idxmax() if len(returns) else None,
            WORST: returns.min() if len(returns) else None,
            WORST_MONTH: returns.idxmin() if len(returns) else None,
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


def k200_attribution(counterfactual, trades, trading_cost_pct):
    """50:50 앙상블에서 실제 공격/방어 분기와 동일한 월을 집계한다."""
    result = counterfactual.set_index(MONTH)
    net = result[ENSEMBLE] / 100
    round_trip = trading_cost_pct * 2 / 100
    costs = (result['invested'] | result['방어자산'].isin(('금', '인버스'))) * round_trip
    positions = []
    attack = result[result['invested']]
    if not attack.empty and not trades.empty:
        traded = trades.loc[trades['수익률(%)'].notna()]
        for asset, trade_label in zip(K200_ASSETS[:2], ('퍼펙트', '달리는말')):
            col = next(c for c in attack if f'{asset} (' in c and ' · ' not in c)
            held = traded.loc[traded['전략'] == trade_label, MONTH]
            for month, ret in attack.loc[attack.index.isin(held), col].items():
                positions.append((month, asset, 0.5, ret / 100 + round_trip))
    for asset in K200_ASSETS[2:]:
        for month, ret in net.loc[result['방어자산'] == asset].items():
            positions.append((month, asset, 1., ret + round_trip))
    return _summarize(net, positions, costs, K200_ASSETS)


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


def write_attribution_sheets(writer, attribution, scope):
    summary, detail = attribution
    book = writer.book
    header = book.add_format({'bold': True, 'font_color': '#FFFFFF', 'bg_color': '#27374D',
                              'align': 'center', 'valign': 'vcenter'})
    title = book.add_format({'bold': True, 'font_size': 14})
    note = book.add_format({'italic': True, 'font_color': '#475569'})
    percent = book.add_format({'num_format': '0.00%'})
    points = book.add_format({'num_format': '+#,##0.00" %p";-#,##0.00" %p";0.00" %p"'})
    month_format = book.add_format({'num_format': 'yyyy-mm'})
    month_cols = {MONTH, BEST_MONTH, WORST_MONTH}
    point_cols = {CUMULATIVE, MONTHLY, LINKED}
    rate_cols = {WEIGHT, RETURN, BEST, WORST}

    for frame, name, header_row in ((summary, '수익 기여도', 3), (detail, '월별 자산 기여도', 0)):
        export = frame.copy()
        for col in point_cols.intersection(export.columns):
            export[col] *= 100
        export.to_excel(writer, sheet_name=name, startrow=header_row, index=False)
        sheet = writer.sheets[name]
        for i, col in enumerate(export):
            sheet.write(header_row, i, col, header)
            fmt = points if col in point_cols else percent if col in rate_cols else None
            sheet.set_column(i, i, 42 if col == ASSET else 18, fmt)
            if col in month_cols:
                for row, label in enumerate(export[col], header_row + 1):
                    if pd.notna(label):
                        sheet.write_datetime(row, i, pd.Timestamp(label).to_pydatetime(), month_format)
        sheet.set_row(header_row, 24)
        sheet.freeze_panes(header_row + 1, 1)
        sheet.autofilter(header_row, 0, header_row + len(export), len(export.columns) - 1)
        sheet.hide_gridlines(2)
        if header_row:
            sheet.write('A1', f'{scope} 수익 기여도', title)
            sheet.write('A2', f"집계 기간 {detail[MONTH].min()} ~ {detail[MONTH].max()}", note)
            sheet.write('A3', ATTRIBUTION_NOTE, note)
