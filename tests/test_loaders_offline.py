"""실제 사이트 대신 가짜 응답으로 로더의 데이터 조립 과정을 확인."""
import sys
import types

import numpy as np
import pandas as pd


def _px(n=600, seed=0):
    idx = pd.bdate_range(end="2026-12-04", periods=n)
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    return pd.DataFrame({"Close": c, "Volume": rng.integers(1000, 5000, n)}, index=idx)


def test_kr_basic_loader(monkeypatch):
    fdr = types.SimpleNamespace(
        StockListing=lambda m: pd.DataFrame({
            "Code": ["005930", "000660", "005935"], "Name": ["삼성전자", "SK하이닉스", "삼성전자우"],
            "Market": ["KOSPI"] * 3, "Marcap": [3, 2, 1]}),
        DataReader=lambda code, start: _px(seed=int(code[:3])) if code != "000660" else pd.DataFrame(),
    )
    monkeypatch.setitem(sys.modules, "FinanceDataReader", fdr)
    monkeypatch.delenv("KRX_ID", raising=False)
    from stock_ranker.markets import kr
    md = kr.load(years=2)
    assert list(md.close.columns) == ["005930"] and md.failed == 1
    assert md.universe == ["005930"] and md.names["005930"] == "삼성전자"
    assert (md.value > 0).all().all()


def test_us_loader(monkeypatch):
    fdr = types.SimpleNamespace(StockListing=lambda m: pd.DataFrame(
        {"Symbol": ["AAPL", "BRK.B", "ZZZZ"], "Security": ["Apple", "Berkshire", "Gone"]}))

    def download(tickers, **kw):
        cols = [t for t in tickers if t != "ZZZZ"]
        idx = pd.bdate_range(end="2026-12-04", periods=300, tz="America/New_York")
        close = pd.DataFrame(100.0, index=idx, columns=cols)
        close.iloc[:, :] += np.arange(300)[:, None]
        vol = pd.DataFrame(1000.0, index=idx, columns=cols)
        return pd.concat({"Close": close, "Volume": vol}, axis=1)

    monkeypatch.setitem(sys.modules, "FinanceDataReader", fdr)
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(download=download))
    from stock_ranker.markets import us
    md = us.load(years=2)
    assert set(md.close.columns) == {"AAPL", "BRK-B"} and md.failed == 1
    assert md.close.index.tz is None and md.names["BRK-B"] == "Berkshire"
    assert md.members(md.close.index[-1]) == ["AAPL", "BRK-B"]


def test_kr_krx_mode_loader(monkeypatch):
    codes = ["005930", "000660", "123450", "005935"]
    names = {"005930": "삼성전자", "000660": "SK하이닉스", "123450": "하나스팩", "005935": "삼성전자우"}
    fdr = types.SimpleNamespace(DataReader=lambda code, start: _px(n=900, seed=int(code[:3])))

    def cap(d, market="ALL"):
        return pd.DataFrame({"종가": [100.0] * 4, "시가총액": [4e12, 3e12, 2e12, 1e12],
                             "거래량": 1, "거래대금": 1, "상장주식수": 1}, index=codes)

    def fund(d, market="ALL"):
        return pd.DataFrame({"BPS": [50, 80, 1, 1], "PER": 1, "PBR": 1, "EPS": [10, -5, 1, 1],
                             "DIV": [2.0, 0, 0, 0], "DPS": 1}, index=codes)

    stock = types.SimpleNamespace(get_market_cap=cap, get_market_fundamental=fund,
                                  get_market_ticker_name=lambda t: names[t])
    monkeypatch.setitem(sys.modules, "FinanceDataReader", fdr)
    monkeypatch.setitem(sys.modules, "pykrx", types.SimpleNamespace(stock=stock))
    monkeypatch.setenv("KRX_ID", "x")
    monkeypatch.setenv("KRX_PW", "y")
    from stock_ranker.core.features import build_dataset
    from stock_ranker.markets import kr
    monkeypatch.setattr(kr, "check_krx_login", lambda: None)
    md = kr.load(years=2)
    assert md.fundamentals is not None and "확장 모드" in md.notes[0]
    d = md.close.index[-1]
    assert md.members(d) == ["005930", "000660"]
    ds = build_dataset(md)
    last = ds.loc[d]
    assert last.loc["005930", "earnings_yield"] == 0.1 and last.loc["000660", "earnings_yield"] == -0.05
    assert last.loc["005930", "r_book_yield"] == 0.5


def test_kr_krx_failure_falls_back(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("로그인 실패")
    fdr = types.SimpleNamespace(
        DataReader=lambda code, start: _px(),
        StockListing=lambda m: pd.DataFrame({"Code": ["005930"], "Name": ["삼성전자"],
                                             "Market": ["KOSPI"], "Marcap": [1]}))
    monkeypatch.setitem(sys.modules, "FinanceDataReader", fdr)
    monkeypatch.setitem(sys.modules, "pykrx", types.SimpleNamespace(
        stock=types.SimpleNamespace(get_market_cap=boom)))
    monkeypatch.setenv("KRX_ID", "x")
    monkeypatch.setenv("KRX_PW", "y")
    from stock_ranker.markets import kr
    monkeypatch.setattr(kr, "check_krx_login", lambda: None)
    md = kr.load(years=1)
    assert md.fundamentals is None and "실패" in md.notes[0]
