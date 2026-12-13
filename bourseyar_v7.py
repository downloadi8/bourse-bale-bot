# -*- coding: utf-8 -*-
"""
BOURSEYAR - Python port of scanner_combined.txt
Input contract:
  history: list[dict], newest candle first (TSETMC closingPriceDaily rows)
  today: dict with pClosing, pDrCotVal, priceFirst, priceMin, priceMax,
         qTotTran5J, qTotCap, zTotTran, priceYesterday
  client_type: TSETMC ClientType object (optional)

Returns four independent lanes. A signal in one lane is NOT dependent on
signals in the other lanes. This module does not fetch data or send Bale messages.
"""
from __future__ import annotations
from math import log, sqrt
from statistics import median
from typing import Any

CFG = {
    "min_history": 25, "min_value": 2_000_000_000, "min_trades": 20,
    "volume_mode": "value", "max_history": 60,
    "weights": {"wyckoff": 5, "breakout": 4, "zscore": 2,
                "ichi_real": 4, "qm": 3, "ichi_stoch": 2,
                "explosive": 3, "w_bottom": 4, "inflection": 2,
                "asc_channel": 3, "golden_support": 3},
}

def n(x: Any, default: float = 0.0) -> float:
    try:
        v = float(x)
        return v if v == v and abs(v) != float("inf") else default
    except (TypeError, ValueError):
        return default

def field(row, *keys, default=0):
    for k in keys:
        if k in row and row[k] is not None:
            return row[k]
    return default

def client_metrics(ct, price):
    ct = ct or {}
    bv = n(field(ct, "buy_I_Volume", "Buy_I_Volume"))
    sv = n(field(ct, "sell_I_Volume", "Sell_I_Volume"))
    bc = n(field(ct, "buy_CountI", "Buy_CountI"))
    sc = n(field(ct, "sell_CountI", "Sell_CountI"))
    if bv + sv <= 0:
        return {"available": False, "power": 0, "net_value": 0, "ratio": 0}
    power = (bv / max(bc, 1)) / (sv / max(sc, 1)) if sv and sc else (5 if bv else 0)
    return {"available": True, "power": min(power, 5),
            "net_value": (bv - sv) * price,
            "ratio": (bv - sv) / (bv + sv),
            "buy_volume": bv, "sell_volume": sv,
            "buy_count": bc, "sell_count": sc}

def _bar(row):
    return {
        "o": n(field(row, "priceFirst", "PriceFirst")),
        "c": n(field(row, "pClosing", "PClosing")),
        "last": n(field(row, "pDrCotVal", "PDrCotVal")),
        "h": n(field(row, "priceMax", "PriceMax")),
        "l": n(field(row, "priceMin", "PriceMin")),
        "v": n(field(row, "qTotTran5J", "QTotTran5J")),
        "value": n(field(row, "qTotCap", "QTotCap")),
        "trades": n(field(row, "zTotTran", "ZTotTran")),
        "y": n(field(row, "priceYesterday", "PriceYesterday")),
    }

def _valid(b):
    return b["c"] > 0 and b["h"] >= b["l"] > 0

def _rsi(closes, period=14):
    if len(closes) <= period: return None
    gains = [max(closes[i]-closes[i-1], 0) for i in range(1, len(closes))]
    losses = [max(closes[i-1]-closes[i], 0) for i in range(1, len(closes))]
    ag, al = sum(gains[:period])/period, sum(losses[:period])/period
    for i in range(period, len(gains)):
        ag = (ag*(period-1)+gains[i])/period
        al = (al*(period-1)+losses[i])/period
    return 100.0 if al == 0 else 100-100/(1+ag/al)

def _sma(a, p):
    return sum(a[:p])/p if len(a) >= p else None

def _signal(name, description="", **extra):
    return {"module": name, "description": description, **extra}

