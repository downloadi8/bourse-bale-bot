# -*- coding: utf-8 -*-
"""
BOURSEYAR LIVE SCANNER
TSETMC -> 11-module analyzer in bourseyar_v7.py -> Bale
Python 3.11 | No secrets are stored in this file.
"""
from __future__ import annotations

import os
import re
import sys
import time
import logging
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests

from bourseyar_v7 import evaluate_combined

BASE = "https://cdn.tsetmc.com/api"
MARKET_URL = f"{BASE}/ClosingPrice/GetMarketWatch"
HISTORY_URL = f"{BASE}/ClosingPrice/GetClosingPriceDailyList/{{}}/60"
CLIENT_ALL_URL = f"{BASE}/ClientType/GetClientTypeAll"
CLIENT_ONE_URL = f"{BASE}/ClientType/GetClientType/{{}}/1/0"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/",
}
TIMEOUT = 22
MAX_WORKERS = 6
MAX_SYMBOLS = int(os.getenv("MAX_SYMBOLS", "752"))
HISTORY_LIMIT = 60
BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()
DRY_RUN = os.getenv("DRY_RUN", "0").lower() in {"1", "true", "yes"}
LOG = logging.getLogger("bourseyar")


def number(row: dict, *keys: str, default: float = 0) -> float:
    for key in keys:
        value = row.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
    return default


def get_json(url: str, params: dict | None = None, attempts: int = 3) -> dict:
    last_error = None
    for attempt in range(attempts):
        try:
            response = requests.get(
                url, params=params, headers=HEADERS, timeout=TIMEOUT
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("پاسخ API از نوع JSON object نیست")
            return data
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"API request failed: {url} | {last_error}")


def unwrap(data: dict, *keys: str):
    for key in keys:
        if key in data:
            return data[key]
    return []


def market_watch() -> list[dict]:
    params = [
        ("market", "0"),
        ("industrialGroup", ""),
        ("paperTypes[0]", "1"), ("paperTypes[1]", "2"),
        ("paperTypes[2]", "3"), ("paperTypes[3]", "4"),
        ("paperTypes[4]", "5"), ("paperTypes[5]", "6"),
        ("paperTypes[6]", "7"), ("paperTypes[7]", "8"),
        ("paperTypes[8]", "9"),
        ("showTraded", "true"),
        ("withBestLimits", "false"),
        ("hEven", "0"),
        ("RefID", "0"),
    ]
    data = get_json(MARKET_URL, params=params)
    rows = unwrap(data, "marketwatch", "marketWatch", "marketWatchDto")
    if isinstance(rows, dict):
        rows = rows.get("marketwatch", rows.get("rows", []))
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(
            "API بازار پاسخ معتبر اما بدون نماد برگرداند؛ احتمال محدودیت IP یا تغییر ساختار API."
        )
    return rows


def nested_instrument(row: dict) -> dict:
    ins = row.get("instrument")
    return ins if isinstance(ins, dict) else {}


def get_symbol(row: dict) -> str:
    ins = nested_instrument(row)
    # TSETMC has returned both verbose and compact column names across API versions.
    value = (
        row.get("lVal18AFC") or row.get("lva") or row.get("l18")
        or row.get("symbol") or row.get("symbolName")
        or ins.get("lVal18AFC") or ins.get("lva") or ins.get("l18")
        or ins.get("symbol") or ""
    )
    return str(value).strip()


def get_inscode(row: dict) -> str:
    ins = nested_instrument(row)
    code = (
        row.get("insCode") or row.get("inscode") or row.get("ins_code")
        or row.get("instrumentCode") or ins.get("insCode")
        or ins.get("inscode") or ins.get("ins_code")
    )
    return str(code).strip() if code else ""


def get_flow(row: dict) -> int:
    ins = nested_instrument(row)
    return int(number(row, "flow", "flowCode", default=number(ins, "flow", "flowCode")))


