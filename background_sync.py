"""Isolated single-store scheduled snapshot. Never log API or database payloads."""
import base64
import json
import os
import sys
from datetime import datetime, timezone

import certifi
import psycopg
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from shopify_sync import fetch

SHOP = 'stockarc-hadi-labs-dev.myshopify.com'


def seal(cfg, content, skipped, started):
    key = base64.b64decode(cfg['snapshot_key'],validate=True)
    nonce = os.urandom(12)
    payload = json.dumps([started,skipped,content.decode()]).encode()
    return nonce + AESGCM(key).encrypt(nonce,payload,(cfg['owner']+'/'+SHOP).encode())


def unseal(cfg, blob):
    key = base64.b64decode(cfg['snapshot_key'],validate=True)
    payload = AESGCM(key).decrypt(blob[:12],blob[12:],(cfg['owner']+'/'+SHOP).encode())
    started,skipped,content = json.loads(payload)
    return dict(success=started,skipped=skipped,content=content.encode())


def read_snapshot(store,cfg):
    with store.db() as conn:
        row = conn.execute('SELECT payload FROM public.stockarc_shop_sync WHERE id=1').fetchone()
    return unseal(cfg,row[0]) if row else None


def run():
    stage='configuration'
    try:
        cfg=json.loads(os.environ.pop('STOCKARC_SYNC'))
        cfg.update(shop=SHOP,include_test=True)
        started=datetime.now(timezone.utc).timestamp()
        stage='Shopify read'
        content,skipped=fetch(cfg,cfg['owner'])
        stage='encryption'
        blob=seal(cfg,content,skipped,started)
        stage='database write'
        with psycopg.connect(cfg['dsn'],sslmode='verify-full',sslrootcert=certifi.where(),
                             connect_timeout=15,prepare_threshold=None) as conn:
            conn.execute('SET LOCAL statement_timeout=15000')
            conn.execute('INSERT INTO public.stockarc_shop_sync(id,payload) VALUES(1,%s) '
                         'ON CONFLICT(id) DO UPDATE SET payload=EXCLUDED.payload, refreshed_at=now()', (blob,))
        print('Encrypted snapshot committed.')
        return 0
    except Exception:
        print('Sync failed during '+stage+'. Check credentials and service availability.',file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(run())