def _wyckoff(h, t, cm):
    if not cm["available"] or len(h) < 20: return None
    today_v = t["v"] if CFG["volume_mode"] == "shares" else t["value"]
    spread = t["h"]-t["l"]
    if spread <= 0: return None
    close_pos = (t["last"]-t["l"])/spread
    prev = h[1:min(len(h), 61)]
    lows = [b["l"] for b in prev if b["l"] > 0]
    highs = [b["h"] for b in prev if b["h"] > 0]
    if not lows or not highs: return None
    low60, high60 = min(lows+[t["l"]]), max(highs+[t["h"]])
    high20 = max([b["h"] for b in h[1:21] if b["h"] > 0] or [0])
    dlow = (t["last"]-low60)/low60*100
    dhigh60 = (high60-t["last"])/high60*100
    dhigh20 = (high20-t["last"])/high20*100 if high20 else 999
    vols = [b["v"] if CFG["volume_mode"]=="shares" else b["value"]
            for b in h[1:21] if (b["v"] if CFG["volume_mode"]=="shares" else b["value"]) > 0]
    if len(vols) < 10: return None
    vr = today_v/median(vols)
    sig = None
    for b in h[1:16]:
        sp = b["h"]-b["l"]
        if sp <= 0: continue
        v = b["v"] if CFG["volume_mode"]=="shares" else b["value"]
        ratio = v/median(vols)
        if b["c"] < b["o"] and ratio >= 1.8 and (b["c"]-b["l"])/sp >= .40:
            if sig is None or ratio > sig["vr"]: sig={"low":b["l"],"high":b["h"],"vr":ratio}
    status, pattern, stop = "", "", 0
    if sig and t["l"] >= sig["low"] and dlow <= 40:
        mid=(sig["low"]+sig["high"])/2
        breakout=t["last"]>sig["high"] and t["last"]>t["o"] and close_pos>=.60
        dry=vr<1 and t["last"]>=t["o"] and cm["power"]>=1 and t["last"]>=mid
        strong=t["last"]>t["o"] and t["last"]>mid and cm["power"]>=1.15 and vr>=1.3 and close_pos>=.60
        if (breakout and cm["power"]>=1.05) or dry or strong:
            pattern="شکست تاییدیه (SOS)" if breakout else ("تست بدون عرضه (Test)" if dry else "قدرت خریدار پس از سیگنال")
            status="confirmed"; stop=sig["low"]
    if not status:
        if t["l"] < min(lows) and t["last"] > min(lows) and vr>=1.2 and close_pos>=.5:
            pattern="اسپرینگ (Spring)"; status="wait"; stop=t["l"]
        elif dlow<=40 and t["last"]<t["o"] and dlow<=12 and vr>=2.5 and close_pos>=.45:
            pattern="تسلیم"; status="wait"
        elif dlow<=40 and t["last"]<t["o"] and dlow<=12 and vr>=1.8 and cm["power"]>=1.15:
            pattern="جذب/انباشت"; status="wait"
        elif dlow<=40 and (dhigh20<=5 or dhigh60<=5) and vr>=1.8 and cm["power"]>=1.1 and cm["net_value"]>0 and close_pos>=.55:
            pattern="جمع‌آوری روی مقاومت"; status="wait"
    if not status: return None
    return _signal("Wyckoff", pattern, status=status, stop=stop)

def _breakout(h, t):
    if len(h)<25 or t["v"]<=0: return None
    closes=[b["c"] for b in h[:20] if b["c"]>0]
    if len(closes)<20 or t["last"] < sum(closes)/20*.98: return None
    recent=h[:30]
    resistance=max((b["h"] for b in recent[4:] if b["h"]>0), default=0)
    if not resistance: return None
    touches=sum(1 for b in recent if resistance*.965<=b["h"]<=resistance*1.035)
    if touches<2: return None
    hi=max(b["h"] for b in h[:10]); lo=min(b["l"] for b in h[:10] if b["l"]>0)
    if not lo or (hi-lo)/lo>.14: return None
    vols=[b["v"] for b in h[:10] if b["v"]>0]
    if not vols: return None
    avg=sum(vols)/len(vols)
    if t["last"]<resistance*1.005 or t["v"]<avg*1.15: return None
    return _signal("Breakout", f"مقاومت {resistance:.0f} | لمس {touches} | حجم {t['v']/avg:.2f}x", resistance=resistance)

