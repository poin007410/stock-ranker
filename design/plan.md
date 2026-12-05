# 종목 순위 프로그램 구현 플랜

**Goal:** KR/US 각각 매달 향후 21거래일 초과수익 가능성 상위 20종목을 뽑고, 점수표(A) vs LightGBM(B)을 walk-forward로 검증해 HTML 리포트로 보여주는 CLI.
**Architecture:** 시장별 로더가 `MarketData`(wide 가격/거래대금, 시점별 범위, 선택적 재무지표)를 만들고, 공통 엔진이 특징→라벨→백테스트→리포트를 처리.
**Tech Stack:** Python 3.10+, pandas, numpy, lightgbm, scipy, FinanceDataReader, pykrx(선택), yfinance.
**Spec:** docs/design.md

## Global Constraints
- 보유기간 H=21거래일, 상위 N=20, 월말 리밸런싱, 최소 학습 3년, 12개월마다 재학습.
- 거래비용 왕복 KR 0.3%, US 0.1% (교체된 비중에만 부과).
- 학습 표본은 label_end_date <= 예측일 인 것만(엠바고).
- 모든 사용자 출력은 한국어. Windows/Mac 동작(경로는 pathlib).

## Review Focus
1. 예측 시점에 미래 데이터가 섞이지 않을 것 → test_no_lookahead_training_dates
2. 상장 직후라 이력 부족한 종목 → NaN 특징이어도 크래시 없이 점수화 (test_short_history)
3. 범위 내 종목 수가 N보다 적은 날짜 → 가능한 만큼만 선택 (test_small_universe)
4. 두 모델 모두 IC<=0 → 점수표로 fallback + 경고 문구 (test_winner_fallback)
5. 데이터 다운로드 일부 실패(티커 하나) → 건너뛰고 진행 (로더 try/except, 리포트에 실패 수 표기)

## Files
- `stock_ranker/core/data.py` — `MarketData` dataclass
- `stock_ranker/core/features.py` — `build_dataset(md, dates) -> DataFrame`
- `stock_ranker/core/models.py` — `FactorModel`, `LGBModel` (fit/score)
- `stock_ranker/core/backtest.py` — `walk_forward`, `summarize`, `pick_winner`, `current_picks`
- `stock_ranker/core/report.py` — `render_html`, SVG 차트
- `stock_ranker/markets/kr.py`, `us.py` — `load(cache_dir, years, refresh) -> MarketData`
- `run.py` — CLI
- `tests/` — 합성 데이터 테스트

## Tasks
1. data+features (+tests: 라벨 정확성, 순위 0~1, short history)
2. models (+tests: 신호 있는 합성 데이터에서 양의 IC)
3. backtest (+tests: no-lookahead, small universe, fallback)
4. report (+test: HTML 생성, 한글 포함)
5. markets loaders (오프라인 단위 테스트는 파싱 함수만)
6. run.py + README(한국어 설치·실행 안내) + 실행 스크립트, 합성 데이터 end-to-end 실행 확인
