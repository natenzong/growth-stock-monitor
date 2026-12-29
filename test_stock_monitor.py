import unittest
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import json
import tempfile
import stock_monitor as m

T = datetime(2026,12,18,15,tzinfo=timezone.utc)
session = SimpleNamespace(market_open=T-timedelta(minutes=30),market_close=T+timedelta(hours=6))
prev = SimpleNamespace(market_close=T-timedelta(hours=18))
row = dict(symbol="MU",price=100,asof=prev.market_close.timestamp(),forward_pe=5.2)


def q(sym="MU",p=95,close=100):
    return m.quote(sym,(sym,"USD",T,p,close),session,T)


class Test(unittest.TestCase):
    def test_universe(self):
        self.assertEqual(len(m.TICKERS),33)
        self.assertEqual(set(m.TICKERS),set("KLAC ASML ISRG LLY ETN GEV CEG NVDA MU DELL IBM MSTR TSLA SPCX ANT NTRA TTMI BEAM U RLAY VRTX TMO DHR BSX SYK HUM AVGO ANET VRT CIEN PWR POWL APH".split()))

    def test_additional_quotes(self):
        for s in m.ADDITIONAL_TICKERS:
            v=q(s,415,415)
            m.screen(v,None,prev)
            self.assertEqual(v["calculation_gaps"],[])
            self.assertEqual("review_entry" in v["flags"],s=="HUM")

    def test_new_growth(self):
        for s,limit in (("TTMI",65),("U",48),("BEAM",None),("RLAY",22)):
            for p in ((limit or 20)-0.01, (limit or 20), (limit or 20)+0.01):
                v=q(s,p,p)
                m.screen(v,None,prev)
                self.assertEqual("review_entry" in v["flags"],limit is not None and p<=limit)
                self.assertIsNone(v["review_pe"])

    def test_natera(self):
        for p in (275, 275.01):
            v=q("NTRA",p,p)
            m.screen(v,None,prev)
            self.assertEqual("review_diagnostics" in v["flags"], p<=275)
            self.assertIsNone(v["review_pe"])

    def test_scenario_quotes(self):
        for sym in ("TSLA","SPCX","ANT"):
            for price, flag in [(96,"down_3pct"),(104,"up_3pct")]:
                v=q(sym,price)
                m.screen(v,None,prev)
                self.assertEqual(v["flags"],[flag])
                self.assertEqual(v["valuation_method"],"scenario review")
                self.assertIsNone(v["review_pe"])
                self.assertFalse(v["calculation_gaps"])
            v=q(sym,100,None)
            m.screen(v,None,prev)
            self.assertIn("missing prior close",v["calculation_gaps"])

    def test_scenario_identity(self):
        for sym in ("TSLA", "SPCX", "ANT"):
            with self.assertRaises(ValueError):
                m.quote(sym, ("OTHER", "USD", T, 100, 98), session, T)

    def test_validation(self):
        for ix,bad in [(0,"NVDA"),(1,"EUR"),(2,T-timedelta(days=1)),(2,T-timedelta(minutes=21)),
                       (2,T+timedelta(seconds=1)),(3,0),(3,float('nan')),(3,float('inf'))]:
            bar=["MU","USD",T,95,100]
            bar[ix]=bad
            with self.assertRaises(ValueError):
                m.quote("MU",bar,session,T)

    def test_valuation(self):
        v=q()
        m.screen(v,row,prev)
        self.assertEqual(v["change_pct"],-5)
        self.assertEqual(v["forward_pe_est"],4.94)
        self.assertEqual(v["review_price_usd"],96.15)
        self.assertEqual(v["flags"],["down_3pct","review_valuation"])

    def test_missing(self):
        for r in [None,dict(row,asof=0),dict(row,price=60),dict(row,forward_pe=None),dict(row,symbol="IBM")]:
            v=q()
            m.screen(v,r,prev)
            self.assertTrue(v["calculation_gaps"])
            self.assertIsNone(v["forward_pe_est"])
            self.assertEqual(v["status"],"ok")

    def test_fallback(self):
        v=q(close=None)
        m.screen(v,row,prev)
        self.assertEqual(v["change_pct"],-5)

    def test_strategy(self):
        v=q("MSTR",53,53)
        m.screen(v,None,prev)
        self.assertEqual(v["flags"],["review_53"])
        self.assertIsNone(v["forward_pe_est"])

    def test_partial_published(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,"OUT",m.Path(tmp)):
            v=q()
            v["bar_start_utc"]=datetime.now(timezone.utc).isoformat()
            m.screen(v,row,prev)
            with self.assertRaises(SystemExit):
                m.publish({"MU":v,"IBM":{"status":"error"}},SimpleNamespace(name=T))
            d=json.loads((m.OUT/"latest.json").read_text())
            self.assertEqual(d["successful_quotes"],1)
            self.assertIn("IBM",d["missing"])
            self.assertEqual(d["review"],["MU"])

class Audit(unittest.TestCase):
    def test_review_math(self):
        v=q()
        m.screen(v,row,prev)
        m.enrich(v)
        self.assertEqual(v["pnl_per_share"],-5)
        self.assertEqual(v["eps_sensitivity_usd"]["minus20"],76.92)
        self.assertGreater(v["move_to_review_pct"],0)
        self.assertEqual(m.portfolio_checks({"MU":v})["review_queue"],["MU"])
        self.assertIn("ANT",m.portfolio_checks({"MU":v})["missing_marks"])

    def test_private(self):
        from portfolio_checks import check
        a=dict(asof=T.isoformat(), reconciled=True,cash=105,pending=10,reserve=50,
               positions=[dict(symbol="MU",shares=1)])
        f=dict(quotes={"MU":q()})
        r=check(a,f,T)
        self.assertEqual((r["available"],r["weights_pct"]["MU"],r["loss_20pct"]),(45,47.5,19))
        for change in (dict(pending=None),dict(reserve=100),dict(reconciled=False),
                       dict(positions=a["positions"]*2),dict(positions=[dict(symbol="UNK",shares=1)])):
            self.assertIsNone(check(dict(a,**change),f,T)["available"])
        self.assertIsNone(check(a,f,T+timedelta(minutes=76))["available"])
