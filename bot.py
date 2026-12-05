# -*- coding: utf-8 -*-

import os
import sys
import time
import logging
import requests
import concurrent.futures

from datetime import datetime
from zoneinfo import ZoneInfo
from threading import local
from statistics import mean


# =====================================================
# BOURSEYAR SMART HUNTER
# VERSION 5.2 - STOCK FILTER FIX
# =====================================================

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# =====================================================
# CONFIG
# =====================================================

BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()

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

MAX_WORKERS = 8

MIN_HISTORY = 60

MIN_SCORE = 55
STRONG_SCORE = 80

ALLOWED_FLOWS = {1, 2, 4}

thread_local = local()


# =====================================================
# LOGGING
# =====================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)


# =====================================================
# HTTP SESSION
# =====================================================

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/"
}


def get_session():

    if not hasattr(thread_local, "session"):

        thread_local.session = requests.Session()

        thread_local.session.headers.update(HEADERS)

    return thread_local.session


def get_json(url, params=None, retries=3, timeout=30):

    last_error = None

    for attempt in range(retries):

        try:

            response = get_session().get(
                url,
                params=params,
                timeout=timeout
            )

            response.raise_for_status()

            data = response.json()

            if not isinstance(data, dict):
                raise ValueError("Invalid JSON structure")

            return data

        except Exception as e:

            last_error = e

            logging.warning(
                "HTTP attempt %s failed: %s",
                attempt + 1,
                str(e)
            )

            time.sleep(2 * (attempt + 1))

    raise RuntimeError(str(last_error))


# =====================================================
# UTILITIES
# =====================================================

def num(value):

    try:

        if value is None:
            return 0.0

        if isinstance(value, str):

            value = value.replace(",", "").strip()

        return float(value)

    except Exception:

        return 0.0


def get_value(data, keys):

    if not isinstance(data, dict):
        return 0.0

    for key in keys:

        value = data.get(key)

        if value is not None:

            try:

                return float(
                    str(value).replace(",", "").strip()
                )

            except Exception:
                continue

    return 0.0


def get_text(data, keys):

    if not isinstance(data, dict):
        return ""

    for key in keys:

        value = data.get(key)

        if value is not None:

            value = str(value).strip()

            if value:
                return value

    return ""


def clamp(value, minimum=0, maximum=100):

    return max(
        minimum,
        min(maximum, value)
    )


def percent(a, b):

    if b == 0:
        return 0

    return ((a - b) / b) * 100


def extract_list(data, keys):

    for key in keys:

        value = data.get(key)

        if isinstance(value, list):
            return value

        if isinstance(value, dict):
            return [value]

    return []


# =====================================================
# BALE
# =====================================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        logging.error("BALE CONFIGURATION MISSING")

        return False

    url = (
        f"https://tapi.bale.ai/bot"
        f"{BALE_TOKEN}/sendMessage"
    )

    success = True

    chunks = []

    while len(message) > 3500:

        position = message.rfind(
            "\n",
            0,
            3500
        )

        if position <= 0:
            position = 3500

        chunks.append(message[:position])

        message = message[position:]

    if message:
        chunks.append(message)

    for chunk in chunks:

        try:

            response = requests.post(
                url,
                json={
                    "chat_id": BALE_CHAT_ID,
                    "text": chunk
                },
                timeout=25
            )

            response.raise_for_status()

            result = response.json()

            if not result.get("ok", False):

                logging.error(
                    "BALE ERROR: %s",
                    result
                )

                success = False

        except Exception as e:

            logging.error(
                "BALE ERROR: %s",
                str(e)
            )

            success = False

        time.sleep(0.5)

    return success


# =====================================================
# MARKET WATCH PARAMETERS
# =====================================================

def market_params(market=0):

    params = [

        ("market", str(market)),

        ("industrialGroup", ""),

        ("showTraded", "false"),

        ("withBestLimits", "false"),

        ("hEven", "0"),

        ("RefID", "0")

    ]

    for i in range(9):

        params.append(
            (f"paperTypes[{i}]", str(i + 1))
        )

    return params


