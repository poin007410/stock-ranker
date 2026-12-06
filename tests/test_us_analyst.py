import numpy as np
import pandas as pd

from stock_ranker.markets.us_analyst import analyst_features


def test_analyst_features_point_in_time():
    hist = pd.DataFrame({
        "ticker": ["A", "A", "A", "B"],
        "date": pd.to_datetime(["2026-01-05", "2026-02-01", "2026-03-20", "2026-02-10"]),
        "action": ["up", "main", "down", "main"],
        "pt_action": ["Raises", "Raises", "Lowers", "Lowers"],
        "pt": [120.0, 130.0, 110.0, 45.0],
        "pt_prior": [100.0, 120.0, 130.0, 50.0],
    })
    d = pd.Timestamp("2026-02-28")
    out = analyst_features(hist, [d])
    a = out.loc[(d, "A")]
    assert a["ana_net"] == 1.0                     # 3월 하향은 아직 미래 → 제외
    assert abs(a["ana_pt_chg"] - np.mean([0.2, 130 / 120 - 1])) < 1e-12
    assert out.loc[(d, "B"), "ana_net"] == -1.0
