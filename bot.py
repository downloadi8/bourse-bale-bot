import requests
from datetime import datetime
import config

TSETMC = "https://cdn.tsetmc.com/api"
BALE   = f"https://tapi.bale.ai/bot{config.BALE_TOKEN}"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/113.0.0.0 Safari/537.36"}

def send_bale(text):
    try:
        res = requests.post(f"{BALE}/sendMessage", json={
            "chat_id": config.BALE_CHAT_ID, 
            "text": text
        }, timeout=15)
        print(f"پاسخ بله: {res.status_code}")
    except Exception as e:
        print("bale error:", e)

def run():
    print(f"[{datetime.now():%H:%M}] شروع اسکن فیلتر پیش‌بینی بازار...")
    
    try:
        r = requests.get(f"{TSETMC}/ClosingPrice/GetMarketWatch", headers=HEADERS, timeout=20)
        r.raise_for_status()
        market_data = r.json().get("marketwatch", [])
    except Exception as e:
        print("خطا در دریافت داده از بورس:", e)
        return

    signals = []
    
    for it in market_data:
        try:
            # استخراج متغیرها از API
            tno = float(it.get("zTotTran") or 0)        # تعداد معاملات
            tvol = float(it.get("qtTotTran") or 0)      # حجم معاملات
            bvol = float(it.get("bVol") or 0)           # حجم مبنا
            pl = float(it.get("pDrCotVal") or 0)        # قیمت آخرین معامله
            pc = float(it.get("pClosing") or 0)         # قیمت پایانی
            py = float(it.get("priceYesterday") or 0)   # قیمت پایانی دیروز
            eps = float(it.get("eps") or 0)             # EPS (سود هر سهم)
            
            # محاسبه درصد تغییرات (plp و pcp)
            if py > 0:
                plp = ((pl - py) / py) * 100  # درصد تغییر آخرین قیمت
                pcp = ((pc - py) / py) * 100  # درصد تغییر قیمت پایانی
            else:
                continue # اگر قیمت دیروز صفر باشد، نماد معامله نشده است

            # اعمال دقیق فیلتر: (tno)>50 && (tvol)>(bvol) && (bvol)<=7000000 && (plp)>=(pcp)+1.5 && (eps)>0
            if (tno > 50 and 
                tvol > bvol and 
                bvol <= 7000000 and 
                plp >= (pcp + 1.5) and 
                eps > 0):
                
                signals.append({
                    "symbol": it.get("lva"),
                    "pl": pl,
                    "plp": plp,
                    "pcp": pcp,
                    "tno": tno
                })
                
        except Exception:
            continue

    if not signals:
        print("سیگنالی یافت نشد.")
        send_bale("🔍 اسکن انجام شد. در این لحظه هیچ سهمی شرایط فیلتر «پیش‌بینی بازار فردا» را نداشت.")
        return

    # ساخت پیام برای بله
    msg = f"🚀 سیگنال‌های فیلتر (پیش‌بینی بازار فردا) — {len(signals)} نماد\n\n"
    for s in signals[:15]: # نمایش حداکثر ۱۵ نماد
        msg += (
            f"📈 {s['symbol']}\n"
            f"قیمت آخرین: {s['pl']:,.0f} (رشد: {s['plp']:.1f}%)\n"
            f"تعداد معاملات: {s['tno']:,.0f}\n\n"
        )
    
    send_bale(msg)
    print(f"📨 {len(signals)} سیگنال به بله ارسال شد.")

if __name__ == "__main__":
    run()
