"""체험용 가짜 시장 (인터넷 없이 프로그램이 어떻게 동작하는지 보기 위한 데이터).
종목마다 숨은 기대수익률(drift)이 천천히 바뀌어서, 모멘텀·가치 지표가 미래 수익률을 어느 정도 예측하도록 설계."""
import numpy as np
import pandas as pd

from stock_ranker.core.data import MarketData


def make_market(n_tickers=80, n_days=2000, seed=0, with_fundamentals=False,
                signal=1.0, market="KR", end=None) -> MarketData:
    rng = np.random.default_rng(seed)
    dates = (pd.bdate_range(end=end, periods=n_days) if end is not None
             else pd.bdate_range("2017-01-02", periods=n_days))
    tickers = [f"{i:06d}" for i in range(n_tickers)]
    # drift: AR(1)로 천천히 변함 (연 ±20% 수준)
    drift = np.zeros((n_days, n_tickers))
    d = rng.normal(0, 0.2, n_tickers)
    for t in range(n_days):
        d = 0.998 * d + rng.normal(0, 0.2 * np.sqrt(1 - 0.998 ** 2), n_tickers)
        drift[t] = d
    daily = signal * drift / 252 + rng.normal(0, 0.02, (n_days, n_tickers))
    close = pd.DataFrame(100 * np.exp(np.cumsum(daily, axis=0)), index=dates, columns=tickers)
    volume = pd.DataFrame(rng.lognormal(10, 0.5, (n_days, n_tickers)), index=dates, columns=tickers)
    md = MarketData(
        market=market, close=close, value=close * volume,
        names={t: f"종목{t[-3:]}" for t in tickers}, universe=list(tickers), cost=0.003,
    )
    if with_fundamentals:
        me = close.index.to_series().groupby(close.index.to_period("M")).max().values
        rows = []
        for dt in me:
            i = close.index.get_loc(dt)
            for j, t in enumerate(tickers):
                rows.append((dt, t, drift[i, j] + rng.normal(0, 0.2), rng.normal(), rng.random() * 0.05,
                             rng.normal(25, 1)))
        md.fundamentals = pd.DataFrame(
            rows, columns=["date", "ticker", "earnings_yield", "book_yield", "div_yield", "log_mcap"]
        ).set_index(["date", "ticker"])
    return md
