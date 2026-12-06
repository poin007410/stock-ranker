"""데이터 소스 접속 확인 (GitHub Actions에서 실행)."""
import json
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
SEC = {"User-Agent": "stock-ranker research poin007410@users.noreply.github.com"}
urls = [
    ("naver integration", "https://m.stock.naver.com/api/stock/005930/integration", UA),
    ("naver trend", "https://m.stock.naver.com/api/stock/005930/trend?pageSize=10", UA),
    ("naver trend2", "https://m.stock.naver.com/api/stock/005930/trend", UA),
    ("naver investor", "https://api.stock.naver.com/stock/005930/trend?pageSize=10", UA),
    ("naver frgn html", "https://finance.naver.com/item/frgn.naver?code=005930&page=200", UA),
    ("naver industry", "https://m.stock.naver.com/api/stocks/industry/278?page=1&pageSize=5", UA),
    ("sec frames", "https://data.sec.gov/api/xbrl/frames/us-gaap/NetIncomeLoss/USD/CY2019.json", SEC),
    ("sec frames shares", "https://data.sec.gov/api/xbrl/frames/us-gaap/WeightedAverageNumberOfDilutedSharesOutstanding/shares/CY2019.json", SEC),
    ("sec tickers", "https://www.sec.gov/files/company_tickers.json", SEC),
    ("sp500 hist", "https://raw.githubusercontent.com/fja05680/sp500/master/S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv", UA),
]
for name, url, h in urls:
    try:
        r = requests.get(url, headers=h, timeout=20)
        t = r.text
        print(f"### {name} {r.status_code} len={len(t)}")
        try:
            j = r.json()
            if isinstance(j, dict):
                print("keys:", list(j.keys())[:25])
                for k in ("totalInfos", "industryCode", "dealTrendInfos", "data"):
                    if k in j:
                        v = j[k]
                        print(k, json.dumps(v[:3] if isinstance(v, list) else v, ensure_ascii=False)[:600])
            elif isinstance(j, list):
                print("list", len(j), json.dumps(j[:2], ensure_ascii=False)[:800])
        except Exception:
            print(t[:300].replace("\n", " "))
    except Exception as e:
        print(f"### {name} ERROR {e}")
try:
    import FinanceDataReader as fdr
    d = fdr.StockListing("KRX-DESC")
    print("### KRX-DESC", d.shape, list(d.columns)); print(d.head(3).to_string())
except Exception as e:
    print("### KRX-DESC ERROR", e)
