import unittest
import btc_indicators as b

L = """As of 10:02, December 18, 2026 UTC, BTC is at $44,542. In 24 hours, $187M of BTC positions were liquidated: $97.2M of longs and $90.1M of shorts. The funding rate is -0.0030% per 8 hours on Binance and +0.0032% on average across exchanges. Open interest across exchanges is $20.1B, −1.6% in 24 hours."""
F = """In the 24 hours to 10:05 UTC on Dec 18, 2026, takers bought 69.34K BTC and sold 67.53K BTC of BTC on the spot exchanges FMchart tracks, a net delta of +1,809.08 BTC.
Dec 18, 2026 (to 10:00) 44,365.81 45,456.90 44,272.95 21.91K 23.42K −1,507.60 −39.08K"""
P = '{"quotes":{"bitcoin":{"id":"bitcoin","symbol":"BTC","usd":44381,"updated":"2026-12-18T10:00:00Z","24h":-1}}}'

def check(l=L, f=F, p=P, delay=0):
    now=b.dt.datetime.fromisoformat("2026-12-18T10:10:00+00:00").timestamp()+delay
    return b.collect(lambda u:{b.LIQ:l,b.SPOT:f}.get(u,p),lambda:now,lambda n:None)

class Test(unittest.TestCase):
    def test_live_format(self):
        r=check()
        self.assertEqual(r["errors"],[])
        d=r["sources"]["derivatives"]
        self.assertEqual(d['oi_change_pct_24h'],-1.6)
        self.assertEqual(d['short_liquidated_usd_24h'],90100000)
        self.assertEqual(d['binance_funding_pct_8h'],-.003)
        self.assertEqual(r['sources']['spot']['net_taker_btc_24h'],1809.08)
        self.assertEqual(r['sources']['day']['net_taker_btc_utc_day'],-1507.6)
    def test_outage(self):
        self.assertEqual(check(l='unavailable')['errors'],['derivatives'])
        self.assertEqual(check(f='blocked')['errors'],['spot','day'])
    def test_stale_future(self):
        for t in (7200,-7200):
            self.assertEqual(len(check(delay=t)['errors']),4)
    def test_bad_units(self):
        self.assertEqual(check(l=L.replace('97.2M','97.2B'))['errors'],['derivatives'])
        self.assertEqual(check(f=F.replace('69.34K','19K'))['errors'],['spot'])
    def test_bad_price(self):
        self.assertEqual(check(p=P.replace('BTC','ETH'))['errors'],['price'])
        self.assertIn('price disagreement >3%',check(p=P.replace('44381','60000'))['errors'])

class Response(unittest.TestCase):
    def test_signed(self):
        r=check()
        self.assertEqual(b.response_24h(r)["pattern"],"buying_absorbed")
        r["sources"]["price"]["return_pct_24h"]=2
        self.assertEqual(b.response_24h(r)["pattern"],"aligned")
        r["sources"]["spot"].update(net_taker_btc_24h=-2000,taker_buy_btc_24h=65530)
        out=b.response_24h(r)
        self.assertEqual(out["pattern"],"selling_absorbed")
        self.assertEqual(out["return_pct_per_1000_abs_net_btc"],1)
    def test_suppression(self):
        r=check()
        r["sources"]["spot"]["net_taker_btc_24h"]=0
        self.assertEqual(b.response_24h(r)["status"],"near_balance")
        r["sources"]["spot"]["asof"]="2026-12-18T09:25:00+00:00"
        self.assertEqual(b.response_24h(r)["status"],"unaligned")
        self.assertEqual(b.response_24h(check(delay=9000))["status"],"unavailable")
        self.assertEqual(b.response_24h({})["status"],"unavailable")
