import base64, os, tempfile, unittest
from unittest.mock import patch
import streamlit as st
from streamlit.testing.v1 import AppTest
from accounts import workspace_identity, Store
from merchants import connect, clear_connection, ImportIssue, SCOPES, DEV
from planning import validated_csv
from pathlib import Path

class User(dict):
    def to_dict(self):return dict(self)

class MerchantTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg=dict(enabled=True,invited=['admin@example.org'],key=base64.b64encode(os.urandom(32)),folder=temp.name)
        self.store=Store(temp.name,self.cfg['key'])
        self.a=User(iss='https://accounts.google.com',email='first@example.org',email_verified=True,sub='first',exp=9999999999,is_logged_in=True)
        self.b=User(self.a,email='second@example.org',sub='second')
        self.owner=workspace_identity(self.a,self.cfg)
        self.host='first.myshopify.com'
        self.token='test-token-only'*3
        self.data=validated_csv(Path('sales_data.csv').read_bytes())
    def test_signup_restrictions(self):
        for change in [dict(email_verified=False),dict(iss='other'),dict(exp=0)]:
            with self.assertRaises(PermissionError):workspace_identity(dict(self.a,**change),self.cfg)
        with self.assertRaises(PermissionError):workspace_identity(self.a,dict(self.cfg,open_signup=False))
        with self.assertRaises(PermissionError):workspace_identity(self.a,dict(self.cfg,enabled=False))
    def test_hosts(self):
        with patch('merchants.httpx.Client') as client:
            for host in [DEV,'localhost','example.org','a.myshopify.com/x','a.myshopify.com.example.org']:
                with self.assertRaises(ImportIssue):connect(self.owner,host,self.token)
            client.assert_not_called()
    def test_scope_and_domain(self):
        with patch('merchants.httpx.Client') as client,patch('merchants.fetch',return_value=(self.data,0)) as fetch:
            body=client.return_value.__enter__.return_value.post.return_value.json
            for scopes,domain in [(SCOPES|{'write_orders'},self.host),(SCOPES,'other.myshopify.com'),(SCOPES,self.host)]:
                body.return_value={'data':dict(shop=dict(myshopifyDomain=domain,currencyCode='USD'),currentAppInstallation=dict(accessScopes=[dict(handle=s) for s in scopes]))}
                if domain==self.host and scopes==SCOPES:
                    cfg,snapshot=connect(self.owner,self.host,self.token)
                    self.assertFalse(cfg['include_test'])
                    self.assertEqual(snapshot['content'],self.data)
                else:
                    with self.assertRaises(ImportIssue):connect(self.owner,self.host,self.token)
            fetch.assert_called_once()
    def test_signup_and_switch(self):
        import time
        secrets={'pilot':self.cfg,'shopify':dict(owner='different',shop=DEV)}
        with patch.object(st,'user',self.a),patch.object(st,'secrets',secrets):
            app=AppTest.from_file('app.py',default_timeout=30).run()
            app.text_input[0].set_value('First business')
            app.checkbox[0].check()
            next(b for b in app.button if b.label=='Create free workspace').click().run()
            self.assertEqual(self.store.workspace(self.owner)['business'],'First business')
            self.assertFalse(app.exception)
            with patch('merchants.connect',return_value=(dict(owner=self.owner,shop=self.host,token=self.token),dict(content=self.data,success=time.time(),next=time.time()+300,failed=False,skipped=0))):
                next(c for c in app.checkbox if 'authorized' in c.label).check()
                next(b for b in app.button if b.label=='Verify and connect').click().run()
                self.assertFalse(app.exception)
                self.assertTrue(any(b.label=='Disconnect Shopify' for b in app.button))
                app.sidebar.radio[0].set_value('Forecast').run()
                self.assertFalse(app.exception)
                self.assertTrue(app.metric)
                self.assertIsNone(self.store.workspace(self.owner)['sales'])
                self.a.update(self.b)
                app.run()
                self.assertFalse(app.exception)
                self.assertFalse(app.metric)
                self.assertNotIn('merchant_link',app.session_state)
                self.assertNotIn('merchant_snapshot',app.session_state)
                self.assertIsNone(self.store.workspace(workspace_identity(self.b,self.cfg)))
