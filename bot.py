# -*- coding: utf-8 -*-

"""
=========================================================
 BOURSEYAR SMART HUNTER V5.0
 شکارچی هوشمند سهام جامانده و سهام دارای روند صعودی
=========================================================

Features:
- TSETMC Market Watch
- Stocks only (no ETFs / funds)
- Bottom Hunter
- Trend Hunter
- Real money flow
- Buyer power
- RSI / EMA / MACD
- Supertrend
- Volume ratio
- Support / Resistance
- Fibonacci extension targets
- Risk management
- Data quality control
- Bale Bot reporting

Environment variables:
BALE_TOKEN
BALE_CHAT_ID
"""

import os
import time
import math
import logging
import requests

from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed


# =========================================================
# تنظیمات اصلی
# =========================================================

VERSION = "5.0"

BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()

BASE_URL = "https://cdn.tsetmc.com/api"

MARKET_URL = BASE_URL + "/ClosingPrice/GetMarketWatch"

HISTORY_URL = (
    BASE_URL +
    "/ClosingPrice/GetClosingPriceDailyList/{}/0"
)

CLIENT_URL = (
    BASE_URL +
    "/ClientType/GetClientType/{}/1/0"
)

MAX_WORKERS = 8

HISTORY_DAYS = 90

MIN_HISTORY = 35

TOP_COUNT = 15

REQUEST_TIMEOUT = 20

MIN_PRICE = 1

# در صورت نیاز می‌توان این مقادیر را با ساختار واقعی
# پاسخ API و فیلترهای بازار تنظیم کرد.
ALLOWED_FLOWS = {1, 2, 4}

# مقدار 300 در نسخه قبلی استفاده شده بود.
# این مقدار به‌تنهایی معیار قطعی تشخیص سهام نیست؛
# تشخیص اصلی با حذف ابزارهای غیرسهامی و اعتبارسنجی نماد انجام می‌شود.
STOCK_TYPE = 300

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

SESSION = requests.Session()

SESSION.headers.update({
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.tsetmc.com/"
})


# =========================================================
# ابزارهای عمومی
# =========================================================

def safe_float(value, default=None):

    try:

        if value is None:
            return default

        result = float(value)

        if not math.isfinite(result):
            return default

        return result

    except Exception:

        return default


def safe_int(value, default=None):

    try:

        if value is None:
            return default

        return int(float(value))

    except Exception:

        return default


def first_value(data, keys, default=None):

    if not isinstance(data, dict):
        return default

    for key in keys:

        if key in data and data[key] is not None:

            return data[key]

    return default


def recursive_find(data, keys):

    """
    جست‌وجوی مقاوم فیلد در ساختارهای تو در توی JSON.
    """

    if isinstance(data, dict):

        for key in keys:

            if key in data and data[key] is not None:

                return data[key]

        for value in data.values():

            result = recursive_find(value, keys)

            if result is not None:
                return result

    elif isinstance(data, list):

        for item in data:

            result = recursive_find(item, keys)

            if result is not None:
                return result

    return None


def get_json(url):

    try:

        response = SESSION.get(
            url,
            timeout=REQUEST_TIMEOUT
        )

        response.raise_for_status()

        return response.json()

    except Exception as exc:

        logging.warning(
            "API error: %s | %s",
            url,
            exc
        )

        return None


def extract_list(data, possible_keys):

    if isinstance(data, list):
        return data

    if not isinstance(data, dict):
        return []

    for key in possible_keys:

        value = data.get(key)

        if isinstance(value, list):
            return value

    for value in data.values():

        if isinstance(value, list):

            if value and isinstance(value[0], dict):
                return value

    return []


def format_number(value):

    if value is None:
        return "نامشخص"

    try:

        return f"{float(value):,.0f}"

    except Exception:

        return "نامشخص"


def format_percent(value):

    if value is None:
        return "نامشخص"

    return f"{value:.2f}%"


def format_money(value):

    if value is None:
        return "نامشخص"

    return f"{value:+,.2f} میلیارد تومان"


# =========================================================
# دریافت اطلاعات بازار
# =========================================================

