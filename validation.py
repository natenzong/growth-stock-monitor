"""Public evidence only. Distinguish filed numbers, forecast comparisons and stress tests."""
import html,json,math,re,time
from datetime import datetime,date,timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request,urlopen
from stock_monitor import OUT,TICKERS

INDEX="https://www.sec.gov/files/company_tickers_exchange.json"
AGENT="GrowthMonitor/1.0 (https://github.com/natenzong/growth-stock-monitor)"
NAMES=dict(TTMI="ttm technologies",BEAM="beam therapeutics",U="unity software",RLAY="relay therapeutics",
 NTRA="natera",MU="micron",NVDA="nvidia",IBM="international business machines",KLAC="kla",ANT="anthropic",
 TSLA="tesla",SPCX="space exploration technologies",LLY="lilly",ASML="asml",DELL="dell",
 ISRG="intuitive surgical",ETN="eaton",GEV="ge vernova",CEG="constellation energy",MSTR="strategy",
 VRTX="vertex pharmaceuticals",TMO="thermo fisher",DHR="danaher",BSX="boston scientific",
 SYK="stryker",HUM="humana",AVGO="broadcom",ANET="arista networks",VRT="vertiv",
 CIEN="ciena",PWR="quanta services",POWL="powell industries",APH="amphenol")

def read(url):
    time.sleep(.45)
    with urlopen(Request(url,headers={"User-Agent":AGENT}),timeout=10) as f:
        return f.read().decode()

def identity(s,rows):
    found=[x for x in rows if x[2]==s and x[3] in ("Nasdaq","NYSE")
           and NAMES[s] in x[1].lower()]
    if len(found)!=1: raise ValueError("issuer mismatch")
    cik,name,_,exchange=found[0]
    return dict(cik=cik,name=name,exchange=exchange)

def quarter(doc,r,today):
    end=date.fromisoformat(r["quarter_end"])
    facts=doc["facts"].get("us-gaap",{})
    def points(tags,unit):
        for tag in tags:
            for x in facts.get(tag,{}).get("units",{}).get(unit,[]):
                if x.get("form") not in ("10-Q","10-K","10-Q/A","10-K/A","8-K") or x["filed"]>today or not x.get("start"): continue
                stop=date.fromisoformat(x["end"])
                if abs((stop-end).days)<=8 and 77<=(stop-date.fromisoformat(x["start"])).days<=101:
                    yield x
    out={}
    for key,tags,unit in [
        ("revenue",["Revenues","RevenueFromContractWithCustomerExcludingAssessedTax","SalesRevenueNet"],"USD"),
        ("net_income",["NetIncomeLoss","ProfitLoss"],"USD"),
        ("gaap_eps",["EarningsPerShareDiluted"],"USD/shares")]:
        x=max(points(tags,unit),key=lambda x:x["filed"],default=None)
        if not x: continue
        out[key]={k:x[k] for k in ("val","end","filed","accn")}
        if key!="gaap_eps" and r.get("report_currency")=="USD" and r.get(key) is not None:
            out[key]["within_1pct"]=math.isclose(x["val"],r[key],rel_tol=.01,abs_tol=1)
    return out

def estimate(page,s,r):
    text=" ".join(html.unescape(re.sub("<[^>]+>"," ",page)).split())
    symbol=re.search(r"\("+re.escape(s)+r"\)",text[:5000])
    year=re.search(r"Fiscal Year .*?FY (\d{4})E FY (\d{4})E",text)
    eps=re.search(r"EPS Next Year ([-+]?\d[\d,]*\.?\d*) from ",text)
    if not symbol or not year or not eps or not r.get("fy_end") or year[2]!=r["fy_end"][:4]:
        raise ValueError("unmatched fiscal year or issuer")
    if r.get("eps_currency")!="USD": raise ValueError("currency check needed")
    a=float(eps[1].replace(",",""))
    b=r["eps"]["+1y"]
    return dict(fy=year[2],eps=a,within_5pct=abs(a-b)<=max(.01,.05*abs(b)))

