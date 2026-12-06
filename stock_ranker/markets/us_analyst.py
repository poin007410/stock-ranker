"""미국 애널리스트 의견 변경 기록(야후)으로 '전망 변화' 지표 만들기.

각 날짜에는 그날까지 나온 의견 변경만 쓴다. 받은 기록은 cache/us_analyst.csv.gz 에 저장.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .common import fetch_many

CACHE = Path(__file__).resolve().parents[2] / "cache" / "us_analyst.csv.gz"
UP = {"up"}
DOWN = {"down"}


def fetch_one(ticker: str) -> pd.DataFrame | None:
    import yfinance as yf
    df = yf.Ticker(ticker).upgrades_downgrades
    if df is None or df.empty:
        return None
    df = df.reset_index()
    out = pd.DataFrame({
        "ticker": ticker,
        "date": pd.to_datetime(df["GradeDate"]).dt.tz_localize(None).dt.normalize(),
        "firm": df.get("Firm"),
        "action": df.get("Action"),
        "pt_action": df.get("priceTargetAction"),
        "pt": pd.to_numeric(df.get("currentPriceTarget"), errors="coerce"),
        "pt_prior": pd.to_numeric(df.get("priorPriceTarget"), errors="coerce"),
    })
    return out


def load_history(tickers: list[str], refresh_days: int = 7) -> pd.DataFrame:
    """캐시를 쓰되, 오래된 경우 전체를 다시 받는다 (야후는 종목별 전체 기록을 한 번에 준다)."""
    if CACHE.exists():
        cache = pd.read_csv(CACHE, parse_dates=["date"])
        age = (pd.Timestamp.today() - pd.Timestamp(CACHE.stat().st_mtime, unit="s")).days
        have = set(cache["ticker"].unique())
        todo = [t for t in tickers if t not in have] if age < refresh_days else list(tickers)
    else:
        cache, todo = pd.DataFrame(), list(tickers)
    print(f"[미국] 애널리스트 기록 {len(todo)}종목 받는 중...", flush=True)
    got, _ = fetch_many(todo, fetch_one, workers=4, label="애널리스트")
    parts = ([cache[~cache["ticker"].isin(todo)]] if len(cache) else []) + list(got.values())
    allh = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    allh.to_csv(CACHE, index=False, compression="gzip")
    return allh


def analyst_features(hist: pd.DataFrame, dates: list[pd.Timestamp], window: int = 60) -> pd.DataFrame:
    """각 날짜 기준 최근 window일 동안의 의견 변화. 인덱스 (date, ticker).
    - ana_net: (상향 - 하향) ÷ 전체 변경 수. 의견 상향/하향과 목표주가 상향/하향을 모두 셈
    - ana_pt_chg: 목표주가 변경 폭의 평균 (새 목표 ÷ 이전 목표 - 1)
    - ana_cnt: 변경 건수 (log)"""
    h = hist.copy()
    act = h["action"].astype(str).str.lower()
    pta = h["pt_action"].astype(str).str.lower()
    h["up"] = act.isin(UP).astype(int) + pta.eq("raises").astype(int)
    h["down"] = act.isin(DOWN).astype(int) + pta.eq("lowers").astype(int)
    ok = (h["pt_prior"] > 0) & (h["pt"] > 0)
    h["chg"] = np.where(ok, h["pt"] / h["pt_prior"].where(ok) - 1, np.nan)
    h = h.sort_values("date")
    frames = []
    for d in dates:
        w = h[(h["date"] <= d) & (h["date"] > d - pd.Timedelta(days=window))]
        if w.empty:
            continue
        g = w.groupby("ticker")
        up, dn, n = g["up"].sum(), g["down"].sum(), g.size()
        frames.append(pd.DataFrame({
            "ana_net": (up - dn) / (up + dn).replace(0, np.nan),
            "ana_pt_chg": g["chg"].mean(),
            "ana_cnt": np.log1p(n),
        }).assign(date=d))
    out = pd.concat(frames).rename_axis("ticker").reset_index().set_index(["date", "ticker"]).sort_index()
    return out.replace([np.inf, -np.inf], np.nan)