def fetch_market():

    data = get_json(MARKET_URL)

    if not data:
        return []

    rows = extract_list(
        data,
        [
            "marketWatch",
            "marketwatch",
            "closingPrice",
            "closingPrices",
            "instrument",
            "data"
        ]
    )

    result = []

    for row in rows:

        if not isinstance(row, dict):
            continue

        ins_code = first_value(
            row,
            [
                "insCode",
                "instrumentCode",
                "instrumentID",
                "instrumentId"
            ]
        )

        if not ins_code:
            continue

        symbol = first_value(
            row,
            [
                "lVal18AFC",
                "lVal18",
                "symbol",
                "Symbol"
            ],
            "نامشخص"
        )

        name = first_value(
            row,
            [
                "lVal30",
                "instrumentName",
                "name"
            ],
            ""
        )

        last_price = safe_float(
            first_value(
                row,
                [
                    "pDrCotVal",
                    "last",
                    "lastPrice",
                    "price"
                ]
            )
        )

        closing_price = safe_float(
            first_value(
                row,
                [
                    "pClosing",
                    "closingPrice",
                    "close"
                ]
            )
        )

        yesterday = safe_float(
            first_value(
                row,
                [
                    "priceYesterday",
                    "pYesterday",
                    "yesterdayPrice"
                ]
            )
        )

        volume = safe_float(
            first_value(
                row,
                [
                    "qTotTran5J",
                    "zTotTran",
                    "tvol",
                    "volume"
                ]
            )
        )

        value = safe_float(
            first_value(
                row,
                [
                    "qTotCap",
                    "value",
                    "tradeValue"
                ]
            )
        )

        flow = safe_int(
            first_value(
                row,
                [
                    "flow",
                    "marketFlow"
                ]
            )
        )

        instrument_type = safe_int(
            first_value(
                row,
                [
                    "cgrValCot",
                    "instrumentType",
                    "type"
                ]
            )
        )

        min_price = safe_float(
            first_value(
                row,
                [
                    "priceMin",
                    "minPrice"
                ]
            )
        )

        max_price = safe_float(
            first_value(
                row,
                [
                    "priceMax",
                    "maxPrice"
                ]
            )
        )

        if not closing_price or closing_price < MIN_PRICE:
            continue

        result.append({

            "ins_code": str(ins_code),

            "symbol": str(symbol).strip(),

            "name": str(name).strip(),

            "last": last_price,

            "close": closing_price,

            "yesterday": yesterday,

            "volume": volume,

            "value": value,

            "flow": flow,

            "instrument_type": instrument_type,

            "min_price": min_price,

            "max_price": max_price,

        })

    return result


# =========================================================
# تشخیص نمادهای قابل بررسی
# =========================================================

def is_stock(item):

    symbol = item.get("symbol", "")

    name = item.get("name", "")

    if not symbol or symbol == "نامشخص":
        return False

    text = (symbol + " " + name).strip()

    excluded_words = [

        "صندوق",

        "ETF",

        "اختیار",

        "تسه",

        "اوراق",

        "گواهی",

        "سلف",

        "اسناد",

        "حق تقدم",

        "ح .",

        "ح‌",

    ]

    for word in excluded_words:

        if word in text:
            return False

    # نمادهای دارای مشخصات غیرعادی حذف می‌شوند.
    if len(symbol) > 25:
        return False

    flow = item.get("flow")

    if flow is not None and flow not in ALLOWED_FLOWS:
        return False

    return True


# =========================================================
# دریافت تاریخچه قیمت
# =========================================================

def fetch_history(ins_code):

    data = get_json(
        HISTORY_URL.format(ins_code)
    )

    if not data:
        return []

    rows = extract_list(
        data,
        [
            "closingPriceDaily",
            "closingPriceDailyList",
            "dailyPrices",
            "data"
        ]
    )

    history = []

    for row in rows:

        if not isinstance(row, dict):
            continue

        close = safe_float(
            first_value(
                row,
                [
                    "pClosing",
                    "closingPrice",
                    "close"
                ]
            )
        )

        if close is None or close <= 0:
            continue

        volume = safe_float(
            first_value(
                row,
                [
                    "qTotTran5J",
                    "zTotTran",
                    "tvol",
                    "volume"
                ]
            )
        )

        high = safe_float(
            first_value(
                row,
                [
                    "priceMax",
                    "maxPrice",
                    "high"
                ]
            )
        )

        low = safe_float(
            first_value(
                row,
                [
                    "priceMin",
                    "minPrice",
                    "low"
                ]
            )
        )

        date = first_value(
            row,
            [
                "dEven",
                "date",
                "tradeDate"
            ]
        )

        history.append({

            "date": date,

            "close": close,

            "volume": volume,

            "high": high if high else close,

            "low": low if low else close,

        })

    # API معمولاً داده جدید را در ابتدای فهرست قرار می‌دهد.
    # مرتب‌سازی بر اساس تاریخ برای اطمینان انجام می‌شود.
    history.sort(
        key=lambda x: str(x["date"] or "")
    )

    return history[-HISTORY_DAYS:]


