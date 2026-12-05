import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

# ==========================================
# تنظیمات خروجی
# ==========================================

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")

BALE_URL = (
    f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    if BALE_TOKEN else None
)

# ==========================================
# آدرس API های TSETMC
# ==========================================

TSETMC_URL = (
    "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
)

HISTORY_URL = (
    "https://cdn.tsetmc.com/api/ClosingPrice/"
    "GetClosingPriceDailyList/{}/0"
)

CLIENT_URL = (
    "https://cdn.tsetmc.com/api/ClientType/"
    "GetClientType/{}/1"
)

# ==========================================
# تنظیمات اسکن
# ==========================================

MAX_CANDIDATES = 250
MAX_SCAN_SECONDS = 240

MIN_TRADE_VALUE = 20_000_000_000

MIN_HISTORY = 40
HISTORY_DAYS = 60

TOP_RESULTS = 15

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/"
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)

# ==========================================
# تبدیل عدد
# ==========================================

def to_number(value):
    try:
        if value is None or value is False:
            return 0.0

        return float(value)

    except (ValueError, TypeError):
        return 0.0


# ==========================================
# دریافت مقدار از چند نام احتمالی فیلد
# ==========================================

def get_field(data, *keys):

    for key in keys:

        value = data.get(key)

        if value is not None:
            number = to_number(value)

            if number != 0:
                return number

    return 0.0


# ==========================================
# محاسبه RSI
# ==========================================

def calculate_rsi(prices, period=14):

    if len(prices) < period + 1:
        return 50.0

    gains = []
    losses = []

    for i in range(1, len(prices)):

        diff = prices[i] - prices[i - 1]

        if diff > 0:
            gains.append(diff)
            losses.append(0)

        else:
            gains.append(0)
            losses.append(abs(diff))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):

        avg_gain = (
            avg_gain * (period - 1) + gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1) + losses[i]
        ) / period

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


# ==========================================
# دریافت دیده بان بازار
# ==========================================

def get_market_watch():

    try:

        response = SESSION.get(
            TSETMC_URL,
            timeout=25
        )

        response.raise_for_status()

        data = response.json()

        market = data.get("marketwatch", [])

        if not isinstance(market, list):
            return []

        print(
            f"تعداد رکوردهای بازار: {len(market)}"
        )

        return market

    except Exception as error:

        print(
            f"خطا در دریافت بازار: {error}"
        )

        return []


# ==========================================
# دریافت تاریخچه قیمت
# ==========================================

def get_history(ins_code):

    try:

        response = SESSION.get(
            HISTORY_URL.format(ins_code),
            timeout=15
        )

        response.raise_for_status()

        data = response.json()

        history = data.get("closingPriceDaily", [])

        if not isinstance(history, list):
            return []

        history = sorted(
            history,
            key=lambda x: x.get("dEven", 0)
        )

        return history[-HISTORY_DAYS:]

    except Exception as error:

        print(
            f"خطای تاریخچه {ins_code}: {error}"
        )

        return []


# ==========================================
# دریافت اطلاعات حقیقی و حقوقی
# ==========================================

def get_client_type(ins_code):

    try:

        response = SESSION.get(
            CLIENT_URL.format(ins_code),
            timeout=15
        )

        response.raise_for_status()

        data = response.json()

        client_data = data.get("clientType", [])

        if not client_data:
            return None

        # آخرین رکورد موجود
        item = client_data[0]

        return {

            "buy_i_vol": get_field(
                item,
                "buy_I_Volume"
            ),

            "sell_i_vol": get_field(
                item,
                "sell_I_Volume"
            ),

            "buy_i_count": get_field(
                item,
                "buy_CountI",
                "buy_I_Count"
            ),

            "sell_i_count": get_field(
                item,
                "sell_CountI",
                "sell_I_Count"
            )

        }

    except Exception as error:

        print(
            f"خطای اطلاعات حقیقی {ins_code}: {error}"
        )

        return None


# ==========================================
# بررسی اولیه نمادها
# ==========================================

def prepare_candidates(market):

    candidates = []

    for item in market:

        symbol = str(
            item.get("lva") or ""
        ).strip()

        ins_code = item.get("insCode")

        price = get_field(
            item,
            "pdv",
            "pmd",
            "pDrCotVal"
        )

        value = get_field(
            item,
            "qtc",
            "qTotCap"
        )

        if not symbol or not ins_code:
            continue

        if price <= 0:
            continue

        if value < MIN_TRADE_VALUE:
            continue

        candidates.append({

            "symbol": symbol,

            "name": item.get("lvc") or "",

            "insCode": ins_code,

            "price": price,

            "value": value

        })

    candidates.sort(
        key=lambda x: x["value"],
        reverse=True
    )

    return candidates[:MAX_CANDIDATES]


