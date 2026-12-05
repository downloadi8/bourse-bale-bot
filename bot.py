# -*- coding: utf-8 -*-

"""
BOURSEYAR SMART HUNTER - VERSION 5.1
------------------------------------
TSETMC Market Scanner
Bale Bot Reporter

Features:
- Bourse / Farabourse / Base market
- Ordinary-share screening (with instrument-name exclusions)
- Bottom Hunter
- Trend Hunter
- Real money flow
- Volume ratio
- RSI / EMA / MACD
- Supertrend
- Support / Resistance
- Fibonacci extension targets
- Data quality checks
- Bale message reporting
"""

import os
import time
import logging
import requests
import concurrent.futures

from datetime import datetime
from statistics import mean


# =========================================================
# CONFIG
# =========================================================

BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()

BASE_URL = "https://cdn.tsetmc.com/api"

MARKET_URL = (
    BASE_URL +
    "/ClosingPrice/GetMarketWatch"
)

CLIENT_ALL_URL = (
    BASE_URL +
    "/ClientType/GetClientTypeAll"
)

HISTORY_URL = (
    BASE_URL +
    "/ClosingPrice/GetClosingPriceDailyList/{}/0"
)

CLIENT_URL = (
    BASE_URL +
    "/ClientType/GetClientType/{}/1/0"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/",
}

TIMEOUT = 25
MAX_WORKERS = 8

MAX_SYMBOLS = 700
TOP_RESULTS = 15

MIN_HISTORY = 35

# بازار بورس، فرابورس و پایه
ALLOWED_FLOWS = {1, 2, 4}

# وزن عوامل امتیازدهی
WEIGHTS = {
    "money": 25,
    "momentum": 20,
    "trend": 20,
    "volume": 15,
    "position": 20,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# =========================================================
# HTTP
# =========================================================

def get_json(url, params=None, retries=3):

    last_error = None

    for attempt in range(retries):

        try:

            response = SESSION.get(
                url,
                params=params,
                timeout=TIMEOUT
            )

            response.raise_for_status()

            content_type = response.headers.get(
                "Content-Type", ""
            ).lower()

            if "json" not in content_type:

                try:
                    data = response.json()
                except Exception:
                    raise RuntimeError(
                        "پاسخ TSETMC از نوع JSON نیست؛ "
                        "احتمال محدودیت دسترسی وجود دارد."
                    )

            else:
                data = response.json()

            if not isinstance(data, dict):
                raise RuntimeError("ساختار پاسخ JSON نامعتبر است.")

            return data

        except Exception as exc:

            last_error = exc

            logging.warning(
                "Request attempt %s failed: %s",
                attempt + 1,
                exc
            )

            time.sleep(2 * (attempt + 1))

    raise RuntimeError(str(last_error))


def get_number(row, *keys):

    for key in keys:

        value = row.get(key)

        if value is None:
            continue

        try:

            if isinstance(value, str):
                value = value.replace(",", "").strip()

            result = float(value)

            if result == result:
                return result

        except Exception:
            pass

    return None


def get_text(row, *keys):

    for key in keys:

        value = row.get(key)

        if value is not None:

            value = str(value).strip()

            if value:
                return value

    return ""


def extract_list(data, *keys):

    for key in keys:

        value = data.get(key)

        if isinstance(value, list):
            return value

        if isinstance(value, dict):
            return [value]

    return []


# =========================================================
# BALE
# =========================================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        logging.error(
            "BALE_TOKEN or BALE_CHAT_ID is missing."
        )

        return False

    url = (
        "https://tapi.bale.ai/bot"
        + BALE_TOKEN
        + "/sendMessage"
    )

    try:

        response = requests.post(
            url,
            json={
                "chat_id": BALE_CHAT_ID,
                "text": message
            },
            timeout=20
        )

        response.raise_for_status()

        result = response.json()

        return bool(result.get("ok", False))

    except Exception as exc:

        logging.exception("Bale send error: %s", exc)

        return False


def send_long_message(message):

    limit = 3500

    if len(message) <= limit:
        send_bale(message)
        return

    parts = []
    current = ""

    for line in message.split("\n"):

        if len(current) + len(line) + 1 > limit:

            parts.append(current)
            current = ""

        current += line + "\n"

    if current:
        parts.append(current)

    for part in parts:

        send_bale(part)
        time.sleep(1)


# =========================================================
# MARKET WATCH
# =========================================================

