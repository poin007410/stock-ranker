"""매일 기록하고 나중에 검증하기 (과거 데이터가 없는 신호용).

매일: 종목별 애널리스트 전망, 뉴스 긍정·부정 점수, 모델 순위를 저장한다.
나중에: 기록 시점 이후 실제 주가와 비교해 어떤 신호가 맞았는지 평가한다.

뉴스 점수는 무료 단어 사전 방식: 긍정 단어 수와 부정 단어 수로 -1~+1 점수.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}

KO_POS = ["상승", "급등", "강세", "신고가", "최고치", "호실적", "어닝서프라이즈", "실적 개선", "흑자전환", "흑자 전환",
          "수주", "계약 체결", "공급계약", "상향", "매수", "성장", "최대 실적", "사상 최대", "호조", "기대감",
          "돌파", "반등", "승인", "허가", "인수", "자사주", "배당 확대", "증액", "수혜", "회복", "개선"]
KO_NEG = ["하락", "급락", "약세", "신저가", "적자", "적자전환", "어닝쇼크", "실적 부진", "부진", "하향", "매도",
          "감소", "손실", "소송", "리콜", "제재", "과징금", "횡령", "배임", "유상증자", "상장폐지", "관리종목",
          "우려", "악재", "쇼크", "충격", "둔화", "취소", "철회", "경고", "위기"]
EN_POS = ["beat", "beats", "surge", "surges", "soar", "soars", "rally", "record", "upgrade", "upgrades", "raise",
          "raises", "raised", "strong", "growth", "outperform", "buy", "bullish", "gain", "gains", "jump", "jumps",
          "approval", "approved", "wins", "profit", "boost", "expands", "higher", "tops", "exceeds"]
EN_NEG = ["miss", "misses", "plunge", "plunges", "slump", "fall", "falls", "drop", "drops", "downgrade",
          "downgrades", "cut", "cuts", "lowered", "weak", "loss", "losses", "lawsuit", "probe", "recall", "fraud",
          "bearish", "sell", "underperform", "warning", "warns", "decline", "declines", "lower", "slashes", "layoffs"]


def sentiment(texts: list[str], lang: str) -> tuple[int, float]:
    """(기사 수, 점수 -1~+1). 기사가 없거나 감정 단어가 없으면 점수 0."""
    pos_words, neg_words = (KO_POS, KO_NEG) if lang == "ko" else (EN_POS, EN_NEG)
    pos = neg = 0
    for t in texts:
        t = t if lang == "ko" else t.lower()
        if lang == "ko":
            pos += sum(t.count(w) for w in pos_words)
            neg += sum(t.count(w) for w in neg_words)
        else:
            toks = re.findall(r"[a-z]+", t)
            pos += sum(1 for w in toks if w in pos_words)
            neg += sum(1 for w in toks if w in neg_words)
    return len(texts), ((pos - neg) / (pos + neg) if pos + neg else 0.0)


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return np.nan


def kr_one(code: str, now: datetime) -> dict:
    import requests
    s = requests.Session()
    j = s.get(f"https://m.stock.naver.com/api/stock/{code}/integration", headers=UA, timeout=10).json()
    ci = j.get("consensusInfo") or {}
    cutoff30 = (now - timedelta(days=30)).strftime("%Y%m%d")
    reports = [r for r in (j.get("researches") or []) if str(r.get("wdt", "")) >= cutoff30]
    news = s.get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=20&page=1", headers=UA, timeout=10).json()
    cutoff = (now - timedelta(days=3)).strftime("%Y%m%d%H%M")
    texts = []
    for grp in news if isinstance(news, list) else []:
        for it in grp.get("items", []):
            if str(it.get("datetime", "")) >= cutoff:
                texts.append(f"{it.get('title', '')} {it.get('body', '')}")
    n, score = sentiment(texts, "ko")
    return {"target": _num(ci.get("priceTargetMean")), "rec": _num(ci.get("recommMean")),
            "n_analyst": np.nan, "reports_30d": len(reports), "news_n": n, "news_score": score}


def us_one(ticker: str, now: datetime) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}
    texts = []
    cutoff = now - timedelta(days=3)
    for item in (t.news or []):
        c = item.get("content", item)
        when = pd.to_datetime(c.get("pubDate") or c.get("displayTime"), utc=True, errors="coerce")
        if when is not pd.NaT and when >= cutoff:
            texts.append(f"{c.get('title', '')} {c.get('summary', '') or ''}")
    n, score = sentiment(texts, "en")
    # 야후 투자의견은 1(강력매수)~5(매도) → 네이버처럼 클수록 좋게 뒤집음
    rec = info.get("recommendationMean")
    return {"target": info.get("targetMeanPrice"), "rec": (6 - rec) if rec else np.nan,
            "n_analyst": info.get("numberOfAnalystOpinions"), "reports_30d": np.nan, "news_n": n, "news_score": score}


def record(market: str, latest: dict) -> pd.DataFrame:
    """오늘의 기록 한 장. latest는 사이트의 latest.json 내용."""
    from .markets.common import fetch_many
    now = datetime.now(timezone.utc)
    tickers = list(latest["stocks"].keys())
    fn = kr_one if market == "kr" else us_one
    got, failed = fetch_many(tickers, lambda t: pd.DataFrame([fn(t, now)]), workers=4 if market == "us" else 6,
                             label="기록")
    rows = []
    for t in tickers:
        s = latest["stocks"][t]
        base = {"date": latest["asof"], "recorded_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "ticker": t,
                "close": s.get("close"), "rank_pct": s.get("pct")}
        if t in got:
            base.update(got[t].iloc[0].to_dict())
        rows.append(base)
    print(f"[{market}] 기록 {len(got)}/{len(tickers)}종목 (실패 {len(failed)})")
    return pd.DataFrame(rows)


SIGNALS = {
    "rank_pct": "모델 순위",
    "target_upside": "목표주가 대비 상승 여력",
    "target_rev_20": "목표주가 최근 변화",
    "rec": "투자의견",
    "news_score": "뉴스 긍정 점수",
    "news_n": "뉴스 양",
}


def evaluate(snaps: pd.DataFrame, history: dict, horizon: int = 21) -> dict:
    """기록된 신호별로, 기록 후 horizon거래일 동안의 초과수익과의 순위 상관(IC)."""
    dates = history["dates"]
    pos = {d: i for i, d in enumerate(dates)}
    close = {t: arr for t, arr in history["close"].items()}
    snaps = snaps.sort_values(["ticker", "date"]).copy()
    snaps["target_upside"] = snaps["target"] / snaps["close"] - 1
    # 약 20거래일(4주) 전 기록 대비 목표주가 변화
    snaps["target_rev_20"] = snaps.groupby("ticker")["target"].transform(lambda s: s / s.shift(20) - 1)
    out = {k: [] for k in SIGNALS}
    n_dates = 0
    for d, g in snaps.groupby("date"):
        i = pos.get(d)
        if i is None or i + horizon >= len(dates):
            continue
        fwd = {}
        for t in g["ticker"]:
            a = close.get(t)
            if a and a[i] and a[i + horizon]:
                fwd[t] = a[i + horizon] / a[i] - 1
        if len(fwd) < 20:
            continue
        n_dates += 1
        f = pd.Series(fwd)
        f = f - f.mean()
        gi = g.set_index("ticker")
        for k in SIGNALS:
            x = pd.to_numeric(gi[k], errors="coerce").reindex(f.index)
            m = x.notna()
            if m.sum() >= 20 and x[m].nunique() > 2:
                out[k].append(float(np.corrcoef(x[m].rank(), f[m].rank())[0, 1]))
    res = {}
    for k, ics in out.items():
        a = np.array(ics)
        res[k] = {"name": SIGNALS[k], "days": len(a), "ic_mean": float(a.mean()) if len(a) else None,
                  "ic_t": float(a.mean() / a.std() * np.sqrt(len(a))) if len(a) > 2 and a.std() > 0 else None}
    return {"recorded_days": int(snaps["date"].nunique()), "evaluable_days": n_dates, "horizon": horizon,
            "signals": res}
