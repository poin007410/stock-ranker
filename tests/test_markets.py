import pandas as pd

from stock_ranker.markets.kr import filter_listing, is_common_stock
from stock_ranker.markets.us import normalize_symbol


def test_kr_filter_listing():
    df = pd.DataFrame({
        "Code": ["005930", "005935", "123450", "234560", "345670", "0001A0"],
        "Name": ["삼성전자", "삼성전자우", "하나스팩1호", "맥쿼리리츠", "코넥스社", "신규종목"],
        "Market": ["KOSPI", "KOSPI", "KOSDAQ", "KOSPI", "KONEX", "KOSDAQ GLOBAL"],
        "Marcap": [100, 90, 80, 70, 60, 50],
    })
    out = filter_listing(df)
    assert out["Code"].tolist() == ["005930", "0001A0"]
    assert not is_common_stock("005935")


def test_us_symbol():
    assert normalize_symbol("BRK.B") == "BRK-B"
    assert normalize_symbol(" aapl ") == "AAPL"