def fetch_market():

    params = [
        ("market", "0"),
        ("industrialGroup", ""),
        ("paperTypes[0]", "1"),
        ("paperTypes[1]", "2"),
        ("paperTypes[2]", "3"),
        ("paperTypes[3]", "4"),
        ("paperTypes[4]", "5"),
        ("paperTypes[5]", "6"),
        ("paperTypes[6]", "7"),
        ("paperTypes[7]", "8"),
        ("paperTypes[8]", "9"),
        ("showTraded", "false"),
        ("withBestLimits", "false"),
        ("hEven", "0"),
        ("RefID", "0"),
    ]

    data = get_json(
        MARKET_URL,
        params=params
    )

    rows = extract_list(
        data,
        "marketwatch",
        "marketWatch",
        "MarketWatch"
    )

    if not rows:

        raise RuntimeError(
            "پاسخ MarketWatch دریافت شد، "
            "اما فهرست نمادها خالی است."
        )

    logging.info(
        "MarketWatch received: %s",
        len(rows)
    )

    return rows


# =========================================================
# STOCK FILTER
# =========================================================

EXCLUDED_WORDS = [
    "صندوق",
    "ETF",
    "اختیار",
    "اختیارخرید",
    "اختیارفروش",
    "آتی",
    "اوراق",
    "اسناد",
    "اجاره",
    "مرابحه",
    "تسهیلات",
    "گواهی سپرده",
    "حق تقدم",
    "ح .",
    "شاخص",
    "کالا",
    "انرژی",
]


def is_stock(row):

    symbol = get_text(
        row,
        "lVal18AFC",
        "symbol",
        "ticker"
    )

    name = get_text(
        row,
        "lVal30",
        "name"
    )

    ins_code = get_text(
        row,
        "insCode"
    )

    flow = get_number(
        row,
        "flow"
    )

    if not symbol or not ins_code:
        return False

    if flow is None or int(flow) not in ALLOWED_FLOWS:
        return False

    combined = (symbol + " " + name).upper()

    for word in EXCLUDED_WORDS:

        if word.upper() in combined:
            return False

    # حذف نمادهایی که قیمت یا حجم معتبر ندارند
    price = get_number(
        row,
        "pDrCotVal",
        "last"
    )

    if not price or price <= 0:
        return False

    return True


# =========================================================
# MARKET DATA NORMALIZATION
# =========================================================

def normalize_market_row(row):

    return {

        "insCode": get_text(row, "insCode"),

        "symbol": get_text(
            row,
            "lVal18AFC",
            "symbol"
        ),

        "name": get_text(
            row,
            "lVal30",
            "name"
        ),

        "flow": get_number(
            row,
            "flow"
        ),

        "last": get_number(
            row,
            "pDrCotVal",
            "last",
            "pl"
        ),

        "close": get_number(
            row,
            "pClosing",
            "close",
            "pc"
        ),

        "yesterday": get_number(
            row,
            "priceYesterday",
            "py"
        ),

        "low": get_number(
            row,
            "priceMin",
            "pmin"
        ),

        "high": get_number(
            row,
            "priceMax",
            "pmax"
        ),

        "volume": get_number(
            row,
            "qTotTran5J",
            "tvol"
        ),

        "trades": get_number(
            row,
            "zTotTran",
            "tno"
        ),

        "value": get_number(
            row,
            "qTotCap",
            "tval"
        ),

        "industry_code": get_text(
            row,
            "cGrVal",
            "cSecVal"
        )
    }


# =========================================================
# CLIENT TYPE / REAL MONEY
# =========================================================

def fetch_all_client_types():

    try:

        data = get_json(CLIENT_ALL_URL)

        rows = extract_list(
            data,
            "clientTypeAllDto",
            "clientTypeAll",
            "clientType"
        )

        result = {}

        for row in rows:

            code = get_text(
                row,
                "insCode",
                "inscode"
            )

            if code:
                result[code] = row

        logging.info(
            "Bulk client type records: %s",
            len(result)
        )

        return result

    except Exception as exc:

        logging.warning(
            "Bulk client type unavailable: %s",
            exc
        )

        return {}


def fetch_single_client_type(ins_code):

    try:

        data = get_json(
            CLIENT_URL.format(ins_code)
        )

        rows = extract_list(
            data,
            "clientType"
        )

        return rows[0] if rows else data.get("clientType", {})

    except Exception as exc:

        logging.warning(
            "Client type failed for %s: %s",
            ins_code,
            exc
        )

        return {}


