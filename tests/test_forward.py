import numpy as np
import pandas as pd

from stock_ranker.forward import evaluate, sentiment


def test_sentiment():
    assert sentiment(["삼성전자 사상 최대 실적, 주가 급등"], "ko")[1] == 1.0
    assert sentiment(["Apple shares plunge after earnings miss"], "en")[1] == -1.0
    assert sentiment([], "en") == (0, 0.0)


def test_evaluate_finds_planted_signal():
    rng = np.random.default_rng(0)
    dates = [str(d.date()) for d in pd.bdate_range("2026-01-01", periods=80)]
    tick = [f"T{i}" for i in range(40)]
    good = rng.normal(size=40)                     # 신호: 클수록 이후 더 오름
    close = {t: list(100 * np.cumprod(1 + 0.002 * good[j] + rng.normal(0, 0.003, 80))) for j, t in enumerate(tick)}
    rows = []
    for d in dates[:40]:
        for j, t in enumerate(tick):
            i = dates.index(d)
            rows.append({"date": d, "ticker": t, "close": close[t][i], "rank_pct": rng.random(),
                         "target": close[t][i] * 1.1, "rec": 3, "news_score": good[j], "news_n": 1,
                         "recorded_at": d})
    rep = evaluate(pd.DataFrame(rows), {"dates": dates, "close": close})
    assert rep["evaluable_days"] == 40
    assert rep["signals"]["news_score"]["ic_mean"] > 0.5
    assert abs(rep["signals"]["rank_pct"]["ic_mean"]) < 0.2
