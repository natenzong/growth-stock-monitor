"""Regular-session market data. All screen levels are review flags, never orders."""
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas_market_calendars as mcal
import yfinance as yf

ADDITIONAL_TICKERS = "VRTX TMO DHR BSX SYK HUM AVGO ANET VRT CIEN PWR POWL APH".split()
TICKERS = "KLAC ASML LLY ISRG ETN GEV CEG NVDA MU DELL IBM MSTR TSLA SPCX ANT NTRA TTMI BEAM U RLAY".split() + ADDITIONAL_TICKERS
# Additional price coverage without changing the SEC issuer universe.
QUOTE_ONLY = "GOOGL MSFT AMZN PLTR AMD TSM META NVO BMNR COIN SPXC APP NAMS WVE NSIT SKY WDC STX NEM FOXA FOX SE RIOT INSM RVMD RYTM ADMA BLTE RGEN NUVB KRSA OLMA COGT MLTX DBVT TENB FTNT PANW UBER TEM BE".split()
QUOTE_TICKERS = TICKERS + QUOTE_ONLY
if len(set(QUOTE_TICKERS)) != 74 or len(QUOTE_TICKERS) != 74:
    raise ValueError("Expected 74 distinct equity symbols")
OUT = Path(os.getenv("OUTPUT_DIR", "data"))
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
# Illustrative forward multiple screens, not estimates of fair value.
PE_REVIEW = dict(KLAC=22, ASML=22, LLY=25, ISRG=33, ETN=19, GEV=27,
                 CEG=18, NVDA=20, MU=5, DELL=10, IBM=18)


def positive(x):
    return type(x) in (float, int) and math.isfinite(x) and x > 0


def read_bar(symbol):
    ticker = yf.Ticker(symbol)
    bars = ticker.history(period="1d", interval="1m", prepost=False,
                          auto_adjust=False, timeout=10, raise_errors=True).dropna(subset=["Close"])
    if bars.empty:
        raise ValueError("no bars")
    meta = ticker.history_metadata
    return (meta.get("symbol"), meta.get("currency"), bars.index[-1].to_pydatetime(),
            float(bars.Close.iloc[-1]), meta.get("chartPreviousClose"))


def quote(symbol, bar, session, now):
    actual, currency, stamp, price, previous = bar
    if actual != symbol or currency != "USD" or not positive(price):
        raise ValueError("invalid identity, currency or price")
    if not stamp.tzinfo or not session.market_open <= stamp < session.market_close:
        raise ValueError("outside session")
    age = (now-stamp).total_seconds()/60
    if not 0 <= age <= 20:
        raise ValueError("stale or future bar")
    return dict(status="ok", symbol=symbol, price=price, currency="USD",
                bar_start_utc=stamp.astimezone(UTC).isoformat(), age_minutes=round(age,2),
                source="Yahoo Finance via yfinance", previous_close=previous if positive(previous) else None)


def screen(q, row, prev_session):
    symbol = q["symbol"]
    flags = []
    issues = []
    q.update(flags=flags, calculation_gaps=issues, change_pct=None,
             forward_pe_est=None, review_price_usd=None, review_pe=PE_REVIEW.get(symbol))
    prior = q["previous_close"]
    try:
        if (row["symbol"] != symbol or not positive(row["price"]) or
                abs(float(row["asof"])-prev_session.market_close.timestamp()) > 900):
            raise ValueError()
    except (TypeError, KeyError, ValueError, OverflowError):
        row = None
    if row and not prior:
        prior = q["previous_close"] = row["price"]
        q["prior_source"] = "discovery_rows"
    if prior:
        move = 100*(q["price"]/prior-1)
        q["change_pct"] = round(move,3)
        if abs(move) >= 3:
            flags.append("down_3pct" if move < 0 else "up_3pct")
    else:
        issues.append("missing prior close")
    if symbol in ("TSLA", "SPCX", "ANT", "NTRA", "TTMI", "U", "BEAM", "RLAY"):
        levels = {"U":48, "TTMI":65, "RLAY":22}
        q["review_level_usd"] = levels.get(symbol)
        if symbol in levels and q["price"] <= levels[symbol]:
            flags.append("review_entry")
        if symbol == "NTRA" and q["price"] <= 275:
            flags.append("review_diagnostics")
        q["category"] = "Transformational Growth"
        q["valuation_method"] = "scenario review"
        return
    if symbol == "MSTR":
        q["valuation_method"] = "separate BTC NAV and financing review"
        flags.extend("review_"+str(x) for x in (53,45,35) if q["price"] <= x)
        return
    if symbol in QUOTE_ONLY:
        q["valuation_method"] = "quote only"
        return
    if symbol in ADDITIONAL_TICKERS:
        q["valuation_method"] = "research review without a fixed PE threshold"
        if symbol == "HUM" and q["price"] <= 415:
            flags.append("review_entry")
        return
    if not row or not positive(row.get("forward_pe")):
        issues.append("missing or stale prior-session valuation")
        return
    if abs(row["price"]/prior-1) > .02:
        issues.append("prior close mismatch: check split or data")
        return
    eps = row["price"]/row["forward_pe"]
    if not positive(eps) or not positive(q["price"]/eps):
        issues.append("invalid implied EPS")
        return
    q.update(valuation_asof_utc=datetime.fromtimestamp(row["asof"],UTC).isoformat(),
             forward_pe_est=round(q["price"]/eps,3), review_price_usd=round(eps*q["review_pe"],2))
    if q["price"] <= eps*q["review_pe"]:
        flags.append("review_valuation")