def _zscore(h, t):
    if len(h)<48: return None
    closes=[b["c"] for b in h if b["c"]>0]
    rets=[log(closes[i]/closes[i+1]) for i in range(len(closes)-1)]
    if len(rets)<45: return None
    def zratio(k):
        x=rets[k:k+14]
        if len(x)<14: return 0
        m=sum(x)/14; var=sum(v*v for v in x)/14-m*m
        return m/sqrt(var) if var>1e-8 else 0
    vals=[zratio(k) for k in range(0, 45-14)]
    cur=zratio(0)
    if not vals: return None
    av=sum(vals)/len(vals); sd=sqrt(sum((x-av)**2 for x in vals)/len(vals))
    z=(cur-av)/sd if sd>.01 else 0
    if z>2 and t["value"]>5e10 and t["last"]>t["y"]:
        return _signal("Z-Score", f"شتاب غیرعادی بازده Z={z:.2f}", z=z)
    return None

def _ichi_stoch(h, t):
    if len(h)<35: return None
    def midpoint(rows):
        hh=max(x["h"] for x in rows); ll=min(x["l"] for x in rows)
        return (hh+ll)/2
    tenkan=midpoint(h[:9]); kijun=midpoint(h[:26])
    hh=max(x["h"] for x in h[:14]); ll=min(x["l"] for x in h[:14])
    k0=(t["last"]-ll)/(hh-ll)*100 if hh>ll else 50
    hp=max(x["h"] for x in h[1:15]); lp=min(x["l"] for x in h[1:15])
    k1=(h[1]["c"]-lp)/(hp-lp)*100 if hp>lp else 50
    if t["last"]>kijun and tenkan>kijun and k0>k1 and k0<80 and t["last"]>h[1]["h"]:
        return _signal("Ichimoku+Stochastic", "تأیید ایچیموکو، استوکستیک و شکست سقف روز قبل")
    return None

def _explosive(h, t, cm):
    if not cm["available"] or len(h)<22: return None
    c=[b["c"] for b in h]
    s10=sum(c[1:11])/10; s20=sum(c[1:21])/20
    if t["last"]<=s10 or s10<=s20: return None
    closes=list(reversed(c))
    rsi=_rsi(closes,14)
    if rsi is None or not 45<=rsi<=70: return None
    hi=max(b["h"] for b in h[1:11]); lo=min(b["l"] for b in h[1:11])
    if lo<=0 or (hi-lo)/lo>.12: return None
    high20=max(b["h"] for b in h[1:21])
    if not 0 <= (high20-t["last"])/high20 <= .06: return None
    v20=[b["v"] for b in h[1:21] if b["v"]>0]
    if not v20: return None
    vr=t["v"]/(sum(v20)/len(v20))
    if vr<.7: return None  # عمداً سقف 2x حذف شده تا شکست پرحجم حذف نشود
    if cm["power"]<1.5: return None
    return _signal("Explosive", f"قدرت خریدار {cm['power']:.2f} | نسبت حجم {vr:.2f}", power=cm["power"], volume_ratio=vr)

