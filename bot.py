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

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

# 🛠️ گروه‌بندی صنایع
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

# 🛠️ فرمت میلیارد و میلیون
def format_billions(value):
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} B"
    elif value >= 1_000_000:
        return f"{value / 1_000_000:.1f} M"
    return f"{value:,.0f}"

# 🛠️ فیلتر ابزارها طبق تنظیمات تصویر
def is_allowed_instrument(symbol, name, yval):
    text = (symbol + " " + name).replace("ي", "ی").replace("ك", "ک")
    forbidden = ["حق تقدم", "اخزا", "اوراق", "آتی", "اختیار", "صکوک", "TAL"]
    if any(kw in text for kw in forbidden): return False
    if yval == "300" or "صندوق" in text or "تسه" in text or "کالا" in text: return True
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

def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

# ==========================================
# محاسبه دقیق ایچیموکو (با شیفت ۲۶ روزه ابر)
# ==========================================
def calculate_ichimoku(highs, lows):
    # برای محاسبه ابر (سنکو B) که ۵۲ روزه است و ۲۶ روز شیفت دارد، به ۷۸ روز داده نیاز داریم
    if len(highs) < 78: return None
    
    # تنکان (۹ روزه) و کیجون (۲۶ روزه) امروز
    t = (max(highs[-9:]) + min(lows[-9:])) / 2
    k = (max(highs[-26:]) + min(lows[-26:])) / 2
    
    # تنکان و کیجون دیروز (برای تشخیص کراس)
    t_y = (max(highs[-10:-1]) + min(lows[-10:-1])) / 2
    k_y = (max(highs[-27:-1]) + min(lows[-27:-1])) / 2
    
    # محاسبه ابر کومو امروز (مربوط به ۲۶ روز پیش)
    past_idx = len(highs) - 26
    t_past = (max(highs[past_idx-9:past_idx]) + min(lows[past_idx-9:past_idx])) / 2
    k_past = (max(highs[past_idx-26:past_idx]) + min(lows[past_idx-26:past_idx])) / 2
    
    senkou_a = (t_past + k_past) / 2
    senkou_b = (max(highs[past_idx-52:past_idx]) + min(lows[past_idx-52:past_idx])) / 2
    
    kumo_top = max(senkou_a, senkou_b)
    kumo_bottom = min(senkou_a, senkou_b)
    
    return {
        "t_today": t, "k_today": k,
        "t_yest": t_y, "k_yest": k_y,
        "kumo_top": kumo_top, "kumo_bottom": kumo_bottom
    }

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن استراتژی ایچیموکو...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        name = str(item.get("lvc") or "").strip()
        yval = str(item.get("yVal") or "").strip()
        
        if not is_allowed_instrument(symbol, name, yval): continue

        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        
        if not symbol or pdv <= 0 or qtc < 500_000_000: continue
            
        cs_code = int(to_number(item.get("cs") or item.get("csv") or 0))
        candidates.append({"symbol": symbol, "insCode": item.get("insCode"), "pdv": pdv, "sector": SECTOR_MAP.get(cs_code, "سایر گروه‌ها")})

    # بررسی ۴۰۰ سهم برتر
    candidates = candidates[:400]
    print(f"در حال بررسی {len(candidates)} سهم...")

    grouped_signals = defaultdict(list)

    for cand in candidates:
        if time.time() - start_time > 240: break

        hist = get_history(cand["insCode"])
        time.sleep(0.02)
        if len(hist) < 78: continue

        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-78:]]
        lows = [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-78:]]
        today_price = cand["pdv"]
        
        ichimoku = calculate_ichimoku(highs, lows)
        if not ichimoku: continue

        t, k = ichimoku["t_today"], ichimoku["k_today"]
        t_y, k_y = ichimoku["t_yest"], ichimoku["k_yest"]
        kumo_top, kumo_bottom = ichimoku["kumo_top"], ichimoku["kumo_bottom"]

        # ==========================================
        # شروط سیگنال ایچیموکو (طبق آموزش)
        # ==========================================
        
        # ۱. قیمت بالای ابر کومو باشد (روند صعودی قوی)
        is_above_cloud = today_price > kumo_top
        
        # ۲. کراس صعودی تنکان و کیجون (TK Cross)
        is_tk_cross = (t > k) and (t_y <= k_y)

        signal_tag = ""
        if is_tk_cross and is_above_cloud:
            signal_tag = "☁️ کراس صعودی TK + بالای ابر"
        
        if signal_tag:
            entry = today_price
            
            # 🛑 محاسبه حد ضرر (Stop Loss)
            # حد ضرر بر اساس حمایت کیجون یا کف ابر محاسبه می‌شود (با ۱٪ ضریب اطمینان)
            # اما برای مدیریت ریسک در بازار ایران، حداکثر ۵٪ ضرر مجاز است.
            sl_kijun = k * 0.99
            sl_kumo = kumo_bottom * 0.99
            stop_loss = max(sl_kijun, sl_kumo, entry * 0.95) 
            
            # 🎯 محاسبه حد سود (Take Profit)
            # با نسبت ریسک به ریوارد (Risk/Reward)
            risk = entry - stop_loss
            tp1 = entry + (risk * 1.5) # هدف اول: ۱.۵ برابر ریسک
            tp2 = entry + (risk * 3.0) # هدف دوم: ۳ برابر ریسک
            
            grouped_signals[cand["sector"]].append(
                f"🔹 {cand['symbol']} ({signal_tag})\n"
                f"   💰 ورود: {format_billions(entry)} | 🛑 ضرر: {format_billions(stop_loss)}\n"
                f"   🎯 هدف ۱: {format_billions(tp1)} | 🚀 هدف ۲: {format_billions(tp2)}"
            )

    if not grouped_signals:
        send_to_bale(f"🔍 اسکن ایچیموکو انجام شد.\nهیچ سهمی سیگنال خرید (کراس تنکان و کیجون بالای ابر) نداشت.")
        return

    msg = f"☁️ سیگنال‌های خالص ایچیموکو\n🕒 زمان: {now}\n━━━━━━━━━━━━━━━━━━\n"
    for sector, signals in grouped_signals.items():
        msg += f"\n📌 گروه: {sector}\n"
        for s in signals: msg += f"{s}\n\n"
            
    msg += "━━━━━━━━━━━━━━━━━━\n⚠️ اعداد به صورت میلیارد (B) و میلیون (M) هستند."
    send_to_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
