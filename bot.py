import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import defaultdict

sys.stdout.reconfigure(encoding='utf-8')

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"
CLIENT_URL = "https://cdn.tsetmc.com/api/ClientType/GetClientType/{}/1"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

# 🛠️ دیکشنری گروه‌های صنعتی برای گروه‌بندی
SECTOR_MAP = {
    27: "فلزات اساسی", 34: "خودرو", 47: "بانک‌ها", 43: "فرآورده‌های نفتی",
    57: "دارو", 39: "سیمان", 18: "شیمیایی", 21: "سرمایه‌گذاری", 32: "املاک",
    35: "ماشین‌آلات", 42: "کاشی و سرامیک", 48: "بیمه", 56: "رایانه",
    61: "قند و شکر", 67: "منابع طبیعی", 70: "حمل و نقل", 24: "کشاورزی"
}

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

def safe_div(a, b):
    return a / b if b != 0 else 0

# 🛠️ فرمت‌بندی اعداد به میلیارد (مطابق تنظیمات تصویر)
def format_billions(value):
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} B"
    elif value >= 1_000_000:
        return f"{value / 1_000_000:.1f} M"
    return f"{value:,.0f}"

# 🛠️ فیلتر کردن ابزارها دقیقاً طبق تیک‌های آبی و خاکستری تصویر
def is_allowed_instrument(symbol, name, yval):
    text = (symbol + " " + name).replace("ي", "ی").replace("ك", "ک")
    
    # موارد خاکستری که باید حذف شوند
    forbidden = ["حق تقدم", "اخزا", "اوراق", "آتی", "اختیار", "صکوک", "TAL"]
    for kw in forbidden:
        if kw in text: return False
        
    # کدهای نوع ابزار (yVal): معمولاً 300 برای سهام عادی است
    # اگر سهام عادی، صندوق، تسهیلات مسکن یا بورس کالا بود، مجاز است
    if yval == "300" or "صندوق" in text or "تسه" in text or "کالا" in text:
        return True
        
    # اگر در لیست ممنوعه نبود و کد ابزار هم ناشناس بود، اجازه بده بررسی شود
    return True

def get_market_watch():
    try:
        res = SESSION.get(TSETMC_URL, timeout=20)
        return res.json().get("marketwatch", [])
    except: return []

def get_history(ins_code):
    try:
        res = SESSION.get(HISTORY_URL.format(ins_code), timeout=15)
        data = res.json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except: return []

def get_client_type(ins_code):
    try:
        res = SESSION.get(CLIENT_URL.format(ins_code), timeout=15)
        data = res.json().get("clientType", [])
        if not data: return None
        l = data[0]
        return {
            "buy_i_vol": to_number(l.get("buy_I_Volume")),
            "sell_i_vol": to_number(l.get("sell_I_Volume")),
            "buy_i_cnt": to_number(l.get("buy_CountI")),
            "sell_i_cnt": to_number(l.get("sell_CountI"))
        }
    except: return None

def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

def get_ichimoku(highs, lows):
    if len(highs) < 52: return 0, 0, 0, 0
    t = (max(highs[-9:]) + min(lows[-9:])) / 2
    k = (max(highs[-26:]) + min(lows[-26:])) / 2
    sa = (t + k) / 2
    sb = (max(highs[-52:]) + min(lows[-52:])) / 2
    return t, k, sa, sb