def calculate_money_flow(row):

    buy_volume = get_number(
        row,
        "buy_I_Volume",
        "Buy_I_Volume"
    )

    sell_volume = get_number(
        row,
        "sell_I_Volume",
        "Sell_I_Volume"
    )

    buy_value = get_number(
        row,
        "buy_I_Value",
        "Buy_I_Value"
    )

    sell_value = get_number(
        row,
        "sell_I_Value",
        "Sell_I_Value"
    )

    if buy_volume is None or sell_volume is None:

        return {
            "net_volume": None,
            "net_value": None,
            "buyer_power": None,
            "money_status": "نامشخص"
        }

    net_volume = buy_volume - sell_volume

    if buy_value is not None and sell_value is not None:

        net_value = buy_value - sell_value

    else:

        net_value = None

    buy_count = get_number(
        row,
        "buy_CountI",
        "Buy_CountI"
    )

    sell_count = get_number(
        row,
        "sell_CountI",
        "Sell_CountI"
    )

    buyer_power = None

    if (
        buy_count is not None
        and sell_count is not None
        and buy_count > 0
        and sell_count > 0
    ):

        buyer_avg = buy_volume / buy_count
        seller_avg = sell_volume / sell_count

        if seller_avg > 0:
            buyer_power = buyer_avg / seller_avg

    return {

        "net_volume": net_volume,

        "net_value": net_value,

        "buyer_power": buyer_power,

        "money_status": (
            "ورود پول حقیقی"
            if net_volume > 0
            else "خروج پول حقیقی"
            if net_volume < 0
            else "متعادل"
        )
    }


# =========================================================
# HISTORY
# =========================================================

def fetch_history(ins_code):

    url = HISTORY_URL.format(ins_code)

    data = get_json(url)

    rows = extract_list(
        data,
        "closingPriceDaily",
        "closingPriceDailyList"
    )

    history = []

    for row in rows:

        close = get_number(
            row,
            "pClosing",
            "close",
            "pc"
        )

        high = get_number(
            row,
            "priceMax",
            "pmax",
            "pClosing"
        )

        low = get_number(
            row,
            "priceMin",
            "pmin",
            "pClosing"
        )

        volume = get_number(
            row,
            "qTotTran5J",
            "tvol",
            "volume"
        )

        date = get_number(
            row,
            "dEven",
            "deven",
            "date"
        )

        if close is None or close <= 0:
            continue

        history.append({

            "date": date,

            "close": close,

            "high": high if high is not None else close,

            "low": low if low is not None else close,

            "volume": volume

        })

    history.sort(
        key=lambda x: x["date"] or 0
    )

    # حذف رکوردهای تکراری
    unique = {}

    for item in history:
        unique[item["date"]] = item

    history = list(unique.values())

    history.sort(
        key=lambda x: x["date"] or 0
    )

    return history


# =========================================================
# INDICATORS
# =========================================================

def ema_series(values, period):

    if len(values) < period:
        return []

    multiplier = 2 / (period + 1)

    initial = mean(values[:period])

    result = [None] * (period - 1)

    result.append(initial)

    current = initial

    for value in values[period:]:

        current = (
            value * multiplier
            + current * (1 - multiplier)
        )

        result.append(current)

    return result


def calculate_rsi(values, period=14):

    if len(values) < period + 1:
        return None

    gains = []
    losses = []

    for i in range(1, len(values)):

        change = values[i] - values[i - 1]

        gains.append(max(change, 0))

        losses.append(max(-change, 0))

    avg_gain = mean(gains[:period])
    avg_loss = mean(losses[:period])

    for i in range(period, len(gains)):

        avg_gain = (
            (avg_gain * (period - 1) + gains[i])
            / period
        )

        avg_loss = (
            (avg_loss * (period - 1) + losses[i])
            / period
        )

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def calculate_macd(values):

    fast = ema_series(values, 12)
    slow = ema_series(values, 26)

    if not fast or not slow:
        return None, None

    macd_values = []

    for i in range(len(values)):

        if fast[i] is None or slow[i] is None:
            continue

        macd_values.append(
            fast[i] - slow[i]
        )

    if len(macd_values) < 9:
        return None, None

    signal_series = ema_series(
        macd_values,
        9
    )

    if not signal_series:
        return None, None

    return (
        macd_values[-1],
        signal_series[-1]
    )


def calculate_atr(history, period=14):

    if len(history) < period + 1:
        return None

    trs = []

    for i in range(1, len(history)):

        current = history[i]

        previous = history[i - 1]

        tr = max(
            current["high"] - current["low"],

            abs(
                current["high"]
                - previous["close"]
            ),

            abs(
                current["low"]
                - previous["close"]
            )
        )

        trs.append(tr)

    if len(trs) < period:
        return None

    atr = mean(trs[:period])

    for value in trs[period:]:

        atr = (
            atr * (period - 1) + value
        ) / period

    return atr


