"""HTML 리포트 (인터넷 없이 열리는 단일 파일, 그래프는 SVG로 직접 그림)."""
from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd

from .data import MarketData

COLORS = {"점수표": "#2563eb", "머신러닝": "#ea580c", "시장 평균": "#9ca3af"}
MARKET_TITLE = {"KR": "국내 주식", "US": "미국 주식"}


def _pct(x, digits=1, sign=False):
    if x is None or pd.isna(x):
        return "-"
    return f"{x * 100:{'+' if sign else ''}.{digits}f}%"


def _equity_svg(results: dict[str, pd.DataFrame], width=760, height=300) -> str:
    series = {}
    base = None
    for name, res in results.items():
        if res.empty:
            continue
        s = (1 + res.set_index("date")["net_ret"]).cumprod()
        series[name] = s
        if base is None:
            base = res.set_index("date")["mkt_ret"]
    if not series:
        return "<p>검증 기간이 부족해 그래프를 그릴 수 없습니다.</p>"
    series["시장 평균"] = (1 + base).cumprod()
    dates = sorted(set().union(*[s.index for s in series.values()]))
    x0, x1 = dates[0].value, dates[-1].value
    allv = np.concatenate([s.values for s in series.values()] + [np.array([1.0])])
    lo, hi = float(np.nanmin(allv)), float(np.nanmax(allv))
    pad = (hi - lo) * 0.08 or 0.1
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 56, 16, 16, 36
    W, Hh = width - L - R, height - T - B

    def px(d):
        return L + (d.value - x0) / max(1, x1 - x0) * W

    def py(v):
        return T + (hi - v) / (hi - lo) * Hh

    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="누적 수익 그래프">']
    for v in np.linspace(lo, hi, 5):
        y = py(v)
        parts.append(f'<line x1="{L}" x2="{width-R}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e5e7eb"/>')
        parts.append(f'<text x="{L-6}" y="{y+4:.1f}" font-size="11" text-anchor="end" fill="#6b7280">'
                     f'{(v-1)*100:+.0f}%</text>')
    years = sorted({d.year for d in dates})
    for yr in years:
        d = pd.Timestamp(f"{yr}-01-01")
        if dates[0] <= d <= dates[-1]:
            x = px(d)
            parts.append(f'<text x="{x:.1f}" y="{height-12}" font-size="11" text-anchor="middle" '
                         f'fill="#6b7280">{yr}</text>')
    y1 = py(1.0)
    parts.append(f'<line x1="{L}" x2="{width-R}" y1="{y1:.1f}" y2="{y1:.1f}" stroke="#9ca3af" '
                 f'stroke-dasharray="3 3"/>')
    for name, s in series.items():
        pts = " ".join(f"{px(d):.1f},{py(v):.1f}" for d, v in s.items())
        dash = ' stroke-dasharray="5 4"' if name == "시장 평균" else ""
        parts.append(f'<polyline fill="none" stroke="{COLORS.get(name, "#111")}" stroke-width="2"'
                     f'{dash} points="{pts}"/>')
    parts.append("</svg>")
    legend = " ".join(
        f'<span class="lg"><i style="background:{COLORS.get(n, "#111")}"></i>{html.escape(n)} '
        f'({(s.iloc[-1]-1)*100:+.0f}%)</span>' for n, s in series.items())
    return "".join(parts) + f'<div class="legend">{legend}</div>'


def _summary_card(name: str, s: dict, winner: str) -> str:
    badge = '<span class="badge">이번 추천에 사용</span>' if name == winner else ""
    period = (f"{s['start']:%Y-%m} ~ {s['end']:%Y-%m} ({s['months']}개월)"
              if s.get("months") else "검증 기간 부족")
    rows = [
        ("검증 기간", period),
        ("적중률", f"{_pct(s['hit_rate'])} <small>뽑은 종목 중 다음 달 시장 평균을 이긴 비율</small>"),
        ("시장을 이긴 달", f"{_pct(s['beat_rate'], 0)} <small>거래비용 반영</small>"),
        ("연평균 수익률", f"{_pct(s['ann_port'])} <small>시장 평균 {_pct(s['ann_mkt'])}</small>"),
        ("연평균 초과수익", f"<b>{_pct(s['ann_excess'], sign=True)}</b>"),
        ("예측 상관(IC)", f"{s['ic_mean']:.3f} <small>0보다 크면 예측력 있음, 0.03 이상이면 양호</small>"
                       if pd.notna(s.get("ic_mean")) else "-"),
    ]
    body = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)
    return (f'<div class="card" style="border-top:4px solid {COLORS.get(name)}">'
            f"<h3>{html.escape(name)} {badge}</h3><table class='kv'>{body}</table></div>")


