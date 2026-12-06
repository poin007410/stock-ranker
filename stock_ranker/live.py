"""실시간(에 가까운) 가격 받기. 추천 순위는 건드리지 않고 가격만 새로 받는다.

- 국내: 네이버 실시간 시세 API (장중에는 거의 실시간)
- 미국: 야후 1분봉 (장전·장후 거래 포함, 보통 수 분 이내 지연 없음~짧은 지연)
결과: {종목: {"price", "change_pct", "time"}}
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
NAVER_URL = "https://polling.finance.naver.com/api/realtime/domestic/stock/"


def _num(x):
    if x is None:
        return None
    try:
        return float(str(x).replace(",", "").replace("+", "").strip())
    except ValueError:
        return None


def parse_naver(payload: dict) -> dict[str, dict]:
    """네이버 응답 → {코드: {...}}."""
    out = {}
    for d in payload.get("datas") or []:
        code = d.get("itemCode") or d.get("reutersCode")
        price = _num(d.get("closePrice"))
        if not code or price is None:
            continue
        out[code] = {
            "price": price,
            "change_pct": (_num(d.get("fluctuationsRatio")) or 0.0) / 100,
            "time": d.get("localTradedAt"),
            "status": d.get("marketStatus"),
        }
    return out


def kr_prices(codes: list[str], chunk: int = 40, session=None) -> dict[str, dict]:
    import requests
    s = session or requests.Session()
    out: dict[str, dict] = {}
    for i in range(0, len(codes), chunk):
        part = codes[i:i + chunk]
        try:
            r = s.get(NAVER_URL + ",".join(part), headers={"User-Agent": UA}, timeout=10)
            out.update(parse_naver(r.json()))
        except Exception as e:
            print(f"  네이버 묶음 요청 실패: {e}")
    # 묶음 요청에서 빠진 종목은 하나씩 다시
    for c in [c for c in codes if c not in out]:
        try:
            r = s.get(NAVER_URL + c, headers={"User-Agent": UA}, timeout=10)
            out.update(parse_naver(r.json()))
        except Exception:
            pass
    return out


def parse_yahoo(df: pd.DataFrame, prev_close: dict[str, float]) -> dict[str, dict]:
    """yfinance 1분봉(열: Close 아래 종목) → 각 종목의 마지막 거래 가격."""
    out = {}
    close = df["Close"] if "Close" in df else df
    for t in close.columns:
        s = close[t].dropna()
        if s.empty:
            continue
        price = float(s.iloc[-1])
        ts = s.index[-1]
        ts = ts.tz_convert("UTC") if ts.tzinfo else ts.tz_localize("UTC")
        pc = prev_close.get(t)
        out[t] = {
            "price": round(price, 4),
            "change_pct": (price / pc - 1) if pc else None,
            "time": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    return out


def us_prices(tickers: list[str], prev_close: dict[str, float]) -> dict[str, dict]:
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 200):
        part = tickers[i:i + 200]
        try:
            df = yf.download(part, period="2d", interval="1m", prepost=True, progress=False,
                             threads=True, group_by="column", auto_adjust=False)
            if df is not None and not df.empty:
                out.update(parse_yahoo(df, prev_close))
        except Exception as e:
            print(f"  야후 요청 실패: {e}")
    return out


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