# =========================================================
# REAL SUPERTREND
# =========================================================

def calculate_supertrend(history, period=10, multiplier=3):

    if len(history) < period + 2:
        return None, None

    atr = calculate_atr(
        history,
        period
    )

    if atr is None:
        return None, None

    final_upper = None
    final_lower = None

    trend = None

    for i in range(period, len(history)):

        current = history[i]

        middle = (
            current["high"] + current["low"]
        ) / 2

        basic_upper = middle + multiplier * atr

        basic_lower = middle - multiplier * atr

        if final_upper is None:

            final_upper = basic_upper
            final_lower = basic_lower

            trend = current["close"] >= middle

            continue

        previous_close = history[i - 1]["close"]

        old_upper = final_upper
        old_lower = final_lower

        if (
            basic_upper < old_upper
            or previous_close > old_upper
        ):
            final_upper = basic_upper

        else:
            final_upper = old_upper

        if (
            basic_lower > old_lower
            or previous_close < old_lower
        ):
            final_lower = basic_lower

        else:
            final_lower = old_lower

        if current["close"] > old_upper:

            trend = True

        elif current["close"] < old_lower:

            trend = False

        if trend:
            supertrend_value = final_lower

        else:
            supertrend_value = final_upper

    return trend, supertrend_value


# =========================================================
# VOLUME RATIO
# =========================================================

def calculate_volume_ratio(history, current_volume):

    if current_volume is None:
        return None

    previous_volumes = [

        item["volume"]

        for item in history[-21:-1]

        if item["volume"] is not None
        and item["volume"] > 0

    ]

    if len(previous_volumes) < 10:
        return None

    avg_volume = mean(previous_volumes)

    if avg_volume <= 0:
        return None

    return current_volume / avg_volume


# =========================================================
# SUPPORT / RESISTANCE / TARGET
# =========================================================

def calculate_targets(history, current_price):

    if len(history) < 20:
        return [], None

    recent = history[-60:]

    highs = [
        item["high"]
        for item in recent
        if item["high"] is not None
    ]

    lows = [
        item["low"]
        for item in recent
        if item["low"] is not None
    ]

    if not highs or not lows:
        return [], None

    supports = [
        x for x in lows
        if x < current_price
    ]

    resistances = [
        x for x in highs
        if x > current_price
    ]

    # مقاومت‌های نزدیک و معتبر
    candidates = []

    for resistance in resistances:

        distance = (
            resistance - current_price
        ) / current_price * 100

        if 0.5 <= distance <= 35:

            candidates.append(resistance)

    # حذف سطوح بسیار نزدیک به هم
    candidates.sort()

    filtered = []

    for price in candidates:

        if not filtered:

            filtered.append(price)

        elif (
            abs(price - filtered[-1])
            / current_price
        ) > 0.008:

            filtered.append(price)

    # فیبوناچی اکستنشن بر مبنای موج اخیر
    recent20 = history[-20:]

    wave_low = min(
        item["low"]
        for item in recent20
    )

    wave_high = max(
        item["high"]
        for item in recent20
    )

    wave = wave_high - wave_low

    if wave > 0 and wave_high > current_price:

        fib1 = wave_high + wave * 0.272

        fib2 = wave_high + wave * 0.618

        if fib1 > current_price:
            filtered.append(fib1)

        if fib2 > current_price:
            filtered.append(fib2)

    filtered = sorted(set(filtered))

    # حذف اهداف با ظرفیت بسیار ناچیز
    filtered = [

        x for x in filtered

        if (
            (x - current_price)
            / current_price * 100
        ) >= 1.0

    ]

    targets = filtered[:3]

    support = max(supports) if supports else None

    return targets, support


def calculate_stop_loss(
    current_price,
    support,
    supertrend_value,
    atr
):

    candidates = []

    if support and support < current_price:
        candidates.append(support * 0.985)

    if (
        supertrend_value
        and supertrend_value < current_price
    ):
        candidates.append(supertrend_value)

    if atr and atr > 0:
        candidates.append(
            current_price - 1.8 * atr
        )

    candidates = [
        x for x in candidates
        if 0 < x < current_price
    ]

    if not candidates:
        return None

    # حد ضرر نزدیک‌تر از بین حمایت‌های معتبر
    stop = max(candidates)

    # فاصله حد ضرر نباید بیش از 15 درصد باشد
    if (
        (current_price - stop)
        / current_price
    ) > 0.15:

        stop = current_price * 0.90

    return stop


# =========================================================
# SCORING
# =========================================================

