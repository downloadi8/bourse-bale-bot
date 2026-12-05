import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

sys.stdout.reconfigure(encoding='utf-8')

# ==========================================
# تنظیمات بله
# ==========================================
BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

# ==========================================
# آدرس‌های TSETMC
# ==========================================
TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"
CLIENT_URL = "https://cdn.tsetmc.com/api/ClientType/GetClientType/{}/1"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1: return 50.0
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i-1]
        if diff >= 0:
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
        res = SESSION.get(TSETMC_URL, timeout=20)
        return res.json().get("marketwatch", [])
    except:
        return []

def get_history(ins_code):
    try:
        res = SESSION.get(HISTORY_URL.format(ins_code), timeout=15)
        data = res.json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except:
        return []

def get_client_type(ins_code):
    try:
        res = SESSION.get(CLIENT_URL.format(ins_code), timeout=15)
        data = res.json().get("clientType", [])
        if not data: return None
        l = data[0]
        return {
            "buy_n_vol": to_number(l.get("buy_N_Volume")), # حجم خرید حقوقی
            "sell_n_vol": to_number(l.get("sell_N_Volume")), # حجم فروش حقوقی
            "buy_i_vol": to_number(l.get("buy_I_Volume")), # حجم خرید حقیقی
            "sell_i_vol": to_number(l.get("sell_I_Volume")) # حجم فروش حقیقی
        }
    except:
        return None

