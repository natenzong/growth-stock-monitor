"""Hourly US equity quote collector. Install: pip install yfinance pandas pandas-market-calendars"""
import json, time, os
from pathlib import Path
from datetime import datetime, timezone
import yfinance as yf
import pandas_market_calendars as mcal

TICKERS = ['KLAC','ASML','LLY','ISRG','ETN','GEV','CEG']
OUT = Path(os.getenv('OUTPUT_DIR', 'data'))

def main():
    now = datetime.now(timezone.utc)
    schedule = mcal.get_calendar('NYSE').schedule(start_date=now.date(), end_date=now.date())
    if schedule.empty or not (schedule.iloc[0].market_open <= now <= schedule.iloc[0].market_close):
        print('Market closed; no collection.'); return
    result = {'collected_at': now.isoformat(), 'quotes': {}}
    for ticker in TICKERS:
        errors = []
        for attempt in range(3):
            try:
                bars = yf.Ticker(ticker).history(period='1d', interval='1m', prepost=False, auto_adjust=False, raise_errors=True).dropna(subset=['Close'])
                if bars.empty: raise ValueError('No regular-session bars')
                stamp = bars.index[-1].to_pydatetime().astimezone(timezone.utc)
                age = (datetime.now(timezone.utc)-stamp).total_seconds()/60
                if stamp < schedule.iloc[0].market_open or not 0 <= age <= 20: raise ValueError(f'Stale or invalid bar: {stamp}, age {age:.1f} min')
                result['quotes'][ticker] = {'status':'ok','price':float(bars.Close.iloc[-1]),'currency':'USD','bar_start_utc':stamp.isoformat(),'age_minutes':round(age,2),'source':'Yahoo Finance via yfinance','prior_errors':errors}; break
            except Exception as exc:
                errors.append(str(exc))
                if attempt < 2: time.sleep(2**attempt)
        else: result['quotes'][ticker] = {'status':'error','errors':errors}
    OUT.mkdir(parents=True,exist_ok=True)
    result['successful_quotes'] = sum(q['status']=='ok' for q in result['quotes'].values())
    payload = json.dumps(result,indent=2,allow_nan=False)
    (OUT/'latest.json').write_text(payload+'\n')
    with (OUT/'history.jsonl').open('a') as f: f.write(json.dumps(result,allow_nan=False)+'\n')
    print(payload)
    if result['successful_quotes'] != len(TICKERS): raise SystemExit(1)

if __name__ == '__main__': main()
