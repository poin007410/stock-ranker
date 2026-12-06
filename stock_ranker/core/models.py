"""A: 점수표(규칙 기반), B: 머신러닝(LightGBM)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .features import feature_columns


class FactorModel:
    """검증된 팩터의 백분위 평균: 모멘텀, 52주 고가 근접, 저변동성, (있으면) 가치."""
    name = "점수표"
    COMPONENTS = [("mom_12_1", +1), ("high_52w", +1), ("vol_60", -1),
                  ("earnings_yield", +1), ("book_yield", +1), ("roe", +1), ("gp_assets", +1)]

    def fit(self, train: pd.DataFrame) -> "FactorModel":
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        parts = []
        for col, sign in self.COMPONENTS:
            rc = f"r_{col}"
            if rc not in df.columns or df[rc].notna().mean() < 0.5:
                continue
            r = df[rc].fillna(0.5)
            parts.append(r if sign > 0 else 1 - r)
        return np.mean(parts, axis=0) if parts else np.zeros(len(df))


class ValueQualityFactor(FactorModel):
    """실적 지표만: 이익·자산 대비 저평가 + 수익성(ROE, 영업이익률).
    국내 DART 지표로 검증했을 때 가장 나은 결과(검증 구간 예측 상관 0.016, t 1.2)."""
    name = "가치+수익성"
    COMPONENTS = [("earnings_yield", +1), ("book_yield", +1), ("roe", +1), ("op_margin", +1)]


class LGBModel:
    """'다음 한 달 시장 대비 상위 20%에 들 확률'을 예측.
    과적합을 막기 위해 얕은 트리와 강한 규제를 쓰고, 검증 구간으로 튜닝하지 않는다."""
    name = "머신러닝"
    PARAMS = dict(n_estimators=300, learning_rate=0.03, num_leaves=15, max_depth=4,
                  min_child_samples=200, subsample=0.8, subsample_freq=1,
                  colsample_bytree=0.8, reg_lambda=5.0, random_state=42, verbose=-1)

    def __init__(self):
        self.model = None
        self.cols: list[str] = []

    def fit(self, train: pd.DataFrame) -> "LGBModel":
        train = train[train["label_top"].notna()]
        self.cols = [c for c in feature_columns(train) if train[c].notna().mean() > 0.3]
        self.model = _make_classifier(self.PARAMS)
        self.model.fit(train[self.cols], train["label_top"].astype(int))
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        X = df.reindex(columns=self.cols)
        return self.model.predict_proba(X)[:, 1]


class LGBRankModel(LGBModel):
    """같은 날짜 안에서 종목 '순서'를 직접 맞히도록 학습 (lambdarank).
    정답은 다음 한 달 초과수익의 5분위(0~4)."""
    name = "머신러닝(순위)"

    def fit(self, train: pd.DataFrame) -> "LGBRankModel":
        from lightgbm import LGBMRanker
        train = train[train["label_q"].notna()].sort_index(level=0)
        self.cols = [c for c in feature_columns(train) if train[c].notna().mean() > 0.3]
        groups = train.groupby(level=0, sort=False).size().values
        p = {k: v for k, v in self.PARAMS.items()}
        self.model = LGBMRanker(objective="lambdarank", **p)
        self.model.fit(train[self.cols], train["label_q"].astype(int), group=groups)
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        return self.model.predict(df.reindex(columns=self.cols))


def _make_classifier(params: dict):
    """LightGBM이 설치되지 않는 환경(일부 맥)에서는 scikit-learn의 비슷한 모델로 대체."""
    try:
        from lightgbm import LGBMClassifier
        return LGBMClassifier(**params)
    except (ImportError, OSError):
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(
            max_iter=params["n_estimators"], learning_rate=params["learning_rate"],
            max_leaf_nodes=params["num_leaves"], max_depth=params["max_depth"],
            min_samples_leaf=params["min_child_samples"], l2_regularization=params["reg_lambda"],
            random_state=params["random_state"])
