import os
import requests
from datetime import datetime

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")

BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"

METALS_SYMBOLS = {
    "فولاد", "فملی", "فخوز", "فاسمین", "فایرا",
    "کاوه", "ارفع", "فخاس", "فروس", "فزرین",
    "فسرب", "فمراد", "فنوال", "فولاژ", "فجر",
    "هرمز", "ذوب", "کویر", "فسبزوار", "فسازان",
    "فکمند", "فپنتا", "فنورد", "فروم", "فروی",
    "زنگان", "کیمیا", "کاما", "کروی", "تاصیکو"
}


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

        print("تعداد رکوردها:", len(market_data))

        return market_data if isinstance(market_data, list) else []

    except Exception as error:
        print("خطای دریافت اطلاعات:", error)
        return []


def send_to_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:
        print("تنظیمات بله موجود نیست.")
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

        print("پاسخ بله:", response.status_code)
        print(response.text)

        response.raise_for_status()
        return True

    except Exception as error:
        print("خطای ارسال به بله:", error)
        return False


def analyze_market(market_data):

    results = []
    diagnostic_items = []

    for item in market_data:

        symbol = str(item.get("lva") or "").strip()

        if symbol in ["فولاد", "فملی", "فخاس"]:
            diagnostic_items.append(item)

        if symbol not in METALS_SYMBOLS:
            continue

        try:
            last_price = float(item.get("pDrCotVal") or 0)
            closing_price = float(item.get("pClosing") or 0)
            volume = int(item.get("qTotTran5J") or 0)
            trade_count = int(item.get("zTotTran") or 0)
            trade_value = int(item.get("qTotCap") or 0)
            yesterday_price = float(item.get("py") or 0)

            change_percent = 0

            if yesterday_price > 0:
                change_percent = (
                    (last_price - yesterday_price)
                    / yesterday_price
                ) * 100

            results.append({
                "symbol": symbol,
                "last_price": last_price,
                "closing_price": closing_price,
                "volume": volume,
                "trade_count": trade_count,
                "trade_value": trade_value,
                "change_percent": change_percent
            })

        except (ValueError, TypeError) as error:
            print("خطای پردازش:", symbol, error)

    return results, diagnostic_items


def create_diagnostic_message(items):

    message = (
        "🔍 بورس‌یار | گزارش تشخیصی TSETMC\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    if not items:
        return message + "هیچ‌کدام از سه نماد فولاد، فملی و فخاس پیدا نشدند."

    for item in items:

        message += (
            f"\nنماد: {item.get('lva')}\n"
            f"نام شرکت: {item.get('lvc')}\n"
            f"شناسه: {item.get('insCode')}\n"
        )

        for key, value in item.items():
            message += f"{key}: {value}\n"

        message += "━━━━━━━━━━━━━━━━━━\n"

    return message


def create_message(results):

    now = datetime.now().strftime("%Y/%m/%d - %H:%M")

    if not results:
        return "⚠️ هیچ نمادی شناسایی نشد."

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
            f"💰 آخرین قیمت: {stock['last_price']:,.0f}\n"
            f"📈 قیمت پایانی: {stock['closing_price']:,.0f}\n"
            f"📊 درصد تغییر: {stock['change_percent']:.2f}%\n"
            f"📦 حجم معاملات: {stock['volume']:,}\n"
            f"🔄 تعداد معاملات: {stock['trade_count']:,}\n"
            f"💵 ارزش معاملات: {stock['trade_value']:,}\n"
            "━━━━━━━━━━━━━━━━━━\n"
        )

    message += f"\nتعداد نمادها: {len(results)}"

    return message


def main():

    print("=" * 40)
    print("شروع اسکن بورس‌یار")
    print("=" * 40)

    market_data = get_market_data()

    if not market_data:
        print("اطلاعات بازار دریافت نشد.")
        return

    results, diagnostic_items = analyze_market(market_data)

    print("تعداد نمادهای شناسایی‌شده:", len(results))

    # اگر فیلدهای قیمت خالی یا صفر باشند،
    # گزارش خام برای بررسی به بله ارسال می‌شود.

    valid_prices = [
        item for item in results
        if item["last_price"] > 0
        or item["closing_price"] > 0
    ]

    if not valid_prices:

        print("قیمت‌ها صفر هستند؛ ارسال گزارش تشخیصی.")

        diagnostic_message = create_diagnostic_message(
            diagnostic_items
        )

        send_to_bale(diagnostic_message)

        return

    message = create_message(results)

    print(message)

    send_to_bale(message)

    print("پایان اجرای بورس‌یار")


if __name__ == "__main__":
    main()
