"""매일 기록 + 지금까지의 기록 평가 (GitHub Actions가 실행).

  python record.py kr | us
결과: research/forward/{시장}/{날짜}.csv, research/forward/{시장}/report.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from stock_ranker import forward  # noqa: E402


def main():
    m = sys.argv[1]
    data = ROOT / "docs" / "data" / m
    latest = json.loads((data / "latest.json").read_text(encoding="utf-8"))
    out_dir = ROOT / "research" / "forward" / m
    out_dir.mkdir(parents=True, exist_ok=True)
    snap = forward.record(m, latest)
    snap.to_csv(out_dir / f"{latest['asof']}.csv", index=False, encoding="utf-8")

    files = sorted(out_dir.glob("*.csv"))
    snaps = pd.concat([pd.read_csv(f, dtype={"ticker": str}) for f in files], ignore_index=True)
    snaps = snaps.sort_values("recorded_at").drop_duplicates(["date", "ticker"], keep="last")
    history = json.loads((data / "history.json").read_text(encoding="utf-8"))
    rep = forward.evaluate(snaps, history)
    (out_dir / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{m}] 기록 {rep['recorded_days']}일, 평가 가능 {rep['evaluable_days']}일")
    for k, v in rep["signals"].items():
        if v["days"]:
            print(f"  {v['name']}: IC {v['ic_mean']:.4f} t {v['ic_t'] if v['ic_t'] is None else round(v['ic_t'], 2)} ({v['days']}일)")


if __name__ == "__main__":
    main()
