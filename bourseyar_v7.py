# -*- coding: utf-8 -*-
"""
BourseYar v7.1 - فیلتر چندستونی بازار ایران

ستون‌ها (امتیاز هر ستون ۰ تا ۱، وزن‌ها در WEIGHTS):
  فنی        : روند، مومنتوم، حجم، ساختار قیمت (روی قیمت تعدیل‌شده)
  پول حقیقی  : نسبت خرید/فروش حقیقی امروز + میانگین ۵ روزه (ذخیره‌شده در state)
  تابلو      : عمق ۵ ردیف خرید/فروش، صف خرید/فروش (فقط ساعت بازار؛ بعد از بسته شدن حذف می‌شود)
  بنیادی     : P/E نسبت به صنعت، رشد EPS (از GetInstrumentInfo)
  قدرت نسبی  : رتبه بازده ۲۰ و ۶۰ روزه در کل بازار + وضعیت صنعت

ستونی که داده‌اش در دسترس نباشد از میانگین وزنی حذف می‌شود (صفر حساب نمی‌شود).

کاندید بودن مستلزم:
  * امتیاز ≥ CANDIDATE_SCORE
  * الگوی معتبر (BREAKOUT/PULLBACK/EARLY/SQUEEZE)
  * نسبت ریسک/بازده واقعی به مقاومت ≥ MIN_RR
  * پوشش داده ≥ MIN_COVERAGE (۴ از ۵)
  * ورود پول حقیقی مثبت و عدم زیان‌دهی بنیادی

خودآزمایی:
  --backtest : امتیاز فنی را روی تاریخچه می‌سنجد (بازده ۵/۱۰/۲۰ روز بعد، بدون نگاه به آینده)
  خودکار     : سیگنال‌های قبلی ثبت می‌شوند و در اجراهای بعدی عملکردشان گزارش می‌شود

اجرا:
  python bourseyar_v7_1.py            اسکن و ارسال به بله
  python bourseyar_v7_1.py --dry      اسکن و چاپ در ترمینال
  python bourseyar_v7_1.py --backtest
  python bourseyar_v7_1.py --fields   چاپ نام فیلدهای واقعی API (برای عیب‌یابی)

ابزار غربالگری است، نه توصیه خرید.
"""
import argparse
import concurrent.futures
import json
import logging
import os
import sys
import time
from bisect import bisect_left
from datetime import datetime
from statistics import mean, median
from threading import local
from zoneinfo import ZoneInfo

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ===================== تنظیمات =====================
BALE_TOKEN = os.getenv("BALE_TOKEN", "").strip()
BALE_CHAT_ID = os.getenv("BALE_CHAT_ID", "").strip()
STATE_DIR = os.getenv("STATE_DIR", "state")

BASE_URL = "https://cdn.tsetmc.com/api"
MARKET_URL = BASE_URL + "/ClosingPrice/GetMarketWatch"
HISTORY_URL = BASE_URL + "/ClosingPrice/GetClosingPriceDailyList/{}/0"
MONEY_URL = BASE_URL + "/ClientType/GetClientType/{}/1/{}"   # {code}/{type}/{date}
INFO_URL = BASE_URL + "/Instrument/GetInstrumentInfo/{}"

TZ = ZoneInfo("Asia/Tehran")
TRADING_WEEKDAYS = {5, 6, 0, 1, 2}      # شنبه تا چهارشنبه (Monday=0)
ALLOWED_FLOWS = {1, 2, 4}               # بورس، فرابورس، پایه
MAX_WORKERS = 8
MAX_SCAN = 700
MAX_SCAN_CLOSED = 1300
MIN_HISTORY = 120
MIN_VALUE_RIAL = 3e10
MIN_TRADES = 30

WEIGHTS = {"tech": 30, "flow": 25, "board": 10, "fund": 15, "rs": 20}
CANDIDATE_SCORE = 68
WATCH_SCORE = 55
MIN_COVERAGE = 4          # از ۵ ستون — برای کاندید اجباری
MIN_RR = 1.2              # حداقل نسبت ریسک/بازده واقعی به مقاومت
HORIZONS = (5, 10, 20)

SETUP_FA = {
    "BREAKOUT": "شکست سقف با حجم", "PULLBACK": "پولبک به EMA20",
    "EARLY": "شروع روند (برگشت تازه)", "SQUEEZE": "فشردگی؛ آماده خروج",
    "TREND": "ادامه روند", "HOT": "قوی ولی اشباع", "DOWN": "روند نزولی",
    "NEUTRAL": "خنثی",
}

thread_local = local()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/",
}