# =========================================================
# اطلاعات حقیقی و حقوقی
# =========================================================

def fetch_money(ins_code):

    data = get_json(
        CLIENT_URL.format(ins_code)
    )

    if not data:
        return None

    rows = extract_list(
        data,
        [
            "clientType",
            "clientTypes",
            "clientTypeList",
            "data"
        ]
    )

    if not rows:
        return None

    row = rows[-1]

    if not isinstance(row, dict):
        return None

    buy_individual = safe_float(
        first_value(
            row,
            [
                "Buy_I_Volume",
                "buyIVolume",
                "buyIndividualVolume"
            ]
        )
    )

    sell_individual = safe_float(
        first_value(
            row,
            [
                "Sell_I_Volume",
                "sellIVolume",
                "sellIndividualVolume"
            ]
        )
    )

    buy_corporate = safe_float(
        first_value(
            row,
            [
                "Buy_N_Volume",
                "buyNVolume",
                "buyCorporateVolume"
            ]
        )
    )

    sell_corporate = safe_float(
        first_value(
            row,
            [
                "Sell_N_Volume",
                "sellNVolume",
                "sellCorporateVolume"
            ]
        )
    )

    if None in (
        buy_individual,
        sell_individual,
        buy_corporate,
        sell_corporate
    ):
        return None

    buy_individual_value = safe_float(
        first_value(
            row,
            [
                "Buy_I_Value",
                "buyIValue"
            ]
        )
    )

    sell_individual_value = safe_float(
        first_value(
            row,
            [
                "Sell_I_Value",
                "sellIValue"
            ]
        )
    )

    # اگر ارزش معاملات حقیقی در API موجود نباشد،
    # ارزش تقریبی با قیمت پایانی محاسبه خواهد شد.
    return {

        "buy_volume": buy_individual,

        "sell_volume": sell_individual,

        "buy_corporate": buy_corporate,

        "sell_corporate": sell_corporate,

        "buy_value": buy_individual_value,

        "sell_value": sell_individual_value,

    }


# =========================================================
# اندیکاتورهای تکنیکال
# =========================================================

def ema(values, period):

    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)

    result = sum(values[:period]) / period

    for value in values[period:]:

        result = (
            value * multiplier +
            result * (1 - multiplier)
        )

    return result


def rsi(values, period=14):

    if len(values) < period + 1:
        return None

    gains = []

    losses = []

    for i in range(1, len(values)):

        change = values[i] - values[i - 1]

        gains.append(max(change, 0))

        losses.append(max(-change, 0))

    avg_gain = sum(gains[:period]) / period

    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):

        avg_gain = (
            avg_gain * (period - 1) +
            gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1) +
            losses[i]
        ) / period

    if avg_loss == 0:

        if avg_gain == 0:
            return 50

        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def macd(values):

    if len(values) < 35:
        return None, None, None

    fast = ema(values, 12)

    slow = ema(values, 26)

    if fast is None or slow is None:
        return None, None, None

    # محاسبه سری MACD برای سیگنال
    macd_series = []

    for i in range(26, len(values) + 1):

        part = values[:i]

        e12 = ema(part, 12)

        e26 = ema(part, 26)

        if e12 is not None and e26 is not None:

            macd_series.append(e12 - e26)

    if len(macd_series) < 9:
        return fast - slow, None, None

    signal = ema(macd_series, 9)

    current = macd_series[-1]

    histogram = (
        current - signal
        if signal is not None
        else None
    )

    return current, signal, histogram


def calculate_atr(history, period=14):

    if len(history) < period + 1:
        return None

    trs = []

    for i in range(1, len(history)):

        current = history[i]

        previous = history[i - 1]

        high = current["high"]

        low = current["low"]

        previous_close = previous["close"]

        tr = max(
            high - low,
            abs(high - previous_close),
            abs(low - previous_close)
        )

        trs.append(tr)

    if len(trs) < period:
        return None

    return sum(trs[-period:]) / period


def supertrend(history, period=10, multiplier=3):

    if len(history) < period + 2:
        return None, None

    atr = calculate_atr(history, period)

    if atr is None:
        return None, None

    close = history[-1]["close"]

    high = history[-1]["high"]

    low = history[-1]["low"]

    middle = (high + low) / 2

    upper = middle + multiplier * atr

    lower = middle - multiplier * atr

    # جهت روند با توجه به موقعیت قیمت نسبت به باندها
    if close > upper:
        return "صعودی", lower

    if close < lower:
        return "نزولی", upper

    previous_close = history[-2]["close"]

    if close >= previous_close:
        return "صعودی", lower

    return "نزولی", upper


