# -*- coding: utf-8 -*-
import os
import sys
import time
import logging
import requests
import json
import concurrent.futures
import pandas as pd
import numpy as np

from datetime import datetime
from zoneinfo import ZoneInfo
from threading import local
from statistics import mean

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# =====================================================
# BOURSEYAR SMART HUNTER - VERSION 9.0 (Pullback & Rial)
# =====================================================

BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()

BASE_URL = "https://cdn.tsetmc.com/api"
MARKET_URL = BASE_URL + "/ClosingPrice/GetMarketWatch"
HISTORY_URL = BASE_URL + "/ClosingPrice/GetClosingPriceDailyList/{}/0"
MONEY_URL = BASE_URL + "/ClientType/GetClientType/{}/1/0"
DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"

MAX_WORKERS = 10
MIN_HISTORY = 60
MAX_SCAN_SYMBOLS = 800

# استراتژی‌ها
ALLOWED_FLOWS = {1, 2, 4}
MIN_TRADE_VALUE_RIAL = 1_000_000_000 # حداقل ۱۰۰ میلیون تومان (۱ میلیارد ریال)
MAX_STOP_LOSS_PCT = 6.0
MIN_RISK_REWARD = 2.0

thread_local = local()

SECTOR_MAP = {
    56: "رایانه", 43: "فرآورده‌های نفتی", 57: "دارو", 31: "املاک",
    60: "منابع طبیعی", 17: "کشاورزی", 23: "فرآورده‌های نفتی", 44: "تجهیزات",
    54: "حمل و نقل", 1: "زراعت", 72: "سایر", 34: "خودرو",
    27: "فلزات اساسی", 47: "بانک‌ها", 18: "شیمیایی", 39: "سیمان",
    48: "بیمه", 61: "قند و شکر", 70: "انبارداری", 32: "انبوه‌سازی",
    40: "استخراج فلزات", 51: "لاستیک", 59: "منسوجات",
    66: "چاپ", 67: "نیروگاهی", 68: "سرمایه‌گذاری", 71: "بورس",
    14: "استخراج فلزات", 19: "شیشه", 22: "چندرسته‌ای", 26: "کاشی",
    28: "سیمان", 29: "دارو", 30: "شیمیایی", 36: "لاستیک", 38: "پتروشیمی",
    45: "خودرو", 46: "ماشین‌آلات", 50: "لوازم خانگی", 53: "غذایی", 
    55: "منسوجات", 62: "کاغذ"
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/"
}

# =====================================================
# DATE
# =====================================================
def gregorian_to_jalali(gy, gm, gd):
    g_days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gy2, gm2, gd2 = gy - 1600, gm - 1, gd - 1
    g_day_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    for i in range(gm2): g_day_no += g_days_in_month[i]
    if gm > 2 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0): g_day_no += 1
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

WEEKDAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
def persian_datetime(dt):
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{WEEKDAYS_FA[dt.weekday()]} {jd:02d} {['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'][jm - 1]} {jy} - ساعت {dt:%H:%M}"

# =====================================================
# DEEPSEEK AI
# =====================================================
def ask_deepseek(prompt_text):
    if not DEEPSEEK_API_KEY: return ""
    headers = {"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "تو یک تحلیل‌گر حرفه‌ای بورس ایران هستی. پاسخ‌ها را کوتاه، دقیق و به فارسی بده."},
            {"role": "user", "content": prompt_text}
        ],
        "temperature": 0.3,
        "max_tokens": 300
    }
    try:
        response = requests.post(DEEPSEEK_URL, headers=headers, json=payload, timeout=45)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        logging.error(f"DeepSeek Error: {e}")
        return ""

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
            if not isinstance(data, dict): raise ValueError("Invalid JSON structure")
            return data
        except Exception as exc:
            last_error = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(str(last_error))

def num(value):
    try:
        if value is None: return 0.0
        if isinstance(value, str): value = value.replace(",", "").strip()
        return float(value)
    except (ValueError, TypeError): return 0.0

def get_value(data, keys):
    if not isinstance(data, dict): return 0.0
    for key in keys:
        value = data.get(key)
        if value is not None:
            try: return float(str(value).replace(",", "").strip())
            except (ValueError, TypeError): continue
    return 0.0

