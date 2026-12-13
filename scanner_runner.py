# scanner_runner.py
import csv
import logging
import os
import json
import requests
from config import BALE_TOKEN, BALE_CHAT_ID, UNIVERSE_FILE, STATE_FILE
from bourseyar_v7 import get_market_watch, get_daily_history, golden_filter

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

def send_to_bale(text):
    url = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    payload = {"chat_id": BALE_CHAT_ID, "text": text, "parse_mode": "HTML"}
    try:
        requests.post(url, json=payload, timeout=15)
    except Exception as e:
        logging.error(f"Bale error: {e}")

def load_universe():
    # خواندن ۷۵۴ نماد از فایل CSV
    symbols = []
    try:
        with open(UNIVERSE_FILE, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                # فرض بر این است که ستون نماد در CSV نام 'symbol' یا 'lVal18AFC' دارد
                sym = row.get("symbol") or row.get("lVal18AFC") or row.get("نماد")
                if sym: symbols.append(sym.strip())
    except FileNotFoundError:
        logging.error(f"File {UNIVERSE_FILE} not found!")
    return set(symbols)

def load_state():
    # برای جلوگیری از ارسال سیگنال تکراری در یک روز
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_state(signals):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(list(signals), f)

def main():
    universe = load_universe()
    if not universe:
        return
        
    logging.info(f"Loaded {len(universe)} symbols from CSV.")
    
    # دریافت دیده‌بان
    mw_data = get_market_watch()
    
    # فیلتر کردن مارکت واچ بر اساس فایل CSV
    selected = [r for r in mw_data if r.get("lVal18AFC") in universe]
    logging.info(f"Matched {len(selected)} symbols in today's market watch.")

    # وضعیت بازار (فعلاً ساده شده - می‌توانید شاخص کل را از API بگیرید)
    # برای اجرای واقعی، این متغیر را با بررسی شاخص کل (بالاتر از EMA200) ست کنید
    market_regime = {"is_bullish": True} 

    signals = []
    for row in selected:
        sym = row.get("lVal18AFC")
        hist = get_daily_history(row["insCode"], 60)
        sig = golden_filter(sym, hist, row, market_regime)
        if sig:
            signals.append(sig)

    # بررسی سیگنال‌های جدید (که قبلاً ارسال نشده‌اند)
    old_signals = load_state()
    new_signals = [s for s in signals if s["symbol"] not in old_signals]
    
    if new_signals:
        msg = "🎯 <b>سیگنال‌های طلایی جدید:</b>\n\n"
        for s in new_signals:
            msg += f"📈 <b>{s['symbol']}</b> | قیمت: {s['price']:,}\n"
            msg += f"حد ضرر: {s['stop_loss']:,} | ATR%: {s['atr_pct']}\n\n"
        
        send_to_bale(msg)
        
        # ذخیره سیگنال‌های ارسال شده
        old_signals.update([s["symbol"] for s in new_signals])
        save_state(old_signals)
        logging.info(f"Sent {len(new_signals)} new signals to Bale.")
    else:
        logging.info("No new signals.")

if __name__ == "__main__":
    main()
