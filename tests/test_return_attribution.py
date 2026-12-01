import io
import unittest

import pandas as pd
from openpyxl import load_workbook

from utils.return_attribution import (
    combined_snowball_attribution, k200_attribution, snowball_attribution,
    write_attribution_sheets,
)
from utils.snowball import run_backtest_so
from utils.ui_components import generate_excel_report_cached


class ReturnAttributionTests(unittest.TestCase):
    def test_kospi_holdings_and_costs_reconcile_with_ensemble(self):
        months = ['2024-01', '2024-02', '2024-03', '2024-04']
        result = pd.DataFrame({
            '투자월': months, 'invested': [True, False, False, False],
            '방어자산': [None, '금', '인버스', '현금'],
            '🔥 퍼펙트 상승 (1~6위)': [19.5, 4.5, -3.5, 0],
            '🐎 달리는 말 (1~2위)': [-0.5, 4.5, -3.5, 0],
            '앙상블 (50:50 전략)': [9.5, 4.5, -3.5, 0],
        })
        trades = pd.DataFrame({
            '투자월': [months[0]], '전략': ['퍼펙트'], '수익률(%)': [20],
        })

        summary, detail = k200_attribution(result, trades, 0.25)
        rows = summary.set_index('자산')
        self.assertEqual(rows.loc['달리는 말', '보유 개월'], 0)
        self.assertEqual(rows.loc['달리는 말', '수익월'], 0)
        self.assertTrue(pd.isna(rows.loc['달리는 말', '승률']))
        self.assertEqual(rows.loc['합계', '승률'], 0.5)
        self.assertTrue(pd.isna(rows.loc['거래비용', '수익월']))
        self.assertTrue(pd.isna(rows.loc['달리는 말', '최저 월수익률']))
        self.assertAlmostEqual(rows.loc['금', '최고 월수익률'], 0.05)
        self.assertEqual(rows.loc['인버스', '최저 월'], months[2])
        self.assertAlmostEqual(rows.loc['금', '누적 기여도'], 1.095 * 0.05)
        self.assertAlmostEqual(rows.loc['합계', '누적 기여도'], 1.095 * 1.045 * 0.965 - 1)
        pd.testing.assert_series_equal(
            detail.groupby('투자월')['월 기여도'].sum(),
            result.set_index('투자월')['앙상블 (50:50 전략)'] / 100,
            check_names=False,
        )

    def test_partial_basket_uses_existing_effective_return_weight(self):
        months = ['2024-01', '2024-02', '2024-03', '2024-04']
        prices = pd.DataFrame({'A': [100, 110, 99, 99], 'B': [None, 100, 120, 120]}, index=months)
        signals = pd.DataFrame({
            'holds': [['A', 'B'], ['A', 'B'], ['CASH'], None],
            'hold': ['A B', 'A B', 'CASH', None],
            'defensive': [False, False, True, False], 'reason': '',
        }, index=months)
        bt = run_backtest_so(prices, signals, cost=0.02, with_attribution=True)
        pd.testing.assert_frame_equal(
            bt.drop(columns='asset_returns'), run_backtest_so(prices, signals, cost=0.02))
        summary, detail = snowball_attribution(bt)
        rows = summary.set_index('자산')
        self.assertEqual(rows.loc['B', '보유 개월'], 1)
        self.assertAlmostEqual(rows.loc['B', '최고 월수익률'], 0.20)
        self.assertEqual(rows.loc['A', '최저 월'], '2024-03')
        self.assertAlmostEqual(rows.loc['합계', '누적 기여도'], bt['cum_strategy'].iloc[-1] - 1)
        self.assertEqual(detail.loc[(detail['투자월'] == '2024-02') & (detail['자산'] == 'A'),
                                    '반영 비중'].item(), 1)

    def test_combined_uses_effective_weights_and_groups_same_etf(self):
        months = ['2024-01', '2024-02']
        a = pd.DataFrame({
            'hold_month': months, 'asset_returns': [(('001234', 1, 0.2),), (('001234', 1, -0.1),)],
            'cost': [0.01, 0],
        })
        b = pd.DataFrame({
            'hold_month': months[1:], 'asset_returns': [(('001234', 1, 0.3),)],
            'cost': [0.02],
        })
        effective = pd.DataFrame({'a': [0.6, 0.6], 'b': [0, 0.4]}, index=months)
        net = pd.Series([0.6 * 0.19, 0.6 * -0.1 + 0.4 * 0.28], index=months)

        summary, detail = combined_snowball_attribution(
            {'a': a, 'b': b}, net, effective, {'001234': '테스트 ETF'})
        etf = summary.iloc[0]
        self.assertEqual(etf['자산'], '001234 · 테스트 ETF')
        self.assertEqual(etf['보유 개월'], 2)
        self.assertEqual(etf['수익월'], 2)
        self.assertEqual(etf['승률'], 1.)
        self.assertAlmostEqual(etf['최고 월수익률'], 0.2)
        self.assertAlmostEqual(etf['최저 월수익률'], 0.06)
        self.assertAlmostEqual(summary.iloc[-1]['누적 기여도'], (1 + net).prod() - 1)
        self.assertAlmostEqual(detail.query("자산 == '거래비용'")['월 기여도'].iloc[-1], -0.008)

        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            write_attribution_sheets(writer, (summary, detail), '선택 조합')
        book = load_workbook(output, data_only=True)
        self.assertEqual(book.sheetnames, ['수익 기여도', '월별 자산 기여도'])
        ws = book['수익 기여도']
        self.assertEqual(ws['A5'].value, '001234 · 테스트 ETF')
        self.assertEqual([cell.value for cell in ws[4][1:4]], ['보유 개월', '수익월', '승률'])
        self.assertAlmostEqual(ws['D5'].value, 1.)
        self.assertEqual(ws['D5'].number_format, '0.00%')
        self.assertAlmostEqual(ws['F5'].value, 0.20)
        self.assertIn('%p', ws['E5'].number_format)
        self.assertEqual(ws['G5'].value.strftime('%Y-%m'), '2024-01')

    def test_kospi_report_consolidates_stock_codes_across_strategies(self):
        months = ['2024-01', '2024-02', '2024-03']
        ensemble = '앙상블 (50:50 전략)'
        result = pd.DataFrame({
            '투자월': months, 'invested': [True, False, True],
            '방어자산': [None, '금', None],
            '🔥 퍼펙트 상승 (1~6위)': [9.5, 19.5, -10.5],
            '🐎 달리는 말 (1~2위)': [19.5, 19.5, -0.5],
            ensemble: [14.5, 19.5, -5.5],
        })
        trades = pd.DataFrame([
            (months[0], '퍼펙트', '005930', '이전 이름', 20.),
            (months[0], '퍼펙트', '00104K', '다른 기업', 0.),
            (months[0], '퍼펙트', '000001', '수익률 결측', None),
            (months[0], '달리는말', '005930', '이전 이름', 20.),
            (months[1], '금 방어', None, '금', 19.5),
            (months[2], '퍼펙트', '005930', '현재 이름', -10.),
            (months[2], '달리는말', '00104K', '다른 기업', 0.),
        ], columns=['투자월', '전략', '종목코드', '종목명', '수익률(%)'])
        attribution = k200_attribution(result, trades, 0.25)
        cumulative = (1 + result.set_index('투자월')[[ensemble]] / 100).cumprod() * 100
        xlsx = generate_excel_report_cached(
            (), pd.DataFrame(), result, cumulative, trades,
            df_counterfactual=result, attribution=attribution,
        )
        book = load_workbook(io.BytesIO(xlsx), data_only=True)
        ws = book['종목별 누적 기여도']
        self.assertEqual(ws['A5'].number_format, '@')
        columns = [cell.value for cell in ws[4]]
        stock = {row[0]: dict(zip(columns, row)) for row in ws.iter_rows(min_row=5, values_only=True)}
        self.assertEqual(set(stock), {'005930', '00104K'})
        a, b = stock['005930'], stock['00104K']
        self.assertEqual(a['종목명'], '현재 이름')
        self.assertEqual(a['보유 개월'], 2)
        self.assertEqual(a['수익월'], 1)
        self.assertEqual(a['승률'], 0.5)
        self.assertEqual(b['수익월'], 0)
        self.assertEqual(b['승률'], 0.)
        self.assertAlmostEqual(a['퍼펙트 상승 기여도'], 5. - 5. * 1.145 * 1.195)
        self.assertAlmostEqual(a['달리는 말 기여도'], 10.)
        actual = sum(row['누적 기여도'] for row in stock.values()) / 100
        expected = attribution[0].iloc[:2]['누적 기여도'].sum()
        self.assertAlmostEqual(actual, expected)
