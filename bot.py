import os
import sys
import time
import requests
import concurrent.futures

from datetime import datetime
from zoneinfo import ZoneInfo
from threading import local

# =====================================================
# BOURSEYAR SMART HUNTER
# FINAL VERSION 4.0
# =====================================================

sys.stdout.reconfigure(encoding="utf-8")

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")

BASE_URL = "https://cdn.tsetmc.com/api"

MARKET_URL = BASE_URL + "/ClosingPrice/GetMarketWatch"

HISTORY_URL = (
    BASE_URL +
    "/ClosingPrice/GetClosingPriceDailyList/{}/0"
)

MONEY_URL = (
    BASE_URL +
    "/ClientType/GetClientType/{}/1/0"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.tsetmc.com/"
}

MAX_WORKERS = 8
MIN_HISTORY = 60

MIN_SCORE = 55
STRONG_SCORE = 80

# فقط بازارهای موردنظر
ALLOWED_FLOWS = {1, 2, 4}

# فقط سهام عادی
STOCK_TYPE = 300

thread_local = local()


# =====================================================
# SESSION
# =====================================================

def get_session():

    if not hasattr(thread_local, "session"):

        thread_local.session = requests.Session()

        thread_local.session.headers.update(HEADERS)

    return thread_local.session


def get_json(url, timeout=25):

    response = get_session().get(
        url,
        timeout=timeout
    )

    response.raise_for_status()

    return response.json()


# =====================================================
# UTILITIES
# =====================================================

def num(value):

    try:

        if value is None:
            return 0.0

        return float(value)

    except:

        return 0.0


def get_value(data, keys):

    for key in keys:

        if key in data:

            value = num(data[key])

            if value != 0:
                return value

    return 0.0


def clamp(value, minimum=0, maximum=100):

    return max(
        minimum,
        min(maximum, value)
    )


def percent(a, b):

    if b == 0:
        return 0

    return ((a - b) / b) * 100


# =====================================================
# BALE
# =====================================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        print("ERROR: BALE CONFIGURATION")

        return False

    url = (
        f"https://tapi.bale.ai/bot"
        f"{BALE_TOKEN}/sendMessage"
    )

    success = True

    for i in range(0, len(message), 3500):

        try:

            response = requests.post(
                url,
                json={
                    "chat_id": BALE_CHAT_ID,
                    "text": message[i:i+3500]
                },
                timeout=25
            )

            result = response.json()

            if not result.get("ok", False):

                print("BALE ERROR:", result)

                success = False

        except Exception as e:

            print("BALE ERROR:", str(e))

            success = False

    return success


# =====================================================
# MARKET WATCH
# =====================================================

def fetch_market():

    params = [
        ("market", "0"),
        ("industrialGroup", ""),
        ("withBestLimits", "false"),
        ("showTraded", "false"),
        ("hEven", "0"),
        ("RefID", "0")
    ]

    for i in range(9):

        params.append(
            (f"paperTypes[{i}]", str(i+1))
        )

    data = get_session().get(
        MARKET_URL,
        params=params,
        timeout=35
    ).json()

    return data.get("marketwatch", [])


# =====================================================
# FILTER STOCKS
# =====================================================

def filter_stocks(market):

    stocks = []

    for item in market:

        symbol = str(
            item.get("lva")
            or item.get("lVal18AFC")
            or ""
        ).strip()

        ins_code = item.get("insCode")

        flow = int(
            num(item.get("flow", -1))
        )

        stock_type = int(
            num(
                item.get("yVal")
                or item.get("yval")
                or -1
            )
        )

        price = get_value(
            item,
            ["pl", "pDrCotVal", "pdv"]
        )

        volume = get_value(
            item,
            ["qTotTran5J", "tvol"]
        )

        if not symbol or not ins_code:
            continue

        # فقط بورس، فرابورس و بازار پایه

        if flow not in ALLOWED_FLOWS:
            continue

        # فقط سهام عادی؛ حذف صندوق و سایر ابزارها

        if stock_type != STOCK_TYPE:
            continue

        if price <= 0:
            continue

        stocks.append({

            "symbol": symbol,

            "insCode": ins_code,

            "price": price,

            "volume": volume,

            "flow": flow,

            "industry": str(
                item.get("csv")
                or item.get("cSecVal")
                or "نامشخص"
            ).strip()

        })

    return stocks


