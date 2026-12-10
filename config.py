pip install requests
export BALE_TOKEN="..."
export BALE_CHAT_ID="..."

python bot.py            # اسکن و ارسال به بله
python bot.py --dry      # اسکن و چاپ در ترمینال، بدون ارسال
python bot.py --backtest # خودآزمایی روی تاریخچه (ستون فنی)
python bot.py --fields   # چاپ نام فیلدهای واقعی API برای عیب‌یابی
