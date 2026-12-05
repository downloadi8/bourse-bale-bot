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

# دیکشنری گروه‌های صنعتی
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

def is_allowed_instrument(symbol, name):
    text = (symbol + " " + name).replace("ي", "ی").replace("ك", "ک")
    forbidden = ["حق تقدم", "اخزا", "اوراق", "آتی", "اختیار", "صکوک"]
    return not any(kw in text for kw in forbidden)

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

# ==========================================
# محاسبات ایچیموکو
# ==========================================
def get_ichimoku(highs, lows):
    if len(highs) < 52: return 0, 0, 0, 0
    t = (max(highs[-9:]) + min(lows[-9:])) / 2
    k = (max(highs[-26:]) + min(lows[-26:])) / 2
    sa = (t + k) / 2
    sb = (max(highs[-52:]) + min(lows[-52:])) / 2
    return t, k, sa, sb

# ==========================================
# محاسبات فیبوناچی
# ==========================================
def get_fibonacci(high_60, low_60):
    diff = high_60 - low_60
    return {
        "fib_50": high_60 - (diff * 0.500),
        "fib_618": high_60 - (diff * 0.618),
        "fib_786": high_60 - (diff * 0.786),
        "ext_127": high_60 + (diff * 0.272),
        "ext_161": high_60 + (diff * 0.618)
    }

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن ترکیبی (ایچیموکو + فیبوناچی + پول هوشمند)...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        name = str(item.get("lvc") or "").strip()
        
        if not is_allowed_instrument(symbol, name): continue

        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        
        if not symbol or pdv <= 0 or qtc < 2_000_000_000: continue
            
        cs_code = int(to_number(item.get("cs") or item.get("csv") or 0))
        sector_name = SECTOR_MAP.get(cs_code, "سایر گروه‌ها")

        candidates.append({"symbol": symbol, "insCode": item.get("insCode"), "pdv": pdv, "sector": sector_name})

    # بررسی ۱۵۰ سهم برتر برای جلوگیری از تایم‌اوت
    candidates = candidates[:150]
    
    # دیکشنری برای گروه‌بندی سیگنال‌ها
    grouped_signals = defaultdict(list)

    for cand in candidates:
        if time.time() - start_time > 240: break

        hist = get_history(cand["insCode"])
        time.sleep(0.05)
        if len(hist) < 60: continue

        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-60:]]
        lows = [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-60:]]
        
        today_price = cand["pdv"]
        
        # ۱. محاسبات ایچیموکو
        t_today, k_today, sa, sb = get_ichimoku(highs, lows)
        t_yest, k_yest, _, _ = get_ichimoku(highs[:-1], lows[:-1])
        kumo_top = max(sa, sb)
        
        # شرط روند: قیمت بالای ابر کومو
        is_above_cloud = today_price > kumo_top
        
        # شرط کراس: تنکان از پایین کیجون را قطع کند
        is_tk_cross = (t_today > k_today) and (t_yest <= k_yest)

        # ۲. محاسبات فیبوناچی (نقطه ورود در اصلاح)
        high_60, low_60 = max(highs), min(lows)
        fib = get_fibonacci(high_60, low_60)
        
        # شرط فیبوناچی: قیمت در ناحیه طلایی (بین ۵۰٪ و ۶۱.۸٪) باشد
        in_golden_zone = (fib["fib_618"] <= today_price <= fib["fib_50"])

        # ۳. بررسی پول هوشمند
        ct = get_client_type(cand["insCode"])
        time.sleep(0.05)
        
        is_smart_money = False
        if ct and ct["sell_i_cnt"] > 0 and ct["buy_i_cnt"] > 0:
            buyer_power = safe_div(ct["buy_i_vol"] / ct["buy_i_cnt"], ct["sell_i_vol"] / ct["sell_i_cnt"])
            if buyer_power > 1.3: # قدرت خریدار حداقل ۱.۳ برابر
                is_smart_money = True

        # ==========================================
        # تصمیم‌گیری نهایی (ترکیب شرایط)
        # ==========================================
        signal_tag = ""
        
        # سیگنال طلایی ۱: کراس ایچیموکو + بالای ابر + پول هوشمند
        if is_tk_cross and is_above_cloud and is_smart_money:
            signal_tag = "☁️ کراس ایچیموکو + پول هوشمند"
            
        # سیگنال طلایی ۲: ناحیه طلایی فیبوناچی + بالای ابر + پول هوشمند
        elif in_golden_zone and is_above_cloud and is_smart_money:
            signal_tag = "✨ فیبوناچی طلایی + پول هوشمند"

        if signal_tag:
            # محاسبه حد ضرر و سود
            entry = today_price
            # حد ضرر: پایین‌ترین مقدار بین فیبوناچی 78.6 و 5% زیر قیمت ورود
            stop_loss = max(fib["fib_786"], entry * 0.95)
            tp1 = fib["ext_127"]
            tp2 = fib["ext_161"]
            
            grouped_signals[cand["sector"]].append(
                f"🔹 {cand['symbol']} ({signal_tag})\n"
                f"   💰 ورود: {entry:,.0f} | 🛑 ضرر: {stop_loss:,.0f}\n"
                f"   🎯 هدف ۱: {tp1:,.0f} | 🚀 هدف ۲: {tp2:,.0f}"
            )

    # ==========================================
    # ساخت و ارسال پیام
    # ==========================================
    if not grouped_signals:
        send_to_bale(f"🔍 اسکن ترکیبی (ایچیموکو + فیبوناچی + پول هوشمند) انجام شد.\n🕒 زمان: {now}\n\nموردی منطبق با این استراتژی پیدا نشد.")
        return

    msg = f"👑 سیگنال‌های استراتژی ترکیبی (Ichimoku + Fibo + Smart Money)\n"
    msg += f"🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"
    
    for sector, signals in grouped_signals.items():
        msg += f"\n📌 گروه: {sector}\n"
        for s in signals:
            msg += f"{s}\n\n"
            
    msg += "━━━━━━━━━━━━━━━━━━\n"
    msg += "⚠️ حد ضرر و اهداف بر اساس سطوح فیبوناچی محاسبه شده است."

    send_to_bale(msg)
    print("گزارش ترکیبی ارسال شد.")

if __name__ == "__main__":
    main()
