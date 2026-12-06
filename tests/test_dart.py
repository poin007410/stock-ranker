from stock_ranker.markets.dart import parse_multi


def test_parse_multi_prefers_consolidated():
    rows = [
        {"stock_code": "005930", "fs_div": "OFS", "account_nm": "당기순이익", "thstrm_amount": "100"},
        {"stock_code": "005930", "fs_div": "CFS", "account_nm": "당기순이익", "thstrm_amount": "1,500"},
        {"stock_code": "005930", "fs_div": "CFS", "account_nm": "자본총계", "thstrm_amount": "9,000"},
        {"stock_code": "000660", "fs_div": "OFS", "account_nm": "매출액", "thstrm_amount": "-"},
        {"stock_code": "000660", "fs_div": "OFS", "account_nm": "기타", "thstrm_amount": "5"},
    ]
    df = parse_multi(rows)
    assert df.loc["005930", "ni"] == 1500 and df.loc["005930", "equity"] == 9000
    assert df.loc["000660"].isna().all()
