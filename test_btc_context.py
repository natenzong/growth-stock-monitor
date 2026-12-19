import unittest
import btc_context as b
import json, datetime as dt

class Context(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,19,12,tzinfo=b.UTC)
        t=int(self.now.timestamp())
        self.t=t
        self.days=[t-i*86400 for i in (30,7,0)]
        self.data={b.WHALE:[[d*1000,200000+i] for i,d in enumerate(self.days)],
                   b.MVRV:"Bitcoin MVRV was 0.900 on 12/18/2026. The closing price was $45,000 and the realized price was $50,000"}
        for code in '12':
            self.data[b.STABLE+code]=[dict(date=d,totalCirculating=dict(peggedUSD=100+i)) for i,d in enumerate(self.days)]
        self.f=dict(symbol="BTCF27.CME",currency="USD",exchangeName="CME",instrumentType="FUTURE",isCMEFuture=True,regularMarketTime=t,regularMarketPrice=101)
        self.sp=dict(meta=dict(symbol="BTC-USD",currency="USD",instrumentType="CRYPTOCURRENCY"),timestamp=[t-300,t],indicators=dict(quote=[dict(close=[100,123])]))
        self.data[b.YAHOO+"BTCF27.CME?range=5d&interval=1h"]=dict(chart=dict(result=[dict(meta=self.f)]))
        self.data[b.YAHOO+"BTC-USD?range=5d&interval=5m"]=dict(chart=dict(result=[self.sp]))
    def get(self,url):
        return self.data[url] if url==b.MVRV else json.dumps(self.data[url])
    def test_all(self):
        r=b.collect(self.get,self.now)
        self.assertEqual(r['missing'],[])
        x=r['indicators']
        self.assertEqual(x['whale_balance']['change_7d'],1)
        self.assertEqual(x['stablecoins']['combined']['change_30d'],4)
        self.assertEqual(x['cme_basis']['basis_pct'],1)
    def test_outage(self):
        del self.data[b.MVRV]
        self.assertEqual(b.collect(self.get,self.now)['missing'],['mvrv'])
    def test_cache(self):
        prev=b.collect(self.get,self.now)
        self.data.clear()
        self.assertEqual(b.collect(self.get,self.now,prev)['missing'],['cme_basis'])
        self.assertEqual(len(b.collect(self.get,self.now+dt.timedelta(hours=6),prev)['missing']),4)
    def test_invalid(self):
        for v in (0,float('nan'),float('inf'),-1):
            self.assertRaises(ValueError,b.positive,v)
        for d in (1,-3):
            self.assertRaises(ValueError,b.fresh,self.now.date()+dt.timedelta(days=d),self.now)
    def test_missing_date(self):
        self.data[b.STABLE+'2'].pop(1)
        self.assertEqual(b.collect(self.get,self.now)['missing'],['stablecoins'])
    def test_basis(self):
        for key,val in [('symbol','BTC=F'),('regularMarketTime',self.t-5401),('exchangeName','other')]:
            orig=self.f[key]
            self.f[key]=val
            self.assertRaises(ValueError,b.basis,self.get,self.now)
            self.f[key]=orig
        self.sp['timestamp'][0]-=301
        self.assertRaises(ValueError,b.basis,self.get,self.now)
    def test_ratio(self):
        self.data[b.MVRV]=self.data[b.MVRV].replace('0.900','1.900')
        self.assertRaises(ValueError,b.mvrv,self.get,self.now)
    def test_roll(self):
        self.assertEqual(b.contract(self.now.replace(month=1,year=2027)),'BTCG27.CME')
