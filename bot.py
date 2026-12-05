import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

# جلوگیری از خطای کدگذاری فارسی
sys.stdout.reconfigure(encoding='utf-8')

# ==========================================
# تنظیمات ربات بله
# ==========================================
BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

# ==========================================
# آدرس‌های TSETMC
# ==========================================
TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"
CLIENT_URL = "https://cdn.tsetmc.com/api/ClientType/GetClientType/{}/1"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/"
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

# ==========================================
# محاسبه RSI (14 روزه)
# ==========================================
def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i-1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(diff))
            
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        
    if avg_loss == 0: return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

# ==========================================
# توابع دریافت داده
# ==========================================
def get_market_watch():
    try:
        res = SESSION.get(TSETMC_URL, timeout=30)
        return res.json().get("marketwatch", [])
    except Exception as e:
        print("خطا در بازار:", e)
        return []

def get_history(ins_code):
    try:
        res = SESSION.get(HISTORY_URL.format(ins_code), timeout=20)
        data = res.json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except:
        return []

def get_client_type(ins_code):
    try:
        res = SESSION.get(CLIENT_URL.format(ins_code), timeout=20)
        data = res.json().get("clientType", [])
        if not data: return None
        l = data[0]
        return {"buy_i_vol": to_number(l.get("buy_I_Volume")), "sell_i_vol": to_number(l.get("sell_I_Volume"))}
    except:
        return None

# ==========================================
# ارسال به بله (تقسیم پیام)
# ==========================================
def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

# ==========================================
# اجرای اصلی
# ==========================================
def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن دسته‌بندی‌شده...")
    
    market = get_market_watch()
    if not market: return

    # ۱. فیلتر اولیه (فقط سهم‌های با ارزش معاملات بالای ۵۰۰ میلیون تومان)
    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        last_price = to_number(item.get("pDrCotVal") or item.get("pdv"))
        trade_value = to_number(item.get("qTotCap") or item.get("qtc"))
        
        if not symbol or last_price <= 0 or trade_value < 5_000_000_000:
            continue
            
        candidates.append({
            "symbol": symbol,
            "insCode": item.get("insCode"),
            "price": last_price,
            "value": trade_value
        })
        
    print(f"کاندیدهای اولیه: {len(candidates)} نماد")

    # لیست‌های جداگانه
    list_breakout = []
    list_volume = []
    list_smart_money = []
    list_rsi = []

    for cand in candidates:
        hist = get_history(cand["insCode"])
        time.sleep(0.1)
        
        if len(hist) < 21: continue
        
        # استخراج تاریخچه
        closes = [to_number(h.get("pDrCotVal") or h.get("pdv")) for h in hist]
        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist]
        vols = [to_number(h.get("qTotTran5J") or h.get("qtj")) for h in hist]
        
        today_close = cand["price"]
        today_vol = vols[-1]
        
        ma20 = sum(closes[-21:-1]) / 20
        high20 = max(highs[-21:-1])
        avg_vol20 = sum(vols[-21:-1]) / 20
        
        # --- شرط ۱: شکست مقاومت ---
        if today_close > high20 and today_close > ma20:
            list_breakout.append({"sym": cand["symbol"], "price": today_close, "val": round((today_close/high20 - 1)*100, 1)})
            
        # --- شرط ۲: حجم بالا ---
        if avg_vol20 > 0 and today_vol > (1.5 * avg_vol20):
            list_volume.append({"sym": cand["symbol"], "price": today_close, "ratio": round(today_vol/avg_vol20, 1)})
            
        # --- شرط ۳: RSI 20 تا 50 رو به بالا ---
        rsi_today = calculate_rsi(closes[-30:])
        rsi_yesterday = calculate_rsi(closes[-31:-1])
        if 20 <= rsi_today <= 50 and rsi_today > rsi_yesterday:
            list_rsi.append({"sym": cand["symbol"], "price": today_close, "rsi": round(rsi_today, 1)})
            
        # --- شرط ۴: پول هوشمند ---
        ct = get_client_type(cand["insCode"])
        time.sleep(0.1)
        if ct:
            buy_val = ct["buy_i_vol"] * today_close
            sell_val = ct["sell_i_vol"] * today_close
            if sell_val > 0 and buy_val > (1.2 * sell_val):
                list_smart_money.append({"sym": cand["symbol"], "price": today_close, "power": round(buy_val/sell_val, 1)})

    # ==========================================
    # مرتب‌سازی و ساخت پیام
    # ==========================================
    msg = f"📊 گزارش تحلیلی بازار (دسته‌بندی شده)\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"

    # ۱. شکست مقاومت (بیشترین فاصله از سقف)
    list_breakout.sort(key=lambda x: x["val"], reverse=True)
    msg += "\n🚀 شکست مقاومت ۲۰ روزه (۱۰ سهم برتر):\n"
    if list_breakout:
        for x in list_breakout[:10]:
            msg += f"▪️ {x['sym']} | قیمت: {x['price']:,.0f} (بالاتر از سقف: {x['val']}%)\n"
    else: msg += "هیچ سهمی شکست مقاومت نداشت.\n"

    # ۲. حجم بالا (بیشترین نسبت حجم)
    list_volume.sort(key=lambda x: x["ratio"], reverse=True)
    msg += "\n📦 رشد حجم (۱۰ سهم برتر):\n"
    if list_volume:
        for x in list_volume[:10]:
            msg += f"▪️ {x['sym']} | قیمت: {x['price']:,.0f} (رشد حجم: {x['ratio']}x)\n"
    else: msg += "هیچ سهمی حجم بالایی نداشت.\n"

    # ۳. پول هوشمند (بیشترین قدرت خریدار)
    list_smart_money.sort(key=lambda x: x["power"], reverse=True)
    msg += "\n🧠 ورود پول هوشمند (۱۰ سهم برتر):\n"
    if list_smart_money:
        for x in list_smart_money[:10]:
            msg += f"▪️ {x['sym']} | قیمت: {x['price']:,.0f} (قدرت خریدار: {x['power']}x)\n"
    else: msg += "هیچ سهمی ورود پول قوی نداشت.\n"

    # ۴. RSI (بین ۲۰ تا ۵۰ رو به بالا)
    list_rsi.sort(key=lambda x: x["rsi"], reverse=True)
    msg += "\n📊 RSI در ناحیه امن (۱۰ سهم برتر):\n"
    if list_rsi:
        for x in list_rsi[:10]:
            msg += f"▪️ {x['sym']} | قیمت: {x['price']:,.0f} (RSI: {x['rsi']})\n"
    else: msg += "هیچ سهمی در این ناحیه نبود.\n"

    msg += "\n━━━━━━━━━━━━━━━━━━\n"
    msg += "⚠️ این گزارش تحلیلی است و توصیه قطعی خرید نیست."

    send_to_bale(msg)
    print("گزارش با موفقیت به بله ارسال شد.")

if __name__ == "__main__":
    main()