# =====================================================
# HISTORY
# =====================================================

def fetch_history(ins_code):

    try:

        data = get_json(
            HISTORY_URL.format(ins_code)
        )

        history = data.get(
            "closingPriceDaily",
            []
        )

        return sorted(
            history,
            key=lambda x: x.get("dEven", 0)
        )

    except Exception as e:

        print("HISTORY ERROR:", ins_code, str(e))

        return []


# =====================================================
# REAL MONEY FLOW
# =====================================================

def fetch_money(ins_code):

    try:

        data = get_json(
            MONEY_URL.format(ins_code)
        )

        result = data.get("clientType")

        if isinstance(result, list):

            return result[-1] if result else {}

        if isinstance(result, dict):

            return result

        return {}

    except Exception as e:

        print("MONEY ERROR:", ins_code, str(e))

        return {}


def analyze_money(data, price):

    result = {

        "score": 0,

        "net_money": 0,

        "power": 0,

        "valid": False,

        "status": "نامشخص"

    }

    if not isinstance(data, dict):
        return result

    buy_volume = get_value(
        data,
        ["buy_I_Volume"]
    )

    sell_volume = get_value(
        data,
        ["sell_I_Volume"]
    )

    buy_count = get_value(
        data,
        ["buy_CountI", "buy_I_Count"]
    )

    sell_count = get_value(
        data,
        ["sell_CountI", "sell_I_Count"]
    )

    if buy_volume <= 0 or sell_volume <= 0:

        return result

    buy_value = get_value(
        data,
        ["buy_I_Value"]
    )

    sell_value = get_value(
        data,
        ["sell_I_Value"]
    )

    # در صورت نبود ارزش، تخمین با قیمت

    if buy_value > 0 and sell_value > 0:

        net_money = buy_value - sell_value

    else:

        net_money = (
            buy_volume - sell_volume
        ) * price

    avg_buy = (
        buy_volume / buy_count
        if buy_count > 0 else 0
    )

    avg_sell = (
        sell_volume / sell_count
        if sell_count > 0 else 0
    )

    power = (
        avg_buy / avg_sell
        if avg_sell > 0 else 0
    )

    score = 0

    if net_money > 0:
        score += 15

    if power >= 2:
        score += 15

    elif power >= 1.5:
        score += 12

    elif power >= 1:
        score += 7

    result.update({

        "score": score,

        "net_money": net_money,

        "power": power,

        "valid": True,

        "status": (
            "ورود پول"
            if net_money > 0
            else "خروج پول"
        )

    })

    return result


# =====================================================
# EMA
# =====================================================

def ema(values, period):

    if len(values) < period:
        return []

    multiplier = 2 / (period + 1)

    result = [
        sum(values[:period]) / period
    ]

    for value in values[period:]:

        result.append(
            value * multiplier
            + result[-1] * (1-multiplier)
        )

    return result


# =====================================================
# RSI
# =====================================================

def calculate_rsi(values, period=14):

    if len(values) < period + 1:
        return 50

    changes = [

        values[i] - values[i-1]

        for i in range(1, len(values))

    ]

    gains = [
        max(x, 0) for x in changes
    ]

    losses = [
        abs(min(x, 0)) for x in changes
    ]

    avg_gain = sum(gains[:period]) / period

    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):

        avg_gain = (
            avg_gain * (period-1)
            + gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period-1)
            + losses[i]
        ) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1+rs))


# =====================================================
# MACD
# =====================================================

def calculate_macd(values):

    fast = ema(values, 12)

    slow = ema(values, 26)

    if not fast or not slow:

        return 0, 0, 0

    aligned = slow[-len(fast):]

    macd_line = [

        a-b

        for a, b in zip(fast, aligned)

    ]

    signal = ema(macd_line, 9)

    if not signal:

        return macd_line[-1], 0, 0

    histogram = (
        macd_line[-1] - signal[-1]
    )

    return (
        macd_line[-1],
        signal[-1],
        histogram
    )


# =====================================================
# ATR
# =====================================================

