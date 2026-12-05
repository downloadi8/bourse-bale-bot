import os
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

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
DETAIL_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceInfo/{}"

# ==========================================
# تنظیمات ارتباط
# ==========================================
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/",
    "Origin": "https://www.tsetmc.com"
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

# ==========================================
# نمادهای گروه فلزات اساسی
# ==========================================
METALS_SYMBOLS = {
    "فولاد", "فملی", "فخوز", "فاسمین", "فایرا", "کاوه", "ارفع", "فخاس",
    "فروس", "فزرین", "فسرب", "فمراد", "فنوال", "فولاژ", "فجر", "هرمز",
    "ذوب", "کویر", "فسبزوار", "فسازان", "فکمند", "فپنتا", "فنورد", "فروم",
    "فروی", "زنگان", "کیمیا", "کاما", "کروی", "تاصیکو"
}

# ==========================================
# تبدیل عدد
# ==========================================
def to_number(value):
    try:
        if value is None or value is False:
            return 0
        return float(value)
    except (ValueError, TypeError):
        return 0

# ==========================================
# دریافت فهرست نمادها از TSETMC
# ==========================================
def get_market_data():
    params = {
        "market": 0,
        "industrialGroup": "",
        "paperTypes[0]": 1, "paperTypes[1]": 2, "paperTypes[2]": 3,
        "paperTypes[3]": 4, "paperTypes[4]": 5, "paperTypes[5]": 6,
        "paperTypes[6]": 7, "paperTypes[7]": 8, "paperTypes[8]": 9,
        "showTraded": "false",
        "withBestLimits": "false",
        "hEven": 0,
        "RefID": 0
    }
    try:
        response = SESSION.get(TSETMC_URL, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
        market_data = data.get("marketwatch", [])
        
        if not isinstance(market_data, list):
            print("ساختار اطلاعات بازار معتبر نیست.")
            return []
            
        print(f"تعداد رکوردهای بازار: {len(market_data)}")
        return market_data
    except Exception as error:
        print(f"خطا در دریافت فهرست بازار: {error}")
        return []

# ==========================================
# دریافت اطلاعات واقعی هر نماد
# ==========================================
def get_symbol_details(ins_code):
    try:
        url = DETAIL_URL.format(ins_code)
        response = SESSION.get(url, timeout=20)
        response.raise_for_status()
        data = response.json()
        details = data.get("closingPriceInfo")
        
        if not isinstance(details, dict):
            print(f"اطلاعات قیمت معتبر نیست: {ins_code}")
            return None
            
        return details
    except Exception as error:
        print(f"خطا در دریافت اطلاعات نماد {ins_code}: {error}")
        return None

# ==========================================
# تحلیل اطلاعات بازار
# ==========================================
def analyze_market(market_data):
    results = []
    print("\nشروع دریافت اطلاعات اختصاصی نمادها...")
    
    for item in market_data:
        symbol = str(item.get("lva") or "").strip()
        if symbol not in METALS_SYMBOLS:
            continue
            
        ins_code = item.get("insCode")
        if not ins_code:
            continue
            
        print(f"در حال بررسی: {symbol}")
        details = get_symbol_details(ins_code)
        
        if not details:
            continue

        # 🔴 اصلاح کلیدی: استفاده از نام فیلدهای صحیح API
        last_price = to_number(details.get("pdv") or details.get("pDrCotVal"))
        closing_price = to_number(details.get("pcl") or details.get("pClosing"))
        yesterday_price = to_number(details.get("py"))
        
        volume = int(to_number(details.get("qtj") or details.get("qTotTran5J")))
        trade_count = int(to_number(details.get("ztt") or details.get("zTotTran")))
        trade_value = int(to_number(details.get("qtc") or details.get("qTotCap")))

        # اگر قیمت معتبر نبود، نماد را رد کن
        if last_price <= 0 and closing_price <= 0:
            print(f"قیمت معتبر نیست: {symbol}")
            continue

        if yesterday_price > 0:
            change_percent = ((last_price - yesterday_price) / yesterday_price) * 100
        else:
            change_percent = 0

        results.append({
            "symbol": symbol,
            "name": item.get("lvc") or "",
            "last_price": last_price,
            "closing_price": closing_price,
            "yesterday_price": yesterday_price,
            "volume": volume,
            "trade_count": trade_count,
            "trade_value": trade_value,
            "change_percent": change_percent
        })
        
        print(f"{symbol} | آخرین قیمت: {last_price} | پایانی: {closing_price} | حجم: {volume}")

        # جلوگیری از ارسال درخواست‌های پشت سر هم
        time.sleep(0.15)

    return results

# ==========================================
# ساخت پیام خروجی
# ==========================================
def create_message(results):
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    
    if not results:
        return f"⚠️ بورس‌یار\n\nاطلاعات معتبر قیمتی برای نمادهای گروه فلزات دریافت نشد.\n🕒 زمان: {now}"
        
    results.sort(key=lambda x: x["trade_value"], reverse=True)
    
    message = (
        "📊 بورس‌یار | دیده‌بان فلزات اساسی\n"
        f"🕒 زمان بررسی: {now}\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )
    
    for stock in results:
        message += (
            f"\n🔹 نماد: {stock['symbol']}\n"
            f"💰 آخرین قیمت: {stock['last_price']:,.0f}\n"
            f"📈 قیمت پایانی: {stock['closing_price']:,.0f}\n"
            f"📊 درصد تغییر: {stock['change_percent']:.2f}%\n"
            f"📦 حجم معاملات: {stock['volume']:,}\n"
            f"🔄 تعداد معاملات: {stock['trade_count']:,}\n"
            f"💵 ارزش معاملات: {stock['trade_value']:,}\n"
            "━━━━━━━━━━━━━━━━━━\n"
        )
        
    message += f"\n✅ تعداد نمادهای معتبر: {len(results)}"
    return message

# ==========================================
# ارسال پیام به بله
# ==========================================
def send_to_bale(message):
    if not BALE_TOKEN or not BALE_CHAT_ID:
        print("تنظیمات ربات بله موجود نیست.")
        return False
    try:
        response = requests.post(
            BALE_URL,
            json={"chat_id": BALE_CHAT_ID, "text": message},
            timeout=30
        )
        print(f"پاسخ بله: {response.status_code}")
        return True
    except Exception as error:
        print(f"خطا در ارسال پیام: {error}")
        return False

# ==========================================
# اجرای اصلی
# ==========================================
def main():
    print("=" * 45)
    print("شروع اسکن بورس‌یار")
    print("=" * 45)
    
    market_data = get_market_data()
    if not market_data:
        print("اطلاعات بازار دریافت نشد.")
        return
        
    results = analyze_market(market_data)
    print(f"\nتعداد نمادهای معتبر پیدا شده: {len(results)}")
    
    message = create_message(results)
    send_to_bale(message)
    
    print("\nپایان اجرای موفقیت‌آمیز بورس‌یار")

if __name__ == "__main__":
    main()
