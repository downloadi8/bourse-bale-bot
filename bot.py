import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ==========================================
# تنظیمات بله
# ==========================================
BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage" if BALE_TOKEN else None

# ==========================================
# آدرس API های TSETMC
# ==========================================
TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"
CLIENT_URL = "https://cdn.tsetmc.com/api/ClientType/GetClientType/{}/1"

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

DEBT_KEYWORDS = [
    "اخزا", "اراد", "مرابحه", "مشارکت", "اسناد خزانه", "اوراق خزانه",
    "صکوک", "اجاره", "منفعت", "گام", "سپرده خاص", "گواهی سپرده", "اوراق بدهی"
]

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

def get_field(data, *keys):
    for key in keys:
        value = data.get(key)
        if value is not None:
            number = to_number(value)
            if number != 0:
                return number
    return 0.0

def is_stock_or_fund(item):
    symbol = str(item.get("lva") or "").strip()
    name = str(item.get("lvc") or "").strip()
    instrument_type = str(item.get("yVal") or "").strip()
    text = (symbol + " " + name).replace("ي", "ی").replace("ك", "ک")

    for word in DEBT_KEYWORDS:
        if word in text: return False

    if instrument_type == "300": return True
    if "صندوق" in text: return True
    return False

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1: return 50.0
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i - 1]
        if diff > 0:
            gains.append(diff); losses.append(0)
        else:
            gains.append(0); losses.append(abs(diff))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0: return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def get_market_watch():
    try:
        response = SESSION.get(TSETMC_URL, timeout=25)
        response.raise_for_status()
        market = response.json().get("marketwatch", [])
        if not isinstance(market, list): return []
        print(f"تعداد کل رکوردهای بازار: {len(market)}")
        return market
    except Exception as error:
        print(f"خطا در دریافت بازار: {error}")
        return []

def get_history(ins_code):
    try:
        response = SESSION.get(HISTORY_URL.format(ins_code), timeout=15)
        response.raise_for_status()
        history = response.json().get("closingPriceDaily", [])
        if not isinstance(history, list): return []
        history = sorted(history, key=lambda x: x.get("dEven", 0))
        return history[-HISTORY_DAYS:]
    except Exception:
        return []

def get_client_type(ins_code):
    try:
        response = SESSION.get(CLIENT_URL.format(ins_code), timeout=15)
        response.raise_for_status()
        client_data = response.json().get("clientType", [])
        if not client_data: return None
        item = client_data[0]
        return {
            "buy_i_vol": get_field(item, "buy_I_Volume"),
            "sell_i_vol": get_field(item, "sell_I_Volume"),
            "buy_i_count": get_field(item, "buy_CountI", "buy_I_Count"),
            "sell_i_count": get_field(item, "sell_CountI", "sell_I_Count")
        }
    except Exception:
        return None

def prepare_candidates(market):
    candidates = []
    excluded = 0
    for item in market:
        if not is_stock_or_fund(item):
            excluded += 1
            continue
        symbol = str(item.get("lva") or "").strip()
        ins_code = item.get("insCode")
        price = get_field(item, "pdv", "pmd", "pDrCotVal")
        value = get_field(item, "qtc", "qTotCap")
        
        # اضافه کردن داده‌های امروز برای تشخیص گپ منفی
        pf = get_field(item, "pf") # قیمت بازگشایی امروز
        py = get_field(item, "py") # قیمت پایانی دیروز

        if not symbol or not ins_code or price <= 0 or value < MIN_TRADE_VALUE:
            continue

        candidates.append({
            "symbol": symbol, "name": item.get("lvc") or "", "insCode": ins_code,
            "price": price, "value": value, "pf": pf, "py": py
        })

    candidates.sort(key=lambda x: x["value"], reverse=True)
    print(f"تعداد غیرمجازها: {excluded} | واجد شرایط: {len(candidates)}")
    return candidates[:MAX_CANDIDATES]