def is_equity(row: dict) -> bool:
    """Conservative equity-only exclusion; excludes funds, bonds, options and rights."""
    symbol = get_symbol(row)
    ins = nested_instrument(row)
    name = str(
        row.get("lVal30") or row.get("lvc") or row.get("l30") or row.get("name")
        or ins.get("lVal30") or ins.get("lvc") or ins.get("l30") or ""
    )
    text = f"{symbol} {name}".replace("ي", "ی").replace("ك", "ک")
    blocked = (
        "صندوق", "ETF", "اوراق", "اختیار", "گواهی", "اسناد", "تسه",
        "حق تقدم", "ح.ت", "سلف", "آتی", "شاخص"
    )
    if any(term.lower() in text.lower() for term in blocked):
        return False
    if not symbol or not get_inscode(row):
        return False
    flow = get_flow(row)
    if flow and flow not in {1, 2, 4}:
        return False
    # If TSETMC provides a textual paper/instrument type, reject known non-equities.
    type_text = " ".join(
        str(row.get(k, ins.get(k, "")))
        for k in ("paperType", "instrumentType", "cgrValCot", "cGrValCot",
                  "cgrvalcot", "paper_type", "instrument_type")
    ).lower()
    if any(x in type_text for x in ("fund", "etf", "bond", "option", "حق تقدم", "صندوق")):
        return False
    return True


def normalize_market_row(row: dict) -> dict:
    ins = nested_instrument(row)
    merged = dict(ins)
    merged.update(row)
    # The market-watch API uses short field names in some deployments.
    aliases = {
        "pClosing": ("pClosing", "pc"),
        "pDrCotVal": ("pDrCotVal", "pl", "pdv"),
        "priceFirst": ("priceFirst", "pf"),
        "priceMin": ("priceMin", "pMin", "pmin", "pmn"),
        "priceMax": ("priceMax", "pMax", "pmax", "pmx"),
        "priceYesterday": ("priceYesterday", "py"),
        "qTotTran5J": ("qTotTran5J", "qTotTran5", "tvol", "qtottran5j", "qtj"),
        "qTotCap": ("qTotCap", "tval", "qtotcap", "qtc"),
        "zTotTran": ("zTotTran", "tno", "ztottran", "ztt"),
    }
    out = dict(merged)
    for target, keys in aliases.items():
        out[target] = next((merged[k] for k in keys if merged.get(k) is not None), 0)
    return out


def load_equity_universe() -> tuple[list[dict], int]:
    """Load the validated 754-symbol universe stored in this repository."""
    path = os.path.join(os.path.dirname(__file__), "equity_universe.csv")
    if not os.path.exists(path):
        raise RuntimeError("فایل مرجع equity_universe.csv در مخزن پیدا نشد.")
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle))
    if len(records) != 754:
        raise RuntimeError(f"تعداد ردیف‌های Universe باید 754 باشد؛ مقدار فعلی: {len(records)}")
    active = [r for r in records if str(r.get("active", "")).strip().lower() == "yes"]
    if len(active) != 752:
        raise RuntimeError(f"تعداد سهام فعال باید 752 باشد؛ مقدار فعلی: {len(active)}")
    return active, len(records)


def select_candidates(rows: list[dict], universe: list[dict]):
    """Queue every active reference symbol; live market data is optional."""
    market_by_code = {}
    for raw in rows:
        if isinstance(raw, dict):
            code = get_inscode(raw)
            if code:
                market_by_code[code] = raw

    candidates = []
    matched = 0
    missing_market = 0
    live_data_available = 0

    for ref in universe:
        code = str(ref.get("insCode", "")).strip()
        raw = market_by_code.get(code)
        if raw:
            matched += 1
            row = normalize_market_row(raw)
            value = number(row, "qTotCap")
            volume = number(row, "qTotTran5J")
            last = number(row, "pDrCotVal", "pClosing")
            live_ok = value > 0 and volume > 0 and last > 0
            if live_ok:
                live_data_available += 1
            row["_live_data_valid"] = live_ok
        else:
            missing_market += 1
            row = {"_live_data_valid": False}

        row["_symbol"] = str(ref.get("symbol", "")).strip()
        row["_inscode"] = code
        row["_segment"] = str(ref.get("segment", "")).strip()
        candidates.append(row)

    return candidates[:MAX_SYMBOLS], matched, missing_market, live_data_available

def client_type_map() -> dict[str, dict]:
    try:
        data = get_json(CLIENT_ALL_URL)
        rows = unwrap(data, "clientTypeAllDto", "clientTypeAll", "clientType")
        if isinstance(rows, dict):
            rows = list(rows.values())
        result = {}
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    code = row.get("insCode") or row.get("inscode")
                    if code:
                        result[str(code)] = row
        LOG.info("ClientTypeAll: %d نماد دارای داده حقیقی/حقوقی", len(result))
        return result
    except Exception as exc:
        LOG.warning("دریافت گروهی ClientType ناموفق؛ تلاش برای مسیر جایگزین: %s", exc)
        return {}