# ==========================================
# تحلیل تاریخچه قیمت
# ==========================================

def analyze_history(history, current_price):

    if len(history) < MIN_HISTORY:
        return None

    closes = []

    highs = []

    lows = []

    volumes = []

    for item in history:

        close = get_field(
            item,
            "pDrCotVal",
            "pdv",
            "pClosing",
            "pcl"
        )

        high = get_field(
            item,
            "priceMax",
            "pMax",
            "pmx"
        )

        low = get_field(
            item,
            "priceMin",
            "pMin",
            "pmn"
        )

        volume = get_field(
            item,
            "qTotTran5J",
            "qtj"
        )

        if close <= 0:
            continue

        closes.append(close)

        highs.append(high if high > 0 else close)

        lows.append(low if low > 0 else close)

        volumes.append(volume)

    if len(closes) < MIN_HISTORY:
        return None

    # تاریخچه مرتب شده از قدیمی به جدید است

    today_price = current_price

    # کف و سقف 60 روزه

    low60 = min(lows[-60:])

    high60 = max(highs[-60:])

    # کف و سقف 30 روزه

    low30 = min(lows[-30:])

    # فاصله از کف و سقف

    distance_low60 = (
        (today_price - low60) / low60
    ) * 100 if low60 > 0 else 0

    distance_low30 = (
        (today_price - low30) / low30
    ) * 100 if low30 > 0 else 0

    distance_high60 = (
        (high60 - today_price) / high60
    ) * 100 if high60 > 0 else 0

    # میانگین حجم 20 روزه بدون روز جاری

    previous_volumes = volumes[-21:-1]

    avg_volume20 = (
        sum(previous_volumes) / len(previous_volumes)
        if previous_volumes else 0
    )

    today_volume = volumes[-1]

    volume_ratio = (
        today_volume / avg_volume20
        if avg_volume20 > 0 else 0
    )

    # میانگین قیمت

    ma20 = (
        sum(closes[-20:]) / 20
    )

    ma50 = (
        sum(closes[-50:]) / 50
    )

    # RSI

    rsi_today = calculate_rsi(
        closes[-30:]
    )

    rsi_yesterday = calculate_rsi(
        closes[-31:-1]
    )

    return {

        "low30": low30,

        "low60": low60,

        "high60": high60,

        "distance_low30": distance_low30,

        "distance_low60": distance_low60,

        "distance_high60": distance_high60,

        "avg_volume20": avg_volume20,

        "today_volume": today_volume,

        "volume_ratio": volume_ratio,

        "ma20": ma20,

        "ma50": ma50,

        "rsi": rsi_today,

        "rsi_previous": rsi_yesterday

    }


# ==========================================
# تحلیل پول حقیقی و قدرت خریدار
# ==========================================

def analyze_smart_money(client, price):

    if not client:
        return None

    buy_volume = client["buy_i_vol"]

    sell_volume = client["sell_i_vol"]

    buy_count = client["buy_i_count"]

    sell_count = client["sell_i_count"]

    buy_value = buy_volume * price

    sell_value = sell_volume * price

    net_money = buy_value - sell_value

    # قدرت خریدار حقیقی به فروشنده حقیقی

    buyer_power = 0

    if buy_count > 0 and sell_count > 0:

        avg_buy = buy_volume / buy_count

        avg_sell = sell_volume / sell_count

        if avg_sell > 0:

            buyer_power = avg_buy / avg_sell

    return {

        "buy_value": buy_value,

        "sell_value": sell_value,

        "net_money": net_money,

        "buyer_power": buyer_power

    }


# ==========================================
# امتیازدهی بورس یار
# ==========================================

