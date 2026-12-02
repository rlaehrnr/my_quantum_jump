"""또 메리츠 배당수익률 수집과 미리보기가 사용하는 관측값 형식."""

from datetime import date


SLICKCHARTS_DIVIDEND_URL = "https://www.slickcharts.com/sp500/yield"
SLICKCHARTS_DIVIDEND_CSV = "SP500_DIV_SLICKCHARTS.csv"
# 지수 포인트 등 배당수익률이 아닌 값을 거부한다.
MAX_DIVIDEND_YIELD_PCT = 20


def parse_slickcharts_observation(observed, value):
    try:
        observed = date.fromisoformat(str(observed))
        value = float(value)
    except (ValueError, TypeError):
        return None
    return (observed, value) if 0 < value <= MAX_DIVIDEND_YIELD_PCT else None


def read_slickcharts_observation(frame):
    if frame is None or len(frame) != 1 or not {"날짜", "종가"}.issubset(frame.columns):
        return None
    row = frame.iloc[0]
    return parse_slickcharts_observation(row["날짜"], row["종가"])
