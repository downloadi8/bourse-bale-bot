import os
import sys
import time
import requests
import pandas as pd
import numpy as np
from datetime import datetime
from zoneinfo import ZoneInfo

sys.stdout.reconfigure(encoding='utf-8')

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"
CLIENT_URL = "https://cdn.tsetmc.com/api/ClientType/GetClientType/{}/1"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except: return 0.0

def format_billions(value):
    if value >= 1_000_000_000: return f"{value / 1_000_000_000:.1f} B"
    if value >= 1_000_000: return f"{value / 1_000_000:.1f} M"
    return f"{value:,.0f}"

def fetch_market():
    try: return SESSION.get(TSETMC_URL, timeout=20).json().get("marketwatch", [])
    except: return []

def fetch_history(ins_code):
    try:
        data = SESSION.get(HISTORY_URL.format(ins_code), timeout=15).json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except: return []

def fetch_flow(ins_code):
    try:
        data = SESSION.get(CLIENT_URL.format(ins_code), timeout=15).json().get("clientType", [])
        if not data: return None
        l = data[0]
        return {"buy_i_vol": to_number(l.get("buy_I_Volume")), "sell_i_vol": to_number(l.get("sell_I_Volume")),
                "buy_i_cnt": to_number(l.get("buy_CountI")), "sell_i_cnt": to_number(l.get("sell_CountI"))}
    except: return None

def send_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    for i in range(0, len(text), 3900):
        try: requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": text[i:i+3900]}, timeout=15)
        except: pass

# تابع ساده‌شده برای تشخیص شکست مقاومت به جای سوپرترند
def check_breakout(df):
    # قیمت امروز بالای سقف ۲۰ روز اخیر باشد و حجم رشد کرده باشد
    high_20 = df['high'].tail(20).max()
    today_close = df['close'].iloc[-1]
    
    # بررسی اینکه آیا قیمت خط روند نزولی یا مقاومت را شکسته است
    if today_close >= high_20 * 0.99: # با ۱٪ خطا
        return True
    return False

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    start_time = time.time()
    
    raw_market = fetch_market()
    if not raw_market: return

    candidates = []
    for item in raw_market:
        sym = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        
        # شرط نقدشوندگی را به ۱۰۰ میلیون تومان کاهش دادیم
        if not sym or pdv <= 0 or qtc < 1_000_000_000: continue
        candidates.append({"symbol": sym, "insCode": item.get("insCode"), "pdv": pdv, "qtc": qtc})

    # افزایش بررسی به ۵۰۰ سهم
    candidates = candidates[:500]

    buy_signals = []
    debug_logs = []

    for cand in candidates:
        if time.time() - start_time > 240: break
        
        hist = fetch_history(cand["insCode"])
        time.sleep(0.02)
        if len(hist) < 30: continue

        df = pd.DataFrame({
            "high": [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-30:]],
            "low": [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-30:]],
            "close": [to_number(h.get("pClosing") or h.get("pcl")) for h in hist[-30:]]
        })
        
        # ۱. تشخیص شکست مقاومت
        is_breakout = check_breakout(df)
        
        # ۲. مومنتوم
        momentum = (df['close'].iloc[-1] - df['close'].iloc[-5]) / df['close'].iloc[-5] * 100
        
        # ۳. پول حقیقی (شرط را به ۰.۹ کاهش دادیم تا سهم‌هایی که کمی فروش حقوقی دارند هم رد نشوند)
        flow = fetch_flow(cand["insCode"])
        time.sleep(0.02)
        buyer_power = 0
        if flow and flow["sell_i_cnt"] > 0 and flow["buy_i_cnt"] > 0:
            buyer_power = (flow["buy_i_vol"] / flow["buy_i_cnt"]) / (flow["sell_i_vol"] / flow["sell_i_cnt"])

        # اگر نام سهم پلاسک بود، لاگ دیباگ چاپ کن
        if "پلاسک" in cand["symbol"]:
            print(f"🔍 دیباگ پلاسک: شکست={is_breakout}, مومنتوم={momentum:.2f}%, قدرت خریدار={buyer_power:.2f}")

        # شرایط نهایی (نرم‌تر شده)
        if is_breakout and momentum > 0 and buyer_power > 0.9:
            buy_signals.append({
                "symbol": cand["symbol"],
                "price": cand["pdv"],
                "momentum": round(momentum, 1),
                "power": round(buyer_power, 2)
            })

    if not buy_signals:
        send_bale(f"🔍 اسکن انجام شد.\n🕒 زمان: {now}\nهیچ سهمی شرایط شکست مقاومت را نداشت. (لاگ‌های دیباگ را بررسی کنید)")
        return

    msg = f"🚀 سیگنال‌های شکست مقاومت (نسخه نرم‌تر)\n🕒 زمان: {now}\n━━━━━━━━━━━━━━━━━━\n"
    for s in buy_signals[:15]:
        msg += f"🔹 {s['symbol']} | قیمت: {format_billions(s['price'])}\n"
        msg += f"   مومنتوم: {s['momentum']}% | قدرت خریدار: {s['power']}x\n\n"

    send_bale(msg)

if __name__ == "__main__":
    main()