def analyze_history(history, current_price):
    if len(history) < MIN_HISTORY: return None
    closes, highs, lows, volumes = [], [], [], []
    for item in history:
        close = get_field(item, "pDrCotVal", "pdv", "pClosing", "pcl")
        high = get_field(item, "priceMax", "pMax", "pmx")
        low = get_field(item, "priceMin", "pMin", "pmn")
        volume = get_field(item, "qTotTran5J", "qtj")
        if close <= 0: continue
        closes.append(close); highs.append(high if high > 0 else close)
        lows.append(low if low > 0 else close); volumes.append(volume)
    
    if len(closes) < MIN_HISTORY: return None

    today_price = current_price
    low60, high60, low30 = min(lows[-60:]), max(highs[-60:]), min(lows[-30:])
    
    dist_low60 = ((today_price - low60) / low60) * 100 if low60 > 0 else 0
    dist_low30 = ((today_price - low30) / low30) * 100 if low30 > 0 else 0
    dist_high60 = ((high60 - today_price) / high60) * 100 if high60 > 0 else 0

    prev_vols = volumes[-21:-1]
    avg_vol20 = sum(prev_vols) / len(prev_vols) if prev_vols else 0
    today_vol = volumes[-1]
    vol_ratio = today_vol / avg_vol20 if avg_vol20 > 0 else 0

    ma20 = sum(closes[-20:]) / 20
    ma50 = sum(closes[-50:]) / 50
    rsi_today = calculate_rsi(closes[-30:])
    rsi_yesterday = calculate_rsi(closes[-31:-1])

    # داده‌های دیروز برای تشخیص گپ منفی
    yesterday_pc = closes[-2] if len(closes) > 1 else 0
    yesterday_prev_pc = closes[-3] if len(closes) > 2 else 0
    yesterday_vol = volumes[-2] if len(volumes) > 1 else 0
    
    y_positive = yesterday_pc > yesterday_prev_pc
    y_high_vol = yesterday_vol > avg_vol20

    return {
        "low30": low30, "low60": low60, "high60": high60,
        "dist_low30": dist_low30, "dist_low60": dist_low60, "dist_high60": dist_high60,
        "avg_vol20": avg_vol20, "vol_ratio": vol_ratio,
        "ma20": ma20, "ma50": ma50, "rsi": rsi_today, "rsi_prev": rsi_yesterday,
        "y_positive": y_positive, "y_high_vol": y_high_vol
    }

def analyze_smart_money(client, price):
    if not client: return None
    buy_val = client["buy_i_vol"] * price
    sell_val = client["sell_i_vol"] * price
    net_money = buy_val - sell_val
    power = 0
    if client["buy_i_count"] > 0 and client["sell_i_count"] > 0:
        avg_buy = client["buy_i_vol"] / client["buy_i_count"]
        avg_sell = client["sell_i_vol"] / client["sell_i_count"]
        if avg_sell > 0: power = avg_buy / avg_sell
    return {"net_money": net_money, "buyer_power": power}

def calculate_score(history_data, smart_money, is_gap_down):
    score = 0
    dist = history_data["dist_low60"]
    if dist <= 8: score += 20
    elif dist <= 15: score += 15
    elif dist <= 25: score += 8

    if smart_money:
        if smart_money["net_money"] > 0: score += 10
        if smart_money["buyer_power"] >= 2: score += 10
        elif smart_money["buyer_power"] >= 1.3: score += 6

    if smart_money:
        power = smart_money["buyer_power"]
        if power >= 2: score += 15
        elif power >= 1.5: score += 10
        elif power >= 1.2: score += 5

    ratio = history_data["vol_ratio"]
    if ratio >= 2: score += 15
    elif ratio >= 1.5: score += 12
    elif ratio >= 1.2: score += 8

    if history_data["rsi"] > history_data["rsi_prev"]: score += 5
    if 30 <= history_data["rsi"] <= 60: score += 5
    if history_data["ma20"] > history_data["ma50"]: score += 5

    if history_data["dist_high60"] >= 15: score += 10
    elif history_data["dist_high60"] >= 8: score += 5

    # 🦈 پاداش ویژه برای الگوی گپ منفی
    if is_gap_down:
        score += 20 

    return min(score, 100)

def analyze_symbol(candidate):
    price = candidate["price"]
    history = get_history(candidate["insCode"])
    if not history: return None

    hist_data = analyze_history(history, price)
    if not hist_data: return None

    client = get_client_type(candidate["insCode"])
    smart_money = analyze_smart_money(client, price)

    # 🦈 تشخیص الگوی گپ منفی
    py = candidate["py"]
    pf = candidate["pf"]
    is_gap_down = False
    if py > 0 and pf > 0:
        gap = pf <= (0.98 * py)
        recovery = (price > py) and (price > pf)
        if gap and recovery and hist_data["y_positive"] and hist_data["y_high_vol"]:
            is_gap_down = True

    score = calculate_score(hist_data, smart_money, is_gap_down)

    if hist_data["dist_low60"] > 30 or hist_data["dist_high60"] < 8 or score < 45:
        return None

    return {
        "symbol": candidate["symbol"], "name": candidate["name"], "price": price,
        "value": candidate["value"], "score": score, "rsi": hist_data["rsi"],
        "dist_low30": hist_data["dist_low30"], "dist_low60": hist_data["dist_low60"],
        "dist_high60": hist_data["dist_high60"], "vol_ratio": hist_data["vol_ratio"],
        "buyer_power": smart_money["buyer_power"] if smart_money else 0,
        "net_money": smart_money["net_money"] if smart_money else 0,
        "is_gap_down": is_gap_down
    }