def _w_bottom(h, t):
    if len(h)<35 or t["last"]<=0 or t["last"]<t["o"]: return None
    x=list(reversed(h[:60]))
    highs=[b["h"] for b in x]; lows=[b["l"] for b in x]; closes=[b["c"] for b in x]
    if len(x)<35: return None
    maxh=max(highs); minl=min(lows)
    if t["last"]>minl+(maxh-minl)*.5 or (maxh-t["l"])/maxh<.15: return None
    avgvol=sum(b["v"] for b in x[-21:-1])/max(1,len(x[-21:-1]))
    if avgvol<5000 or t["v"]<avgvol*.9: return None
    def pivlow(i): return i>=2 and i<len(x)-1 and lows[i]<=lows[i-1] and lows[i]<=lows[i-2] and lows[i]<=lows[i+1]
    def pivhigh(i): return i>=2 and i<len(x)-1 and highs[i]>=highs[i-1] and highs[i]>=highs[i-2] and highs[i]>=highs[i+1]
    last=len(x)-1
    b2s=[i for i in range(max(2,last-12),last) if pivlow(i)]
    if not b2s: return None
    i2=min(b2s,key=lambda i:lows[i]); ps=[i for i in range(max(2,i2-12),i2-1) if pivhigh(i)]
    if not ps: return None
    ip=max(ps,key=lambda i:highs[i]); b1s=[i for i in range(max(2,ip-18),ip-1) if pivlow(i)]
    if not b1s: return None
    i1=min(b1s,key=lambda i:lows[i]); b1,b2=lows[i1],lows[i2]; neck=highs[ip]
    if i2-i1<6 or abs(b1-b2)/min(b1,b2)>.05 or (neck-b2)/b2<.05: return None
    if t["last"]<neck*.995 or t["last"]>neck*1.05: return None
    rsi=_rsi(closes,14)
    if rsi is None or not 42<=rsi<=68: return None
    base=min(b1,b2)
    return _signal("W Bottom", f"گردن {neck:.0f} | هدف {neck+(neck-base)*.8:.0f} | حدضرر {base*.98:.0f}",
                   neckline=neck, target=neck+(neck-base)*.8, stop=base*.98)

def _inflection(h):
    if len(h)<42: return None
    # همان NMO -> MOM -> ACC -> JERK و EMA(3)، با تاریخچه مرتب‌شده قدیم به جدید
    bars=list(reversed([b for b in h if b["last"]>0 and b["v"]>0]))
    p=14; window=28
    if len(bars)<42: return None
    nmo=[]
    for off in range(min(len(bars)-p-1,45)):
        vals=[]
        for x in range(off,off+window):
            cp,op=bars[x]["last"],bars[x+p]["last"]
            if cp>0 and op>0: vals.append((cp-op)/op*100)
        if len(vals)<p: nmo.append(50); continue
        cur=(bars[off]["last"]-bars[off+p]["last"])/bars[off+p]["last"]*100
        mn,mx=min(vals),max(vals)
        nmo.append((cur-mn)/(mx-mn)*100 if mx!=mn else 50)
    mom=[nmo[i]-nmo[i+1] for i in range(len(nmo)-1)]
    smooth=[sum(mom[i:i+3])/3 if i+3<=len(mom) else mom[i] for i in range(len(mom))]
    acc=[smooth[i]-smooth[i+1] for i in range(len(smooth)-1)]
    jerk=[acc[i]-acc[i+1] for i in range(len(acc)-1)]
    if len(jerk)<2 or len(nmo)<3 or len(smooth)<3: return None
    ema=[jerk[0]]; alpha=.5
    for v in jerk[1:]: ema.append(alpha*v+(1-alpha)*ema[-1])
    if ema[1]<-.0001 and ema[0]>.0001 and nmo[0]>45 and smooth[0]>0:
        return _signal("Inflection", "عطف مثبت مومنتوم")
    return None

def _ichi_real(h, t, cm):
    # ترجمه عملی بخش ایچیموکو/قدرت حقیقی؛ تشخیص کدبه‌کد تنها با داده معتبر.
    if len(h)<35 or not cm["available"]: return None
    tenkan=(max(b["h"] for b in h[:9])+min(b["l"] for b in h[:9]))/2
    kijun=(max(b["h"] for b in h[:26])+min(b["l"] for b in h[:26]))/2
    if t["last"]>kijun and tenkan>kijun and cm["power"]>=1.2 and cm["net_value"]>0:
        return _signal("Ichimoku+Real", f"قدرت خریدار {cm['power']:.2f} | ورود پول حقیقی")
    return None

