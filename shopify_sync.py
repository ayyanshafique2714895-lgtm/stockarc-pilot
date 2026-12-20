"""Read-only Shopify pilot. One server-configured store per verified owner."""
import csv
import io
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import httpx
from planning import validated_csv

CATALOG = """query Catalog($after:String) {
 shop { currencyCode ianaTimezone }
 productVariants(first:100, after:$after) {
 nodes { id displayName price inventoryQuantity createdAt product { productType status } }
 pageInfo { hasNextPage endCursor }
 }}"""
ORDERS = """query Sales($after:String,$query:String!) {
 orders(first:25, after:$after, query:$query, sortKey:CREATED_AT) {
 nodes { createdAt cancelledAt test displayFinancialStatus
 lineItems(first:25) { nodes { currentQuantity variant { id } } pageInfo { hasNextPage } }
 }
 pageInfo { hasNextPage endCursor }
 }}"""


class ImportIssue(ValueError):
    """Only fixed, credential-free messages are safe to display."""


def pages(call, document, field, **variables):
    after = None
    for _ in range(100):
        data = call(document, dict(variables, after=after))
        yield data
        info = data[field]['pageInfo']
        if not info['hasNextPage']:
            return
        if not info['endCursor'] or info['endCursor'] == after:
            raise ImportIssue('Invalid Shopify cursor.')
        after = info['endCursor']
    raise ImportIssue('Too many pages for this pilot.')


def convert(call, now, include_test=False):
    catalog = {}
    for data in pages(call, CATALOG, 'productVariants'):
        if data['shop']['currencyCode'] != 'USD':
            raise ImportIssue('USD stores only.')
        zone = ZoneInfo(data['shop']['ianaTimezone'])
        today = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        if include_test:
            today += timedelta(days=1)
        start = today - timedelta(days=56)
        for item in data['productVariants']['nodes']:
            if item['product']['status'] != 'ACTIVE' or item['inventoryQuantity'] is None:
                continue
            catalog[item['id']] = item
            if len(catalog) > 500:
                raise ImportIssue('Too many variants.')
    if not catalog:
        raise ImportIssue("No active variants with inventory were found.")
    def local(stamp):
        return datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone(zone)
    def utc(dt):
        return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    query = f"created_at:>='{utc(start)}' AND created_at:<'{utc(today)}'"
    counts = Counter()
    skipped = 0
    for data in pages(call, ORDERS, 'orders', query=query):
        for order in data['orders']['nodes']:
            when = local(order['createdAt'])
            if not start <= when < today or order['cancelledAt'] or (order['test'] and not include_test):
                continue
            if order['displayFinancialStatus'] not in ('PAID','PARTIALLY_REFUNDED'):
                continue
            if order['lineItems']['pageInfo']['hasNextPage']:
                raise ImportIssue('Order exceeds the pilot line limit.')
            for line in order['lineItems']['nodes']:
                key = (line['variant'] or {}).get('id')
                if key in catalog:
                    counts[key, when.date()] += line['currentQuantity']
                else:
                    skipped += 1
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['Date','Product','Category','Units_Sold','Price','Stock_Level'])
    for key, item in catalog.items():
        name = item['displayName'][:70] + ' #' + key.split('/')[-1]
        day = max(start.date(), local(item['createdAt']).date())
        while day < today.date():
            writer.writerow([day, name, item['product']['productType'] or 'Other',
                             counts[key, day], item['price'], max(0,item['inventoryQuantity'])])
            day += timedelta(days=1)
    return validated_csv(buf.getvalue().encode()), skipped


def fetch(cfg, owner):
    if not owner or cfg.get('owner') != owner:
        raise PermissionError
    host = cfg['shop']
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.myshopify\.com', host):
        raise ImportIssue('Invalid shop.')
    with httpx.Client(base_url='https://' + host, timeout=20, follow_redirects=False) as client:
        if cfg.get('token'):
            token = cfg['token']
        else:
            auth = client.post('/admin/oauth/access_token', data={
                'grant_type':'client_credentials', 'client_id':cfg['client_id'],
                'client_secret':cfg['client_secret']})
            auth.raise_for_status()
            token = auth.json()['access_token']
        def call(query, variables):
            response = client.post('/admin/api/2026-10/graphql.json',
                headers={'X-Shopify-Access-Token':token},
                json={'query':query,'variables':variables})
            response.raise_for_status()
            body = response.json()
            if body.get('errors') or any(s.get('warnings') for s in body.get('extensions',{}).get('search',[])):
                stage = 'catalog' if query == CATALOG else 'orders'
                errors = body.get('errors') or []
                codes = {e.get('extensions', {}).get('code') for e in errors}
                reason = next((c for c in ['ACCESS_DENIED','THROTTLED','MAX_COST_EXCEEDED','undefinedField','invalidType'] if c in codes), 'query rejected' if errors else 'search warning')
                raise ImportIssue(f'Shopify {stage} request failed ({reason}).')
            return body['data']
        return convert(call, datetime.now(timezone.utc), cfg.get('include_test') is True)


def panel(st, owner, store):
    with st.expander('Shopify', icon=':material/storefront:'):
        st.caption('Read-only import · Up to 56 days · USD')
        if not owner:
            st.caption('Sign in to check your store connection.')
            return
        cfg = st.secrets.get('shopify', {})
        if cfg.get('owner') != owner:
            st.info('No store connected. Pilot setup requires store owner approval.')
            st.caption('Workspace ID for setup')
            st.code(owner, language=None)
            return
        st.text(cfg['shop'])
        st.caption('Paid and partially refunded orders by local creation date. Active variants only. Current prices estimate revenue. Current stock is repeated across dates, with negative stock shown as zero.')
        if cfg.get('include_test'):
            st.warning('Development mode includes test orders and today’s partial sales.')
        key = ('shopify',owner,cfg['shop'])
        if st.button('Preview Shopify import'):
            st.session_state.pop(str(key), None)
            try:
                with st.spinner('Reading Shopify…'):
                    st.session_state[str(key)] = fetch(cfg, owner)
            except ImportIssue as exc:
                st.error(str(exc))
            except httpx.HTTPStatusError as exc:
                stage = 'authentication' if exc.request.url.path.endswith('access_token') else 'data'
                st.error(f'Shopify {stage} request returned HTTP {exc.response.status_code}.')
            except httpx.RequestError:
                st.error('Could not reach Shopify. Try again shortly.')
            except ValueError:
                st.error('No eligible rows or invalid sales values. Check the catalog and dates.')
            except Exception:
                st.error('Import stopped. Check store access, USD currency and pilot limits (500 variants, 2,500 orders, 25 lines per order).')
        if str(key) in st.session_state:
            import pandas as pd
            content, skipped = st.session_state[str(key)]
            df = pd.read_csv(io.BytesIO(content))
            st.write(f'{df.Product.nunique()} variants · {int(df.Units_Sold.sum())} units · {skipped} unmatched order lines excluded')
            if df.Date.nunique() < 5:
                st.info('Fewer than five sales dates. Forecasts need more history.')
            st.dataframe(df.tail(10), hide_index=True)
            if st.button('Discard preview'):
                del st.session_state[str(key)]
                st.rerun()
            if st.checkbox('Replace saved sales with this preview',key='confirm_'+str(hash(content))):
                if st.button('Save Shopify data'):
                    store.save_sales(owner, content)
                    del st.session_state[str(key)]
                    st.rerun()
