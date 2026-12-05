import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

# جلوگیری از خطای کدگذاری فارسی در گیت‌هاب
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

# ==========================================
# تنظیمات فیلترها (قابل تغییر)
# ==========================================
MIN_VALUE_TOMAN = 1_000_000_000  # حداقل ارزش معاملات (۱ میلیارد تومان)
VOLUME_MULTIPLIER = 2.0          # حجم امروز حداقل ۲ برابر میانگین ۲۰ روزه
MA_PERIOD = 20                   # دوره میانگین متحرک

def to_number(value):
    try:
        if value is None or value is False:
            return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

# ==========================================
# دریافت لیست لحظه‌ای بازار
# ==========================================
def get_market_watch():
    try:
        response = SESSION.get(TSETMC_URL, timeout=30)
        response.raise_for_status()
        data = response.json().get("marketwatch", [])
        print(f"تعداد کل نمادهای بازار: {len(data)}")
        return data
    except Exception as e:
        print(f"خطا در دریافت لیست بازار: {e}")
        return []

# ==========================================
# دریافت تاریخچه ۲۰ روزه یک نماد
# ==========================================
def get_history(ins_code):
    try:
        url = HISTORY_URL.format(ins_code)
        response = SESSION.get(url, timeout=20)
        response.raise_for_status()
        data = response.json().get("closingPriceDaily", [])
        
        # مرتب‌سازی از قدیم به جدید
        data = sorted(data, key=lambda x: x.get("dEven", 0))
        return data
    except Exception:
        return []

# ==========================================
# دریافت اطلاعات حقیقی/حقوقی (پول هوشمند)
# ==========================================
def get_client_type(ins_code):
    try:
        url = CLIENT_URL.format(ins_code)
        response = SESSION.get(url, timeout=20)
        response.raise_for_status()
        data = response.json().get("clientType", [])
        if not data:
            return None
        latest = data[0]
        return {
            "buy_i_vol": to_number(latest.get("buy_I_Volume")),
            "sell_i_vol": to_number(latest.get("sell_I_Volume"))
        }
    except Exception:
        return None

# ==========================================
# ارسال به بله (با قابلیت تقسیم پیام طولانی)
# ==========================================
def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID:
        print("توکن یا چت آیدی تنظیم نشده است.")
        return
        
    # بله محدودیت 4000 کاراکتر دارد
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            response = requests.post(BALE_URL, json={
                "chat_id": BALE_CHAT_ID,
                "text": chunk
            }, timeout=15)
            print(f"پاسخ بله: {response.status_code}")
        except Exception as e:
            print(f"خطا در ارسال به بله: {e}")

# ==========================================
# اجرای اصلی
# ==========================================
def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن هوشمند...")
    
    market = get_market_watch()
    if not market:
        return

    candidates = []
    
    # --------------------------------------
    # مرحله ۱: فیلتر سریع (نقدشوندگی و قیمت)
    # --------------------------------------
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        if not symbol: continue
        
        # استفاده از نام‌های متداول در GetMarketWatch
        last_price = to_number(item.get("pDrCotVal") or item.get("pdv"))
        trade_value = to_number(item.get("qTotCap") or item.get("qtc"))
        volume = to_number(item.get("qTotTran5J") or item.get("qtj"))
        
        # اگر سهم امروز معامله نشده یا ارزشش کم است، رد شو
        if last_price <= 0 or trade_value < (MIN_VALUE_TOMAN * 10): # API به ریال است
            continue
            
        candidates.append({
            "symbol": symbol,
            "insCode": item.get("insCode"),
            "last_price": last_price,
            "trade_value": trade_value,
            "volume": volume
        })
        
    print(f"تعداد کاندیدهای نقدشونده (ارزش بالای {MIN_VALUE_TOMAN/1e9} میلیارد تومان): {len(candidates)}")

    # --------------------------------------
    # مرحله ۲: بررسی تاریخچه، شکست مقاومت و حجم
    # --------------------------------------
    signals = []
    for cand in candidates:
        hist = get_history(cand["insCode"])
        time.sleep(0.15) # جلوگیری از بلاک شدن
        
        if len(hist) < MA_PERIOD + 1:
            continue
            
        # محاسبه میانگین‌ها (فقط ۲۰ روز گذشته، نه امروز)
        past_closes = [to_number(h.get("pDrCotVal") or h.get("pdv")) for h in hist[-MA_PERIOD:]]
        past_highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-MA_PERIOD:]]
        past_vols = [to_number(h.get("qTotTran5J") or h.get("qtj")) for h in hist[-MA_PERIOD:]]
        
        ma20 = sum(past_closes) / len(past_closes)
        high20 = max(past_highs)
        avg_vol = sum(past_vols) / len(past_vols)
        
        # شرط ۱: شکست سقف ۲۰ روزه و بالای میانگین ۲۰ روزه
        if cand["last_price"] <= high20 or cand["last_price"] <= ma20:
            continue
            
        # شرط ۲: تایید حجم
        if avg_vol == 0 or cand["volume"] <= (VOLUME_MULTIPLIER * avg_vol):
            continue
            
        # --------------------------------------
        # مرحله ۳: بررسی ورود پول هوشمند
        # --------------------------------------
        ct = get_client_type(cand["insCode"])
        time.sleep(0.15)
        
        if not ct: continue
        
        # شرط ۳: قدرت خریدار حقیقی بیشتر از فروشنده
        buy_val = ct["buy_i_vol"] * cand["last_price"]
        sell_val = ct["sell_i_vol"] * cand["last_price"]
        
        if sell_val == 0: sell_val = 1 # جلوگیری از تقسیم بر صفر
        if buy_val <= (1.2 * sell_val):
            continue
            
        # ثبت سیگنال
        signals.append({
            "symbol": cand["symbol"],
            "price": cand["last_price"],
            "vol_ratio": round(cand["volume"] / avg_vol, 1),
            "buy_power": round(buy_val / sell_val, 1),
            "value_b": round(cand["trade_value"] / 1e10, 2) # تبدیل به میلیارد تومان
        })
        print(f"✅ سیگنال پیدا شد: {cand['symbol']}")

    # --------------------------------------
    # مرحله ۴: ارسال به بله
    # --------------------------------------
    if not signals:
        print("سیگنالی یافت نشد.")
        send_to_bale(f"🔍 اسکن هوشمند انجام شد.\n🕒 زمان: {now}\n\nهیچ سهمی شرایط «شکست مقاومت + حجم بالا + ورود پول هوشمند» را نداشت.")
        return

    # مرتب‌سازی بر اساس ارزش معاملات
    signals.sort(key=lambda x: x["value_b"], reverse=True)
    
    msg = f"🚀 سیگنال‌های هوشمند بازار — {len(signals)} نماد\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"
    
    for s in signals:
        msg += (
            f"\n📈 نماد: {s['symbol']}\n"
            f"💰 قیمت: {s['price']:,.0f}\n"
            f"📦 رشد حجم: {s['vol_ratio']}x\n"
            f"🧠 قدرت خرید حقیقی: {s['buy_power']}x\n"
            f"💵 ارزش معاملات: {s['value_b']} م.ت\n"
            "━━━━━━━━━━━━━━━━━━\n"
        )
        
    send_to_bale(msg)
    print("پایان اجرای موفق.")

if __name__ == "__main__":
    main()
