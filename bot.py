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

# دریافت نوع فیلتر از گیت‌هاب (پیش‌فرض: all)
FILTER_TYPE = os.getenv("FILTER_TYPE", "all")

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
    print(f"[{now}] شروع اسکن (نوع فیلتر: {FILTER_TYPE})...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        pe = to_number(item.get("pe"))
        
        # سخت‌گیری کمتر: ارزش معاملات بالای ۲۰۰ میلیون تومان و P/E زیر ۲۵
        if not symbol or pdv <= 0 or qtc < 2_000_000_000 or pe > 25 or pe < 0:
            continue
            
        candidates.append({"symbol": symbol, "insCode": item.get("insCode"), "pdv": pdv, "pe": pe})

    candidates.sort(key=lambda x: x["pdv"], reverse=True) # مرتب‌سازی ساده
    candidates = candidates[:150]
    print(f"کاندیدها: {len(candidates)}")

    signals = []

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
        avg_vol20 = sum(vols[-21:-1]) / 20
        rsi = calculate_rsi(closes)
        
        ct = get_client_type(cand["insCode"])
        time.sleep(0.05)
        
        buyer_power = 0
        if ct and ct["sell_i_cnt"] > 0:
            buyer_power = (ct["buy_i_vol"] / ct["buy_i_cnt"]) / (ct["sell_i_vol"] / ct["sell_i_cnt"])

        # --- فیلترهای جدید ---
        is_hot_money = (today_vol > 2.5 * avg_vol20) and (buyer_power > 1.5)
        is_breakout = (today_price > max(highs[-20:])) and (today_price > ma20)
        is_rsi_good = (40 <= rsi <= 65) and (rsi > calculate_rsi(closes[:-1])) # رو به بالا

        tag = ""
        if FILTER_TYPE == "hot_money" and is_hot_money: tag = "🔥 پول داغ"
        elif FILTER_TYPE == "breakout" and is_breakout: tag = "🚀 شکست مقاومت"
        elif FILTER_TYPE == "rsi" and is_rsi_good: tag = "📈 RSI رو به بالا"
        elif FILTER_TYPE == "all":
            tags = []
            if is_hot_money: tags.append("🔥 پول داغ")
            if is_breakout: tags.append("🚀 شکست مقاومت")
            if is_rsi_good: tags.append("📈 RSI مناسب")
            if tags: tag = " + ".join(tags)

        if tag:
            signals.append({
                "symbol": cand["symbol"], "price": today_price, "tag": tag,
                "vol_ratio": round(today_vol/avg_vol20, 1), "rsi": round(rsi, 1)
            })

    if not signals:
        send_to_bale(f"🔍 اسکن ({FILTER_TYPE}) انجام شد.\nهیچ سهمی پیدا نشد.")
        return

    msg = f"🎯 گزارش اسکن ({FILTER_TYPE}) — {len(signals)} سهم\n🕒 {now}\n━━━━━━━━━━━━━━━━━━\n"
    for s in signals:
        msg += f"\n📈 {s['symbol']} | {s['tag']}\n💰 قیمت: {s['price']:,.0f} | حجم: {s['vol_ratio']}x | RSI: {s['rsi']}\n"
        
    send_to_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
