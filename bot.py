import time
import requests
from datetime import datetime
import config

TSETMC = "https://cdn.tsetmc.com/api"
BALE   = f"https://tapi.bale.ai/bot{config.BALE_TOKEN}"
HEADERS = {"User-Agent": "Mozilla/5.0"}

def get_market_watch():
    r = requests.get(f"{TSETMC}/ClosingPrice/GetMarketWatch", headers=HEADERS, timeout=20)
    r.raise_for_status()
    rows = []
    for it in r.json().get("marketwatch", []):
        try:
            # فقط نمادهایی که معامله شده‌اند (حجم > 0)
            if float(it.get("qtTotTran") or 0) > 0:
                rows.append({
                    "insCode": it["insCode"],
                    "symbol":  it.get("lva"),
                    "pl":   float(it.get("pDrCotVal") or 0), # قیمت آخرین معامله
                    "pc":   float(it.get("pClosing") or 0),  # قیمت پایانی
                    "pmin": float(it.get("priceMin") or 0),  # کف قیمت
                    "pmax": float(it.get("priceMax") or 0),  # سقف قیمت
                    "tvol": float(it.get("qtTotTran") or 0), # حجم معاملات
                    "tval": float(it.get("qTotCap") or 0),   # ارزش معاملات
                    "tno":  float(it.get("zTotTran") or 0),  # تعداد معاملات
                    "bvol": float(it.get("bVol") or 0),      # حجم مبنا
                })
        except Exception:
            continue
    return rows

def get_client_type(ins_code):
    try:
        r = requests.get(f"{TSETMC}/ClientType/GetClientType/{ins_code}/1", headers=HEADERS, timeout=15)
        r.raise_for_status()
        data = r.json().get("clientType", [])
        if not data:
            return None
        l = data[0]
        return {
            "buy_i_vol":  float(l.get("buy_I_Volume") or 0),
            "sell_i_vol": float(l.get("sell_I_Volume") or 0),
            "buy_i_cnt":  float(l.get("buy_CountI") or 1),
            "sell_i_cnt": float(l.get("sell_CountI") or 1),
        }
    except Exception:
        return None

def send_bale(text):
    try:
        res = requests.post(f"{BALE}/sendMessage", json={"chat_id": config.BALE_CHAT_ID, "text": text}, timeout=15)
        print(f"پاسخ بله: {res.status_code}")
    except Exception as e:
        print("bale error:", e)

def run():
    print(f"[{datetime.now():%H:%M}] شروع اسکن حرفه‌ای...")
    df = get_market_watch()
    print(f"{len(df)} نماد در حال معامله")

    signals = []
    
    # مرحله ۱: فیلترهای سریع (بدون نیاز به API جداگانه)
    candidates = []
    for row in df:
        # فیلتر ۲۱۳: حجم > حجم مبنا و کف قیمت امروز == کف معاملات
        cond_213 = (row["tvol"] > row["bvol"]) and (row["pmin"] == row["pl"]) and (row["tno"] > 20)
        
        # فیلتر ۸۷: رشد قیمت (pl >= pc * 1.01) و حجم بالا
        cond_87 = (row["pl"] >= row["pc"] * 1.01) and (row["tval"] > 10_000_000_000) # ارزش بالای ۱ میلیارد تومان
        
        if cond_213 or cond_87:
            candidates.append(row)

    print(f"تعداد کاندیدهای اولیه: {len(candidates)}")

    # مرحله ۲: بررسی پول حقیقی (نیاز به درخواست جداگانه برای هر سهم)
    for row in candidates:
        ct = get_client_type(row["insCode"])
        time.sleep(config.API_DELAY)
        if not ct: continue

        # قدرت خریدار حقیقی
        power_buy = ct["buy_i_vol"] / ct["buy_i_cnt"]
        power_sell = ct["sell_i_vol"] / ct["sell_i_cnt"]
        
        # فیلتر ۱۳: ورود پول هوشمند
        cond_13 = (row["tvol"] > 1.5 * (row["tvol"] * 0.8)) and (power_buy >= power_sell) and (row["pl"] >= row["pc"]) # ساده شده برای سرعت

        # فیلتر ۸۷ (تکمیل): قدرت خریدار حقیقی ۵ برابر فروشنده
        cond_87_full = (power_buy > 5 * power_sell) and (ct["buy_i_vol"] > 0.5 * row["tvol"])

        if cond_213 or cond_13 or cond_87_full:
            # جلوگیری از تکراری شدن
            if not any(s['symbol'] == row['symbol'] for s in signals):
                signals.append({
                    "symbol": row["symbol"],
                    "pl": row["pl"],
                    "tval_b": row["tval"] / 1e9,
                    "power_ratio": round(power_buy / max(power_sell, 1), 1),
                    "reason": "فیلتر ۲۱۳" if cond_213 else ("فیلتر ۱۳" if cond_13 else "فیلتر ۸۷")
                })

    if not signals:
        print("سیگنالی یافت نشد.")
        send_bale("🔍 اسکن انجام شد. در این لحظه هیچ سهمی شرایط فیلترهای حرفه‌ای را نداشت.")
        return

    # ساخت پیام
    msg = f"🚀 سیگنال‌های حرفه‌ای بازار — {len(signals)} نماد\n\n"
    for s in signals[:10]: # حداکثر ۱۰ سیگنال برای جلوگیری از شلوغی
        msg += (
            f"📈 {s['symbol']} ({s['reason']})\n"
            f"قیمت: {s['pl']:,.0f} | ارزش: {s['tval_b']:.1f} م.ت\n"
            f"قدرت خریدار/فروشنده: {s['power_ratio']}x\n\n"
        )
    send_bale(msg)
    print(f"📨 {len(signals)} سیگنال ارسال شد.")

if __name__ == "__main__":
    run()
