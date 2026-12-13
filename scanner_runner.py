# tsetmc_client.py
import requests, time, random

BASE = "https://cdn.tsetmc.com/api"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://cdn.tsetmc.com/",
}

def _get(path, retries=3):
    for i in range(retries):
        try:
            r = requests.get(BASE + path, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                txt = r.text
                if "مسدود" in txt or "دسترسی شما" in txt or "General Error" in txt:
                    raise RuntimeError("soft-block")
                return r.json()
        except Exception:
            pass
        time.sleep(2 ** i + random.random())
    return None

def get_market_watch():
    """همه نمادهای بازار نقدی + قیمت/حجم امروز"""
    data = _get(
        "/ClosingPrice/GetMarketWatch"
        "?market=0&paperTypes[0..8]=1..9"
        "&withBestLimits=false&hEven=0&RefID=0"
    )
    return (data or {}).get("marketwatch", [])