# =========================================================
# حمایت و مقاومت
# =========================================================

def calculate_levels(history, price):

    highs = [
        x["high"]
        for x in history[-60:]
        if x["high"] is not None
    ]

    lows = [
        x["low"]
        for x in history[-60:]
        if x["low"] is not None
    ]

    resistances = sorted(
        set(
            x for x in highs
            if x > price
        )
    )

    supports = sorted(
        set(
            x for x in lows
            if x < price
        ),
        reverse=True
    )

    resistance = (
        resistances[0]
        if resistances
        else None
    )

    support = (
        supports[0]
        if supports
        else None
    )

    return support, resistance, supports, resistances


# =========================================================
# تارگت‌های فیبوناچی و مقاومت
# =========================================================

def calculate_targets(history, price):

    targets = []

    # مقاومت‌های معتبر بالای قیمت
    support, resistance, supports, resistances = (
        calculate_levels(history, price)
    )

    for level in resistances:

        if level > price:
            targets.append(level)

    # موج معتبر اخیر
    recent = history[-60:]

    if len(recent) >= 20:

        lows = [
            x["low"]
            for x in recent
            if x["low"] is not None
        ]

        highs = [
            x["high"]
            for x in recent
            if x["high"] is not None
        ]

        if lows and highs:

            impulse_low = min(lows)

            impulse_high = max(highs)

            wave = impulse_high - impulse_low

            if wave > 0 and impulse_high > price:

                # امتداد فیبوناچی از سقف موج
                fib_1272 = (
                    impulse_high + wave * 0.272
                )

                fib_1618 = (
                    impulse_high + wave * 0.618
                )

                if fib_1272 > price:
                    targets.append(fib_1272)

                if fib_1618 > price:
                    targets.append(fib_1618)

    # حذف اهداف نزدیک و نامعتبر
    valid = []

    for target in targets:

        if target is None:
            continue

        if target <= price:
            continue

        if target > price * 1.50:
            continue

        valid.append(target)

    valid.sort()

    unique = []

    for target in valid:

        if not unique:

            unique.append(target)

        elif target > unique[-1] * 1.005:

            unique.append(target)

    return unique[:3]


# =========================================================
# حد ضرر
# =========================================================

def calculate_stop(history, price, supertrend_value):

    candidates = []

    support, resistance, supports, resistances = (
        calculate_levels(history, price)
    )

    if support and support < price:
        candidates.append(support)

    if (
        supertrend_value is not None
        and supertrend_value < price
    ):
        candidates.append(supertrend_value)

    atr = calculate_atr(history)

    if atr is not None:

        candidates.append(
            price - (1.8 * atr)
        )

    valid = [
        x for x in candidates
        if x > 0 and x < price
    ]

    if not valid:
        return None

    # نزدیک‌ترین حمایت معتبر زیر قیمت
    stop = max(valid)

    # حد ضرر بیش از حد نزدیک یا دور نباشد
    if (price - stop) / price > 0.15:

        stop = price * 0.92

    if stop >= price:
        return None

    return stop


# =========================================================
# محاسبه قدرت خریدار
# =========================================================

def calculate_buyer_power(money):

    if not money:
        return None

    buy = money.get("buy_volume")

    sell = money.get("sell_volume")

    if buy is None or sell is None:
        return None

    if buy <= 0 or sell <= 0:
        return None

    return buy / sell


# =========================================================
# محاسبه ورود پول حقیقی
# =========================================================

def calculate_net_money(money, price):

    if not money:
        return None

    buy_value = money.get("buy_value")

    sell_value = money.get("sell_value")

    if (
        buy_value is not None
        and sell_value is not None
    ):

        net = buy_value - sell_value

        return net / 10_000_000_000

    buy_volume = money.get("buy_volume")

    sell_volume = money.get("sell_volume")

    if buy_volume is None or sell_volume is None:
        return None

    # قیمت به ریال و خروجی میلیارد تومان
    net = (buy_volume - sell_volume) * price

    return net / 10_000_000_000


# =========================================================
# نسبت حجم معاملات
# =========================================================

