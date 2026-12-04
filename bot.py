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
    print(f"[{datetime.now():%H:%M}] شروع اسکن گروه فلزات اساسی (cs=27)...")
    
    try:
        r = requests.get(f"{TSETMC}/ClosingPrice/GetMarketWatch", headers=HEADERS, timeout=20)
        r.raise_for_status()
        market_data = r.json().get("marketwatch", [])
    except Exception as e:
        print("خطا در دریافت داده از بورس:", e)
        return

    signals = []
    debug_printed = 0
    
    for it in market_data:
        try:
            symbol = it.get("lva", "ناشناس")
            
            # دریافت کد گروه صنعتی (cs)
            # در API ممکن است عدد باشد یا رشته
            cs = it.get("cs") 
            
            # چاپ ۵ نماد اول برای بررسی اینکه آیا فیلد cs وجود دارد یا نه
            if debug_printed < 5:
                print(f"دیباگ - نماد: {symbol} | کد گروه (cs): {cs}")
                debug_printed += 1

            # شرط فیلتر: کد گروه باید 27 باشد (فلزات اساسی)
            if cs == 27 or cs == "27":
                pl = float(it.get("pDrCotVal") or 0)
                pc = float(it.get("pClosing") or 0)
                tvol = float(it.get("qtTotTran") or 0)
                
                signals.append({
                    "symbol": symbol,
                    "pl": pl,
                    "pc": pc,
                    "tvol": tvol
                })
                
        except Exception as e:
            continue

    if not signals:
        print("سیگنالی یافت نشد.")
        send_bale("🔍 اسکن انجام شد. هیچ نمادی از گروه فلزات اساسی (cs=27) پیدا نشد.\nلطفاً لاگ‌های گیت‌هاب را بررسی کنید تا ببینیم فیلد cs چه مقداری برمی‌گرداند.")
        return

    msg = f"🚀 نمادهای گروه فلزات اساسی (cs=27)\nتعداد: {len(signals)} نماد\n\n"
    for s in signals:
        msg += (
            f"📈 {s['symbol']}\n"
            f"قیمت: {s['pl']:,.0f} | حجم: {s['tvol']:,.0f}\n\n"
        )
    
    send_bale(msg)
    print(f"📨 {len(signals)} نماد به بله ارسال شد.")

if __name__ == "__main__":
    run()
