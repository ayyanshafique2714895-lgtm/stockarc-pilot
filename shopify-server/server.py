"""Stockarc standalone Shopify distribution. One worker, no persistent customer store."""
import asyncio, base64, contextlib, hashlib, hmac, io, json, os, re, secrets, threading, time
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import httpx
from jinja2 import Environment, FileSystemLoader
from starlette.applications import Starlette
from starlette.responses import Response, RedirectResponse, HTMLResponse
from starlette.routing import Route
from starlette.middleware.trustedhost import TrustedHostMiddleware
from planning import read_sales, plan, predict
from shopify_sync import fetch, ImportIssue
from pdf_report import generate_pdf_report

BASE=(os.getenv('APP_URL') or os.environ['RENDER_EXTERNAL_URL']).rstrip('/')
CLIENT=os.environ['SHOPIFY_CLIENT_ID']
KEY=os.environ['SHOPIFY_CLIENT_SECRET'].encode()
if not re.fullmatch(r'https://[a-z0-9.-]+',BASE) or not CLIENT or len(KEY)<24:
    raise RuntimeError('Invalid production configuration')
SHOP=re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com')
SCOPES={'read_products','read_orders'}
SID='__Host-stockarc'
STATE='__Host-stockarc-state'
sessions={}
pending={}
lock=threading.RLock()
page=Environment(loader=FileSystemLoader(Path(__file__).parent),autoescape=True).get_template('dashboard.html')

def render(status=200,**values):
    return HTMLResponse(page.render(**values),status_code=status)

def denied():
    return render(401,error='Open Stockarc from your Shopify admin to start a new session.')

def clean():
    with lock:
        for bucket in (sessions,pending):
            for k in list(bucket):
                if bucket[k]['until']<=time.time():
                    del bucket[k]

@contextlib.asynccontextmanager
async def lifespan(app):
    async def sweep():
        while True:
            clean()
            await asyncio.sleep(30)
    task=asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        sessions.clear()
        pending.clear()

def signed(req):
    q=req.query_params
    if len(q.multi_items())!=len(q) or not SHOP.fullmatch(q.get('shop','')):
        return False
    if not re.fullmatch('[0-9]{10}',q.get('timestamp','')) or abs(time.time()-int(q['timestamp']))>300:
        return False
    sig=q.get('hmac','')
    if not re.fullmatch('[0-9a-f]{64}',sig):
        return False
    msg='&'.join(k+'='+q[k] for k in sorted(q) if k!='hmac')
    return hmac.compare_digest(sig,hmac.new(KEY,msg.encode(),'sha256').hexdigest())

def start(req):
    if not signed(req):
        return denied()
    shop=req.query_params['shop']
    nonce=secrets.token_urlsafe(32)
    clean()
    with lock:
        if len(pending)>=2000:
            return Response(status_code=429)
        pending[nonce]=dict(shop=shop,until=time.time()+300)
    params={'client_id':CLIENT,'scope':','.join(sorted(SCOPES)),
            'redirect_uri':BASE+'/oauth/callback','state':nonce,'grant_options[]':'per-user'}
    res=RedirectResponse('https://'+shop+'/admin/oauth/authorize?'+urlencode(params),302)
    res.set_cookie(STATE,nonce,secure=True,httponly=True,samesite='lax',max_age=300)
    return res

def exchange(shop,code):
    with httpx.Client(base_url='https://'+shop,timeout=12,trust_env=False) as client:
        r=client.post('/admin/oauth/access_token',json=dict(client_id=CLIENT,client_secret=KEY.decode(),code=code))
        r.raise_for_status()
        data=r.json()
        if set(data['scope'].split(','))!=SCOPES or not SCOPES.issubset(data['associated_user_scope'].split(',')):
            raise PermissionError
        if not data['associated_user']['id']:
            raise PermissionError
        token=data['access_token']
        r=client.post('/admin/api/2026-10/graphql.json',headers={'X-Shopify-Access-Token':token},
                      json={'query':'{shop{id myshopifyDomain}}'})
        r.raise_for_status()
        store=r.json()['data']['shop']
        if store['myshopifyDomain']!=shop or not re.fullmatch(r'gid://shopify/Shop/\d+',store['id']):
            raise PermissionError
        return dict(owner=store['id'],shop=shop,token=token,until=time.time()+min(1800,int(data['expires_in'])))

def callback(req):
    q=req.query_params
    state=q.get('state','')
    if not signed(req) or not q.get('code') or not state or state!=req.cookies.get(STATE):
        return denied()
    clean()
    with lock:
        match=pending.pop(state,None)
    if not match or match['shop']!=q['shop']:
        return denied()
    try:
        cfg=exchange(q['shop'],q['code'])
    except Exception:
        return render(403,error='Shopify could not authorize this session. Check product and order permissions and reopen Stockarc.')
    sid=secrets.token_urlsafe(32)
    with lock:
        sessions.pop(req.cookies.get(SID),None)
        sessions[sid]=cfg
    res=RedirectResponse('/dashboard',303)
    res.delete_cookie(STATE,secure=True,httponly=True)
    res.set_cookie(SID,sid,secure=True,httponly=True,samesite='lax',max_age=1800)
    return res

