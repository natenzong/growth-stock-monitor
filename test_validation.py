import unittest
import validation as v
class Test(unittest.TestCase):
    def test_names(self):
        self.assertEqual(set(v.NAMES),set(v.TICKERS))
        with self.assertRaises(ValueError):
            v.identity("ANT",[[1,"Another","ANT","Nasdaq"]])
        self.assertEqual(v.identity("ANT",[[1,"Anthropic PBC","ANT","Nasdaq"]])["cik"],1)
    def test_forecast(self):
        page="NVIDIA (NVDA) EPS Next Year 16.62 from 9.65 Fiscal Year FY 2027E FY 2028E"
        r=dict(fy_end="2028-01-31",eps_currency="USD",eps={"+1y":16.60})
        self.assertTrue(v.estimate(page,"NVDA",r)["within_5pct"])
        for key,val in [("fy_end","2029-01-01"),("eps_currency","EUR")]:
            with self.assertRaises(ValueError): v.estimate(page,"NVDA",dict(r,**{key:val}))
        with self.assertRaises(ValueError): v.estimate(page,"MU",r)
    def test_quarter(self):
        x=dict(start="2026-07-27",end="2026-10-25",form="10-Q",filed="2026-11-17",val=100,accn="a")
        rows=[x,dict(x,start="2026-01-01",val=500),dict(x,filed="2027-01-01",val=999)]
        d={"facts":{"us-gaap":{"Revenues":{"units":{"USD":rows}}}}}
        r=dict(quarter_end="2026-10-31",report_currency="USD",revenue=100)
        self.assertTrue(v.quarter(d,r,"2026-12-18")["revenue"]["within_1pct"])
        r["revenue"]=10
        self.assertFalse(v.quarter(d,r,"2026-12-18")["revenue"]["within_1pct"])
    def test_stress(self):
        self.assertEqual(v.stress(dict(price=100,next_fy_pe=5,eps={"+1y":20}))["pe_if_eps_falls_pct"]["50"],10)
        self.assertEqual(v.stress(dict(price=100,price_sales=15))["implied_pe_at_net_margin_pct"]["20"],75)
        self.assertEqual(v.stress({}),{})

    def test_padded_cik_and_wrong_company(self):
        from unittest.mock import patch
        import json
        for cik,match in [("0001045810",True),("1045811",False)]:
            with patch.object(v,"read",side_effect=[json.dumps(dict(cik=cik,facts={})), ""]):
                result=v.verify("NVDA",dict(quarter_end="2026-10-31"),[[1045810,"NVIDIA CORP","NVDA","Nasdaq"]],"2026-12-18")
                self.assertEqual("quarter" in result,match)
                self.assertTrue(result["gaps"])

    def test_offline(self):
        from unittest.mock import patch
        with patch.object(v,"read",side_effect=TimeoutError()):
            r=v.verify("NVDA",dict(quarter_end="2026-10-31",report_currency="USD",revenue=115844000000),[],"2026-12-18")
            self.assertTrue(r["quarter"]["revenue"]["within_1pct"])
            self.assertIn("issuer_snapshot",r)
            self.assertFalse(v.backup("2027-02-01"))