def calculate_volume_ratio(history, current_volume):

    if current_volume is None:
        return None

    # فقط روزهای قبلی؛ حجم روز جاری وارد میانگین نمی‌شود.
    previous_volumes = [

        x["volume"]

        for x in history[:-1]

        if x["volume"] is not None
        and x["volume"] > 0

    ]

    if len(previous_volumes) < 10:
        return None

    avg_volume = sum(
        previous_volumes[-20:]
    ) / len(previous_volumes[-20:])

    if avg_volume <= 0:
        return None

    return current_volume / avg_volume


# =========================================================
# امتیازدهی نرمال‌شده
# =========================================================

def clamp(value, minimum=0, maximum=100):

    return max(
        minimum,
        min(maximum, value)
    )


def money_score(net_money, buyer_power):

    if net_money is None:
        return None

    score = 50

    if net_money > 0:

        score += min(
            30,
            math.log10(net_money + 1) * 12
        )

    elif net_money < 0:

        score -= min(
            35,
            math.log10(abs(net_money) + 1) * 12
        )

    if buyer_power is not None:

        if buyer_power >= 2:
            score += 15

        elif buyer_power >= 1.3:
            score += 8

        elif buyer_power < 0.8:
            score -= 15

    return clamp(score)


def rsi_score(current_rsi, previous_rsi):

    if current_rsi is None:
        return None

    score = 50

    if 35 <= current_rsi <= 55:

        score += 25

    elif 55 < current_rsi <= 65:

        score += 20

    elif 65 < current_rsi <= 70:

        score += 10

    elif current_rsi > 75:

        score -= 15

    elif current_rsi < 30:

        score -= 10

    if (
        previous_rsi is not None
        and current_rsi > previous_rsi
    ):

        score += 10

    return clamp(score)


def trend_score(ema20, ema50, price, supertrend_direction):

    if (
        ema20 is None
        or ema50 is None
        or price is None
    ):
        return None

    score = 50

    if price > ema20:
        score += 15

    else:
        score -= 10

    if ema20 > ema50:
        score += 20

    else:
        score -= 15

    if supertrend_direction == "صعودی":
        score += 15

    elif supertrend_direction == "نزولی":
        score -= 20

    return clamp(score)


def volume_score(volume_ratio):

    if volume_ratio is None:
        return None

    if volume_ratio >= 3:
        return 100

    if volume_ratio >= 2:
        return 90

    if volume_ratio >= 1.5:
        return 80

    if volume_ratio >= 1.2:
        return 70

    if volume_ratio >= 1:
        return 60

    if volume_ratio >= 0.7:
        return 45

    return 25


def position_score(price, support, resistance):

    if price is None:
        return None

    score = 50

    if support:

        distance = (
            (price - support) / price
        ) * 100

        if 0 <= distance <= 5:
            score += 25

        elif distance <= 10:
            score += 15

    if resistance:

        distance = (
            (resistance - price) / price
        ) * 100

        if 0 < distance < 3:
            score -= 20

        elif distance < 7:
            score -= 10

        elif distance > 12:
            score += 10

    return clamp(score)


def weighted_score(components):

    weights = {

        "money": 0.25,

        "momentum": 0.20,

        "trend": 0.20,

        "volume": 0.15,

        "position": 0.20,

    }

    numerator = 0

    denominator = 0

    for key, weight in weights.items():

        value = components.get(key)

        if value is None:
            continue

        numerator += value * weight

        denominator += weight

    if denominator == 0:
        return None

    return round(
        numerator / denominator
    )


# =========================================================
# موتور شکارچی کف
# =========================================================

def bottom_hunter(
    price,
    history,
    rsi_value,
    previous_rsi,
    volume_ratio,
    net_money,
    buyer_power,
    support,
    resistance,
    trend_direction
):

    score = 0

    reasons = []

    if support:

        distance = (
            (price - support) / price
        ) * 100

        if 0 <= distance <= 5:

            score += 20

            reasons.append("نزدیک حمایت")

        elif distance <= 10:

            score += 10

    if rsi_value is not None:

        if 35 <= rsi_value <= 55:

            score += 20

            reasons.append("RSI مناسب شکار کف")

        if (
            previous_rsi is not None
            and rsi_value > previous_rsi
        ):

            score += 10

            reasons.append("بهبود RSI")

    if net_money is not None:

        if net_money > 0:

            score += 20

            reasons.append("ورود پول حقیقی")

        else:

            score -= 10

    if buyer_power is not None:

        if buyer_power >= 2:

            score += 15

            reasons.append("قدرت بالای خریدار")

    if volume_ratio is not None:

        if volume_ratio >= 1.5:

            score += 15

            reasons.append("افزایش حجم")

    if trend_direction == "صعودی":

        score += 10

    return clamp(score), reasons


