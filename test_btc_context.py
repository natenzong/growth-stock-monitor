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

class Recovery(unittest.TestCase):
    start=dt.datetime(2026,12,1,tzinfo=b.UTC)
    def push(self,prev,i,close=101,rp=100,status="ok",offset=1):
        day=self.start+i*b.DAY
        row=dict(date=day.date().isoformat(),status=status,source=b.MVRV,
                 close_usd=close,realized_price_usd=rp,ratio=close/rp)
        return b.recovery(row,{"recovery":prev},day+offset*b.DAY)
    def test_levels_and_repeats(self):
        r=self.push({},0,99)
        for i in range(1,68):
            r=self.push(r,i)
            self.assertEqual(self.push(r,i)["stage"],r["stage"])
            self.assertEqual(r["stage"],1+(i>=7)+(i>=14)+(i>=30))
        self.assertTrue(r["lower_bound"])
        self.assertEqual(len(r["history"]),60)
        self.assertEqual(self.push(r,68,101,102)["stage"],0)
    def test_reset_and_correction(self):
        r=self.push(self.push({},0,99),1)
        self.assertEqual(r["stage"],1)
        r=self.push(r,1,101,101)
        self.assertEqual(r["streak"],0)
        self.assertEqual(self.push(r,2)["streak"],1)
    def test_gaps(self):
        r=self.push({},0,99)
        for bad in [self.push(r,2),self.push(r,1,status="missing"),
                    self.push(r,1,offset=0),self.push(r,1,offset=2),self.push({},1)]:
            self.assertIsNone(bad["stage"])
        r=self.push(r,1,status="missing")
        self.assertEqual(self.push(r,1)["stage"],1)
    def test_choppy_market(self):
        r={}
        i=0
        for days in (7,23,3,2,30):
            r=self.push(r,i,99)
            for j in range(days):
                i+=1
                r=self.push(r,i)
            self.assertEqual(r["stage"]==4,days==30)
            i+=1
