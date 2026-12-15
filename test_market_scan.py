import unittest
from market_scan import evaluate,rank,rejection,ET,datetime
class Tests(unittest.TestCase):
    def setUp(self):
        self.day=datetime(2026,12,11,16,tzinfo=ET)
        self.q=dict(symbol="TEST",currency="USD",quoteType="EQUITY",regularMarketTime=self.day.timestamp(),regularMarketPrice=70,fiftyTwoWeekHigh=100,regularMarketPreviousClose=65,fiftyDayAverage=66,regularMarketVolume=400000,averageDailyVolume3Month=200000)
    def test_bad(self):
        for patch in [dict(regularMarketTime=1),dict(currency="CAD"),dict(regularMarketPrice=0),dict(averageDailyVolume3Month=1),dict(quoteType="ETF")]:
            self.assertIsNone(evaluate(dict(self.q,**patch),self.day.date()))
    def test_intraday_wrong_session(self):
        q=dict(self.q,regularMarketTime=datetime(2026,12,14,11,tzinfo=ET).timestamp())
        self.assertEqual(rejection(q,self.day.date()),"wrong_session")
        self.assertIsNone(evaluate(q,self.day.date()))
    def test_rank(self):
        r=evaluate(self.q,self.day.date())
        self.assertEqual(r["drawdown"],-30)
        self.assertEqual(r["relative_volume"],2)
        self.assertEqual([x["symbol"] for x in rank([r,dict(r,symbol="KLAC")])],["TEST"])
        self.assertIsNone(r["vs200"])