def get_fibonacci(high_60, low_60):
    diff = high_60 - low_60
    return {
        "fib_382": high_60 - (diff * 0.382),
        "fib_50": high_60 - (diff * 0.500),
        "fib_618": high_60 - (diff * 0.618),
        "fib_786": high_60 - (diff * 0.786),
        "ext_127": high_60 + (diff * 0.272),
        "ext_161": high_60 + (diff * 0.618)
    }

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن (منطبق با تنظیمات دلخواه)...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        name = str(item.get("lvc") or "").strip()
        yval = str(item.get("yVal") or "").strip()
        
        # اعمال فیلتر نوع ابزار
        if not is_allowed_instrument(symbol, name, yval): continue

        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        
        if not symbol or pdv <= 0 or qtc < 500_000_000: continue
            
        cs_code = int(to_number(item.get("cs") or item.get("csv") or 0))
        candidates.append({"symbol": symbol, "insCode": item.get("insCode"), "pdv": pdv, "sector": SECTOR_MAP.get(cs_code, "سایر گروه‌ها")})

    # بررسی ۴۰۰ سهم برتر برای جلوگیری از تایم‌اوت
    candidates = candidates[:400]
    print(f"در حال بررسی {len(candidates)} سهم...")

    # گروه‌بندی سیگنال‌ها (گروه بندی برای نمایش: بلی)
    grouped_signals = defaultdict(list)

    for cand in candidates:
        if time.time() - start_time > 240: break

        hist = get_history(cand["insCode"])
        time.sleep(0.02)
        if len(hist) < 60: continue

        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-60:]]
        lows = [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-60:]]
        today_price = cand["pdv"]
        
        # ۱. ایچیموکو (شرایط آسان‌شده)
        t_today, k_today, sa, sb = get_ichimoku(highs, lows)
        t_yest, k_yest, _, _ = get_ichimoku(highs[:-1], lows[:-1])
        kumo_top = max(sa, sb)
        is_above_cloud = today_price > kumo_top
        is_tk_cross_recent = (t_today > k_today) and (t_yest <= k_yest + (k_today*0.01))

        # ۲. فیبوناچی (ناحیه طلایی بازتر)
        high_60, low_60 = max(highs), min(lows)
        fib = get_fibonacci(high_60, low_60)
        in_golden_zone = (fib["fib_618"] <= today_price <= fib["fib_382"])

        # ۳. پول هوشمند
        ct = get_client_type(cand["insCode"])
        time.sleep(0.02)
        
        is_smart_money = False
        if ct and ct["sell_i_cnt"] > 0 and ct["buy_i_cnt"] > 0:
            buyer_power = safe_div(ct["buy_i_vol"] / ct["buy_i_cnt"], ct["sell_i_vol"] / ct["sell_i_cnt"])
            if buyer_power > 1.1:
                is_smart_money = True

        # تصمیم‌گیری نهایی
        if (is_tk_cross_recent or in_golden_zone) and is_above_cloud and is_smart_money:
            signal_tag = "☁️ کراس + پول هوشمند" if is_tk_cross_recent else "✨ فیبو + پول هوشمند"
            entry = today_price
            stop_loss = max(fib["fib_786"], entry * 0.95)
            tp1 = fib["ext_127"]
            tp2 = fib["ext_161"]
            
            # استفاده از فرمت میلیارد برای نمایش زیباتر
            grouped_signals[cand["sector"]].append(
                f"🔹 {cand['symbol']} ({signal_tag})\n"
                f"   💰 ورود: {format_billions(entry)} | 🛑 ضرر: {format_billions(stop_loss)}\n"
                f"   🎯 هدف ۱: {format_billions(tp1)} | 🚀 هدف ۲: {format_billions(tp2)}"
            )

    if not grouped_signals:
        send_to_bale(f"🔍 اسکن انجام شد.\nهیچ سهمی پیدا نشد.")
        return

    msg = f"👑 سیگنال‌های ترکیبی بازار (گروه‌بندی شده)\n🕒 زمان: {now}\n━━━━━━━━━━━━━━━━━━\n"
    for sector, signals in grouped_signals.items():
        msg += f"\n📌 گروه: {sector}\n"
        for s in signals: msg += f"{s}\n\n"
            
    msg += "━━━━━━━━━━━━━━━━━━\n⚠️ نمایش اعداد به صورت میلیارد (B) و میلیون (M) است."
    send_to_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
