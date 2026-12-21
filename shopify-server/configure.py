"""Generate a Shopify CLI configuration locally. Does not deploy or contact Shopify."""
import os, re, tomllib
from pathlib import Path
def config(base, client):
    base=base.rstrip('/')
    if not re.fullmatch(r'https://[a-z0-9.-]+',base) or not re.fullmatch(r'[A-Za-z0-9_-]+',client):
        raise ValueError('Supply the HTTPS origin and public Shopify client ID.')
    return f'''client_id = "{client}"
name = "Stockarc Pilot"
application_url = "{base}/"
embedded = false

[access_scopes]
scopes = "read_orders,read_products"

[auth]
redirect_urls = ["{base}/oauth/callback"]

[webhooks]
api_version = "2026-10"

[[webhooks.subscriptions]]
topics = ["app/uninstalled"]
uri = "{base}/webhooks"

[[webhooks.subscriptions]]
compliance_topics = ["customers/data_request","customers/redact","shop/redact"]
uri = "{base}/webhooks"
'''
if __name__=='__main__':
    output=config(os.environ['APP_URL'],os.environ['SHOPIFY_CLIENT_ID'])
    tomllib.loads(output)
    with Path('shopify.app.toml').open('x') as f:
        f.write(output)