def calculate_score(history_data, smart_money):

    score = 0

    # 1. نزدیکی به کف قیمتی: 20 امتیاز

    distance = history_data["distance_low60"]

    if distance <= 8:
        score += 20

    elif distance <= 15:
        score += 15

    elif distance <= 25:
        score += 8

    # 2. ورود پول حقیقی: 20 امتیاز

    if smart_money:

        if smart_money["net_money"] > 0:
            score += 10

        if smart_money["buyer_power"] >= 2:
            score += 10

        elif smart_money["buyer_power"] >= 1.3:
            score += 6

    # 3. قدرت خریدار: 15 امتیاز

    if smart_money:

        power = smart_money["buyer_power"]

        if power >= 2:
            score += 15

        elif power >= 1.5:
            score += 10

        elif power >= 1.2:
            score += 5

    # 4. حجم غیرعادی: 15 امتیاز

    ratio = history_data["volume_ratio"]

    if ratio >= 2:
        score += 15

    elif ratio >= 1.5:
        score += 12

    elif ratio >= 1.2:
        score += 8

    # 5. وضعیت تکنیکال: 15 امتیاز

    if history_data["rsi"] > history_data["rsi_previous"]:
        score += 5

    if 30 <= history_data["rsi"] <= 60:
        score += 5

    if history_data["ma20"] > history_data["ma50"]:
        score += 5

    # 6. نقدشوندگی: 10 امتیاز

    # این بخش در مرحله انتخاب نامزدها
    # بر اساس ارزش معاملات کنترل شده است.

    # 7. فاصله از سقف و جلوگیری از تعقیب قیمت

    if history_data["distance_high60"] >= 15:
        score += 10

    elif history_data["distance_high60"] >= 8:
        score += 5

    return min(score, 100)


# ==========================================
# تحلیل نهایی نماد
# ==========================================

def analyze_symbol(candidate):

    symbol = candidate["symbol"]

    ins_code = candidate["insCode"]

    price = candidate["price"]

    history = get_history(ins_code)

    if not history:
        return None

    history_data = analyze_history(
        history,
        price
    )

    if not history_data:
        return None

    smart_data = get_client_type(ins_code)

    smart_money = analyze_smart_money(
        smart_data,
        price
    )

    score = calculate_score(
        history_data,
        smart_money
    )

    # حذف نمادهایی که از کف فاصله زیادی گرفته‌اند

    if history_data["distance_low60"] > 30:
        return None

    # حذف نمادهایی که نزدیک سقف 60 روزه هستند

    if history_data["distance_high60"] < 8:
        return None

    # حداقل امتیاز

    if score < 45:
        return None

    return {

        "symbol": symbol,

        "name": candidate["name"],

        "price": price,

        "value": candidate["value"],

        "score": score,

        "rsi": history_data["rsi"],

        "distance_low30": history_data["distance_low30"],

        "distance_low60": history_data["distance_low60"],

        "distance_high60": history_data["distance_high60"],

        "volume_ratio": history_data["volume_ratio"],

        "buyer_power": (
            smart_money["buyer_power"]
            if smart_money else 0
        ),

        "net_money": (
            smart_money["net_money"]
            if smart_money else 0
        ),

        "ma20": history_data["ma20"],

        "ma50": history_data["ma50"],

        "smart_money_available": smart_money is not None

    }


# ==========================================
# دسته بندی وضعیت نماد
# ==========================================

def get_status(stock):

    if (
        stock["score"] >= 75
        and stock["volume_ratio"] >= 1.5
        and stock["net_money"] > 0
    ):

        return "🟢 فرصت قوی"

    if stock["score"] >= 60:

        return "🟡 زیر نظر"

    return "⚪ نیازمند بررسی"


# ==========================================
# ساخت گزارش بله
# ==========================================

