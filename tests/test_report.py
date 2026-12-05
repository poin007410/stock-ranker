from stock_ranker.core import backtest as bt
from stock_ranker.core.features import build_dataset
from stock_ranker.core.models import FactorModel
from stock_ranker.core.report import render_html
from tests.synth import make_market


def test_render_html(tmp_path):
    md = make_market(n_tickers=40, n_days=1300)
    md.notes.append("테스트용 가짜 데이터입니다.")
    ds = build_dataset(md)
    res = bt.walk_forward(ds, FactorModel, cost=0.003, top_n=10)
    results = {"점수표": res, "머신러닝": res}
    sums = {k: bt.summarize(v) for k, v in results.items()}
    picks = bt.current_picks(ds, FactorModel, md.names, top_n=10)
    out = tmp_path / "r.html"
    render_html(md, results, sums, "점수표", "경고 문구", picks, out)
    html = out.read_text(encoding="utf-8")
    assert "<svg" in html and "추천 종목" in html and "경고 문구" in html
    assert "테스트용 가짜 데이터입니다." in html
    assert picks["name"].iloc[0] in html
