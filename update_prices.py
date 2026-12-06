"""실시간 가격만 새로 받아 docs/data/{kr,us}/prices.json 에 저장 (사이트에서 당겨서 새로고침할 때 실행).

  python update_prices.py kr | us | all
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from stock_ranker import live  # noqa: E402

DATA = ROOT / "docs" / "data"


def tickers_and_prev(m: str) -> tuple[list[str], dict[str, float]]:
    """추적 대상 종목(순위 대상 + 최근 가격이 있는 종목)과 마지막 종가."""
    h = json.loads((DATA / m / "history.json").read_text(encoding="utf-8"))
    prev = {}
    for t, arr in h["close"].items():
        vals = [v for v in arr if v is not None]
        if vals:
            prev[t] = vals[-1]
    return list(h["close"].keys()), prev


def update(m: str) -> int:
    tickers, prev = tickers_and_prev(m)
    print(f"[{m}] {len(tickers)}종목 실시간 가격 받는 중...", flush=True)
    prices = live.kr_prices(tickers) if m == "kr" else live.us_prices(tickers, prev)
    out = {"market": m.upper(), "generated_at": live.now_utc(), "prices": prices}
    (DATA / m / "prices.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")),
                                         encoding="utf-8")
    print(f"[{m}] {len(prices)}/{len(tickers)}종목 완료")
    return len(prices)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("market", choices=["kr", "us", "all"])
    a = p.parse_args(argv)
    ok = True
    for m in (["kr", "us"] if a.market == "all" else [a.market]):
        try:
            if update(m) == 0:
                ok = False
        except FileNotFoundError:
            print(f"[{m}] 아직 분석 결과가 없어 건너뜁니다.")
        except Exception as e:
            print(f"[{m}] 실패: {e}")
            ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
