import os,unittest,base64,hmac,time,json
from urllib.parse import urlsplit,parse_qs,urlencode
from unittest.mock import patch
os.environ.update(APP_URL='https://demo.example',SHOPIFY_CLIENT_SECRET='fixture-only-'*3,SHOPIFY_CLIENT_ID='demo')
import server as s
from starlette.testclient import TestClient
import pandas as pd
import httpx
A='first.myshopify.com'
B='second.myshopify.com'

def signed(**q):
    q['timestamp']=int(time.time())
    q['hmac']=hmac.digest(s.KEY,'&'.join(k+'='+str(q[k]) for k in sorted(q)).encode(),'sha256').hex()
    return urlencode(q)

def sample(cfg,owner):
    title='Hydrogen' if cfg['shop']==A else 'Oxygen'
    return pd.DataFrame(dict(Date=pd.date_range('2026-09-01',periods=56),Product=title+' #12',
        Category='Boards',Units_Sold=[1,3,5,4,2,7,3]*8,Stock_Level=12,Price=10)).to_csv(index=False).encode(),0

def mock_exchange(shop,code):
    return dict(owner='gid://shopify/Shop/'+('1' if shop==A else '2'),shop=shop,token='test',until=time.time()+300)

class Review(unittest.TestCase):
    def setUp(self):
        s.sessions.clear()
        s.pending.clear()
        self.c=TestClient(s.app,base_url=s.BASE,follow_redirects=False)
        self.addCleanup(self.c.close)
    def begin(self,shop):
        res=self.c.get('/?'+signed(shop=shop,host='encoded'))
        self.assertEqual(res.status_code,302)
        u=urlsplit(res.headers['location'])
        self.assertEqual(u.hostname,shop)
        q=parse_qs(u.query)
        self.assertEqual(q['grant_options[]'],['per-user'])
        return '/oauth/callback?'+signed(shop=shop,code='test',state=q['state'][0])
    def login(self,shop=A):
        path=self.begin(shop)
        with patch.object(s,'exchange',mock_exchange):
            r=self.c.get(path)
            self.assertEqual(r.status_code,303)
            self.assertEqual(r.headers['location'],'/dashboard')
            self.assertIn('HttpOnly',r.headers['set-cookie'])
            self.assertEqual(self.c.get(path).status_code,401)
    def hook(self,topic,payload,valid=True):
        body=json.dumps(payload).encode()
        sig=base64.b64encode(hmac.digest(s.KEY,body,'sha256')).decode()
        return self.c.post('/webhooks',content=body,headers={'X-Shopify-Topic':topic,'X-Shopify-Hmac-SHA256':sig if valid else 'wrong'})
    def test_auth(self):
        for path in ['/','/dashboard','/?shop='+A,'/?'+signed(shop='wrong.example.org'),'/?'+signed(shop=A)+'&shop='+B]:
            self.assertEqual(self.c.get(path).status_code,401)
        path=self.begin(A)
        self.c.cookies.clear()
        self.assertEqual(self.c.get(path).status_code,401)
    def test_exchange(self):
        def post(url,**kw):
            data=dict(scope='read_products,read_orders',associated_user_scope='read_orders,read_products',associated_user={'id':4},expires_in=86400,access_token='session') if 'access_token' in url else {'data':{'shop':dict(id='gid://shopify/Shop/1',myshopifyDomain=A)}}
            return httpx.Response(200,json=data,request=httpx.Request('POST','https://demo.example'))
        with patch('server.httpx.Client') as client:
            client.return_value.__enter__.return_value.post.side_effect=post
            self.assertEqual(s.exchange(A,'code')['owner'],'gid://shopify/Shop/1')
            with self.assertRaises(PermissionError):s.exchange(B,'code')
    def test_privacy(self):
        self.login()
        for topic in ['customers/data_request','customers/redact','shop/redact','app/uninstalled']:
            self.assertEqual(self.hook(topic,{'shop_id':1},False).status_code,401)
            self.assertEqual(self.hook(topic,{'shop_id':2},True).status_code,200)
        self.assertEqual(len(s.sessions),1)
        for _ in range(2):
            self.assertEqual(self.hook('shop/redact',{'shop_id':1}).status_code,200)
        self.assertFalse(s.sessions)
        self.login()
        self.assertEqual(self.hook('app/uninstalled',{'id':1}).status_code,200)
        self.assertFalse(s.sessions)
    def test_switch_and_exports(self):
        with patch.object(s,'fetch',sample):
            self.login()
            for days in (7,30,90):
                path='/dashboard?days='+str(days)
                r=self.c.get(path)
                self.assertEqual(r.status_code,200)
                self.assertIn('Hydrogen',r.text)
                self.assertIn('no-store',r.headers['cache-control'])
                self.assertEqual(len(self.c.get(path+'&download=csv').text.splitlines()),days+1)
            self.assertTrue(self.c.get('/dashboard?download=pdf').content.startswith(b'%PDF'))
            self.login(B)
            r=self.c.get('/dashboard?shop='+A)
            self.assertIn('Oxygen',r.text)
            self.assertNotIn('Hydrogen',r.text)
            self.assertEqual(self.c.post('/logout').status_code,403)
            self.assertEqual(self.c.post('/logout',headers={'Origin':s.BASE}).status_code,200)
            self.assertEqual(self.c.get('/dashboard').status_code,401)
    def test_expiry(self):
        self.login()
        next(iter(s.sessions.values()))['until']=0
        self.assertEqual(self.c.get('/dashboard').status_code,401)
    def test_pages(self):
        for path in ['/privacy','/support','/terms','/health']:
            self.assertEqual(self.c.get(path).status_code,200)