def calculate_atr(
    highs,
    lows,
    closes,
    period=10
):

    tr = []

    for i in range(1, len(closes)):

        value = max(

            highs[i]-lows[i],

            abs(highs[i]-closes[i-1]),

            abs(lows[i]-closes[i-1])

        )

        tr.append(value)

    if len(tr) < period:
        return []

    result = [
        sum(tr[:period])/period
    ]

    for value in tr[period:]:

        result.append(

            (
                result[-1]*(period-1)
                + value
            ) / period

        )

    return result


# =====================================================
# SUPERTREND
# =====================================================

def calculate_supertrend(
    highs,
    lows,
    closes,
    period=10,
    multiplier=3
):

    atr = calculate_atr(
        highs,
        lows,
        closes,
        period
    )

    if not atr:
        return None

    offset = len(closes)-len(atr)

    upper = []

    lower = []

    trends = []

    for i, current_atr in enumerate(atr):

        index = offset+i

        middle = (
            highs[index]+lows[index]
        )/2

        basic_upper = (
            middle+multiplier*current_atr
        )

        basic_lower = (
            middle-multiplier*current_atr
        )

        if i == 0:

            upper.append(basic_upper)

            lower.append(basic_lower)

            trends.append(1)

            continue

        previous_close = closes[index-1]

        final_upper = (

            min(basic_upper, upper[-1])

            if previous_close <= upper[-1]

            else basic_upper

        )

        final_lower = (

            max(basic_lower, lower[-1])

            if previous_close >= lower[-1]

            else basic_lower

        )

        if trends[-1] == 1:

            current_trend = (

                -1

                if closes[index] < final_lower

                else 1

            )

        else:

            current_trend = (

                1

                if closes[index] > final_upper

                else -1

            )

        upper.append(final_upper)

        lower.append(final_lower)

        trends.append(current_trend)

    return {

        "trend": trends[-1],

        "previous": trends[-2],

        "line": (

            lower[-1]

            if trends[-1] == 1

            else upper[-1]

        )

    }


# =====================================================
# MOMENTUM
# =====================================================

def analyze_momentum(closes):

    rsi = calculate_rsi(closes)

    previous_rsi = calculate_rsi(
        closes[:-1]
    )

    macd, signal, histogram = calculate_macd(
        closes
    )

    score = 0

    if 50 <= rsi <= 65:
        score += 10

    elif 45 <= rsi < 50:
        score += 6

    elif 65 < rsi <= 75:
        score += 7

    if rsi > previous_rsi:
        score += 5

    if macd > signal:
        score += 7

    if histogram > 0:
        score += 3

    return {

        "score": score,

        "rsi": rsi,

        "macd": macd,

        "signal": signal,

        "histogram": histogram

    }


# =====================================================
# PRICE STRUCTURE
# =====================================================

def analyze_structure(
    closes,
    highs,
    lows,
    volumes
):

    ema20 = ema(closes, 20)

    ema50 = ema(closes, 50)

    if not ema20 or not ema50:
        return None

    avg_volume = (
        sum(volumes[-21:-1])/20
    )

    volume_ratio = (

        volumes[-1]/avg_volume

        if avg_volume > 0

        else 0

    )

    high20 = max(highs[-21:-1])

    low20 = min(lows[-21:-1])

    high50 = max(highs[-51:-1])

    current = closes[-1]

    distance = percent(
        current,
        high20
    )

    return {

        "ema20": ema20[-1],

        "ema50": ema50[-1],

        "volume_ratio": volume_ratio,

        "high20": high20,

        "high50": high50,

        "low20": low20,

        "distance": distance,

        "bullish": (

            current > ema20[-1]

            and ema20[-1] > ema50[-1]

        )

    }


# =====================================================
# START HUNTER SCORE
# =====================================================

def start_score(
    money,
    momentum,
    supertrend,
    structure
):

    score = 0

    score += money["score"]

    score += momentum["score"]

    score += supertrend["score"]

    distance_from_high = structure["distance"]

    volume = structure["volume_ratio"]

    if -8 <= distance_from_high <= 0:
        score += 10

    elif 0 < distance_from_high <= 2:
        score += 8

    elif -15 <= distance_from_high < -8:
        score += 6

    if volume >= 2:
        score += 10

    elif volume >= 1.5:
        score += 7

    elif volume >= 1:
        score += 4

    return int(clamp(score, 0, 99))


