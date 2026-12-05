import os
import sys
import time
import requests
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
    except (ValueError, TypeError):
        return 0.0

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1: return 50.0
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i-1]
        if diff >= 0: gains.append(diff); losses.append(0)
        else: gains.append(0); losses.append(abs(diff))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0: return 100.0
    return 100 - (100 / (1 + (avg_gain / avg_loss)))

def get_market_watch():
    try:
        res = SESSION.get(TSETMC_URL, timeout=20)
        return res.json().get("marketwatch", [])
    except: return []

def get_history(ins_code):
    try:
        res = SESSION.get(HISTORY_URL.format(ins_code), timeout=15)
        data = res.json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except: return []

def get_client_type(ins_code):
    try:
        res = SESSION.get(CLIENT_URL.format(ins_code), timeout=15)
        data = res.json().get("clientType", [])
        if not data: return None
        l = data[0]
        return {
            "buy_i_vol": to_number(l.get("buy_I_Volume")),
            "sell_i_vol": to_number(l.get("sell_I_Volume")),
            "buy_i_cnt": to_number(l.get("buy_CountI")),
            "sell_i_cnt": to_number(l.get("sell_CountI"))
        }
    except: return None

def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن خودکار...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        pe = to_number(item.get("pe"))
        
        if not symbol or pdv <= 0 or qtc < 2_000_000_000 or pe > 25 or pe < 0:
            continue
        candidates.append({"symbol": symbol, "insCode": item.get("insCode"), "pdv": pdv, "pe": pe})

    candidates.sort(key=lambda x: x["pdv"], reverse=True)
    candidates = candidates[:150]
    print(f"کاندیدها: {len(candidates)}")

    hot_money_list = []
    breakout_list = []
    rsi_list = []

    for cand in candidates:
        if time.time() - start_time > 240: break

        hist = get_history(cand["insCode"])
        time.sleep(0.05)
        if len(hist) < 50: continue

        closes = [to_number(h.get("pDrCotVal") or h.get("pdv")) for h in hist[-50:]]
        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-50:]]
        vols = [to_number(h.get("qTotTran5J") or h.get("qtj")) for h in hist[-50:]]
        
        today_price = cand["pdv"]
        today_vol = vols[-1]
        ma20 = sum(closes[-20:]) / 20
        
        # 🛠 اصلاح خطای تقسیم بر صفر
        prev_vols_20 = vols[-21:-1]
        avg_vol20 = sum(prev_vols_20) / len(prev_vols_20) if len(prev_vols_20) > 0 else 0
        
        rsi = calculate_rsi(closes)
        
        ct = get_client_type(cand["insCode"])
        time.sleep(0.05)
        
        buyer_power = 0
        # 🛠 اصلاح خطای تقسیم بر صفر در قدرت خریدار
        if ct and ct["sell_i_cnt"] > 0 and ct["buy_i_cnt"] > 0:
            buyer_power = (ct["buy_i_vol"] / ct["buy_i_cnt"]) / (ct["sell_i_vol"] / ct["sell_i_cnt"])

        # بررسی فیلتر ۱: پول داغ
        if avg_vol20 > 0 and (today_vol > 2.5 * avg_vol20) and (buyer_power > 1.5):
            hot_money_list.append(cand["symbol"])
            
        # بررسی فیلتر ۲: شکست مقاومت ۲۰ روزه
        if (today_price > max(highs[-20:])) and (today_price > ma20):
            breakout_list.append(cand["symbol"])
            
        # بررسی فیلتر ۳: RSI رو به بالا (بین ۴۰ تا ۶۵)
        rsi_prev = calculate_rsi(closes[:-1])
        if (40 <= rsi <= 65) and (rsi > rsi_prev):
            rsi_list.append(cand["symbol"])

    # ساخت پیام تفکیک‌شده
    msg = f"🤖 رادار خودکار بازار\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n\n"

    msg += "🔥 سهام با پول داغ:\n"
    msg += " | ".join(hot_money_list) if hot_money_list else "موردی یافت نشد."
    
    msg += "\n\n🚀 شکست مقاومت ۲۰ روزه:\n"
    msg += " | ".join(breakout_list) if breakout_list else "موردی یافت نشد."
    
    msg += "\n\n📈 RSI رو به بالا (۴۰ تا ۶۵):\n"
    msg += " | ".join(rsi_list) if rsi_list else "موردی یافت نشد."
    
    msg += "\n\n━━━━━━━━━━━━━━━━━━\n"
    msg += "⚠️ این گزارش تحلیلی است و توصیه قطعی خرید نیست."
    
    send_to_bale(msg)
    print("گزارش خودکار ارسال شد.")

if __name__ == "__main__":
    main()
