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

    def test_expanded_archive(self):
        import json
        from unittest.mock import patch
        records=json.loads(v.Path(v.__file__).with_name("sec_reference.json").read_text())["supplement"]["records"]
        with patch.object(v,"read",side_effect=TimeoutError()):
            for s,d in records.items():
                r=dict(quarter_end=d["end"],report_currency=d["currency"],net_income=d["net_income"],revenue=d["revenue"])
                result=v.verify(s,r,[],"2026-12-29")
                self.assertEqual(result["sec_status"],"matched",s)
                self.assertIn("forecast TimeoutError",result["gaps"])
                self.assertIsNone(v.supplement(s,"2026-12-28"))
                self.assertIsNone(v.supplement(s,"2027-02-01"))
            r=dict(quarter_end="2026-09-30",report_currency="USD",net_income=0,revenue=16956000000)
            a=v.verify("ANT",r,[],"2026-12-29")
            self.assertFalse(a["quarter"]["net_income"]["within_1pct"])
            self.assertEqual(a["sec_status"],"SEC override")
            self.assertEqual(a["sec_override"]["filed_value"],-23291000000)
            self.assertEqual(a["sec_override"]["provider_value"],0)
            for bad in (dict(r,net_income=1000),dict(r,revenue=0)):
                self.assertIn("net_income: mismatch",v.verify("ANT",bad,[],"2026-12-29")["sec_gaps"])
            r.update(net_income=19118933000,revenue=125427000)
            self.assertEqual(v.verify("MSTR",r,[],"2026-12-29")["sec_status"],"reconciled")
            r["net_income"]+=1
            self.assertEqual(v.verify("MSTR",r,[],"2026-12-29")["sec_status"],"review")
            r["quarter_end"]="2026-06-30"
            self.assertFalse(v.verify("RLAY",r,[],"2026-12-29")["quarter"])

    def test_zero_revenue_is_a_quarter(self):
        import research
        p=dict(symbol="RLAY",currency="USD",quoteType="EQUITY",longName="Relay Therapeutics")
        items=[dict(totalRevenue=0,netIncome=-81745000,endDate=1790726400),
               dict(totalRevenue=350000,netIncome=-83707000,endDate=1782777600)]
        r=research.parse("RLAY",dict(price=p,financialData=dict(financialCurrency="USD"),
            incomeStatementHistoryQuarterly=dict(incomeStatementHistory=items)))
        self.assertEqual(r["revenue"],0)
        self.assertEqual(r["net_income"],-81745000)

    def test_currency_and_october_roll(self):
        p="ASML (ASML) EPS Next Year 57.03 from 41.46 Fiscal Year FY 2026E FY 2027E Financial currency is EUR."
        r=dict(fy_end="2027-12-31",eps_currency="EUR",eps={"+1y":57.02679})
        self.assertTrue(v.estimate(p,"ASML",r)["within_5pct"])
        with self.assertRaises(ValueError): v.estimate(p,"ASML",dict(r,eps_currency="USD"))
        p="Ciena (CIEN) EPS This Year 12.79 from 6.98 EPS Next Year 18.52 from 12.79 Fiscal Year FY 2027E FY 2028E"
        r=dict(fy_end="2027-10-31",quarter_end="2026-10-31",eps_currency="USD",eps={"0y":12.79,"+1y":16.23})
        f=v.estimate(p,"CIEN",r)
        self.assertTrue(f["period_conflict"])
        self.assertFalse(f["within_5pct"])
        self.assertEqual((f["fy"],f["eps"],f["source_next_eps"]),("2027",12.79,18.52))
