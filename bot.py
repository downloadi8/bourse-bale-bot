import os
import sys
import time
import requests
import pandas as pd
import numpy as np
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

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "application/json"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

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
    except: return 0.0

def format_billions(value):
    if value >= 1_000_000_000: return f"{value / 1_000_000_000:.1f} B"
    if value >= 1_000_000: return f"{value / 1_000_000:.1f} M"
    return f"{value:,.0f}"

def is_allowed_instrument(symbol, name, yval):
    text = (symbol + " " + name).replace("ي", "ی").replace("ك", "ک")
    forbidden = ["حق تقدم", "اخزا", "اوراق", "آتی", "اختیار", "صکوک", "TAL"]
    if any(kw in text for kw in forbidden): return False
    if yval == "300" or "صندوق" in text or "تسه" in text or "کالا" in text: return True
    return True

def fetch_market():
    try:
        res = SESSION.get(TSETMC_URL, timeout=20)
        return res.json().get("marketwatch", [])
    except: return []

def fetch_history(ins_code):
    try:
        res = SESSION.get(HISTORY_URL.format(ins_code), timeout=15)
        data = res.json().get("closingPriceDaily", [])
        return sorted(data, key=lambda x: x.get("dEven", 0))
    except: return []

def fetch_flow(ins_code):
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

def send_bale(text):
    if not BALE_TOKEN or not BALE_CHAT_ID: return
    for i in range(0, len(text), 3900):
        try: requests.post(BALE_URL, json={"chat_id": BALE_CHAT_ID, "text": text[i:i+3900]}, timeout=15)
        except: pass

# ==========================================
# محاسبه SuperTrend
# ==========================================
def calc_supertrend(df, period=10, multiplier=3.0):
    hl2 = (df['high'] + df['low']) / 2
    tr = np.maximum(df['high'] - df['low'], 
                    np.maximum(abs(df['high'] - df['close'].shift(1)), 
                               abs(df['low'] - df['close'].shift(1))))
    atr = tr.rolling(period).mean()
    upper = hl2 + multiplier * atr
    lower = hl2 - multiplier * atr
    
    trend = np.ones(len(df))
    for i in range(1, len(df)):
        if df['close'][i] > upper[i-1]:
            trend[i] = 1
        elif df['close'][i] < lower[i-1]:
            trend[i] = -1
        else:
            trend[i] = trend[i-1]
            if trend[i] == 1 and lower[i] < lower[i-1]: lower[i] = lower[i-1]
            if trend[i] == -1 and upper[i] > upper[i-1]: upper[i] = upper[i-1]
    
    df['supertrend'] = np.where(trend == 1, lower, upper)
    df['st_dir'] = trend
    return df

def main():
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    start_time = time.time()
    
    raw_market = fetch_market()
    if not raw_market: return

    # مرحله ۱: دریافت بازار و فیلتر اولیه
    candidates = []
    for item in raw_market:
        sym = str(item.get("lva") or "").strip()
        name = str(item.get("lvc") or "").strip()
        yval = str(item.get("yVal") or "").strip()
        if not is_allowed_instrument(sym, name, yval): continue
        
        pdv = to_number(item.get("pdv") or item.get("pDrCotVal"))
        qtc = to_number(item.get("qtc") or item.get("qTotCap"))
        if not sym or pdv <= 0 or qtc < 500_000_000: continue
        
        cs_code = int(to_number(item.get("cs") or item.get("csv") or 0))
        candidates.append({
            "symbol": sym, "insCode": item.get("insCode"), 
            "pdv": pdv, "sector": SECTOR_MAP.get(cs_code, "سایر گروه‌ها")
        })

    candidates = candidates[:400]
    scanned_count = 0
    sector_signals = defaultdict(list)

    for cand in candidates:
        if time.time() - start_time > 240: break
        scanned_count += 1
        
        hist = fetch_history(cand["insCode"])
        time.sleep(0.02)
        if len(hist) < 60: continue

        df = pd.DataFrame({
            "high": [to_number(h.get("priceMax") or h.get("pmx")) for h in hist[-60:]],
            "low": [to_number(h.get("priceMin") or h.get("pmn")) for h in hist[-60:]],
            "close": [to_number(h.get("pClosing") or h.get("pcl")) for h in hist[-60:]]
        })
        df = calc_supertrend(df, period=10, multiplier=3.0)
        
        # مرحله ۲: بررسی جریان پول حقیقی (بررسی پول)
        flow = fetch_flow(cand["insCode"])
        time.sleep(0.02)
        if not flow or flow["sell_i_cnt"] == 0 or flow["buy_i_cnt"] == 0: continue
        buyer_power = (flow["buy_i_vol"] / flow["buy_i_cnt"]) / (flow["sell_i_vol"] / flow["sell_i_cnt"])
        if buyer_power < 1.1: continue

        # مرحله ۳: مومنتوم
        closes = df['close'].values
        momentum = (closes[-1] - closes[-10]) / closes[-10] * 100
        if momentum <= 0: continue

        # مرحله ۴: سوپرترند
        if df['st_dir'].iloc[-1] != 1: continue
        
        # مرحله ۵: شکار نهایی (امتیازدهی)
        score = round(buyer_power * 10 + momentum, 1)
        sector_signals[cand["sector"]].append({
            "symbol": cand["symbol"], "price": cand["pdv"],
            "buyer_power": round(buyer_power, 2), "momentum": round(momentum, 2),
            "score": score, "st_val": df['supertrend'].iloc[-1]
        })

    # خروجی نهایی
    msg = f"🎯 شکار هوشمند سهام (SuperTrend + Momentum + Money Flow)\n"
    msg += f"🕒 زمان: {now}\n🔍 بررسی‌شده: {scanned_count} نماد\n"
    msg += "━━━━━━━━━━━━━━━━━━\n"

    if not sector_signals:
        msg += "\n⚠️ در این اسکن هیچ نمادی شرایط نهایی را نداشت."
    else:
        for sector, stocks in sector_signals.items():
            msg += f"\n📌 {sector}:\n"
            stocks.sort(key=lambda x: x["score"], reverse=True)
            for s in stocks[:3]: # نمایش ۳ سهم برتر هر صنعت
                msg += f"  🔹 {s['symbol']} | قیمت: {format_billions(s['price'])}\n"
                msg += f"     قدرت خریدار: {s['buyer_power']}x | مومنتوم: {s['momentum']}% | امتیاز: {s['score']}\n"

    msg += "\n⚠️ حد ضرر: قرارگیری قیمت زیر خط سوپرترند (سبز)"
    send_bale(msg)

if __name__ == "__main__":
    main()