class Skip(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


# ===================== ابزارها =====================
def fa(s):
    return (str(s or "").replace("ي", "ی").replace("ك", "ک")
            .replace("\u200c", " ").replace("\u200f", "").strip())


def num(v):
    try:
        if v is None or isinstance(v, bool):
            return 0.0
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return float(v)
    except (ValueError, TypeError):
        return 0.0


def first_pos(d, keys):
    for k in keys:
        x = num(d.get(k)) if isinstance(d, dict) else 0.0
        if x > 0:
            return x
    return 0.0


def get_text(d, keys):
    for k in keys:
        v = d.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def extract_list(data, keys):
    for k in keys:
        v = data.get(k)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            return [v]
    return []


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def pct(a, b):
    return (a - b) / b * 100 if b else 0.0


def pct_rank(sorted_vals, x):
    return bisect_left(sorted_vals, x) / len(sorted_vals) if sorted_vals else 0.5


def gregorian_to_jalali(gy, gm, gd):
    gdm = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gy2, gm2, gd2 = gy - 1600, gm - 1, gd - 1
    g_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    for i in range(gm2):
        g_no += gdm[i]
    if gm > 2 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        g_no += 1
    g_no += gd2
    j_no = g_no - 79
    j_np = j_no // 12053
    j_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_no // 1461)
    j_no %= 1461
    if j_no >= 366:
        jy += (j_no - 1) // 365
        j_no = (j_no - 1) % 365
    if j_no < 186:
        jm, jd = 1 + j_no // 31, 1 + j_no % 31
    else:
        jm, jd = 7 + (j_no - 186) // 30, 1 + (j_no - 186) % 30
    return jy, jm, jd


def jdate(d):
    try:
        d = int(d)
        jy, jm, jd = gregorian_to_jalali(d // 10000, d // 100 % 100, d % 100)
        return f"{jy}/{jm:02d}/{jd:02d}"
    except Exception:
        return "؟"


def load_state(name, default):
    try:
        with open(os.path.join(STATE_DIR, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_state(name, data):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(STATE_DIR, name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception as exc:
        logging.warning("save_state %s: %s", name, exc)


# ===================== HTTP / بله =====================
def get_session():
    if not hasattr(thread_local, "session"):
        thread_local.session = requests.Session()
        thread_local.session.headers.update(HEADERS)
    return thread_local.session


def get_json(url, params=None, retries=3, timeout=30):
    last = None
    for attempt in range(retries):
        try:
            r = get_session().get(url, params=params, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, dict):
                raise ValueError("invalid json")
            return data
        except Exception as exc:
            last = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(str(last))


def send_bale(message):
    if not BALE_TOKEN or not BALE_CHAT_ID:
        logging.error("BALE_TOKEN / BALE_CHAT_ID تنظیم نشده")
        return False
    url = f"https://tapi.bale.ai/bot{BALE_TOKEN}/sendMessage"
    chunks = []
    while len(message) > 3500:
        cut = message.rfind("\n", 0, 3500)
        cut = cut if cut > 0 else 3500
        chunks.append(message[:cut])
        message = message[cut:]
    if message:
        chunks.append(message)
    ok = True
    for ch in chunks:
        try:
            r = requests.post(url, json={"chat_id": BALE_CHAT_ID, "text": ch}, timeout=25)
            r.raise_for_status()
            ok = ok and r.json().get("ok", False)
        except Exception as exc:
            logging.error("BALE: %s", exc)
            ok = False
        time.sleep(0.4)
    return ok


# ===================== بازار و فیلتر نماد =====================
def market_params(market=0, board=True):
    p = [("market", str(market)), ("industrialGroup", ""), ("showTraded", "false"),
         ("withBestLimits", "true" if board else "false"), ("hEven", "0"), ("RefID", "0")]
    p += [(f"paperTypes[{i}]", str(i + 1)) for i in range(9)]
    return p


def fetch_market(board=True):
    rows = []
    try:
        data = get_json(MARKET_URL, params=market_params(0, board), retries=3, timeout=60)
        rows = extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"])
    except Exception as exc:
        logging.warning("market 0: %s", exc)
    if not any(isinstance(r, dict) and num(r.get("flow")) in ALLOWED_FLOWS for r in rows):
        rows = []
        for fl in (1, 2, 4):
            try:
                data = get_json(MARKET_URL, params=market_params(fl, board), retries=2, timeout=60)
                for r in extract_list(data, ["marketwatch", "marketWatch", "MarketWatch"]):
                    if isinstance(r, dict):
                        r = dict(r)
                        r["_flow"] = fl
                        rows.append(r)
            except Exception as exc:
                logging.warning("market %s: %s", fl, exc)
    return rows


STRONG_EXCLUDE = ["صندوق", "اختیار", "حق تقدم", "آتی", "سلف", "صکوک", "مرابحه", "گواهی سپرده"]
WEAK_EXCLUDE = ["اوراق", "اجاره", "اسناد", "تسهیلات", "خزانه", "مشارکت", "شاخص", "سپرده"]


def is_equity(row, sym, name):
    text = sym + " " + name
    if any(w in text for w in STRONG_EXCLUDE) or name.startswith("ح ") or name.startswith("ح."):
        return False
    isin = get_text(row, ["cIsin"]).upper()
    if isin:
        return isin.startswith("IRO1")
    if any(w in text for w in WEAK_EXCLUDE):
        return False
    return not (sym[-1:].isdigit() and sym[-1:] != "0")


def parse_board(row):
    bl = row.get("blDs")
    out = {"valid": False}
    if not isinstance(bl, list) or not bl:
        return out
    bq = sum(num(x.get("qTitMeDem")) for x in bl)
    aq = sum(num(x.get("qTitMeOf")) for x in bl)
    bo = sum(num(x.get("zOrdMeDem")) for x in bl)
    ao = sum(num(x.get("zOrdMeOf")) for x in bl)
    if bq + aq <= 0:
        return out
    bid1, ask1 = num(bl[0].get("qTitMeDem")), num(bl[0].get("qTitMeOf"))
    ratio = bq / aq if aq > 0 else 9.0
    per_order = (bq / max(bo, 1)) / (aq / max(ao, 1)) if aq > 0 else 5.0
    return {"valid": True, "ratio": min(ratio, 9.0), "per_order": min(per_order, 5.0),
            "queue_buy": bid1 > 0 and ask1 == 0, "queue_sell": ask1 > 0 and bid1 == 0}


def build_universe(rows, stats=None):
    st = stats if stats is not None else {}
    for k in ("total", "no_code", "bad_flow", "not_equity", "no_price", "illiquid"):
        st[k] = 0
    cands, seen = [], set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        st["total"] += 1
        code = get_text(r, ["insCode", "inscode"])
        sym = fa(get_text(r, ["lVal18AFC", "lva", "symbol"]))
        name = fa(get_text(r, ["lVal30", "name"]))
        if not code or not sym or code in seen:
            st["no_code"] += 1
            continue
        flow = int(num(r.get("flow")) or num(r.get("_flow")))
        if flow not in ALLOWED_FLOWS:
            st["bad_flow"] += 1
            continue
        if not is_equity(r, sym, name):
            st["not_equity"] += 1
            continue
        price = first_pos(r, ["pDrCotVal", "pClosing", "priceYesterday"])
        if price <= 0:
            st["no_price"] += 1
        last = max(price, num(r.get("pClosing")))
        upper, lower = num(r.get("psGelStaMax")), num(r.get("psGelStaMin"))
        seen.add(code)
        cands.append({
            "code": code, "symbol": sym, "name": name, "flow": flow, "price": price,
            "yesterday": num(r.get("priceYesterday")) or price,
            "volume": num(r.get("qTotTran5J")), "trades": num(r.get("zTotTran")),
            "value": num(r.get("qTotCap")),
            "limit_up": upper > 0 and last >= upper * 0.998,
            "limit_down": lower > 0 and 0 < price <= lower * 1.002,
            "board": parse_board(r), "row": r,
        })
    active = bool(cands) and sum(1 for c in cands if c["trades"] > 0) >= 0.2 * len(cands)
    st["market_active"] = active
    if active:
        out = [c for c in cands if c["trades"] >= MIN_TRADES and c["value"] >= MIN_VALUE_RIAL]
        st["illiquid"] = len(cands) - len(out)
    else:
        out = cands
    out.sort(key=lambda c: c["value"], reverse=True)
    st["accepted"] = len(out)
    return out


# ===================== کندل‌ها و تعدیل قیمت =====================
def best_close_key(rows):
    best, best_hits = "pDrCotVal", -1
    for k in ("pDrCotVal", "pClosing"):
        hits = 0
        for a, b in zip(rows, rows[1:]):
            c, y = num(a.get(k)), num(b.get("priceYesterday"))
            if c > 0 and y > 0 and abs(y / c - 1) < 0.001:
                hits += 1
        if hits > best_hits:
            best, best_hits = k, hits
    return best


def adjust_factors(c, y):
    n = len(c)
    cum, f_cum, events = [1.0] * n, 1.0, []
    for i in range(n - 1, -1, -1):
        cum[i] = f_cum
        if i > 0 and y[i] > 0 and c[i - 1] > 0:
            f = y[i] / c[i - 1]
            if abs(f - 1) > 0.005 and 0.2 < f < 5:
                f_cum *= f
                events.append(i)
    if len(events) > n * 0.1:
        return [1.0] * n, []
    return cum, events


def candles_from_rows(rows, market=None, now=None):
    rows = [r for r in rows if isinstance(r, dict) and num(r.get("dEven")) > 0
            and ("zTotTran" not in r or num(r.get("zTotTran")) > 0)]
    rows.sort(key=lambda r: num(r.get("dEven")))
    if len(rows) < MIN_HISTORY:
        raise Skip("no_history")
    key = best_close_key(rows)
    d, c, h, l, v, y = [], [], [], [], [], []
    for r in rows:
        cl = num(r.get(key)) or num(r.get("pClosing")) or num(r.get("pDrCotVal"))
        if cl <= 0:
            continue
        hi = num(r.get("priceMax")) or cl
        lo = num(r.get("priceMin")) or cl
        d.append(int(num(r.get("dEven"))))
        c.append(cl)
        h.append(max(hi, cl))
        l.append(min(lo, cl))
        v.append(max(num(r.get("qTotTran5J")), 0.0))
        y.append(num(r.get("priceYesterday")))
    if len(c) < MIN_HISTORY:
        raise Skip("invalid_ohlc")

    now = now or datetime.now(TZ)
    today = int(now.strftime("%Y%m%d"))
    lc = (num(market["row"].get(key)) or market["price"]) if market else 0.0
    if (market and lc > 0 and d[-1] < today and now.weekday() in TRADING_WEEKDAYS
            and now.hour >= 9 and market["trades"] > 0):
        lv = market["volume"]
        if not (abs(lc - c[-1]) < 1e-9 and abs(lv - v[-1]) < 1):
            lh = num(market["row"].get("pMax")) or lc
            ll = num(market["row"].get("pMin")) or lc
            d.append(today)
            c.append(lc)
            h.append(max(lh, lc))
            l.append(min(ll, lc))
            v.append(lv)
            y.append(market["yesterday"])

    cum, events = adjust_factors(c, y)
    n = len(c)
    return {
        "d": d,
        "c": [a * b for a, b in zip(c, cum)],
        "h": [a * b for a, b in zip(h, cum)],
        "l": [a * b for a, b in zip(l, cum)],
        "v": [a / b for a, b in zip(v, cum)],
        "adj_recent": any(e >= n - 5 for e in events),
    }


# ===================== اندیکاتورها =====================
def ema_full(v, p):
    out = [None] * len(v)
    if len(v) < p:
        return out
    k = 2 / (p + 1)
    out[p - 1] = sum(v[:p]) / p
    for i in range(p, len(v)):
        out[i] = v[i] * k + out[i - 1] * (1 - k)
    return out


def rsi_full(c, p=14):
    n = len(c)
    out = [None] * n
    if n <= p:
        return out
    g = [max(c[i] - c[i - 1], 0) for i in range(1, n)]
    ls = [max(c[i - 1] - c[i], 0) for i in range(1, n)]
    ag, al = sum(g[:p]) / p, sum(ls[:p]) / p
    out[p] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for k in range(p, n - 1):
        ag = (ag * (p - 1) + g[k]) / p
        al = (al * (p - 1) + ls[k]) / p
        out[k + 1] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def macd_full(c):
    e12, e26 = ema_full(c, 12), ema_full(c, 26)
    macd = [a - b if a is not None and b is not None else None for a, b in zip(e12, e26)]
    first = next((i for i, x in enumerate(macd) if x is not None), None)
    sig = [None] * len(c)
    if first is not None and len(c) - first >= 9:
        for j, x in enumerate(ema_full(macd[first:], 9)):
            sig[first + j] = x
    hist = [m - s if m is not None and s is not None else None for m, s in zip(macd, sig)]
    return macd, sig, hist


def atr_full(h, l, c, p=14):
    n = len(c)
    out = [None] * n
    if n <= p:
        return out
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    a = sum(tr[1:p + 1]) / p
    out[p] = a
    for i in range(p + 1, n):
        a = (a * (p - 1) + tr[i]) / p
        out[i] = a
    return out


def supertrend_full(h, l, c, p=10, m=3.0):
    n = len(c)
    atr = atr_full(h, l, c, p)
    trend, line = [0] * n, [None] * n
    fu = fl = None
    tr = 1
    for i in range(n):
        if atr[i] is None:
            continue
        mid = (h[i] + l[i]) / 2
        bu, bl = mid + m * atr[i], mid - m * atr[i]
        if fu is None:
            fu, fl = bu, bl
            tr = 1 if c[i] >= mid else -1
        else:
            fu = bu if (bu < fu or c[i - 1] > fu) else fu
            fl = bl if (bl > fl or c[i - 1] < fl) else fl
            if tr == 1 and c[i] < fl:
                tr = -1
            elif tr == -1 and c[i] > fu:
                tr = 1
        trend[i] = tr
        line[i] = fl if tr == 1 else fu
    return trend, line


def obv_full(c, v):
    o = [0.0] * len(c)
    for i in range(1, len(c)):
        o[i] = o[i - 1] + (v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0)
    return o


def bandwidth_full(c, p=20):
    out = [None] * len(c)
    for i in range(p - 1, len(c)):
        w = c[i - p + 1:i + 1]
        m = sum(w) / p
        sd = (sum((x - m) ** 2 for x in w) / p) ** 0.5
        out[i] = 4 * sd / m if m > 0 else None
    return out


def compute_series(c, h, l, v):
    trend, line = supertrend_full(h, l, c)
    obv = obv_full(c, v)
    _, _, hist = macd_full(c)
    return {"c": c, "h": h, "l": l, "v": v, "ema20": ema_full(c, 20), "ema50": ema_full(c, 50),
            "rsi": rsi_full(c), "hist": hist, "atr": atr_full(h, l, c), "trend": trend,
            "line": line, "bw": bandwidth_full(c), "obv": obv, "obv_ema": ema_full(obv, 10)}


# ===================== ستون فنی =====================
def snapshot(S, i):
    """ویژگی‌های فنی در اندیس i؛ فقط از داده تا i استفاده می‌کند."""
    c, h, l, v = S["c"], S["h"], S["l"], S["v"]
    need = [S["ema20"][i], S["ema50"][i], S["rsi"][i], S["hist"][i], S["atr"][i], S["bw"][i]]
    if i < 60 or any(x is None for x in need) or S["trend"][i] == 0:
        return None
    if S["hist"][i - 1] is None or S["rsi"][i - 1] is None or S["ema50"][i - 5] is None:
        return None
    pv = [x for x in v[i - 20:i] if x > 0]
    if len(pv) < 10:
        return None
    bw_hist = [x for x in S["bw"][max(0, i - 120):i + 1] if x is not None]
    age = 1
    while i - age >= 0 and S["trend"][i - age] == S["trend"][i]:
        age += 1
    high20 = max(h[i - 20:i])

    # مدت حضور متوالی RSI بالای ۷۰ (برای تفکیک HOT تازه از کهنه)
    rsi_days_ob = 0
    for k in range(i, max(-1, i - 20), -1):
        if S["rsi"][k] is not None and S["rsi"][k] > 70:
            rsi_days_ob += 1
        else:
            break

    return {
        "close": c[i], "ema20": S["ema20"][i], "ema50": S["ema50"][i],
        "ema50_up": S["ema50"][i] > S["ema50"][i - 5],
        "rsi": S["rsi"][i], "hist": S["hist"][i], "hist_prev": S["hist"][i - 1],
        "atr": S["atr"][i], "vr": v[i] / mean(pv), "high20": high20,
        "dist20": pct(c[i], high20), "trend": S["trend"][i], "st_line": S["line"][i],
        "st_age": age, "bw_pct": sum(1 for x in bw_hist if x <= S["bw"][i]) / len(bw_hist),
        "obv_up": S["obv"][i] > S["obv_ema"][i], "ret20": pct(c[i], c[i - 20]),
        "ret60": pct(c[i], c[i - 60]), "low10": min(l[i - 9:i + 1]),
        "rsi_days_ob": rsi_days_ob,
    }


def tech_score(f):
    c = f["close"]
    trend = (0.30 * (c > f["ema20"]) + 0.25 * (f["ema20"] > f["ema50"])
             + 0.30 * (f["trend"] == 1) + 0.15 * f["ema50_up"])
    if pct(c, f["ema20"]) > 15:
        trend *= 0.8
    r = f["rsi"]
    rsi_s = (1.0 if 50 <= r <= 68 else 0.55 if 68 < r <= 76 else 0.35 if r > 76
             else 0.6 if 42 <= r < 50 else 0.15)
    macd_s = (1.0 if f["hist"] > 0 and f["hist"] > f["hist_prev"] else 0.6 if f["hist"] > 0
              else 0.35 if f["hist"] > f["hist_prev"] else 0.1)
    mom = 0.6 * rsi_s + 0.4 * macd_s
    vr = f["vr"]
    vol = 1.0 if vr >= 2 else 0.8 if vr >= 1.5 else 0.5 if vr >= 1 else 0.25 if vr >= 0.7 else 0.1
    vol = min(1.0, vol + (0.1 if f["obv_up"] else 0.0))
    d = f["dist20"]
    struct = (1.0 if -3 <= d <= 4 else 0.7 if -8 <= d < -3 else 0.5 if 4 < d <= 10
              else 0.4 if -15 <= d < -8 else 0.15)
    if f["bw_pct"] <= 0.2 and c > f["ema20"]:
        struct = min(1.0, struct + 0.15)
    return clamp(0.35 * trend + 0.25 * mom + 0.20 * vol + 0.20 * struct)


def classify_setup(f, flow_ratio=None):
    c = f["close"]
    up = f["trend"] == 1 and c > f["ema50"]
    if f["trend"] == -1 and c < f["ema50"]:
        return "DOWN"
    ext = pct(c, f["ema20"])
    if up and f["rsi"] > 72:
        return "HOT"
    if up and c >= f["high20"] and f["vr"] >= 1.5:
        return "BREAKOUT"
    if f["st_age"] <= 3 and f["trend"] == 1 and c > f["ema20"]:
        return "EARLY"
    if up and f["ema20"] > f["ema50"] and 0 <= ext <= 3 and 40 <= f["rsi"] <= 62:
        return "PULLBACK"
    if f["bw_pct"] <= 0.2 and c > f["ema20"] and (flow_ratio or 0) > 0:
        return "SQUEEZE"
    return "TREND" if up else "NEUTRAL"


def trade_plan(S, i, f, setup):
    entry, atr = f["close"], f["atr"]
    min_risk = 1.2 * atr
    max_risk = max(min_risk, min(0.08 * entry, 3.0 * atr))
    risk = clamp(entry - (min(f["low10"], f["ema20"]) - 0.3 * atr), min_risk, max_risk)
    h = S["h"]
    levels = sorted({max(h[max(0, i - n):i]) for n in (20, 60, 120)})
    res = next((x for x in levels if x > entry * 1.005), None)
    trig = {
        "BREAKOUT": f"ورود فقط با تثبیت بالای سقف ۲۰روزه ({f['high20']:,.0f})",
        "PULLBACK": f"ناحیه ورود: EMA20 ({f['ema20']:,.0f}) تا {f['ema20'] * 1.02:,.0f}",
        "EARLY": f"تأیید: بسته شدن بالای سقف ۵روزه ({max(h[i - 4:i + 1]):,.0f})",
        "SQUEEZE": f"ورود با شکست سقف ۱۰روزه ({max(h[i - 10:i]):,.0f})",
        "TREND": f"منتظر پولبک به EMA20 ({f['ema20']:,.0f})",
        "HOT": "پرریسک؛ منتظر پولبک یا فشردگی جدید",
    }.get(setup, "")
    return {"entry": entry, "stop": entry - risk, "risk_pct": risk / entry * 100,
            "resistance": res, "t2": entry + 2 * risk, "t3": entry + 3 * risk, "trigger": trig}


# ===================== ستون‌های پول، تابلو، بنیادی =====================
def _try_money(code, date):
    """تلاش برای دریافت جریان پول حقیقی در تاریخ مشخص (0=امروز)."""
    try:
        data = get_json(MONEY_URL.format(code, date), retries=1, timeout=15)
        r = data.get("clientType")
        if isinstance(r, list):
            return r[-1] if r else None
        if isinstance(r, dict) and r:
            return r
    except Exception:
        pass
    return None


def fetch_money(code, last_date=0):
    """
    ابتدا امروز؛ اگر خالی بود (بازار بسته، تعطیلی، یا هنوز آپدیت نشده)،
    تاریخ آخرین معامله‌ی تاریخچه را امتحان کن. این رفع‌کننده‌ی اصلی باگ
    «پول 0» در تعطیلی و CDN lag است.
    """
    out = _try_money(code, 0)
    if out:
        return out
    if last_date:
        out = _try_money(code, last_date)
        if out:
            return out
    return {}


def flow_metrics(d, price):
    def g(*keys):
        for k in keys:
            if k in d:
                return num(d[k])
        return 0.0
    bv, sv = g("buy_I_Volume", "Buy_I_Volume"), g("sell_I_Volume", "Sell_I_Volume")
    bc, sc = g("buy_CountI", "buy_I_Count", "Buy_CountI"), g("sell_CountI", "sell_I_Count", "Sell_CountI")
    if bv + sv <= 0:
        return None
    power = (bv / max(bc, 1)) / (sv / max(sc, 1)) if sv > 0 else (5.0 if bv > 0 else 0.0)
    return {"ratio": (bv - sv) / (bv + sv), "power": min(power, 5.0), "net": (bv - sv) * price}


def flow_score(fl, hist5):
    if not fl:
        return None
    today = 0.6 * clamp((fl["ratio"] + 0.1) / 0.5) + 0.4 * clamp((fl["power"] - 0.8) / 1.7)
    if hist5 is None:
        return today
    return 0.5 * today + 0.5 * clamp((hist5 + 0.1) / 0.5)


def board_score(b):
    if not b.get("valid"):
        return None
    if b["queue_sell"]:
        return 0.0
    r = b["ratio"]
    s = 1.0 if r >= 2 else 0.75 if r >= 1.3 else 0.5 if r >= 0.9 else 0.25 if r >= 0.6 else 0.05
    p = b["per_order"]
    return clamp(0.7 * s + 0.3 * (1.0 if p >= 1.5 else 0.6 if p >= 1 else 0.2))


def fetch_info(code):
    try:
        data = get_json(INFO_URL.format(code), retries=2, timeout=20)
    except Exception:
        return None
    info = data.get("instrumentInfo") or {}
    eps = info.get("eps") or {}
    sec = info.get("sector") or {}
    try:
        days = 5 + int(code[-2:]) % 5
    except ValueError:
        days = 7
    return {"ts": time.time(), "ttl": days * 86400, "sector": fa(sec.get("lSecVal")) or "نامشخص",
            "eps_est": num(eps.get("estimatedEPS")), "eps_last": num(eps.get("epsValue")),
            "sector_pe": num(eps.get("sectorPE")), "shares": num(info.get("zTitad"))}


def refresh_info(codes, cache):
    now = time.time()
    todo = [c for c in codes if not (cache.get(c) and now - cache[c]["ts"] < cache[c]["ttl"])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for code, ent in zip(todo, ex.map(fetch_info, todo)):
            if ent:
                cache[code] = ent


def fund_metrics(ent, price):
    if not ent:
        return None
    eps = ent["eps_est"] or ent["eps_last"]
    if not eps:
        return None
    cap = price * ent["shares"] / 1e10 if ent["shares"] > 0 else None
    if eps < 0:
        return {"pe": None, "rel": None, "score": 0.05, "flag": "زیانده", "cap": cap}
    pe = price / eps
    spe = ent["sector_pe"]
    if spe > 0:
        rel = pe / spe
        s = 1.0 if rel <= 0.7 else 0.75 if rel <= 1.0 else 0.45 if rel <= 1.4 else 0.15
    else:
        rel = None
        s = 0.9 if pe <= 6 else 0.7 if pe <= 10 else 0.5 if pe <= 15 else 0.3 if pe <= 25 else 0.15
    el, ee = ent["eps_last"], ent["eps_est"]
    if el > 0 and ee > 0:
        g = ee / el - 1
        s += 0.15 if g >= 0.3 else 0.08 if g >= 0.1 else -0.15 if g < -0.1 else 0.0
    return {"pe": pe, "rel": rel, "score": clamp(s), "flag": "", "cap": cap}


# ===================== تحلیل یک نماد =====================
def analyze_core(stock, rows, money_raw):
    cd = candles_from_rows(rows, stock)
    price = cd["c"][-1]
    turnover = median(c * v for c, v in zip(cd["c"][-20:], cd["v"][-20:]))
    if turnover < MIN_VALUE_RIAL:
        raise Skip("illiquid")
    S = compute_series(cd["c"], cd["h"], cd["l"], cd["v"])
    i = len(cd["c"]) - 1
    f = snapshot(S, i)
    if not f:
        raise Skip("insufficient_indicators")
    flow = flow_metrics(money_raw, price)
    setup = classify_setup(f, flow["ratio"] if flow else None)
    return {"stock": stock, "symbol": stock["symbol"], "code": stock["code"], "price": price,
            "dates": cd["d"], "closes": cd["c"], "data_date": cd["d"][-1], "adj_recent": cd["adj_recent"],
            "f": f, "tech": tech_score(f), "setup": setup, "flow": flow,
            "board": stock["board"], "plan": trade_plan(S, i, f, setup)}


def analyze_stock(stock):
    try:
        data = get_json(HISTORY_URL.format(stock["code"]), retries=2, timeout=25)
    except Exception as exc:
        raise Skip("api_error") from exc
    rows = extract_list(data, ["closingPriceDaily", "closingPriceDailyList"])
    if not rows:
        raise Skip("no_history")
    # استخراج آخرین تاریخ معامله برای fallback جریان پول حقیقی
    last_date = max((int(num(r.get("dEven"))) for r in rows if num(r.get("dEven")) > 0), default=0)
    money = fetch_money(stock["code"], last_date)
    return analyze_core(stock, rows, money)


# ===================== ترکیب نهایی =====================
def finalize(results, info_cache, money_hist):
    r60 = sorted(r["f"]["ret60"] for r in results)
    r20 = sorted(r["f"]["ret20"] for r in results)
    by_sector = {}
    for r in results:
        ent = info_cache.get(r["code"])
        r["sector"] = ent["sector"] if ent else "نامشخص"
        r["fund"] = fund_metrics(ent, r["price"])
        r["rs"] = 0.5 * pct_rank(r60, r["f"]["ret60"]) + 0.5 * pct_rank(r20, r["f"]["ret20"])
        h = [x[1] for x in money_hist.get(r["code"], [])][-5:]
        r["flow5"] = mean(h) if len(h) >= 3 else None
        by_sector.setdefault(r["sector"], []).append(r)

    sectors = []
    for name, rs_ in by_sector.items():
        if name == "نامشخص" or len(rs_) < 4:
            continue
        mr = median(x["f"]["ret20"] for x in rs_)
        fl = [x["flow"]["ratio"] for x in rs_ if x["flow"]]
        sectors.append({"name": name, "ret20": mr, "flow": mean(fl) if fl else 0.0, "n": len(rs_)})
    sectors.sort(key=lambda s: s["ret20"] + 20 * s["flow"], reverse=True)
    hot = {s["name"]: s for s in sectors[:5]}

    for r in results:
        parts = {"tech": r["tech"], "flow": flow_score(r["flow"], r["flow5"]),
                 "board": board_score(r["board"]), "fund": r["fund"]["score"] if r["fund"] else None,
                 "rs": r["rs"]}
        den = sum(WEIGHTS[k] for k, v in parts.items() if v is not None)
        r["score"] = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items() if v is not None) / den)
        r["coverage"] = sum(1 for v in parts.values() if v is not None)
        s = hot.get(r["sector"])
        f = r["f"]
        r["laggard"] = bool(s and f["ret20"] < s["ret20"] - 3 and f["close"] > f["ema50"]
                            and r["flow"] and r["flow"]["ratio"] > 0.1)
        r["cat"] = categorize(r)
    return sectors


def categorize(r):
    """
    دسته‌بندی نهایی با شرایط سختگیرانه برای کاندید:
      - الگوی معتبر
      - امتیاز ≥ CANDIDATE_SCORE
      - پوشش داده ≥ MIN_COVERAGE (۴ از ۵)
      - ورود پول حقیقی (اگر موجود) غیرمنفی
      - غیرزیان‌ده بنیادی
      - نسبت ریسک/بازده واقعی به مقاومت نزدیک ≥ MIN_RR
    """
    b, st, stock = r["board"], r["setup"], r["stock"]
    if b.get("queue_sell") or stock["limit_down"]:
        return "SELLQ"
    if b.get("queue_buy") or stock["limit_up"]:
        return "QUEUE"
    if st == "DOWN":
        return "DOWN"

    # محاسبهٔ R/R واقعی به مقاومت نزدیک
    tp = r["plan"]
    rr = None
    if tp["resistance"] and tp["stop"] < tp["entry"]:
        rr = (tp["resistance"] - tp["entry"]) / (tp["entry"] - tp["stop"])
        r["rr"] = round(rr, 2)

    flow_ok = r["flow"] is None or r["flow"]["ratio"] > -0.05
    loss = bool(r["fund"] and r["fund"]["flag"] == "زیانده")
    coverage_ok = r["coverage"] >= MIN_COVERAGE
    rr_ok = rr is not None and rr >= MIN_RR

    if (st in ("BREAKOUT", "PULLBACK", "EARLY", "SQUEEZE")
            and r["score"] >= CANDIDATE_SCORE
            and flow_ok and not loss and coverage_ok and rr_ok):
        return "CAND"

    # تفکیک HOT به تازه و کهنه
    if st == "HOT" and r["score"] >= 60:
        if r["f"].get("rsi_days_ob", 0) <= 4:
            return "HOT_NEW"
        return "HOT_OLD"

    if r["score"] >= WATCH_SCORE and st != "NEUTRAL":
        return "WATCH"
    return "OTHER"


# ===================== خودآزمایی =====================
def backtest_samples(cd, step=3):
    S = compute_series(cd["c"], cd["h"], cd["l"], cd["v"])
    c, out, mh = cd["c"], [], max(HORIZONS)
    for i in range(MIN_HISTORY, len(c) - mh - 1, step):
        f = snapshot(S, i)
        if not f:
            continue
        entry = c[i + 1]
        out.append((tech_score(f) * 100, classify_setup(f),
                    {h: pct(c[i + 1 + h], entry) for h in HORIZONS}))
    return out


def summarize(samples, keyfn, order):
    groups = {}
    for s in samples:
        groups.setdefault(keyfn(s), []).append(s)
    lines = []
    for k in order:
        g = groups.get(k)
        if not g or len(g) < 30:
            continue
        r10 = [x[2][10] for x in g]
        r20 = [x[2][20] for x in g]
        lines.append(f"{k}: n={len(g)} | ۱۰روزه میانگین {mean(r10):+.1f}% (میانه {median(r10):+.1f}%) "
                     f"برد {100 * sum(1 for x in r10 if x > 0) / len(r10):.0f}% | ۲۰روزه {mean(r20):+.1f}%")
    return lines


def score_bucket(s):
    x = s[0]
    return "<45" if x < 45 else "45-55" if x < 55 else "55-65" if x < 65 else "65-75" if x < 75 else "75+"


def run_backtest(limit=250):
    uni = build_universe(fetch_market(board=False))[:limit]
    logging.info("BACKTEST روی %s نماد", len(uni))

    def load(stock):
        try:
            data = get_json(HISTORY_URL.format(stock["code"]), retries=2, timeout=25)
            return candles_from_rows(extract_list(data, ["closingPriceDaily", "closingPriceDailyList"]))
        except Exception:
            return None

    samples = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for cd in ex.map(load, uni):
            if cd:
                samples.extend(backtest_samples(cd))
    if not samples:
        return "بک‌تست: داده کافی نبود."
    base10 = mean(x[2][10] for x in samples)
    lines = ["🧪 خودآزمایی (فقط ستون فنی، روی قیمت تعدیل‌شده)",
             f"نمونه‌ها: {len(samples)} | میانگین پایه همه‌ی روزها: ۱۰روزه {base10:+.1f}%", "", "به تفکیک امتیاز:"]
    lines += summarize(samples, score_bucket, ["<45", "45-55", "55-65", "65-75", "75+"])
    lines += ["", "به تفکیک الگو:"]
    lines += summarize(samples, lambda s: s[1], ["BREAKOUT", "PULLBACK", "EARLY", "SQUEEZE", "TREND", "HOT", "NEUTRAL", "DOWN"])
    lines += ["", "⚠️ فقط سهام امروز در بازار (سوگیری بقا)، همپوشانی نمونه‌ها، و فرض اجرای ورود در کلوز روز بعد؛",
              "در صف خرید/فروش اجرا ممکن نیست. اگر امتیاز بالا از میانگین پایه بهتر نبود، وزن‌ها را اصلاح کنید."]
    return "\n".join(lines)


def log_and_evaluate_signals(results, data_date):
    sigs = load_state("signals.json", [])
    known = {(s["date"], s["code"]) for s in sigs}
    for r in results:
        if r["cat"] == "CAND" and (data_date, r["code"]) not in known:
            sigs.append({"date": data_date, "code": r["code"], "symbol": r["symbol"],
                         "setup": r["setup"], "score": r["score"]})
    sigs = sigs[-600:]
    by_code = {r["code"]: r for r in results}
    out = {5: [], 10: []}
    for s in sigs:
        r = by_code.get(s["code"])
        if not r or s["date"] not in r["dates"]:
            continue
        j = r["dates"].index(s["date"])
        for h in out:
            if j + 1 + h < len(r["closes"]):
                out[h].append(pct(r["closes"][j + 1 + h], r["closes"][j + 1]))
    save_state("signals.json", sigs)
    lines = []
    for h, rets in out.items():
        if len(rets) >= 5:
            win = 100 * sum(1 for x in rets if x > 0) / len(rets)
            lines.append(f"سیگنال‌های قبلی، {h} روز بعد: n={len(rets)} | میانگین {mean(rets):+.1f}% | برد {win:.0f}%")
    return lines


# ===================== گزارش =====================
def warn_stale(data_date, market_active, now=None):
    if not market_active:
        return ""
    now = now or datetime.now(TZ)
    today = int(now.strftime("%Y%m%d"))
    if data_date < today:
        return f"⚠️ تاریخچه تا {jdate(data_date)} — امروز جلسه داشته ولی تاریخچه عقب‌تر است (CDN lag؟)"
    return ""


def fmt_item(rank, r):
    f, fl, b, fu, tp = r["f"], r["flow"], r["board"], r["fund"], r["plan"]
    L = [f"🔹 {rank}. {r['symbol']} | {r['sector']} | {r['score']}/100 | {SETUP_FA[r['setup']]}"]
    L.append(f"💵 {r['price']:,.0f} | RSI {f['rsi']:.0f} | حجم ×{f['vr']:.1f} | سوپرترند {'↑' if f['trend'] == 1 else '↓'}")
    parts = []
    if fl:
        s = f"💰 حقیقی {fl['ratio']:+.2f}"
        if r["flow5"] is not None:
            s += f" (۵روزه {r['flow5']:+.2f})"
        parts.append(s + f" قدرت {fl['power']:.1f}")
    if b.get("valid"):
        parts.append(f"📋 تابلو {b['ratio']:.1f}×")
    if fu and fu["pe"]:
        s = f"📚 P/E {fu['pe']:.1f}"
        if fu["rel"]:
            s += f" ({fu['rel']:.1f}× صنعت)"
        parts.append(s)
    elif fu:
        parts.append("📚 " + fu["flag"])
    if parts:
        L.append(" | ".join(parts))
    if tp["trigger"]:
        L.append("🎯 " + tp["trigger"])
    s = f"🛑 {tp['stop']:,.0f} (-{tp['risk_pct']:.1f}%)"
    s += f" | مقاومت {tp['resistance']:,.0f}" if tp["resistance"] else " | بدون مقاومت ۱۲۰روزه"
    if r.get("rr") is not None:
        s += f" | R/R {r['rr']:.1f}"
    L.append(s + f" | ۲R {tp['t2']:,.0f}")
    flags = []
    if r["laggard"]:
        flags.append("🐢 جامانده در صنعت داغ")
    if r["adj_recent"]:
        flags.append("⚠️ تعدیل قیمت اخیر")
    if r["coverage"] < MIN_COVERAGE:
        flags.append(f"ℹ️ پوشش داده {r['coverage']}/۵")
    if flags:
        L.append(" | ".join(flags))
    return "\n".join(L)


def build_report(results, meta, sectors, self_test):
    cats = {}
    for r in results:
        cats.setdefault(r["cat"], []).append(r)
    cnt = {k: len(cats.get(k, [])) for k in
           ("CAND", "HOT_NEW", "HOT_OLD", "WATCH", "QUEUE", "SELLQ", "DOWN", "OTHER")}
    for k in cats:
        cats[k].sort(key=lambda x: x["score"], reverse=True)

    L = ["🧠 بورس‌یار v7.1 | فیلتر چندستونی", "━━━━━━━━━━━━━━━━━━",
         f"📅 داده تا: {jdate(meta['data_date'])} | اجرا: {datetime.now(TZ):%H:%M}",
         f"🔍 بازار {meta['market']} | واجد شرایط {meta['universe']} | تحلیل‌شده {len(results)} | "
         f"کم‌نقد {meta.get('illiquid', 0)} | ناموفق {meta['failed']}",
         "پوشش: فنی ✅ | پول %d | تابلو %d | بنیادی %d" % (
             sum(1 for r in results if r["flow"]), sum(1 for r in results if r["board"].get("valid")),
             sum(1 for r in results if r["fund"])), "",
         f"🟢 کاندید {cnt['CAND']} | 🔥 قوی {cnt['HOT_NEW'] + cnt['HOT_OLD']} "
         f"(تازه {cnt['HOT_NEW']}) | 👀 تحت نظر {cnt['WATCH']}",
         f"🚪 صف/سقف خرید {cnt['QUEUE']} | ⛔ صف فروش {cnt['SELLQ']} | 🔻 نزولی {cnt['DOWN']} | ⚪ بقیه {cnt['OTHER']}"]

    if not meta.get("active", True):
        L.insert(4, "ℹ️ بازار بسته است؛ تحلیل روی آخرین جلسه‌ی معاملاتی است.")
    stale = warn_stale(meta["data_date"], meta.get("active", True))
    if stale:
        L.insert(4, stale)
    if sectors:
        L.append("🏭 صنایع داغ: " + " | ".join(f"{s['name']} ({s['ret20']:+.0f}%)" for s in sectors[:3]))
    L.append("━━━━━━━━━━━━━━━━━━")

    if cats.get("CAND"):
        L.append("🏆 کاندیدها (با شرط ورود برای فردا):\n")
        L += [fmt_item(i, r) + "\n" + "─" * 14 for i, r in enumerate(cats["CAND"][:8], 1)]
    else:
        L.append("🔍 امروز کاندید معتبری پیدا نشد؛ این هم یک نتیجه است.")
        # Top WATCH به‌عنوان گزینه‌ی نزدیک
        near = [r for r in cats.get("WATCH", []) if r.get("rr") and r["rr"] >= 1.0][:5]
        if near:
            L.append("\n👀 نزدیک‌ترین‌ها (تأیید کامل ندارند):")
            for r in near:
                L.append(f"• {r['symbol']} {r['score']}/100 · {SETUP_FA[r['setup']]} · "
                         f"R/R {r['rr']:.1f} · پوشش {r['coverage']}/۵")

    if cats.get("HOT_NEW") or cats.get("HOT_OLD"):
        L.append("\n🔥 قوی (فقط پولبک):")
        for r in cats.get("HOT_NEW", [])[:6]:
            L.append(f"• 🆕 {r['symbol']} {r['score']}/100 RSI {r['f']['rsi']:.0f} "
                     f"(اشباع {r['f']['rsi_days_ob']} روز)")
        for r in cats.get("HOT_OLD", [])[:4]:
            L.append(f"• 💤 {r['symbol']} {r['score']}/100 RSI {r['f']['rsi']:.0f} "
                     f"(اشباع {r['f']['rsi_days_ob']} روز)")

    lag = [r for r in results if r["laggard"] and r["cat"] in ("CAND", "WATCH")][:5]
    if lag:
        L.append("\n🐢 جامانده‌ها: " + "، ".join(r["symbol"] for r in lag))
    if cats.get("QUEUE"):
        L.append("\n🚪 صف/سقف خرید (قابل خرید نیست): " + "، ".join(r["symbol"] for r in cats["QUEUE"][:10]))
    if self_test:
        L += ["\n🧪 خودآزمایی زنده:"] + self_test
    L += ["━━━━━━━━━━━━━━━━━━", f"⏱ {meta['elapsed']:.0f} ثانیه | ابزار غربالگری است، نه توصیه خرید."]
    return "\n".join(L)


# ===================== اجرا =====================
def debug_fields():
    rows = fetch_market(board=True)
    print("market rows:", len(rows))
    if not rows:
        print("پاسخ مارکت‌واچ خالی است.")
        return
    r = rows[0]
    print("market keys:", sorted(r.keys()))
    bl = next((x.get("blDs") for x in rows if x.get("blDs")), None)
    print("blDs sample:", bl[:1] if bl else "خالی (بازار بسته؟)")
    code = get_text(r, ["insCode"])
    h = extract_list(get_json(HISTORY_URL.format(code)), ["closingPriceDaily", "closingPriceDailyList"])
    print("history keys:", sorted(h[-1].keys()) if h else "خالی")
    print("info keys:", sorted((get_json(INFO_URL.format(code)).get("instrumentInfo") or {}).keys()))

    print("\n--- money flow ---")
    today = _try_money(code, 0)
    print("money(today):", "خالی" if not today else sorted(today.keys()))
    if h:
        last = int(num(h[-1].get("dEven")))
        m_last = _try_money(code, last)
        print(f"money({last}):", "خالی" if not m_last else sorted(m_last.keys()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--fields", action="store_true")
    args = ap.parse_args()
    t0 = time.time()

    if args.fields:
        return debug_fields()
    if args.backtest:
        text = run_backtest()
        print(text)
        return None if args.dry else send_bale(text)

    market = fetch_market(board=True)
    if not market:
        send_bale("❌ پاسخ بازار TSETMC خالی است.")
        raise RuntimeError("empty market")
    stats = {}
    universe = build_universe(market, stats)
    logging.info("UNIVERSE: %s", stats)
    scan = universe[:MAX_SCAN if stats.get("market_active") else MAX_SCAN_CLOSED]
    if not scan:
        diag = json.dumps(stats, ensure_ascii=False)
        if not args.dry:
            send_bale("⚠️ هیچ سهمی از فیلتر عبور نکرد.\n" + diag)
        raise RuntimeError("no stocks: " + diag)

    results, fails = [], {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(analyze_stock, s) for s in scan]
        for fu in concurrent.futures.as_completed(futs):
            try:
                results.append(fu.result())
            except Skip as e:
                fails[e.reason] = fails.get(e.reason, 0) + 1
            except Exception as e:
                logging.warning("analysis: %s", e)
                fails["error"] = fails.get("error", 0) + 1
    if not results:
        send_bale("⚠️ هیچ نمادی تحلیل نشد.")
        raise RuntimeError("no results")

    info_cache = load_state("info_cache.json", {})
    refresh_info([r["code"] for r in results], info_cache)
    money_hist = load_state("money_hist.json", {})
    sectors = finalize(results, info_cache, money_hist)

    data_date = max(r["data_date"] for r in results)
    for r in results:
        if r["flow"]:
            hist = money_hist.setdefault(r["code"], [])
            if not hist or hist[-1][0] != data_date:
                hist.append([data_date, round(r["flow"]["ratio"], 4)])
            money_hist[r["code"]] = hist[-20:]
    self_test = log_and_evaluate_signals(results, data_date)
    save_state("money_hist.json", money_hist)
    save_state("info_cache.json", info_cache)

    meta = {"data_date": data_date, "market": len(market), "universe": len(universe),
            "failed": sum(v for k, v in fails.items() if k != "illiquid"),
            "illiquid": fails.get("illiquid", 0), "active": stats.get("market_active", True),
            "elapsed": time.time() - t0}
    text = build_report(results, meta, sectors, self_test)
    print(text)
    if not args.dry and not send_bale(text):
        raise RuntimeError("BALE SEND FAILED")


if __name__ == "__main__":
    main()