def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن رادار جامع بازار...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    
    # ==========================================
    # مرحله ۱: فیلترهای بنیادی و اولیه (سریع)
    # ==========================================
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        pe = to_number(item.get("pe"))
        eps = to_number(item.get("eps"))
        total_shares = to_number(item.get("z"))
        
        # ۱. فیلتر نقدشوندگی (بالای ۵۰۰ میلیون تومان)
        if qtc < 5_000_000_000 or pdv <= 0: continue
        
        # ۲. فیلتر بنیادی ۱: P/E باید بین ۰ تا ۱۵ باشد (ارزان و سودده)
        if pe <= 0 or pe > 15: continue
        
        # ۳. فیلتر بنیادی ۲: EPS باید مثبت باشد
        if eps <= 0: continue
        
        # ۴. فیلتر ارزش بازار (بین ۵ تا ۵۰ هزار میلیارد تومان)
        market_cap_toman = (total_shares * pdv) / 10 # تبدیل ریال به تومان
        if market_cap_toman < 5_000_000_000_000 or market_cap_toman > 50_000_000_000_000:
            continue
            
        candidates.append({
            "symbol": symbol, "insCode": item.get("insCode"),
            "pdv": pdv, "qtc": qtc, "pe": pe, "eps": eps
        })

    # مرتب‌سازی بر اساس ارزش معاملات و محدودیت به ۱۵۰ سهم برای جلوگیری از تایم‌اوت
    candidates.sort(key=lambda x: x["qtc"], reverse=True)
    candidates = candidates[:150]
    print(f"تعداد کاندیدهای عبورکرده از فیلتر بنیادی: {len(candidates)}")

    signals = []

    # ==========================================
    # مرحله ۲: فیلترهای تکنیکال و پول هوشمند
    # ==========================================
    for cand in candidates:
        if time.time() - start_time > 240:
            print("زمان به پایان رسید.")
            break

        hist = get_history(cand["insCode"])
        time.sleep(0.06)
        
        if len(hist) < 60: continue

        closes = [to_number(h.get("pDrCotVal") or h.get("pdv")) for h in hist[-60:]]
        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-60:]]
        lows = [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-60:]]
        vols = [to_number(h.get("qTotTran5J") or h.get("qtj")) for h in hist[-60:]]
        
        today_price = cand["pdv"]
        today_vol = vols[-1]
        
        # محاسبات تکنیکال
        ma20 = sum(closes[-20:]) / 20
        ma50 = sum(closes[-50:]) / 50
        avg_vol20 = sum(vols[-21:-1]) / 20
        
        high60 = max(highs)
        low60 = min(lows)
        dist_high60 = ((high60 - today_price) / high60) * 100
        dist_low60 = ((today_price - low60) / low60) * 100
        
        rsi = calculate_rsi(closes)
        
        # دریافت اطلاعات پول هوشمند
        ct = get_client_type(cand["insCode"])
        time.sleep(0.06)
        
        legal_buy_pct = 0
        if ct and today_vol > 0:
            legal_buy_pct = (ct["buy_n_vol"] / today_vol) * 100

        # ==========================================
        # بررسی ۳ ایده
        # ==========================================
        ideas_triggered = []
        idea_type = ""

        # ایده ۱: مومنتوم ارزشی (قیمت بالای MA20 و MA50 + حجم بالا)
        if today_price > ma20 and today_price > ma50 and today_vol > (1.5 * avg_vol20):
            ideas_triggered.append("🚀 مومنتوم ارزشی")
            
        # ایده ۲: رادار پول هوشمند (حقوقی خریدار + RSI متعادل + نزدیک کف)
        elif legal_buy_pct > 30 and 40 <= rsi <= 60 and dist_low60 < 20:
            ideas_triggered.append("🧠 رادار پول هوشمند")
            
        # ایده ۳: رشد امن (اصلاح ۳ تا ۸ درصدی از سقف + حجم خشک)
        elif 3 <= dist_high60 <= 8 and today_vol < (0.8 * avg_vol20):
            ideas_triggered.append("🛡️ رشد امن (اصلاح)")

        if ideas_triggered:
            # محاسبه نقطه ورود، حد ضرر و اهداف سود (برای میان‌مدت)
            entry = today_price
            stop_loss = entry * 0.94 # حد ضرر ۶ درصدی
            tp1 = entry * 1.10 # هدف اول ۱۰ درصد
            tp2 = entry * 1.20 # هدف دوم ۲۰ درصد

            signals.append({
                "symbol": cand["symbol"],
                "idea": " + ".join(ideas_triggered),
                "entry": entry,
                "sl": stop_loss,
                "tp1": tp1,
                "tp2": tp2,
                "pe": cand["pe"],
                "rsi": round(rsi, 1),
                "legal_buy": round(legal_buy_pct, 1)
            })
            print(f"✅ سیگنال: {cand['symbol']} | {ideas_triggered}")

    # ==========================================
    # ارسال گزارش
    # ==========================================
    if not signals:
        send_to_bale(f"🔍 رادار بازار انجام شد.\n🕒 زمان: {now}\n\nهیچ سهمی با فیلترهای بنیادی و تکنیکال هم‌زمان مطابقت نداشت.")
        return

    # مرتب‌سازی بر اساس ایده (اول مومنتوم، بعد پول هوشمند)
    msg = f"🎯 رادار جامع بازار (میان‌مدت) — {len(signals)} سهم\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"
    
    for s in signals:
        msg += (
            f"\n📈 نماد: {s['symbol']}\n"
            f"💡 ایده: {s['idea']}\n"
            f"📊 P/E: {s['pe']:.1f} | RSI: {s['rsi']} | خرید حقوقی: {s['legal_buy']}%\n"
            f"🎯 ورود: {s['entry']:,.0f}\n"
            f"🛑 حد ضرر: {s['sl']:,.0f} (-6%)\n"
            f"🟢 هدف ۱: {s['tp1']:,.0f} (+10%)\n"
            f"🚀 هدف ۲: {s['tp2']:,.0f} (+20%)\n"
            "━━━━━━━━━━━━━━━━━━\n"
        )
        
    msg += "\n⚠️ مدیریت سرمایه: در هدف اول نیمی از سهام را بفروشید."
        
    send_to_bale(msg)
    print("گزارش رادار با موفقیت ارسال شد.")

if __name__ == "__main__":
    main()
