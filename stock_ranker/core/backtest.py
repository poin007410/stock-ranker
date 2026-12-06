"""Walk-forward 백테스트: 매달 그 시점까지 '확정된' 정보로만 학습하고 종목을 고른다."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .features import FEATURE_TEXT

MIN_TRAIN_MONTHS = 36
MIN_TRAIN_ROWS = 200


def _spearman(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    if m.sum() < 5:
        return np.nan
    return float(np.corrcoef(a[m].rank(), b[m].rank())[0, 1])


def walk_forward(ds: pd.DataFrame, model_factory, cost: float, top_n: int = 20,
                 min_train_months: int = MIN_TRAIN_MONTHS, retrain_every: int = 12) -> pd.DataFrame:
    rebal = ds["is_rebal"] if "is_rebal" in ds.columns else pd.Series(True, index=ds.index)
    dates = [d for d in ds.index.get_level_values(0).unique()
             if rebal.loc[d].iloc[0] and ds.loc[d, "fwd_ret"].notna().any()]
    rows, model, last_fit, prev = [], None, None, set()
    for i, d in enumerate(dates):
        if i < min_train_months:
            continue
        if model is None or last_fit is None or (i - last_fit) >= retrain_every:
            train = ds[ds["label_end"].notna() & (ds["label_end"] <= d)]
            if len(train) < MIN_TRAIN_ROWS:
                continue
            model = model_factory().fit(train)
            last_fit = i
        # 다음 달에 거래정지·상장폐지될 종목도 고를 수 있게 전체에서 고른다(미래를 엿보지 않도록).
        # 그런 종목의 수익률은 알 수 없으므로 시장 평균(초과수익 0)으로 처리한다.
        cur = ds.loc[d]
        score = pd.Series(model.score(cur), index=cur.index)
        picks = score.sort_values(ascending=False).index[:top_n]
        pset = set(picks)
        turnover = 1.0 if not prev else len(pset - prev) / len(pset)
        prev = pset
        mkt = cur["fwd_ret"].mean()
        pr = cur.loc[picks, "fwd_ret"].fillna(mkt)
        pe = cur.loc[picks, "fwd_excess"].fillna(0.0)
        port = pr.mean()
        rows.append(dict(
            date=d, n_universe=len(cur), n_picks=len(picks),
            hit_rate=(pe > 0).mean(),
            excess=pe.mean(),
            port_ret=port, mkt_ret=mkt,
            turnover=turnover, net_ret=port - cost * turnover,
            ic=_spearman(score, cur["fwd_excess"]),
        ))
    return pd.DataFrame(rows)


def summarize(res: pd.DataFrame) -> dict:
    if res.empty:
        return dict(months=0, hit_rate=np.nan, avg_excess=np.nan, ann_port=np.nan,
                    ann_mkt=np.nan, ann_excess=np.nan, ic_mean=np.nan, ic_t=np.nan,
                    beat_rate=np.nan, start=None, end=None)
    n = len(res)
    ann_port = (1 + res["net_ret"]).prod() ** (12 / n) - 1
    ann_mkt = (1 + res["mkt_ret"]).prod() ** (12 / n) - 1
    ic = res["ic"].dropna()
    return dict(
        months=n,
        hit_rate=res["hit_rate"].mean(),
        avg_excess=res["excess"].mean(),
        ann_port=ann_port, ann_mkt=ann_mkt, ann_excess=ann_port - ann_mkt,
        ic_mean=ic.mean(),
        ic_t=ic.mean() / ic.std() * np.sqrt(len(ic)) if len(ic) > 2 and ic.std() > 0 else np.nan,
        beat_rate=(res["net_ret"] > res["mkt_ret"]).mean(),
        start=res["date"].iloc[0], end=res["date"].iloc[-1],
    )


WEAK_IC = 0.01
WEAK_T = 1.0   # 예측 상관이 매달 꾸준했는지(t값). 1 미만이면 운과 구분 어려움
STRONG_T = 2.0  # 2 이상이면 통계적으로 의미 있는 수준


def pick_winner(summaries: dict[str, dict]) -> tuple[str, str | None]:
    """예측 상관(IC)이 가장 높은 방식. 수익률 평균은 몇 개의 대박 종목에 크게 흔들리므로
    순위를 얼마나 잘 맞혔는지(IC)로 고른다. IC가 약하면 경고를 함께 돌려준다."""
    ok = {k: v for k, v in summaries.items() if pd.notna(v.get("ic_mean"))}
    if not ok or max(v["ic_mean"] for v in ok.values()) <= 0:
        return "점수표", ("두 방식 모두 과거 검증에서 예측력이 확인되지 않았습니다. "
                       "기본값으로 점수표 결과를 보여주지만, 참고 가치가 낮습니다.")
    best = max(ok, key=lambda k: ok[k]["ic_mean"])
    t = ok[best].get("ic_t")
    if ok[best]["ic_mean"] < WEAK_IC or t is None or pd.isna(t) or t < WEAK_T:
        return best, ("과거 검증에서 예측력이 우연과 구분되지 않을 만큼 약하게 나왔습니다. "
                      "순위는 참고만 하시고, 이 순위만 믿고 투자하지 마세요.")
    if t < STRONG_T:
        return best, ("과거 검증에서 약한 예측력이 보였지만, 운이 아니라고 확신할 수준(믿을 만한 정도 '높음')은 아닙니다. "
                      "여러 종목에 나눠 담는 참고 자료로만 쓰세요.")
    return best, None


def _reasons(row: pd.Series, k: int = 3) -> str:
    items = []
    for f, (label, sign) in FEATURE_TEXT.items():
        rc = f"r_{f}"
        if rc in row.index and pd.notna(row[rc]):
            strength = row[rc] if sign > 0 else 1 - row[rc]
            items.append((strength, label))
    items.sort(reverse=True)
    out = [f"{label} (상위 {max(1, round((1 - s) * 100))}%)" for s, label in items[:k] if s >= 0.6]
    return ", ".join(out) if out else "여러 지표가 고르게 양호"


def score_latest(ds: pd.DataFrame, model_factory, names: dict[str, str]) -> pd.DataFrame:
    """가장 최근 날짜의 대상 종목 전체를 점수 순으로. 그 시점까지 확정된 라벨 전부로 학습.
    pct: 순위 백분위 (1.0 = 1등, 0에 가까울수록 하위)."""
    last = ds.index.get_level_values(0).max()
    train = ds[ds["label_end"].notna() & (ds["label_end"] <= last)]
    model = model_factory().fit(train)
    cur = ds.loc[last]
    score = pd.Series(model.score(cur), index=cur.index).sort_values(ascending=False)
    order = list(score.index)
    sub = cur.loc[order]
    n = len(order)
    return pd.DataFrame({
        "date": last,
        "rank": range(1, n + 1),
        "pct": [1 - i / n for i in range(n)],
        "ticker": order,
        "name": [names.get(t, t) for t in order],
        "score": score.values,
        "ret_1m": sub["ret_1m"].values,
        "ret_6m": sub["ret_6m"].values,
        "vol_60": sub["vol_60"].values,
        "reasons": [_reasons(sub.loc[t]) for t in order],
    })


def current_picks(ds: pd.DataFrame, model_factory, names: dict[str, str], top_n: int = 20) -> pd.DataFrame:
    """가장 최근 날짜 기준 추천 상위 top_n."""
    return score_latest(ds, model_factory, names).head(top_n).drop(columns=["pct"]).reset_index(drop=True)
