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
    ccy=r.get("report_currency","USD")
    facts=doc["facts"].get("us-gaap",{})
    def points(tags,unit):
        for tag in tags:
            for x in facts.get(tag,{}).get("units",{}).get(unit,[]):
                if x.get("form") not in ("10-Q","10-K","10-Q/A","10-K/A","8-K","6-K","20-F","424B4","S-1","S-1/A") or x["filed"]>today or not x.get("start"): continue
                stop=date.fromisoformat(x["end"])
                if abs((stop-end).days)<=8 and 77<=(stop-date.fromisoformat(x["start"])).days<=101:
                    yield x
    out={}
    for key,tags,unit in [
        ("revenue",["Revenues","RevenueFromContractWithCustomerExcludingAssessedTax","SalesRevenueNet","OperatingRevenues"],ccy),
        ("net_income",["NetIncomeLoss","ProfitLoss"],ccy),
        ("gaap_eps",["EarningsPerShareDiluted"],ccy+"/shares")]:
        x=max(points(tags,unit),key=lambda x:(-abs((date.fromisoformat(x["end"])-end).days),x["filed"]),default=None)
        if not x: continue
        out[key]={k:x[k] for k in ("val","end","filed","accn")}
        if key!="gaap_eps" and r.get("report_currency")==ccy and r.get(key) is not None:
            out[key]["within_1pct"]=math.isclose(x["val"],r[key],rel_tol=.01,abs_tol=1)
    return out

def estimate(page,s,r):
    text=" ".join(html.unescape(re.sub("<[^>]+>"," ",page)).split())
    symbol=re.search(r"\("+re.escape(s)+r"\)",text[:5000])
    year=re.search(r"Fiscal Year .*?FY (\d{4})E FY (\d{4})E",text)
    eps=re.search(r"EPS Next Year ([-+]?\d[\d,]*\.?\d*) from ",text)
    if not symbol or not year or not eps or not r.get("fy_end"):
        raise ValueError("unmatched fiscal year or issuer")
    ccy=r.get("eps_currency")
    explicit=re.search(r"Financial currency is ([A-Z]{3})\b",text)
    if ccy not in ("USD","EUR") or (explicit and explicit[1]!=ccy) or (ccy!="USD" and not explicit):
        raise ValueError("currency check needed")
    a=float(eps[1].replace(",",""))
    b=r["eps"]["+1y"]
    extra={}
    if year[2]!=r["fy_end"][:4]:
        # October roll: compare the explicitly dated year, never shift a raw +1y silently.
        current=re.search(r"EPS This Year ([-+]?\d[\d,]*\.?\d*) from ",text)
        if not (s in ("AVGO","CIEN") and current and year[1]==r["fy_end"][:4]
                and r["fy_end"][5:7]=="10" and int(year[2])==int(year[1])+1
                and 350 <= (date.fromisoformat(r["fy_end"])-date.fromisoformat(r["quarter_end"])).days <= 380):
            raise ValueError("unmatched fiscal year or issuer")
        first=float(current[1].replace(",",""))
        base=r["eps"].get("0y")
        if base is None or not math.isclose(first,base,rel_tol=.01):
            raise ValueError("unmatched fiscal year or issuer")
        extra=dict(provider_0y_eps=base,provider_end_raw=r["fy_end"],period_conflict=True,
                   source_next_fy=year[2],source_next_eps=a)
        a=first
    return dict(fy=r["fy_end"][:4],eps=a,currency=ccy,provider_eps=b,
                difference_pct=round(100*(a-b)/abs(b),3) if b else None,
                within_5pct=abs(a-b)<=max(.01,.05*abs(b)),**extra)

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

def supplement(s,now):
    data=json.loads(Path(__file__).with_name("sec_reference.json").read_text()).get("supplement",{})
    d=data.get("records",{}).get(s)
    if not d or not 0 <= (date.fromisoformat(now[:10])-date.fromisoformat(data["asof"])).days <= 30:
        return None
    cik=d["issuer"][0]
    folder=d.get("joint_filer",cik)
    accn=d["accn"].replace("-","")
    if not d["source"].startswith(f"https://www.sec.gov/Archives/edgar/data/{folder}/{accn}/"):
        raise ValueError("invalid accession URL")
    if folder!=cik and (s!="CEG" or not accn.startswith(str(cik).zfill(10))):
        raise ValueError("unexpected joint filer")
    return dict(d,observed=data["asof"])

def same_period(end,r):
    return abs((date.fromisoformat(end)-date.fromisoformat(r["quarter_end"])).days)<=8

