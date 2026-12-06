"""특징(지표)과 정답(라벨) 계산.

모든 특징은 해당 날짜 종가까지의 정보만 사용한다. 라벨은 이후 H거래일 수익률이다."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import MarketData

H = 21          # 보유기간(거래일) ≈ 1개월
TOP_Q = 0.8     # 상위 20%를 '좋은 종목'으로 정의

PRICE_FEATURES = [
    "ret_1m", "ret_3m", "ret_6m", "mom_12_1", "vol_20", "vol_60", "high_52w",
    "ma20", "ma60", "ma120", "rsi14", "value_trend",
]
FUND_FEATURES = ["earnings_yield", "book_yield", "div_yield", "log_mcap"]

# 리포트에서 '뽑힌 이유'를 설명할 때 쓰는 이름. (방향: +1이면 높을수록, -1이면 낮을수록 좋게 표현)
FEATURE_TEXT = {
    "ret_1m": ("최근 1개월 상승률", +1),
    "ret_3m": ("최근 3개월 상승률", +1),
    "ret_6m": ("최근 6개월 상승률", +1),
    "mom_12_1": ("12개월 모멘텀(최근 1개월 제외)", +1),
    "vol_20": ("단기 변동성 낮음", -1),
    "vol_60": ("변동성 낮음", -1),
    "high_52w": ("52주 최고가에 근접", +1),
    "ma20": ("20일 이동평균 위", +1),
    "ma60": ("60일 이동평균 위", +1),
    "ma120": ("120일 이동평균 위", +1),
    "rsi14": ("RSI 강세", +1),
    "value_trend": ("최근 거래대금 증가", +1),
    "earnings_yield": ("이익 대비 저평가(PER 낮음)", +1),
    "book_yield": ("자산 대비 저평가(PBR 낮음)", +1),
    "div_yield": ("배당수익률 높음", +1),
    "log_mcap": ("시가총액 큼", +1),
    "roe": ("자기자본이익률(ROE) 높음", +1),
    "gp_assets": ("자산 대비 총이익 높음", +1),
    "op_margin": ("영업이익률 높음", +1),
    "sales_growth": ("매출 성장", +1),
    "asset_growth": ("자산을 과하게 늘리지 않음", -1),
    "debt_ratio": ("부채비율 낮음", -1),
    "frgn_flow_20": ("최근 외국인 순매수", +1),
    "organ_flow_20": ("최근 기관 순매수", +1),
    "frgn_hold_chg_60": ("외국인 보유 비중 증가", +1),
    "ana_net": ("최근 애널리스트 의견·목표가 상향", +1),
    "ana_pt_chg": ("최근 목표주가 상향 폭", +1),
    "ana_cnt": ("애널리스트 관심 많음", +1),
}


def rebalance_dates(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """매월 마지막 거래일 + 가장 최근 거래일."""
    idx = pd.DatetimeIndex(index).sort_values()
    me = idx.to_series().groupby(idx.to_period("M")).max().tolist()
    if me[-1] != idx[-1]:
        me.append(idx[-1])
    return me


def _price_features(close: pd.DataFrame, value: pd.DataFrame) -> dict[str, pd.DataFrame]:
    c = close.ffill(limit=5)
    r = c.pct_change(fill_method=None)
    ann = np.sqrt(252)
    f = {
        "ret_1m": c / c.shift(21) - 1,
        "ret_3m": c / c.shift(63) - 1,
        "ret_6m": c / c.shift(126) - 1,
        "mom_12_1": c.shift(21) / c.shift(252) - 1,
        "vol_20": r.rolling(20, min_periods=16).std() * ann,
        "vol_60": r.rolling(60, min_periods=48).std() * ann,
        "high_52w": c / c.rolling(252, min_periods=200).max(),
        "ma20": c / c.rolling(20, min_periods=16).mean(),
        "ma60": c / c.rolling(60, min_periods=48).mean(),
        "ma120": c / c.rolling(120, min_periods=96).mean(),
    }
    up = r.clip(lower=0).rolling(14, min_periods=12).mean()
    dn = (-r.clip(upper=0)).rolling(14, min_periods=12).mean()
    f["rsi14"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    # 거래대금 '크기' 자체는 지표로 쓰지 않는다: 현재 큰 종목 목록으로 과거를 보면
    # '그때 작았던 종목'이 미래에 크게 오른 것처럼 보이는 착시를 모델이 배워버린다.
    v20 = value.rolling(20, min_periods=10).mean()
    f["value_trend"] = v20 / value.rolling(120, min_periods=60).mean()
    return f


def weekly_dates(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """매주 마지막 거래일."""
    idx = pd.DatetimeIndex(index).sort_values()
    return idx.to_series().groupby(idx.to_period("W")).max().tolist()


def _rank(df: pd.DataFrame, col: str, sectors: pd.Series | None) -> pd.Series:
    """종목 간 백분위. sectors가 있으면 같은 업종 안에서 (5종목 미만 업종은 전체 기준)."""
    overall = df[col].rank(pct=True)
    if sectors is None:
        return overall
    sec = sectors.reindex(df.index).fillna("기타")
    within = df.groupby(sec)[col].rank(pct=True)
    size = sec.map(sec.value_counts())
    return within.where(size >= 5, overall)


def build_dataset(md: MarketData, dates: list[pd.Timestamp] | None = None, train_freq: str = "M",
                  neutralize: bool = False, horizon: int = H) -> pd.DataFrame:
    """(date, ticker) 인덱스의 표를 만든다.

    열: 원래 특징값, r_<특징> (날짜별 종목 간 백분위 0~1), fwd_ret, fwd_excess,
    label_top(상위 20%면 1), label_q(초과수익 5분위 0~4), label_end(라벨이 확정되는 날짜),
    is_rebal(평가·추천에 쓰는 월말 시점이면 True. 그 밖의 행은 학습에만 쓰임).
    train_freq="W"면 매주 시점도 학습 표본으로 추가. neutralize=True면 업종 안에서 순위."""
    close = md.close.sort_index()
    value = md.value.reindex_like(close)
    idx = close.index
    rebal = list(dates) if dates is not None else rebalance_dates(idx)
    rebal_set = set(rebal)
    sample = sorted(rebal_set | (set(weekly_dates(idx)) if train_freq == "W" else set()))
    feats = _price_features(close, value)
    c = close.ffill(limit=5)
    fwd = c.shift(-horizon) / c - 1
    sectors = pd.Series(md.sectors) if (neutralize and getattr(md, "sectors", None)) else None

    fund = md.fundamentals
    fund_dates = sorted(fund.index.get_level_values(0).unique()) if fund is not None else []
    fund_cols = [c_ for c_ in fund.columns if pd.api.types.is_numeric_dtype(fund[c_])] if fund is not None else []

    liq = value.rolling(60, min_periods=40).mean() if md.dynamic_top else None

    frames = []
    fi = 0
    for d in sample:
        members = md.members(d)
        if liq is not None and members:
            members = liq.loc[d, members].dropna().nlargest(md.dynamic_top).index.tolist()
        if not members:
            continue
        pos = idx.get_loc(d)
        df = pd.DataFrame({k: v.loc[d, members] for k, v in feats.items()})
        if fund_cols:
            while fi + 1 < len(fund_dates) and fund_dates[fi + 1] <= d:
                fi += 1
            fd = fund_dates[fi] if fund_dates and fund_dates[fi] <= d else None
            if fd is not None and (d - fd).days <= 45:
                df = df.join(fund.xs(fd, level=0)[fund_cols], how="left")
            else:
                for col in fund_cols:
                    df[col] = np.nan
        df["fwd_ret"] = fwd.loc[d, members]
        df["label_end"] = idx[pos + horizon] if pos + horizon < len(idx) else pd.NaT
        df["label_end"] = pd.to_datetime(df["label_end"])
        df.loc[df["fwd_ret"].isna(), "label_end"] = pd.NaT
        known = df["fwd_ret"].notna()
        df["fwd_excess"] = df["fwd_ret"] - df.loc[known, "fwd_ret"].mean()
        thr = df.loc[known, "fwd_excess"].quantile(TOP_Q) if known.any() else np.nan
        df["label_top"] = np.where(known, (df["fwd_excess"] >= thr).astype(float), np.nan)
        q = df.loc[known, "fwd_excess"].rank(pct=True)
        df["label_q"] = np.nan
        df.loc[known, "label_q"] = np.minimum((q * 5).astype(int), 4)
        for col in PRICE_FEATURES + fund_cols:
            df[f"r_{col}"] = _rank(df, col, sectors)
        df.index.name = "ticker"
        df["date"] = d
        df["is_rebal"] = d in rebal_set
        frames.append(df.reset_index())
    out = pd.concat(frames, ignore_index=True).set_index(["date", "ticker"]).sort_index()
    return out


def feature_columns(ds: pd.DataFrame) -> list[str]:
    return [c for c in ds.columns if c.startswith("r_")]
