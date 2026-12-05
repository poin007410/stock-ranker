import json

import numpy as np
import pandas as pd

from stock_ranker.demo import make_market
from stock_ranker.site import build_site_data, detect_events

KW = dict(top_n=10)


def _md(**kw):
    return make_market(n_tickers=40, n_days=1300, end="2026-12-04", **kw)


def test_writes_three_files_with_expected_shape(tmp_path):
    md = _md(with_fundamentals=True)
    build_site_data(md, tmp_path, **KW)
    latest = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    hist = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    ranks = json.loads((tmp_path / "ranks.json").read_text(encoding="utf-8"))
    assert latest["asof"] == "2026-12-04" and latest["market"] == "KR"
    assert len(latest["picks"]) == 10 and len(latest["stocks"]) == 40
    first = latest["stocks"][latest["picks"][0]]
    assert first["rank"] == 1 and first["pct"] == 1.0 and first["reasons"]
    assert set(latest["summaries"]) == {"점수표", "머신러닝"}
    assert len(latest["equity"]["dates"]) == len(latest["equity"]["시장 평균"])
    assert len(hist["dates"]) == 260 and hist["dates"][-1] == "2026-12-04"
    assert len(hist["close"][latest["picks"][0]]) == 260
    assert len(hist["market"]) == 260 and abs(hist["market"][0] - 1.0) < 1e-9
    assert list(ranks) == ["2026-12-04"] and len(ranks["2026-12-04"]) == 40


def test_json_has_no_nan(tmp_path):
    md = _md()
    md.close.iloc[:1200, 0] = np.nan  # 최근 상장 종목
    build_site_data(md, tmp_path, **KW)
    for f in ("latest.json", "history.json"):
        txt = (tmp_path / f).read_text(encoding="utf-8")
        json.loads(txt)
        assert "NaN" not in txt and "Infinity" not in txt


def test_ranks_accumulate_and_cap(tmp_path):
    md = _md()
    old = {f"2025-01-{d:02d}": {"000001": 0.5} for d in range(1, 30)}
    (tmp_path / "ranks.json").write_text(json.dumps(old), encoding="utf-8")
    build_site_data(md, tmp_path, max_rank_days=20, **KW)
    ranks = json.loads((tmp_path / "ranks.json").read_text(encoding="utf-8"))
    assert len(ranks) == 20 and max(ranks) == "2026-12-04"


def test_detect_events():
    idx = pd.bdate_range(end="2026-12-04", periods=300)
    close = pd.DataFrame({"A": np.linspace(100, 90, 300)}, index=idx)
    close.iloc[-1, 0] = 120          # 신고가 + 급등
    close.iloc[-50, 0] = close.iloc[-51, 0] * 0.9  # 급락
    value = pd.DataFrame({"A": 1000.0}, index=idx)
    value.iloc[-1, 0] = 5000         # 거래대금 급증
    ev = detect_events(close, value, idx[-260:])
    codes = {(d, c) for d, c, _ in ev["A"]}
    last = idx[-1].strftime("%Y-%m-%d")
    assert (last, "high52") in codes and (last, "jump") in codes and (last, "volume") in codes
    assert (idx[-50].strftime("%Y-%m-%d"), "drop") in codes


def test_unranked_ticker_still_tracked(tmp_path):
    md = _md()
    md.universe = list(md.close.columns[:30])  # 10종목은 순위 대상 밖
    build_site_data(md, tmp_path, **KW)
    latest = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    hist = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    out = md.close.columns[35]
    assert out not in latest["stocks"] and out in hist["close"] and hist["names"][out]
