import os
import sys
import time
import requests
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

sys.stdout.reconfigure(encoding='utf-8')

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except: return 0.0

def fetch_market():
    try: return SESSION.get(TSETMC_URL, timeout=20).json().get("marketwatch", [])
    except: return []

def fetch_history(ins_code):
    try:
        data = SESSION.get(HISTORY_URL.format(ins_code), timeout=15).json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except: return []

def send_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    for i in range(0, len(text), 3900):
        try: requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": text[i:i+3900]}, timeout=15)
        except: pass

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    start_time = time.time()
    
    raw_market = fetch_market()
    if not raw_market: return

    candidates = []
    for item in raw_market:
        sym = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        
        # فقط سهم‌هایی که قیمت دارند را وارد لیست می‌کنیم (بدون فیلتر ارزش معاملات)
        if not sym or pdv <= 0: continue
        candidates.append({"symbol": sym, "insCode": item.get("insCode"), "pdv": pdv})

    # بررسی ۵۰۰ سهم اول
    candidates = candidates[:500]

    buy_signals = []
    debug_plask = False

    for cand in candidates:
        if time.time() - start_time > 240: break
        
        hist = fetch_history(cand["insCode"])
        time.sleep(0.02)
        if len(hist) < 30: continue

        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-30:]]
        today_price = cand["pdv"]
        
        # سقف ۲۰ روز اخیر (بدون احتساب امروز)
        high_20 = max(highs[:-1])
        
        # آیا امروز مقاومت را شکسته؟ (قیمت امروز >= سقف ۲۰ روزه)
        is_breakout = today_price >= high_20

        if "پلاسک" in cand["symbol"]:
            print(f"🔍 دیباگ پلاسک: قیمت={today_price}, سقف ۲۰ روزه={high_20}, شکست={is_breakout}")
            debug_plask = True

        if is_breakout:
            buy_signals.append({
                "symbol": cand["symbol"],
                "price": today_price,
                "high_20": high_20
            })

    if not buy_signals:
        msg = f"🔍 اسکن انجام شد.\n🕒 زمان: {now}\nهیچ سهمی شکست مقاومت نداشت."
        if not debug_plask:
            msg += "\n\n⚠️ نماد پلاسک در ۵۰۰ سهم اول بازار پیدا نشد (احتمالاً حجم معاملاتش کم بوده)."
        send_bale(msg)
        return

    msg = f"🚀 سیگنال شکست مقاومت (تست خام)\n🕒 زمان: {now}\n━━━━━━━━━━━━━━━━━━\n"
    for s in buy_signals[:15]:
        msg += f"🔹 {s['symbol']} | قیمت: {s['price']:,.0f} (سقف ۲۰ روزه: {s['high_20']:,.0f})\n"

    send_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
