import streamlit as st
import time
from accounts import Store,PostgresStore,identify

def logout():
    st.session_state.clear()
    if st.user.get('is_logged_in',False): st.logout()

def gate():
    if not st.user.get('is_logged_in',False):
        if st.session_state.get('guest'):return None,None,None
        with st.container(horizontal_alignment='center'):
            with st.container(width=490,border=True):
                st.html('<div class="kicker">Stockarc / Hadi Labs</div>')
                st.title('Plan your next order')
                st.caption('Free sample dashboard · Private pilot by invitation')
                if st.button('Explore sample data',type='primary',width='stretch'):
                    st.session_state.guest=True
                    st.rerun()
                try:
                    ready=bool(st.secrets.get('pilot',{}).get('enabled',False) and 'auth' in st.secrets)
                except FileNotFoundError:
                    ready=False
                if st.button('Sign in with Google',width='stretch',disabled=not ready):
                    st.login()
                st.caption('Invited businesses only. Use simulated data during testing.' if ready else 'Private sign-in is not yet available. Explore the free demo using simulated data.')
                st.link_button('Request a free walkthrough','https://ayyanshafique2714895-lgtm.github.io/AI-Inventory-Forecasting-System/#request',width='stretch')
        st.stop()
    try:
        cfg=st.secrets['pilot']
        if not cfg.get('enabled',False):raise PermissionError
        owner=identify(st.user.to_dict(),cfg['invited'])
        if "database_url" in cfg:
            store=PostgresStore(cfg["database_url"],cfg["key"])
        else:
            store=Store(cfg["folder"],cfg["key"])
        record=store.workspace(owner)
    except PermissionError:
        st.warning('Sign-in expired or account not invited.')
        st.button('Sign out',on_click=logout)
        st.stop()
    except Exception:
        st.error('Workspace unavailable. Contact the pilot administrator.')
        st.button('Sign out',on_click=logout)
        st.stop()
    now=time.time()
    if now-st.session_state.get('activity',now)>1800:
        logout()
        st.stop()
    if st.session_state.get('identity')!=owner:
        st.session_state.clear()
        st.session_state.identity=owner
    st.session_state.activity=now
    if record is None:
        st.title('Create your pilot workspace')
        st.caption('One private workspace for this Google identity. Use simulated data only.')
        with st.form('create'):
            name=st.text_input('Business name',max_chars=90)
            if st.form_submit_button('Create free workspace'):
                try:store.register(owner,name)
                except ValueError:st.error('Enter a business name.')
                else:st.rerun()
        st.button('Sign out',on_click=logout)
        st.stop()
    return owner,record,store
