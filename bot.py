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
    print(f"[{datetime.now():%H:%M}] شروع اسکن گروه فلزات اساسی...")
    
    try:
        r = requests.get(f"{TSETMC}/ClosingPrice/GetMarketWatch", headers=HEADERS, timeout=20)
        r.raise_for_status()
        market_data = r.json().get("marketwatch", [])
    except Exception as e:
        print("خطا در دریافت داده از بورس:", e)
        return

    # لیست نام نمادهای معروف گروه فلزات اساسی
    metals_keywords = ["فولاد", "فخوز", "ذوب", "شپنا", "فایرا", "هرمز", "کاوه", "فسازان", "فاسمین", "فمراد", "فنورد"]

    signals = []
    
    for it in market_data:
        try:
            symbol = str(it.get("lva", ""))
            if not symbol:
                continue

            # بررسی اینکه آیا نام نماد شامل کلمات کلیدی فلزات است یا نه
            is_metal = any(keyword in symbol for keyword in metals_keywords)

            if is_metal:
                pl = float(it.get("pDrCotVal") or 0)
                tvol = float(it.get("qtTotTran") or 0)
                
                # فقط نمادهایی که معامله شده‌اند (حجم بیشتر از صفر)
                if tvol > 0:
                    signals.append({
                        "symbol": symbol,
                        "pl": pl,
                        "tvol": tvol
                    })
                
        except Exception:
            continue

    if not signals:
        print("سیگنالی یافت نشد.")
        send_bale("🔍 اسکن انجام شد. هیچ نمادی از گروه فلزات اساسی پیدا نشد.")
        return

    msg = f"🚀 نمادهای گروه فلزات اساسی\nتعداد: {len(signals)} نماد\n\n"
    # مرتب‌سازی بر اساس حجم معاملات (بزرگترین‌ها اول)
    signals.sort(key=lambda x: x["tvol"], reverse=True)
    
    for s in signals:
        msg += (
            f"📈 {s['symbol']}\n"
            f"قیمت: {s['pl']:,.0f} | حجم: {s['tvol']:,.0f}\n\n"
        )
    
    send_bale(msg)
    print(f"📨 {len(signals)} نماد به بله ارسال شد.")

if __name__ == "__main__":
    run()
