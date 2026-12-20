"""Merchant-controlled connections, scoped to a single signed-in session."""
from pathlib import Path
import re
import time
import httpx
from shopify_sync import fetch, refresh_snapshot, ImportIssue

PROBE = """query VerifyStore {
  shop { myshopifyDomain currencyCode }
  currentAppInstallation { accessScopes { handle } }
}"""
SCOPES = {'read_products','read_orders'}
DEV = 'stockarc-hadi-labs-dev.myshopify.com'


def connect(owner, host, token):
    host = host.strip().lower()
    token = token.strip()
    if not owner or host == DEV or not re.fullmatch(
            r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com',host):
        raise ImportIssue('Enter your own permanent store domain, such as example.myshopify.com.')
    if not re.fullmatch(r'[A-Za-z0-9_.-]{20,512}', token) or token.startswith('shpss_'):
        raise ImportIssue('Use a temporary Admin API access token. Never enter a password or client secret.')
    with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        result = client.post('https://'+host+'/admin/api/2026-10/graphql.json',
            headers={'X-Shopify-Access-Token':token},json={'query':PROBE})
        result.raise_for_status()
        body = result.json()
    if body.get('errors') or not body.get('data'):
        raise ImportIssue('Shopify could not verify this installation.')
    data=body['data']
    if data['shop']['myshopifyDomain'].lower()!=host or data['shop']['currencyCode']!='USD':
        raise ImportIssue('Use the matching permanent Shopify domain and a USD store.')
    scopes={s['handle'] for s in data['currentAppInstallation']['accessScopes']}
    if scopes!=SCOPES:
        raise ImportIssue('Use a dedicated app with only read_products and read_orders permissions.')
    cfg=dict(owner=owner,shop=host,token=token,include_test=False)
    content, skipped=fetch(cfg,owner)
    now=time.time()
    return cfg,dict(content=content,skipped=skipped,success=now,next=now+300,failed=False)


def clear_connection(state):
    for key in ('merchant_link','merchant_snapshot','merchant_expiry'):
        state.pop(key,None)


def merchant_source(st,owner,store):
    state=st.session_state
    cfg=state.get('merchant_link')
    if cfg and (cfg['owner']!=owner or time.time()>=state.get('merchant_expiry',0)):
        clear_connection(state)
        cfg=None
    if not cfg:
        with st.expander('Connect your Shopify store',expanded=True):
            st.caption('Free for US businesses · USD · Read-only · Up to 56 complete days of sales')
            with st.expander('Get a temporary token'):
                st.write('Use a dedicated app owned by your store’s Shopify organization. Give it only read_products and read_orders, enable order access and install it on your store.')
                st.link_button('Shopify token instructions','https://shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant')
                st.download_button('Download local token helper',Path(__file__).with_name('merchant_token.py').read_bytes(),'merchant_token.py','text/plain',on_click='ignore')
                st.caption('Optional for administrators with Python 3.10 or newer. Review the helper and run it in a private terminal from the download folder.')
                st.code('python3 merchant_token.py',language='bash')
                st.caption('Have your store administrator generate a temporary Admin API token on a trusted device. Only enter the access_token value here. Keep client secrets and passwords out of Stockarc.')
            st.caption('Stockarc uses the token on its server for this session, up to 24 hours. Disconnect to clear the connection. Saved sales are separate. No customer contact fields are queried.')
            with st.form('link_shop',clear_on_submit=True):
                domain=st.text_input('Store domain',placeholder='example.myshopify.com',max_chars=90)
                token=st.text_input('Temporary Admin API access token',type='password',max_chars=512,autocomplete='off')
                authorized=st.checkbox('I am authorized to connect this US business’s store.')
                submit=st.form_submit_button('Verify and connect',type='primary')
            if submit:
                if not authorized:
                    st.warning('Confirm you have permission to connect this store.')
                else:
                    try:
                        with st.spinner('Verifying Shopify and loading daily sales…'):
                            cfg,snapshot=connect(owner,domain,token)
                    except ImportIssue as exc:
                        st.error(str(exc))
                    except Exception:
                        st.error('Connection failed. Check the domain, token, order access and available sales dates.')
                    else:
                        state.merchant_link=cfg
                        state.merchant_snapshot=snapshot
                        state.merchant_expiry=time.time()+86400
                        st.rerun()
        return None
    st.text(cfg['shop'])
    if st.button('Disconnect Shopify'):
        clear_connection(state)
        st.rerun()
    st.caption('Session only · Refreshes every five minutes while open. Excludes test orders and today. Disconnecting also stops refreshes.')
    @st.fragment(run_every=300)
    def update():
        now=time.time()
        try:
            from accounts import workspace_identity
            if (now-state.get('activity',0)>1800 or now>=state.get('merchant_expiry',0)
                or state.get('merchant_link') is not cfg
                or workspace_identity(st.user.to_dict(),st.secrets['pilot'])!=owner):
                raise PermissionError
        except Exception:
            clear_connection(state)
            st.rerun()
        manual=st.button('Refresh Shopify')
        # Use the same fetcher as the development dashboard, with a longer polling interval.
        if manual or now>=state.merchant_snapshot['next']:
            changed=refresh_snapshot(state,'merchant_snapshot',cfg,owner,now,True)
            state.merchant_snapshot['next']=now+300
            if changed:
                st.rerun()
        info=state.merchant_snapshot
        if info['failed']:
            st.warning('Refresh failed. Showing previous data. Reconnect if the token expired.')
        st.caption(time.strftime('Last sync %b %d, %H:%M UTC',time.gmtime(info['success'])))
        if info['skipped']:
            st.warning(f"{info['skipped']} unmatched lines excluded.")
    update()
    content=state.merchant_snapshot['content']
    if st.checkbox('Replace my saved sales with this encrypted snapshot'):
        if st.button('Save private snapshot'):
            store.save_sales(owner,content)
            st.success('Saved. Disconnect to use the saved data.')
    return content