# =====================================================
# TREND HUNTER SCORE
# =====================================================

def trend_score(
    money,
    momentum,
    supertrend,
    structure
):

    score = 0

    score += money["score"]

    score += momentum["score"]

    if supertrend["trend"] == 1:
        score += 25

    if structure["bullish"]:
        score += 10

    if structure["volume_ratio"] >= 1.5:
        score += 10

    elif structure["volume_ratio"] >= 1:
        score += 5

    return int(clamp(score, 0, 99))


# =====================================================
# PIVOT
# =====================================================

def find_pivots(values, radius=3, mode="high"):

    pivots = []

    for i in range(
        radius,
        len(values)-radius
    ):

        window = values[
            i-radius:i+radius+1
        ]

        if mode == "high":

            if values[i] == max(window):

                pivots.append(
                    (i, values[i])
                )

        else:

            if values[i] == min(window):

                pivots.append(
                    (i, values[i])
                )

    return pivots


# =====================================================
# TARGETS
# =====================================================

def calculate_targets(
    highs,
    lows,
    closes,
    supertrend_line
):

    current = closes[-1]

    recent_highs = highs[-60:]

    recent_lows = lows[-60:]

    hp = find_pivots(
        recent_highs,
        3,
        "high"
    )

    lp = find_pivots(
        recent_lows,
        3,
        "low"
    )

    resistances = [

        value

        for _, value in hp

        if value > current

    ]

    target1 = (

        min(resistances)

        if resistances

        else 0

    )

    impulse_low = 0

    impulse_high = 0

    if hp:

        last_index, last_high = hp[-1]

        previous_lows = [

            (i, value)

            for i, value in lp

            if i < last_index

        ]

        if previous_lows:

            impulse_low = previous_lows[-1][1]

            impulse_high = last_high

    if impulse_high <= impulse_low:

        impulse_low = min(recent_lows)

        impulse_high = max(recent_highs)

    wave = impulse_high-impulse_low

    target2 = (

        impulse_low+wave*1.272

        if wave > 0

        else 0

    )

    target3 = (

        impulse_low+wave*1.618

        if wave > 0

        else 0

    )

    if target2 <= current:
        target2 = 0

    if target3 <= current:
        target3 = 0

    if target1 <= current:
        target1 = 0

    supports = [

        x

        for x in [

            supertrend_line,

            min(recent_lows[-20:])

        ]

        if 0 < x < current

    ]

    stop = (

        max(supports)

        if supports

        else 0

    )

    return {

        "target1": target1,

        "target2": target2,

        "target3": target3,

        "stop": stop

    }


# =====================================================
# CLASSIFICATION
# =====================================================

def classify(
    start,
    trend,
    supertrend,
    structure
):

    if (

        trend >= 65

        and supertrend["trend"] == 1

        and structure["bullish"]

    ):

        return "ادامه روند صعودی"

    if (

        start >= 65

        and supertrend["trend"] == 1

    ):

        return "شروع روند صعودی"

    if (

        start >= 55

        and supertrend["trend"] == -1

    ):

        return "آماده تغییر روند - تأیید نشده"

    if trend >= 55:

        return "روند صعودی در حال بررسی"

    return "نامشخص / بررسی"


# =====================================================
# SYMBOL ANALYSIS
# =====================================================

