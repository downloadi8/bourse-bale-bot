import os
import sys
import time
import requests
import concurrent.futures

from datetime import datetime
from zoneinfo import ZoneInfo
from threading import local

# ==================================================
# BOURSEYAR SMART HUNTER
# VERSION 3.0
# ==================================================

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

MAX_SYMBOLS = 500
MAX_WORKERS = 5

MIN_HISTORY = 60

MIN_SCORE = 50
GOOD_SCORE = 65
STRONG_SCORE = 80

NEAR_RESISTANCE = 5

thread_local = local()

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.tsetmc.com/"
}


# ==================================================
# SESSION
# ==================================================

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


# ==================================================
# UTILITIES
# ==================================================

def num(value):

    try:

        if value is None:
            return 0.0

        return float(value)

    except:

        return 0.0


def get_value(data, keys):

    for key in keys:

        value = data.get(key)

        if value is not None:

            return num(value)

    return 0.0


def clamp(value, minimum=0, maximum=100):

    return max(minimum, min(maximum, value))


def safe_percent(a, b):

    if b == 0:
        return 0

    return ((a - b) / b) * 100


# ==================================================
# BALE
# ==================================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        print("BALE CONFIGURATION ERROR")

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
                    "text": message[i:i + 3500]
                },
                timeout=25
            )

            result = response.json()

            if response.status_code != 200 or not result.get("ok", False):

                print("BALE ERROR:", result)

                success = False

        except Exception as e:

            print("BALE ERROR:", str(e))

            success = False

    return success


# ==================================================
# MARKET WATCH
# ==================================================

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
            (f"paperTypes[{i}]", str(i + 1))
        )

    response = get_session().get(
        MARKET_URL,
        params=params,
        timeout=35
    )

    response.raise_for_status()

    data = response.json()

    return data.get("marketwatch", [])


# ==================================================
# HISTORY
# ==================================================

def fetch_history(ins_code):

    try:

        data = get_json(
            HISTORY_URL.format(ins_code)
        )

        return sorted(
            data.get("closingPriceDaily", []),
            key=lambda x: x.get("dEven", 0)
        )

    except Exception as e:

        print("HISTORY ERROR:", ins_code, str(e))

        return None


# ==================================================
# REAL MONEY FLOW
# ==================================================

def fetch_money(ins_code):

    try:

        data = get_json(
            MONEY_URL.format(ins_code)
        )

        result = data.get("clientType")

        if isinstance(result, list):

            return result[-1] if result else None

        return result

    except Exception as e:

        print("MONEY ERROR:", ins_code, str(e))

        return None


def analyze_money(data, price):

    empty = {
        "score": 0,
        "net_money": 0,
        "power": 0,
        "valid": False
    }

    if not isinstance(data, dict):

        return empty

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
        ["buy_I_Count", "buy_I_CountI"]
    )

    sell_count = get_value(
        data,
        ["sell_I_Count", "sell_I_CountI"]
    )

    if buy_volume <= 0 or sell_volume <= 0:

        return empty

    buy_value = get_value(
        data,
        ["buy_I_Value"]
    )

    sell_value = get_value(
        data,
        ["sell_I_Value"]
    )

    # ارزش واقعی معاملات در صورت وجود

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

    return {
        "score": score,
        "net_money": net_money,
        "power": power,
        "valid": True
    }


# ==================================================
# EMA
# ==================================================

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
            + result[-1] * (1 - multiplier)
        )

    return result


# ==================================================
# RSI
# ==================================================

def calculate_rsi(values, period=14):

    if len(values) < period + 1:

        return 50

    changes = [
        values[i] - values[i - 1]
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
            avg_gain * (period - 1) + gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1) + losses[i]
        ) / period

    if avg_loss == 0:

        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


# ==================================================
# MACD
# ==================================================

def calculate_macd(values):

    fast = ema(values, 12)

    slow = ema(values, 26)

    if not fast or not slow:

        return 0, 0, 0

    aligned_slow = slow[-len(fast):]

    macd_line = [
        a - b
        for a, b in zip(fast, aligned_slow)
    ]

    signal = ema(macd_line, 9)

    if not signal:

        return macd_line[-1], 0, 0

    histogram = macd_line[-1] - signal[-1]

    return (
        macd_line[-1],
        signal[-1],
        histogram
    )


# ==================================================
# ATR
# ==================================================