def get_positive_value(data, keys):
    if not isinstance(data, dict): return 0.0
    for key in keys:
        value = data.get(key)
        if value is None: continue
        try:
            result = float(str(value).replace(",", "").strip())
            if result > 0: return result
        except (ValueError, TypeError): continue
    return 0.0

def get_text(data, keys):
    if not isinstance(data, dict): return ""
    for key in keys:
        value = data.get(key)
        if value is not None and str(value).strip(): return str(value).strip()
    return ""

def clamp(value, minimum=0, maximum=100): return max(minimum, min(maximum, value))
def percent(a, b): return ((a - b) / b) * 100 if b else 0.0
def extract_list(data, keys):
    for key in keys:
        value = data.get(key)
        if isinstance(value, list): return value
        if isinstance(value, dict): return [value]
    return []

# =====================================================
# BALE
# =====================================================
def send_bale(message):
    if not BALE_TOKEN or not BALE_CHAT_ID: return False
    url = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    chunks = []
    while len(message) > 3500:
        position = message.rfind("\n", 0, 3500)
        if position <= 0: position = 3500
        chunks.append(message[:position])
        message = message[position:]
    if message: chunks.append(message)

    for chunk in chunks:
        try:
            requests.post(url, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=25)
        except Exception:
            pass
        time.sleep(0.4)
    return True

# =====================================================
# MARKET WATCH / STOCK FILTER
# =====================================================
def market_params(market=0):
    params = [("market", str(market)), ("industrialGroup", ""), ("showTraded", "false"), ("withBestLimits", "false"), ("hEven", "0"), ("RefID", "0")]
    for i in range(9): params.append((f"paperTypes[{i}]", str(i + 1)))
    return params