async def hook(req):
    raw=await req.body()
    sig=base64.b64encode(hmac.digest(KEY,raw,'sha256'))
    if not hmac.compare_digest(sig,req.headers.get('x-shopify-hmac-sha256','').encode()):
        return Response(status_code=401)
    topic=req.headers.get('x-shopify-topic')
    if topic not in ('customers/data_request','customers/redact','shop/redact','app/uninstalled'):
        return Response(status_code=400)
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError
    except ValueError:
        return Response(status_code=400)
    # No customer records or order history persist between requests.
    if topic in ('shop/redact','app/uninstalled'):
        domain=data.get('shop_domain') or data.get('myshopify_domain')
        shop_id=str(data.get('shop_id') or data.get('id') or '')
        if not shop_id.isdigit():
            return Response(status_code=400)
        with lock:
            for sid,cfg in list(sessions.items()):
                if cfg['owner']=='gid://shopify/Shop/'+shop_id:
                    del sessions[sid]
            for nonce,entry in list(pending.items()):
                if entry['shop']==domain:
                    del pending[nonce]
    print('Webhook accepted:',topic,flush=True)
    return Response(status_code=200)

def dashboard(req):
    clean()
    sid=req.cookies.get(SID)
    with lock:
        cfg=sessions.get(sid)
    if not cfg:
        return denied()
    try:
        raw,skipped=fetch(cfg,cfg['owner'])
        df=read_sales(io.BytesIO(raw))
    except ImportIssue as exc:
        return render(error=str(exc))
    except (PermissionError,httpx.HTTPStatusError) as exc:
        if isinstance(exc,PermissionError) or exc.response.status_code in (401,403):
            with lock:
                sessions.pop(sid,None)
            return denied()
        return render(503,error='Shopify is temporarily unavailable. Retry in a moment.')
    except Exception:
        return render(503,error='Unable to load sales. Check for completed sales dates and retry.')
    q=req.query_params
    try:
        days,lead,buffer,cycle=[int(q.get(k,d)) for k,d in [('days',30),('lead',7),('buffer',3),('cycle',14)]]
        if days not in (7,30,90) or not (1<=lead<=365 and 0<=buffer<=365 and 1<=cycle<=365):
            raise ValueError
    except ValueError:
        return Response(status_code=400)
    names=df.groupby('Product').Units_Sold.sum().sort_values(ascending=False).index.tolist()
    selected=next((x for x in names if x.split('#')[-1]==q.get('variant')),names[0])
    group=df[df.Product==selected]
    summary=plan(group,lead,buffer,cycle)
    future=model=error=None
    count=0
    if group.Date.nunique()>=5:
        future,model,error,count=predict(group,days)
    with lock:
        if sessions.get(sid) is not cfg or cfg['until']<=time.time():
            return denied()
    if q.get('download')=='csv' and future is not None:
        return Response(future.to_csv(index=False),media_type='text/csv',
            headers={'Content-Disposition':'attachment; filename="stockarc-forecast.csv"'})
    if q.get('download')=='pdf':
        pdf=generate_pdf_report(df.Units_Sold.sum(),df.Revenue.sum(),df.Stock_Level.min(),names[0])
        return Response(pdf.getvalue(),media_type='application/pdf',
            headers={'Content-Disposition':'attachment; filename="stockarc-summary.pdf"'})
    return render(shop=cfg['shop'],names=names,selected=selected,summary=summary,days=days,lead=lead,
        buffer=buffer,cycle=cycle,skipped=skipped,model=model,error_score=error,count=count,
        series=list(future.itertuples(index=False,name=None)) if future is not None else [],
        total=round(future.iloc[:,1].sum()) if future is not None else None)

def logout(req):
    if req.headers.get('origin')!=BASE:
        return Response(status_code=403)
    with lock:
        sessions.pop(req.cookies.get(SID),None)
    res=render(error='Signed out. Open Stockarc in Shopify to reconnect.')
    res.delete_cookie(SID,secure=True,httponly=True)
    return res

def info(req):
    return render(info=req.url.path[1:])

app=Starlette(routes=[Route('/',start),Route('/oauth/callback',callback),Route('/dashboard',dashboard),
    Route('/logout',logout,methods=['POST']),Route('/webhooks',hook,methods=['POST']),
    Route('/privacy',info),Route('/support',info),Route('/terms',info),
    Route('/health',lambda req:Response('ok'))],lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=[urlsplit(BASE).hostname])

from starlette.middleware.base import BaseHTTPMiddleware
async def protect(request,call_next):
    try:
        result=await call_next(request)
    except Exception:
        result=Response('Request unavailable',status_code=500)
    result.headers.update({'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer',
        'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY',
        'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
    return result

app.add_middleware(BaseHTTPMiddleware,dispatch=protect)
