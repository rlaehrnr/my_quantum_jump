"""3전략 조합의 확정월 성과와 보유 내역을 엑셀로 내보낸다."""
from io import BytesIO
import logging
import math

import pandas as pd
import xlsxwriter

from utils import three_strategy_live as live
from utils.three_strategy import LEG_LABELS, SNOW


GROUPS = ("코스피200", "스노우볼", "소형주 퀀트")
GROUP_LEGS = (("kospi",), SNOW, ("small",))
HEADER = 4
LOGGER = logging.getLogger(__name__)


def _optional_assets(source, returns):
    try:
        return source(returns)
    except Exception as error:
        # 외부 시세가 지연되어도 화면과 같은 수익률 표를 다운로드할 수 있다.
        LOGGER.warning("3전략 엑셀 보유 내역 조회 실패 (%s: %s)", source.__name__, type(error).__name__)
        return {}


def build_report(history, result, allocation, smallcap_assets, modeled=None):
    """화면 확정월의 순수익률을 원본으로 두고, 보유 내역을 검증해 덧붙인다."""
    returns = result["ret"]
    frame = history.loc[returns.index]
    weights = pd.Series(allocation.weights(), dtype=float)
    weights = (weights / weights.sum()).loc[lambda value: value.gt(0)]
    frame = frame.loc[:, weights.index]
    contribution = frame.fillna(0).mul(weights)
    cash_share = frame.isna().mul(weights).sum(axis=1)
    kospi = _optional_assets(live.kospi_report_assets, frame["kospi"]) if "kospi" in weights else {}
    snowball = _optional_assets(live.snowball_report_assets, frame.reindex(columns=SNOW))
    modeled = modeled or {}

    output = BytesIO()
    with xlsxwriter.Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        def fmt(**options):
            return book.add_format({"font_name": "맑은 고딕", "font_size": 10, "valign": "vcenter", **options})

        base = fmt()
        title = fmt(font_size=14, bold=True, font_color="#183554")
        header = fmt(bold=True, bg_color="#E9EFF6", font_color="#183554", text_wrap=True)
        note = fmt(font_color="#475569", text_wrap=True)
        pct = fmt(num_format="0.00%")
        points = fmt(num_format='+0.00%"p";-0.00%"p";0.00%"p"')
        primary = fmt(num_format="0.00%", bold=True)
        decimal = fmt(num_format="0.00")
        month_fmt = fmt(num_format="yyyy-mm")
        table = book.add_format({"bg_color": "#F4F7FA"})

        def sheet(name, notes, columns, widths, *, freeze=1):
            tab = book.add_worksheet(name)
            tab.hide_gridlines(2)
            tab.set_default_row(19)
            tab.set_row(0, 27)
            end = len(columns) - 1
            tab.merge_range(0, 0, 0, end, name, title)
            for row, line in enumerate(notes, 1):
                tab.merge_range(row, 0, row, end, line, note)
            tab.write_row(HEADER, 0, columns, header)
            tab.set_row(HEADER, 30)
            for col, width in enumerate(widths):
                tab.set_column(col, col, width, base)
            tab.freeze_panes(HEADER + 1, freeze)
            if notes:
                tab.set_row(1, 25)
            return tab

        summary = sheet("요약", (
            f"보유월 {returns.index[0]} ~ {returns.index[-1]} · {len(returns)}개월 · 현재 설정 비율로 매월 재배분",
            "출처  3전략 월수익률 원장, 이후 확정월의 전략 계산 및 소형주 월말 종가 추정",
        ), ("전체 성과", "값", "", "배분", "전체 비중", "", "", "", ""), (19, 17, 3, 19, 14, 15, 15, 15, 15), freeze=0)
        month_tab = sheet("월별 성과", (
            "코스피200·스노우볼·소형주 기여도를 더하면 조합의 월 수익률이 됩니다.",
            "보유 종목은 최대 두 개를 표시합니다. 셀 메모에서 전체 목록을, 종목별 월간에서 개별 성과를 확인할 수 있습니다.",
            "이력 없음 현금은 월 수익률이 비어 있어 0%로 반영한 배정 비중입니다.",
        ), ("보유월", "조합 월 수익률", "코스피200 기여도", "코스피200 보유", "스노우볼 기여도", "스노우볼 보유", "소형주 기여도", "소형주 보유",
            "이력 없음 현금", "누적 수익률", "월말 낙폭"), (13, 17, 17, 29, 16, 29, 15, 29, 17, 17, 15), freeze=2)
        strategy_tab = sheet("전략별 월간", (
            "기여도 = 전체 대비 월초 배정 비중 × 전략 월 수익률. 확인 가능한 전략 내부 거래비용은 월 수익률에 포함됩니다.",
            "월 수익률 빈칸은 운용 이력 없음입니다. 보유 기록 미확인은 해당 월의 원장 수익률만 사용했다는 뜻입니다.",
        ), ("보유월", "전략", "전체 배정 비중", "전략 월 수익률", "조합 기여도", "수익률·보유 근거", "보유 종목 요약"),
            (13, 19, 17, 18, 17, 32, 64), freeze=2)
        asset_tab = sheet("종목별 월간", (
            "전략 월 수익률이 재현 결과와 일치한 코스피·스노우볼 및 소형주 추정에서 확인된 종목입니다.",
            "종목 수익률·기여도는 비용 차감 전 원화 기준입니다. 재현 표시는 종목만 표시하고 성과 칸은 비워 둡니다.",
            "코스피200의 두 공격 바스켓에 공통 편입된 종목은 바스켓별로 표시합니다.",
        ), ("보유월", "전략", "국면·바스켓", "종목코드", "종목명", "전략 내 비중", "전체 비중",
            "종목 월 수익률", "비용 전 조합 기여도"), (13, 19, 17, 14, 31, 16, 14, 17, 21), freeze=2)

        metrics = (
            ("누적 수익률", result["cum"], pct), ("연복리 수익률", result["cagr"] if len(returns) >= 12 else None, pct),
            ("월말 MDD", result["mdd"], pct), ("월 승률", result["win"], pct),
            ("샤프 비율", result["sharpe"], decimal), ("소르티노 비율", result["sortino"], decimal),
            ("집계 개월", len(returns), base),
        )
        for row, (label, value, style) in enumerate(metrics, HEADER + 1):
            summary.write(row, 0, label, base)
            summary.write(row, 1, value if value is not None and math.isfinite(value) else "—", style)
        for row, (name, group) in enumerate(zip(GROUPS, GROUP_LEGS), HEADER + 1):
            summary.write(row, 3, name, header)
            summary.write_number(row, 4, weights.reindex(group).sum(), pct)
        for row, key in enumerate(SNOW, HEADER + 5):
            summary.write(row, 3, f"  {LEG_LABELS[key]}", base)
            summary.write_number(row, 4, weights.get(key, 0), pct)

        annual = returns.groupby(returns.index.str[:4])
        summary.write_row("A16", ("연도", "해당 기간 수익률", "개월 수"), header)
        summary.set_column("C:C", 10, base)
        for row, (year, values) in enumerate(reversed(list(annual)), 16):
            summary.write_number(row, 0, int(year), base)
            summary.write_number(row, 1, (1 + values).prod() - 1, pct)
            summary.write_number(row, 2, len(values), base)
        summary.set_row(15, 24)

        sr = ar = HEADER + 1
        for mr, month in enumerate(returns.index[::-1], HEADER + 1):
            date = pd.Period(month, freq="M").start_time.to_pydatetime()
            month_tab.write_datetime(mr, 0, date, month_fmt)
            month_tab.write_formula(mr, 1, f"=SUM(C{mr + 1},E{mr + 1},G{mr + 1})", primary, returns[month])
            holdings = {}
            for col, group in zip((2, 4, 6), GROUP_LEGS):
                month_tab.write_number(mr, col, contribution.loc[month].reindex(group).sum(), points)
            for col, value in enumerate((cash_share[month], result["equity"][month] - 1, result["dd"][month]), 8):
                month_tab.write_number(mr, col, value, pct)

            for key, weight in weights.items():
                value = frame.at[month, key]
                positions = []
                if pd.isna(value):
                    source = "이력 없음 · 현금"
                    positions = [("이력 없음", "CASH", "현금", 1., 0.)]
                elif key == "small":
                    source = modeled.get(month, "월수익률 원장")
                    positions = [("월말 종가 추정", *asset) for asset in smallcap_assets.get(month, ())]
                else:
                    positions = kospi.get(month, ()) if key == "kospi" else snowball.get((key, month), ())
                    source = "전략 계산과 수익률 일치" if positions else "보유 기록 미확인"

                replayed = any(item[0].endswith(" · 재현") for item in positions)
                if replayed:
                    source = "전략 재현 · 원화 수익률 미대조"
                holdings[key] = tuple(dict.fromkeys(
                    f"{item[2]} (재현)" if replayed else item[2] for item in positions
                ))
                strategy_tab.write_datetime(sr, 0, date, month_fmt)
                strategy_tab.write(sr, 1, LEG_LABELS[key], base)
                strategy_tab.write_number(sr, 2, weight, pct)
                if pd.notna(value):
                    strategy_tab.write_number(sr, 3, value, pct)
                strategy_tab.write_formula(sr, 4, f"=C{sr + 1}*D{sr + 1}", points, contribution.at[month, key])
                strategy_tab.write(sr, 5, source, base)
                names = ", ".join(holdings[key])
                if len(names) > 55:
                    names = f"{names[:52]}…"
                strategy_tab.write(sr, 6, names or "보유 기록 미확인", base)
                sr += 1

                for regime, code, name, share, gross in positions:
                    asset_tab.write_datetime(ar, 0, date, month_fmt)
                    asset_tab.write_row(ar, 1, (LEG_LABELS[key], regime, str(code), name), base)
                    asset_tab.write_number(ar, 5, share, pct)
                    asset_tab.write_number(ar, 6, weight * share, pct)
                    if gross is not None:
                        asset_tab.write_number(ar, 7, gross, pct)
                        asset_tab.write_formula(ar, 8, f"=G{ar + 1}*H{ar + 1}", points, weight * share * gross)
                    ar += 1

            month_tab.set_row(mr, 31)
            for col, group in zip((3, 5, 7), GROUP_LEGS):
                active = [key for key in group if key in holdings]
                names = list(dict.fromkeys(name for key in active for name in holdings[key]))
                missing = [key for key in active if not holdings[key]]
                label = " · ".join(names[:2])
                if len(names) > 2:
                    label += f" 외 {len(names) - 2}종"
                if missing and names:
                    label += " · 일부 미확인"
                month_tab.write(mr, col, label or ("미확인" if active else "배정 없음"), note)
                if names:
                    details = "\n".join(
                        f"{LEG_LABELS[key]}  {', '.join(holdings[key]) or '보유 기록 미확인'}"
                        for key in active
                    )
                    month_tab.write_comment(mr, col, details, {"width": 430, "height": 150})

        for tab, last, columns, color_columns in (
            (month_tab, HEADER + len(returns), 11, (1, 2, 4, 6)),
            (strategy_tab, sr - 1, 7, (3, 4)),
            (asset_tab, ar - 1, 9, (7, 8)),
        ):
            tab.autofilter(HEADER, 0, last, columns - 1)
            if last > HEADER:
                for col in color_columns:
                    tab.conditional_format(HEADER + 1, col, last, col, {
                        "type": "3_color_scale", "min_color": "#F7D8DB", "mid_color": "#FFFFFF",
                        "mid_type": "num", "mid_value": 0, "max_color": "#CDE9E2",
                    })
                tab.conditional_format(HEADER + 1, 0, last, columns - 1,
                                       {"type": "formula", "criteria": "=MOD(ROW(),2)=0", "format": table})

        # 표는 최신월부터 읽고, 차트는 과거에서 최근으로 읽는다.
        chart_col = 12
        month_tab.set_column(chart_col, chart_col + 1, None, None, {"hidden": True})
        for row, (month, equity) in enumerate(result["equity"].items(), HEADER + 1):
            date = pd.Period(month, freq="M").start_time.to_pydatetime()
            month_tab.write_datetime(row, chart_col, date, month_fmt)
            month_tab.write_number(row, chart_col + 1, equity - 1, pct)
        chart = book.add_chart({"type": "line"})
        chart.show_hidden_data()
        chart.add_series({
            "name": "누적 수익률", "line": {"color": "#1E6091", "width": 2.25},
            "categories": ["월별 성과", HEADER + 1, chart_col, HEADER + len(returns), chart_col],
            "values": ["월별 성과", HEADER + 1, chart_col + 1, HEADER + len(returns), chart_col + 1],
        })
        chart.set_title({"name": "누적 수익률"})
        short_period = len(returns) <= 36
        chart.set_x_axis({
            "date_axis": True, "label_position": "low",
            "num_format": "yy-mm" if short_period else "yyyy",
            "major_unit_type": "months" if short_period else "years",
            "major_unit": 3 if short_period else math.ceil(len(returns) / 120),
        })
        chart.set_y_axis({"num_format": "0%"})
        chart.set_legend({"none": True})
        chart.set_size({"width": 630, "height": 310})
        summary.insert_chart("F5", chart)
    return output.getvalue()