# =========================================================
# موتور شکارچی روند
# =========================================================

def trend_hunter(
    price,
    ema20,
    ema50,
    rsi_value,
    volume_ratio,
    net_money,
    buyer_power,
    supertrend_direction,
    resistance
):

    score = 0

    reasons = []

    if ema20 and price > ema20:

        score += 15

        reasons.append("قیمت بالای EMA20")

    if ema20 and ema50 and ema20 > ema50:

        score += 20

        reasons.append("EMA20 بالای EMA50")

    if supertrend_direction == "صعودی":

        score += 20

        reasons.append("سوپرترند صعودی")

    if rsi_value is not None:

        if 50 <= rsi_value <= 70:

            score += 15

            reasons.append("مومنتوم مثبت")

    if volume_ratio is not None:

        if volume_ratio >= 1.5:

            score += 10

            reasons.append("حجم تأییدکننده")

    if net_money is not None and net_money > 0:

        score += 10

        reasons.append("ورود پول حقیقی")

    if buyer_power is not None and buyer_power >= 1.5:

        score += 10

        reasons.append("قدرت خریدار")

    if resistance:

        distance = (
            (resistance - price) / price
        ) * 100

        if distance >= 5:

            score += 10

        elif distance < 2:

            score -= 15

            reasons.append("نزدیک مقاومت")

    return clamp(score), reasons


# =========================================================
# تحلیل کامل هر نماد
# =========================================================

def analyze_stock(item):

    try:

        ins_code = item["ins_code"]

        history = fetch_history(ins_code)

        if len(history) < MIN_HISTORY:

            return None

        closes = [
            x["close"]
            for x in history
        ]

        price = item["close"]

        if not closes or price <= 0:
            return None

        # هماهنگ‌سازی قیمت روز جاری با MarketWatch
        if item.get("close") is not None:

            if history[-1]["date"] is None:
                closes[-1] = price

        ema20 = ema(closes, 20)

        ema50 = ema(closes, 50)

        current_rsi = rsi(closes)

        previous_rsi = rsi(closes[:-1])

        macd_value, macd_signal, macd_hist = (
            macd(closes)
        )

        supertrend_direction, supertrend_value = (
            supertrend(history)
        )

        support, resistance, supports, resistances = (
            calculate_levels(history, price)
        )

        money = fetch_money(ins_code)

        net_money = calculate_net_money(
            money,
            price
        )

        buyer_power = calculate_buyer_power(
            money
        )

        volume_ratio = calculate_volume_ratio(
            history,
            item.get("volume")
        )

        # اندیکاتورهای مستقل
        money_component = money_score(
            net_money,
            buyer_power
        )

        momentum_component = rsi_score(
            current_rsi,
            previous_rsi
        )

        trend_component = trend_score(
            ema20,
            ema50,
            price,
            supertrend_direction
        )

        volume_component = volume_score(
            volume_ratio
        )

        position_component = position_score(
            price,
            support,
            resistance
        )

        components = {

            "money": money_component,

            "momentum": momentum_component,

            "trend": trend_component,

            "volume": volume_component,

            "position": position_component,

        }

        general_score = weighted_score(
            components
        )

        bottom_score, bottom_reasons = bottom_hunter(

            price,

            history,

            current_rsi,

            previous_rsi,

            volume_ratio,

            net_money,

            buyer_power,

            support,

            resistance,

            supertrend_direction

        )

        trend_score_value, trend_reasons = trend_hunter(

            price,

            ema20,

            ema50,

            current_rsi,

            volume_ratio,

            net_money,

            buyer_power,

            supertrend_direction,

            resistance

        )

        # انتخاب مسیر اصلی
        if bottom_score >= 65 and bottom_score >= trend_score_value:

            category = "شروع روند"

            selected_score = bottom_score

            reasons = bottom_reasons

        elif trend_score_value >= 65:

            category = "ادامه روند"

            selected_score = trend_score_value

            reasons = trend_reasons

        else:

            category = "نیازمند بررسی"

            selected_score = max(
                bottom_score,
                trend_score_value
            )

            reasons = (
                bottom_reasons
                if bottom_score >= trend_score_value
                else trend_reasons
            )

        targets = calculate_targets(
            history,
            price
        )

        stop = calculate_stop(
            history,
            price,
            supertrend_value
        )

        target1 = targets[0] if len(targets) > 0 else None

        target2 = targets[1] if len(targets) > 1 else None

        target3 = targets[2] if len(targets) > 2 else None

        upside = None

        if target1 is not None:

            upside = (
                (target1 - price) / price
            ) * 100

        risk = None

        if stop is not None:

            risk = (
                (price - stop) / price
            ) * 100

        reward_risk = None

        if (
            upside is not None
            and risk is not None
            and risk > 0
        ):

            reward_risk = upside / risk

        # کنترل کیفیت داده
        quality_items = [

            item.get("volume") is not None,

            current_rsi is not None,

            ema20 is not None,

            ema50 is not None,

            volume_ratio is not None,

            net_money is not None,

        ]

        quality = round(
            sum(quality_items) /
            len(quality_items) * 100
        )

        return {

            "symbol": item["symbol"],

            "name": item["name"],

            "price": price,

            "category": category,

            "score": selected_score,

            "general_score": general_score,

            "bottom_score": bottom_score,

            "trend_score": trend_score_value,

            "net_money": net_money,

            "buyer_power": buyer_power,

            "rsi": current_rsi,

            "previous_rsi": previous_rsi,

            "macd": macd_value,

            "macd_signal": macd_signal,

            "macd_hist": macd_hist,

            "supertrend": supertrend_direction,

            "volume_ratio": volume_ratio,

            "support": support,

            "resistance": resistance,

            "target1": target1,

            "target2": target2,

            "target3": target3,

            "stop": stop,

            "upside": upside,

            "risk": risk,

            "reward_risk": reward_risk,

            "quality": quality,

            "reasons": reasons,

            "industry": "کد صنعت: نامشخص",

        }

    except Exception as exc:

        logging.warning(
            "Analyze failed: %s | %s",
            item.get("symbol"),
            exc
        )

        return None


