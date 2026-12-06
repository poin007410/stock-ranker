"""정확도 비교 실험. 같은 데이터로 여러 변형을 돌려 '검증 구간'과 '시험 구간' 성적을 나눠 기록한다.

규칙: 개선안은 검증 구간 성적으로만 고른다. 시험 구간(최근 24개월)은 마지막 확인용.

  python research/run.py us            # 전부
  python research/run.py kr --variants base,neutral
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from stock_ranker.core import backtest as bt  # noqa: E402
from stock_ranker.core.features import build_dataset, rebalance_dates, weekly_dates  # noqa: E402
from stock_ranker.core.models import FactorModel, LGBModel, LGBRankModel  # noqa: E402

TEST_MONTHS = 24
YEARS = 12

# 이름: (데이터 설정, 모델들)
VARIANTS = {
    "base":           (dict(train_freq="M", neutralize=False, extra=False), ["점수표", "머신러닝"]),
    "weekly":         (dict(train_freq="W", neutralize=False, extra=False), ["머신러닝"]),
    "ranker":         (dict(train_freq="M", neutralize=False, extra=False), ["머신러닝(순위)"]),
    "weekly_ranker":  (dict(train_freq="W", neutralize=False, extra=False), ["머신러닝(순위)"]),
    "neutral":        (dict(train_freq="M", neutralize=True, extra=False), ["점수표", "머신러닝"]),
    "neutral_weekly": (dict(train_freq="W", neutralize=True, extra=False), ["머신러닝", "머신러닝(순위)"]),
    "extra":          (dict(train_freq="M", neutralize=False, extra=True), ["추가지표만", "가치+수익성", "점수표", "머신러닝"]),
    "h63_extra":      (dict(train_freq="M", neutralize=False, extra=True, horizon=63), ["가치+수익성", "점수표"]),
    "h126_extra":     (dict(train_freq="M", neutralize=False, extra=True, horizon=126), ["가치+수익성", "점수표"]),
    "extra_weekly":   (dict(train_freq="W", neutralize=False, extra=True), ["머신러닝", "머신러닝(순위)"]),
    "extra_neutral_weekly": (dict(train_freq="W", neutralize=True, extra=True), ["머신러닝", "머신러닝(순위)"]),
    # 3개월(63거래일) 보유를 예측. 월마다 고르므로 보유 기간이 겹쳐서 수익률 숫자는 참고만, 예측 상관(IC)으로 비교.
    "h63":            (dict(train_freq="M", neutralize=False, extra=False, horizon=63), ["점수표", "머신러닝"]),
    "h63_weekly":     (dict(train_freq="W", neutralize=False, extra=False, horizon=63), ["머신러닝", "머신러닝(순위)"]),
    "h63_extra_weekly": (dict(train_freq="W", neutralize=False, extra=True, horizon=63), ["머신러닝", "머신러닝(순위)"]),
}
class RevisionFactor(FactorModel):
    """추가 데이터만으로 만든 단순 점수 (신호 자체가 있는지 보기 위함)."""
    name = "추가지표만"
    COMPONENTS = [("ana_net", +1), ("ana_pt_chg", +1), ("frgn_flow_20", +1), ("organ_flow_20", +1)]


class ValueQualityFactor(FactorModel):
    """실적 지표만: 저평가(이익·자산 대비) + 수익성."""
    name = "가치+수익성"
    COMPONENTS = [("earnings_yield", +1), ("book_yield", +1), ("roe", +1), ("op_margin", +1)]


FACTORIES = {"점수표": FactorModel, "머신러닝": LGBModel, "머신러닝(순위)": LGBRankModel,
             "추가지표만": RevisionFactor, "가치+수익성": ValueQualityFactor}


def load(market: str):
    if market == "us":
        from stock_ranker.markets import us, us_analyst
        md = us.load_pit(YEARS)
        hist = us_analyst.load_history(list(md.close.columns))
        dates = sorted(set(rebalance_dates(md.close.index)) | set(weekly_dates(md.close.index)))
        extra = us_analyst.analyst_features(hist, dates)
        print(f"애널리스트 기록 {len(hist)}건, 지표 {len(extra)}행", flush=True)
        return md, extra
    from stock_ranker.markets import kr, kr_extra
    md = kr.load(YEARS)
    codes = list(md.close.columns)
    md.sectors = kr_extra.fetch_sectors(codes)
    start = md.close.index[0]
    flows = kr_extra.load_flows(codes, start)
    dates = sorted(set(rebalance_dates(md.close.index)) | set(weekly_dates(md.close.index)))
    extra = kr_extra.flow_features(flows, md.close, md.value, dates)
    import os
    if os.environ.get("DART_API_KEY"):
        from stock_ranker.markets import dart, sec
        years = list(range(md.close.index[0].year - 1, md.close.index[-1].year + 1))
        raw = dart.load_annual(codes, years)
        fund = sec.build_fundamentals(md.close, dates, {c: c for c in codes}, sec.annual_features(raw))
        print(f"DART 실적 {len(raw)}건, 지표 {len(fund)}행", flush=True)
        extra = pd.concat([extra, fund], axis=1)
    return md, extra


def split_summary(res: pd.DataFrame) -> dict:
    if res.empty:
        return {"val": bt.summarize(res), "test": bt.summarize(res)}
    cut = sorted(res["date"])[-TEST_MONTHS] if len(res) > TEST_MONTHS else res["date"].min()
    return {"val": bt.summarize(res[res["date"] < cut]), "test": bt.summarize(res[res["date"] >= cut]),
            "all": bt.summarize(res)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("market", choices=["kr", "us"])
    p.add_argument("--variants", default="")
    a = p.parse_args()
    names = [v for v in a.variants.split(",") if v] or list(VARIANTS)
    t0 = time.time()
    md, extra = load(a.market)
    base_fund = md.fundamentals
    print(f"데이터 준비 {time.time() - t0:.0f}초: {md.close.shape}", flush=True)
    out_path = ROOT / "research" / f"results_{a.market}.json"
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    cache = {}
    for v in names:
        if v not in VARIANTS:
            continue
        cfg, models = VARIANTS[v]
        if cfg["extra"] and extra is None and base_fund is None:
            print(f"[{v}] 추가 데이터 없음, 건너뜀")
            continue
        hz = cfg.get("horizon", 21)
        key = (cfg["train_freq"], cfg["neutralize"], cfg["extra"], hz)
        if key not in cache:
            md.fundamentals = (pd.concat([base_fund, extra], axis=1) if base_fund is not None and extra is not None
                               else (extra if cfg["extra"] else base_fund)) if cfg["extra"] else base_fund
            t1 = time.time()
            cache = {key: build_dataset(md, train_freq=cfg["train_freq"], neutralize=cfg["neutralize"], horizon=hz)}
            print(f"[{v}] 데이터셋 {len(cache[key])}행 ({time.time() - t1:.0f}초)", flush=True)
        ds = cache[key]
        for m in models:
            t1 = time.time()
            res = bt.walk_forward(ds, FACTORIES[m], cost=md.cost, top_n=20)
            sm = split_summary(res)
            results[f"{v} / {m}"] = {k: {kk: (str(vv) if isinstance(vv, pd.Timestamp) else
                                             (None if isinstance(vv, float) and np.isnan(vv) else vv))
                                         for kk, vv in s.items()} for k, s in sm.items()}
            sv, st = sm["val"], sm["test"]
            print(f"[{v} / {m}] 검증 IC {sv['ic_mean']:.4f} (t {sv['ic_t']:.2f}) 적중 {sv['hit_rate']:.3f} "
                  f"초과 {sv['ann_excess']:+.3f} | 시험 IC {st['ic_mean']:.4f} ({time.time() - t1:.0f}초)", flush=True)
            results["_updated"] = datetime.now(timezone.utc).isoformat()
            out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
