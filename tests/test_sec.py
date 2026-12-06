import numpy as np
import pandas as pd

from stock_ranker.markets.sec import annual_features, build_fundamentals


def _raw():
    idx = pd.MultiIndex.from_tuples([(1, 2019), (1, 2020)], names=["cik", "year"])
    return pd.DataFrame({"ni": [10.0, 20.0], "rev": [100.0, 150.0], "gp": [40.0, 60.0], "op": [15.0, 30.0],
                         "shares": [10.0, 10.0], "assets": [200.0, 250.0], "equity": [100.0, 125.0]}, index=idx)


def test_annual_features():
    f = annual_features(_raw())
    r = f.loc[(1, 2020)]
    assert r["roe"] == 20 / 125 and r["gp_assets"] == 60 / 250
    assert abs(r["sales_growth"] - 0.5) < 1e-12 and abs(r["asset_growth"] - 0.25) < 1e-12
    assert np.isnan(f.loc[(1, 2019), "sales_growth"])


def test_point_in_time_availability():
    f = annual_features(_raw())
    idx = pd.bdate_range("2021-01-04", "2021-06-30")
    close = pd.DataFrame({"AAA": 50.0}, index=idx)
    dates = [pd.Timestamp("2021-03-31"), pd.Timestamp("2021-04-30")]
    out = build_fundamentals(close, dates, {"AAA": 1}, f)
    # 3월 말에는 2020년 실적이 아직 공개 전 → 2019년 실적 사용
    assert out.loc[(dates[0], "AAA"), "roe"] == 10 / 100
    assert out.loc[(dates[1], "AAA"), "roe"] == 20 / 125
    assert out.loc[(dates[1], "AAA"), "earnings_yield"] == 20 / (10 * 50)
