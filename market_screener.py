"""Daily discovery only; never an executable quote or buy signal."""
import io, json, math, time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import requests
import yfinance as yf
import pandas_market_calendars as mcal

OUT = Path("data/screener/latest.json")
ADR = "ASML TSM NVO SAP AZN SHEL TM SONY UL BABA HDB INFY MELI SE".split()
def finite(x):
    try:
        x=float(x)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def universe():
    groups={"international_selected":ADR}
    errors={}
    for name,url,col in [
        ("sp500","https://en.wikipedia.org/wiki/List_of_S%26P_500_companies","Symbol"),
        ("nasdaq100","https://en.wikipedia.org/wiki/Nasdaq-100","Ticker")]:
        try:
            r=requests.get(url,headers={"User-Agent":"MarketResearch/1.0 (daily public index research)"},timeout=20)
            r.raise_for_status()
            tables=pd.read_html(io.StringIO(r.text))
            for t in tables:
                if isinstance(t.columns,pd.MultiIndex): continue
                if col in t.columns and len(t)>=90:
                    groups[name]=sorted(set(t[col].astype(str).str.strip().str.replace(".","-",regex=False)))
                    break
            else: raise ValueError("constituent table not found")
        except Exception as e: errors[name]=str(e)
    return groups,errors

def main():
    started=datetime.now(timezone.utc)
    groups,errors=universe()
    symbols=sorted(set().union(*map(set,groups.values())))
    rows=[]; failures={}
    cal=mcal.get_calendar("NYSE").schedule(start_date=(started-pd.Timedelta(days=10)).date(),end_date=started.date())
    completed=cal[cal.market_close<=started]
    expected=completed.index[-1].date() if not completed.empty else None
    for i in range(0,len(symbols),40):
        batch=symbols[i:i+40]
        try:
            data=yf.download(batch,period="1y",interval="1d",auto_adjust=True,group_by="ticker",threads=5,progress=False,timeout=15)
            for s in batch:
                try:
                    close=data[s]["Close"].dropna()
                    if len(close)<60: raise ValueError("insufficient history")
                    day=close.index[-1].date()
                    if expected and day<expected: raise ValueError("stale daily bar "+str(day))
                    p=float(close.iloc[-1]); high=float(close.max())
                    if not math.isfinite(p) or p<=0 or high<=0: raise ValueError("invalid price")
                    rows.append({"ticker":s,"adjusted_close":p,"bar_date":str(day),"drawdown_pct":round(100*(p/high-1),2),"return_20d_pct":round(100*(p/float(close.iloc[-21])-1),2),"return_60d_pct":round(100*(p/float(close.iloc[-61])-1),2) if len(close)>60 else None,"groups":[k for k,v in groups.items() if s in v]})
                except Exception as e: failures[s]=str(e)
        except Exception as e:
            failures.update({s:str(e) for s in batch})
        print("Price coverage",len(rows),"/",len(symbols),flush=True)
    rows.sort(key=lambda x:x["drawdown_pct"])
    # Bounded fundamentals requests; missing fields stay null, never imputed.
    candidates=[]
    for row in rows[:25]:
        item=dict(row)
        try:
            info=yf.Ticker(row["ticker"]).get_info()
            for key in ["forwardPE","trailingPE","earningsGrowth","revenueGrowth","profitMargins","freeCashflow","totalDebt","totalCash","marketCap","returnOnEquity"]:
                item[key]=finite(info.get(key))
            item["sector"]=info.get("sector")
            item["fundamentals_status"]="ok" if item["forwardPE"] is not None else "partial"
            item["fundamentals_retrieved_at"]=datetime.now(timezone.utc).isoformat()
            item["fundamentals_as_of"]=None
        except Exception as e:
            item["fundamentals_status"]="error";item["fundamentals_error"]=str(e)
        candidates.append(item)
        time.sleep(.3)
    result={"schema_version":1,"collected_at":started.isoformat(),"completed_at":datetime.now(timezone.utc).isoformat(),"source":"Wikipedia constituent tables; Yahoo Finance via yfinance","expected_completed_session":str(expected),"universe_counts":{k:len(v) for k,v in groups.items()},"universe_errors":errors,"requested_count":len(symbols),"successful_count":len(rows),"coverage_pct":round(100*len(rows)/max(1,len(symbols)),2),"group_coverage":{k:sum(k in r["groups"] for r in rows) for k in groups},"price_errors":failures,"ranking_method":"largest one-year adjusted-close drawdown; not quality ranking or buy recommendation","prices":rows,"research_candidates":candidates,"limitations":["Daily adjusted closes are not executable quotes","Current session daily bar may be incomplete","Fundamental observation dates and earnings revisions require independent verification","Only top 25 drawdowns receive preliminary fundamentals"]}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    tmp.replace(OUT)
    if errors or len(rows)<.9*len(symbols): raise SystemExit("Incomplete universe or price coverage; diagnostic published")

if __name__=="__main__": main()
