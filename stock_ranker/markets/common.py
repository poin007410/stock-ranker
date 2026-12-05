"""시장 로더 공통: 캐시, 병렬 다운로드."""
from __future__ import annotations

import pickle
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd


def cache_path(cache_dir: Path, market: str) -> Path:
    return Path(cache_dir) / f"{market.lower()}_{date.today():%Y%m%d}.pkl"


def load_cache(cache_dir: Path, market: str):
    p = cache_path(cache_dir, market)
    if p.exists():
        with open(p, "rb") as f:
            return pickle.load(f)
    return None


def save_cache(cache_dir: Path, market: str, md) -> None:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    for old in Path(cache_dir).glob(f"{market.lower()}_*.pkl"):  # 지난 캐시 정리
        old.unlink(missing_ok=True)
    with open(cache_path(cache_dir, market), "wb") as f:
        pickle.dump(md, f)


def fetch_many(keys: list[str], fn: Callable[[str], pd.DataFrame | None], workers: int = 4,
               label: str = "다운로드", retries: int = 2) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """여러 종목을 병렬로 받는다. 실패한 종목은 건너뛰고 목록으로 돌려준다."""
    def one(k):
        for attempt in range(retries + 1):
            try:
                df = fn(k)
                if df is not None and len(df):
                    return k, df
                return k, None
            except Exception:
                time.sleep(1 + attempt)
        return k, None

    out, failed = {}, []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(one, k) for k in keys]
        for i, fut in enumerate(as_completed(futs), 1):
            k, df = fut.result()
            if df is None:
                failed.append(k)
            else:
                out[k] = df
            if i % 25 == 0 or i == len(keys):
                print(f"  {label}: {i}/{len(keys)}", flush=True)
    return out, failed
