import numpy as np
import pandas as pd

from stock_ranker.core import backtest as bt
from stock_ranker.core.features import build_dataset
from stock_ranker.core.models import FactorModel, LGBModel
from tests.synth import make_market


def _ds(**kw):
    return build_dataset(make_market(**kw))


def test_models_find_signal_in_synthetic_market():
    ds = _ds(n_tickers=120, n_days=2200, signal=3.0, seed=1)
    for factory in (FactorModel, LGBModel):
        res = bt.walk_forward(ds, factory, cost=0.003, top_n=20)
        s = bt.summarize(res)
        assert s["ic_mean"] > 0.02, (factory.name, s)


def test_no_lookahead_training_dates():
    ds = _ds(n_tickers=40, n_days=1500)
    seen = []

    class Spy(FactorModel):
        def fit(self, train):
            seen.append(train["label_end"].max())
            return super().fit(train)

    res = bt.walk_forward(ds, Spy, cost=0.0, top_n=10, retrain_every=1)
    assert len(seen) == len(res)
    for max_end, d in zip(seen, res["date"]):
        assert max_end <= d


def test_small_universe_picks_what_it_can():
    ds = _ds(n_tickers=8, n_days=1300)
    res = bt.walk_forward(ds, FactorModel, cost=0.0, top_n=20)
    assert (res["n_picks"] == 8).all()


def test_turnover_cost_applied():
    ds = _ds(n_tickers=40, n_days=1300)
    a = bt.walk_forward(ds, FactorModel, cost=0.0, top_n=10)
    b = bt.walk_forward(ds, FactorModel, cost=0.01, top_n=10)
    assert np.allclose(a["net_ret"] - b["net_ret"], 0.01 * a["turnover"])
    assert a["turnover"].iloc[0] == 1.0


def test_winner_fallback_when_no_positive_ic():
    s = {"점수표": {"ic_mean": -0.01, "ann_excess": 0.05},
         "머신러닝": {"ic_mean": -0.02, "ann_excess": 0.10}}
    name, warn = bt.pick_winner(s)
    assert name == "점수표" and warn


def test_winner_by_ic():
    s = {"점수표": {"ic_mean": 0.04, "ic_t": 2.5, "ann_excess": 0.03},
         "머신러닝": {"ic_mean": 0.03, "ic_t": 2.0, "ann_excess": 0.30}}
    assert bt.pick_winner(s) == ("점수표", None)


def test_medium_t_soft_warning():
    name, warn = bt.pick_winner({"가치+수익성": {"ic_mean": 0.016, "ic_t": 1.3}})
    assert name == "가치+수익성" and "약한 예측력" in warn


def test_low_t_warns():
    s = {"점수표": {"ic_mean": 0.0105, "ic_t": 0.5}, "머신러닝": {"ic_mean": -0.01, "ic_t": -0.3}}
    name, warn = bt.pick_winner(s)
    assert name == "점수표" and "우연" in warn


def test_weak_ic_warns():
    s = {"점수표": {"ic_mean": 0.003, "ann_excess": -0.1},
         "머신러닝": {"ic_mean": 0.007, "ann_excess": 0.39}}
    name, warn = bt.pick_winner(s)
    assert name == "머신러닝" and "약하게" in warn


def test_current_picks_latest_date_with_reasons():
    md = make_market(n_tickers=40, n_days=1300)
    ds = build_dataset(md)
    picks = bt.current_picks(ds, FactorModel, md.names, top_n=5)
    assert len(picks) == 5
    assert picks["date"].iloc[0] == md.close.index[-1]
    assert picks["score"].is_monotonic_decreasing
    assert picks["reasons"].str.len().min() > 0


def test_pure_noise_market_shows_no_fake_skill():
    """신호가 없는 시장에서 성과가 나오면 미래 정보가 섞였다는 뜻."""
    ds = _ds(n_tickers=120, n_days=2200, signal=0.0, seed=3)
    for factory in (FactorModel, LGBModel):
        s = bt.summarize(bt.walk_forward(ds, factory, cost=0.0, top_n=20))
        assert abs(s["ic_mean"]) < 0.03, (factory.name, s)


def test_weekly_training_rows_but_monthly_evaluation():
    md = make_market(n_tickers=40, n_days=1300)
    ds_m = build_dataset(md)
    ds_w = build_dataset(md, train_freq="W")
    assert len(ds_w) > 3 * len(ds_m)
    a = bt.walk_forward(ds_m, FactorModel, cost=0.0, top_n=10)
    b = bt.walk_forward(ds_w, FactorModel, cost=0.0, top_n=10)
    assert list(a["date"]) == list(b["date"])


def test_ranker_finds_signal():
    from stock_ranker.core.models import LGBRankModel
    ds = build_dataset(make_market(n_tickers=120, n_days=2200, signal=3.0, seed=1))
    s = bt.summarize(bt.walk_forward(ds, LGBRankModel, cost=0.003, top_n=20))
    assert s["ic_mean"] > 0.02


def test_sector_neutral_ranks():
    md = make_market(n_tickers=20, n_days=600)
    md.sectors = {t: ("A" if i < 10 else "B") for i, t in enumerate(md.close.columns)}
    md.close.iloc[:, 10:] *= np.linspace(1, 3, len(md.close))[:, None]  # B 업종 전체가 강하게 상승
    ds = build_dataset(md, neutralize=True)
    last = ds.loc[ds.index.get_level_values(0).max()]
    a = last.loc[md.close.columns[:10], "r_ret_6m"]
    assert a.max() == 1.0  # A 업종 안에서도 1등이 1.0