def render_html(md: MarketData, results: dict[str, pd.DataFrame], summaries: dict[str, dict],
                winner: str, warning: str | None, picks: pd.DataFrame, out_path: Path) -> Path:
    title = MARKET_TITLE.get(md.market, md.market)
    asof = pd.Timestamp(picks["date"].iloc[0]) if len(picks) else md.close.index[-1]
    score_label = "상위 20% 확률" if winner == "머신러닝" else "점수(0~100)"
    trs = []
    for _, r in picks.iterrows():
        sc = _pct(r["score"], 0) if winner == "머신러닝" else f"{r['score']*100:.0f}"
        trs.append(
            f"<tr><td class='c'>{r['rank']}</td><td><b>{html.escape(str(r['name']))}</b>"
            f"<br><small>{html.escape(str(r['ticker']))}</small></td><td class='c'>{sc}</td>"
            f"<td class='n'>{_pct(r['ret_1m'], sign=True)}</td><td class='n'>{_pct(r['ret_6m'], sign=True)}</td>"
            f"<td class='n'>{_pct(r['vol_60'], 0)}</td><td>{html.escape(r['reasons'])}</td></tr>")
    warn_html = f'<div class="warn">⚠️ {html.escape(warning)}</div>' if warning else ""
    notes = list(md.notes)
    if md.failed:
        notes.append(f"데이터를 받지 못한 종목 {md.failed}개는 제외했습니다.")
    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
    cards = "".join(_summary_card(n, summaries[n], winner) for n in summaries)

    doc = f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} 추천 종목 리포트 {asof:%Y-%m-%d}</title>
<style>
body{{font-family:-apple-system,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;
 max-width:1000px;margin:24px auto;padding:0 16px;color:#111827;line-height:1.5}}
h1{{font-size:24px;margin:0 0 4px}} h2{{font-size:18px;margin:32px 0 8px}} h3{{margin:0 0 8px;font-size:16px}}
.sub{{color:#6b7280}} small{{color:#6b7280}}
table{{border-collapse:collapse;width:100%}} .picks td,.picks th{{border-bottom:1px solid #e5e7eb;padding:8px 6px;
 font-size:14px;vertical-align:top}} .picks th{{background:#f9fafb;text-align:left}}
.picks td:nth-child(2){{white-space:nowrap}} .c{{text-align:center}} .n{{text-align:right;white-space:nowrap}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}}
.card{{border:1px solid #e5e7eb;border-radius:8px;padding:12px 14px}}
.kv th{{text-align:left;font-weight:500;color:#374151;padding:4px 8px 4px 0;width:110px;vertical-align:top;font-size:14px}}
.kv td{{padding:4px 0;font-size:14px}}
.badge{{background:#dcfce7;color:#166534;font-size:12px;padding:2px 8px;border-radius:99px;margin-left:6px}}
.warn{{background:#fef3c7;border:1px solid #f59e0b;padding:10px 12px;border-radius:8px;margin:12px 0}}
.legend{{font-size:13px;margin-top:4px}} .lg{{margin-right:14px}}
.lg i{{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:5px}}
.foot{{color:#6b7280;font-size:13px;margin-top:32px;border-top:1px solid #e5e7eb;padding-top:12px}}
</style></head><body>
<h1>{title} 추천 종목 리포트</h1>
<div class="sub">{asof:%Y년 %m월 %d일} 종가 기준 · 향후 약 1개월(21거래일) 동안 시장 평균보다 더 오를 가능성 순위 ·
사용한 방식: <b>{html.escape(winner)}</b></div>
{warn_html}
<h2>추천 종목 상위 {len(picks)}</h2>
<table class="picks"><tr><th class='c'>순위</th><th>종목</th><th class='c'>{score_label}</th><th class='n'>1개월</th>
<th class='n'>6개월</th><th class='n'>변동성(연)</th><th>뽑힌 이유</th></tr>{''.join(trs)}</table>

<h2>과거 검증 성적표</h2>
<p class="sub">과거 매달 말, <b>그 시점에 알 수 있던 정보만으로</b> 상위 {int(picks['rank'].max()) if len(picks) else 20}종목을
골라 한 달 보유했다고 가정한 결과입니다. 종목 교체 시 거래비용(왕복 {md.cost*100:.1f}%)을 뺐습니다.</p>
<div class="cards">{cards}</div>
<h2>누적 수익 (거래비용 반영)</h2>
{_equity_svg(results)}

<h2>이 리포트를 읽을 때 알아둘 점</h2>
<ul>{notes_html}
<li>"적중률"이 50%를 조금만 넘어도 의미가 있습니다. 주가 예측에서 60% 이상이 꾸준히 나오는 경우는 거의 없습니다.</li>
<li>과거에 통했던 패턴이 앞으로도 통한다는 보장은 없습니다. 특정 달에는 시장보다 크게 뒤처질 수 있습니다.</li>
<li>20종목에 나눠 담는 것을 전제로 한 검증입니다. 한두 종목만 고르면 결과가 훨씬 들쭉날쭉합니다.</li>
</ul>
<div class="foot">이 리포트는 공부와 참고를 위한 자료이며 투자 권유가 아닙니다. 투자 판단과 그 결과의 책임은 본인에게 있습니다.</div>
</body></html>"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return out_path