def calculate_atr(
    highs,
    lows,
    closes,
    period=10
):

    tr = []

    for i in range(1, len(closes)):

        value = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )

        tr.append(value)

    if len(tr) < period:

        return []

    result = [
        sum(tr[:period]) / period
    ]

    for value in tr[period:]:

        result.append(
            (
                result[-1] * (period - 1) + value
            ) / period
        )

    return result


# ==================================================
# SUPERTREND
# ==================================================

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

    offset = len(closes) - len(atr)

    upper = []
    lower = []
    trends = []

    for i, current_atr in enumerate(atr):

        index = offset + i

        middle = (
            highs[index] + lows[index]
        ) / 2

        basic_upper = (
            middle + multiplier * current_atr
        )

        basic_lower = (
            middle - multiplier * current_atr
        )

        if i == 0:

            upper.append(basic_upper)

            lower.append(basic_lower)

            trends.append(
                1 if closes[index] >= middle else -1
            )

            continue

        previous_close = closes[index - 1]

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
                -1 if closes[index] < final_lower else 1
            )

        else:

            current_trend = (
                1 if closes[index] > final_upper else -1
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


# ==================================================
# MOMENTUM
# ==================================================

def analyze_momentum(closes):

    rsi = calculate_rsi(closes)

    previous_rsi = calculate_rsi(
        closes[:-1]
    )

    macd, signal, histogram = calculate_macd(
        closes
    )

    score = 0

    # RSI

    if 50 <= rsi <= 65:

        score += 10

    elif 45 <= rsi < 50:

        score += 6

    elif 65 < rsi <= 75:

        score += 7

    # افزایش قدرت RSI

    if rsi > previous_rsi:

        score += 5

    # MACD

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


# ==================================================
# SUPERTREND ANALYSIS
# ==================================================

def analyze_supertrend(
    highs,
    lows,
    closes
):

    st = calculate_supertrend(
        highs,
        lows,
        closes
    )

    if not st:

        return {
            "score": 0,
            "valid": False,
            "trend": "UNKNOWN",
            "line": 0
        }

    score = 0

    if st["trend"] == 1:

        score += 18

    if (
        st["previous"] == -1
        and st["trend"] == 1
    ):

        score += 7

    return {
        "score": score,
        "valid": True,
        "trend": (
            "BULLISH"
            if st["trend"] == 1
            else "BEARISH"
        ),
        "line": st["line"]
    }


# ==================================================
# PRICE STRUCTURE
# ==================================================

def analyze_price_structure(
    closes,
    highs,
    lows,
    volumes,
    current_price
):

    high_20 = max(highs[-21:-1])

    low_20 = min(lows[-21:-1])

    high_50 = max(highs[-51:-1])

    avg_volume = (
        sum(volumes[-21:-1]) / 20
    )

    volume_ratio = (
        volumes[-1] / avg_volume
        if avg_volume > 0 else 0
    )

    distance_20 = safe_percent(
        current_price,
        high_20
    )

    ema20 = ema(closes, 20)

    ema50 = ema(closes, 50)

    ema20_value = ema20[-1] if ema20 else 0

    ema50_value = ema50[-1] if ema50 else 0

    above_ema20 = (
        current_price > ema20_value
        if ema20_value else False
    )

    above_ema50 = (
        current_price > ema50_value
        if ema50_value else False
    )

    bullish_structure = (
        above_ema20
        and above_ema50
        and ema20_value > ema50_value
    )

    return {
        "high20": high_20,
        "high50": high_50,
        "low20": low_20,
        "distance": distance_20,
        "volume_ratio": volume_ratio,
        "ema20": ema20_value,
        "ema50": ema50_value,
        "above_ema20": above_ema20,
        "above_ema50": above_ema50,
        "bullish_structure": bullish_structure
    }


# ==================================================
# EARLY MOVE HUNTER
# ==================================================

def calculate_start_score(
    money,
    momentum,
    supertrend,
    structure
):

    score = 0

    score += money["score"]

    score += momentum["score"]

    score += supertrend["score"]

    distance = structure["distance"]

    volume = structure["volume_ratio"]

    # نزدیکی به مقاومت

    if -5 <= distance <= 0:

        score += 10

    elif 0 < distance <= 2:

        score += 8

    elif -8 <= distance < -5:

        score += 6

    # حجم معاملات

    if volume >= 2:

        score += 10

    elif volume >= 1.5:

        score += 7

    elif volume >= 1:

        score += 4

    return int(clamp(score, 0, 99))


# ==================================================
# TREND CONTINUATION HUNTER
# ==================================================

def calculate_trend_score(
    money,
    momentum,
    supertrend,
    structure
):

    score = 0

    # پول حقیقی: 25 امتیاز

    score += min(
        money["score"],
        25
    )

    # مومنتوم: 25 امتیاز

    score += momentum["score"]

    # سوپرترند: 20 امتیاز

    if supertrend["trend"] == "BULLISH":

        score += 20

    # میانگین های متحرک: 10 امتیاز

    if structure["above_ema20"]:

        score += 5

    if structure["above_ema50"]:

        score += 5

    # قدرت ساختار و حجم: 20 امتیاز

    if structure["bullish_structure"]:

        score += 10

    if structure["volume_ratio"] >= 1.5:

        score += 10

    elif structure["volume_ratio"] >= 1:

        score += 5

    return int(clamp(score, 0, 99))


# ==================================================
# SWING POINTS
# ==================================================

def find_pivots(values, radius=3, mode="high"):

    pivots = []

    for i in range(
        radius,
        len(values) - radius
    ):

        window = values[
            i-radius:i+radius+1
        ]

        if mode == "high":

            if values[i] == max(window):

                pivots.append((i, values[i]))

        else:

            if values[i] == min(window):

                pivots.append((i, values[i]))

    return pivots


# ==================================================
# TARGET CALCULATION
# ==================================================

def calculate_targets(
    highs,
    lows,
    closes,
    current_price,
    supertrend_line
):

    recent_highs = highs[-60:]

    recent_lows = lows[-60:]

    recent_closes = closes[-60:]

    high_pivots = find_pivots(
        recent_highs,
        3,
        "high"
    )

    low_pivots = find_pivots(
        recent_lows,
        3,
        "low"
    )

    # نزدیک ترین مقاومت معتبر

    resistances = [
        value
        for _, value in high_pivots
        if value > current_price
    ]

    if not resistances:

        resistance = max(
            (
                x for x in recent_highs[-20:]
                if x > current_price
            ),
            default=0
        )

    else:

        resistance = min(resistances)

    # پیدا کردن موج قبلی

    impulse_low = 0

    impulse_high = 0

    if high_pivots:

        last_high_index, last_high = high_pivots[-1]

        previous_lows = [
            (i, value)
            for i, value in low_pivots
            if i < last_high_index
        ]

        if previous_lows:

            impulse_low = previous_lows[-1][1]

            impulse_high = last_high

    # در صورت نبود موج معتبر

    if impulse_high <= impulse_low:

        impulse_low = min(recent_lows)

        impulse_high = max(recent_highs)

    wave = impulse_high - impulse_low

    if wave > 0:

        target2 = (
            impulse_low + wave * 1.272
        )

        target3 = (
            impulse_low + wave * 1.618
        )

    else:

        target2 = 0

        target3 = 0

    # تارگت های زیر قیمت فعلی معتبر نیستند

    target1 = (
        resistance
        if resistance > current_price
        else 0
    )

    target2 = (
        target2
        if target2 > current_price
        else 0
    )

    target3 = (
        target3
        if target3 > current_price
        else 0
    )

    # حد ضرر

    supports = [
        x for x in [
            supertrend_line,
            min(recent_lows[-20:])
        ]
        if 0 < x < current_price
    ]

    stop_loss = (
        max(supports)
        if supports
        else 0
    )

    return {
        "target1": target1,
        "target2": target2,
        "target3": target3,
        "stop": stop_loss
    }


# ==================================================
# CLASSIFICATION
# ==================================================

def classify_opportunity(
    start_score,
    trend_score,
    supertrend,
    structure
):

    if (
        trend_score >= GOOD_SCORE
        and supertrend["trend"] == "BULLISH"
        and structure["bullish_structure"]
    ):

        return "ادامه روند صعودی"

    if (
        start_score >= GOOD_SCORE
        and supertrend["trend"] == "BULLISH"
    ):

        return "شروع روند صعودی"

    if (
        start_score >= MIN_SCORE
        and supertrend["trend"] == "BEARISH"
    ):

        return "آماده تغییر روند - تأیید نشده"

    if trend_score >= MIN_SCORE:

        return "روند صعودی در حال بررسی"

    return "فرصت ضعیف"


# ==================================================
# SYMBOL ANALYSIS
# ==================================================

def analyze_symbol(candidate):

    symbol = candidate["symbol"]

    ins_code = candidate["insCode"]

    current_price = candidate["price"]

    history = fetch_history(ins_code)

    if not history or len(history) < MIN_HISTORY:

        return None

    today = int(
        datetime.now(
            ZoneInfo("Asia/Tehran")
        ).strftime("%Y%m%d")
    )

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
            ["priceMax"]
        )

        low = get_value(
            item,
            ["priceMin"]
        )

        volume = get_value(
            item,
            ["qTotTran5J"]
        )

        if close <= 0 or high <= 0 or low <= 0:

            continue

        closes.append(close)

        highs.append(high)

        lows.append(low)

        volumes.append(volume)

    if len(closes) < MIN_HISTORY:

        return None

    # به روزرسانی قیمت روز جاری

    if int(history[-1].get("dEven", 0)) == today:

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
            candidate["volume"]
        )

    else:

        closes.append(current_price)

        highs.append(current_price)

        lows.append(current_price)

        volumes.append(candidate["volume"])

    if len(closes) < MIN_HISTORY:

        return None

    # پول حقیقی

    money_data = fetch_money(ins_code)

    money = analyze_money(
        money_data,
        current_price
    )

    # مومنتوم

    momentum = analyze_momentum(closes)

    # سوپرترند

    supertrend = analyze_supertrend(
        highs,
        lows,
        closes
    )

    if not supertrend["valid"]:

        return None

    # ساختار قیمت

    structure = analyze_price_structure(
        closes,
        highs,
        lows,
        volumes,
        current_price
    )

    # امتیاز شروع حرکت

    start_score = calculate_start_score(
        money,
        momentum,
        supertrend,
        structure
    )

    # امتیاز ادامه روند

    trend_score = calculate_trend_score(
        money,
        momentum,
        supertrend,
        structure
    )

    # بهترین مسیر شکار

    final_score = max(
        start_score,
        trend_score
    )

    final_score = int(
        clamp(final_score, 0, 99)
    )

    opportunity = classify_opportunity(
        start_score,
        trend_score,
        supertrend,
        structure
    )

    targets = calculate_targets(
        highs,
        lows,
        closes,
        current_price,
        supertrend["line"]
    )

    growth = (
        safe_percent(
            targets["target3"],
            current_price
        )
        if targets["target3"] > 0
        else 0
    )

    return {
        "symbol": symbol,
        "price": current_price,

        "score": final_score,

        "start_score": start_score,

        "trend_score": trend_score,

        "opportunity": opportunity,

        "money": money,

        "momentum": momentum,

        "supertrend": supertrend,

        "structure": structure,

        "targets": targets,

        "growth": growth
    }


