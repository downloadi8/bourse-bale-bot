# config.py
import os

# --- تنظیمات بله ---
BALE_TOKEN = os.getenv("BALE_TOKEN", "توکن_ربات_خود_را_اینجا_بگذارید")
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "آیدی_چت_شما")

# --- تنظیمات مسیرها ---
UNIVERSE_FILE = "equity_universe.csv"
STATE_DIR = "state"
STATE_FILE = os.path.join(STATE_DIR, "last_signals.json")

# --- تنظیمات فیلتر (طلایی) ---
MIN_VALUE_TOMAN = 2_000_000_000  # حداقل ارزش معاملات روزانه (۲ میلیارد تومان)
MIN_HISTORY_DAYS = 25
ATR_MIN = 1.0
ATR_MAX = 6.0
