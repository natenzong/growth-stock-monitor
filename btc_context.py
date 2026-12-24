"""Supplemental public BTC evidence. No private inputs or credentials."""
import calendar, datetime as dt, json, math, re, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

UTC=dt.timezone.utc
WHALE="https://charts.bgeometrics.com/files/coin_10k_1k.json"
MVRV="https://algoros.ai/bitcoin/mvrv-realized-price/"
STABLE="https://stablecoins.llama.fi/stablecoincharts/all?stablecoin="
YAHOO="https://query1.finance.yahoo.com/v8/finance/chart/"
ROOT=Path("data")

def read(url):
    with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=12) as res:
        return res.read().decode()

def stamp(t):
    return dt.datetime.fromtimestamp(t,UTC)

def positive(x):
    v=float(x)
    if not math.isfinite(v) or v<=0: raise ValueError("invalid level")
    return v

def fresh(day,now):
    if not 0 <= (now.date()-day).days <= 2:
        raise ValueError("stale or future daily observation")

def changes(values,day,now):
    fresh(day,now)
    v=positive(values[day])
    out={"date":day.isoformat(),"level":round(v,4)}
    for n in (7,30):
        old=positive(values[day-dt.timedelta(days=n)])
        out[f"change_{n}d"]=round(v-old,4)
        out[f"pct_{n}d"]=round(100*(v/old-1),4)
    return out

def whales(get,now):
    values={stamp(t/1000).date():v for t,v in json.loads(get(WHALE))}
    if not 1e5<positive(values[max(values)])<21e6: raise ValueError("unexpected BTC units")
    return dict(source=WHALE,cohort="addresses holding 1000 to 10000 BTC",unit="BTC",
                interpretation="address balance proxy only; custody and threshold migrations possible",
                **changes(values,max(values),now))

def mvrv(get,now):
    page=get(MVRV)
    m=re.search(r'Bitcoin MVRV was ([\d.]+) on (\d+/\d+/\d{4})\. The closing price was \$([\d,]+) and the realized price was \$([\d,]+)',page)
    if not m: raise ValueError("MVRV page format")
    date=dt.datetime.strptime(m[2],"%m/%d/%Y").date()
    fresh(date,now)
    ratio,close,realized=[positive(m[k].replace(",","")) for k in (1,3,4)]
    if abs(close/realized-ratio)>.002: raise ValueError("MVRV mismatch")
    return dict(source=MVRV,date=date.isoformat(),ratio=ratio,close_usd=close,realized_price_usd=realized)

def stable(get,now):
    data={}
    for sym,code in [("USDT","1"),("USDC","2")]:
        rows=json.loads(get(STABLE+code))
        data[sym]={stamp(int(x["date"])).date():x["totalCirculating"].get("peggedUSD") for x in rows}
    common=set(data["USDT"]) & set(data["USDC"])
    day=max(common)
    combo={d:sum(positive(x[d]) for x in data.values()) for d in
           (day,day-dt.timedelta(days=7),day-dt.timedelta(days=30))}
    return dict(sources=[STABLE+"1",STABLE+"2"],unit="circulating tokens, combined at par, not market value",
                combined=changes(combo,day,now),**{s:changes(v,day,now) for s,v in data.items()})

def contract(now):
    # Next calendar month avoids using an expiring or continuous contract.
    year,month=now.year+now.month//12,now.month%12+1
    return f"BTC{'FGHJKMNQUVXZ'[month-1]}{year%100:02d}.CME"

def basis(get,now):
    symbol=contract(now)
    urls=[]
    def chart(s,interval):
        url=YAHOO+s+"?range=5d&interval="+interval
        urls.append(url)
        r=json.loads(get(url))["chart"]["result"][0]
        m=r["meta"]
        if m["symbol"]!=s or m["currency"]!="USD": raise ValueError("wrong symbol or currency")
        return r
    m=chart(symbol,"1h")["meta"]
    if not m.get("isCMEFuture") or m["exchangeName"]!="CME" or m["instrumentType"]!="FUTURE":
        raise ValueError("wrong futures venue")
    t=int(m["regularMarketTime"])
    if not -60<=now.timestamp()-t<=5400: raise ValueError("stale CME contract")
    fut=positive(m["regularMarketPrice"])
    r=chart("BTC-USD","5m")
    if r["meta"]["instrumentType"]!="CRYPTOCURRENCY": raise ValueError("wrong spot instrument")
    # Only completed spot bars ending no later than the futures trade.
    bars=[(int(a)+300,p) for a,p in zip(r["timestamp"][:-1],r["indicators"]["quote"][0]["close"][:-1])
          if p and 0<=t-int(a)-300<=300]
    if not bars: raise ValueError("no aligned 5m spot close")
    ts,price=max(bars)
    spot=positive(price)
    if now.timestamp()-ts>5400: raise ValueError("stale spot")
    return dict(sources=urls,contract=symbol,futures_usd=fut,spot_usd=round(spot,2),
                futures_asof=stamp(t).isoformat(),spot_asof=stamp(ts).isoformat(),
                basis_usd=round(fut-spot,2),basis_pct=round(100*(fut/spot-1),4),
                method="raw next-calendar-month premium, not annualized or official settlement")

