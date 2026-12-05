import os
import sys
import time
import requests
import concurrent.futures

from datetime import datetime
from zoneinfo import ZoneInfo
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ==========================================
# تنظیمات بورس‌یار
# ==========================================

sys.stdout.reconfigure(encoding="utf-8")

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")

BALE_URL = (
    f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    if BALE_TOKEN else None
)

TSETMC_URL = (
    "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
)

HISTORY_URL = (
    "https://cdn.tsetmc.com/api/ClosingPrice/"
    "GetClosingPriceDailyList/{}/0"
)

MAX_SYMBOLS = 500
MAX_WORKERS = 8

NEAR_RESISTANCE_PERCENT = 2.0

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.tsetmc.com/"
}

# ==========================================
# ایجاد نشست ارتباطی
# ==========================================

SESSION = requests.Session()

retry = Retry(
    total=2,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"]
)

adapter = HTTPAdapter(max_retries=retry)

SESSION.mount("https://", adapter)
SESSION.headers.update(HEADERS)


# ==========================================
# تبدیل اعداد
# ==========================================

def to_number(value):

    try:

        if value is None:
            return 0.0

        return float(value)

    except:

        return 0.0


# ==========================================
# استخراج اولین فیلد معتبر
# ==========================================

def get_field(data, fields):

    for field in fields:

        value = data.get(field)

        if value is not None:

            number = to_number(value)

            if number > 0:
                return number

    return 0.0


# ==========================================
# ارسال پیام به بله
# ==========================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        print("ERROR: BALE_TOKEN یا BALE_CHAT_ID تنظیم نشده است.")

        return False

    success = True

    for i in range(0, len(message), 3500):

        part = message[i:i + 3500]

        try:

            response = requests.post(
                BALE_URL,
                json={
                    "chat_id": BALE_CHAT_ID,
                    "text": part
                },
                timeout=20
            )

            result = response.json()

            if response.status_code != 200 or not result.get("ok", False):

                print("خطای ارسال بله:", response.status_code, result)

                success = False

            else:

                print("پیام با موفقیت به بله ارسال شد.")

        except Exception as e:

            print("خطای ارتباط با بله:", str(e))

            success = False

    return success


# ==========================================
# دریافت اطلاعات بازار
# ==========================================

