"""Run manually from a trusted environment with the staging app secret configured.
Uses synthetic fixtures only. Never sends or prints credentials or live records.
"""
import os, httpx, base64,hmac,json,re
from urllib.parse import urlsplit
def run():
    base=(os.getenv('APP_URL') or os.environ['RENDER_EXTERNAL_URL']).rstrip('/')
    if not re.fullmatch(r'https://[a-z0-9.-]+',base):
        raise ValueError('Expected an HTTPS origin')
    secret=os.environ['SHOPIFY_CLIENT_SECRET'].encode()
    with httpx.Client(base_url=base,timeout=90,trust_env=False,follow_redirects=False) as c:
        for path,code in [('/health',200),('/privacy',200),('/terms',200),('/support',200),('/dashboard',401)]:
            r=c.get(path)
            if r.status_code!=code:raise RuntimeError((path,r.status_code))
            print(path,code)
        for topic in ('customers/data_request','customers/redact','shop/redact'):
            payload=dict(shop_id=0,shop_domain='stockarc-synthetic.invalid')
            if topic.startswith('customers/'):
                payload['customer']={'id':0}
                if topic=='customers/data_request':
                    payload.update(data_request={'id':0},orders_requested=[])
                else:
                    payload['orders_to_redact']=[]
            raw=json.dumps(payload).encode()
            for ok in (False,True,True):
                signature=base64.b64encode(hmac.digest(secret,raw if ok else b'altered','sha256')).decode()
                r=c.post('/webhooks',headers={'Content-Type':'application/json','X-Shopify-Topic':topic,
                        'X-Shopify-Hmac-Sha256':signature,'X-Shopify-Shop-Domain':payload['shop_domain']},content=raw)
                if r.status_code!=(200 if ok else 401):raise RuntimeError((topic,r.status_code))
                print(topic,'signed' if ok else 'invalid',r.status_code)
if __name__=='__main__':
    run()
