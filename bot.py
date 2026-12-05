import os
import sys
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

sys.stdout.reconfigure(encoding='utf-8')

BALE_TOKEN = os.getenv("BALE_TOKEN")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID")
BALE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"

TSETMC_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch"
HISTORY_URL = "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/{}/0"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

def to_number(value):
    try:
        if value is None or value is False: return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0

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

def send_to_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    chunks = [text[i:i+3900] for i in range(0, len(text), 3900)]
    for chunk in chunks:
        try:
            requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": chunk}, timeout=15)
        except Exception as e:
            print("خطا بله:", e)

def check_ichimoku_crossover(history):
    valid_days = []
    for h in history:
        vol = to_number(h.get("qTotTran5J") or h.get("qtj"))
        if vol > 0:
            valid_days.append(h)
            
    if len(valid_days) < 27:
        return False, 0, 0
        
    def calculate_lines(days_slice):
        highs = [to_number(d.get("priceMax") or d.get("pmx")) for d in days_slice]
        lows = [to_number(d.get("priceMin") or d.get("pmn")) for d in days_slice]
        if not highs or not lows: return 0
        return (max(highs) + min(lows)) / 2
        
    t_today = calculate_lines(valid_days[-9:])
    k_today = calculate_lines(valid_days[-26:])
    t_yesterday = calculate_lines(valid_days[-10:-1])
    k_yesterday = calculate_lines(valid_days[-27:-1])
    
    # شرط کراس صعودی
    if t_today >= k_today and t_yesterday < k_yesterday:
        return True, t_today, k_today
        
    return False, 0, 0

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن ایچیموکو + مدیریت ریسک...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    for item in market:
        symbol = str(item.get("lva") or "").strip()
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        
        if not symbol or pdv <= 0 or qtc < 5_000_000_000:
            continue
            
        candidates.append({
            "symbol": symbol,
            "insCode": item.get("insCode"),
            "pdv": pdv,
            "qtc": qtc
        })
    
    candidates.sort(key=lambda x: x["qtc"], reverse=True)
    candidates = candidates[:200]
    print(f"در حال بررسی {len(candidates)} سهم برتر...")

    signals = []

    for cand in candidates:
        if time.time() - start_time > 240:
            print("زمان به پایان رسید.")
            break

        hist = get_history(cand["insCode"])
        time.sleep(0.05)
        
        is_cross, t, k = check_ichimoku_crossover(hist)
        
        if is_cross:
            entry = cand["pdv"]
            
            # 🛑 محاسبه حد ضرر (Stop Loss)
            # حد ضرر بر اساس خط کیجون‌سن است. اما برای اینکه ضرر بیشتر از ۴٪ نشود،
            # بزرگترین عدد بین (کیجون منهای ۱ درصد) و (قیمت ورود منهای ۴ درصد) را انتخاب می‌کنیم.
            sl_kijun = k * 0.99
            sl_fixed = entry * 0.96
            stop_loss = max(sl_kijun, sl_fixed) 
            
            # 🎯 محاسبه حد سود (Take Profit)
            tp1 = entry * 1.08  # هدف اول: ۸ درصد سود
            tp2 = entry * 1.15  # هدف دوم: ۱۵ درصد سود
            
            signals.append({
                "symbol": cand["symbol"],
                "entry": entry,
                "sl": stop_loss,
                "tp1": tp1,
                "tp2": tp2,
                "tenkan": round(t, 0),
                "kijun": round(k, 0)
            })
            print(f"✅ سیگنال: {cand['symbol']} | ورود: {entry} | حد ضرر: {stop_loss}")

    if not signals:
        send_to_bale(f"🔍 اسکن ایچیموکو انجام شد.\n🕒 زمان: {now}\n\nهیچ سهمی سیگنال کراس تنکان و کیجون نداشت.")
        return

    msg = f"☁️ سیگنال‌های ایچیموکو (با نقطه ورود و مدیریت ریسک) — {len(signals)} نماد\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"
    
    for s in signals:
        # محاسبه درصدهای ریسک و پاداش برای نمایش
        sl_pct = ((s['sl'] - s['entry']) / s['entry']) * 100
        tp1_pct = ((s['tp1'] - s['entry']) / s['entry']) * 100
        tp2_pct = ((s['tp2'] - s['entry']) / s['entry']) * 100

        msg += (
            f"\n📈 نماد: {s['symbol']}\n"
            f"🎯 نقطه ورود: {s['entry']:,.0f}\n"
            f"🛑 حد ضرر: {s['sl']:,.0f} ({sl_pct:.1f}%)\n"
            f"🟢 هدف اول: {s['tp1']:,.0f} (+{tp1_pct:.1f}%)\n"
            f"🚀 هدف دوم: {s['tp2']:,.0f} (+{tp2_pct:.1f}%)\n"
            f"📊 تنکان: {s['tenkan']:,.0f} | کیجون: {s['kijun']:,.0f}\n"
            "━━━━━━━━━━━━━━━━━━\n"
        )
        
    msg += "\n⚠️ توصیه: در هدف اول (۸٪) نیمی از سهام را بفروشید و حد ضرر باقی سهام را روی نقطه ورود (سر به سر) قرار دهید."
        
    send_to_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