# =====================================================
# FETCH MARKET
# =====================================================

def fetch_market():

    logging.info("FETCHING TSETMC MARKET")

    all_rows = []

    # ابتدا کل بازار
    try:

        data = get_json(
            MARKET_URL,
            params=market_params(0),
            retries=3,
            timeout=40
        )

        rows = extract_list(
            data,
            [
                "marketwatch",
                "marketWatch",
                "MarketWatch"
            ]
        )

        logging.info(
            "Market 0 received: %s",
            len(rows)
        )

        if rows:
            all_rows.extend(rows)

    except Exception as e:

        logging.warning(
            "Market 0 error: %s",
            str(e)
        )

    # اگر پاسخ اولیه خالی بود یا فیلد flow موجود نبود،
    # بازارها جداگانه دریافت می‌شوند.

    need_separate = (
        not all_rows
        or not any(
            get_value(row, ["flow"]) in ALLOWED_FLOWS
            for row in all_rows
        )
    )

    if need_separate:

        logging.info(
            "Fetching markets separately..."
        )

        for flow in [1, 2, 4]:

            try:

                data = get_json(
                    MARKET_URL,
                    params=market_params(flow),
                    retries=2,
                    timeout=40
                )

                rows = extract_list(
                    data,
                    [
                        "marketwatch",
                        "marketWatch",
                        "MarketWatch"
                    ]
                )

                logging.info(
                    "Market %s received: %s",
                    flow,
                    len(rows)
                )

                for row in rows:

                    if not isinstance(row, dict):
                        continue

                    row = dict(row)

                    if get_value(row, ["flow"]) not in ALLOWED_FLOWS:

                        row["_requested_flow"] = flow

                    all_rows.append(row)

            except Exception as e:

                logging.warning(
                    "Market %s error: %s",
                    flow,
                    str(e)
                )

    # حذف تکراری‌ها
    unique = {}

    for row in all_rows:

        code = get_text(
            row,
            ["insCode", "inscode"]
        )

        if not code:
            continue

        if code not in unique:
            unique[code] = row

    result = list(unique.values())

    logging.info(
        "TOTAL UNIQUE MARKET ROWS: %s",
        len(result)
    )

    if result:

        logging.info(
            "MARKET SAMPLE KEYS: %s",
            list(result[0].keys())
        )

    return result


# =====================================================
# INSTRUMENT FILTER
# =====================================================

EXCLUDED_WORDS = [

    "صندوق",

    "سرمایه گذاری",

    "سرمایه‌گذاری",

    "ETF",

    "اختیار",

    "اختیارخرید",

    "اختیارفروش",

    "اختیار خرید",

    "اختیار فروش",

    "اوراق",

    "مرابحه",

    "اجاره",

    "اسناد",

    "تسهیلات",

    "گواهی سپرده",

    "حق تقدم",

    "ح .",

    "ح-",

    "آتی",

    "کالا",

    "انرژی",

    "شاخص",

    "سپرده",

    "مشارکت",

    "صکوک",

    "خزانه",

    "سلف"

]


def is_excluded_instrument(symbol, name):

    text = (
        str(symbol) + " " + str(name)
    ).strip().lower()

    for word in EXCLUDED_WORDS:

        if word.lower() in text:
            return True

    return False


def get_flow(item):

    flow = get_value(
        item,
        ["flow", "Flow"]
    )

    if flow in ALLOWED_FLOWS:
        return int(flow)

    requested = get_value(
        item,
        ["_requested_flow"]
    )

    if requested in ALLOWED_FLOWS:
        return int(requested)

    return 0