# =========================================================
# ارسال پیام به بله
# =========================================================

def send_bale(message):

    if not BALE_TOKEN or not BALE_CHAT_ID:

        logging.error(
            "BALE_TOKEN یا BALE_CHAT_ID تنظیم نشده است."
        )

        return False

    url = (
        "https://tapi.bale.ai/bot"
        + BALE_TOKEN
        + "/sendMessage"
    )

    # جلوگیری از رد شدن پیام‌های بلند
    chunks = []

    while len(message) > 3500:

        cut = message.rfind(
            "\n",
            0,
            3500
        )

        if cut <= 0:
            cut = 3500

        chunks.append(
            message[:cut]
        )

        message = message[cut:].strip()

    if message:
        chunks.append(message)

    success = True

    for chunk in chunks:

        try:

            response = SESSION.post(

                url,

                json={

                    "chat_id": BALE_CHAT_ID,

                    "text": chunk,

                },

                timeout=REQUEST_TIMEOUT

            )

            if response.status_code != 200:

                logging.error(
                    "Bale error: %s",
                    response.text
                )

                success = False

            time.sleep(0.5)

        except Exception as exc:

            logging.error(
                "Bale send failed: %s",
                exc
            )

            success = False

    return success


# =========================================================
# ساخت گزارش
# =========================================================

def report_line(stock, index):

    symbol = stock["symbol"]

    category = stock["category"]

    score = stock["score"]

    price = stock["price"]

    lines = [

        f"{index}. 🟢 {symbol}",

        f"امتیاز: {score}/100 | {category}",

        f"قیمت: {format_number(price)}",

        f"پول حقیقی: {format_money(stock['net_money'])}",

        f"قدرت خریدار: "
        f"{stock['buyer_power']:.2f}"
        if stock["buyer_power"] is not None
        else "قدرت خریدار: نامشخص",

        f"RSI: "
        f"{stock['rsi']:.1f}"
        if stock["rsi"] is not None
        else "RSI: نامشخص",

        f"حجم نسبت به میانگین: "
        f"{stock['volume_ratio']:.2f} برابر"
        if stock["volume_ratio"] is not None
        else "حجم نسبت به میانگین: نامشخص",

        f"سوپرترند: {stock['supertrend'] or 'نامشخص'}",

        f"حمایت: {format_number(stock['support'])}",

        f"مقاومت: {format_number(stock['resistance'])}",

        f"🎯 تارگت اول: {format_number(stock['target1'])}",

        f"🎯 تارگت دوم: {format_number(stock['target2'])}",

        f"🎯 تارگت سوم: {format_number(stock['target3'])}",

        f"🛑 حد ضرر: {format_number(stock['stop'])}",

        f"ظرفیت تا تارگت اول: {format_percent(stock['upside'])}",

        f"کیفیت داده: {stock['quality']}%",

        "دلایل انتخاب: "
        + (
            "، ".join(stock["reasons"])
            if stock["reasons"]
            else "سیگنال کافی ثبت نشده"
        ),

        "━━━━━━━━━━━━━━━━━━"

    ]

    return "\n".join(lines)