def fetch_history(inscode: str) -> list[dict]:
    data = get_json(HISTORY_URL.format(inscode))
    rows = unwrap(data, "closingPriceDaily", "closingPriceDailyList")
    if not isinstance(rows, list):
        return []
    # TSETMC returns newest first; analyzer expects newest first.
    return rows[:HISTORY_LIMIT]


def fetch_symbol_data(row: dict, clients: dict[str, dict]):
    code = row["_inscode"]
    hist = fetch_history(code)
    if len(hist) < 25:
        return row, hist, None, None, "تاریخچه کمتر از ۲۵ روز"

    # During trading, use valid live market-watch data. When the market is
    # closed, suspended, or the live row is absent/zero, use the newest
    # valid daily candle returned by TSETMC history.
    if row.get("_live_data_valid"):
        today = normalize_market_row(row)
        source = "داده زنده TSETMC"
        client = clients.get(code)
    else:
        latest = normalize_market_row(hist[0])
        today = latest
        source = "آخرین سابقه تاریخی"
        client = None  # Do not mix undated client-flow data with an older candle.

    last = number(today, "pDrCotVal", "pClosing")
    if last <= 0:
        return row, hist, None, None, "آخرین کندل فاقد قیمت معتبر"

    today["_data_source"] = source
    today["_data_date"] = (
        today.get("dEven") or today.get("DEven") or
        today.get("date") or today.get("dateTime") or "نامشخص"
    )
    return row, hist, client, today, None

def analyze_candidates(candidates: list[dict], clients: dict[str, dict]):
    results = []
    errors = []
    source_counts = {"داده زنده TSETMC": 0, "آخرین سابقه تاریخی": 0}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_symbol_data, row, clients): row for row in candidates}
        for future in as_completed(futures):
            row = futures[future]
            try:
                market_row, history, client, today, err = future.result()
                if err:
                    errors.append((row["_symbol"], err))
                    continue
                source_counts[today.get("_data_source", "نامشخص")] = (
                    source_counts.get(today.get("_data_source", "نامشخص"), 0) + 1
                )
                result = evaluate_combined(history, today, client)
                if result.get("eligible"):
                    result["symbol"] = row["_symbol"]
                    result["insCode"] = row["_inscode"]
                    result["segment"] = row.get("_segment", "")
                    result["data_source"] = today.get("_data_source", "نامشخص")
                    result["data_date"] = today.get("_data_date", "نامشخص")
                    results.append(result)
            except Exception as exc:
                errors.append((row["_symbol"], str(exc)))
    results.sort(
        key=lambda r: (
            r.get("module_hits", 0),
            sum(x.get("weight", 0) for group in r.get("lanes", {}).values() for x in group),
        ),
        reverse=True,
    )
    return results, errors, source_counts

def format_message(results: list[dict], total: int, elapsed: float, errors: list):
    lines = [
        "🔎 بورس‌یار | گزارش شکار سهام",
        f"نمادهای انتخاب‌شده برای بررسی: {total}",
        f"نمادهای تحلیل‌شده واجد شرایط: {len(results)}",
        f"زمان پردازش: {elapsed:.1f} ثانیه",
        f"استفاده از داده زنده: {sum(1 for x in results if x.get('data_source') == 'داده زنده TSETMC')}",
        f"استفاده از آخرین سابقه تاریخی: {sum(1 for x in results if x.get('data_source') == 'آخرین سابقه تاریخی')}",
        f"خطا/داده ناقص: {len(errors)}",
        "━━━━━━━━━━━━━━━━━━",
    ]
    if not results:
        lines.append("در این اجرا نمادی با شروط اولیه و سیگنال قابل گزارش پیدا نشد.")
    for item in results[:25]:
        lines.append(f"\n📌 {item['symbol']} | قیمت: {item.get('price', 0):,.0f}")
        lines.append(f"منبع داده: {item.get('data_source', 'نامشخص')} | تاریخ داده: {item.get('data_date', 'نامشخص')}")
        lines.append(f"فاصله از کف ۶۰روزه: {item.get('distance_from_60d_low_pct', 0)}٪")
        lanes = item.get("lanes", {})
        labels = {
            "A_bottom_hunter": "A شکار کف",
            "B_movement_start": "B شروع حرکت",
            "C_trend_continuation": "C ادامه روند",
            "D_corporate_event": "D رویداد",
        }
        for key, title in labels.items():
            signals = lanes.get(key, [])
            if signals:
                desc = "؛ ".join(
                    f"{s['module']}: {s.get('description', 'سیگنال')}"
                    for s in signals[:3]
                )
                lines.append(f"  {title}: {desc}")
        money = item.get("real_money", {})
        if money.get("available"):
            lines.append(
                f"  قدرت خریدار حقیقی: {money.get('power', 0):.2f} | "
                f"خالص حجم حقیقی: {money.get('net_value', 0)/10:,.0f} تومان"
            )
    lines.append("\n⚠️ خروجی غربالگری است؛ پیش از معامله بررسی نهایی انجام شود.")
    return "\n".join(lines)