def _qm(h, t):
    # QM: توالی سقف-کف-سقف-کف و برگشت به ناحیه QML؛ ATR و نسبت سود به زیان.
    if len(h)<45: return None
    x=list(reversed(h[:80])); tr=[]
    for i in range(1,len(x)):
        tr.append(max(x[i]["h"]-x[i]["l"],abs(x[i]["h"]-x[i-1]["c"]),abs(x[i]["l"]-x[i-1]["c"])))
    atr=sum(tr[-14:])/min(14,len(tr)) if tr else 0
    if atr<=0: return None
    def sh(i): return i>=2 and i<len(x)-2 and x[i]["h"]>=max(x[i-2]["h"],x[i-1]["h"],x[i+1]["h"],x[i+2]["h"])
    def sl(i): return i>=2 and i<len(x)-2 and x[i]["l"]<=min(x[i-2]["l"],x[i-1]["l"],x[i+1]["l"],x[i+2]["l"])
    highs=[i for i in range(3,len(x)-3) if sh(i)]
    lows=[i for i in range(3,len(x)-3) if sl(i)]
    # جستجوی الگوی زمانی: low -> high -> lower low -> high؛ نقطه QML = low پیش از سقف دوم
    for hh in reversed(highs[-10:]):
        ll=[i for i in lows if i<hh]
        if not ll: continue
        l2=ll[-1]
        h1s=[i for i in highs if i<l2]
        if not h1s: continue
        h1=h1s[-1]
        l1s=[i for i in lows if i<h1]
        if not l1s: continue
        l1=l1s[-1]
        if not (x[l2]["l"]<x[l1]["l"] and x[hh]["h"]>x[h1]["h"]): continue
        qml=x[h1]["l"]; stop=x[l2]["l"]
        if abs(t["last"]-qml)>atr*1.5 or t["last"]<=stop: continue
        risk=t["last"]-stop
        return _signal("Quasimodo", f"QML {qml:.0f} | حدضرر {stop:.0f} | هدف {t['last']+risk*2:.0f}",
                       qml=qml, stop=stop, target=t["last"]+risk*2)
    return None

def _ascending_channel(h, t):
    if len(h)<50: return None
    x=list(reversed(h[:55]))
    lows=[b["l"] for b in x]; highs=[b["h"] for b in x]
    # pivot lows with 3 bars either side
    piv=[i for i in range(3,len(x)-3) if lows[i]<=min(lows[i-3:i]) and lows[i]<min(lows[i+1:i+4])]
    if len(piv)<2: return None
    # older anchor and newer higher low
    a,b=piv[-2],piv[-1]
    if lows[b]<=lows[a]: return None
    slope=(lows[b]-lows[a])/(b-a)
    support=lows[b]+slope*(len(x)-1-b)
    width=max(highs[i]-(lows[a]+slope*(i-a)) for i in range(a,b+1))
    if support<=0 or width<support*.08: return None
    pos=(t["last"]-support)/width
    if 0<pos<.4 and t["last"]>lows[max(0,b-2)]:
        return _signal("Ascending Channel", f"موقعیت {pos*100:.0f}% عرض کانال")
    return None

def _golden_support(h, t):
    if len(h)<55: return None
    x=list(reversed(h[:70])); lows=[b["l"] for b in x]; highs=[b["h"] for b in x]
    piv=[i for i in range(4,len(x)-4) if lows[i]<=min(lows[i-3:i]) and lows[i]<min(lows[i+1:i+4])]
    tops=[i for i in range(4,len(x)-4) if highs[i]>=max(highs[i-3:i]) and highs[i]>max(highs[i+1:i+4])]
    best=None
    for ai in piv:
        if not 18<=len(x)-1-ai<=55: continue
        for bi in piv:
            if bi<=ai+5 or bi>ai+35 or lows[ai]<=lows[bi]: continue
            slope=(lows[ai]-lows[bi])/(bi-ai)
            if slope<=0: continue
            support=lows[bi]+slope*(len(x)-1-bi)
            rise=slope*20/support*100 if support else 0
            if not 2<=rise<=25: continue
            width=max((highs[j]-(lows[ai]+slope*(j-ai)) for j in range(ai,bi+1)),default=0)
            wp=width/support*100 if support else 0
            if not 7<=wp<=45: continue
            touches=sum(1 for j in range(ai,bi+1) if abs(lows[j]-(lows[ai]+slope*(j-ai)))/(lows[ai]+slope*(j-ai))<=.025)
            top_touch=sum(1 for j in tops if ai<j<bi and abs(highs[j]-(lows[ai]+slope*(j-ai)+width))/max(width,1)<=.22)
            if touches>=2 and top_touch>=2:
                score=touches*3+top_touch
                if best is None or score>best[0]: best=(score,support,width,rise,touches)
    if not best: return None
    _,support,width,rise,touches=best
    pos=(t["last"]-support)/width if width else 999
    dist=(t["last"]-support)/support*100
    if t["last"]<support*.982 or dist>5 or not 0<pos<=.38: return None
    return _signal("Golden Support", f"حمایت {support:.0f} | فاصله {dist:.1f}% | لمس {touches}",
                   support=support, distance_pct=dist)