def fetch_market():
    all_rows = []
    try:
        data = get_json(MARKET_URL, params=market_params(0), retries=3, timeout=40)
        all_rows.extend(extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"]))
    except Exception as exc: logging.warning("Market 0 error: %s", str(exc))

    if not all_rows:
        for flow in (1, 2, 4):
            try:
                data = get_json(MARKET_URL, params=market_params(flow), retries=2, timeout=40)
                for source_row in extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"]):
                    if isinstance(source_row, dict):
                        row = dict(source_row)
                        if get_value(row, ["flow", "Flow"]) not in ALLOWED_FLOWS: row["_requested_flow"] = flow
                        all_rows.append(row)
            except Exception as exc: logging.warning("Market %s error: %s", flow, str(exc))

    unique = {}
    for row in all_rows:
        if not isinstance(row, dict): continue
        code = get_text(row, ["insCode", "inscode"])
        if code and code not in unique: unique[code] = row
    return list(unique.values())

EXCLUDED_WORDS = ["صندوق", "ETF", "اختیار", "اوراق", "مرابحه", "اجاره", "اسناد", "تسهیلات", "گواهی سپرده", "حق تقدم", "ح .", "ح-", "آتی", "کالا", "انرژی", "شاخص", "سپرده", "مشارکت", "صکوک", "خزانه", "سلف", "تسه"]

def is_excluded_instrument(symbol, name):
    text = (str(symbol) + " " + str(name)).strip().lower()
    if any(word.lower() in text for word in EXCLUDED_WORDS): return True
    return False

def get_flow(item):
    flow = get_value(item, ["flow", "Flow"])
    if flow in ALLOWED_FLOWS: return int(flow)
    requested = get_value(item, ["_requested_flow"])
    if requested in ALLOWED_FLOWS: return int(requested)
    return 1 # 🛠️ اگر نوع بازار مشخص نبود، فرض می‌کنیم بورس است تا سهم حذف نشود

def filter_stocks(market):
    stocks = []
    debug_reasons = {"invalid_flow": 0, "excluded_name": 0, "invalid_price": 0, "low_value": 0, "accepted": 0}

    for item in market:
        if not isinstance(item, dict): continue
        symbol = get_text(item, ["lVal18AFC", "lva", "symbol", "ticker"])
        name = get_text(item, ["lVal30", "name"])
        ins_code = get_text(item, ["insCode", "inscode"])
        if not symbol or not ins_code: continue

        if is_excluded_instrument(symbol, name): 
            debug_reasons["excluded_name"] += 1
            continue

        price = get_positive_value(item, ["pDrCotVal", "pClosing", "iClose", "yClose", "pl", "pdv", "pc"])
        if price <= 0: 
            debug_reasons["invalid_price"] += 1
            continue

        volume = get_value(item, ["qTotTran5J", "tvol", "volume"])
        qtc = get_value(item, ["qTotCap", "qtc"])
        
        # 🛠️ اگر ارزش معاملات صفر بود، خودمان حساب می‌کنیم
        if qtc <= 0 and volume > 0 and price > 0:
            qtc = volume * price

        if qtc < MIN_TRADE_VALUE_RIAL: 
            debug_reasons["low_value"] += 1
            continue

        cs_code = get_value(item, ["cs", "csv", "cgrValCot", "cGrValCot"])
        industry_name = SECTOR_MAP.get(int(cs_code), "سایر گروه‌ها")

        stocks.append({
            "symbol": symbol, "name": name, "insCode": ins_code, "price": price,
            "volume": volume, "flow": get_flow(item), "industry": industry_name, "qtc": qtc
        })
        debug_reasons["accepted"] += 1
        
    return stocks, debug_reasons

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
    if not history: raise AnalysisSkip("no_history")
    return sorted(history, key=lambda row: num(row.get("dEven", 0)))

def fetch_money(ins_code):
    try:
        data = get_json(MONEY_URL.format(ins_code), retries=2, timeout=20)
        result = data.get("clientType")
        if isinstance(result, list): return result[-1] if result else {}
        if isinstance(result, dict): return result
    except Exception: pass
    return {}

def analyze_money(data, price):
    result = {"score": 0, "net_money": 0.0, "power": 0.0, "valid": False, "status": "نامشخص"}
    if not isinstance(data, dict): return result

    buy_volume = get_value(data, ["buy_I_Volume", "Buy_I_Volume"])
    sell_volume = get_value(data, ["sell_I_Volume", "Sell_I_Volume"])
    buy_count = get_value(data, ["buy_CountI", "buy_I_Count", "Buy_CountI"])
    sell_count = get_value(data, ["sell_CountI", "sell_I_Count", "Sell_CountI"])
    if buy_volume <= 0 or sell_volume <= 0 or buy_count <= 0 or sell_count <= 0: return result

    buy_value = get_value(data, ["buy_I_Value", "Buy_I_Value"])
    sell_value = get_value(data, ["sell_I_Value", "Sell_I_Value"])
    net_money = (buy_value - sell_value) if (buy_value > 0 and sell_value > 0) else (buy_volume - sell_volume) * price
    avg_buy = buy_volume / buy_count
    avg_sell = sell_volume / sell_count
    power = avg_buy / avg_sell if avg_sell else 0.0

    score = 0
    if net_money > 0: score += 12
    elif net_money < 0: score -= 5
    if power >= 2: score += 12
    elif power >= 1.5: score += 8
    elif power >= 1: score += 3

    result.update({"score": score, "net_money": net_money, "power": power, "valid": True, "status": "ورود پول" if net_money > 0 else "خروج پول" if net_money < 0 else "متعادل"})
    return result

# =====================================================
# INDICATORS
# =====================================================
def calculate_rsi(values, period=14):
    if len(values) < period + 1: return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(change, 0) for change in changes]
    losses = [abs(min(change, 0)) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0: return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def calculate_atr(highs, lows, closes, period=14):
    if len(closes) < period + 1 or not (len(highs) == len(lows) == len(closes)): return []
    true_ranges = []
    for i in range(1, len(closes)):
        true_ranges.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    if len(true_ranges) < period: return []
    result = [sum(true_ranges[:period]) / period]
    for value in true_ranges[period:]: result.append((result[-1] * (period - 1) + value) / period)
    return result

def analyze_structure(closes, highs, lows, volumes):
    if len(closes) < 50 or len(volumes) < 21: raise AnalysisSkip("insufficient_indicators")
    
    series = pd.Series(closes)
    ema20 = series.ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = series.ewm(span=50, adjust=False).mean().iloc[-1]
    
    # 🛠️ حجم ۷ روزه
    today_vol = volumes[-1]
    prev_vols_7d = [v for v in volumes[-8:-1] if v > 0]
    avg_vol_7d = mean(prev_vols_7d) if len(prev_vols_7d) >= 5 else 0
    vol_ratio_7d = today_vol / avg_vol_7d if avg_vol_7d > 0 and today_vol > 0 else 0

    high20 = max(highs[-21:-1])
    current = closes[-1]
    
    # 🛠️ محاسبه فاصله از سقف ۱۰ روزه (برای تشخیص پولبک)
    high10 = max(highs[-11:-1])
    pullback_pct = percent(current, high10)

    return {
        "ema20": ema20, "ema50": ema50, "volume_ratio": vol_ratio_7d, "avg_volume": avg_vol_7d,
        "high20": high20, "high10": high10, "distance": percent(current, high20), 
        "pullback_pct": pullback_pct,
        "bullish": current > ema20 and ema20 > ema50
    }

# =====================================================
# TRADE SETUPS (Breakout & Pullback)
# =====================================================
def evaluate_setups(item, structure, momentum):
    setups = []
    
    # 1. شکار شکست مقاومت (Breakout)
    if item['price'] > structure['high20'] and structure['volume_ratio'] > 1.5 and 55 <= momentum['rsi'] <= 75:
        setups.append("🚀 شکست مقاومت با حجم بالا")

    # 2. شکار پولبک (Pullback) در روند صعودی
    # شرط: قیمت بالای EMA50، اخیرا رشد داشته (حداقل ۳٪ زیر سقف ۱۰ روزه)، نزدیک EMA20، حجم خشک شده
    is_uptrend = structure['ema20'] > structure['ema50']
    is_pulled_back = -6 <= structure['pullback_pct'] <= -1.5
    near_support = item['price'] <= structure['ema20'] * 1.03
    volume_dry = structure['volume_ratio'] < 1.2
    rsi_healthy = 40 <= momentum['rsi'] <= 60

    if is_uptrend and is_pulled_back and near_support and volume_dry and rsi_healthy:
        setups.append("🎯 پولبک به حمایت (آماده رشد)")

    return " + ".join(setups) if setups else ""

def find_pivots(values, radius=3, mode="high"):
    pivots = []
    if len(values) < (radius * 2 + 1): return pivots
    for i in range(radius, len(values) - radius):
        window = values[i - radius:i + radius + 1]
        if mode == "high" and values[i] == max(window): pivots.append((i, values[i]))
        elif mode == "low" and values[i] == min(window): pivots.append((i, values[i]))
    return pivots

def calculate_trade_levels(highs, lows, closes, supertrend_line):
    entry = closes[-1]
    atr_values = calculate_atr(highs, lows, closes, 14)
    if not atr_values: return {"valid": False, "reason": "خطا در ATR"}
    atr = atr_values[-1]
    
    max_risk_price = entry * (MAX_STOP_LOSS_PCT / 100)
    min_risk_price = entry * 1.0 
    atr_stop = entry - (1.5 * atr)

    recent_lows = lows[-60:]
    low_pivots = find_pivots(recent_lows, 3, "low")
    supports = [value for _, value in low_pivots if 0 < value < entry]
    if 0 < supertrend_line < entry: supports.append(supertrend_line)

    valid_supports = [value for value in supports if min_risk_price <= entry - value <= max_risk_price]
    atr_valid = min_risk_price <= entry - atr_stop <= max_risk_price
    stop_candidates = valid_supports[:]
    if atr_valid: stop_candidates.append(atr_stop)

    if not stop_candidates:
        return {"valid": False, "reason": "بدون حمایت معتبر"}

    stop = max(stop_candidates)
    risk = entry - stop
    risk_pct = (risk / entry) * 100
    
    recent_highs = highs[-60:]
    high_pivots = find_pivots(recent_highs, 3, "high")
    resistances = [value for _, value in high_pivots if value > entry * 1.005]
    high20 = max(highs[-21:-1]) if len(highs) >= 21 else 0
    if high20 > entry * 1.005: resistances.append(high20)

    unique_resistances = []
    for level in sorted(resistances):
        if not unique_resistances or abs(level - unique_resistances[-1]) / level > 0.003: unique_resistances.append(level)

    targets = [level for level in unique_resistances if (level - entry) / risk >= MIN_RISK_REWARD]
    
    if not targets:
        return {"valid": False, "reason": "بدون مقاومت با نسبت ۱:۲"}
        
    target = min(targets)
    reward_pct = (target - entry) / entry * 100
    rr = (target - entry) / risk

    return {"valid": True, "entry": entry, "target": target, "stop": stop, "risk_pct": risk_pct, "reward_pct": reward_pct, "risk_reward": rr}

# =====================================================
# SYMBOL ANALYSIS
# =====================================================
def analyze_symbol(stock):
    symbol = stock["symbol"]
    ins_code = stock["insCode"]
    current_price = stock["price"]

    try: history = fetch_history(ins_code)
    except AnalysisSkip: raise
    except Exception as exc: raise AnalysisSkip("api_error") from exc

    if len(history) < MIN_HISTORY: raise AnalysisSkip("no_history")

    closes, highs, lows, volumes = [], [], [], []
    for row in history:
        close = get_positive_value(row, ["pClosing", "pDrCotVal", "iClose", "yClose"])
        high = get_positive_value(row, ["priceMax", "pMax", "pClosing"])
        low = get_positive_value(row, ["priceMin", "pMin", "pClosing"])
        volume = get_value(row, ["qTotTran5J", "tvol"])
        if close <= 0 or high <= 0 or low <= 0 or high < low: continue
        closes.append(close); highs.append(max(high, close)); lows.append(min(low, close)); volumes.append(max(volume, 0))

    if len(closes) < MIN_HISTORY: raise AnalysisSkip("invalid_ohlc")

    tehran_now = datetime.now(ZoneInfo("Asia/Tehran"))
    today = int(tehran_now.strftime("%Y%m%d"))
    last_valid_date = 0
    for row in history:
        date_value = int(num(row.get("dEven", 0)))
        if date_value: last_valid_date = max(last_valid_date, date_value)

    if last_valid_date == today:
        closes[-1] = current_price
        highs[-1] = max(highs[-1], current_price)
        lows[-1] = min(lows[-1], current_price)
        if stock["volume"] > 0: volumes[-1] = stock["volume"]
    else:
        closes.append(current_price); highs.append(current_price); lows.append(current_price)
        volumes.append(stock["volume"] if stock["volume"] > 0 else 0)

    if len(closes) < MIN_HISTORY + 1: raise AnalysisSkip("insufficient_indicators")

    money = analyze_money(fetch_money(ins_code), current_price)
    momentum = {"rsi": calculate_rsi(closes), "score": 0} # ساده شده برای این نسخه
    
    atr_values = calculate_atr(highs, lows, closes)
    supertrend_line = 0
    if atr_values:
        supertrend_line = closes[-1] - (2 * atr_values[-1]) # تقریب ساده سوپرترند
        
    structure = analyze_structure(closes, highs, lows, volumes)
    
    setup_name = evaluate_setups(stock, structure, momentum)
    if not setup_name:
        return None # اگر هیچ استراتژی فعال نشد، سهم بررسی نشود

    trade = calculate_trade_levels(highs, lows, closes, supertrend_line)
    
    # محاسبه امتیاز
    score = 50
    if money['valid'] and money['power'] > 1.2: score += 15
    if structure['bullish']: score += 15
    if "شکست" in setup_name: score += 15
    if "پولبک" in setup_name: score += 10

    return {
        "symbol": symbol, "industry": stock["industry"], "price": current_price,
        "score": score, "setup": setup_name, "money": money, "momentum": momentum,
        "structure": structure, "trade": trade, "qtc": stock["qtc"]
    }

# =====================================================
# MAIN
# =====================================================
def main():
    start_time = time.time()
    now_dt = datetime.now(ZoneInfo("Asia/Tehran"))
    now_text = persian_datetime(now_dt)

    try: market = fetch_market()
    except Exception as exc:
        send_bale("❌ خطای دریافت اطلاعات بازار TSETMC\n\n" + str(exc))
        return

    if not market:
        send_bale("❌ پاسخ بازار TSETMC خالی است.")
        return

    stocks, debug_reasons = filter_stocks(market)
    stocks.sort(key=lambda stock: stock.get("qtc", 0), reverse=True)
    stocks = stocks[:MAX_SCAN_SYMBOLS]

    if not stocks:
        msg = (
            "⚠️ **هیچ سهمی از فیلترهای اولیه عبور نکرد!**\n\n"
            "📊 **گزارش تشخیصی (چرا؟):**\n"
            f"🔍 کل رکوردهای دریافتی: {len(market)}\n"
            f"❌ رد شده (صندوق/حق تقدم): {debug_reasons['excluded_name']}\n"
            f"❌ رد شده (قیمت صفر): {debug_reasons['invalid_price']}\n"
            f"❌ رد شده (ارزش معاملات کم): {debug_reasons['low_value']}\n"
        )
        send_bale(msg)
        return

    results = []
    failed_reasons = {"no_history": 0, "invalid_ohlc": 0, "insufficient_indicators": 0, "api_error": 0}

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(analyze_symbol, stock): stock for stock in stocks}
        for future in concurrent.futures.as_completed(futures):
            stock = futures[future]
            try:
                result = future.result()
                if result: results.append(result)
            except AnalysisSkip as exc:
                failed_reasons[exc.reason if exc.reason in failed_reasons else "api_error"] += 1
            except Exception:
                pass

    errors = sum(failed_reasons.values())
    results.sort(key=lambda item: item["score"], reverse=True)

    valid_entries = [item for item in results if item["trade"]["valid"]]
    elapsed = round(time.time() - start_time, 1)

    ai_analysis_text = ""
    if valid_entries:
        top_for_ai = valid_entries[:3]
        prompt_data = ""
        for item in top_for_ai:
            prompt_data += f"- سهم {item['symbol']} با استراتژی {item['setup']}، RSI {item['momentum']['rsi']:.1f}.\n"
            
        ai_prompt = f"من یک ربات اسکنر بورس هستم. این سهم‌ها شرایط ورود دارند:\n{prompt_data}\nلطفاً کوتاه تحلیل کن (حداکثر ۲ خط)."
        ai_response = ask_deepseek(ai_prompt)
        if ai_response:
            ai_analysis_text = f"\n\n🤖 **تحلیل DeepSeek:**\n{ai_response}\n"

    msg = (
        "🧠 بورس‌یار | شکارچی روند و پولبک (V9.0)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 زمان اسکن: {now_text}\n\n"
        f"🔍 نمادهای دریافتی: {len(market)}\n"
        f"📊 سهام بررسی‌شده: {len(stocks)}\n"
        f"✅ فرصت‌های یافت‌شده: {len(valid_entries)}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    if valid_entries:
        msg += "🎯 **فرصت‌های معاملاتی (نقاط ورود):**\n\n"
        for rank, item in enumerate(valid_entries[:15], 1):
            money = item["money"]
            struct = item["structure"]
            trade = item["trade"]
            
            # قیمت‌ها به ریال
            entry_rial = trade['entry']
            target_rial = trade['target']
            stop_rial = trade['stop']
            
            msg += (
                f"🔹 رتبه {rank}: {item['symbol']}\n"
                f"🏭 گروه: {item['industry']}\n"
                f"🎯 استراتژی: {item['setup']}\n"
                f"⭐ امتیاز: {item['score']}\n"
                f"💵 قیمت پایانی: {item['price']:,.0f} ریال\n"
                f"📊 RSI: {item['momentum']['rsi']:.1f} | حجم به میانگین ۷ روزه: {struct['volume_ratio']:.2f}\n"
                f"💸 پول حقیقی: {money['status']} (قدرت: {money['power']:.2f})\n"
                f"🟢 نقطه ورود: {entry_rial:,.0f} ریال\n"
                f"🎯 حد سود: {target_rial:,.0f} ریال (+{trade['reward_pct']:.1f}%)\n"
                f"🛑 حد ضرر: {stop_rial:,.0f} ریال (-{trade['risk_pct']:.1f}%)\n"
                f"⚖️ نسبت R/R: {trade['risk_reward']:.2f}\n"
                "━━━━━━━━━━━━━━━━━━\n"
            )
    else:
        msg += "🔍 در این لحظه هیچ سهمی شرایط «شکست مقاومت» یا «پولبک» را نداشت.\n"

    if ai_analysis_text:
        msg += ai_analysis_text
        msg += "━━━━━━━━━━━━━━━━━━\n"

    msg += (
        "\n📌 **الگوریتم‌های فعال:**\n"
        "1. شکست مقاومت ۲۰ روزه با حجم بالای ۱.۵ برابر میانگین ۷ روزه\n"
        "2. پولبک در روند صعودی (نزدیک EMA20 + خشک شدن حجم)\n"
        "• قیمت‌ها به ریال هستند.\n"
        f"⏱ زمان اسکن: {elapsed} ثانیه\n"
    )

    send_bale(msg)

if __name__ == "__main__":
    main()
