"""Public BTC aggregates. No credentials. All timestamps UTC, rates in percent."""
import datetime as dt
import html
import json
import math
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path("data")
LIQ = "https://liqwall.com/coins/btc"
SPOT = "https://fmchart.com/markets/volume-overview/cvd-analytics/bitcoin/"
NUM = r"([+-]?[0-9][0-9,.]*[KMBT]?)"


def value(x):
    x = x.replace(",", "")
    return float(x.rstrip("KMBT")) * dict(K=1e3, M=1e6, B=1e9, T=1e12).get(x[-1], 1)


def match(pattern, s):
    m = re.search(pattern, s)
    if not m:
        raise ValueError("missing or changed source field")
    return m.groups()


def stamp(s, fmt):
    return dt.datetime.strptime(s, fmt).replace(tzinfo=dt.timezone.utc).isoformat()


def text(raw):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", raw)).replace("−", "-").split())


def derivatives(raw):
    s = text(raw)
    when, price = match(r"As of (.{12,35}?) UTC, BTC is at \$"+NUM, s)
    total, longs, shorts = match(r"In 24 hours, \$"+NUM+r" of BTC positions were liquidated: \$"+
                                  NUM+r" of longs and \$"+NUM+r" of shorts", s)
    rate, = match(NUM+r"% per 8 hours on Binance", s)
    avg, = match(NUM+r"% on average across exchanges", s)
    oi, change = match(r"Open interest across exchanges is \$"+NUM+r", "+NUM+r"% in 24 hours", s)
    if abs(value(total)-value(longs)-value(shorts)) > max(100, .04*value(total)):
        raise ValueError("liquidation totals disagree")
    if min(map(value,[total,longs,shorts])) < 0 or min(value(price),value(oi)) <= 0 or value(change)<-100:
        raise ValueError("invalid derivatives")
    return dict(asof=stamp(when,"%H:%M, %B %d, %Y"), btc_usd=value(price),
                long_liquidated_usd_24h=value(longs), short_liquidated_usd_24h=value(shorts),
                binance_funding_pct_8h=value(rate), average_funding_pct=value(avg),
                open_interest_usd=value(oi), oi_change_pct_24h=value(change))


def spot(raw):
    s = text(raw)
    when, buy, sell, delta = match(r"In the 24 hours to (.{15,36}?), takers bought "+NUM+
        r" BTC and sold "+NUM+r" BTC .{0,120}?net delta of "+NUM+" BTC", s)
    if min(value(buy),value(sell))<0 or abs(value(buy)-value(sell)-value(delta))>max(12,.002*(value(buy)+value(sell))):
        raise ValueError("spot totals disagree")
    return dict(asof=stamp(when,"%H:%M UTC on %b %d, %Y"), taker_buy_btc_24h=value(buy),
                taker_sell_btc_24h=value(sell), net_taker_btc_24h=value(delta))


def daily(raw):
    s = text(raw)
    day, end, _, _, _, buy, sell, delta = match(r"([A-Z][a-z]{2} \d{1,2}, \d{4}) \(to (\d\d:\d\d)\) "+
                                             " ".join([NUM]*6), s)
    return dict(asof=stamp(day+" "+end,"%b %d, %Y %H:%M"), net_taker_btc_utc_day=value(delta))


def price(raw):
    q = json.loads(raw)["quotes"]["bitcoin"]
    if q["id"]!="bitcoin" or q["symbol"]!="BTC" or q["usd"]<=0:
        raise ValueError("invalid price")
    return dict(asof=q["updated"], btc_usd=q["usd"], return_pct_24h=q["24h"])


def read(url):
    if not url.startswith("https://"):
        return Path(url).read_text()
    req = Request(url,headers={"User-Agent":"BTC-market-monitor/1.0","Accept":"text/html"})
    with urlopen(req,timeout=15) as response:
        return response.read(3000000).decode("utf8")


def collect(fetch=read, clock=time.time, pause=time.sleep):
    sources = {}
    cache = {}
    for key, url, parse in [('price','data/crypto_latest.json',price),('derivatives',LIQ,derivatives),
                            ('spot',SPOT,spot),('day',SPOT,daily)]:
        for attempt in range(2):
            try:
                if url not in cache:
                    cache[url]=fetch(url)
                row=parse(cache[url])
                ts=dt.datetime.fromisoformat(row['asof'].replace('Z','+00:00'))
                if not ts.tzinfo or not -60 <= clock()-ts.timestamp() <= 5400:
                    raise ValueError("stale or future observation")
                if not all(math.isfinite(v) for k,v in row.items() if k!='asof'):
                    raise ValueError("invalid number")
                sources[key]=dict(source=url,status="ok",**row)
                break
            except Exception as exc:
                cache.pop(url,None)
                sources[key]=dict(source=url,status="missing",error=type(exc).__name__+
                    (": "+str(exc)[:80] if type(exc)==ValueError else ""))
                if not attempt:
                    pause(2)
    errors=[k for k,v in sources.items() if v['status']!='ok']
    if 'price' not in errors and 'derivatives' not in errors:
        if abs(sources['price']['btc_usd']/sources['derivatives']['btc_usd']-1)>.03:
            errors.append("price disagreement >3%")
    return dict(schema=1,collected_at=dt.datetime.fromtimestamp(clock(),dt.timezone.utc).isoformat(),
                sources=sources,errors=errors,status="partial" if errors else "ok")


def response_24h(result):
    """Descriptive, not causal. Compare signed price return to absolute net taker volume."""
    try:
        rows=result["sources"]
        price,spot=rows["price"],rows["spot"]
        if price["status"]!="ok" or spot["status"]!="ok" or "price disagreement >3%" in result["errors"]:
            return {"status":"unavailable"}
        def ts(row):
            return dt.datetime.fromisoformat(row["asof"].replace("Z","+00:00"))
        if abs((ts(price)-ts(spot)).total_seconds())>900:
            return {"status":"unaligned"}
        change=price["return_pct_24h"]
        buy,sell,delta=(spot[k] for k in ("taker_buy_btc_24h","taker_sell_btc_24h","net_taker_btc_24h"))
        if not all(math.isfinite(x) for x in (change,buy,sell,delta)) or min(buy,sell)<0 or buy+sell<=0:
            return {"status":"unavailable"}
        imbalance=100*delta/(buy+sell)
        out={"status":"watch_only","imbalance_pct":round(imbalance,3)}
        # Noise guard, not a calibrated trading threshold.
        if abs(imbalance)<0.5 or abs(delta)<100:
            return dict(out,status="near_balance")
        out["return_pct_per_1000_abs_net_btc"]=round(change*1000/abs(delta),3)
        out["flow"]="net_buy" if delta>0 else "net_sell"
        out["pattern"]=("aligned" if change*delta>0 else
                        "selling_absorbed" if delta<0 else "buying_absorbed")
        return out
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError,AttributeError):
        return {"status":"unavailable"}


if __name__=="__main__":
    result=collect()
    result["spot_response_24h"]=response_24h(result)
    ROOT.mkdir(exist_ok=True)
    out=ROOT/"btc_indicators.json"
    tmp=out.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    tmp.replace(out)
    print("BTC indicators:",result['status'],result['errors'])
    if result['errors']:
        print("::warning::Partial BTC data. Check data/btc_indicators.json")