def build_report(

    market_count,

    stock_count,

    analyzed_count,

    failed_count,

    bottom_count,

    trend_count,

    review_count,

    results,

    scan_time

):

    now = datetime.now().strftime(
        "%Y/%m/%d - %H:%M"
    )

    lines = [

        "🧠 بورس‌یار | شکارچی هوشمند بازار",

        f"نسخه: {VERSION}",

        f"🕒 زمان بررسی: {now}",

        "━━━━━━━━━━━━━━━━━━",

        f"🔍 نمادهای دریافتی: {market_count}",

        f"📊 سهام انتخابی: {stock_count}",

        f"✅ تحلیل موفق: {analyzed_count}",

        f"⚠️ تحلیل ناموفق: {failed_count}",

        "━━━━━━━━━━━━━━━━━━",

        "🎯 شکارچی کف",

        f"تعداد فرصت‌ها: {bottom_count}",

        "🚀 شکارچی روند",

        f"تعداد فرصت‌ها: {trend_count}",

        f"🔎 نیازمند بررسی: {review_count}",

        "━━━━━━━━━━━━━━━━━━",

        "🏆 ۱۵ نماد برتر بازار",

        "━━━━━━━━━━━━━━━━━━"

    ]

    for index, stock in enumerate(
        results[:TOP_COUNT],
        1
    ):

        lines.append(
            report_line(stock, index)
        )

    high_score = len([

        x for x in results

        if x["score"] >= 80

    ])

    lines.extend([

        f"⭐ امتیاز بالای ۸۰: {high_score}",

        f"⏱ زمان اسکن: {scan_time:.1f} ثانیه",

        "━━━━━━━━━━━━━━━━━━",

        "📌 راهنمای وضعیت:",

        "شروع روند = احتمال آغاز حرکت اصلی",

        "ادامه روند = روند صعودی تأییدشده",

        "نیازمند بررسی = سیگنال‌ها هنوز کافی نیستند",

        "نامشخص = داده معتبر در دسترس نیست",

        "━━━━━━━━━━━━━━━━━━",

        "⚠️ این گزارش غربالگری هوشمند است؛ "

        "پیش از معامله، وضعیت تابلو و نقدشوندگی بررسی شود.",

        "بورس‌یار | تحلیل داده‌محور بازار سرمایه"

    ])

    return "\n".join(lines)


# =========================================================
# اجرای اصلی
# =========================================================

def main():

    start_time = time.time()

    logging.info(
        "BOURSEYAR V%s STARTED",
        VERSION
    )

    market = fetch_market()

    if not market:

        send_bale(
            "❌ خطا در دریافت اطلاعات بازار TSETMC"
        )

        return

    market_count = len(market)

    stocks = [

        item for item in market

        if is_stock(item)

    ]

    logging.info(
        "Market: %s | Stocks: %s",
        market_count,
        len(stocks)
    )

    results = []

    failed_count = 0

    with ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futures = {

            executor.submit(
                analyze_stock,
                item
            ): item

            for item in stocks

        }

        for future in as_completed(futures):

            try:

                result = future.result()

                if result is not None:

                    results.append(result)

                else:

                    failed_count += 1

            except Exception:

                failed_count += 1

    # مرتب‌سازی بر اساس امتیاز مسیر انتخاب‌شده
    results.sort(

        key=lambda x: (

            x["score"],

            x["quality"],

            x["general_score"] or 0

        ),

        reverse=True

    )

    bottom_count = len([

        x for x in results

        if x["category"] == "شروع روند"

    ])

    trend_count = len([

        x for x in results

        if x["category"] == "ادامه روند"

    ])

    review_count = len([

        x for x in results

        if x["category"] == "نیازمند بررسی"

    ])

    scan_time = time.time() - start_time

    report = build_report(

        market_count,

        len(stocks),

        len(results),

        failed_count,

        bottom_count,

        trend_count,

        review_count,

        results,

        scan_time

    )

    send_bale(report)

    logging.info(
        "SCAN FINISHED IN %.1f SECONDS",
        scan_time
    )


if __name__ == "__main__":

    main()