def stress(row):
    p=row.get("price")
    if not p or p<=0: return {}
    result={}
    if row.get("next_fy_pe") and row["next_fy_pe"]>0:
        result["pe_if_eps_falls_pct"]={str(cut):round(p/(row["eps"]["+1y"]*row.get("eurusd",1)*(1-cut/100)),2)
            for cut in (25,50,75)}
    if row.get("price_sales") and row["price_sales"]>0:
        result["implied_pe_at_net_margin_pct"]={str(m):round(row["price_sales"]*100/m,2) for m in (10,20,30)}
    if row.get("freeCashflow") is not None and row.get("shares") and row.get("report_currency")=="USD":
        result["provider_fcf_yield_pct"]=round(100*row["freeCashflow"]/(row["shares"]*p),3)
    return result

def backup(now):
    ref=json.loads(Path(__file__).with_name("sec_reference.json").read_text())
    if not 0 <= (date.fromisoformat(now[:10])-date.fromisoformat(ref["asof"])).days <= 30: return {}
    return ref

def verify(s,r,index,now):
    v={"checked":now,"gaps":[]}
    try:
        ref=backup(now)
        if not index:
            index=ref.get("index",[])
            v["issuer_snapshot"]=ref.get("asof")
        issuer=v["issuer"]=identity(s,index)
        url=v["filing_source"]="https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"%issuer["cik"]
        try: doc=json.loads(read(url))
        except Exception: doc=None
        if doc is not None:
            if int(doc["cik"])!=int(issuer["cik"]): raise ValueError("wrong CIK")
            q=quarter(doc,r,now[:10])
        else:
            q={}
            if ref and issuer["cik"]==identity(s,ref["index"])["cik"]:
                v["filing_snapshot"]=ref["asof"]
                for k,x in ref["quarters"].get(s,{}).items():
                    if abs((date.fromisoformat(x["end"])-date.fromisoformat(r["quarter_end"])).days)>8: continue
                    q[k]=dict(x)
                    if k!="gaap_eps" and r.get("report_currency")=="USD" and r.get(k) is not None:
                        q[k]["within_1pct"]=math.isclose(x["val"],r[k],rel_tol=.01,abs_tol=1)
        v["quarter"]=q
        for k in ("revenue","net_income"):
            ok=q.get(k,{}).get("within_1pct")
            if ok is not True: v["gaps"].append(k+(": mismatch" if ok is False else ": no comparable filing"))
    except Exception as e: v["gaps"].append("SEC "+type(e).__name__)
    try:
        url=v["forecast_source"]="https://stockanalysis.com/stocks/"+s.lower()+"/forecast/"
        e=v["forecast"]=estimate(read(url),s,r)
        if not e["within_5pct"]: v["gaps"].append("forecast difference")
    except Exception as e: v["gaps"].append("forecast "+(str(e) if str(e) in ("currency check needed","unmatched fiscal year or issuer") else type(e).__name__))
    return v

def main():
    path=OUT/"research.json"
    batch=json.loads(path.read_text())
    prices=json.loads((OUT/"latest.json").read_text())
    if batch["quote_batch"]!=prices["collected_at"]: raise ValueError("mismatched batches")
    now=datetime.now(timezone.utc).isoformat()
    if batch["session"]!=now[:10]: return
    try: index=json.loads(read(INDEX))["data"]
    except Exception: index=[]
    def check(s):
        r=batch["rows"][s]
        v=r.get("validation",{})
        if not v or v.get("issuer_snapshot") or v.get("filing_snapshot") or v.get("checked","")<r.get("retrieved","") or v.get("gaps"):
            v=verify(s,r,index,now)
        v["quote_batch"]=batch["quote_batch"]
        v["stress"]=stress(r)
        return v
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=dict(zip(TICKERS,pool.map(check,TICKERS)))
    for s,v in rows.items(): batch["rows"][s]["validation"]=v
    batch["validation_notes"]="Issuer via "+INDEX+". SEC quarter close +/-8 days, USD GAAP. Forecast page may share upstream estimates; not independent analyst confirmation. Stress holds price or sales constant; not normalized forecasts or buy levels."
    batch["validation_gaps"]={s:v["gaps"] for s,v in rows.items() if v["gaps"]}
    tmp=path.with_suffix(".checks")
    tmp.write_text(json.dumps(batch,indent=1,allow_nan=False)+"\n")
    tmp.replace(path)
    print("Validation gaps:",batch["validation_gaps"])
    if batch["validation_gaps"]: print("::warning::Review partial public validation")
if __name__=="__main__": main()