def clamp(value, minimum=0, maximum=100):

    return max(
        minimum,
        min(maximum, value)
    )


def score_money(money):

    power = money.get("buyer_power")

    net_volume = money.get("net_volume")

    if power is None or net_volume is None:
        return None

    score = 50

    if net_volume > 0:
        score += 25

    elif net_volume < 0:
        score -= 20

    if power >= 2:
        score += 25

    elif power >= 1.5:
        score += 15

    elif power >= 1:
        score += 5

    else:
        score -= 15

    return clamp(score)


def score_volume(ratio):

    if ratio is None:
        return None

    if ratio >= 3:
        return 100

    if ratio >= 2:
        return 90

    if ratio >= 1.5:
        return 80

    if ratio >= 1.2:
        return 65

    if ratio >= 1:
        return 50

    if ratio >= 0.7:
        return 30

    return 15


def score_momentum(rsi, macd, signal):

    if rsi is None:
        return None

    score = 50

    if 45 <= rsi <= 60:
        score += 25

    elif 60 < rsi <= 68:
        score += 20

    elif 35 <= rsi < 45:
        score += 15

    elif 68 < rsi <= 72:
        score += 5

    elif rsi > 72:
        score -= 15

    else:
        score -= 10

    if macd is not None and signal is not None:

        if macd > signal:
            score += 20

        else:
            score -= 10

    return clamp(score)


def score_trend(
    price,
    ema20,
    ema50,
    supertrend
):

    if (
        ema20 is None
        or ema50 is None
        or supertrend is None
    ):
        return None

    score = 50

    if price > ema20:
        score += 15

    if ema20 > ema50:
        score += 20

    if supertrend:
        score += 15

    else:
        score -= 20

    return clamp(score)


def score_position(
    price,
    support,
    targets
):

    if not targets:
        return None

    score = 50

    if support:

        distance = (
            price - support
        ) / price * 100

        if 0 <= distance <= 4:
            score += 25

        elif distance <= 8:
            score += 15

    target = targets[0]

    capacity = (
        target - price
    ) / price * 100

    if capacity >= 8:
        score += 25

    elif capacity >= 4:
        score += 15

    elif capacity >= 2:
        score += 5

    return clamp(score)


def weighted_score(factors):

    total_weight = 0
    total_score = 0

    for key, weight in WEIGHTS.items():

        value = factors.get(key)

        if value is None:
            continue

        total_score += value * weight

        total_weight += weight

    if total_weight == 0:
        return None

    return round(
        total_score / total_weight,
        1
    )


# =========================================================
# BOTTOM HUNTER
# =========================================================

def bottom_hunter(
    price,
    ema20,
    ema50,
    rsi,
    rsi_previous,
    money_score,
    volume_score,
    macd,
    signal,
    support,
    targets
):

    factors = []

    if support:

        distance = (
            price - support
        ) / price * 100

        if 0 <= distance <= 5:
            factors.append(25)

        elif distance <= 10:
            factors.append(15)

        else:
            factors.append(5)

    if rsi is not None:

        if (
            35 <= rsi <= 55
            and rsi_previous is not None
            and rsi > rsi_previous
        ):
            factors.append(25)

        elif 35 <= rsi <= 55:
            factors.append(15)

        elif rsi < 35:
            factors.append(10)

        else:
            factors.append(5)

    if money_score is not None:
        factors.append(
            money_score * 0.25
        )

    if volume_score is not None:
        factors.append(
            volume_score * 0.15
        )

    if macd is not None and signal is not None:

        factors.append(
            20 if macd > signal else 5
        )

    if (
        ema20 is not None
        and ema50 is not None
        and price > ema20
    ):
        factors.append(15)

    if targets:
        factors.append(10)

    if not factors:
        return None

    return round(
        clamp(sum(factors)),
        1
    )


# =========================================================
# TREND HUNTER
# =========================================================

def trend_hunter(
    price,
    ema20,
    ema50,
    rsi,
    money_score,
    volume_score,
    trend_score,
    targets
):

    factors = []

    if trend_score is not None:
        factors.append(
            trend_score * 0.30
        )

    if money_score is not None:
        factors.append(
            money_score * 0.25
        )

    if volume_score is not None:
        factors.append(
            volume_score * 0.15
        )

    if rsi is not None:

        if 50 <= rsi <= 68:
            factors.append(20)

        elif 68 < rsi <= 72:
            factors.append(12)

        else:
            factors.append(5)

    if (
        ema20 is not None
        and ema50 is not None
        and price > ema20 > ema50
    ):
        factors.append(15)

    if targets:
        factors.append(10)

    if not factors:
        return None

    return round(
        clamp(sum(factors)),
        1
    )