def collect(symbol, session, prev_session, rows):
    errors = []
    for attempt in range(3):
        try:
            bar = read_bar(symbol)
            q = quote(symbol,bar,session,datetime.now(UTC))
            q["prior_errors"] = errors
            screen(q,rows.get(symbol),prev_session)
            return q
        except Exception as exc:
            errors.append(type(exc).__name__ + ": " + str(exc)[:100])
            if attempt < 2:
                time.sleep(2**attempt)
    return dict(status="error", errors=errors)


def enrich(q):
    p = q["price"]
    q["pnl_per_share"] = round(p-q["previous_close"],4) if q.get("previous_close") else None
    q["loss_per_share_20pct"] = round(.2*p,4)
    q["review_reasons"] = list(q["flags"]) + q["calculation_gaps"]
    if q["symbol"] == "MSTR":
        q["move_to_stage_pct"] = {str(x):round(100*(x/p-1),2) for x in (53,45,35)}
    elif q.get("review_price_usd") and q.get("forward_pe_est"):
        pe = q["forward_pe_est"]
        q["implied_forward_eps"] = round(p/pe,4)
        q["earnings_yield_pct"] = round(100/pe,3)
        q["move_to_review_pct"] = round(100*(q["review_price_usd"]/p-1),2)
        # Hold the review multiple constant. Sensitivities, not forecasts.
        q["eps_sensitivity_usd"] = {k:round(q["review_price_usd"]*v,2)
            for k,v in (("minus20",.8),("flat",1),("plus20",1.2))}
    q["screen_status"] = "incomplete" if q["calculation_gaps"] else (
        "review" if q["flags"] else "no price trigger")


def portfolio_checks(quotes):
    # Only public price inputs. A consumer joins positions privately.
    valid = {s:q for s,q in quotes.items() if q.get("status")=="ok"}
    return dict(markable=list(valid), missing_marks=[s for s in QUOTE_TICKERS if s not in valid],
        missing_pnl=[s for s,q in valid.items() if q["pnl_per_share"] is None],
        review_queue=sorted((s for s,q in valid.items() if q["review_reasons"]),
                            key=lambda s:-abs(valid[s]["change_pct"] or 0)),
        account_reconciled=False)


def publish(quotes, session):
    now = datetime.now(UTC)
    for q in quotes.values():
        if q["status"] == "ok":
            age = (now-datetime.fromisoformat(q["bar_start_utc"])).total_seconds()/60
            q["age_minutes"] = round(age,2)
            if not 0 <= age <= 20:
                q.clear()
                q.update(status="error",errors=["expired before publication"])
    for q in quotes.values():
        if q["status"]=="ok":
            enrich(q)
    missing = [s for s in QUOTE_TICKERS if quotes.get(s,{}).get("status")!="ok"]
    gaps = [s for s,q in quotes.items() if q.get("calculation_gaps")]
    result = dict(schema=2, collected_at=now.isoformat(), session=str(session.name.date()),
                  portfolio_checks=portfolio_checks(quotes), expected=len(QUOTE_TICKERS), successful_quotes=len(QUOTE_TICKERS)-len(missing),
                  missing=missing, calculation_gaps=gaps, quotes=quotes,
                  status="partial" if missing or gaps else "ok",
                  review=[s for s,q in quotes.items() if q.get("flags")],
                  method="Change vs previous close. Estimated forward PE uses previous session price / forward PE as EPS. Refresh estimates after earnings. Review flags only.")
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT/"latest.tmp"
    tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    tmp.replace(OUT/"latest.json")
    with (OUT/"history.jsonl").open("a") as f:
        f.write(json.dumps(result,allow_nan=False)+"\n")
    print("Quote gaps:",missing,"Calculation gaps:",gaps,"Review:",result["review"])
    if missing or gaps:
        raise SystemExit(1)


def main():
    now = datetime.now(UTC)
    day = now.astimezone(ET).date()
    days = mcal.get_calendar("NYSE").schedule(day-timedelta(days=14),day)
    session = days.iloc[-1]
    if not session.market_open <= now < session.market_close:
        print("Market closed; no collection.")
        return
    try:
        rows = json.loads((OUT/"discovery_rows.json").read_text())
        if not isinstance(rows,dict):
            rows = {}
    except (OSError, ValueError):
        rows = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = pool.map(lambda s:collect(s,session,days.iloc[-2],rows),QUOTE_TICKERS)
        publish(dict(zip(QUOTE_TICKERS,results)),session)


if __name__ == "__main__":
    main()