def create_message(results, scanned, now):

    msg = (
        "🧠 بورس‌یار | سامانه هوشمند شکار سهام جامانده\n"
        f"🕒 زمان بررسی: {now}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🔍 تعداد نمادهای بررسی‌شده: {scanned}\n"
        f"🎯 تعداد فرصت‌های شناسایی‌شده: {len(results)}\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    if not results:

        msg += (
            "\n⚠️ در این مرحله نمادی با شرایط امتیازدهی "
            "بورس‌یار شناسایی نشد.\n"
        )

        return msg

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    msg += "\n🏆 فرصت‌های برتر بازار:\n"

    for index, stock in enumerate(
        results[:TOP_RESULTS],
        start=1
    ):

        status = get_status(stock)

        net_money = stock["net_money"]

        if net_money > 0:
            money_text = f"ورود {net_money:,.0f}"

        elif net_money < 0:
            money_text = f"خروج {abs(net_money):,.0f}"

        else:
            money_text = "نامشخص"

        power_text = (
            f"{stock['buyer_power']:.2f} برابر"
            if stock["buyer_power"] > 0
            else "نامشخص"
        )

        msg += (
            f"\n\n{index}. 🔹 {stock['symbol']}\n"
            f"🏢 نام شرکت: {stock['name']}\n"
            f"💰 قیمت: {stock['price']:,.0f}\n"
            f"⭐ امتیاز بورس‌یار: {stock['score']}/100\n"
            f"📍 فاصله از کف ۳۰ روزه: "
            f"{stock['distance_low30']:.1f}%\n"
            f"📍 فاصله از کف ۶۰ روزه: "
            f"{stock['distance_low60']:.1f}%\n"
            f"📉 فاصله از سقف ۶۰ روزه: "
            f"{stock['distance_high60']:.1f}%\n"
            f"📦 نسبت حجم به میانگین: "
            f"{stock['volume_ratio']:.2f}x\n"
            f"📊 RSI: {stock['rsi']:.1f}\n"
            f"🧠 قدرت خریدار: {power_text}\n"
            f"💵 وضعیت پول حقیقی: {money_text}\n"
            f"🚦 وضعیت: {status}\n"
            "━━━━━━━━━━━━━━━━━━"
        )

    msg += (
        "\n\n⚠️ مبالغ پول حقیقی به ریال هستند.\n"
        "⚠️ امتیازها ابزار غربالگری هستند، نه سیگنال قطعی خرید.\n"
        "⚠️ اطلاعات ناقص حقیقی و حقوقی به‌عنوان داده معتبر "
        "در نظر گرفته نمی‌شود."
    )

    return msg


# ==========================================
# ارسال پیام به بله
# ==========================================

def send_to_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        print("تنظیمات ربات بله موجود نیست.")

        return False

    chunks = [
        message[i:i + 3900]
        for i in range(0, len(message), 3900)
    ]

    success = True

    for chunk in chunks:

        try:

            response = SESSION.post(
                BALE_URL,
                json={
                    "chat_id": BALE_CHAT_ID,
                    "text": chunk
                },
                timeout=30
            )

            print(
                f"پاسخ بله: {response.status_code}"
            )

            response.raise_for_status()

            result = response.json()

            if not result.get("ok", False):
                success = False

        except Exception as error:

            print(
                f"خطا در ارسال بله: {error}"
            )

            success = False

    return success


# ==========================================
# اجرای اصلی بورس‌یار
# ==========================================

def main():

    start_time = time.time()

    now = datetime.now(
        ZoneInfo("Asia/Tehran")
    ).strftime("%Y/%m/%d - %H:%M")

    print("=" * 50)

    print("شروع اسکن هوشمند بورس‌یار 8217")

    print("=" * 50)

    # دریافت بازار

    market = get_market_watch()

    if not market:

        print("اطلاعات بازار دریافت نشد.")

        return

    # انتخاب نامزدهای اولیه

    candidates = prepare_candidates(market)

    print(
        f"تعداد نامزدهای اولیه: {len(candidates)}"
    )

    results = []

    scanned = 0

    # بررسی نمادها

    for index, candidate in enumerate(
        candidates,
        start=1
    ):

        if time.time() - start_time > MAX_SCAN_SECONDS:

            print(
                "زمان اسکن به پایان رسید."
            )

            break

        symbol = candidate["symbol"]

        print(
            f"[{index}/{len(candidates)}] بررسی {symbol}"
        )

        try:

            stock = analyze_symbol(candidate)

            scanned += 1

            if stock:

                results.append(stock)

                print(
                    f"✅ {symbol} | امتیاز: {stock['score']}"
                )

            time.sleep(0.08)

        except Exception as error:

            print(
                f"خطا در تحلیل {symbol}: {error}"
            )

            continue

    # مرتب سازی نتایج

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    print("=" * 50)

    print(
        f"تعداد نمادهای بررسی شده: {scanned}"
    )

    print(
        f"تعداد فرصت های شناسایی شده: {len(results)}"
    )

    print("=" * 50)

    # ساخت و ارسال گزارش

    message = create_message(
        results,
        scanned,
        now
    )

    sent = send_to_bale(message)

    if sent:

        print(
            "گزارش بورس‌یار با موفقیت ارسال شد."
        )

    else:

        print(
            "ارسال گزارش با خطا مواجه شد."
        )

    print(
        f"مدت زمان اجرا: "
        f"{time.time() - start_time:.1f} ثانیه"
    )


if __name__ == "__main__":

    main()
