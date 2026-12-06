"""뉴스·컨센서스 소스 확인."""
import json
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
def show(name, url):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        print(f"### {name} {r.status_code} len={len(r.text)}")
        print(r.text[:900].replace("\n", " "))
    except Exception as e:
        print(f"### {name} ERROR {e}")

j = requests.get("https://m.stock.naver.com/api/stock/005930/integration", headers=UA, timeout=20).json()
print("### consensusInfo", json.dumps(j.get("consensusInfo"), ensure_ascii=False)[:600])
print("### researches", json.dumps(j.get("researches"), ensure_ascii=False)[:600])
show("naver news stock", "https://m.stock.naver.com/api/news/stock/005930?pageSize=10&page=1")
show("naver news list", "https://m.stock.naver.com/api/news/list?stockCode=005930&pageSize=10")
import yfinance as yf
t = yf.Ticker("AAPL")
info = t.info
print("### yf info", {k: info.get(k) for k in ("targetMeanPrice", "targetMedianPrice", "recommendationMean", "numberOfAnalystOpinions", "currentPrice")})
try:
    n = t.news
    print("### yf news", len(n), json.dumps(n[:2], ensure_ascii=False)[:900])
except Exception as e:
    print("### yf news ERROR", e)
try:
    print("### yf upgrades", t.upgrades_downgrades.head(3).to_string())
except Exception as e:
    print("### yf upgrades ERROR", e)
