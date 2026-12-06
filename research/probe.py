"""데이터 소스 접속 확인 2차: 네이버 수급 과거 데이터 범위."""
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
def show(name, url):
    r = requests.get(url, headers=UA, timeout=20)
    try:
        j = r.json()
        if isinstance(j, list):
            print(f"### {name} {r.status_code} n={len(j)} first={j[0].get('bizdate') if j else None} last={j[-1].get('bizdate') if j else None}")
        else:
            print(f"### {name} {r.status_code} {str(j)[:200]}")
    except Exception:
        print(f"### {name} {r.status_code} {r.text[:160]!r}")

base = "https://m.stock.naver.com/api/stock/005930/trend"
for q in ("pageSize=60", "pageSize=200", "pageSize=1000", "pageSize=60&bizdate=20180105", "pageSize=60&page=50"):
    show(q, f"{base}?{q}")
