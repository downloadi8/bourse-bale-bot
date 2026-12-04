import requests
from datetime import datetime
import config

# =====================================
# تنظیمات اتصال
# =====================================

TSETMC = "https://cdn.tsetmc.com/api"

BALE = f"https://tapi.bale.ai/bot{config.BALE_TOKEN}"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json"
}


# =====================================
# ارسال پیام به بله
# =====================================

def send_bale(text):

    try:

        res = requests.post(
            f"{BALE}/sendMessage",
            json={
                "chat_id": config.BALE_CHAT_ID,
                "text": text
            },
            timeout=20
        )

        print("پاسخ بله:", res.status_code)

        res.raise_for_status()

        result = res.json()

        if not result.get("ok", False):
            print("خطای بله:", result)

        return result.get("ok", False)

    except Exception as e:

        print("خطای ارسال بله:", e)

        return False


# =====================================
# دریافت اطلاعات بازار بورس
# =====================================

def get_market_data():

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
            f"{TSETMC}/ClosingPrice/GetMarketWatch",
            params=params,
            headers=HEADERS,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        market_data = data.get("marketwatch", [])

        print("تعداد رکوردهای دریافتی:", len(market_data))

        if market_data:

            print("کلیدهای اطلاعات:")
            print(list(market_data[0].keys()))

            print("نمونه نماد:")
            print(market_data[0].get("lVal18AFC"))

        return market_data

    except Exception as e:

        print("خطا در دریافت اطلاعات بورس:", e)

        return None


# =====================================
# اسکن گروه فلزات اساسی
# =====================================

def run():

    print("=" * 40)

    print(
        f"[{datetime.now():%Y-%m-%d %H:%M:%S}] "
        "شروع اسکن گروه فلزات اساسی"
    )

    print("=" * 40)

    market_data = get_market_data()

    if market_data is None:

        send_bale(
            "⚠️ خطا در دریافت اطلاعات بورس ایران از TSETMC"
        )

        return

    if not market_data:

        print("داده‌ای از بازار دریافت نشد.")

        send_bale(
            "⚠️ اتصال به API برقرار شد اما اطلاعات بازار خالی است."
        )

        return

    # نمادهای مورد بررسی

    metals_keywords = [
        "فولاد",
        "فخوز",
        "ذوب",
        "فایرا",
        "هرمز",
        "کاوه",
        "فسازان",
        "فاسمین",
        "فمراد",
        "فنورد"
    ]

    signals = []

    # =====================================
    # بررسی نمادها
    # =====================================

    for item in market_data:

        try:

            symbol = str(
                item.get("lVal18AFC") or ""
            ).strip()

            if not symbol:
                continue

            # بررسی گروه فلزات

            is_metal = any(
                keyword in symbol
                for keyword in metals_keywords
            )

            if not is_metal:
                continue

            # قیمت آخرین معامله

            price = float(
                item.get("pDrCotVal") or 0
            )

            # حجم معاملات

            volume = float(
                item.get("qTotTran5J") or 0
            )

            # تعداد معاملات

            trade_count = int(
                item.get("zTotTran") or 0
            )

            # فقط نمادهای دارای معامله

            if volume > 0 and trade_count > 0:

                signals.append({

                    "symbol": symbol,

                    "price": price,

                    "volume": volume,

                    "trade_count": trade_count

                })

        except (ValueError, TypeError) as e:

            print("خطا در پردازش نماد:", e)

            continue

    # =====================================
    # بررسی نتیجه اسکن
    # =====================================

    print("تعداد نمادهای شناسایی‌شده:", len(signals))

    if not signals:

        print("هیچ نمادی شناسایی نشد.")

        send_bale(
            "🔍 اسکن بازار انجام شد.\n"
            "هیچ نمادی از گروه فلزات اساسی "
            "با حجم معاملات مثبت پیدا نشد."
        )

        return

    # =====================================
    # مرتب‌سازی بر اساس حجم
    # =====================================

    signals.sort(
        key=lambda x: x["volume"],
        reverse=True
    )

    # =====================================
    # ساخت پیام
    # =====================================

    msg = (
        "🚀 گزارش اسکن بورس‌یار\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📊 گروه فلزات اساسی\n"
        f"🔢 تعداد نمادها: {len(signals)}\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
    )

    for item in signals:

        msg += (

            f"📈 نماد: {item['symbol']}\n"

            f"💰 قیمت: {item['price']:,.0f}\n"

            f"📊 حجم: {item['volume']:,.0f}\n"

            f"🔄 تعداد معاملات: "
            f"{item['trade_count']:,}\n"

            "━━━━━━━━━━━━━━━━━━\n"

        )

    # =====================================
    # ارسال گزارش به بله
    # =====================================

    # محدودیت طول پیام بله

    max_length = 3500

    messages = [
        msg[i:i + max_length]
        for i in range(0, len(msg), max_length)
    ]

    for message in messages:

        send_bale(message)

    print(
        f"ارسال گزارش {len(signals)} نماد به بله انجام شد."
    )

    print("=" * 40)


# =====================================
# اجرای برنامه
# =====================================

if __name__ == "__main__":

    run()
