"""Run on the merchant's own computer using Python 3.10+. No external packages."""
import getpass
import json
import re
import sys
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit('Run directly in a private terminal.')
    shop = input('Permanent store domain (example.myshopify.com) > ').strip().lower()
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com', shop):
        raise SystemExit('Invalid store domain.')
    print('This sends credentials only to https://' + shop + '/admin/oauth/access_token')
    client = input('Dedicated read-only app client ID > ').strip()
    secret = getpass.getpass('Client secret (hidden) > ').strip()
    payload = urllib.parse.urlencode(dict(grant_type='client_credentials',
        client_id=client, client_secret=secret)).encode()
    with urllib.request.build_opener(NoRedirect()).open(
            'https://' + shop + '/admin/oauth/access_token', data=payload, timeout=20) as r:
        data=json.load(r)
    if set(data.get('scope','').replace(' ','').split(','))!={'read_products','read_orders'}:
        raise SystemExit('Use only read_products and read_orders on this dedicated app.')
    print('Private temporary token for the Stockarc connection field. Do not share it in chat or email.')
    print(data['access_token'])


if __name__=='__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Shopify token exchange failed. Verify the installation and credentials.')