def send_bale(message: str):
    if DRY_RUN:
        print(message)
        return True
    if not BALE_TOKEN or not BALE_CHAT_ID:
        raise RuntimeError("Secretهای BALE_TOKEN یا BALE_CHAT_ID در GitHub Actions تنظیم نشده‌اند.")
    url = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": BALE_CHAT_ID, "text": message},
        headers={"User-Agent": HEADERS["User-Agent"]},
        timeout=TIMEOUT,
    )
    try:
        payload = response.json()
    except Exception:
        payload = {"description": response.text[:300]}
    if not response.ok or payload.get("ok") is False:
        # Never print token or full request URL.
        raise RuntimeError(
            f"ارسال به بله ناموفق بود: HTTP {response.status_code} | "
            f"{payload.get('description', payload)}"
        )
    return True


def main():
    started = time.time()
    LOG.info("شروع اسکن زنده بورس‌یار")
    LOG.info("۱) بررسی اتصال API بازار TSETMC...")
    rows = market_watch()
    LOG.info("اتصال TSETMC موفق؛ %d ردیف خام دریافت شد.", len(rows))
    if rows and isinstance(rows[0], dict):
        sample = rows[0]
        LOG.info("ساختار ردیف نمونه TSETMC | کلیدها: %s", ",".join(list(sample.keys())[:35]))
        LOG.info(
            "نمونه شناسایی | نماد=%s | نام=%s | کد=%s | بازار=%s",
            get_symbol(sample),
            str(sample.get("lVal30") or sample.get("lvc") or sample.get("l30") or "")[:45],
            get_inscode(sample),
            get_flow(sample),
        )

    universe, universe_total = load_equity_universe()
    LOG.info("۲) فایل مرجع بارگذاری شد: %d سهم اصلی؛ %d فعال.", universe_total, len(universe))
    candidates, matched_count, missing_market, live_data_count = select_candidates(rows, universe)
    LOG.info(
        "۳) فهرست تحلیل: %d سهم فعال؛ تطبیق با دیده‌بان: %d؛ بدون رکورد بازار: %d؛ دارای داده معاملاتی زنده: %d؛ ارسال‌شده برای بررسی تاریخچه: %d.",
        len(universe), matched_count, missing_market, live_data_count, len(candidates)
    )

    LOG.info("۳) دریافت اطلاعات حقیقی/حقوقی به‌صورت گروهی...")
    clients = client_type_map()
    LOG.info("۴) دریافت تاریخچه و اجرای ۱۱ ماژول تحلیل با %d کارگر...", MAX_WORKERS)
    results, errors, source_counts = analyze_candidates(candidates, clients)
    LOG.info(
        "منبع داده تحلیل: زنده=%d | آخرین سابقه تاریخی=%d",
        source_counts.get("داده زنده TSETMC", 0),
        source_counts.get("آخرین سابقه تاریخی", 0)
    )

    elapsed = time.time() - started
    message = format_message(results, len(candidates), elapsed, errors)
    print(message)
    LOG.info("پایان تحلیل: %d نتیجه؛ %d خطا؛ %.1f ثانیه.", len(results), len(errors), elapsed)

    LOG.info("۵) ارسال گزارش به بله...")
    send_bale(message)
    LOG.info("ارسال گزارش با موفقیت تأیید شد.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        main()
    except Exception as exc:
        LOG.exception("اسکن ناموفق بود: %s", exc)
        # Notify Bale about failures occurring before the normal report stage.
        # Avoid retrying a failed Bale send, which would only duplicate the same error.
        if "ارسال به بله ناموفق بود" not in str(exc):
            try:
                notice = (
                    "🚨 بورس‌یار | اسکن با خطا متوقف شد\n"
                    f"مرحله اجرا: دریافت/پردازش داده\n"
                    f"شرح خطا: {str(exc)[:700]}\n"
                    "جزئیات کامل در گزارش GitHub Actions موجود است."
                )
                send_bale(notice)
                LOG.info("گزارش خطای توقف اسکن به بله ارسال شد.")
            except Exception as notify_exc:
                LOG.error("ارسال گزارش خطا به بله نیز ناموفق بود: %s", notify_exc)
        sys.exit(1)