DAY=dt.timedelta(days=1)

def recovery(row,previous,now):
    """Use only completed UTC observations. Keep a dated audit trail across runs."""
    yesterday=now.astimezone(UTC).date()-DAY
    history={}
    def add(r):
        day=dt.date.fromisoformat(r["date"])
        close,rp,ratio=(positive(r[k]) for k in ("close_usd","realized_price_usd","ratio"))
        if day>yesterday or abs(close/rp-ratio)>.002:
            raise ValueError("unfinished close or inconsistent ratio")
        history[day]=dict(date=day.isoformat(),close_usd=close,realized_price_usd=rp,ratio=ratio)
        return day
    out=dict(source=MVRV,status="partial",stage=None,streak=None,history=[],review_only=True)
    try:
        old=previous.get("recovery",{})
        if old.get("source")==MVRV:
            for record in old.get("history",[]): add(record)
        else:
            seed=previous.get("indicators",{}).get("mvrv",{})
            if seed.get("status")=="ok" and seed.get("source")==MVRV:
                add(seed)
        if row.get("status")!="ok" or row.get("source")!=MVRV:
            raise ValueError("daily MVRV unavailable")
        day=add(row)
        if day!=yesterday: raise ValueError("awaiting latest completed UTC date")
        for expired in sorted(history)[:-60]: del history[expired]
        cursor=day
        while cursor in history and history[cursor]["close_usd"]>history[cursor]["realized_price_usd"]:
            cursor-=DAY
        n=(day-cursor).days
        out.update(asof=day.isoformat(),verified_days=n)
        if cursor not in history and n<30:
            raise ValueError("missing preceding daily close, streak unconfirmed")
        stage=sum(n>=x for x in (1,7,14,30))
        out.update(status="ok",stage=stage,streak=n,lower_bound=cursor not in history,
                   next_days=next((x for x in (1,7,14,30) if x>n),None),
                   gap_pct=round(100*(history[day]["close_usd"]/history[day]["realized_price_usd"]-1),4))
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as exc:
        out["reason"]=str(exc)[:100]
    out["history"]=[history[d] for d in sorted(history)[-60:]]
    return out

JOBS={"whale_balance":whales,"mvrv":mvrv,"stablecoins":stable,"cme_basis":basis}
def collect(get=read,now=None,previous=None):
    now=now or dt.datetime.now(UTC)
    def run(k):
        prior=(previous or {}).get("indicators",{}).get(k,{})
        if k!="cme_basis" and prior.get("status")=="ok":
            try:
                age=(now-dt.datetime.fromisoformat(prior["retrieved"])).total_seconds()
                fresh(dt.date.fromisoformat((prior["combined"] if k=="stablecoins" else prior)["date"]),now)
                if 0<=age<21600 and (k!="mvrv" or prior["date"]==(now.date()-DAY).isoformat()): return prior
            except (KeyError,TypeError,ValueError): pass
        for attempt in range(2):
            try:
                return dict(status="ok",retrieved=now.isoformat(),**JOBS[k](get,now))
            except Exception as exc:
                err=str(exc)[:90] if type(exc)==ValueError else type(exc).__name__
                if not attempt and get is read: time.sleep(1)
        return dict(status="missing",error=err)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=dict(zip(JOBS,pool.map(run,JOBS)))
    missing=[k for k,v in rows.items() if v["status"]!="ok"]
    rec=recovery(rows["mvrv"],previous or {},now)
    if rec["status"]!="ok" and "mvrv" not in missing: missing.append("recovery")
    return dict(schema=1,collected_at=now.isoformat(),indicators=rows,missing=missing,recovery=rec,
                status="partial" if missing else "ok")

if __name__=="__main__":
    path=ROOT/"btc_context.json"
    ROOT.mkdir(exist_ok=True)
    try: prev=json.loads(path.read_text())
    except (OSError,ValueError): prev={}
    result=collect(previous=prev)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)
    print("BTC context",result["status"],result["missing"])
    if result["missing"]: print("::warning::Incomplete BTC context. See data/btc_context.json")
