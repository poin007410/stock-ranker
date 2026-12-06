"""국내(코스피·코스닥) 데이터.

- 기본 모드: 네이버 주가 + 현재 시가총액 상위 종목 (로그인 불필요)
- 확장 모드: 환경변수 KRX_ID / KRX_PW 가 있으면 pykrx로 시점별 시가총액 범위와 PER·PBR·배당 추가
"""
from __future__ import annotations

import os
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ..core.data import MarketData
from ..core.features import rebalance_dates
from .common import fetch_many

UNIVERSE_SIZE = 300
COST = 0.003  # 왕복: 매도 시 증권거래세 약 0.2% + 수수료·슬리피지
EXCLUDE_NAME = r"스팩|리츠|REIT|ETN|인프라"


def is_common_stock(code: str) -> bool:
    """보통주만 (우선주는 끝자리가 0이 아님)."""
    return isinstance(code, str) and len(code) == 6 and code.endswith("0")


def filter_listing(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df["Market"].astype(str).str.upper().str.startswith(("KOSPI", "KOSDAQ"))]
    df = df[df["Code"].map(is_common_stock)]
    df = df[~df["Name"].astype(str).str.contains(EXCLUDE_NAME, regex=True)]
    return df.sort_values("Marcap", ascending=False)


def _naver_prices(code: str, start: str) -> pd.DataFrame | None:
    import FinanceDataReader as fdr
    df = fdr.DataReader(code, start)
    if df is None or df.empty or "Close" not in df:
        return None
    return df[["Close", "Volume"]]


def _assemble(frames: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    close = pd.DataFrame({k: v["Close"] for k, v in frames.items()}).sort_index()
    vol = pd.DataFrame({k: v["Volume"] for k, v in frames.items()}).reindex_like(close)
    close = close.where(close > 0)
    return close, close * vol


def _basic(years: int) -> MarketData:
    import FinanceDataReader as fdr
    print("[국내] 상장 종목 목록 받는 중...")
    listing = filter_listing(fdr.StockListing("KRX")).head(UNIVERSE_SIZE)
    codes = listing["Code"].tolist()
    names = dict(zip(listing["Code"], listing["Name"]))
    start = (date.today() - timedelta(days=365 * years + 400)).isoformat()
    print(f"[국내] 시가총액 상위 {len(codes)}종목 주가 받는 중 (네이버)...")
    frames, failed = fetch_many(codes, lambda c: _naver_prices(c, start), label="주가")
    close, value = _assemble(frames)
    return MarketData(
        market="KR", close=close, value=value, names=names,
        universe=[c for c in codes if c in close.columns], cost=COST, failed=len(failed),
        dynamic_top=200,
        notes=[
            "기본 모드: 주가·거래량 지표만 사용했습니다. KRX 계정을 설정하면 PER·PBR·배당 지표가 추가됩니다 (README 참고).",
            "현재 시가총액 상위 300종목으로 과거를 검증했기 때문에, 그동안 상장폐지되거나 작아진 종목은 빠져 있습니다. "
            "이 때문에 과거 성과가 실제보다 좋게 나올 수 있습니다(생존 편향). "
            "이를 줄이려고 각 시점에 그 당시 거래대금 상위 200종목만 대상으로 삼았습니다.",
        ],
    )


def check_krx_login() -> None:
    """KRX 로그인을 직접 시도해서, 실패하면 KRX가 알려준 사유를 담아 예외를 낸다.
    (pykrx는 실패 사유를 보여주지 않아서 원인을 알 수 없기 때문)"""
    import requests
    from pykrx.website.comm.auth import LOGIN_PAGE, LOGIN_URL, USER_AGENT, warmup_krx_session

    raw_id, raw_pw = os.environ["KRX_ID"], os.environ["KRX_PW"]
    kid, kpw = raw_id.strip(), raw_pw.strip()
    # 붙여넣기로 섞인 공백·줄바꿈 제거 (pykrx도 같은 값을 쓰도록 환경변수도 고침)
    os.environ["KRX_ID"], os.environ["KRX_PW"] = kid, kpw
    print(f"[국내/확장] 아이디 {len(kid)}자 (공백 제거 전 {len(raw_id)}자), "
          f"비밀번호 {len(kpw)}자 (공백 제거 전 {len(raw_pw)}자), 아이디에 @ 포함: {'@' in kid}", flush=True)
    sess = requests.Session()
    warmup_krx_session(sess)
    payload = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": kid, "pw": kpw}
    headers = {"User-Agent": USER_AGENT, "Referer": LOGIN_PAGE}
    resp = sess.post(LOGIN_URL, data=payload, headers=headers, timeout=15)
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"KRX 로그인 응답을 읽을 수 없음 (HTTP {resp.status_code}). 해외 접속 차단일 수 있습니다.")
    code, msg = data.get("_error_code", ""), data.get("_error_message", "")
    if code == "CD011":  # 다른 곳에서 로그인 중 → 이어서 로그인
        payload["skipDup"] = "Y"
        data = sess.post(LOGIN_URL, data=payload, headers=headers, timeout=15).json()
        code, msg = data.get("_error_code", ""), data.get("_error_message", "")
    print(f"[국내/확장] KRX 로그인 응답: {code} {msg} (아이디 길이 {len(os.environ['KRX_ID'])}자)", flush=True)
    if code != "CD001":
        raise RuntimeError(f"KRX 로그인 실패 - KRX 응답: {msg or '사유 없음'} ({code or 'HTTP ' + str(resp.status_code)})")


