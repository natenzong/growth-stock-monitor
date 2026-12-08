"""Public FRED CSV collector; observation dates are not release timestamps."""
import csv, io, json, math, os
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request

SERIES = {
"DFF":("Fed funds effective rate","percent"),"DGS10":("10-year Treasury","percent"),
"DFII10":("10-year real yield","percent"),"T10YIE":("10-year breakeven","percent"),
"DTWEXBGS":("Broad dollar index","index"),"BAMLH0A0HYM2":("High yield OAS","percent"),
"VIXCLS":("VIX","index"),"NASDAQCOM":("Nasdaq Composite","index"),
"CPIAUCSL":("CPI","index"),"PCEPI":("PCE price index","index"),
"UNRATE":("Unemployment","percent"),"PAYEMS":("Nonfarm payrolls","thousands"),
"WALCL":("Fed assets","million USD"),"WTREGEN":("Treasury general account weekly","million USD"),
"RRPONTSYD":("Overnight reverse repo","billion USD"),"M2SL":("US M2","billion USD"),
"ECBASSETSW":("ECB assets","million EUR"),"DEXUSEU":("USD per EUR","USD/EUR"),
"CBBTCUSD":("Coinbase BTC USD","USD")}
def collect(key, name, unit, now):
    csv_url="https://fred.stlouisfed.org/graph/fredgraph.csv?"+urlencode({"id":key,"cosd":"1990-01-01"})
    api_key=os.getenv("FRED_API_KEY","").strip()
    api_base="https://api.stlouisfed.org/fred/series/observations"
    sources=[]
    if api_key:
        sources.append(("api",api_base+"?"+urlencode({"series_id":key,"api_key":api_key,"file_type":"json","sort_order":"desc","limit":500}),api_base))
    sources.append(("csv",csv_url,csv_url))
    errors=[]
    for kind,url,public_url in sources:
        try:
            with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"*/*"}),timeout=12) as response:
                raw=response.read().decode("utf-8-sig")
            rows=json.loads(raw)["observations"] if kind=="api" else csv.DictReader(io.StringIO(raw))
            valid=[]
            for row in rows:
                try:
                    value=float(row["value"] if kind=="api" else row[key])
                    date=datetime.fromisoformat(row.get("date") or row.get("observation_date") or row["DATE"]).date()
                    if math.isfinite(value) and date<=now.date(): valid.append({"date":date.isoformat(),"value":value})
                except (ValueError,KeyError,TypeError): continue
            valid.sort(key=lambda x:x["date"])
            if not valid: raise ValueError("No valid observations")
            return {"status":"ok","name":name,"unit":unit,"source":public_url,"latest":valid[-1],"observation_age_days":(now.date()-datetime.fromisoformat(valid[-1]["date"]).date()).days,"observations":valid[-400:],"prior_errors":errors}
        except Exception as exc:
            msg=str(exc)
            if api_key: msg=msg.replace(api_key,"[redacted]")
            errors.append(kind+": "+msg)
    return {"status":"error","name":name,"unit":unit,"source":csv_url,"errors":errors}
def main():
    now=datetime.now(timezone.utc)
    result={"collected_at":now.isoformat(),"series":{}}
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs={pool.submit(collect,key,name,unit,now):key for key,(name,unit) in SERIES.items()}
        for future in as_completed(jobs):
            key=jobs[future]
            x=future.result()
            result["series"][key]=x
            print(key,x.get("latest",x.get("errors")),flush=True)
    result["successful_series"]=sum(x["status"]=="ok" for x in result["series"].values())
    result["completed_at"]=datetime.now(timezone.utc).isoformat()
    out=Path("data/macro");out.mkdir(parents=True,exist_ok=True)
    (out/"latest.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("Successful series:",result["successful_series"],"/",len(SERIES),flush=True)
    if result["successful_series"]!=len(SERIES): raise SystemExit(1)
if __name__=="__main__": main()