def analyze_symbol(stock):

    symbol = stock["symbol"]

    ins_code = stock["insCode"]

    current_price = stock["price"]

    history = fetch_history(ins_code)

    if len(history) < MIN_HISTORY:
        return None

    closes = []

    highs = []

    lows = []

    volumes = []

    for item in history:

        close = get_value(
            item,
            ["pClosing", "pDrCotVal"]
        )

        high = get_value(
            item,
            ["priceMax", "pMax"]
        )

        low = get_value(
            item,
            ["priceMin", "pMin"]
        )

        volume = get_value(
            item,
            ["zTotTran", "qTotTran5J", "tvol"]
        )

        if close <= 0 or high <= 0 or low <= 0:
            continue

        closes.append(close)

        highs.append(high)

        lows.append(low)

        volumes.append(volume)

    if len(closes) < MIN_HISTORY:
        return None

    # افزودن قیمت زنده در صورت نبود رکورد امروز

    today = int(
        datetime.now(
            ZoneInfo("Asia/Tehran")
        ).strftime("%Y%m%d")
    )

    last_date = int(
        history[-1].get("dEven", 0)
    )

    if last_date == today:

        closes[-1] = current_price

        highs[-1] = max(
            highs[-1],
            current_price
        )

        lows[-1] = min(
            lows[-1],
            current_price
        )

        volumes[-1] = max(
            volumes[-1],
            stock["volume"]
        )

    else:

        closes.append(current_price)

        highs.append(current_price)

        lows.append(current_price)

        volumes.append(stock["volume"])

    money = analyze_money(
        fetch_money(ins_code),
        current_price
    )

    momentum = analyze_momentum(closes)

    st = calculate_supertrend(
        highs,
        lows,
        closes
    )

    if not st:
        return None

    supertrend = {

        "trend": st["trend"],

        "previous": st["previous"],

        "line": st["line"],

        "score": (

            25

            if st["trend"] == 1

            else 0

        )

    }

    structure = analyze_structure(
        closes,
        highs,
        lows,
        volumes
    )

    if not structure:
        return None

    start = start_score(
        money,
        momentum,
        supertrend,
        structure
    )

    trend = trend_score(
        money,
        momentum,
        supertrend,
        structure
    )

    final = max(start, trend)

    opportunity = classify(
        start,
        trend,
        supertrend,
        structure
    )

    targets = calculate_targets(
        highs,
        lows,
        closes,
        st["line"]
    )

    growth = (

        percent(
            targets["target3"],
            current_price
        )

        if targets["target3"] > 0

        else 0

    )

    return {

        "symbol": symbol,

        "industry": stock["industry"],

        "price": current_price,

        "score": final,

        "start": start,

        "trend": trend,

        "opportunity": opportunity,

        "money": money,

        "momentum": momentum,

        "supertrend": supertrend,

        "structure": structure,

        "targets": targets,

        "growth": growth

    }


# =====================================================
# MAIN
# =====================================================

