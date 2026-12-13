# bourseyar_v7.py
import requests
import time
import random
import logging

logger = logging.getLogger(__name__)

BASE = "https://cdn.tsetmc.com/api"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://cdn.tsetmc.com/",
}

# ------------------ بخش دریافت داده (TSETMC Client) ------------------
def _get(path, params=None, retries=3):
    url = BASE + path
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, params=params, timeout=20)
            if any(m in r.text for m in ("مسدود", "دسترسی شما", "General Error")):
                raise RuntimeError("soft-block")
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if attempt == retries:
                raise RuntimeError(f"GET {path} failed: {e}")
            time.sleep(2 ** attempt)

def get_market_watch():
    params = [("market", "0")] + [("paperTypes", str(i)) for i in range(1, 10)] + [("withBestLimits", "false"), ("hEven", "0"), ("RefID", "0")]
    data = _get("/ClosingPrice/GetMarketWatch", params=params)
    return data.get("marketwatch", [])

def get_daily_history(ins_code, top=60):
    data = _get(f"/ClosingPrice/GetClosingPriceDailyList/{ins_code}/{top}")
    return data.get("closingPriceDaily", [])

# ------------------ بخش محاسبات و فیلتر ------------------
def ema(vals, n):
    if len(vals) < n: return None
    k = 2 / (n + 1)
    e = sum(vals[:n]) / n
    for v in vals[n:]:
        e = v * k + e * (1 - k)
    return e

def atr_pct(hist, n=14):
    if len(hist) < n + 1: return 99
    trs = [max(b["priceMax"] - b["priceMin"], abs(b["priceMax"] - b["priceYesterday"]), abs(b["priceMin"] - b["priceYesterday"])) for b in hist[1:n+1]]
    atr = sum(trs) / n
    last = hist[0]["pClosing"]
    return (atr / last * 100) if last else 99

def golden_filter(symbol, hist, mw_row, market_regime):
    if len(hist) < 25: return None
    
    # 1. فیلترهای سخت
    if mw_row.get("qTotCap", 0) < 2_000_000_000: return None
    if mw_row.get("priceMax") == mw_row.get("priceMin"): return None # صف
    a = atr_pct(hist)
    if not (1.0 <= a <= 6.0): return None
    
    # 2. وتوی رژیم بازار
    if not market_regime.get("is_bullish"): return None
    
    # 3. بررسی روند (EMA)
    closes = [b["pClosing"] for b in reversed(hist)] # قدیمی به جدید
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    if not all([e20, e50, e200]): return None
    trend = closes[-1] > e20 > e50 > e200
    
    # 4. حجم
    vols = [b["qTotCap"] for b in hist]
    avg_vol20 = sum(vols[1:21]) / 20 if len(vols) >= 21 else 0
    vol_ok = avg_vol20 > 0 and vols[0] >= 1.5 * avg_vol20
    
    # امتیازدهی
    score = (25 if trend else 0) + (20 if vol_ok else 0)
    if score < 40: return None
    
    return {
        "symbol": symbol,
        "score": score,
        "price": mw_row.get("pClosing"),
        "atr_pct": round(a, 2),
        "stop_loss": int(mw_row["pClosing"] * (1 - 2 * a / 100))
    }