def verify(s,r,index,now):
    v={"checked":now,"gaps":[],"warnings":[]}
    try:
        ref=backup(now)
        d=supplement(s,now)
        if not index:
            index=[d["issuer"]] if d else ref.get("index",[])
            v["issuer_snapshot"]=d["observed"] if d else ref.get("asof")
        issuer=v["issuer"]=identity(s,index)
        if d and identity(s,[d["issuer"]])["cik"]!=issuer["cik"]:
            raise ValueError("reference CIK mismatch")
        url=v["filing_source"]="https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"%issuer["cik"]
        try: doc=json.loads(read(url))
        except (OSError,ValueError): doc=None
        q={}
        if doc is not None:
            if int(doc["cik"])!=int(issuer["cik"]): raise ValueError("wrong CIK")
            q=quarter(doc,r,now[:10])
        ccy=r.get("report_currency")
        v["currency"]=ccy
        evidence=d and same_period(d["end"],r) and ccy==d["currency"]
        if evidence:
            v["supplement_source"]=d["source"]
            for k in ("revenue","net_income","gaap_eps"):
                if k not in q and d[k] is not None:
                    v["filing_snapshot"]=d["observed"]
                    q[k]=dict(val=d[k],end=d["end"],accn=d["accn"],source=d["source"])
        elif ref and ccy=="USD" and s in ref["quarters"] and issuer["cik"]==identity(s,ref["index"])["cik"]:
            for k,x in ref["quarters"][s].items():
                if k not in q and x["filed"]<=now[:10] and same_period(x["end"],r):
                    v["filing_snapshot"]=ref["asof"]
                    q[k]=dict(x)
        v["quarter"]=q
        for k in ("revenue","net_income"):
            if k not in q:
                v["gaps"].append(k+": no comparable filing")
                continue
            x=q[k]
            if r.get(k) is None or ccy not in ("USD","EUR"):
                v["gaps"].append(k+": missing provider value or currency")
                continue
            x["within_1pct"]=math.isclose(x["val"],r[k],rel_tol=.01,abs_tol=1)
            if x["within_1pct"]: continue
            # Only override the specific zero verified against the IPO quarterly table.
            if (s=="ANT" and k=="net_income" and evidence and ccy=="USD"
                and issuer["cik"]==2130357 and x["accn"]==d["accn"]=="0001628280-26-074944"
                and x["end"]==r["quarter_end"]=="2026-09-30" and r[k]==0
                and x["val"]==d[k]==-23291000000 and q.get("revenue",{}).get("within_1pct")
                and q["revenue"]["end"]==x["end"] and q["revenue"]["val"]==16956000000):
                v["sec_override"]=dict(field=k,provider_value=r[k],filed_value=x["val"],source=d["source"])
                v["warnings"].append("Provider zero conflicts with filing; use SEC reported_quarter only")
                continue
            if s=="MSTR" and evidence and k=="net_income" and x["end"]==d["end"]:
                common=x["val"]-d["preferred_dividends"]+d["repurchase_contribution"]
                if common==d["common_income"]==r[k]:
                    v["common_income_bridge"]={key:d[key] for key in
                        ("preferred_dividends","repurchase_contribution","common_income","source")}
                    v["warnings"].append("Provider reports common income; reconciled to GAAP net income")
                    continue
            v["gaps"].append(k+": mismatch")
        if "gaap_eps" not in q: v["warnings"].append("Diluted GAAP EPS unavailable")
    except Exception as e:
        v["gaps"].append("SEC "+(str(e)[:90] if isinstance(e,ValueError) else type(e).__name__))
    v["sec_gaps"]=list(v["gaps"])
    v["sec_status"]="review" if v["sec_gaps"] else "SEC override" if v.get("sec_override") else "reconciled" if v.get("common_income_bridge") else "matched"
    try:
        url=v["forecast_source"]="https://stockanalysis.com/stocks/"+s.lower()+"/forecast/"
        e=v["forecast"]=estimate(read(url),s,r)
        if e.get("period_conflict"):
            v["warnings"].append("Provider +1y end matches source current FY. Compared by explicit fiscal date; do not relabel +1y as following FY.")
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
        if v.get("schema")!=3 or not v.get("sec_status") or v.get("issuer_snapshot") or v.get("filing_snapshot") or v.get("checked","")<r.get("retrieved","") or v.get("gaps"):
            v=verify(s,r,index,now)
        v["schema"]=3
        v["quote_batch"]=batch["quote_batch"]
        v["stress"]=stress(r)
        return v
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=dict(zip(TICKERS,pool.map(check,TICKERS)))
    for s,v in rows.items():
        r=batch["rows"][s]
        r["validation"]=v
        # Preserve the raw feed separately and use filing facts for the reported quarter.
        r.pop("reported_quarter",None)
        q=v.get("quarter",{})
        if "revenue" in q and "net_income" in q and q["revenue"]["end"]==q["net_income"]["end"]:
            r["reported_quarter"]=dict(end=q["revenue"]["end"],currency=v["currency"],
                revenue=q["revenue"]["val"],net_income=q["net_income"]["val"],
                gaap_eps=q.get("gaap_eps",{}).get("val"),source="SEC",comparison=v["sec_status"])
    batch["sec_gaps"]={s:v["sec_gaps"] for s,v in rows.items() if v["sec_gaps"]}
    batch["validation_notes"]="Issuer via "+INDEX+". SEC quarter close +/-8 days, GAAP in reported currency, dated SEC archives when live tags unavailable. Forecast page may share upstream estimates; not independent analyst confirmation. Stress holds price or sales constant; not normalized forecasts or buy levels."
    batch["validation_gaps"]={s:v["gaps"] for s,v in rows.items() if v["gaps"]}
    tmp=path.with_suffix(".checks")
    tmp.write_text(json.dumps(batch,indent=1,allow_nan=False)+"\n")
    tmp.replace(path)
    print("Validation gaps:",batch["validation_gaps"])
    if batch["validation_gaps"]: print("::warning::Review partial public validation")
if __name__=="__main__": main()