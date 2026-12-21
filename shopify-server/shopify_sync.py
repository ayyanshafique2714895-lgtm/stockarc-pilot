"""Shopify App Store edition. Read-only per-user requests."""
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
    raise ImportIssue('This import exceeds the limit of 2,500 orders or 10,000 catalog entries.')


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
                raise ImportIssue('The current limit is 500 active variants.')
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
    if buf.getvalue().count('\n')==1:
        raise ImportIssue('No complete sales dates yet. Return after the first full store day.')
    return validated_csv(buf.getvalue().encode()), skipped


def fetch(cfg, owner):
    if not owner or cfg.get('owner') != owner:
        raise PermissionError
    host = cfg['shop']
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.myshopify\.com', host):
        raise ImportIssue('Invalid shop.')
    with httpx.Client(base_url='https://' + host, timeout=20, follow_redirects=False, trust_env=False) as client:
        token = cfg['token']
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
        identity = call("query StoreIdentity { shop { id myshopifyDomain } }", {})['shop']
        if identity['id'] != owner or identity['myshopifyDomain'] != host:
            raise PermissionError
        return convert(call, datetime.now(timezone.utc), cfg.get('include_test') is True)


