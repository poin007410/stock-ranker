"""실행: python run.py kr   또는   python run.py us

옵션:
  --top 20       추천 종목 수
  --years 10     사용할 과거 데이터 기간(년)
  --refresh      오늘 받은 데이터가 있어도 새로 받기
  --demo         인터넷 없이 가짜 데이터로 체험
"""
from __future__ import annotations

import argparse
import sys
import time
import webbrowser

import pandas as pd
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from stock_ranker.core import backtest as bt  # noqa: E402
from stock_ranker.core.features import build_dataset  # noqa: E402
from stock_ranker.core.models import FactorModel, LGBModel  # noqa: E402
from stock_ranker.core.report import render_html  # noqa: E402
from stock_ranker.markets import common  # noqa: E402

MODELS = {"점수표": FactorModel, "머신러닝": LGBModel}


def get_data(market: str, years: int, refresh: bool, demo: bool):
    if demo:
        from stock_ranker.demo import make_market
        md = make_market(n_tickers=150, n_days=252 * years, seed=7,
                         with_fundamentals=(market == "kr"), market=market.upper(),
                         end=pd.Timestamp.today().normalize() - pd.offsets.BDay(1))
        md.notes.insert(0, "체험 모드: 실제 주식이 아닌 가짜 데이터로 만든 리포트입니다.")
        return md
    cache_dir = ROOT / "data"
    if not refresh:
        md = common.load_cache(cache_dir, market)
        if md is not None:
            print("오늘 받아 둔 데이터를 사용합니다. (새로 받으려면 --refresh)")
            return md
    if market == "kr":
        from stock_ranker.markets import kr
        md = kr.load(years)
    else:
        from stock_ranker.markets import us
        md = us.load(years, pit=True)
    common.save_cache(cache_dir, market, md)
    return md


def load_krx_account():
    """krx_account.txt 에 KRX_ID=..., KRX_PW=... 가 있으면 환경변수로 설정 (확장 모드)."""
    import os
    f = ROOT / "krx_account.txt"
    if not f.exists() or (os.environ.get("KRX_ID") and os.environ.get("KRX_PW")):
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip() in ("KRX_ID", "KRX_PW") and v.strip():
                os.environ[k.strip()] = v.strip()


def main(argv=None):
    p = argparse.ArgumentParser(description="국내/미국 주식 추천 종목 리포트")
    p.add_argument("market", choices=["kr", "us"], help="kr=국내, us=미국")
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--years", type=int, default=10)
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--no-open", action="store_true", help="리포트를 브라우저로 자동으로 열지 않기")
    a = p.parse_args(argv)

    t0 = time.time()
    load_krx_account()
    md = get_data(a.market, a.years, a.refresh, a.demo)
    print(f"데이터: {md.close.shape[1]}종목, {md.close.index[0]:%Y-%m-%d} ~ {md.close.index[-1]:%Y-%m-%d}")

    print("지표 계산 중...")
    ds = build_dataset(md)

    results, summaries = {}, {}
    for name, factory in MODELS.items():
        print(f"과거 검증 중: {name}...")
        results[name] = bt.walk_forward(ds, factory, cost=md.cost, top_n=a.top)
        summaries[name] = bt.summarize(results[name])
        s = summaries[name]
        if s["months"]:
            print(f"  적중률 {s['hit_rate']*100:.1f}% | 연평균 초과수익 {s['ann_excess']*100:+.1f}% | "
                  f"IC {s['ic_mean']:.3f} ({s['months']}개월)")
        else:
            print("  검증할 기간이 부족합니다 (최소 3년 + 1개월 데이터 필요).")

    winner, warning = bt.pick_winner(summaries)
    print(f"이번 추천에 사용할 방식: {winner}")
    picks = bt.current_picks(ds, MODELS[winner], md.names, top_n=a.top)

    tag = "demo_" if a.demo else ""
    asof = picks["date"].iloc[0]
    out = ROOT / "reports" / f"{tag}{a.market}_{asof:%Y-%m-%d}.html"
    render_html(md, results, summaries, winner, warning, picks, out)
    picks.drop(columns=["date"]).to_csv(out.with_suffix(".csv"), index=False, encoding="utf-8-sig")

    print("\n추천 종목 상위 10:")
    for _, r in picks.head(10).iterrows():
        print(f"  {r['rank']:>2}. {r['name']} ({r['ticker']})")
    print(f"\n리포트: {out}\n(완료: {time.time() - t0:.0f}초)")
    if not a.no_open:
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
