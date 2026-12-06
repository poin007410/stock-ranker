"""사이트 데이터 갱신 (GitHub Actions가 매일 실행). 직접 실행도 가능:

  python update_site.py kr          # 국내
  python update_site.py us          # 미국
  python update_site.py all --demo  # 가짜 데이터로 사이트 체험용 데이터 만들기
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from stock_ranker.site import build_site_data  # noqa: E402


def load_market(market: str, years: int, demo: bool):
    if demo:
        from stock_ranker.demo import make_market
        md = make_market(n_tickers=150, n_days=252 * years, seed=7 if market == "kr" else 11,
                         with_fundamentals=(market == "kr"), market=market.upper(),
                         end=pd.Timestamp.today().normalize() - pd.offsets.BDay(1))
        md.notes.insert(0, "체험 모드: 실제 주식이 아닌 가짜 데이터입니다.")
        return md
    if market == "kr":
        from stock_ranker.markets import kr
        return kr.load(years)
    from stock_ranker.markets import us
    return us.load(years, pit=True)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("market", choices=["kr", "us", "all"])
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--years", type=int, default=10)
    p.add_argument("--demo", action="store_true")
    p.add_argument("--out", default=str(ROOT / "docs" / "data"))
    a = p.parse_args(argv)
    markets = ["kr", "us"] if a.market == "all" else [a.market]
    failed = []
    for m in markets:
        try:
            md = load_market(m, a.years, a.demo)
            build_site_data(md, Path(a.out) / m, top_n=a.top)
        except Exception as e:  # 한 시장이 실패해도 다른 시장은 진행
            print(f"[{m}] 실패: {e}")
            failed.append(m)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
