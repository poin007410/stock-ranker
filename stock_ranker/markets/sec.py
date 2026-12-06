"""미국 실적 지표: SEC 공시(XBRL frames API)로 시점별 재무 지표 만들기.

미래 정보가 섞이지 않게, 연간 실적(Y년)은 다음 해 4월 10일부터 쓸 수 있다고 본다
(대부분의 미국 기업은 연말 결산 후 60~90일 안에 연간 보고서를 낸다).
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

HEADERS = {"User-Agent": "stock-ranker research poin007410@users.noreply.github.com"}
FRAME_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/{unit}/{period}.json"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
AVAILABLE_LAG = pd.DateOffset(months=3, days=10)  # 연말 → 다음 해 4월 10일

DURATION = {  # 1년 동안의 값 (CY연도)
    "ni": ["NetIncomeLoss"],
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    "gp": ["GrossProfit"],
    "op": ["OperatingIncomeLoss"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
INSTANT = {  # 연말 시점의 값 (CY연도Q4I)
    "assets": ["Assets"],
    "equity": ["StockholdersEquity"],
}


def _get(session, url):
    for attempt in range(3):
        r = session.get(url, headers=HEADERS, timeout=30)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return None
        time.sleep(1 + attempt)
    return None


def fetch_annual(years: list[int], session=None) -> pd.DataFrame:
    """(cik, year) → 각 항목 값. 여러 개념 중 먼저 있는 값을 쓴다."""
    import requests
    s = session or requests.Session()
    rows: dict[tuple[int, int], dict] = {}
    for y in years:
        for key, concepts in list(DURATION.items()) + list(INSTANT.items()):
            unit = "shares" if key == "shares" else "USD"
            period = f"CY{y}" if key in DURATION else f"CY{y}Q4I"
            for concept in concepts:
                j = _get(s, FRAME_URL.format(concept=concept, unit=unit, period=period))
                time.sleep(0.12)  # SEC 요청 제한(초당 10회) 지키기
                for d in (j or {}).get("data", []):
                    r = rows.setdefault((int(d["cik"]), y), {})
                    r.setdefault(key, d["val"])
        print(f"  SEC {y}년 완료", flush=True)
    df = pd.DataFrame.from_dict(rows, orient="index")
    df.index = pd.MultiIndex.from_tuples(df.index, names=["cik", "year"])
    return df


def ticker_to_cik(session=None) -> dict[str, int]:
    import requests
    s = session or requests.Session()
    j = _get(s, TICKERS_URL) or {}
    return {str(v["ticker"]).upper().replace(".", "-"): int(v["cik_str"]) for v in j.values()}


def annual_features(raw: pd.DataFrame) -> pd.DataFrame:
    """연도별 지표 (가격과 무관한 것). 인덱스 (cik, year)."""
    raw = raw.sort_index().copy()
    for col in ("ni", "rev", "gp", "op", "shares", "assets", "equity"):
        if col not in raw:
            raw[col] = np.nan
    prev = raw.groupby(level=0).shift(1)
    out = pd.DataFrame(index=raw.index)
    eq = raw["equity"]
    out["roe"] = raw["ni"] / eq.where(eq > 0)
    out["gp_assets"] = raw["gp"] / raw["assets"]
    out["op_margin"] = raw["op"] / raw["rev"].where(raw["rev"] > 0)
    out["sales_growth"] = raw["rev"] / prev["rev"].where(prev["rev"] > 0) - 1
    out["asset_growth"] = raw["assets"] / prev["assets"].where(prev["assets"] > 0) - 1
    out["debt_ratio"] = (raw["assets"] - eq) / raw["assets"]
    out["ni"], out["equity"], out["shares"] = raw["ni"], eq, raw["shares"]
    return out.replace([np.inf, -np.inf], np.nan)


def build_fundamentals(close: pd.DataFrame, dates: list[pd.Timestamp], cik_map: dict[str, int],
                       annual: pd.DataFrame) -> pd.DataFrame:
    """각 날짜에 그때 공개돼 있던 가장 최근 연간 실적으로 지표를 만든다. 인덱스 (date, ticker)."""
    tick = pd.Series({t: cik_map[t] for t in close.columns if t in cik_map})
    years = sorted(annual.index.get_level_values(1).unique())
    cf = close.ffill()
    frames = []
    for d in dates:
        usable = [y for y in years if pd.Timestamp(f"{y}-12-31") + AVAILABLE_LAG <= d]
        if not usable or tick.empty:
            continue
        a = annual.xs(usable[-1], level=1)
        sub = a.reindex(tick.values)
        sub.index = tick.index
        px = cf.loc[:d].iloc[-1].reindex(tick.index)
        mcap = (sub["shares"] * px).where(sub["shares"] > 0)
        df = sub[["roe", "gp_assets", "op_margin", "sales_growth", "asset_growth", "debt_ratio"]].copy()
        df["earnings_yield"] = sub["ni"] / mcap
        df["book_yield"] = sub["equity"] / mcap
        df["date"] = d
        frames.append(df.rename_axis("ticker").reset_index())
    out = pd.concat(frames, ignore_index=True).set_index(["date", "ticker"]).sort_index()
    return out.replace([np.inf, -np.inf], np.nan)
