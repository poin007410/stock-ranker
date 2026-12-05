"""미국(S&P 500) 데이터: 야후 파이낸스(yfinance)."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from ..core.data import MarketData

COST = 0.001
GITHUB_SP500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def normalize_symbol(s: str) -> str:
    return str(s).strip().upper().replace(".", "-")  # BRK.B -> BRK-B (야후 표기)


def sp500_list() -> pd.DataFrame:
    """종목코드(Symbol)와 이름(Name). 위키백과 → 실패 시 GitHub 사본."""
    try:
        import FinanceDataReader as fdr
        df = fdr.StockListing("S&P500")
        df = df.rename(columns={"Security": "Name"})[["Symbol", "Name"]]
    except Exception:
        df = pd.read_csv(GITHUB_SP500).rename(columns={"Security": "Name"})[["Symbol", "Name"]]
    df["Symbol"] = df["Symbol"].map(normalize_symbol)
    return df.drop_duplicates("Symbol")


def load(years: int = 10) -> MarketData:
    import yfinance as yf
    print("[미국] S&P 500 종목 목록 받는 중...")
    lst = sp500_list()
    tickers = lst["Symbol"].tolist()
    start = (date.today() - timedelta(days=365 * years + 400)).isoformat()
    closes, vols = [], []
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        print(f"[미국] 주가 받는 중 {i + len(chunk)}/{len(tickers)} (야후)...", flush=True)
        df = yf.download(chunk, start=start, auto_adjust=True, progress=False, threads=True,
                         group_by="column")
        if df is None or df.empty:
            continue
        closes.append(df["Close"])
        vols.append(df["Volume"])
    close = pd.concat(closes, axis=1).sort_index()
    close = close.loc[:, close.notna().sum() > 0]
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    vol = pd.concat(vols, axis=1)
    vol.index = pd.DatetimeIndex(vol.index).tz_localize(None)
    vol = vol.loc[:, ~vol.columns.duplicated()].reindex_like(close)
    failed = len(set(tickers) - set(close.columns))
    return MarketData(
        market="US", close=close, value=close * vol, names=dict(zip(lst["Symbol"], lst["Name"])),
        universe=[t for t in tickers if t in close.columns], cost=COST, failed=failed,
        dynamic_top=350,
        notes=[
            "미국은 과거 시점의 재무지표(PER 등)를 무료로 정확히 구할 수 없어 주가·거래량 지표만 사용했습니다.",
            "현재 S&P 500 종목으로 과거를 검증했기 때문에, 그동안 지수에서 빠진 종목은 제외되어 있습니다. "
            "이 때문에 과거 성과가 실제보다 좋게 나올 수 있습니다(생존 편향). "
            "이를 줄이려고 각 시점에 그 당시 거래대금 상위 350종목만 대상으로 삼았습니다.",
        ],
    )
