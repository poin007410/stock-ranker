"""시장 데이터 컨테이너."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class MarketData:
    market: str                      # "KR" or "US"
    close: pd.DataFrame              # 날짜 x 종목, 수정주가
    value: pd.DataFrame              # 날짜 x 종목, 거래대금(가격 x 거래량)
    names: dict[str, str]            # 종목코드 -> 종목명
    universe: dict | list            # 고정 목록(list) 또는 {날짜: [종목...]} (시점별)
    cost: float                      # 왕복 거래비용 (예: 0.003)
    fundamentals: pd.DataFrame | None = None  # (date, ticker) 인덱스, 재무지표 열
    notes: list[str] = field(default_factory=list)  # 리포트에 표시할 한계/모드 설명
    failed: int = 0                  # 다운로드 실패 종목 수
    # 현재 종목 목록으로 과거를 검증할 때의 착시(생존 편향)를 줄이기 위해,
    # 각 시점에 그 당시 거래대금 상위 N종목만 대상으로 삼는다. None이면 사용 안 함.
    dynamic_top: int | None = None
    sectors: dict[str, str] | None = None   # 종목 -> 업종 (업종 내 비교용)

    def members(self, date: pd.Timestamp) -> list[str]:
        """해당 날짜의 투자 대상 종목(그날 가격이 있는 종목만)."""
        if isinstance(self.universe, dict):
            keys = [k for k in self.universe if k <= date]
            if not keys:
                return []
            base = self.universe[max(keys)]
        else:
            base = self.universe
        if date not in self.close.index:
            return []
        row = self.close.loc[date]
        return [t for t in base if t in row.index and pd.notna(row[t])]