def _krx(years: int) -> MarketData:
    """pykrx(로그인 필요)로 시점별 범위와 재무지표를 만든다."""
    check_krx_login()
    from pykrx import stock
    import FinanceDataReader as fdr

    start = date.today() - timedelta(days=365 * years + 400)
    cal = fdr.DataReader("005930", start.isoformat()).index  # 거래일 달력
    dates = rebalance_dates(cal)
    print(f"[국내/확장] KRX에서 {len(dates)}개 시점의 시가총액·재무지표 받는 중...")
    name_cache: dict[str, str] = {}
    universe, fund_rows = {}, []
    for i, d in enumerate(dates, 1):
        ds = d.strftime("%Y%m%d")
        cap = stock.get_market_cap(ds, market="ALL")
        fu = stock.get_market_fundamental(ds, market="ALL")
        if cap is None or cap.empty:
            continue
        cap = cap[[is_common_stock(t) for t in cap.index]].sort_values("시가총액", ascending=False)
        chosen = []
        for t in cap.index:
            if t not in name_cache:
                name_cache[t] = stock.get_market_ticker_name(t) or t
            if not pd.Series([name_cache[t]]).str.contains(EXCLUDE_NAME, regex=True).iloc[0]:
                chosen.append(t)
            if len(chosen) >= UNIVERSE_SIZE:
                break
        universe[d] = chosen
        j = cap.loc[chosen].join(fu, how="left")
        px = j["종가"].replace(0, np.nan)
        for t in chosen:
            row = j.loc[t]
            fund_rows.append((d, t, row.get("EPS", np.nan) / px[t], row.get("BPS", np.nan) / px[t],
                              row.get("DIV", np.nan) / 100, np.log(row["시가총액"]) if row["시가총액"] > 0 else np.nan))
        if i % 12 == 0 or i == len(dates):
            print(f"  시점: {i}/{len(dates)}", flush=True)
    if not universe:
        raise RuntimeError("KRX에서 데이터를 받지 못했습니다.")
    codes = sorted(set().union(*universe.values()))
    print(f"[국내/확장] {len(codes)}종목 주가 받는 중 (네이버)...")
    frames, failed = fetch_many(codes, lambda c: _naver_prices(c, start.isoformat()), label="주가")
    close, value = _assemble(frames)
    fund = pd.DataFrame(fund_rows, columns=["date", "ticker", "earnings_yield", "book_yield",
                                            "div_yield", "log_mcap"]).set_index(["date", "ticker"])
    return MarketData(
        market="KR", close=close, value=value, names=name_cache, universe=universe, cost=COST,
        fundamentals=fund, failed=len(failed),
        notes=[
            "확장 모드: KRX 데이터로 각 시점의 시가총액 상위 300종목과 PER·PBR·배당 지표를 사용했습니다.",
            "네이버에 주가가 남아 있지 않은 상장폐지 종목은 검증에서 빠졌을 수 있습니다.",
        ],
    )


def add_dart(md: MarketData) -> MarketData:
    """DART 키가 있으면 실적 지표(가치·수익성)를 붙인다. 실패해도 그대로 진행."""
    if not os.environ.get("DART_API_KEY"):
        return md
    try:
        from . import dart, sec
        from ..core.features import weekly_dates
        codes = list(md.close.columns)
        idx = md.close.index
        years = list(range(idx[0].year - 1, idx[-1].year + 1))
        print("[국내] DART 실적 받는 중...", flush=True)
        raw = dart.load_annual(codes, years)
        dates = sorted(set(rebalance_dates(idx)) | set(weekly_dates(idx)))
        fund = sec.build_fundamentals(md.close, dates, {c: c for c in codes}, sec.annual_features(raw))
        md.fundamentals = fund if md.fundamentals is None else md.fundamentals.join(
            fund.drop(columns=[c for c in fund.columns if c in md.fundamentals.columns]), how="outer")
        md.notes.append("DART 공시 실적(매출·이익·자산·자본)으로 저평가·수익성 지표를 계산했습니다. "
                        "그해 실적은 다음 해 4월 10일부터 반영해 미래 정보가 섞이지 않게 했습니다.")
    except Exception as e:
        print(f"[국내] DART 실적 실패: {e}")
        md.notes.append(f"DART 실적 지표를 받지 못해 제외했습니다: {e}")
    return md


def _load_prices(years: int = 10) -> MarketData:
    for k in ("KRX_ID", "KRX_PW"):  # 붙여넣을 때 섞인 앞뒤 공백·줄바꿈 제거
        if os.environ.get(k):
            os.environ[k] = os.environ[k].strip()
    if os.environ.get("KRX_ID") and os.environ.get("KRX_PW"):
        try:
            return _krx(years)
        except Exception as e:  # 로그인·사이트 변경 등
            print(f"[국내] 확장 모드 실패 ({e}). 기본 모드로 진행합니다.")
            md = _basic(years)
            md.notes.insert(0, f"KRX 확장 모드를 시도했지만 실패해 기본 모드로 실행했습니다: {e}")
            return md
    return _basic(years)


def load(years: int = 10) -> MarketData:
    return add_dart(_load_prices(years))
