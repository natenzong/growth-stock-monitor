import datetime as dt
import json
import tempfile
import time
import unittest
from pathlib import Path
import crypto_market as m

class Tests(unittest.TestCase):
    def setUp(self):
        self.stamp = dt.datetime.now(dt.timezone.utc).isoformat()
        self.row=dict(id="bitcoin",name="Bitcoin",symbol="btc",last_updated=self.stamp,
                      current_price=100,price_change_percentage_7d_in_currency=10)
    def test_brett(self):
        self.assertNotIn("brett",m.IDS)
        self.assertEqual(m.IDS.count("based-brett"),1)
        row=dict(self.row,id="based-brett",symbol="brett",name="Brett")
        self.assertEqual(m.quote(row,time.time())["symbol"],"BRETT")
        with self.assertRaises(ValueError):
            m.quote(dict(row,symbol="btc"),time.time())

    def test_invalid(self):
        for change in [dict(current_price=0),dict(current_price=float("nan")),
                       dict(last_updated="2000-01-01T00:00:00Z"),dict(last_updated="2099-01-01T00:00:00Z")]:
            with self.assertRaises(ValueError):
                m.quote(dict(self.row,**change),time.time())
    def test_outage(self):
        def fail(url):
            raise TimeoutError("secret")
        h,q,b=m.collect(fail)
        self.assertEqual(h["status"],"failed")
        self.assertNotIn("secret",str(h))
    def test_partial(self):
        def get(url):
            if url==m.PAP:
                return [dict(self.row,id="btc-bitcoin",quotes={"USD":{"price":99}})]
            if url.endswith("global"):
                return dict(data={"market_cap_percentage":{"btc":55},"updated_at":time.time()})
            return [self.row,dict(self.row,id="ethereum",symbol="eth",name="Ethereum",
                        price_change_percentage_7d_in_currency=21)]
        h,q,b=m.collect(get)
        self.assertEqual(h["status"],"partial")
        self.assertEqual(q["ethereum"]["bitcoin_7d"],10)
        self.assertEqual(b["btc-bitcoin"]["usd"],99)
        self.assertEqual(h["btc_dominance_pct"],55)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertFalse(m.save((h,q,b),root))
            q["bitcoin"]["usd"]=110
            m.save((h,q,b),root)
            daily=next((root/"crypto_daily").glob("*.json"))
            self.assertEqual(json.loads(daily.read_text())["quotes"]["bitcoin"]["usd"],100)
            self.assertEqual(json.loads((root/"crypto_latest.json").read_text())["quotes"]["bitcoin"]["usd"],110)
    def test_full(self):
        def get(url):
            if url.endswith("global"):
                return dict(data={"market_cap_percentage":{"btc":55},"updated_at":time.time()})
            from urllib.parse import parse_qs,urlsplit
            ids=parse_qs(urlsplit(url).query)["ids"][0].split(",")
            self.assertLessEqual(len(ids),100)
            return [dict(self.row,id=i,name="Brett",symbol="brett") if i=="based-brett" else dict(self.row,id=i) for i in ids]
        self.assertEqual(m.collect(get)[0]["status"],"ok")