# =========================================================
# ANALYSIS
# =========================================================

def analyze_stock(stock, client_row):

    ins_code = stock["insCode"]

    try:

        history = fetch_history(ins_code)

        if len(history) < MIN_HISTORY:

            return None

        closes = [
            item["close"]
            for item in history
        ]

        current_price = stock["last"]

        if not current_price or current_price <= 0:
            return None

        ema20_series = ema_series(
            closes,
            20
        )

        ema50_series = ema_series(
            closes,
            50
        )

        ema20 = (
            ema20_series[-1]
            if ema20_series
            else None
        )

        ema50 = (
            ema50_series[-1]
            if ema50_series
            else None
        )

        rsi = calculate_rsi(closes)

        rsi_previous = calculate_rsi(
            closes[:-1]
        )

        macd, signal = calculate_macd(closes)

        atr = calculate_atr(history)

        supertrend, supertrend_value = (
            calculate_supertrend(history)
        )

        volume_ratio = calculate_volume_ratio(
            history,
            stock["volume"]
        )

        targets, support = calculate_targets(
            history,
            current_price
        )

        money = calculate_money_flow(
            client_row
        )

        money_score = score_money(money)

        volume_score = score_volume(
            volume_ratio
        )

        momentum_score = score_momentum(
            rsi,
            macd,
            signal
        )

        trend_score = score_trend(
            current_price,
            ema20,
            ema50,
            supertrend
        )

        position_score = score_position(
            current_price,
            support,
            targets
        )

        factors = {
            "money": money_score,
            "momentum": momentum_score,
            "trend": trend_score,
            "volume": volume_score,
            "position": position_score
        }

        general_score = weighted_score(
            factors
        )

        bottom_score = bottom_hunter(
            current_price,
            ema20,
            ema50,
            rsi,
            rsi_previous,
            money_score,
            volume_score,
            macd,
            signal,
            support,
            targets
        )

        trend_hunter_score = trend_hunter(
            current_price,
            ema20,
            ema50,
            rsi,
            money_score,
            volume_score,
            trend_score,
            targets
        )

        if bottom_score is None and trend_hunter_score is None:
            return None

        if (
            bottom_score is not None
            and (
                trend_hunter_score is None
                or bottom_score >= trend_hunter_score
            )
        ):

            category = "شکارچی کف / شروع روند"

            score = bottom_score

        else:

            category = "شکارچی روند ادامه‌دار"

            score = trend_hunter_score

        # تعیین وضعیت
        if score >= 80:
            status = "فرصت قوی"

        elif score >= 70:
            status = "فرصت مناسب"

        elif score >= 60:
            status = "نیازمند بررسی"

        else:
            status = "ضعیف"

        # بررسی کیفیت داده
        quality_items = [
            rsi is not None,
            ema20 is not None,
            ema50 is not None,
            volume_ratio is not None,
            money_score is not None,
            trend_score is not None
        ]

        quality_count = sum(quality_items)

        data_quality = round(
            quality_count / len(quality_items) * 100
        )

        # جلوگیری از نمایش فرصت با داده ناکافی
        if data_quality < 50:
            status = "داده ناکافی - بررسی"

        stop_loss = calculate_stop_loss(
            current_price,
            support,
            supertrend_value,
            atr
        )

        targets = sorted([
            target
            for target in targets
            if target > current_price
        ])

        # محاسبه ظرفیت تارگت اول
        capacity = None

        if targets:

            capacity = (
                targets[0] - current_price
            ) / current_price * 100

        # فاصله تا سقف 20 روز
        last20 = history[-20:]

        high20 = max(
            item["high"]
            for item in last20
        )

        distance_high = (
            current_price - high20
        ) / high20 * 100

        return {

            "symbol": stock["symbol"],

            "name": stock["name"],

            "flow": stock["flow"],

            "industry": (
                "کد صنعت: "
                + (
                    stock["industry_code"]
                    if stock["industry_code"]
                    else "نامشخص"
                )
            ),

            "price": current_price,

            "score": score,

            "general_score": general_score,

            "bottom_score": bottom_score,

            "trend_score": trend_hunter_score,

            "category": category,

            "status": status,

            "money_status": money["money_status"],

            "net_volume": money["net_volume"],

            "net_value": money["net_value"],

            "buyer_power": money["buyer_power"],

            "rsi": rsi,

            "volume_ratio": volume_ratio,

            "supertrend": supertrend,

            "ema20": ema20,

            "ema50": ema50,

            "macd": macd,

            "signal": signal,

            "support": support,

            "targets": targets,

            "stop_loss": stop_loss,

            "capacity": capacity,

            "distance_high": distance_high,

            "data_quality": data_quality

        }

    except Exception as exc:

        logging.warning(
            "Analysis failed for %s: %s",
            stock["symbol"],
            exc
        )

        return None


