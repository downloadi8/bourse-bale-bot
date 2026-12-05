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
        # مرتب‌سازی از قدیم به جدید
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

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    print(f"[{now}] شروع اسکن ۴ فیلتر خانه سرمایه...")
    start_time = time.time()
    
    market = get_market_watch()
    if not market: return

    candidates = []
    # فیلتر اولیه: فقط سهام با ارزش معاملات بالای ۵ میلیارد ریال (۵۰۰ میلیون تومان)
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
    
    # مرتب‌سازی و محدود کردن به ۲۰۰ سهم برتر برای جلوگیری از تایم‌اوت
    candidates.sort(key=lambda x: x["qtc"], reverse=True)
    candidates = candidates[:200]
    print(f"در حال بررسی {len(candidates)} سهم...")

    res_f5 = []
    res_f12 = []
    res_f16 = []
    res_f20 = []

    for cand in candidates:
        if time.time() - start_time > 240:
            print("زمان به پایان رسید.")
            break

        hist = get_history(cand["insCode"])
        time.sleep(0.05)
        
        if len(hist) < 30: continue

        # استخراج داده‌های امروز
        # در بعضی روزها که بازار بسته است، از داده‌های روز قبل استفاده می‌کنیم
        pl = to_number(hist[-1].get("pDrCotVal") or hist[-1].get("pdv"))
        pc = to_number(hist[-1].get("pClosing") or hist[-1].get("pcl"))
        tno = to_number(hist[-1].get("zTotTran") or hist[-1].get("ztt"))
        tvol = to_number(hist[-1].get("qTotTran5J") or hist[-1].get("qtj"))
        bvol = to_number(hist[-1].get("bVol") or hist[-1].get("bv"))

        closes = [to_number(h.get("pClosing") or h.get("pcl")) for h in hist[-30:]]
        lows = [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-30:]]
        highs = [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-30:]]
        vols = [to_number(h.get("qTotTran5J") or h.get("qtj")) for h in hist[-30:]]

        # ----------------------------------
        # فیلتر ۵
        # ----------------------------------
        min_month = min(lows)
        vol_3d = sum(vols[-3:]) / 3
        vol_14d = sum(vols[-14:]) / 14
        highest_14 = max(highs[-14:])
        lowest_14 = min(lows[-14:])
        stoch = 50 if highest_14 == lowest_14 else 100 * (pc - lowest_14) / (highest_14 - lowest_14)
        
        dist_min = ((pl - min_month) / min_month * 100) if min_month > 0 else 999
        
        if (dist_min < 4 and vol_3d >= vol_14d and stoch <= 20 and tno > 20 and bvol <= 100000):
            res_f5.append(cand["symbol"])

        # ----------------------------------
        # فیلتر ۱۲
        # ----------------------------------
        if 1.03 * pl <= pc:
            res_f12.append(cand["symbol"])

        # ----------------------------------
        # فیلتر ۱۶
        # ----------------------------------
        max_month = max(highs)
        drop = ((max_month - pl) / max_month * 100) if max_month > 0 else 0
        # محاسبه IncrementalVolume
        v_3d_avg = 0
        for v in vols[-4:-1]:
            v_3d_avg = (v_3d_avg + v) / 2
        inc_vol = (tvol >= 3 * v_3d_avg)
        
        if (inc_vol and tvol >= bvol and 6 <= drop <= 12):
            res_f16.append(cand["symbol"])

        # ----------------------------------
        # فیلتر ۲۰ (۴ روز متوالی منفی)
        # ----------------------------------
        if len(closes) >= 5:
            if closes[-5] > closes[-4] > closes[-3] > closes[-2] > closes[-1]:
                res_f20.append(cand["symbol"])

    # ساخت گزارش
    msg = f"📊 اسکن ۴ فیلتر خانه سرمایه\n🕒 زمان: {now}\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"

    msg += f"\n🔹 فیلتر ۵ (کف ماهانه + استوکاستیک):\n"
    msg += " | ".join(res_f5) if res_f5 else "موردی یافت نشد."

    msg += f"\n\n🔹 فیلتر ۱۲ (اختلاف ۳٪ قیمت پایانی):\n"
    msg += " | ".join(res_f12) if res_f12 else "موردی یافت نشد."

    msg += f"\n\n🔹 فیلتر ۱۶ (اصلاح ۶-۱۲٪ + حجم):\n"
    msg += " | ".join(res_f16) if res_f16 else "موردی یافت نشد."

    msg += f"\n\n🔹 فیلتر ۲۰ (۴ روز منفی متوالی):\n"
    msg += " | ".join(res_f20) if res_f20 else "موردی یافت نشد."

    msg += "\n\n━━━━━━━━━━━━━━━━━━\n"
    msg += "⚠️ این گزارش تحلیلی است و توصیه قطعی خرید نیست."
    
    send_to_bale(msg)
    print("گزارش ارسال شد.")

if __name__ == "__main__":
    main()