def main():

    start_time = time.time()

    now = datetime.now(
        ZoneInfo("Asia/Tehran")
    ).strftime("%Y/%m/%d - %H:%M")

    print("BOURSEYAR START:", now)

    # دریافت بازار

    try:

        market = fetch_market()

    except Exception as e:

        send_bale(
            "❌ خطای دریافت اطلاعات بازار\n"
            + str(e)
        )

        raise

    if not market:

        raise RuntimeError(
            "MarketWatch is empty"
        )

    # فیلتر سهام

    stocks = filter_stocks(market)

    print(
        "STOCKS SELECTED:",
        len(stocks)
    )

    if not stocks:

        send_bale(
            "⚠️ هیچ سهم واجد شرایطی از "
            "بورس و فرابورس دریافت نشد.\n"
            "احتمال اختلال API یا تغییر ساختار داده وجود دارد."
        )

        raise RuntimeError("No stocks found")

    # اسکن موازی

    results = []

    errors = 0

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = [

            executor.submit(
                analyze_symbol,
                stock
            )

            for stock in stocks

        ]

        for future in concurrent.futures.as_completed(futures):

            try:

                result = future.result()

                if result:

                    results.append(result)

                else:

                    errors += 1

            except Exception as e:

                errors += 1

                print(
                    "ANALYSIS ERROR:",
                    str(e)
                )

    # رتبه بندی

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    # گروه بندی

    early = [

        x for x in results

        if x["opportunity"] == "شروع روند صعودی"

    ]

    continuation = [

        x for x in results

        if x["opportunity"] == "ادامه روند صعودی"

    ]

    watching = [

        x for x in results

        if x["opportunity"] in [

            "روند صعودی در حال بررسی",

            "آماده تغییر روند - تأیید نشده",

            "نامشخص / بررسی"

        ]

    ]

    strong = [

        x for x in results

        if x["score"] >= STRONG_SCORE

    ]

    elapsed = round(
        time.time()-start_time,
        1
    )

    # گزارش اصلی

    msg = (

        "🧠 بورس‌یار | شکار هوشمند سهام\n"

        "━━━━━━━━━━━━━━━━━━\n"

        f"🕒 زمان: {now}\n\n"

        f"🔍 نمادهای دریافتی: {len(market)}\n"

        f"📊 سهام انتخابی: {len(stocks)}\n"

        f"✅ تحلیل موفق: {len(results)}\n"

        f"⚠️ تحلیل ناموفق: {errors}\n\n"

        "🎯 نتایج شکار:\n"

        f"🟢 شروع روند: {len(early)}\n"

        f"🚀 ادامه روند: {len(continuation)}\n"

        f"👀 نیازمند بررسی: {len(watching)}\n"

        f"🏆 امتیاز بالای ۸۰: {len(strong)}\n\n"

        "━━━━━━━━━━━━━━━━━━\n"

    )

    # انتخاب ۱۵ فرصت برتر

    selected = [

        x for x in results

        if x["score"] >= MIN_SCORE

    ][:15]

    if selected:

        msg += "🏆 رتبه بندی فرصت ها:\n\n"

        for rank, item in enumerate(selected, 1):

            money = item["money"]

            structure = item["structure"]

            targets = item["targets"]

            icon = (

                "🚀"

                if item["score"] >= 80

                else "🟢"

                if item["score"] >= 65

                else "👀"

            )

            msg += (

                f"{icon} رتبه {rank}: {item['symbol']}\n"

                f"🏭 گروه صنعت: {item['industry']}\n"

                f"⭐ امتیاز: {item['score']}/99\n"

                f"🎯 نوع فرصت: {item['opportunity']}\n"

                f"💵 قیمت: {item['price']:,.0f}\n\n"

                f"💰 امتیاز شروع: {item['start']}\n"

                f"📈 امتیاز ادامه: {item['trend']}\n"

                f"💸 وضعیت پول: {money['status']}\n"

                f"💵 خالص پول حقیقی: "

                f"{money['net_money']/1e10:,.2f} میلیارد تومان\n"

                f"⚖️ قدرت خریدار: {money['power']:.2f}\n"

                f"📊 RSI: {item['momentum']['rsi']:.1f}\n"

                f"🔥 سوپرترند: "

                f"{'صعودی' if item['supertrend']['trend']==1 else 'نزولی'}\n"

                f"📊 نسبت حجم: {structure['volume_ratio']:.2f}\n"

                f"📍 فاصله تا سقف ۲۰ روزه: "

                f"{structure['distance']:.2f}%\n\n"

                "🎯 اهداف قیمتی:\n"

                f"هدف اول: {targets['target1']:,.0f}\n"

                f"هدف دوم: {targets['target2']:,.0f}\n"

                f"هدف سوم: {targets['target3']:,.0f}\n"

                f"🛑 حد ضرر: {targets['stop']:,.0f}\n"

                f"📈 ظرفیت تا هدف سوم: {item['growth']:.2f}%\n"

            )

            if not money["valid"]:

                msg += (

                    "⚠️ اطلاعات پول حقیقی معتبر نیست؛ "

                    "امتیاز پول قابل اتکا نیست.\n"

                )

            if not any(targets.values()):

                msg += (

                    "⚠️ اهداف قیمتی معتبر "

                    "به دست نیامدند.\n"

                )

            msg += (
                "━━━━━━━━━━━━━━━━━━\n"
            )

    else:

        msg += (

            "🔍 هیچ فرصت واجد شرایطی "

            "در این اسکن پیدا نشد.\n"

        )

    # پایان گزارش

    msg += (

        "\n📌 موتورهای تحلیلی:\n"

        "💰 ورود و خروج پول حقیقی\n"

        "⚡ مومنتوم و MACD\n"

        "📊 RSI\n"

        "🔥 سوپرترند\n"

        "🎯 شکار سهام جامانده\n"

        "🚀 شکار ادامه روند\n"

        "📐 تارگت فیبوناچی و مقاومت\n"

        "━━━━━━━━━━━━━━━━━━\n"

        f"⏱ زمان اسکن: {elapsed} ثانیه\n"

        "🧠 BourseYar Smart Hunter"

    )

    print("SCAN FINISHED")

    if not send_bale(msg):

        raise RuntimeError(
            "BALE SEND FAILED"
        )


# =====================================================
# RUN
# =====================================================

if __name__ == "__main__":

    main()