# =========================================================
# REPORT HELPERS
# =========================================================

def fmt_number(value, digits=2):

    if value is None:
        return "نامشخص"

    try:

        return f"{value:,.{digits}f}"

    except Exception:

        return "نامشخص"


def fmt_money(value):

    if value is None:
        return "نامشخص"

    # ارزش پول API به ریال است.
    # تبدیل به میلیارد تومان
    return fmt_number(
        value / 10_000_000_000,
        2
    )


def fmt_targets(targets):

    if not targets:
        return "تارگت معتبر یافت نشد"

    return " / ".join(
        fmt_number(x, 0)
        for x in targets
    )


def format_stock(item, rank):

    trend_text = (
        "صعودی"
        if item["supertrend"] is True
        else "نزولی"
        if item["supertrend"] is False
        else "نامشخص"
    )

    return (
        f"\n{rank}. {item['symbol']} | امتیاز: "
        f"{fmt_number(item['score'], 0)}\n"

        f"🏷 وضعیت: {item['status']}\n"

        f"🎯 موتور: {item['category']}\n"

        f"💰 قیمت: {fmt_number(item['price'], 0)}\n"

        f"💵 وضعیت پول: {item['money_status']}\n"

        f"💸 خالص حجم حقیقی: "
        f"{fmt_number(item['net_volume'], 0)}\n"

        f"⚖ قدرت خریدار: "
        f"{fmt_number(item['buyer_power'])}\n"

        f"📊 RSI: {fmt_number(item['rsi'])}\n"

        f"📈 نسبت حجم: "
        f"{fmt_number(item['volume_ratio'])}\n"

        f"🔰 سوپرترند: {trend_text}\n"

        f"📍 حمایت: {fmt_number(item['support'], 0)}\n"

        f"🎯 اهداف: {fmt_targets(item['targets'])}\n"

        f"🛑 حد ضرر: "
        f"{fmt_number(item['stop_loss'], 0)}\n"

        f"🚀 ظرفیت هدف اول: "
        f"{fmt_number(item['capacity'])}%\n"

        f"📉 فاصله از سقف ۲۰ روزه: "
        f"{fmt_number(item['distance_high'])}%\n"

        f"🧪 کیفیت داده: {item['data_quality']}%\n"

        f"🏭 {item['industry']}\n"

        "━━━━━━━━━━━━━━━━━━"
    )


# =========================================================
# MAIN
# =========================================================

