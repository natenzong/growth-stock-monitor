"""Public FRED CSV collector; observation dates are not release timestamps."""
import csv, io, json, math, time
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
def main():
    now=datetime.now(timezone.utc)
    result={"collected_at":now.isoformat(),"series":{}}
    for key,(name,unit) in SERIES.items():
        url="https://fred.stlouisfed.org/graph/fredgraph.csv?id="+key
        errors=[]
        for attempt in range(2):
            try:
                with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=25) as response:
                    rows=list(csv.DictReader(io.StringIO(response.read().decode("utf-8-sig"))))
                valid=[]
                for row in rows:
                    try:
                        value=float(row[key])
                        date=datetime.fromisoformat(row.get("observation_date") or row["DATE"]).date()
                        if math.isfinite(value) and date<=now.date(): valid.append({"date":date.isoformat(),"value":value})
                    except (ValueError,KeyError,TypeError): continue
                valid.sort(key=lambda x:x["date"])
                if not valid: raise ValueError("No valid observations")
                result["series"][key]={"status":"ok","name":name,"unit":unit,"source":url,"latest":valid[-1],"observation_age_days":(now.date()-datetime.fromisoformat(valid[-1]["date"]).date()).days,"observations":valid[-400:],"prior_errors":errors}
                break
            except Exception as exc:
                errors.append(str(exc))
                if attempt==0: time.sleep(2)
        else: result["series"][key]={"status":"error","name":name,"unit":unit,"source":url,"errors":errors}
    result["successful_series"]=sum(x["status"]=="ok" for x in result["series"].values())
    out=Path("data/macro");out.mkdir(parents=True,exist_ok=True)
    (out/"latest.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("Successful series:",result["successful_series"],"/",len(SERIES))
    for key,x in result["series"].items(): print(key,x.get("latest",x.get("errors")))
    if result["successful_series"]!=len(SERIES): raise SystemExit(1)
if __name__=="__main__": main()
