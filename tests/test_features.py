import numpy as np
import pandas as pd

from stock_ranker.core.features import H, build_dataset, rebalance_dates, PRICE_FEATURES
from tests.synth import make_market


def test_rebalance_dates_are_month_ends_plus_last():
    md = make_market(n_tickers=5, n_days=300)
    ds = rebalance_dates(md.close.index)
    assert ds[-1] == md.close.index[-1]
    assert all(d.month != n.month for d, n in zip(ds[:-2], ds[1:-1]))


def test_label_is_forward_excess_return():
    md = make_market(n_tickers=10, n_days=600)
    ds = build_dataset(md)
    date = ds.index.get_level_values(0).unique()[15]
    i = md.close.index.get_loc(date)
    fwd = md.close.iloc[i + H] / md.close.iloc[i] - 1
    row = ds.loc[date]
    assert np.allclose(row["fwd_ret"].values, fwd[row.index].values)
    assert abs(row["fwd_excess"].mean()) < 1e-12
    assert row["label_end"].iloc[0] == md.close.index[i + H]
    assert row["label_top"].sum() == 2  # 10종목 상위 20%


def test_ranks_between_0_and_1_and_last_date_unlabeled():
    md = make_market(n_tickers=20, n_days=600)
    ds = build_dataset(md)
    r = ds[[f"r_{f}" for f in PRICE_FEATURES]]
    assert (r.min().min() >= 0) and (r.max().max() <= 1)
    last = ds.loc[md.close.index[-1]]
    assert last["fwd_ret"].isna().all() and last["label_end"].isna().all()


def test_short_history_ticker_does_not_crash():
    md = make_market(n_tickers=10, n_days=600)
    md.close.iloc[:550, 0] = np.nan  # 최근 상장 종목
    ds = build_dataset(md)
    last = ds.loc[md.close.index[-1]]
    assert md.close.columns[0] in last.index
    assert pd.isna(last.loc[md.close.columns[0], "r_mom_12_1"])


def test_fundamentals_merged():
    md = make_market(n_tickers=10, n_days=600, with_fundamentals=True)
    ds = build_dataset(md)
    assert "r_earnings_yield" in ds.columns
    assert ds["r_earnings_yield"].notna().mean() > 0.8


def test_dynamic_universe_uses_then_liquidity():
    md = make_market(n_tickers=30, n_days=600)
    md.value.iloc[:, :10] *= 100       # 앞의 10종목이 거래대금 최상위
    md.dynamic_top = 10
    ds = build_dataset(md)
    d = ds.index.get_level_values(0).unique()[-1]
    assert set(ds.loc[d].index) == set(md.close.columns[:10])
