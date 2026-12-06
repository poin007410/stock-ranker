"""핸드폰용 사이트가 읽는 데이터 파일(JSON) 만들기.

- latest.json : 오늘의 추천, 전체 대상 종목의 순위·지표, 과거 검증 성적
- history.json: 대상 종목 전체의 최근 약 1년 종가, 시장 평균 지수, 주요 사건
- ranks.json  : 날짜별 순위 백분위 (실행할 때마다 누적)
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .core import backtest as bt
from .core.data import MarketData
from .core.features import build_dataset
from .core.models import FactorModel, LGBModel, ValueQualityFactor

MODELS = {"점수표": FactorModel, "머신러닝": LGBModel}
HISTORY_DAYS = 260
EVENT_TEXT = {
    "high52": "52주 최고가 경신",
    "volume": "거래대금 급증 (평소의 3배 이상)",
    "jump": "하루 7% 이상 급등",
    "drop": "하루 7% 이상 급락",
}


def _clean(x):
    """JSON에 넣을 수 있게 NaN/inf → None, numpy 숫자 → 파이썬 숫자."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (pd.Timestamp, datetime)):
        return x.strftime("%Y-%m-%d")
    return x


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(_clean(obj), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _round_price(v, market: str):
    if v is None or pd.isna(v):
        return None
    return round(float(v)) if market == "KR" else round(float(v), 2)


def detect_events(close: pd.DataFrame, value: pd.DataFrame, dates) -> dict[str, list]:
    """종목별 [(날짜, 코드, 값)]. 각 날짜의 사건은 그날까지의 데이터만으로 판단."""
    c = close.ffill(limit=5)
    r = c.pct_change(fill_method=None)
    prior_max = c.shift(1).rolling(252, min_periods=200).max()
    vavg = value.shift(1).rolling(20, min_periods=10).mean()
    vratio = value / vavg
    flags = {
        "high52": (c > prior_max),
        "volume": (vratio >= 3),
        "jump": (r >= 0.07),
        "drop": (r <= -0.07),
    }
    vals = {"high52": c, "volume": vratio, "jump": r, "drop": r}
    dates = pd.DatetimeIndex(dates)
    out: dict[str, list] = {t: [] for t in close.columns}
    for code, f in flags.items():
        sub = f.reindex(dates).fillna(False).astype(bool)
        v = vals[code].reindex(dates)
        for t in close.columns:
            hit = sub.index[sub[t].values]
            for d in hit:
                out[t].append((d.strftime("%Y-%m-%d"), code, v.at[d, t]))
    for t in out:
        out[t].sort()
    return out


def build_site_data(md: MarketData, out_dir: Path, top_n: int = 20, max_rank_days: int = HISTORY_DAYS) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[{md.market}] 지표 계산 중...")
    ds = build_dataset(md)

    results, summaries = {}, {}
    models = dict(MODELS)
    if md.fundamentals is not None and {"roe", "earnings_yield"} <= set(md.fundamentals.columns):
        models["가치+수익성"] = ValueQualityFactor
    for name, factory in models.items():
        print(f"[{md.market}] 과거 검증 중: {name}...")
        results[name] = bt.walk_forward(ds, factory, cost=md.cost, top_n=top_n)
        summaries[name] = bt.summarize(results[name])
    winner, warning = bt.pick_winner(summaries)
    print(f"[{md.market}] 사용할 방식: {winner}")
    allrank = bt.score_latest(ds, models[winner], md.names)
    asof = pd.Timestamp(allrank["date"].iloc[0])
    last_close = md.close.ffill(limit=5).loc[asof]

    # 누적수익 곡선
    eq = {"dates": [], "시장 평균": []}
    base = next((r for r in results.values() if not r.empty), None)
    if base is not None:
        eq["dates"] = [d.strftime("%Y-%m-%d") for d in base["date"]]
        eq["시장 평균"] = (1 + base["mkt_ret"]).cumprod().tolist()
        for name, res in results.items():
            if not res.empty:
                eq[name] = (1 + res["net_ret"]).cumprod().tolist()

    stocks = {}
    for _, r in allrank.iterrows():
        stocks[r["ticker"]] = dict(
            name=r["name"], rank=int(r["rank"]), pct=round(float(r["pct"]), 4),
            score=r["score"], close=_round_price(last_close.get(r["ticker"]), md.market),
            ret_1m=r["ret_1m"], ret_6m=r["ret_6m"], vol_60=r["vol_60"], reasons=r["reasons"],
        )
    latest = dict(
        market=md.market, asof=asof, generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        winner=winner, warning=warning, notes=md.notes + ([f"데이터를 받지 못한 종목 {md.failed}개는 제외했습니다."]
                                                       if md.failed else []),
        cost=md.cost, top_n=top_n, picks=allrank["ticker"].head(top_n).tolist(),
        summaries=summaries, equity=eq, stocks=stocks,
    )
    _write(out_dir / "latest.json", latest)

    # 가격 기록·시장 평균 지수·주요 사건 (매번 새로 계산)
    # 순위 대상에서 빠진 종목도 (보유 중일 수 있으니) 최근 가격이 있으면 계속 기록
    ranked = allrank["ticker"].tolist()
    alive = md.close.loc[:asof].iloc[-5:].notna().any()
    tickers = ranked + [t for t in md.close.columns if alive.get(t, False) and t not in set(ranked)]
    close = md.close.loc[:asof, tickers]
    dates = close.index[-HISTORY_DAYS:]
    c = close.ffill(limit=5)
    mret = c.pct_change(fill_method=None).loc[dates].mean(axis=1).fillna(0.0)
    mret.iloc[0] = 0.0
    events = detect_events(close, md.value.loc[:asof, tickers], dates)
    hist = dict(
        dates=[d.strftime("%Y-%m-%d") for d in dates],
        market=(1 + mret).cumprod().round(6).tolist(),
        close={t: [_round_price(v, md.market) for v in c.loc[dates, t].values] for t in tickers},
        events={t: [[d, code, None if pd.isna(v) else round(float(v), 4)] for d, code, v in ev]
                for t, ev in events.items() if ev},
        event_text=EVENT_TEXT,
        names={t: md.names.get(t, t) for t in tickers if t not in stocks},
    )
    _write(out_dir / "history.json", hist)

    # 순위 기록 누적
    rp = out_dir / "ranks.json"
    ranks = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    ranks[asof.strftime("%Y-%m-%d")] = {t: round(float(p), 4) for t, p in zip(allrank["ticker"], allrank["pct"])}
    keep = sorted(ranks)[-max_rank_days:]
    _write(rp, {d: ranks[d] for d in keep})
    return latest