class Integration(unittest.TestCase):
    setUp=Review.setUp
    begin=Review.begin
    login=Review.login
    def test_config(self):
        from configure import config
        import tomllib
        c=tomllib.loads(config(s.BASE,s.CLIENT))
        self.assertFalse(c['embedded'])
        self.assertEqual(c['auth']['redirect_urls'],[s.BASE+'/oauth/callback'])
        self.assertEqual(len(c['webhooks']['subscriptions'][1]['compliance_topics']),3)
        self.assertNotIn(s.KEY.decode(),str(c))
    def test_graphql_flow(self):
        from datetime import datetime,timezone,timedelta
        self.login()
        now=datetime.now(timezone.utc)
        def response(url,**kw):
            query=kw['json']['query']
            self.assertNotIn('customer',query.lower())
            self.assertNotIn('mutation',query)
            self.assertEqual(kw['headers']['X-Shopify-Access-Token'],'test')
            end=dict(hasNextPage=False)
            if 'StoreIdentity' in query:
                data=dict(shop=dict(id='gid://shopify/Shop/1',myshopifyDomain=A))
            elif 'Catalog' in query:
                sku=dict(id='gid://shopify/ProductVariant/7',displayName='Blue <Board>',price='19.95',inventoryQuantity=20,createdAt=(now-timedelta(days=80)).isoformat(),product=dict(productType='Board',status='ACTIVE'))
                data=dict(shop=dict(currencyCode='USD',ianaTimezone='UTC'),productVariants=dict(nodes=[sku],pageInfo=end))
            else:
                order=dict(createdAt=(now-timedelta(days=2)).isoformat(),test=False,cancelledAt=None,displayFinancialStatus='PAID',lineItems=dict(nodes=[dict(currentQuantity=3,variant=dict(id='gid://shopify/ProductVariant/7'))],pageInfo=end))
                data=dict(orders=dict(nodes=[order],pageInfo=end))
            return httpx.Response(200,json={'data':data},request=httpx.Request('POST','https://demo.example'))
        with patch('shopify_sync.httpx.Client') as c:
            c.return_value.__enter__.return_value.post.side_effect=response
            r=self.c.get('/dashboard')
            self.assertEqual(r.status_code,200)
            self.assertIn('Blue &lt;Board&gt;',r.text)
            self.assertIn('Forecast CSV',r.text)
            self.assertEqual(c.return_value.__enter__.return_value.post.call_count,3)
