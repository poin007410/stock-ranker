"""국내 실적 지표: 금융감독원 DART 공시(OpenAPI). 환경변수 DART_API_KEY 필요.

- 다중회사 주요계정(사업보고서): 매출액, 영업이익, 당기순이익, 자산·부채·자본총계 (연결 우선)
- 주식의 총수 현황: 보통주 발행주식수 (시가총액 → PER·PBR 계산용)
미래 정보를 막기 위해 Y년 사업보고서 값은 다음 해 4월 10일부터 쓴다 (제출 기한 3월 말).
받은 원자료는 cache/kr_dart.csv.gz 에 저장해서 다시 받지 않는다.
"""
from __future__ import annotations

import io
import os
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pandas as pd

BASE = "https://opendart.fss.or.kr/api"
CACHE = Path(__file__).resolve().parents[2] / "cache" / "kr_dart.csv.gz"
ACCOUNTS = {"매출액": "rev", "영업이익": "op", "당기순이익": "ni", "자산총계": "assets", "자본총계": "equity"}


def _key() -> str:
    k = os.environ.get("DART_API_KEY", "").strip()
    if not k:
        raise RuntimeError("DART_API_KEY가 설정되지 않았습니다.")
    return k


def _amount(x):
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return np.nan


_warned = set()
_fails: dict[str, int] = {}
MAX_FAILS = 15  # 같은 종류 요청이 연속으로 이만큼 실패하면 그 요청은 포기


def _getjson(session, path: str, params: dict) -> dict | None:
    """DART 요청. JSON이 아니면 응답 앞부분을 한 번 기록하고 재시도."""
    if _fails.get(path, 0) >= MAX_FAILS:
        return None
    for attempt in range(2):
        try:
            r = session.get(f"{BASE}/{path}", params={"crtfc_key": _key(), **params}, timeout=30)
        except Exception:
            time.sleep(1)
            continue
        try:
            j = r.json()
            _fails[path] = 0
            return j
        except ValueError:
            if path not in _warned:
                _warned.add(path)
                print(f"  DART {path} 응답이 JSON이 아님 (HTTP {r.status_code}): {r.text[:200]!r}", flush=True)
            time.sleep(1)
    _fails[path] = _fails.get(path, 0) + 1
    if _fails[path] == MAX_FAILS:
        print(f"  DART {path} 연속 실패 {MAX_FAILS}회 → 이 요청은 건너뜁니다", flush=True)
    return None


def corp_codes(session) -> dict[str, str]:
    """종목코드(6자리) → DART 고유번호."""
    r = session.get(f"{BASE}/corpCode.xml", params={"crtfc_key": _key()}, timeout=60)
    if not r.content.startswith(b"PK"):
        raise RuntimeError(f"DART 고유번호 목록을 받지 못함: {r.text[:200]}")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    root = ElementTree.fromstring(z.read(z.namelist()[0]))
    out = {}
    for el in root.iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        if sc:
            out[sc] = el.findtext("corp_code").strip()
    return out


def parse_multi(rows: list[dict]) -> pd.DataFrame:
    """다중회사 주요계정 응답 → 종목별 값 (연결 재무제표 우선, 없으면 별도)."""
    recs = {}
    for r in rows:
        key = ACCOUNTS.get(str(r.get("account_nm", "")).strip())
        if not key:
            continue
        sc = str(r.get("stock_code", "")).strip()
        prio = 0 if r.get("fs_div") == "CFS" else 1
        cur = recs.setdefault(sc, {})
        if key not in cur or prio < cur[key][0]:
            cur[key] = (prio, _amount(r.get("thstrm_amount")))
    return pd.DataFrame({sc: {k: v[1] for k, v in d.items()} for sc, d in recs.items()}).T


def fetch_year(session, corp_map: dict[str, str], codes: list[str], year: int) -> pd.DataFrame:
    ids = [corp_map[c] for c in codes if c in corp_map]
    parts = []
    for i in range(0, len(ids), 20):
        j = _getjson(session, "fnlttMultiAcnt.json",
                     {"corp_code": ",".join(ids[i:i + 20]), "bsns_year": str(year), "reprt_code": "11011"})
        if j and j.get("status") == "000":
            parts.append(parse_multi(j.get("list", [])))
        elif j and j.get("status") not in ("013",):  # 013 = 데이터 없음
            print(f"  DART 주요계정 {year}년: {j.get('status')} {j.get('message')}", flush=True)
        time.sleep(0.2)
    df = pd.concat(parts) if parts else pd.DataFrame()
    # 발행주식수 (보통주)
    shares = {}
    for c in codes:
        if c not in corp_map:
            continue
        j = _getjson(session, "stockTotqySttus.json",
                     {"corp_code": corp_map[c], "bsns_year": str(year), "reprt_code": "11011"})
        if not j:
            continue
        for r in j.get("list", []) if j.get("status") == "000" else []:
            if "보통" in str(r.get("se", "")):
                shares[c] = _amount(r.get("istc_totqy"))
        time.sleep(0.12)
    print(f"  DART {year}년: 재무 {len(df)}종목, 주식수 {len(shares)}종목", flush=True)
    df = df.reindex(sorted(set(df.index) | set(shares)))
    df["shares"] = pd.Series(shares)
    return df.assign(year=year)


def load_annual(codes: list[str], years: list[int]) -> pd.DataFrame:
    """(code, year) 인덱스의 원자료. 캐시에 없는 연도·종목만 새로 받는다. 올해·작년은 매번 다시 확인."""
    import requests
    s = requests.Session()
    cache = pd.read_csv(CACHE, dtype={"code": str}) if CACHE.exists() else pd.DataFrame(columns=["code", "year"])
    recent = {max(years), max(years) - 1}
    have = {(c, int(y)) for c, y in zip(cache["code"], cache["year"])}
    corp_map = corp_codes(s)
    new = []
    for y in years:
        todo = [c for c in codes if (c, y) not in have or y in recent]
        if not todo:
            continue
        print(f"  DART {y}년 {len(todo)}종목 받는 중...", flush=True)
        df = fetch_year(s, corp_map, todo, y)
        new.append(df.rename_axis("code").reset_index())
    allr = pd.concat([cache] + new, ignore_index=True) if new else cache
    allr = allr.drop_duplicates(["code", "year"], keep="last")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    allr.to_csv(CACHE, index=False, compression="gzip")
    allr = allr[allr["code"].isin(codes)]
    return allr.set_index(["code", "year"]).sort_index()