def evaluate_combined(history, today, client_type=None):
    """Run all eleven modules and return independent A/B/C/D candidate lanes."""
    h=[_bar(r) for r in history if isinstance(r,dict)]
    h=[b for b in h if _valid(b)]
    h.sort(key=lambda b: b.get("date",0), reverse=True)  # API usually newest first
    t=_bar(today)
    if len(h)<CFG["min_history"] or t["last"]<=0 or t["h"]<=t["l"]:
        return {"eligible":False,"reason":"insufficient_or_invalid_data",
                "lanes":{"A_bottom_hunter":[],"B_movement_start":[],"C_trend_continuation":[],"D_corporate_event":[]}}
    if t["value"]<CFG["min_value"] or t["trades"]<CFG["min_trades"]:
        return {"eligible":False,"reason":"minimum_market_activity_not_met",
                "lanes":{"A_bottom_hunter":[],"B_movement_start":[],"C_trend_continuation":[],"D_corporate_event":[]}}
    cm=client_metrics(client_type,t["last"])
    tests=[
        ("wyckoff",_wyckoff, (h,t,cm), "A"),
        ("breakout",_breakout,(h,t),"B"),
        ("zscore",_zscore,(h,t),"B"),
        ("ichi_real",_ichi_real,(h,t,cm),"C"),
        ("qm",_qm,(h,t),"A"),
        ("ichi_stoch",_ichi_stoch,(h,t),"C"),
        ("explosive",_explosive,(h,t,cm),"C"),
        ("w_bottom",_w_bottom,(h,t),"A"),
        ("inflection",_inflection,(h,),"B"),
        ("asc_channel",_ascending_channel,(h,t),"C"),
        ("golden_support",_golden_support,(h,t),"A"),
    ]
    lanes={"A_bottom_hunter":[],"B_movement_start":[],"C_trend_continuation":[],"D_corporate_event":[]}
    lane_key={"A":"A_bottom_hunter","B":"B_movement_start","C":"C_trend_continuation"}
    errors=[]
    for key,fn,args,lane in tests:
        try:
            result=fn(*args)
            if result:
                result["weight"]=CFG["weights"][key]
                lanes[lane_key[lane]].append(result)
        except Exception as exc:
            errors.append({"module":key,"error":str(exc)})
    lows=[b["l"] for b in h[:60] if b["l"]>0]
    low60=min(lows+[t["l"]]) if lows else t["l"]
    dist=(t["last"]-low60)/low60*100 if low60 else None
    for lane,items in lanes.items():
        items.sort(key=lambda z:z["weight"],reverse=True)
    return {
        "eligible":True,"price":t["last"],"distance_from_60d_low_pct":round(dist,2) if dist is not None else None,
        "real_money":cm,"lanes":lanes,"module_errors":errors,
        "module_hits":sum(len(v) for v in lanes.values()),
        "note":"Laneها مستقل‌اند؛ هیچ شرط MIN_HITS مشترکی بین مسیرها اعمال نمی‌شود."
}
      
