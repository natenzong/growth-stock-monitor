"""Daily gold comparison on common dates. No forward-filled returns."""
import csv,json,math,statistics
from pathlib import Path
from datetime import datetime,timezone,timedelta,date
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo

def download(url):
    with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=12) as f:
        return f.read().decode("utf-8-sig")

def spdr(url):
    import io,zipfile,re
    import xml.etree.ElementTree as ET
    with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=20) as f:
        book=zipfile.ZipFile(io.BytesIO(f.read()))
    strings=[]
    if "xl/sharedStrings.xml" in book.namelist():
        strings=["".join(s.itertext()) for s in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    rows=[]
    for row in (r for fn in book.namelist() if re.fullmatch("xl/worksheets/sheet[0-9]+[.]xml",fn) for r in ET.fromstring(book.read(fn)).findall(".//{*}row")):
        cells={}
        for cell in row.findall("{*}c"):
            v=cell.findtext("{*}v")
            if cell.get("t")=="s": v=strings[int(v)]
            if cell.get("t")=="inlineStr":v="".join(cell.itertext())
            if v: cells[re.sub("[0-9]","",cell.get("r"))]=v.strip()
        if cells:rows.append(cells)
    header=next((x for x in rows if x.get("A")=="Date" and len(x)>5),None)
    if not header: raise ValueError("SPDR headers "+str([str(x)[:120] for x in rows[:8] if len(x)>2]))
    spot=next((k for k,v in header.items() if "spot" in v.lower()),None)
    if not spot:
        spot=next((k for k,v in header.items() if ("lbma" in v.lower() or "gold price" in v.lower()) and "share" not in v.lower()),None)
    if not spot and (header.get("C")!="Ounces of Gold per Share" or not header.get("D","").startswith("NAV/Share")): raise ValueError("unexpected GLD columns")
    tonnes=next((k for k,v in header.items() if "tonnes" in v.lower() ),None)
    prices,held=[],[]
    for row in rows:
        try:
            v=row["A"]
            if v.replace(".","",1).isdigit(): d=(date(1899,12,30)+timedelta(days=int(float(v)))).isoformat()
            else:
                d=None
                for fmt in ("%d-%b-%Y","%m/%d/%Y","%Y-%m-%d","%d-%b-%y","%Y-%m-%d %H:%M:%S"):
                    try: d=datetime.strptime(v,fmt).date().isoformat();break
                    except ValueError:pass
                if not d:continue
            val=float(row[spot].replace(",","").replace("$","")) if spot else float(row["D"].replace(",","").replace("$",""))/float(row["C"])
            prices.append((d,val))
            if tonnes:held.append((d,float(row[tonnes].replace(",",""))))
        except (ValueError,KeyError,OverflowError,ZeroDivisionError):pass
    if not prices: raise ValueError("SPDR format "+str(rows[2:4])[:360])
    return prices,held,header.get(spot,"Implied USD per ounce = NAV/share divided by ounces/share"),header.get(tonnes)

def feed(source,url):
    raw=download(url)
    if source=="XAUUSD":
        return [(r["Date"],r["Close"]) for r in csv.DictReader(raw.splitlines())]
    if source=="LBMA_PM":
        return [(r["d"],r["v"][0]) for r in json.loads(raw) if r.get("v")]
    data=json.loads(raw)["chart"]["result"][0]
    assert data["meta"]["currency"]=="USD"
    return [(datetime.fromtimestamp(t,ZoneInfo("America/New_York")).date().isoformat(),v)
            for t,v in zip(data["timestamp"],data["indicators"]["quote"][0]["close"])]

def clean(rows,end):
    out={}
    for d,v in rows:
        try:
            t=date.fromisoformat(d)
            if t<=end and math.isfinite(float(v)) and float(v)>0: out[t]=float(v)
        except (TypeError,ValueError): pass
    return out

def corr(a,b):
    if len(a)<20: return None
    try: return round(statistics.correlation(a,b),4)
    except statistics.StatisticsError: return None

def returns(a,b,change=False):
    dates=sorted(a.keys() & b.keys())
    pairs=[(a[y]/a[x]-1,b[y]-b[x] if change else b[y]/b[x]-1)
           for x,y in zip(dates,dates[1:]) if (y-x).days<=5]
    if len(pairs)<30:return None
    u,v=zip(*pairs)
    return dict(through=str(dates[-1]),**{str(n):corr(u[-n:],v[-n:]) for n in (30,90,180) if len(u)>=n})

def compare(btc,gold):
    days=sorted(btc.keys() & gold.keys())
    if len(days)<60:raise ValueError("insufficient matched dates")
    last=days[-1]
    ratio={d:btc[d]/gold[d] for d in days}
    stats={}
    for n in (7,30,60,90,180,365):
        target=last-timedelta(days=n)
        start=max((d for d in days if d<=target),default=None)
        if not start or (target-start).days>4: continue
        stats[str(n)]={"from":str(start),**{k:round(100*(s[last]/s[start]-1),4)
              for k,s in [("btc_pct",btc),("gold_pct",gold),("ratio_pct",ratio)]}}
    return dict(date=str(last),btc_usd=btc[last],gold_usd_per_oz=gold[last],
            oz_per_btc=round(ratio[last],6),changes=stats,
            history=[[str(d),gold[d],btc[d],round(ratio[d],6)] for d in days])

def leads(btc,gold):
    # Descriptive, overlapping windows. Gold prior 30 calendar days vs BTC forward.
    days=sorted(btc.keys() & gold.keys())
    from bisect import bisect_right
    def prior(t):
        i=bisect_right(days,t)-1
        return days[i] if i>=0 and (t-days[i]).days<=4 else None
    out={}
    for n in (30,60,90,180):
        pairs=[]
        for d in days:
            a=prior(d-timedelta(days=30))
            end=d+timedelta(days=n)
            b=prior(end)
            if a and b and end<=days[-1]:
                pairs.append((gold[d]/gold[a]-1,btc[b]/btc[d]-1))
        if pairs:
            out[str(n)]={"overlapping_n":len(pairs),"correlation":corr(*zip(*pairs)) if len(pairs)>=90 else None}
    return out

def main():
    now=datetime.now(timezone.utc)
    end=now.astimezone(ZoneInfo("America/New_York")).date()-timedelta(days=1)
    while end.weekday()>4:end-=timedelta(days=1)
    out={"collected_at":now.isoformat(),"cutoff":str(end),"errors":[],"status":"failed"}
    root=Path("data/macro")
    root.mkdir(parents=True,exist_ok=True)
    try:
        data=json.loads((root/"latest.json").read_text())
        def series(k):
            return clean([(x["date"],x["value"]) for x in data["series"].get(k,{}).get("observations",[])],end)
        btc=series("CBBTCUSD")
        for source,url in [
            ("SPDR_SPOT","https://api.spdrgoldshares.com/api/v1/historical-archive?exchange=NYSE&lang=en&product=gld"),
            ("XAUUSD","https://stooq.com/q/d/l/?s=xauusd&i=d"),
            ("LBMA_PM","https://prices.lbma.org.uk/json/gold_pm.json"),
            ("GC_FUTURES","https://query1.finance.yahoo.com/v8/finance/chart/GC%3DF?range=2y&interval=1d")]:
            try:
                if source=="SPDR_SPOT":
                    prices,held,label,weight_label=spdr(url)
                    out.update(archive_column=label,weight_column=weight_label)
                    if "spot" not in label.lower(): source="SPDR_NAV_PROXY" if label.startswith("Implied") else "SPDR_BENCHMARK"
                    gold=clean(prices,end)
                    holdings=clean(held,end)
                    out["gld_tonnes"]=[[str(k),holdings[k]] for k in sorted(holdings)[-90:]]
                else: gold=clean(feed(source,url),end)
                info=compare(btc,gold)
                if (end-date.fromisoformat(info["date"])).days>3: raise ValueError("stale common date")
                out.update(info,source=source,url=url)
                break
            except Exception as e:
                out["errors"].append([source,str(e)[:550]])
        else: raise ValueError("no usable gold and BTC pair")
        real=series("DFII10")
        out.update(macro_collected_at=data["collected_at"],status="ok" if source in ("SPDR_SPOT","XAUUSD") else "proxy",
            return_correlations={"btc_gold":returns(btc,gold),"btc_nasdaq":returns(btc,series("NASDAQCOM")),
               "btc_dollar":returns(btc,series("DTWEXBGS")),"gold_real_yield_change":returns(gold,real,True),
               "btc_real_yield_change":returns(btc,real,True)},
            gold_prior30_vs_btc_forward=leads(btc,gold))
    except Exception as e:
        out["errors"].append(["analysis",str(e)[:140]])
    (root/"gold.json").write_text(json.dumps(out,allow_nan=False)+"\n")
    print({k:v for k,v in out.items() if k not in ("history","changes")})
    if out["status"]=="failed":raise SystemExit(1)
if __name__=="__main__": main()
