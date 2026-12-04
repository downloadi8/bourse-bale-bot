import os
import requests
from datetime import datetime

# ==========================================
# تنظیمات ربات بله
# ==========================================

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")

BALE_URL = (
    f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
)

# ==========================================
# آدرس دریافت اطلاعات بازار TSETMC
# ==========================================

TSETMC_URL = (
    "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
)

# ==========================================
# نمادهای گروه فلزات اساسی
# ==========================================

METALS_SYMBOLS = {
    "فولاد", "فملی", "فخوز", "فاسمین", "فایرا",
    "کاوه", "ارفع", "فخاس", "فروس", "فزرین",
    "فسرب", "فمراد", "فنوال", "فولاژ", "فجر",
    "هرمز", "ذوب", "کویر", "فسبزوار", "فسازان",
    "فکمند", "فپنتا", "فنورد", "فروم", "فروی",
    "زنگان", "کیمیا", "کاما", "کروی", "تاصیکو"
}


# ==========================================
# دریافت اطلاعات بازار
# ==========================================

def get_market_data():

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json"
    }

    params = {
        "market": 0,
        "industrialGroup": "",
        "paperTypes[0]": 1,
        "paperTypes[1]": 2,
        "paperTypes[2]": 3,
        "paperTypes[3]": 4,
        "paperTypes[4]": 5,
        "paperTypes[5]": 6,
        "paperTypes[6]": 7,
        "paperTypes[7]": 8,
        "paperTypes[8]": 9,
        "showTraded": "false",
        "withBestLimits": "false",
        "hEven": 0,
        "RefID": 0
    }

    try:

        response = requests.get(
            TSETMC_URL,
            headers=headers,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        market_data = data.get("marketwatch", [])

        if not isinstance(market_data, list):

            print("خطا: ساختار اطلاعات بازار معتبر نیست.")

            return []

        print(
            f"تعداد رکوردهای دریافتی: {len(market_data)}"
        )

        if market_data:

            print("کلیدهای اطلاعات:")

            print(list(market_data[0].keys()))

        return market_data

    except Exception as error:

        print("خطا در دریافت اطلاعات TSETMC:")

        print(error)

        return []


# ==========================================
# استخراج و بررسی نمادها
# ==========================================

def analyze_market(market_data):

    results = []

    # --------------------------------------
    # بررسی اطلاعات خام نمادهای منتخب
    # --------------------------------------

    print("\n========== اطلاعات خام نمادها ==========")

    for item in market_data:

        if item.get("lva") in ["فولاد", "فملی", "فخاس"]:

            print("نماد:", item.get("lva"))
            print("pdv:", item.get("pdv"))
            print("pDrCotVal:", item.get("pDrCotVal"))
            print("pClosing:", item.get("pClosing"))
            print("iClose:", item.get("iClose"))
            print("yClose:", item.get("yClose"))
            print("py:", item.get("py"))
            print("qTotTran5J:", item.get("qTotTran5J"))
            print("qTotCap:", item.get("qTotCap"))
            print("zTotTran:", item.get("zTotTran"))

            print("--------------------------------")

    # --------------------------------------
    # نمایش 10 رکورد اول
    # --------------------------------------

    print("\n========== بررسی نمونه اطلاعات ==========")

    for item in market_data[:10]:

        print(
            "نماد:", item.get("lva"),
            "| نام شرکت:", item.get("lvc"),
            "| شناسه:", item.get("insCode")
        )

    print("=========================================\n")

    # --------------------------------------
    # پردازش نمادهای گروه فلزات
    # --------------------------------------

    for item in market_data:

        symbol = str(
            item.get("lva") or ""
        ).strip()

        if not symbol:
            continue

        if symbol not in METALS_SYMBOLS:
            continue

        try:

            last_price = float(
                item.get("pDrCotVal") or 0
            )

            closing_price = float(
                item.get("pClosing") or 0
            )

            volume = int(
                item.get("qTotTran5J") or 0
            )

            trade_count = int(
                item.get("zTotTran") or 0
            )

            trade_value = int(
                item.get("qTotCap") or 0
            )

            yesterday_price = float(
                item.get("py") or 0
            )

            if yesterday_price > 0:

                change_percent = (
                    (last_price - yesterday_price)
                    / yesterday_price
                ) * 100

            else:

                change_percent = 0

            results.append({

                "symbol": symbol,

                "name": item.get("lvc") or "",

                "last_price": last_price,

                "closing_price": closing_price,

                "volume": volume,

                "trade_count": trade_count,

                "trade_value": trade_value,

                "change_percent": change_percent

            })

        except (ValueError, TypeError) as error:

            print(
                f"خطا در پردازش نماد {symbol}: {error}"
            )

    return results


# ==========================================
# ساخت پیام خروجی
# ==========================================

def create_message(results):

    now = datetime.now().strftime(
        "%Y/%m/%d - %H:%M"
    )

    if not results:

        return (
            "⚠️ بورس‌یار\n\n"
            "اطلاعات بازار دریافت شد، اما نمادی از فهرست "
            "فلزات اساسی شناسایی نشد.\n\n"
            "گزارش GitHub Actions را بررسی کنید."
        )

    results.sort(
        key=lambda x: x["trade_value"],
        reverse=True
    )

    message = (
        "📊 بورس‌یار | دیده‌بان فلزات اساسی\n"
        f"🕒 زمان بررسی: {now}\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    for stock in results:

        message += (

            f"\n🔹 نماد: {stock['symbol']}\n"

            f"💰 آخرین قیمت: "
            f"{stock['last_price']:,.0f}\n"

            f"📈 قیمت پایانی: "
            f"{stock['closing_price']:,.0f}\n"

            f"📊 درصد تغییر: "
            f"{stock['change_percent']:.2f}%\n"

            f"📦 حجم معاملات: "
            f"{stock['volume']:,}\n"

            f"🔄 تعداد معاملات: "
            f"{stock['trade_count']:,}\n"

            f"💵 ارزش معاملات: "
            f"{stock['trade_value']:,}\n"

            "━━━━━━━━━━━━━━━━━━\n"
        )

    message += (
        f"\n✅ تعداد نمادهای شناسایی‌شده: {len(results)}"
    )

    return message


# ==========================================
# ارسال پیام به بله
# ==========================================

def send_to_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        print(
            "خطا: تنظیمات BALE_TOKEN یا BALE_CHAT_ID موجود نیست."
        )

        return False

    try:

        response = requests.post(

            BALE_URL,

            json={

                "chat_id": BALE_CHAT_ID,

                "text": message

            },

            timeout=30
        )

        print(
            "پاسخ بله:",
            response.status_code
        )

        print(
            "متن پاسخ:",
            response.text
        )

        response.raise_for_status()

        return True

    except Exception as error:

        print("خطا در ارسال پیام به بله:")

        print(error)

        return False


# ==========================================
# اجرای اصلی بورس‌یار
# ==========================================

def main():

    print("=" * 40)

    print("شروع اسکن گروه فلزات اساسی")

    print("=" * 40)

    market_data = get_market_data()

    if not market_data:

        print("اطلاعاتی از بازار دریافت نشد.")

        return

    results = analyze_market(market_data)

    print(
        f"تعداد نمادهای شناسایی‌شده: {len(results)}"
    )

    message = create_message(results)

    print("\nپیام آماده ارسال:")

    print(message)

    send_to_bale(message)

    print("\nپایان اجرای بورس‌یار")


if __name__ == "__main__":

    main()
