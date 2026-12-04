import time
import requests
import pandas as pd
from datetime import datetime
import config

TSETMC = "https://cdn.tsetmc.com/api"
BALE   = f"https://tapi.bale.ai/bot{config.BALE_TOKEN}"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def get_market_watch():
    r = requests.get(f"{TSETMC}/ClosingPrice/GetMarketWatch",
                     headers=HEADERS, timeout=20)
    r.raise_for_status()
    rows = []
    for it in r.json().get("marketwatch", []):
        try:
            rows.append({
                "insCode": it["insCode"],
                "symbol":  it.get("lva"),
                "close":   float(it.get("pDrCotVal") or 0),
                "volume":  float(it.get("qtTotTran") or 0),
                # اصلاح محاسبه ارزش در صورتی که سایت عدد صفر بدهد
                "value":   float(it.get("qTotTran5J") or (float(it.get("qtTotTran") or 0) * float(it.get("pDrCotVal") or 0))),
            })
        except Exception:
            continue
    return pd.DataFrame(rows)


def get_history(ins_code, days=30):
    r = requests.get(f"{TSETMC}/ClosingPrice/GetClosingPriceDailyList/{ins_code}/0",
                     headers=HEADERS, timeout=20)
    r.raise_for_status()
    data = r.json().get("closingPriceDaily", [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    if "dEven" in df.columns:
        df = df.sort_values("dEven").tail(days)
    return df


def get_client_type(ins_code):
    r = requests.get(f"{TSETMC}/ClientType/GetClientType/{ins_code}/1",
                     headers=HEADERS, timeout=20)
    r.raise_for_status()
    data = r.json().get("clientType", [])
    if not data:
        return None
    latest = data[0]
    return {
        "buy_i_vol":  float(latest.get("buy_I_Volume") or 0),
        "sell_i_vol": float(latest.get("sell_I_Volume") or 0),
    }


def evaluate(row):
    close, volume, value = row["close"], row["volume"], row["value"]
    if value < config.MIN_VALUE_RIAL or close <= 0 or volume <= 0:
        return False, {}

    try:
        hist = get_history(row["insCode"], days=config.MA_PERIOD + 5)
        time.sleep(config.API_DELAY)
    except Exception:
        return False, {}

    if len(hist) < config.MA_PERIOD + 1:
        return False, {}

    closes = hist["pDrCotVal"].astype(float).tolist()
    highs  = hist["priceMax"].astype(float).tolist()
    vols   = hist["qtTotTran"].astype(float).tolist()

    past_closes = closes[-(config.MA_PERIOD + 1):-1]
    past_highs  = highs [-(config.MA_PERIOD + 1):-1]
    past_vols   = vols  [-config.MA_PERIOD:]

    ma20        = sum(past_closes) / len(past_closes)
    high20_prev = max(past_highs)
    vol_ma20    = sum(past_vols) / len(past_vols)

    if close <= high20_prev or close <= ma20:
        return False, {}
    if vol_ma20 == 0 or volume <= config.VOLUME_MULTIPLIER * vol_ma20:
        return False, {}

    try:
        ct = get_client_type(row["insCode"])
        time.sleep(config.API_DELAY)
    except Exception:
        return False, {}
    if not ct:
        return False, {}

    buy_i_val  = ct["buy_i_vol"]  * close
    sell_i_val = ct["sell_i_vol"] * close
    mf_ratio   = (buy_i_val - sell_i_val) / value

    if mf_ratio <= config.MONEY_FLOW_MIN:
        return False, {}
    if sell_i_val == 0 or buy_i_val <= config.BUY_SELL_RATIO * sell_i_val:
        return False, {}

    return True, {
        "symbol":       row["symbol"],
        "close":        close,
        "volume_ratio": volume / vol_ma20,
        "mf_ratio":     mf_ratio,
        "value_b":      value / 1e9,
    }


def send_bale(text):
    try:
        requests.post(f"{BALE}/sendMessage", json={
            "chat_id":    config.BALE_CHAT_ID,
            "text":       text,
            "parse_mode": "HTML",
        }, timeout=15)
    except Exception as e:
        print("bale error:", e)


def run():
    print(f"[{datetime.now():%H:%M}] شروع اسکن")
    df = get_market_watch()
    print(f"{len(df)} نماد")

    signals = []
    for _, row in df.iterrows():
        try:
            ok, info = evaluate(row)
            if ok:
                signals.append(info)
                print(f"✅ {info['symbol']}")
        except Exception as e:
            print(f"error {row.get('symbol')}: {e}")

    if not signals:
        print("سیگنالی نیست")
        return

    msg = f"🚀 <b>سیگنال ترکیبی</b> — {len(signals)} نماد\n\n"
    for s in signals:
        msg += (
            f"📈 <b>{s['symbol']}</b>\n"
            f"قیمت: {s['close']:,.0f}\n"
            f"حجم/میانگین: {s['volume_ratio']:.1f}x\n"
            f"پول حقیقی: {s['mf_ratio']*100:+.1f}%\n"
            f"ارزش: {s['value_b']:.1f} م.ت\n\n"
        )
    send_bale(msg)
    print(f"📨 {len(signals)} سیگنال ارسال شد")


# ==========================================
# این بخش تست است. به جای اسکن بازار، پیام تست می‌فرستد
# ==========================================
if __name__ == "__main__":
    print("=== شروع تست نهایی ===")
    print("در حال ارسال پیام تست به بله...")
    
    send_bale("🚀 <b>تست موفقیت‌آمیز!</b>\nاتصال ربات به بله کاملاً درست کار می‌کند.\nاگر این پیام را می‌بینید، یعنی توکن و چت آیدی شما صحیح است.")
    
    print("پیام ارسال شد.")
