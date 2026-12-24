import unittest
import research as r

class Research(unittest.TestCase):
    def setUp(self):
        self.q=dict(status="ok",price=100,bar_start_utc="example")
        self.v=dict(gaps=[],eps={"+1y":5},eps_currency="USD",name="test",analyst_range_usd=[80,100,120])
    def test_coverage(self):
        self.assertEqual(set(r.THESIS),set(r.TICKERS))
    def test_sensitivity(self):
        r.value("NVDA",self.v,self.q)
        self.assertEqual(self.v["sensitivity_usd"],[80,100,120])
        self.assertEqual(self.v["next_fy_pe"],20)
    def test_fx(self):
        self.v["eps_currency"]="EUR"
        r.value("ASML",self.v,self.q)
        self.assertNotIn("next_fy_pe",self.v)
        self.assertTrue(self.v["gaps"])
    def test_scenarios(self):
        for s in ("ANT","SPCX","TSLA","MSTR","NTRA","BEAM","RLAY","U","TTMI"):
            r.value(s,self.v,self.q)
            self.assertNotIn("next_fy_pe",self.v)
    def test_invalid(self):
        r.value("MU",self.v,{})
        self.assertIn("quote",self.v["gaps"])
        with self.assertRaises(ValueError):
            r.parse("ANT",dict(financialData={},price=dict(symbol="OTHER")))
    def test_missing_statements(self):
        row=r.parse("MU",dict(financialData={},price=dict(symbol="MU",currency="USD",quoteType="EQUITY")))
        self.assertIn("income statement",row["gaps"])
        self.assertIn("estimates",row["gaps"])
