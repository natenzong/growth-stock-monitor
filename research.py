"""Public data only. Refresh every session, retain failed records as explicit gaps."""
import json, math, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
import yfinance as yf
from stock_monitor import TICKERS, PE_REVIEW, OUT

UTC=timezone.utc
# Tickers are verified again by the consumer before acting.
THESIS={
"VRTX":("Cystic fibrosis and new therapies","launch uptake, pipeline risk and patent protection"),
"TMO":("Life science tools","biopharma demand, organic growth and cash conversion"),
"DHR":("Bioprocessing and diagnostics","orders, instrument utilization and margins"),
"BSX":("Interventional devices","procedure growth, competition and safety"),
"SYK":("Orthopedics and surgical equipment","procedure volumes, pricing and integration"),
"HUM":("Medicare Advantage recovery","medical costs, plan pricing, Stars and reimbursement"),
"AVGO":("Custom silicon and networking","customer concentration, software retention and cash flow"),
"ANET":("Data center switching","cloud orders, customer concentration and gross margins"),
"VRT":("Power and thermal management","backlog conversion, margins and working capital"),
"CIEN":("Optical networking","carrier spending, cloud orders and cash conversion"),
"PWR":("Grid construction","backlog, project execution and cash conversion"),
"POWL":("Electrical distribution equipment","order conversion, project mix and margins"),
"APH":("High-speed interconnects","organic growth, acquisitions and cash conversion"),
"KLAC":("Process control intensity","wafer fab orders, China controls"),
"ASML":("EUV adoption","bookings, export restrictions"),
"ISRG":("Procedure growth","placements, recurring margins"),
"ETN":("Electrification","orders, backlog conversion"),
"DELL":("AI servers","gross margins, working capital"),
"NVDA":("AI accelerators","hyperscaler capex, gross margin"),
"MU":("HBM adoption","memory pricing, capex, normalized cycle EPS"),
"LLY":("Metabolic therapies","capacity, trial data, reimbursement"),
"GEV":("Grid and turbine buildout","backlog, service margins"),
"CEG":("Nuclear capacity","contract pricing, regulatory costs"),
"IBM":("Enterprise software","organic growth, cash conversion"),
"MSTR":("Bitcoin per diluted share","debt, preferreds, issuance, mNAV"),
"TSLA":("Energy and autonomy","auto margins, paid deployment, cash burn"),
"SPCX":("Launch economics and Starlink","subscribers, launch cost, capex"),
"TTMI":("AI networking and defense PCBs","order quality, capex, FCF, acquisition leverage, adjusted vs GAAP EPS"),
"U":("Unity Vector advertising and engine","ad growth, cash conversion, share compensation and dilution"),
"BEAM":("Risto-cel and pipeline","FDA filing, safety, financing and cash runway"),
"RLAY":("Zovegalisib","registrational results, response durability, dilution and runway"),
"NTRA":("Serial ctDNA monitoring","Signatera clinical volume, reimbursement, competition, cash flow and dilution"),
"ANT":("Enterprise AI","Claude adoption, inference costs, dilution")}
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError):
        return None

def raw(x):
    return x.get("raw") if isinstance(x,dict) else x

def parse(s,x):
    f=x["financialData"]
    p=x["price"]
    if p.get("symbol")!=s or p.get("currency")!="USD" or p.get("quoteType")!="EQUITY":
        raise ValueError("identity")
    r=dict(symbol=s,thesis=THESIS[s],retrieved=datetime.now(UTC).isoformat(),gaps=[],
           name=p.get("longName") or p.get("shortName"),report_currency=f.get("financialCurrency"))
    for key in ("totalRevenue","freeCashflow","operatingMargins","currentPrice","numberOfAnalystOpinions"):
        r[key]=num(raw(f.get(key)))
    r["sales_ttm"]=r.pop("totalRevenue")
    cap=num(raw(p.get("marketCap")))
    if cap and r["currentPrice"]: r["shares"]=cap/r["currentPrice"]
    targets=[num(raw(f.get(k))) for k in ("targetLowPrice","targetMedianPrice","targetHighPrice")]
    if all(v and v>0 for v in targets) and targets==sorted(targets):
        r["analyst_range_usd"]=targets
    for item in x.get("incomeStatementHistoryQuarterly",{}).get("incomeStatementHistory",[]):
        rev=num(raw(item.get("totalRevenue")))
        if rev is not None and raw(item.get("endDate")):
            r.update(statement_version=2,quarter_end=str(datetime.fromtimestamp(raw(item["endDate"]),UTC).date()),
                     revenue=rev,net_income=num(raw(item.get("netIncome"))))
            break
    if not r.get("quarter_end") or r.get("net_income") is None: r["gaps"].append("income statement")
    if r.get("freeCashflow") is None: r["gaps"].append("cash flow")
    r["eps"]={}
    for item in x.get("earningsTrend",{}).get("trend",[]):
        period=item["period"]
        if period not in ("0y","+1y"): continue
        e=item.get("earningsEstimate",{})
        r["eps"][period]=num(raw(e.get("avg")))
        if period=="+1y":
            r["eps_currency"]=e.get("earningsCurrency")
            r["fy_end"]=raw(item.get("endDate"))
            r["estimate_count"]=num(raw(e.get("numberOfAnalysts")))
            r["eps_30d_ago"]=num(raw(item.get("epsTrend",{}).get("30daysAgo")))
    if r["eps"].get("+1y") is None: r["gaps"].append("estimates")
    return r

