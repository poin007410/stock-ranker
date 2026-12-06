import numpy as np
import pandas as pd

from stock_ranker.markets.kr_extra import flow_features, parse_trend


def test_parse_trend():
    df = parse_trend([{"bizdate": "20261204", "foreignerPureBuyQuant": "-1,445,033",
                       "organPureBuyQuant": "+1,871,819", "foreignerHoldRatio": "46.03%"}])
    r = df.iloc[0]
    assert r["frgn"] == -1445033 and r["organ"] == 1871819 and r["hold"] == 46.03


def test_flow_features():
    idx = pd.bdate_range(end="2026-12-04", periods=100)
    close = pd.DataFrame({"A": 100.0}, index=idx)
    value = close * 1000  # 하루 거래량 1000주
    flows = pd.DataFrame({"date": idx, "code": "A", "frgn": 100.0, "organ": -50.0,
                          "hold": np.linspace(10, 20, 100)})
    out = flow_features(flows, close, value, [idx[-1]])
    r = out.loc[(idx[-1], "A")]
    assert abs(r["frgn_flow_20"] - 0.1) < 1e-12 and abs(r["organ_flow_20"] + 0.05) < 1e-12
    assert abs(r["frgn_hold_chg_60"] - 60 * 10 / 99) < 1e-9
