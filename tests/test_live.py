import numpy as np
import pandas as pd

from stock_ranker.live import kr_prices, parse_naver, parse_yahoo


def test_parse_naver():
    payload = {"datas": [
        {"itemCode": "005930", "closePrice": "71,200", "fluctuationsRatio": "-1.25",
         "localTradedAt": "2026-12-07T10:31:02+09:00", "marketStatus": "OPEN"},
        {"itemCode": "000660", "closePrice": None},
    ]}
    out = parse_naver(payload)
    assert list(out) == ["005930"]
    assert out["005930"]["price"] == 71200 and abs(out["005930"]["change_pct"] + 0.0125) < 1e-12
    assert out["005930"]["status"] == "OPEN"


def test_kr_prices_retries_missing_one_by_one():
    calls = []

    class R:
        def __init__(self, j): self._j = j
        def json(self): return self._j

    class S:
        def get(self, url, **kw):
            calls.append(url)
            codes = url.rsplit("/", 1)[1].split(",")
            if len(codes) > 1:  # 묶음 요청은 첫 종목만 돌려줌
                codes = codes[:1]
            return R({"datas": [{"itemCode": c, "closePrice": "100", "fluctuationsRatio": "1"} for c in codes]})

    out = kr_prices(["000001", "000002", "000003"], session=S())
    assert set(out) == {"000001", "000002", "000003"} and len(calls) == 3


def test_parse_yahoo_last_valid_minute():
    idx = pd.date_range("2026-12-07 14:30", periods=3, freq="1min", tz="UTC")
    close = pd.DataFrame({"AAPL": [200.0, 201.0, np.nan], "MSFT": [np.nan] * 3}, index=idx)
    df = pd.concat({"Close": close}, axis=1)
    out = parse_yahoo(df, {"AAPL": 199.0})
    assert list(out) == ["AAPL"] and out["AAPL"]["price"] == 201.0
    assert out["AAPL"]["time"] == "2026-12-07T14:31:00Z"
    assert abs(out["AAPL"]["change_pct"] - (201 / 199 - 1)) < 1e-12