def fetch_market():

    try:

        response = SESSION.get(
            TSETMC_URL,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        market = data.get("marketwatch", [])

        if not isinstance(market, list):

            raise ValueError("ساختار MarketWatch نامعتبر است.")

        print("تعداد رکوردهای دریافتی:", len(market))

        return market

    except Exception as e:

        print("خطای دریافت بازار:", str(e))

        return []


# ==========================================
# دریافت تاریخچه یک نماد
# ==========================================

def fetch_history(ins_code):

    try:

        response = SESSION.get(
            HISTORY_URL.format(ins_code),
            timeout=20
        )

        response.raise_for_status()

        data = response.json()

        history = data.get("closingPriceDaily", [])

        if not isinstance(history, list):

            return None

        return sorted(
            history,
            key=lambda x: x.get("dEven", 0)
        )

    except Exception as e:

        print(f"خطای تاریخچه {ins_code}: {str(e)}")

        return None


# ==========================================
# بررسی یک نماد
# ==========================================

def analyze_symbol(candidate):

    symbol = candidate["symbol"]

    ins_code = candidate["insCode"]

    today_price = candidate["price"]

    history = fetch_history(ins_code)

    if history is None:

        return {
            "status": "api_error",
            "symbol": symbol
        }

    if len(history) < 21:

        return {
            "status": "insufficient",
            "symbol": symbol
        }

    # استخراج سقف قیمت روزانه

    daily_data = []

    for item in history:

        high = get_field(
            item,
            [
                "priceMax",
                "pmax",
                "pMax",
                "pmx",
                "max"
            ]
        )

        if high > 0:

            daily_data.append({
                "date": item.get("dEven", 0),
                "high": high
            })

    if len(daily_data) < 20:

        return {
            "status": "invalid",
            "symbol": symbol
        }

    # حذف اطلاعات روز جاری از تاریخچه
    # در صورت وجود

    today_date = int(
        datetime.now(
            ZoneInfo("Asia/Tehran")
        ).strftime("%Y%m%d")
    )

    completed_data = [
        item for item in daily_data
        if int(item["date"]) != today_date
    ]

    if len(completed_data) < 20:

        return {
            "status": "invalid",
            "symbol": symbol
        }

    # سقف ۲۰ روز معاملاتی گذشته

    last_20 = completed_data[-20:]

    high_20 = max(
        item["high"] for item in last_20
    )

    if high_20 <= 0:

        return {
            "status": "invalid",
            "symbol": symbol
        }

    # محاسبه فاصله قیمت تا مقاومت

    distance = (
        (today_price - high_20) / high_20
    ) * 100

    # شکست مقاومت

    if today_price >= high_20:

        return {
            "status": "breakout",
            "symbol": symbol,
            "price": today_price,
            "resistance": high_20,
            "distance": distance
        }

    # نزدیک مقاومت

    if distance >= -NEAR_RESISTANCE_PERCENT:

        return {
            "status": "near",
            "symbol": symbol,
            "price": today_price,
            "resistance": high_20,
            "distance": distance
        }

    return {
        "status": "normal",
        "symbol": symbol
    }


# ==========================================
# اجرای اصلی بورس‌یار
# ==========================================

def main():

    start_time = time.time()

    now = datetime.now(
        ZoneInfo("Asia/Tehran")
    ).strftime("%Y/%m/%d - %H:%M")

    print("\n================================")
    print("BourseYar Scanner Started")
    print("Time:", now)
    print("================================\n")

    # دریافت بازار

    raw_market = fetch_market()

    if not raw_market:

        send_bale(
            "⚠️ بورس‌یار | خطای دریافت اطلاعات بازار\n"
            f"🕒 زمان: {now}\n"
            "اطلاعات MarketWatch دریافت نشد."
        )

        raise RuntimeError("MarketWatch is empty")

    # ساخت فهرست نمادها

    candidates = []

    missing_price = 0
    missing_code = 0

    for item in raw_market:

        symbol = str(
            item.get("lva") or
            item.get("lVal18AFC") or ""
        ).strip()

        ins_code = item.get("insCode")

        price = get_field(
            item,
            [
                "pdv",
                "pDrCotVal",
                "pClosing"
            ]
        )

        if not symbol:
            continue

        if not ins_code:

            missing_code += 1
            continue

        if price <= 0:

            missing_price += 1
            continue

        candidates.append({

            "symbol": symbol,
            "insCode": ins_code,
            "price": price

        })

    total_candidates = len(candidates)

    candidates = candidates[:MAX_SYMBOLS]

    print("\nنمادهای دارای قیمت:", total_candidates)

    print("نمادهای انتخاب شده:", len(candidates))

    print("فاقد کد معاملاتی:", missing_code)

    print("فاقد قیمت معتبر:", missing_price)

    # ======================================
    # بررسی نمادها به صورت همزمان
    # ======================================

    results = []

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {

            executor.submit(
                analyze_symbol,
                candidate
            ): candidate

            for candidate in candidates

        }

        for future in concurrent.futures.as_completed(futures):

            try:

                result = future.result()

                results.append(result)

            except Exception as e:

                print("خطای تحلیل:", str(e))

                results.append({
                    "status": "api_error",
                    "symbol": "نامشخص"
                })

    # ======================================
    # دسته بندی نتایج
    # ======================================

    breakout = [
        x for x in results
        if x["status"] == "breakout"
    ]

    near = [
        x for x in results
        if x["status"] == "near"
    ]

    normal = [
        x for x in results
        if x["status"] == "normal"
    ]

    insufficient = [
        x for x in results
        if x["status"] == "insufficient"
    ]

    invalid = [
        x for x in results
        if x["status"] == "invalid"
    ]

    api_errors = [
        x for x in results
        if x["status"] == "api_error"
    ]

    elapsed = round(
        time.time() - start_time,
        1
    )

    # ======================================
    # ساخت گزارش
    # ======================================

    msg = (
        "🧠 بورس‌یار | گزارش اسکن شکست مقاومت\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 زمان: {now}\n\n"

        f"📊 کل نمادهای دریافتی بازار: {len(raw_market)}\n"
        f"🔍 نمادهای دارای قیمت معتبر: {total_candidates}\n"
        f"🎯 نمادهای انتخاب‌شده: {len(candidates)}\n"
        f"✅ نمادهای بررسی‌شده: {len(results)}\n\n"

        "📈 نتیجه تحلیل:\n"
        f"🚀 شکست مقاومت: {len(breakout)}\n"
        f"👀 نزدیک مقاومت: {len(near)}\n"
        f"➖ بدون شرایط: {len(normal)}\n\n"

        "⚠️ وضعیت اطلاعات:\n"
        f"📁 تاریخچه ناکافی: {len(insufficient)}\n"
        f"📁 تاریخچه نامعتبر: {len(invalid)}\n"
        f"❌ خطای دریافت تاریخچه: {len(api_errors)}\n"
        f"⚠️ فاقد قیمت معتبر: {missing_price}\n"
        f"⚠️ فاقد کد معاملاتی: {missing_code}\n\n"

        f"⏱ مدت اسکن: {elapsed} ثانیه\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    # ======================================
    # نمایش شکست مقاومت
    # ======================================

    if breakout:

        msg += "\n🚀 سیگنال‌های شکست مقاومت:\n\n"

        for item in sorted(
            breakout,
            key=lambda x: x["distance"],
            reverse=True
        )[:20]:

            msg += (
                f"🟢 {item['symbol']}\n"
                f"قیمت: {item['price']:,.0f}\n"
                f"مقاومت: {item['resistance']:,.0f}\n"
                f"فاصله از مقاومت: {item['distance']:.2f}%\n"
                "──────────────\n"
            )

    else:

        msg += (
            "\n🔍 در این مرحله هیچ نمادی "
            "شکست مقاومت تأییدشده نداشت.\n"
        )

    # ======================================
    # نمایش نمادهای نزدیک مقاومت
    # ======================================

    if near:

        msg += "\n👀 نمادهای نزدیک مقاومت:\n\n"

        for item in sorted(
            near,
            key=lambda x: x["distance"],
            reverse=True
        )[:15]:

            msg += (
                f"🔸 {item['symbol']}\n"
                f"قیمت: {item['price']:,.0f}\n"
                f"مقاومت: {item['resistance']:,.0f}\n"
                f"فاصله: {item['distance']:.2f}%\n"
                "──────────────\n"
            )

    # ======================================
    # نمایش خطاهای نمونه
    # ======================================

    if insufficient:

        msg += "\n📂 نمونه تاریخچه ناکافی:\n"

        msg += ", ".join(
            x["symbol"] for x in insufficient[:10]
        )

    if invalid:

        msg += "\n\n⚠️ نمونه تاریخچه نامعتبر:\n"

        msg += ", ".join(
            x["symbol"] for x in invalid[:10]
        )

    if api_errors:

        msg += "\n\n❌ نمونه خطاهای API:\n"

        msg += ", ".join(
            x["symbol"] for x in api_errors[:10]
        )

    msg += "\n\n━━━━━━━━━━━━━━━━━━\n"
    msg += "🧠 BourseYar | نسخه تشخیصی"

    # ======================================
    # ارسال گزارش
    # ======================================

    sent = send_bale(msg)

    if not sent:

        raise RuntimeError(
            "ارسال گزارش به بله ناموفق بود."
        )

    print("\nاسکن با موفقیت به پایان رسید.")

    print("تعداد شکست مقاومت:", len(breakout))

    print("تعداد نزدیک مقاومت:", len(near))

    print("زمان اجرا:", elapsed)


# ==========================================
# شروع برنامه
# ==========================================

if __name__ == "__main__":

    main()

---

۵. تنظیمات GitHub

این نسخه همچنان به همان دو Secret قبلی نیاز دارد:

BALE_TOKEN
BALE_CHAT_ID

نیازی به تغییر نام آن‌ها نیست.

۶. بعد از اجرای کد چه چیزی می‌خواهیم؟

وقتی نسخه جدید اجرا شد، یک گزارش شبیه این دریافت می‌کنی:

شاخص| تعداد فرضی
کل نمادهای بازار| ۸۰۰
نمادهای دارای قیمت| ۶۵۰
نمادهای بررسی‌شده| ۵۰۰
شکست مقاومت| ۸
نزدیک مقاومت| ۲۱
تاریخچه ناکافی| ۱۲
تاریخچه نامعتبر| ۵
خطای API| ۳

این اعداد صرفاً نمونه هستند، نه نتیجه اسکن واقعی.

یک نکته مهم: این نسخه هنوز فیلتر شکست مقاومت خام است و سیگنال آن به‌تنهایی به معنی پیشنهاد خرید نیست. همچنین اگر فیلدهای API با نام‌های پیش‌بینی‌شده متفاوت باشند، گزارش خطا به ما کمک می‌کند آن‌ها را دقیق اصلاح کنیم.

مرحله بعد: گزارش واقعی این نسخه را از کانال بله برایم بفرست تا مشخص کنیم کدام قسمت دریافت اطلاعات یا محاسبه مقاومت نیاز به اصلاح دارد.