def fetch(s):
    t=yf.Ticker(s)
    url="https://query2.finance.yahoo.com/v10/finance/quoteSummary/"+s
    params=dict(modules="financialData,price,incomeStatementHistoryQuarterly,cashflowStatementHistoryQuarterly,earningsTrend,summaryDetail",formatted="false")
    for attempt in range(2):
        try:
            r=parse(s,t._data.get_raw_json(url,params=params,timeout=12)["quoteSummary"]["result"][0])
            if "cash flow" in r["gaps"]:
                try:
                    c=t.get_cash_flow(freq="quarterly").loc["FreeCashFlow"].dropna().sort_index()
                    last=c.index[-1]
                    if str(last.date())==r.get("quarter_end") and num(c.iloc[-1]) is not None:
                        r.update(quarter_fcf=num(c.iloc[-1]),cash_period=str(last.date()))
                        r["gaps"].remove("cash flow")
                except Exception: pass
            if s=="ASML" and r.get("eps_currency")=="EUR":
                try:
                    fx=yf.Ticker("EURUSD=X").history(period="5d",timeout=10)["Close"].dropna()
                    day=fx.index[-1].date()
                    if 0 <= (datetime.now(UTC).date()-day).days <= 1 and .5<float(fx.iloc[-1])<2:
                        r.update(eurusd=float(fx.iloc[-1]),fx_day=str(day))
                except Exception: pass
            return r
        except Exception:
            if attempt: raise
            time.sleep(3)

def value(s,r,q):
    p=q.get("price") if q.get("status")=="ok" else None
    if not p or p<=0 or not math.isfinite(p):
        r["gaps"].append("quote")
        return
    r.update(price=p,bar=q["bar_start_utc"],flags=q.get("flags",[]))
    if r.get("analyst_range_usd"):
        r["target_returns_pct"]=[round(100*(v/p-1),2) for v in r["analyst_range_usd"]]
    eps=r.get("eps",{}).get("+1y")
    currency=r.get("eps_currency")
    if eps and r.get("eps_30d_ago"):
        prev=r["eps_30d_ago"]
        r["eps_revision_pct"]=round(100*(eps-prev)/abs(prev),2)
    if s=="ASML" and currency=="EUR" and eps and r.get("eurusd"):
        eps*=r["eurusd"]
        currency="USD"
    if s=="MSTR":
        r["method"]="NAV required"
        r["stages"]=q.get("move_to_stage_pct")
    elif s in ("BEAM","RLAY"):
        r["method"]="clinical milestones and cash runway, risk-adjusted pipeline value"
    elif s in PE_REVIEW:
        r["method"]="next FY EPS sensitivity, fixed review PE"
        if eps and eps>0 and currency=="USD":
            r["next_fy_pe"]=round(p/eps,2)
            r["sensitivity_usd"]=[round(eps*PE_REVIEW[s]*k,2) for k in (.8,1,1.2)]
            r["screen_gap_pct"]=round(100*(r["sensitivity_usd"][1]/p-1),2)
        else:
            r["gaps"].append("EPS currency or sign")
    else:
        r["method"]="analyst range and sales multiple, validate business scenarios"
        if r.get("report_currency")=="USD" and (r.get("shares") or 0)>0 and (r.get("sales_ttm") or 0)>0:
            r["price_sales"]=round(p*r["shares"]/r["sales_ttm"],2)
        if not r.get("analyst_range_usd"): r["gaps"].append("analyst range")
    if not r.get("name"): r["gaps"].append("identity unavailable")

def main():
    f=json.loads((OUT/"latest.json").read_text())
    if f["session"]!=str(datetime.now(UTC).date()): return
    path=OUT/"research.json"
    try: old=json.loads(path.read_text())
    except (OSError,ValueError): old={}
    cache=old.get("rows",{}) if old.get("session")==f["session"] else {}
    def get(s):
        prev=cache.get(s,{})
        if prev and prev.get("statement_version")==2 and prev.get("retrieved") and not prev.get("gaps") and time.time()-datetime.fromisoformat(prev["retrieved"]).timestamp()<14400:
            return {k:v for k,v in prev.items() if k not in ("price","bar","flags","next_fy_pe","target_returns_pct","screen_gap_pct","price_sales","stages","sensitivity_usd")}
        try: return fetch(s)
        except Exception as e: return dict(symbol=s,gaps=[type(e).__name__])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=dict(zip(TICKERS,pool.map(get,TICKERS)))
    try: technical=json.loads((OUT/"discovery_rows.json").read_text())
    except (OSError,ValueError): technical={}
    for s,r in rows.items():
        r["thesis"]=THESIS[s]
        row=technical.get(s,{})
        r["technicals"]={k:row.get(k) for k in ("asof","drawdown","vs50","vs200","relative_volume")}
        value(s,r,f["quotes"].get(s,{}))
    gaps={s:r["gaps"] for s,r in rows.items() if r["gaps"]}
    result=dict(session=f["session"],quote_batch=f["collected_at"],source="Yahoo Finance via yfinance. Retrieval date is not estimate revision date. Analyst low/median/high are not intrinsic values. Verify ADR, split, currency and earnings changes.",review=f["portfolio_checks"]["review_queue"],rows=rows,gaps=gaps)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,allow_nan=False,indent=1)+"\n")
    tmp.replace(path)
    print("Research",len(rows),"gaps",gaps)
    if gaps: print("::warning::Partial research; inspect research.json gaps")
if __name__=="__main__": main()