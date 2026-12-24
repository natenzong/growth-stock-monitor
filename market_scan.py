"""Public end-of-session equity research screen. No accounts or orders."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import math, json, time, re
from collections import Counter

ET = ZoneInfo("America/New_York")
CORE=set("KLAC ASML LLY ISRG ETN GEV CEG MU IBM NTRA TTMI BEAM U RLAY".split())
THEMES={
 "global": "TSM ASML SAP NVO AZN BABA MELI SE SONY TM ARM INFY HDB PDD NU SHOP RIO BHP NVS TTE SHEL HSBC",
  "compute_power": "TTMI NVDA DELL VRT AVGO ANET MRVL AMD SMCI ALAB CRDO TSM AMAT LRCX ASML KLAC MU CEG GEV ETN PWR VST NRG FSLR OKLO",
 "health": "BEAM RLAY NTRA TEM RXRX SDGR ABCL CRSP ISRG LLY REGN VRTX TMO DHR NVO BSX GH ALNY NBIX IDXX DXCM",
  "automation": "U ROK TER SYM ABBNY CGNX PATH PTC CDNS SNPS PLTR CRM NOW MSFT GOOGL IBM",
 "digital": "COIN CRCL HOOD MSTR BMNR XYZ PYPL V MA GLXY"
}
THEMES={k:set(v.split()) for k,v in THEMES.items()}
def pos(v):
    return type(v) in (float,int) and math.isfinite(v) and v>0
def rejection(x,day):
    p,h,t=x.get("regularMarketPrice"),x.get("fiftyTwoWeekHigh"),x.get("regularMarketTime")
    if not all(map(pos,[p,h,t])) or datetime.fromtimestamp(t,ET).date()!=day:
        return "missing_price_high_time" if not all(map(pos,[p,h,t])) else "wrong_session"
    if x.get("currency")!="USD" or x.get("quoteType")!="EQUITY" or p>h*1.03:
        return "currency_type_or_high"
    vol,avg=x.get("regularMarketVolume"),x.get("averageDailyVolume3Month")
    if x.get("exchange") in ("PNK","OQB","OQX","OTC","OEM") or not pos(avg) or p*avg<5e6 or not pos(vol) or p*vol<2e6:
        return "liquidity_or_exchange"
    return None

def evaluate(x,day):
    if rejection(x,day): return None
    p,h,t=x["regularMarketPrice"],x["fiftyTwoWeekHigh"],x["regularMarketTime"]
    vol,avg=x["regularMarketVolume"],x["averageDailyVolume3Month"]
    def delta(key):
        v=x.get(key)
        return round(100*(p/v-1),2) if pos(v) else None
    return dict(symbol=x["symbol"],name=x.get("shortName"),price=p,asof=t,
        drawdown=round(100*(p/h-1),2),day=delta("regularMarketPreviousClose"),
        vs50=delta("fiftyDayAverage"),vs200=delta("twoHundredDayAverage"),
        relative_volume=round(vol/avg,2),forward_pe=x.get("forwardPE") if pos(x.get("forwardPE")) else None,
        themes=[k for k,v in THEMES.items() if x["symbol"] in v])

def rank(rows):
    candidates=[r for r in rows if r["symbol"] not in CORE]
    pools={
      "recovery":sorted([r for r in candidates if r["drawdown"]<=-20 and r["vs50"] is not None and r["vs50"]>=0],key=lambda r:r["drawdown"]),
      "unusual_volume":sorted([r for r in candidates if (r["day"] or 0)>2 and r["relative_volume"]>=1.5],key=lambda r:-r["relative_volume"]),
      "selloff":sorted([r for r in candidates if (r["day"] or 0)<-3 and r["relative_volume"]>=1.2],key=lambda r:r["day"]),
      "leadership":sorted([r for r in candidates if r["drawdown"]>=-5 and (r["vs200"] or 0)>10],key=lambda r:-r["vs200"]),
      "thematic":sorted([r for r in candidates if r["themes"] and abs(r["day"] or 0)>1],key=lambda r:-r["relative_volume"])}
    seen=set()
    picks=[]
    for key,pool in pools.items():
        for r in [x for x in pool if x["symbol"] not in seen][:5]:
            seen.add(r["symbol"])
            picks.append(dict(signal=key,**r))
    return picks

def scan():
    import yfinance as yf, pandas as pd, requests, io
    from exchange_calendars import get_calendar
    now=datetime.now(timezone.utc)
    cal=get_calendar("XNYS")
    d=cal.date_to_session(now.astimezone(ET).date(),direction="previous")
    if cal.session_close(d)>now:
        d=cal.previous_session(d)
    day=d.date()
    errors=[]
    lists={}
    for key,page,col in [("sp500","List_of_S%26P_500_companies","Symbol"),("nasdaq100","https://www.slickcharts.com/nasdaq100","Symbol")]:
        try:
            res=requests.get(page if page.startswith("https") else "https://en.wikipedia.org/wiki/"+page,headers={"User-Agent":"EquityResearch/1.0 (public constituent check)"},timeout=12)
            res.raise_for_status()
            table=next(z for z in pd.read_html(io.StringIO(res.text)) if col in z and len(z)>=95)
            lists[key]={str(s).strip().replace(".","-") for s in table[col]}
        except Exception as e:
            if key=="nasdaq100":
                try:
                    data=requests.get("https://api.nasdaq.com/api/quote/list-type/nasdaq100",timeout=12).json()
                    symbols={x["symbol"] for x in data["data"]["data"]["rows"]}
                    if len(symbols)<95: raise ValueError()
                    lists[key]=symbols
                    continue
                except Exception:
                    pass
            errors.append(key+" "+type(e).__name__)
    try:
        url="https://www.ishares.com/us/products/239707/ishares-russell-1000-etf/latest-holdings.csv"
        res=requests.get(url,timeout=15)
        res.raise_for_status()
        raw=res.content.decode("utf-8-sig")
        table=pd.read_csv(io.StringIO(raw),skiprows=next(i for i,l in enumerate(raw.splitlines()) if "Ticker" in l and "Name" in l))
        if len(table)<850: raise ValueError()
        lists["IWB_proxy"]={str(s).replace(".","-") for s in table.loc[table["Asset Class"]=="Equity","Ticker"] if re.fullmatch("[A-Z.]+",str(s))}
    except Exception as e:
        errors.append("IWB proxy "+type(e).__name__)
    rows={}
    received=set()
    rejects=Counter()
    historical={}
    def ingest(data):
        for x in data:
            if not x.get("symbol"): continue
            received.add(x["symbol"])
            r=evaluate(x,day)
            if r: rows[r["symbol"]]=r
            else:
                reason=rejection(x,day)
                rejects[reason]+=1
                if reason=="wrong_session" and x.get("currency")=="USD" and x.get("quoteType")=="EQUITY":
                    historical[x["symbol"]]=x
    eq=yf.EquityQuery
    query=eq("and",[eq("eq",["region","us"]),eq("gte",["intradaymarketcap",500000000]),eq("gte",["intradayprice",3])])
    for off in range(0,2000,250):
        for attempt in range(2):
            try:
                data=yf.screen(query,offset=off,size=250,sortField="intradaymarketcap",sortAsc=False)["quotes"]
                if not data: raise ValueError("empty")
                ingest(data)
                break
            except Exception as e:
                if attempt: errors.append(f"page {off} {type(e).__name__} {str(e)[:100]}")
                else: time.sleep(4)
        if off==250 and not received: break
        time.sleep(1)
    targets=set.union(*THEMES.values(),*lists.values())
    missing=sorted(targets-rows.keys())
    if missing and len(missing)<=1300:
        from yfinance.data import YfData
        for start in range(0,len(missing),50):
            try:
                payload=YfData().get_raw_json("https://query1.finance.yahoo.com/v7/finance/quote",params={"symbols":",".join(missing[start:start+50])},timeout=15)
                ingest(payload["quoteResponse"]["result"])
                time.sleep(0.6)
            except Exception as e:
                errors.append("supplement "+type(e).__name__)
                break
    # During a live session the quote endpoint returns today's quotes, not yesterday's close.
    # Reconstruct the completed session from daily bars; never relabel live quotes.
    from datetime import timedelta
    for start in range(0,len(historical),50):
        symbols=sorted(historical)[start:start+50]
        symbols=[sym for sym in symbols if sym not in rows]
        if not symbols: continue
        try:
            bars=yf.download(symbols,start=str(day-timedelta(days=400)),end=str(day+timedelta(days=1)),auto_adjust=False,group_by="ticker",threads=4,progress=False,timeout=20)
            for sym in symbols:
                try:
                    frame=bars[sym].dropna(subset=["Close","High","Volume"])
                    if len(frame)<252 or frame.index[-1].date()!=day:
                        rejects["historical_missing_session_or_history"]+=1
                        continue
                    close=frame["Close"]
                    # Split-adjusted Yahoo daily close/high, not dividend-adjusted.
                    q=dict(historical[sym],regularMarketPrice=float(close.iloc[-1]),
                        fiftyTwoWeekHigh=float(frame["High"].tail(252).max()),
                        regularMarketTime=cal.session_close(d).timestamp(),
                        regularMarketPreviousClose=float(close.iloc[-2]),
                        fiftyDayAverage=float(close.tail(50).mean()),
                        twoHundredDayAverage=float(close.tail(200).mean()),
                        regularMarketVolume=float(frame["Volume"].iloc[-1]),
                        averageDailyVolume3Month=float(frame["Volume"].iloc[:-1].tail(63).mean()),
                        forwardPE=None)
                    row=evaluate(q,day)
                    if row: rows[sym]=row
                    else: rejects["historical_"+str(rejection(q,day))]+=1
                except Exception as e:
                    rejects["historical_"+type(e).__name__]+=1
        except Exception as e:
            errors.append("history batch "+str(start)+" "+type(e).__name__+" "+str(e)[:100])
        time.sleep(1)
    coverage={k:dict(expected=len(v),scored=len(v & rows.keys()),missing=sorted(v-rows.keys())) for k,v in {**lists,**THEMES}.items()}
    return dict(collected_at=datetime.now(timezone.utc).isoformat(),session=str(day),source="Yahoo Finance via yfinance; Wikipedia S&P, Slickcharts or Nasdaq NDX; IWB ETF proxy",
        status="failed" if len(rows)<500 else "partial" if errors or any(v["missing"] for v in coverage.values()) else "ok",
        errors=errors,rejections=dict(rejects),received=len(received),scored=len(rows),coverage=coverage,
        above200=sum((r["vs200"] or 0)>0 for r in rows.values()),known200=sum(r["vs200"] is not None for r in rows.values()),
        shortlist=rank(rows.values())),rows

if __name__=="__main__":
    try:
        report,rows=scan()
    except Exception as e:
        report,rows=dict(status="failed",collected_at=datetime.now(timezone.utc).isoformat(),errors=[type(e).__name__+": "+str(e)[:150]]),{}
    Path("data").mkdir(exist_ok=True)
    if report["status"]=="failed":
        Path("data/discovery_failure.json").write_text(json.dumps(report,allow_nan=False,separators=(",",":"))+"\n")
    outputs=[] if report["status"]=="failed" else [("discovery",report),("discovery_rows",rows)]
    for name,obj in outputs:
        Path("data/"+name+".json").write_text(json.dumps(obj,allow_nan=False,separators=(",",":"))+"\n")
    print({k:v for k,v in report.items() if k not in ("shortlist","coverage")})
    raise SystemExit(int(report["status"]=="failed"))