def get_status(stock):
    if stock["is_gap_down"]:
        return "🦈 گپ منفی (فرصت طلایی)"
    if stock["score"] >= 75 and stock["vol_ratio"] >= 1.5 and stock["net_money"] > 0:
        return "🟢 فرصت قوی"
    if stock["score"] >= 60:
        return "🟡 زیر نظر"
    return "⚪ نیازمند بررسی"

def create_message(results, scanned, now):
    msg = (
        "🧠 بورس‌یار 8217 + شکارچی گپ منفی\n"
        f"🕒 زمان بررسی: {now}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🔍 بررسی‌شده: {scanned} | فرصت‌ها: {len(results)}\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )
    if not results:
        msg += "\n⚠️ فرصت مناسبی شناسایی نشد.\n"
        return msg

    results.sort(key=lambda x: x["score"], reverse=True)
    msg += "\n🏆 فرصت‌های برتر:\n"

    for i, stock in enumerate(results[:TOP_RESULTS], start=1):
        net = stock["net_money"]
        money_text = f"ورود {net:,.0f}" if net > 0 else f"خروج {abs(net):,.0f}" if net < 0 else "نامشخص"
        power_text = f"{stock['buyer_power']:.2f}x" if stock["buyer_power"] > 0 else "نامشخص"
        status = get_status(stock)
        
        # اگر گپ منفی بود، یک ستاره هم کنار اسمش می‌گذاریم
        star = "⭐ " if stock["is_gap_down"] else ""

        msg += (
            f"\n\n{i}. {star}🔹 {stock['symbol']}\n"
            f"🏢 {stock['name']}\n"
            f"💰 قیمت: {stock['price']:,.0f}\n"
            f"⭐ امتیاز: {stock['score']}/100\n"
            f"📍 فاصله از کف ۳۰ روزه: {stock['dist_low30']:.1f}%\n"
            f"📉 فاصله از سقف ۶۰ روزه: {stock['dist_high60']:.1f}%\n"
            f"📦 نسبت حجم: {stock['vol_ratio']:.2f}x\n"
            f"📊 RSI: {stock['rsi']:.1f}\n"
            f"🧠 قدرت خریدار: {power_text}\n"
            f"💵 پول حقیقی: {money_text}\n"
            f"🚦 وضعیت: {status}\n"
            "━━━━━━━━━━━━━━━━━━"
        )

    msg += "\n\n⚠️ این گزارش ابزار غربالگری است، نه سیگنال قطعی خرید."
    return msg

def send_to_bale(message):
    if not BALE_TOKEN or not BALE_CHAT_ID: return False
    chunks = [message[i:i + 3900] for i in range(0, len(message), 3900)]
    for chunk in chunks:
        try:
            SESSION.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=30)
        except Exception as e:
            print(f"خطا بله: {e}")
            return False
    return True

def main():
    start_time = time.time()
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print("=" * 50)
    print("شروع اسکن ترکیبی (بورس‌یار + گپ منفی)")
    print("=" * 50)

    market = get_market_watch()
    if not market: return

    candidates = prepare_candidates(market)
    results = []
    scanned = 0

    for index, candidate in enumerate(candidates, start=1):
        if time.time() - start_time > MAX_SCAN_SECONDS:
            print("زمان به پایان رسید.")
            break

        try:
            stock = analyze_symbol(candidate)
            scanned += 1
            if stock:
                results.append(stock)
                print(f"✅ {candidate['symbol']} | امتیاز: {stock['score']} | گپ منفی: {stock['is_gap_down']}")
            time.sleep(0.08)
        except Exception as e:
            print(f"خطا در تحلیل {candidate['symbol']}: {e}")

    results.sort(key=lambda x: x["score"], reverse=True)
    message = create_message(results, scanned, now)
    
    if send_to_bale(message):
        print("گزارش ارسال شد.")
    else:
        print("ارسال ناموفق بود.")

if __name__ == "__main__":
    main()
