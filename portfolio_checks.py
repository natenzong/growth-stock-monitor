"""Private consumer only. Never commit account inputs or log them in Actions."""
from math import isfinite
from datetime import datetime

def valid(x):
    return type(x) in (int,float) and isfinite(x) and x >= 0

def check(account, feed, now):
    """One USD long-only account. Cash includes sweep once, positions exclude sweep.
    pending is unreserved buy commitments, reserve is cash to leave untouched.
    Pass explicit zeroes for confirmed empty commitments and reserves.
    """
    gaps, marks, seen = [], {}, set()
    def fresh(stamp, minutes):
        try:
            return 0 <= (now-datetime.fromisoformat(stamp)).total_seconds() <= minutes*60
        except (ValueError, TypeError):
            return False
    if not fresh(account.get("asof"), 1440):
        gaps.append("account date")
    if account.get("reconciled") is not True:
        gaps.append("confirm positions, fills, sweep and orders")
    if not isinstance(account.get("positions"),list):
        gaps.append("positions")
    else:
        for row in account["positions"]:
            sym, qty = row.get("symbol"), row.get("shares")
            if not sym or sym in seen or not valid(qty):
                gaps.append("duplicate or invalid holding")
                continue
            seen.add(sym)
            q = feed.get("quotes",{}).get(sym,{})
            if (q.get("status")!="ok" or q.get("symbol")!=sym or q.get("currency")!="USD"
                or not valid(q.get("price")) or not q["price"] or not fresh(q.get("bar_start_utc"),75)):
                gaps.append("missing or stale mark "+sym)
                continue
            marks[sym] = qty*q["price"]
    values = [account.get(k) for k in ("cash","pending","reserve")]
    free = None
    if all(map(valid,values)):
        cash,pending,reserve = values
        free = cash-pending-reserve
        if free<0:
            gaps.append("cash shortfall")
    else:
        gaps.append("cash or commitments unconfirmed")
    total = sum(marks.values()) + values[0] if not gaps else None
    return dict(gaps=gaps, marks=marks, available=None if gaps else round(free,2),
                weights_pct={k:round(100*v/total,3) for k,v in marks.items()} if total else {},
                loss_20pct=round(.2*sum(marks.values()),2) if not gaps else None)