def filter_stocks(market):

    stocks = []

    counters = {

        "total": len(market),

        "missing_symbol": 0,

        "missing_code": 0,

        "invalid_flow": 0,

        "excluded_name": 0,

        "invalid_price": 0,

        "accepted": 0

    }

    observed_flows = {}

    for item in market:

        if not isinstance(item, dict):
            continue

        symbol = get_text(
            item,
            [
                "lVal18AFC",
                "lva",
                "symbol",
                "ticker"
            ]
        )

        name = get_text(
            item,
            [
                "lVal30",
                "name"
            ]
        )

        ins_code = get_text(
            item,
            [
                "insCode",
                "inscode"
            ]
        )

        if not symbol:

            counters["missing_symbol"] += 1
            continue

        if not ins_code:

            counters["missing_code"] += 1
            continue

        flow = get_flow(item)

        observed_flows[str(flow)] = (
            observed_flows.get(str(flow), 0) + 1
        )

        if flow not in ALLOWED_FLOWS:

            counters["invalid_flow"] += 1
            continue

        # حذف ابزارهای غیرسهامی
        # شرط اشتباه yVal == 300 عمداً حذف شده است.

        if is_excluded_instrument(symbol, name):

            counters["excluded_name"] += 1
            continue

        price = get_value(
            item,
            [
                "pDrCotVal",
                "pl",
                "last",
                "pdv",
                "pClosing",
                "pc"
            ]
        )

        if price <= 0:

            counters["invalid_price"] += 1
            continue

        volume = get_value(
            item,
            [
                "qTotTran5J",
                "tvol",
                "volume"
            ]
        )

        stocks.append({

            "symbol": symbol,

            "name": name,

            "insCode": ins_code,

            "price": price,

            "volume": volume,

            "flow": flow,

            "industry": get_text(
                item,
                [
                    "lSecVal",
                    "cSecVal",
                    "csv",
                    "cgrValCotTitle",
                    "cgrValCot"
                ]
            ) or "نامشخص"

        })

        counters["accepted"] += 1

    logging.info(
        "FILTER COUNTERS: %s",
        counters
    )

    logging.info(
        "OBSERVED FLOWS: %s",
        observed_flows
    )

    return stocks, counters


# =====================================================
# HISTORY
# =====================================================

def fetch_history(ins_code):

    try:

        data = get_json(
            HISTORY_URL.format(ins_code)
        )

        history = extract_list(
            data,
            [
                "closingPriceDaily",
                "closingPriceDailyList"
            ]
        )

        return sorted(
            history,
            key=lambda x: num(x.get("dEven", 0))
        )

    except Exception as e:

        logging.warning(
            "HISTORY ERROR %s: %s",
            ins_code,
            str(e)
        )

        return []


# =====================================================
# MONEY FLOW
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

        logging.warning(
            "MONEY ERROR %s: %s",
            ins_code,
            str(e)
        )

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
        [
            "buy_I_Volume",
            "Buy_I_Volume"
        ]
    )

    sell_volume = get_value(
        data,
        [
            "sell_I_Volume",
            "Sell_I_Volume"
        ]
    )

    buy_count = get_value(
        data,
        [
            "buy_CountI",
            "buy_I_Count",
            "Buy_CountI"
        ]
    )

    sell_count = get_value(
        data,
        [
            "sell_CountI",
            "sell_I_Count",
            "Sell_CountI"
        ]
    )

    if buy_volume <= 0 or sell_volume <= 0:
        return result

    buy_value = get_value(
        data,
        [
            "buy_I_Value",
            "Buy_I_Value"
        ]
    )

    sell_value = get_value(
        data,
        [
            "sell_I_Value",
            "Sell_I_Value"
        ]
    )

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
            if net_money < 0
            else "متعادل"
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
            + result[-1] * (1 - multiplier)
        )

    return result


