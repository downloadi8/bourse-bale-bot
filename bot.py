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
# BOURSEYAR SMART HUNTER - VERSION 5.8
# اصلاح خطاها، تاریخ شمسی، RSI، حدضرر، تارگت و گزارش خطا
# =====================================================

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()

BASE_URL = "https://cdn.tsetmc.com/api"
MARKET_URL = BASE_URL + "/ClosingPrice/GetMarketWatch"
HISTORY_URL = BASE_URL + "/ClosingPrice/GetClosingPriceDailyList/{}/0"
MONEY_URL = BASE_URL + "/ClientType/GetClientType/{}/1/0"

MAX_WORKERS = 10
MIN_HISTORY = 60
MIN_SCORE = 55
STRONG_SCORE = 80
MAX_SCAN_SYMBOLS = 800

ALLOWED_FLOWS = {1, 2, 4}
MAX_STOP_LOSS_PCT = 5.0
MIN_STOP_LOSS_PCT = 0.8
MIN_RISK_REWARD = 2.0
MAX_RSI_FOR_ENTRY = 70.0

thread_local = local()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/"
}


# =====================================================
# DATE: GREGORIAN TO JALALI
# =====================================================

def gregorian_to_jalali(gy, gm, gd):
    g_days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    j_days_in_month = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]

    gy2 = gy - 1600
    gm2 = gm - 1
    gd2 = gd - 1

    g_day_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    for i in range(gm2):
        g_day_no += g_days_in_month[i]
    if gm > 2 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        g_day_no += 1
    g_day_no += gd2

    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053

    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461

    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365

    if j_day_no < 186:
        jm = 1 + j_day_no // 31
        jd = 1 + j_day_no % 31
    else:
        jm = 7 + (j_day_no - 186) // 30
        jd = 1 + (j_day_no - 186) % 30

    return jy, jm, jd


WEEKDAYS_FA = [
    "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه",
    "جمعه", "شنبه", "یکشنبه"
]


def persian_datetime(dt):
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    weekday = WEEKDAYS_FA[dt.weekday()]
    return f"{weekday} {jd:02d} {jalali_month(jm)} {jy} - ساعت {dt:%H:%M}"


def jalali_month(month):
    months = [
        "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
        "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"
    ]
    return months[month - 1]


# =====================================================
# HTTP / UTILITIES
# =====================================================

def get_session():
    if not hasattr(thread_local, "session"):
        thread_local.session = requests.Session()
        thread_local.session.headers.update(HEADERS)
    return thread_local.session


def get_json(url, params=None, retries=3, timeout=30):
    last_error = None
    for attempt in range(retries):
        try:
            response = get_session().get(url, params=params, timeout=timeout)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Invalid JSON structure")
            return data
        except Exception as exc:
            last_error = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(str(last_error))


def num(value):
    try:
        if value is None:
            return 0.0
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        return float(value)
    except (ValueError, TypeError):
        return 0.0


def get_value(data, keys):
    if not isinstance(data, dict):
        return 0.0
    for key in keys:
        value = data.get(key)
        if value is not None:
            try:
                return float(str(value).replace(",", "").strip())
            except (ValueError, TypeError):
                continue
    return 0.0


def get_positive_value(data, keys):
    if not isinstance(data, dict):
        return 0.0
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        try:
            result = float(str(value).replace(",", "").strip())
            if result > 0:
                return result
        except (ValueError, TypeError):
            continue
    return 0.0


def get_text(data, keys):
    if not isinstance(data, dict):
        return ""
    for key in keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def clamp(value, minimum=0, maximum=100):
    return max(minimum, min(maximum, value))


