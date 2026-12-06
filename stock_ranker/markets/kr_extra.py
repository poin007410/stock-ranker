"""국내 추가 데이터: 업종(네이버 업종 코드), 외국인·기관 순매수(네이버).

수급 데이터는 종목당 60일씩 거슬러 받아야 해서 처음에는 오래 걸린다.
그래서 받은 결과를 cache/kr_flow.csv.gz 에 저장해 두고, 다음부터는 최근 것만 추가한다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .common import fetch_many

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
INTEGRATION = "https://m.stock.naver.com/api/stock/{code}/integration"
TREND = "https://m.stock.naver.com/api/stock/{code}/trend?pageSize=60{extra}"
CACHE = Path(__file__).resolve().parents[2] / "cache" / "kr_flow.csv.gz"


def _num(x):
    try:
        return float(str(x).replace(",", "").replace("+", "").replace("%", ""))
    except (TypeError, ValueError):
        return np.nan


def fetch_sectors(codes: list[str]) -> dict[str, str]:
    import requests

    def one(code):
        j = requests.get(INTEGRATION.format(code=code), headers=UA, timeout=10).json()
        ind = j.get("industryCode")
        return pd.DataFrame({"s": [str(ind)]}) if ind else None

    got, _ = fetch_many(codes, one, workers=6, label="업종")
    return {c: df["s"].iloc[0] for c, df in got.items()}


def parse_trend(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame([{
        "date": pd.Timestamp(r["bizdate"]),
        "frgn": _num(r.get("foreignerPureBuyQuant")),
        "organ": _num(r.get("organPureBuyQuant")),
        "hold": _num(r.get("foreignerHoldRatio")),
    } for r in rows if r.get("bizdate")])
    return df


def fetch_flow(code: str, since: pd.Timestamp) -> pd.DataFrame | None:
    """since 이후의 일별 외국인·기관 순매수(주식 수), 외국인 보유율(%)."""
    import requests
    s = requests.Session()
    parts, extra = [], ""
    for _ in range(80):  # 최대 약 19년
        rows = s.get(TREND.format(code=code, extra=extra), headers=UA, timeout=10).json()
        if not isinstance(rows, list) or not rows:
            break
        df = parse_trend(rows)
        parts.append(df)
        oldest = df["date"].min()
        if oldest <= since:
            break
        extra = f"&bizdate={(oldest - pd.Timedelta(days=1)):%Y%m%d}"
    if not parts:
        return None
    out = pd.concat(parts).drop_duplicates("date")
    return out[out["date"] >= since].assign(code=code)


def load_flows(codes: list[str], start: pd.Timestamp) -> pd.DataFrame:
    """캐시 + 부족한 부분만 새로 받기. 열: date, code, frgn, organ, hold."""
    cache = pd.read_csv(CACHE, dtype={"code": str}, parse_dates=["date"]) if CACHE.exists() else \
        pd.DataFrame(columns=["date", "code", "frgn", "organ", "hold"])
    last = cache.groupby("code")["date"].max() if len(cache) else pd.Series(dtype="datetime64[ns]")
    first = cache.groupby("code")["date"].min() if len(cache) else pd.Series(dtype="datetime64[ns]")
    todo_full = [c for c in codes if c not in last.index or first[c] > start + pd.Timedelta(days=10)]
    todo_recent = [c for c in codes if c not in todo_full]
    print(f"[국내] 수급: 전체 {len(todo_full)}종목, 최근만 {len(todo_recent)}종목 받는 중...", flush=True)
    new = []
    if todo_full:
        got, _ = fetch_many(todo_full, lambda c: fetch_flow(c, start), workers=6, label="수급(전체)")
        new += list(got.values())
    if todo_recent:
        got, _ = fetch_many(todo_recent, lambda c: fetch_flow(c, last[c] - pd.Timedelta(days=7)),
                            workers=6, label="수급(최근)")
        new += list(got.values())
    allf = pd.concat([cache] + new, ignore_index=True) if new else cache
    allf["date"] = pd.to_datetime(allf["date"])
    allf = allf.drop_duplicates(["code", "date"], keep="last").sort_values(["code", "date"])
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    allf.to_csv(CACHE, index=False, compression="gzip")
    return allf[allf["code"].isin(codes)]


def flow_features(flows: pd.DataFrame, close: pd.DataFrame, value: pd.DataFrame,
                  dates: list[pd.Timestamp]) -> pd.DataFrame:
    """각 날짜의 수급 지표. 인덱스 (date, ticker).
    - frgn_flow_20 / organ_flow_20: 최근 20거래일 순매수 주식 수 ÷ 같은 기간 거래량
    - frgn_hold_chg_60: 외국인 보유율 60거래일 변화(%p)"""
    idx = close.index
    piv = {k: flows.pivot_table(index="date", columns="code", values=k).reindex(idx)
           for k in ("frgn", "organ", "hold")}
    vol = (value / close).reindex(idx)
    v20 = vol.rolling(20, min_periods=15).sum()
    f20 = piv["frgn"].rolling(20, min_periods=15).sum() / v20.reindex(columns=piv["frgn"].columns)
    o20 = piv["organ"].rolling(20, min_periods=15).sum() / v20.reindex(columns=piv["organ"].columns)
    hold = piv["hold"].ffill(limit=5)
    h60 = hold - hold.shift(60)
    frames = []
    for d in dates:
        if d not in idx:
            continue
        frames.append(pd.DataFrame({"frgn_flow_20": f20.loc[d], "organ_flow_20": o20.loc[d],
                                    "frgn_hold_chg_60": h60.loc[d]}).assign(date=d))
    out = pd.concat(frames).rename_axis("ticker").reset_index().set_index(["date", "ticker"]).sort_index()
    return out.replace([np.inf, -np.inf], np.nan)
