import unittest, io
from datetime import datetime, timezone
from planning import read_sales, predict
from shopify_sync import convert, fetch, CATALOG
from unittest.mock import patch

class ShopifyTest(unittest.TestCase):
    now = datetime(2026,12,19,15,tzinfo=timezone.utc)
    def setUp(self):
        self.line = dict(nodes=[dict(currentQuantity=4,variant=dict(id='123'))],pageInfo=dict(hasNextPage=False))
        self.order = dict(createdAt='2026-12-19T01:00:00Z',cancelledAt=None,test=False,
                          displayFinancialStatus='PAID',lineItems=self.line)
    def call(self,q,v):
        page=dict(hasNextPage=False)
        if q==CATALOG:
            sku=dict(id='123',displayName='Cup',price='7.50',inventoryQuantity=18,
                createdAt='2025-01-01T00:00:00Z',product=dict(status='ACTIVE',productType='Home'))
            return dict(shop=dict(currencyCode='USD',ianaTimezone='America/New_York'),
                        productVariants=dict(nodes=[sku],pageInfo=page))
        if v['after'] is None:
            return dict(orders=dict(nodes=[dict(self.order,test=True),dict(self.order,cancelledAt='yes')],
                                    pageInfo=dict(hasNextPage=True,endCursor='next')))
        return dict(orders=dict(nodes=[self.order],pageInfo=page))
    def test_import(self):
        content, skipped=convert(self.call,self.now)
        df=read_sales(io.BytesIO(content))
        self.assertEqual((len(df),df.Units_Sold.sum(),df.Stock_Level.iloc[-1],skipped),(56,4,18,0))
        self.assertEqual(str(df.Date.iloc[-1].date()),'2026-12-18')
        self.assertEqual(df.Units_Sold.iloc[-1],4)
    def test_partial(self):
        self.line['pageInfo']['hasNextPage']=True
        with self.assertRaises(ValueError):convert(self.call,self.now)
    def test_access(self):
        with self.assertRaises(PermissionError):fetch({'owner':'A'},'B')
        with self.assertRaises(ValueError):fetch({'owner':'A','shop':'other.example'},'A')
    def test_transport(self):
        import httpx
        def post(path,**kwargs):
            if path.endswith('access_token'):
                data={'access_token':'mock'}
            else:
                self.assertEqual(kwargs['headers']['X-Shopify-Access-Token'],'mock')
                args=kwargs['json']
                data={'data':self.call(args['query'],args['variables'])}
            return httpx.Response(200,json=data,request=httpx.Request('POST','https://example.org'))
        with patch('shopify_sync.httpx.Client') as c:
            c.return_value.__enter__.return_value.post.side_effect=post
            with patch('shopify_sync.datetime',wraps=datetime) as clock:
                clock.now.return_value=self.now
                self.assertEqual(fetch(dict(owner='A',shop='demo.myshopify.com',client_id='x',client_secret='y'),'A'),convert(self.call,self.now))
    def test_new_development_store(self):
        def today(q,v):
            data=self.call(q,v)
            if q==CATALOG:
                data['productVariants']['nodes'][0]['createdAt']='2026-12-19T12:00:00Z'
            return data
        self.order.update(createdAt='2026-12-19T13:00:00Z',test=True)
        df=read_sales(io.BytesIO(convert(today,self.now,True)[0]))
        self.assertEqual((len(df),df.Units_Sold.sum()),(1,8))

    def test_mixed_forecast(self):
        from shopify_sync import trial
        import pandas as pd
        df=pd.DataFrame(dict(Product=['board','other'],Date=['2026-12-19']*2,Units_Sold=[3,90]))
        original=df.copy()
        hist,future,model,error,held,baseline=trial(df,'board')
        self.assertTrue(df.equals(original))
        self.assertEqual((len(hist),hist.Units_Sold.iloc[-1],(hist.Source=='Synthetic').sum()),(90,3,89))
        self.assertEqual((model,held,len(future),future.Day.iloc[0]),('Random forest',22,30,'2026-12-20'))
        self.assertTrue((future.iloc[:,1]>=0).all() and error>=0 and baseline>=0)