def percent(a, b):
    return ((a - b) / b) * 100 if b else 0.0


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

    url = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    chunks = []
    while len(message) > 3500:
        position = message.rfind("\n", 0, 3500)
        if position <= 0:
            position = 3500
        chunks.append(message[:position])
        message = message[position:]
    if message:
        chunks.append(message)

    success = True
    for chunk in chunks:
        try:
            response = requests.post(
                url,
                json={"chat_id": BALE_CHAT_ID, "text": chunk},
                timeout=25
            )
            response.raise_for_status()
            result = response.json()
            if not result.get("ok", False):
                logging.error("BALE ERROR: %s", result)
                success = False
        except Exception as exc:
            logging.error("BALE ERROR: %s", str(exc))
            success = False
        time.sleep(0.4)
    return success


# =====================================================
# MARKET WATCH / STOCK FILTER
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
        params.append((f"paperTypes[{i}]", str(i + 1)))
    return params


def fetch_market():
    all_rows = []
    try:
        data = get_json(MARKET_URL, params=market_params(0), retries=3, timeout=40)
        all_rows.extend(extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"]))
    except Exception as exc:
        logging.warning("Market 0 error: %s", str(exc))

    if not all_rows:
        for flow in (1, 2, 4):
            try:
                data = get_json(MARKET_URL, params=market_params(flow), retries=2, timeout=40)
                rows = extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"])
                for source_row in rows:
                    if isinstance(source_row, dict):
                        row = dict(source_row)
                        if get_value(row, ["flow", "Flow"]) not in ALLOWED_FLOWS:
                            row["_requested_flow"] = flow
                        all_rows.append(row)
            except Exception as exc:
                logging.warning("Market %s error: %s", flow, str(exc))

    unique = {}
    for row in all_rows:
        if not isinstance(row, dict):
            continue
        code = get_text(row, ["insCode", "inscode"])
        if code and code not in unique:
            unique[code] = row
    return list(unique.values())


EXCLUDED_WORDS = [
    "صندوق", "ETF", "اختیار", "اوراق", "مرابحه", "اجاره", "اسناد",
    "تسهیلات", "گواهی سپرده", "حق تقدم", "ح .", "ح-", "آتی",
    "کالا", "انرژی", "شاخص", "سپرده", "مشارکت", "صکوک", "خزانه",
    "سلف", "تسه"
]


def is_excluded_instrument(symbol, name):
    text = (str(symbol) + " " + str(name)).strip().lower()
    return any(word.lower() in text for word in EXCLUDED_WORDS)


def get_flow(item):
    flow = get_value(item, ["flow", "Flow"])
    if flow in ALLOWED_FLOWS:
        return int(flow)
    requested = get_value(item, ["_requested_flow"])
    if requested in ALLOWED_FLOWS:
        return int(requested)
    return 0


def filter_stocks(market):
    stocks = []
    for item in market:
        if not isinstance(item, dict):
            continue

        symbol = get_text(item, ["lVal18AFC", "lva", "symbol", "ticker"])
        name = get_text(item, ["lVal30", "name"])
        ins_code = get_text(item, ["insCode", "inscode"])
        if not symbol or not ins_code:
            continue

        flow = get_flow(item)
        if flow not in ALLOWED_FLOWS or is_excluded_instrument(symbol, name):
            continue

        price = get_positive_value(
            item, ["pDrCotVal", "pClosing", "iClose", "yClose", "pl", "pdv", "pc"]
        )
        if price <= 0:
            continue

        volume = get_value(item, ["qTotTran5J", "tvol", "volume"])
        qtc = get_value(item, ["qTotCap", "qtc"])
        # کد صنعت خام حفظ می‌شود؛ نگاشت ناقص نباید نام صنعت اشتباه تولید کند.
        industry_code = get_text(item, ["cGrValCot", "cgrValCot", "csv", "cs"])

        stocks.append({
            "symbol": symbol,
            "name": name,
            "insCode": ins_code,
            "price": price,
            "volume": volume,
            "flow": flow,
            "industry_code": industry_code,
            "industry": "نیازمند تطبیق کد صنعت",
            "qtc": qtc
        })
    return stocks


# =====================================================
# HISTORY / MONEY
# =====================================================

class AnalysisSkip(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def fetch_history(ins_code):
    data = get_json(HISTORY_URL.format(ins_code), retries=2, timeout=25)
    history = extract_list(data, ["closingPriceDaily", "closingPriceDailyList"])
    if not history:
        raise AnalysisSkip("no_history")
    return sorted(history, key=lambda row: num(row.get("dEven", 0)))


def fetch_money(ins_code):
    try:
        data = get_json(MONEY_URL.format(ins_code), retries=2, timeout=20)
        result = data.get("clientType")
        if isinstance(result, list):
            return result[-1] if result else {}
        if isinstance(result, dict):
            return result
    except Exception as exc:
        logging.warning("Money API unavailable for %s: %s", ins_code, exc)
    return {}


def analyze_money(data, price):
    result = {
        "score": 0, "net_money": 0.0, "power": 0.0,
        "valid": False, "status": "اطلاعات نامعتبر"
    }
    if not isinstance(data, dict):
        return result

    buy_volume = get_value(data, ["buy_I_Volume", "Buy_I_Volume"])
    sell_volume = get_value(data, ["sell_I_Volume", "Sell_I_Volume"])
    buy_count = get_value(data, ["buy_CountI", "buy_I_Count", "Buy_CountI"])
    sell_count = get_value(data, ["sell_CountI", "sell_I_Count", "Sell_CountI"])
    if buy_volume <= 0 or sell_volume <= 0 or buy_count <= 0 or sell_count <= 0:
        return result

    buy_value = get_value(data, ["buy_I_Value", "Buy_I_Value"])
    sell_value = get_value(data, ["sell_I_Value", "Sell_I_Value"])
    net_money = (
        buy_value - sell_value
        if buy_value > 0 and sell_value > 0
        else (buy_volume - sell_volume) * price
    )
    avg_buy = buy_volume / buy_count
    avg_sell = sell_volume / sell_count
    power = avg_buy / avg_sell if avg_sell else 0.0

    score = 0
    if net_money > 0:
        score += 12
    elif net_money < 0:
        score -= 5

    if power >= 2:
        score += 12
    elif power >= 1.5:
        score += 8
    elif power >= 1:
        score += 3

    result.update({
        "score": score,
        "net_money": net_money,
        "power": power,
        "valid": True,
        "status": "ورود پول" if net_money > 0 else "خروج پول" if net_money < 0 else "متعادل"
    })
    return result


# =====================================================
# INDICATORS
# =====================================================

def ema(values, period):
    if len(values) < period:
        return []
    multiplier = 2 / (period + 1)
    result = [sum(values[:period]) / period]
    for value in values[period:]:
        result.append(value * multiplier + result[-1] * (1 - multiplier))
    return result


def calculate_rsi(values, period=14):
    if len(values) < period + 1:
        return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(change, 0) for change in changes]
    losses = [abs(min(change, 0)) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calculate_macd(values):
    fast = ema(values, 12)
    slow = ema(values, 26)
    if not fast or not slow:
        return None
    aligned = slow[-len(fast):]
    macd_line = [a - b for a, b in zip(fast, aligned)]
    signal = ema(macd_line, 9)
    if not signal:
        return None
    return macd_line[-1], signal[-1], macd_line[-1] - signal[-1]


def calculate_atr(highs, lows, closes, period=14):
    if len(closes) < period + 1 or not (len(highs) == len(lows) == len(closes)):
        return []
    true_ranges = []
    for i in range(1, len(closes)):
        true_ranges.append(max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        ))
    if len(true_ranges) < period:
        return []
    result = [sum(true_ranges[:period]) / period]
    for value in true_ranges[period:]:
        result.append((result[-1] * (period - 1) + value) / period)
    return result


def calculate_supertrend(highs, lows, closes, period=10, multiplier=3):
    atr_values = calculate_atr(highs, lows, closes, period)
    if len(atr_values) < 2:
        return None

    offset = len(closes) - len(atr_values)
    upper, lower, trends = [], [], []

    for i, current_atr in enumerate(atr_values):
        index = offset + i
        middle = (highs[index] + lows[index]) / 2
        basic_upper = middle + multiplier * current_atr
        basic_lower = middle - multiplier * current_atr

        if i == 0:
            upper.append(basic_upper)
            lower.append(basic_lower)
            trends.append(1 if closes[index] >= middle else -1)
            continue

        prev_close = closes[index - 1]
        final_upper = min(basic_upper, upper[-1]) if prev_close <= upper[-1] else basic_upper
        final_lower = max(basic_lower, lower[-1]) if prev_close >= lower[-1] else basic_lower

        if trends[-1] == 1:
            current_trend = -1 if closes[index] < final_lower else 1
        else:
            current_trend = 1 if closes[index] > final_upper else -1

        upper.append(final_upper)
        lower.append(final_lower)
        trends.append(current_trend)

    return {
        "trend": trends[-1],
        "previous": trends[-2],
        "line": lower[-1] if trends[-1] == 1 else upper[-1],
        "atr": atr_values[-1]
    }


def analyze_momentum(closes):
    rsi = calculate_rsi(closes)
    macd_values = calculate_macd(closes)
    previous_rsi = calculate_rsi(closes[:-1])
    if rsi is None or previous_rsi is None or macd_values is None:
        raise AnalysisSkip("insufficient_indicators")

    macd, signal, histogram = macd_values
    score = 0

    # RSI بالای 70 امتیاز مثبت نمی‌گیرد و مانع ورود عادی می‌شود.
    if 50 <= rsi <= 60:
        score += 12
    elif 45 <= rsi < 50:
        score += 6
    elif 60 < rsi <= 65:
        score += 10
    elif 65 < rsi <= 68:
        score += 4
    elif 68 < rsi <= 70:
        score -= 5
    elif 70 < rsi <= 75:
        score -= 18
    elif rsi > 75:
        score -= 25
    else:
        score -= 3

    if rsi > previous_rsi and rsi <= 70:
        score += 3
    if macd > signal:
        score += 6
    if histogram > 0:
        score += 2

    return {
        "score": score,
        "rsi": rsi,
        "macd": macd,
        "signal": signal,
        "histogram": histogram
    }


def analyze_structure(closes, highs, lows, volumes):
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    if not ema20 or not ema50 or len(volumes) < 21:
        raise AnalysisSkip("insufficient_indicators")

    previous_volumes = [v for v in volumes[-21:-1] if v > 0]
    avg_volume = mean(previous_volumes) if len(previous_volumes) >= 10 else 0
    volume_ratio = volumes[-1] / avg_volume if avg_volume > 0 else 0

    high20 = max(highs[-21:-1])
    low20 = min(lows[-21:-1])
    high50 = max(highs[-51:-1])
    current = closes[-1]

    return {
        "ema20": ema20[-1],
        "ema50": ema50[-1],
        "volume_ratio": volume_ratio,
        "avg_volume": avg_volume,
        "high20": high20,
        "high50": high50,
        "low20": low20,
        "distance": percent(current, high20),
        "bullish": current > ema20[-1] and ema20[-1] > ema50[-1]
    }


# =====================================================
# SCORING
# =====================================================

def start_score(money, momentum, supertrend, structure):
    score = money["score"] + momentum["score"]
    if supertrend["trend"] == 1:
        score += 15

    distance = structure["distance"]
    if -8 <= distance <= 0:
        score += 10
    elif 0 < distance <= 2:
        score += 6
    elif -15 <= distance < -8:
        score += 5

    # حجم کمتر از میانگین امتیاز مثبت نمی‌گیرد.
    volume = structure["volume_ratio"]
    if volume >= 2:
        score += 10
    elif volume >= 1.5:
        score += 7
    elif volume >= 1:
        score += 3
    elif volume > 0:
        score -= 5
    else:
        score -= 3

    return int(clamp(score, 0, 99))


def trend_score(money, momentum, supertrend, structure):
    score = money["score"] + momentum["score"]
    if supertrend["trend"] == 1:
        score += 20
    if structure["bullish"]:
        score += 10

    volume = structure["volume_ratio"]
    if volume >= 1.5:
        score += 8
    elif volume >= 1:
        score += 3
    elif volume > 0:
        score -= 5
    else:
        score -= 3

    return int(clamp(score, 0, 99))


# =====================================================
# PIVOTS / ENTRY / STOP / TARGET
# =====================================================

def find_pivots(values, radius=3, mode="high"):
    pivots = []
    if len(values) < (radius * 2 + 1):
        return pivots
    for i in range(radius, len(values) - radius):
        window = values[i - radius:i + radius + 1]
        if mode == "high" and values[i] == max(window):
            pivots.append((i, values[i]))
        elif mode == "low" and values[i] == min(window):
            pivots.append((i, values[i]))
    return pivots


def calculate_trade_levels(highs, lows, closes, supertrend):
    entry = closes[-1]
    atr_value = supertrend["atr"]
    if entry <= 0 or atr_value <= 0:
        return {"valid": False, "reason": "ATR یا قیمت معتبر نیست"}

    # حدضرر با ATR و حمایت‌های معتبر؛ حداکثر فاصله ۵ درصد.
    max_risk_price = entry * (MAX_STOP_LOSS_PCT / 100)
    min_risk_price = entry * (MIN_STOP_LOSS_PCT / 100)
    atr_stop = entry - (1.5 * atr_value)

    recent_lows = lows[-60:]
    low_pivots = find_pivots(recent_lows, 3, "low")
    supports = [value for _, value in low_pivots if 0 < value < entry]
    if 0 < supertrend["line"] < entry:
        supports.append(supertrend["line"])

    valid_supports = [
        value for value in supports
        if min_risk_price <= entry - value <= max_risk_price
    ]

    atr_valid = min_risk_price <= entry - atr_stop <= max_risk_price
    stop_candidates = valid_supports[:]
    if atr_valid:
        stop_candidates.append(atr_stop)

    if not stop_candidates:
        return {"valid": False, "reason": "حدضرر معتبر در فاصله مجاز پیدا نشد"}

    stop = max(stop_candidates)
    risk = entry - stop
    risk_pct = (risk / entry) * 100
    if risk <= 0 or risk_pct > MAX_STOP_LOSS_PCT or risk_pct < MIN_STOP_LOSS_PCT:
        return {"valid": False, "reason": "ریسک حدضرر خارج از محدوده مجاز است"}

    # هدف فقط از مقاومت واقعی استخراج می‌شود؛ هدف درصدی جایگزین نداریم.
    recent_highs = highs[-60:]
    high_pivots = find_pivots(recent_highs, 3, "high")
    resistances = [value for _, value in high_pivots if value > entry * 1.005]

    high20 = max(highs[-21:-1]) if len(highs) >= 21 else 0
    high50 = max(highs[-51:-1]) if len(highs) >= 51 else 0
    if high20 > entry * 1.005:
        resistances.append(high20)
    if high50 > entry * 1.005:
        resistances.append(high50)

    # حذف مقاومت‌های تکراری/بسیار نزدیک
    unique_resistances = []
    for level in sorted(resistances):
        if not unique_resistances or abs(level - unique_resistances[-1]) / level > 0.003:
            unique_resistances.append(level)

    targets = [level for level in unique_resistances if (level - entry) / risk >= MIN_RISK_REWARD]
    if not targets:
        return {
            "valid": False,
            "reason": "مقاومت معتبر با نسبت سود به زیان حداقل ۱ به ۲ وجود ندارد",
            "stop": stop,
            "risk_pct": risk_pct
        }

    target = min(targets)
    reward_pct = (target - entry) / entry * 100
    rr = (target - entry) / risk

    return {
        "valid": True,
        "entry": entry,
        "target": target,
        "stop": stop,
        "risk_pct": risk_pct,
        "reward_pct": reward_pct,
        "risk_reward": rr
    }


def classify(start, trend, supertrend, structure, momentum):
    if momentum["rsi"] > MAX_RSI_FOR_ENTRY:
        return "اشباع خرید - بدون ورود عادی"
    if trend >= 65 and supertrend["trend"] == 1 and structure["bullish"]:
        return "ادامه روند صعودی"
    if start >= 65 and supertrend["trend"] == 1:
        return "شروع روند صعودی"
    if start >= 55 and supertrend["trend"] == -1:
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

    try:
        history = fetch_history(ins_code)
    except AnalysisSkip:
        raise
    except Exception as exc:
        raise AnalysisSkip("api_error") from exc

    if len(history) < MIN_HISTORY:
        raise AnalysisSkip("no_history")

    closes, highs, lows, volumes = [], [], [], []
    for row in history:
        close = get_positive_value(row, ["pClosing", "pDrCotVal", "iClose", "yClose"])
        high = get_positive_value(row, ["priceMax", "pMax", "pClosing"])
        low = get_positive_value(row, ["priceMin", "pMin", "pClosing"])
        volume = get_value(row, ["qTotTran5J", "tvol"])
        if close <= 0 or high <= 0 or low <= 0 or high < low:
            continue
        closes.append(close)
        highs.append(max(high, close))
        lows.append(min(low, close))
        volumes.append(max(volume, 0))

    if len(closes) < MIN_HISTORY:
        raise AnalysisSkip("invalid_ohlc")

    tehran_now = datetime.now(ZoneInfo("Asia/Tehran"))
    today = int(tehran_now.strftime("%Y%m%d"))
    last_valid_date = 0
    for row in history:
        date_value = int(num(row.get("dEven", 0)))
        if date_value:
            last_valid_date = max(last_valid_date, date_value)

    if last_valid_date == today:
        closes[-1] = current_price
        highs[-1] = max(highs[-1], current_price)
        lows[-1] = min(lows[-1], current_price)
        if stock["volume"] > 0:
            volumes[-1] = stock["volume"]
    else:
        closes.append(current_price)
        highs.append(current_price)
        lows.append(current_price)
        volumes.append(stock["volume"] if stock["volume"] > 0 else 0)

    if len(closes) < MIN_HISTORY + 1:
        raise AnalysisSkip("insufficient_indicators")

    money = analyze_money(fetch_money(ins_code), current_price)
    momentum = analyze_momentum(closes)
    supertrend_data = calculate_supertrend(highs, lows, closes)
    if not supertrend_data:
        raise AnalysisSkip("insufficient_indicators")

    supertrend = {
        "trend": supertrend_data["trend"],
        "previous": supertrend_data["previous"],
        "line": supertrend_data["line"],
        "atr": supertrend_data["atr"]
    }
    structure = analyze_structure(closes, highs, lows, volumes)

    start = start_score(money, momentum, supertrend, structure)
    trend = trend_score(money, momentum, supertrend, structure)
    final_score = max(start, trend)
    opportunity = classify(start, trend, supertrend, structure, momentum)

    trade = calculate_trade_levels(highs, lows, closes, supertrend)
    entry_allowed = (
        trade.get("valid", False)
        and momentum["rsi"] <= MAX_RSI_FOR_ENTRY
        and supertrend["trend"] == 1
        and structure["bullish"]
        and structure["volume_ratio"] >= 1.0
        and final_score >= MIN_SCORE
    )

    return {
        "symbol": symbol,
        "industry": stock["industry"],
        "price": current_price,
        "score": final_score,
        "start": start,
        "trend": trend,
        "opportunity": opportunity,
        "money": money,
        "momentum": momentum,
        "supertrend": supertrend,
        "structure": structure,
        "trade": trade,
        "entry_allowed": entry_allowed
    }


# =====================================================
# MAIN / REPORT
# =====================================================

def main():
    start_time = time.time()
    now_dt = datetime.now(ZoneInfo("Asia/Tehran"))
    now_text = persian_datetime(now_dt)
    logging.info("BOURSEYAR START: %s", now_text)

    try:
        market = fetch_market()
    except Exception as exc:
        send_bale("❌ خطای دریافت اطلاعات بازار TSETMC\n\n" + str(exc))
        raise

    if not market:
        send_bale("❌ پاسخ بازار TSETMC خالی است.")
        raise RuntimeError("Empty MarketWatch")

    stocks = filter_stocks(market)
    stocks.sort(key=lambda stock: stock.get("qtc", 0), reverse=True)
    total_eligible = len(stocks)
    stocks = stocks[:MAX_SCAN_SYMBOLS]

    if not stocks:
        send_bale("⚠️ هیچ سهمی از فیلتر عبور نکرد.")
        raise RuntimeError("No stocks passed filter")

    results = []
    failed_reasons = {
        "no_history": 0,
        "invalid_ohlc": 0,
        "insufficient_indicators": 0,
        "api_error": 0,
        "calculation_error": 0
    }

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(analyze_symbol, stock): stock for stock in stocks}
        for future in concurrent.futures.as_completed(futures):
            stock = futures[future]
            try:
                result = future.result()
                results.append(result)
            except AnalysisSkip as exc:
                failed_reasons[exc.reason if exc.reason in failed_reasons else "calculation_error"] += 1
                logging.warning("SKIP %s: %s", stock["symbol"], exc.reason)
            except Exception:
                failed_reasons["calculation_error"] += 1
                logging.exception("ANALYSIS ERROR %s", stock["symbol"])

    errors = sum(failed_reasons.values())
    results.sort(key=lambda item: item["score"], reverse=True)

    early = [item for item in results if item["opportunity"] == "شروع روند صعودی"]
    continuation = [item for item in results if item["opportunity"] == "ادامه روند صعودی"]
    watching = [
        item for item in results
        if item["opportunity"] not in ["شروع روند صعودی", "ادامه روند صعودی"]
    ]
    strong = [item for item in results if item["score"] >= STRONG_SCORE]
    valid_entries = [item for item in results if item["entry_allowed"]]

    elapsed = round(time.time() - start_time, 1)

    msg = (
        "🧠 بورس‌یار | شکار هوشمند سهام\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 زمان اسکن: {now_text}\n\n"
        f"🔍 نمادهای دریافتی: {len(market)}\n"
        f"📊 سهام واجد شرایط: {total_eligible}\n"
        f"🔎 سهام بررسی‌شده: {len(stocks)}\n"
        f"✅ تحلیل موفق: {len(results)}\n"
        f"⚠️ تحلیل ناموفق: {errors}\n"
        f"   ↳ تاریخچه ناکافی: {failed_reasons['no_history']}\n"
        f"   ↳ داده OHLC نامعتبر: {failed_reasons['invalid_ohlc']}\n"
        f"   ↳ داده اندیکاتور ناکافی: {failed_reasons['insufficient_indicators']}\n"
        f"   ↳ خطای شبکه/API: {failed_reasons['api_error']}\n"
        f"   ↳ خطای محاسباتی: {failed_reasons['calculation_error']}\n\n"
        "🎯 نتایج شکار:\n"
        f"🟢 شروع روند: {len(early)}\n"
        f"🚀 ادامه روند: {len(continuation)}\n"
        f"👀 نیازمند بررسی: {len(watching)}\n"
        f"🏆 امتیاز بالای ۸۰: {len(strong)}\n"
        f"🟩 دارای شرایط ورود: {len(valid_entries)}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    selected = [item for item in results if item["score"] >= MIN_SCORE][:15]
    if selected:
        msg += "🏆 رتبه‌بندی فرصت‌ها:\n\n"
        for rank, item in enumerate(selected, 1):
            money = item["money"]
            structure = item["structure"]
            momentum = item["momentum"]
            trade = item["trade"]

            if item["entry_allowed"]:
                entry_status = "✅ شرایط ورود برقرار است"
            elif momentum["rsi"] > MAX_RSI_FOR_ENTRY:
                entry_status = "⛔ اشباع خرید؛ ورود ممنوع"
            else:
                reason = trade.get("reason", "شرایط ورود کامل نیست")
                entry_status = f"👀 بدون سیگنال ورود: {reason}"

            msg += (
                f"🔹 رتبه {rank}: {item['symbol']}\n"
                f"🏭 گروه صنعت: {item['industry']}\n"
                f"⭐ امتیاز تحلیلی: {item['score']}/99\n"
                f"🎯 وضعیت: {item['opportunity']}\n"
                f"💵 قیمت فعلی: {item['price']:,.0f}\n"
                f"📊 RSI: {momentum['rsi']:.1f}\n"
                f"🔥 سوپرترند: {'صعودی' if item['supertrend']['trend'] == 1 else 'نزولی'}\n"
                f"📊 نسبت حجم: {structure['volume_ratio']:.2f}\n"
                f"💸 وضعیت پول حقیقی: {money['status']}\n"
                f"💰 خالص پول حقیقی: {money['net_money']/1e10:,.2f} میلیارد تومان\n"
                f"⚖️ قدرت خریدار: {money['power']:.2f}\n"
                f"📍 فاصله تا سقف ۲۰ روزه: {structure['distance']:.2f}%\n"
                f"🚦 وضعیت معامله: {entry_status}\n"
            )

            if item["entry_allowed"]:
                msg += (
                    f"🟢 نقطه ورود: {trade['entry']:,.0f}\n"
                    f"🎯 حد سود: {trade['target']:,.0f} (+{trade['reward_pct']:.2f}%)\n"
                    f"🛑 حد ضرر: {trade['stop']:,.0f} (-{trade['risk_pct']:.2f}%)\n"
                    f"⚖️ نسبت سود به زیان: {trade['risk_reward']:.2f}\n"
                )
            elif trade.get("stop") and trade.get("risk_pct"):
                msg += f"ℹ️ فاصله حدضرر محاسباتی: {trade['risk_pct']:.2f}%\n"

            if not money["valid"]:
                msg += "⚠️ داده پول حقیقی در امتیاز این نماد لحاظ نشده است.\n"
            msg += "━━━━━━━━━━━━━━━━━━\n"
    else:
        msg += "🔍 هیچ سهمی به حداقل امتیاز تحلیلی نرسید.\n"

    msg += (
        "\n📌 قواعد کنترل ریسک:\n"
        f"• RSI بالای {MAX_RSI_FOR_ENTRY:.0f}: عدم صدور ورود عادی\n"
        f"• حداکثر حدضرر: {MAX_STOP_LOSS_PCT:.1f}%\n"
        f"• حداقل نسبت سود به زیان: ۱ به {MIN_RISK_REWARD:.0f}\n"
        "• هدف فقط از مقاومت معتبر؛ بدون تارگت ساختگی\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"⏱ زمان اسکن: {elapsed} ثانیه\n"
        "🧠 BourseYar Smart Hunter V5.8"
    )

    logging.info("SCAN FINISHED | success=%s | errors=%s", len(results), errors)
    if not send_bale(msg):
        raise RuntimeError("BALE SEND FAILED")


if __name__ == "__main__":
    main()