def main():

    start_time = time.time()

    now = datetime.now().strftime(
        "%Y/%m/%d - %H:%M"
    )

    logging.info("BOURSEYAR STARTED")

    if not BALE_TOKEN or not BALE_CHAT_ID:

        logging.error(
            "BALE_TOKEN or BALE_CHAT_ID not configured."
        )

        return

    # -----------------------------------------------------
    # 1. دریافت بازار
    # -----------------------------------------------------

    try:

        market_rows = fetch_market()

    except Exception as exc:

        logging.exception(
            "TSETMC MARKET ERROR"
        )

        send_bale(
            "❌ خطا در دریافت اطلاعات بازار TSETMC\n\n"
            f"جزئیات خطا:\n{str(exc)[:1500]}\n\n"
            "احتمال محدودیت دسترسی IP سرور GitHub وجود دارد."
        )

        return

    # -----------------------------------------------------
    # 2. فیلتر سهام
    # -----------------------------------------------------

    stocks = []

    for row in market_rows:

        if not is_stock(row):
            continue

        normalized = normalize_market_row(row)

        if not normalized["insCode"]:
            continue

        stocks.append(normalized)

    # حذف کدهای تکراری
    unique_stocks = {}

    for stock in stocks:

        unique_stocks[stock["insCode"]] = stock

    stocks = list(unique_stocks.values())

    stocks = stocks[:MAX_SYMBOLS]

    logging.info(
        "Selected stocks: %s",
        len(stocks)
    )

    if not stocks:

        send_bale(
            "⚠️ اطلاعات بازار دریافت شد، "
            "اما هیچ نمادی از فیلتر سهام عبور نکرد."
        )

        return

    # -----------------------------------------------------
    # 3. اطلاعات حقیقی و حقوقی
    # -----------------------------------------------------

    client_data = fetch_all_client_types()

    # -----------------------------------------------------
    # 4. تحلیل نمادها
    # -----------------------------------------------------

    results = []

    failed = 0

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {}

        for stock in stocks:

            client_row = client_data.get(
                stock["insCode"]
            )

            # در صورت نبود داده گروهی، دریافت تکی
            if not client_row:

                client_row = fetch_single_client_type(
                    stock["insCode"]
                )

            future = executor.submit(
                analyze_stock,
                stock,
                client_row
            )

            futures[future] = stock["symbol"]

        for future in concurrent.futures.as_completed(futures):

            try:

                result = future.result()

                if result:
                    results.append(result)

                else:
                    failed += 1

            except Exception as exc:

                failed += 1

                logging.warning(
                    "Future error %s: %s",
                    futures[future],
                    exc
                )

    # -----------------------------------------------------
    # 5. رتبه‌بندی
    # -----------------------------------------------------

    results.sort(
        key=lambda x: (
            x["score"] if x["score"] is not None else -1
        ),
        reverse=True
    )

    bottom_results = sorted(
        [
            x for x in results
            if x["bottom_score"] is not None
        ],
        key=lambda x: x["bottom_score"],
        reverse=True
    )

    trend_results = sorted(
        [
            x for x in results
            if x["trend_score"] is not None
        ],
        key=lambda x: x["trend_score"],
        reverse=True
    )

    strong = [
        x for x in results
        if x["score"] >= 80
    ]

    continuation = [
        x for x in results
        if x["category"] == "شکارچی روند ادامه‌دار"
    ]

    bottom = [
        x for x in results
        if x["category"] == "شکارچی کف / شروع روند"
    ]

    review = [
        x for x in results
        if x["status"] in (
            "نیازمند بررسی",
            "داده ناکافی - بررسی"
        )
    ]

    # -----------------------------------------------------
    # 6. گزارش
    # -----------------------------------------------------

    elapsed = round(
        time.time() - start_time,
        1
    )

    report = (

        "🧠 بورس‌یار | شکارچی هوشمند سهام\n"

        f"🕒 زمان بررسی: {now}\n"

        "━━━━━━━━━━━━━━━━━━\n"

        f"🔍 نمادهای دریافت‌شده: {len(market_rows)}\n"

        f"📌 سهام انتخاب‌شده: {len(stocks)}\n"

        f"✅ تحلیل موفق: {len(results)}\n"

        f"❌ تحلیل ناموفق: {failed}\n"

        "━━━━━━━━━━━━━━━━━━\n"

        f"🎯 شکارچی کف: {len(bottom)}\n"

        f"📈 شکارچی روند: {len(continuation)}\n"

        f"🔥 امتیاز بالای ۸۰: {len(strong)}\n"

        f"🔎 نیازمند بررسی: {len(review)}\n"

        "━━━━━━━━━━━━━━━━━━\n"

        f"⏱ زمان اسکن: {elapsed} ثانیه\n"

        "━━━━━━━━━━━━━━━━━━\n"

        "🏆 ۱۵ سهم برتر بازار\n"

    )

    for index, item in enumerate(
        results[:TOP_RESULTS],
        start=1
    ):

        report += format_stock(
            item,
            index
        )

    report += (

        "\n\n"
        "━━━━━━━━━━━━━━━━━━\n"

        "🟢 سهام برتر شکارچی کف\n"

    )

    for index, item in enumerate(
        bottom_results[:5],
        start=1
    ):

        report += (
            f"{index}. {item['symbol']} | "
            f"امتیاز کف: {fmt_number(item['bottom_score'], 0)}\n"
        )

    report += (

        "\n"
        "━━━━━━━━━━━━━━━━━━\n"

        "🔵 سهام برتر شکارچی روند\n"

    )

    for index, item in enumerate(
        trend_results[:5],
        start=1
    ):

        report += (
            f"{index}. {item['symbol']} | "
            f"امتیاز روند: {fmt_number(item['trend_score'], 0)}\n"
        )

    report += (

        "\n"
        "━━━━━━━━━━━━━━━━━━\n"

        "⚠️ نکته:\n"

        "این گزارش خروجی غربالگری الگوریتمی است؛ "
        "سیگنال قطعی خرید یا فروش نیست.\n"

        "در صورت نبود داده معتبر، مقدار نامشخص نمایش داده می‌شود.\n"

    )

    send_long_message(report)

    logging.info(
        "BOURSEYAR FINISHED | analyzed=%s failed=%s time=%s",
        len(results),
        failed,
        elapsed
    )


# =========================================================
# RUN
# =========================================================

if __name__ == "__main__":

    main()
