def main():
    start_time = time.time()
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d - %H:%M")
    logging.info("BOURSEYAR START: %s", now)

    try: market = fetch_market()
    except Exception as e:
        send_bale("❌ خطای دریافت اطلاعات بازار TSETMC\n\n" + str(e))
        raise

    if not market:
        send_bale("❌ پاسخ بازار TSETMC خالی است.")
        raise RuntimeError("Empty MarketWatch")

    stocks = filter_stocks(market)
    
    # 🛠️ ۱. مرتب‌سازی بر اساس ارزش معاملات و محدودیت سخت‌گیرانه به ۸۰۰ سهم
    stocks.sort(key=lambda x: x.get("qtc", 0), reverse=True)
    stocks = stocks[:800] # سخت‌گیری: فقط ۸۰۰ سهم برتر بررسی می‌شوند

    if not stocks:
        send_bale("⚠️ هیچ سهمی از فیلتر عبور نکرد.")
        raise RuntimeError("No stocks passed filter")

    results, errors = [], 0
    failed_reasons = {"no_history": 0, "api_error": 0, "other": 0}

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(analyze_symbol, stock): stock for stock in stocks}
        
        for future in concurrent.futures.as_completed(futures):
            stock = futures[future]
            try:
                result = future.result()
                if result: 
                    results.append(result)
                else: 
                    errors += 1
                    failed_reasons["no_history"] += 1 # دلیل: تاریخچه کافی نبوده
            except Exception as e:
                errors += 1
                failed_reasons["api_error"] += 1 # دلیل: خطای شبکه یا API
                logging.warning(f"ERROR {stock['symbol']}: {str(e)}")

    results.sort(key=lambda x: x["score"], reverse=True)
    early = [x for x in results if x["opportunity"] == "شروع روند صعودی"]
    continuation = [x for x in results if x["opportunity"] == "ادامه روند صعودی"]
    watching = [x for x in results if x["opportunity"] in ["روند صعودی در حال بررسی", "آماده تغییر روند - تأیید نشده", "نامشخص / بررسی"]]
    strong = [x for x in results if x["score"] >= STRONG_SCORE]
    elapsed = round(time.time() - start_time, 1)

    msg = (
        "🧠 بورس‌یار | شکار هوشمند سهام\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 زمان: {now}\n\n"
        f"🔍 نمادهای دریافتی: {len(market)}\n"
        f"📊 سهام بررسی‌شده (۸۰۰ برتر): {len(stocks)}\n"
        f"✅ تحلیل موفق: {len(results)}\n"
        f"⚠️ تحلیل ناموفق: {errors}\n"
        f"   ↳ عدم تاریخچه کافی: {failed_reasons['no_history']}\n"
        f"   ↳ خطای شبکه/API: {failed_reasons['api_error']}\n\n"
        "🎯 نتایج شکار:\n"
        f"🟢 شروع روند: {len(early)}\n"
        f"🚀 ادامه روند: {len(continuation)}\n"
        f"👀 نیازمند بررسی: {len(watching)}\n"
        f"🏆 امتیاز بالای ۸۰: {len(strong)}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
    )

    selected = [x for x in results if x["score"] >= MIN_SCORE][:15]

    if selected:
        msg += "🏆 رتبه‌بندی فرصت‌ها:\n\n"
        for rank, item in enumerate(selected, 1):
            money = item["money"]
            structure = item["structure"]
            targets = item["targets"]
            icon = "🚀" if item["score"] >= 80 else "🟢" if item["score"] >= 65 else "👀"

            msg += (
                f"{icon} رتبه {rank}: {item['symbol']}\n"
                f"🏭 گروه صنعت: {item['industry']}\n"
                f"⭐ امتیاز: {item['score']}/99\n"
                f"🎯 نوع فرصت: {item['opportunity']}\n"
                f"💵 قیمت: {item['price']:,.0f}\n\n"
                f"💰 امتیاز شروع: {item['start']}\n"
                f"📈 امتیاز ادامه: {item['trend']}\n"
                f"💸 وضعیت پول: {money['status']}\n"
                f"💵 خالص پول حقیقی: {money['net_money']/1e10:,.2f} میلیارد تومان\n"
                f"⚖️ قدرت خریدار: {money['power']:.2f}\n"
                f"📊 RSI: {item['momentum']['rsi']:.1f}\n"
                f"🔥 سوپرترند: {'صعودی' if item['supertrend']['trend'] == 1 else 'نزولی'}\n"
                f"📊 نسبت حجم: {structure['volume_ratio']:.2f}\n"
                f"📍 فاصله تا سقف ۲۰ روزه: {structure['distance']:.2f}%\n\n"
                "🎯 اهداف قیمتی:\n"
                f"هدف اول: {targets['target1']:,.0f}\n"
                f"هدف دوم: {targets['target2']:,.0f}\n"
                f"هدف سوم: {targets['target3']:,.0f}\n"
                f"🛑 حد ضرر: {targets['stop']:,.0f}\n"
                f"📈 ظرفیت تا هدف سوم: {item['growth']:.2f}%\n"
            )
            if not money["valid"]: msg += "⚠️ اطلاعات پول حقیقی معتبر نیست.\n"
            msg += "━━━━━━━━━━━━━━━━━━\n"
    else:
        msg += "🔍 هیچ فرصت واجد شرایطی پیدا نشد.\n"

    msg += (
        "\n📌 موتورهای تحلیلی:\n"
        "💰 ورود و خروج پول حقیقی\n"
        "⚡ مومنتوم و MACD\n"
        "📊 RSI\n"
        "🔥 سوپرترند\n"
        "🎯 شکار سهام جامانده\n"
        "🚀 شکار ادامه روند\n"
        "📐 تارگت فیبوناچی و مقاومت\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"⏱ زمان اسکن: {elapsed} ثانیه\n"
        "🧠 BourseYar Smart Hunter"
    )

    logging.info("SCAN FINISHED")
    if not send_bale(msg): raise RuntimeError("BALE SEND FAILED")
