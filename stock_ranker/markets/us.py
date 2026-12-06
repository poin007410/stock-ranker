"""미국(S&P 500) 데이터: 야후 파이낸스(yfinance)."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from ..core.data import MarketData

COST = 0.001
GITHUB_SP500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
# 날짜별 실제 S&P 500 구성 종목 기록 (공개 데이터셋, github.com/fja05680/sp500)
SP500_HISTORY = ("https://raw.githubusercontent.com/fja05680/sp500/master/"
                 "S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv")


def normalize_symbol(s: str) -> str:
    return str(s).strip().upper().replace(".", "-")  # BRK.B -> BRK-B (야후 표기)


def sp500_list() -> pd.DataFrame:
    """종목코드(Symbol), 이름(Name), 업종(Sector). 위키백과 → 실패 시 GitHub 사본."""
    try:
        import FinanceDataReader as fdr
        df = fdr.StockListing("S&P500").rename(columns={"Security": "Name", "GICS Sector": "Sector"})
    except Exception:
        df = pd.read_csv(GITHUB_SP500).rename(columns={"Security": "Name", "GICS Sector": "Sector"})
    if "Sector" not in df:
        df["Sector"] = None
    df = df[["Symbol", "Name", "Sector"]].copy()
    df["Symbol"] = df["Symbol"].map(normalize_symbol)
    return df.drop_duplicates("Symbol")


def parse_history(df: pd.DataFrame, start: pd.Timestamp) -> dict[pd.Timestamp, list[str]]:
    """구성 종목 기록 → {변경 날짜: [종목...]}. start 이전 마지막 기록부터."""
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date")
    first = df[df["date"] <= start]
    keep = df[df["date"] > start]
    if len(first):
        keep = pd.concat([first.tail(1), keep])
    return {d: sorted({normalize_symbol(t) for t in str(ts).split(",") if t.strip()})
            for d, ts in zip(keep["date"], keep["tickers"])}


def _download(tickers: list[str], start: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    import yfinance as yf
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
    close = close.loc[:, ~close.columns.duplicated()]
    close = close.loc[:, close.notna().sum() > 0]
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    vol = pd.concat(vols, axis=1)
    vol.index = pd.DatetimeIndex(vol.index).tz_localize(None)
    vol = vol.loc[:, ~vol.columns.duplicated()].reindex_like(close)
    return close, vol


def load_pit(years: int = 10) -> MarketData:
    """각 시점의 실제 S&P 500 구성 종목으로 검증 (생존 편향 감소)."""
    print("[미국] S&P 500 과거 구성 종목 기록 받는 중...")
    start = pd.Timestamp(date.today() - timedelta(days=365 * years + 400))
    hist = parse_history(pd.read_csv(SP500_HISTORY), start)
    lst = sp500_list()
    tickers = sorted(set().union(*hist.values()))
    close, vol = _download(tickers, start.date().isoformat())
    names = {t: t for t in close.columns}
    names.update(dict(zip(lst["Symbol"], lst["Name"])))
    sectors = {t: s for t, s in zip(lst["Symbol"], lst["Sector"]) if isinstance(s, str)}
    failed = len(set(tickers) - set(close.columns))
    return MarketData(
        market="US", close=close, value=close * vol, names=names,
        universe={d: [t for t in ts if t in close.columns] for d, ts in hist.items()},
        cost=COST, failed=0, sectors=sectors,  # 받지 못한 종목 수는 아래 설명에 이미 포함
        notes=[
            "각 시점에 실제로 S&P 500에 들어 있던 종목으로 검증했습니다. "
            f"구성 종목 기록은 공개 데이터셋 기준이며 {max(hist):%Y년 %m월 %d일}까지 반영돼 있어, 그 뒤의 편입·편출은 빠져 있을 수 있습니다.",
            f"이미 상장폐지돼 주가를 받을 수 없는 종목 {failed}개는 빠져 있어, 과거 성과가 약간 좋게 나올 수 있습니다.",
        ],
    )


def load(years: int = 10, pit: bool = False) -> MarketData:
    if pit:
        return load_pit(years)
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