# =====================================================
# RSI
# =====================================================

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
            avg_gain * (period - 1)
            + gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1)
            + losses[i]
        ) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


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

        a - b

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
                result[-1] * (period - 1)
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

            trends.append(1)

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

    previous_volumes = [

        v for v in volumes[-21:-1]

        if v > 0

    ]

    avg_volume = (
        mean(previous_volumes)
        if previous_volumes
        else 0
    )

    volume_ratio = (

        volumes[-1] / avg_volume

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
        len(values) - radius
    ):

        window = values[
            i - radius:i + radius + 1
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

    wave = impulse_high - impulse_low

    target2 = (

        impulse_low + wave * 1.272

        if wave > 0

        else 0

    )

    target3 = (

        impulse_low + wave * 1.618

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
            [
                "pClosing",
                "pDrCotVal"
            ]
        )

        high = get_value(
            item,
            [
                "priceMax",
                "pMax"
            ]
        )

        low = get_value(
            item,
            [
                "priceMin",
                "pMin"
            ]
        )

        # qTotTran5J حجم است، نه zTotTran
        volume = get_value(
            item,
            [
                "qTotTran5J",
                "tvol"
            ]
        )

        if close <= 0 or high <= 0 or low <= 0:
            continue

        closes.append(close)

        highs.append(high)

        lows.append(low)

        volumes.append(volume)

    if len(closes) < MIN_HISTORY:
        return None

    today = int(
        datetime.now(
            ZoneInfo("Asia/Tehran")
        ).strftime("%Y%m%d")
    )

    last_date = int(
        num(history[-1].get("dEven", 0))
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

        if stock["volume"] > 0:
            volumes[-1] = stock["volume"]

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

    logging.info("BOURSEYAR START: %s", now)

    # دریافت بازار
    try:

        market = fetch_market()

    except Exception as e:

        send_bale(
            "❌ خطای دریافت اطلاعات بازار TSETMC\n\n"
            + str(e)
        )

        raise

    if not market:

        send_bale(
            "❌ پاسخ بازار TSETMC خالی است.\n"
            "احتمال محدودیت IP یا اختلال API وجود دارد."
        )

        raise RuntimeError("Empty MarketWatch")

    # فیلتر سهام
    stocks, counters = filter_stocks(market)

    logging.info(
        "SELECTED STOCKS: %s",
        len(stocks)
    )

    if not stocks:

        sample = market[:3]

        sample_text = ""

        for index, item in enumerate(sample, 1):

            sample_text += (
                f"\nنمونه {index}:\n"
                f"فیلدها: {list(item.keys())}\n"
                f"نماد: {get_text(item, ['lVal18AFC', 'lva'])}\n"
                f"نام: {get_text(item, ['lVal30'])}\n"
                f"جریان بازار: {get_value(item, ['flow'])}\n"
                f"قیمت: {get_value(item, ['pDrCotVal', 'pl'])}\n"
            )

        message = (

            "⚠️ هیچ سهمی از فیلتر عبور نکرد.\n\n"

            f"تعداد ردیف دریافتی: {len(market)}\n"

            f"نماد بدون نام: {counters['missing_symbol']}\n"

            f"کد بدون شناسه: {counters['missing_code']}\n"

            f"جریان بازار نامعتبر: {counters['invalid_flow']}\n"

            f"ابزار غیرسهامی حذف‌شده: {counters['excluded_name']}\n"

            f"قیمت نامعتبر: {counters['invalid_price']}\n"

            f"جریان‌های مشاهده‌شده: {counters}\n"

            f"\nنمونه اطلاعات API:\n{sample_text}"

        )

        send_bale(message)

        raise RuntimeError(
            "No stocks passed filter"
        )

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

                logging.warning(
                    "ANALYSIS ERROR: %s",
                    str(e)
                )

    # رتبه‌بندی
    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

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
        time.time() - start_time,
        1
    )

    # گزارش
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

    selected = [

        x for x in results

        if x["score"] >= MIN_SCORE

    ][:15]

    if selected:

        msg += "🏆 رتبه‌بندی فرصت‌ها:\n\n"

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

                f"{'صعودی' if item['supertrend']['trend'] == 1 else 'نزولی'}\n"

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
                    "⚠️ اطلاعات پول حقیقی معتبر نیست.\n"
                )

            if not any(targets.values()):

                msg += (
                    "⚠️ اهداف قیمتی معتبر یافت نشدند.\n"
                )

            msg += (
                "━━━━━━━━━━━━━━━━━━\n"
            )

    else:

        msg += (
            "🔍 هیچ فرصت واجد شرایطی پیدا نشد.\n"
        )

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

    logging.info("SCAN FINISHED")

    if not send_bale(msg):

        raise RuntimeError(
            "BALE SEND FAILED"
        )


# =====================================================
# RUN
# =====================================================

if __name__ == "__main__":

    main()