# ==================================================
# MAIN
# ==================================================

def main():

    start_time = time.time()

    now = datetime.now(
        ZoneInfo("Asia/Tehran")
    ).strftime("%Y/%m/%d - %H:%M")

    print("BOURSEYAR STARTED:", now)

    # دریافت بازار

    try:

        market = fetch_market()

    except Exception as e:

        send_bale(
            "❌ خطای دریافت اطلاعات بازار TSETMC\n"
            + str(e)
        )

        raise

    if not market:

        send_bale(
            "⚠️ اطلاعات بازار خالی است."
        )

        raise RuntimeError("Empty MarketWatch")

    candidates = []

    for item in market:

        symbol = str(
            item.get("lva")
            or item.get("lVal18AFC")
            or ""
        ).strip()

        ins_code = item.get("insCode")

        price = get_value(
            item,
            ["pdv", "pDrCotVal", "pl"]
        )

        volume = get_value(
            item,
            ["qTotTran5J", "tvol"]
        )

        if not symbol or not ins_code or price <= 0:

            continue

        candidates.append({
            "symbol": symbol,
            "insCode": ins_code,
            "price": price,
            "volume": volume
        })

    candidates = candidates[:MAX_SYMBOLS]

    print("MARKET SYMBOLS:", len(candidates))

    # اسکن نمادها

    results = []

    errors = 0

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = [
            executor.submit(
                analyze_symbol,
                candidate
            )
            for candidate in candidates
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

                print("ANALYSIS ERROR:", str(e))

    # مرتب سازی بر اساس بهترین امتیاز

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    # دسته بندی

    early = [
        x for x in results
        if "شروع روند" in x["opportunity"]
    ]

    continuation = [
        x for x in results
        if x["opportunity"] == "ادامه روند صعودی"
    ]

    watching = [
        x for x in results
        if x["opportunity"] == "روند صعودی در حال بررسی"
    ]

    strong = [
        x for x in results
        if x["score"] >= STRONG_SCORE
    ]

    elapsed = round(
        time.time() - start_time,
        1
    )

    # ==================================================
    # REPORT
    # ==================================================

    msg = (
        "🧠 بورس‌یار | شکار هوشمند سهام\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 زمان: {now}\n\n"

        f"🔍 نمادهای دریافتی: {len(market)}\n"
        f"📊 نمادهای انتخابی: {len(candidates)}\n"
        f"✅ تحلیل موفق: {len(results)}\n"
        f"⚠️ تحلیل ناموفق: {errors}\n\n"

        "🎯 نتایج شکار:\n"
        f"🟢 شروع روند: {len(early)}\n"
        f"🚀 ادامه روند: {len(continuation)}\n"
        f"👀 زیر نظر: {len(watching)}\n"
        f"🏆 امتیاز ۸۰ به بالا: {len(strong)}\n\n"

        "━━━━━━━━━━━━━━━━━━\n"
    )

    # ==================================================
    # RANKING
    # ==================================================

    selected = [
        x for x in results
        if x["score"] >= MIN_SCORE
    ][:15]

    if selected:

        msg += "🏆 رتبه بندی فرصت ها:\n\n"

        for rank, item in enumerate(selected, 1):

            if item["score"] >= STRONG_SCORE:

                icon = "🚀"

            elif item["score"] >= GOOD_SCORE:

                icon = "🟢"

            else:

                icon = "👀"

            money = item["money"]

            structure = item["structure"]

            targets = item["targets"]

            msg += (
                f"{icon} رتبه {rank}: {item['symbol']}\n"

                f"⭐ امتیاز نهایی: {item['score']}/99\n"

                f"🎯 نوع فرصت: {item['opportunity']}\n"

                f"💵 قیمت فعلی: {item['price']:,.0f}\n"

                f"💰 امتیاز شروع حرکت: "
                f"{item['start_score']}\n"

                f"📈 امتیاز ادامه روند: "
                f"{item['trend_score']}\n"

                f"💸 خالص پول حقیقی: "
                f"{money['net_money']/1e10:,.2f} میلیارد تومان\n"

                f"⚖️ قدرت خریدار: "
                f"{money['power']:.2f}\n"

                f"📊 RSI: "
                f"{item['momentum']['rsi']:.1f}\n"

                f"🔥 سوپرترند: "
                f"{item['supertrend']['trend']}\n"

                f"📉 حجم نسبت به میانگین: "
                f"{structure['volume_ratio']:.2f}\n"

                f"📍 فاصله تا سقف ۲۰ روزه: "
                f"{structure['distance']:.2f}%\n\n"

                "🎯 اهداف قیمتی:\n"

                f"هدف اول: "
                f"{targets['target1']:,.0f}\n"

                f"هدف دوم: "
                f"{targets['target2']:,.0f}\n"

                f"هدف سوم: "
                f"{targets['target3']:,.0f}\n"

                f"🛑 حد ضرر: "
                f"{targets['stop']:,.0f}\n"

                f"📈 ظرفیت تا هدف سوم: "
                f"{item['growth']:.2f}%\n"

                "━━━━━━━━━━━━━━━━━━\n"
            )

            if not money["valid"]:

                msg += (
                    "⚠️ اطلاعات پول حقیقی معتبر نیست؛ "
                    "امتیاز این بخش صفر لحاظ شده است.\n"
                )

    else:

        msg += (
            "🔍 در این اسکن فرصت مناسبی "
            "شناسایی نشد.\n"
        )

    # ==================================================
    # FINAL
    # ==================================================

    msg += (
        "\n📌 روش تحلیل:\n"
        "💰 ورود پول حقیقی\n"
        "⚡ مومنتوم\n"
        "🔥 سوپرترند\n"
        "🎯 شکار شروع حرکت\n"
        "📈 شکار ادامه روند\n"
        "📐 تارگت فیبوناچی و مقاومت\n\n"

        f"⏱ زمان اسکن: {elapsed} ثانیه\n"

        "━━━━━━━━━━━━━━━━━━\n"
        "🧠 BourseYar Smart Hunter"
    )

    print("SCAN FINISHED")

    if not send_bale(msg):

        raise RuntimeError(
            "BALE REPORT FAILED"
        )


# ==================================================
# RUN
# ==================================================

if __name__ == "__main__":

    main()
