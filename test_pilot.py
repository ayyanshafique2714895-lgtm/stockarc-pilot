import unittest,tempfile,os,base64
from accounts import Store,identify
from planning import validated_csv
from cryptography.exceptions import InvalidTag
from pathlib import Path

class Pilot(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=temp.name
        self.key=base64.b64encode(os.urandom(32))
        self.store=Store(self.folder,self.key)
        self.claims=dict(iss='https://accounts.google.com',email='test@example.org',email_verified=True,sub='123',exp=9999999999)
        self.allow=['test@example.org']
        self.a=identify(self.claims,self.allow)
        self.b=identify(dict(self.claims,sub='456'),self.allow)
        self.store.register(self.a,'Business One')
        self.store.register(self.b,'Business Two')

    def test_identity(self):
        self.assertNotEqual(self.a,self.b)
        for change in [dict(email_verified=False),dict(email_verified='false'),dict(exp=1),dict(email='uninvited@example.org'),dict(iss='unknown'),dict(sub='')]:
            with self.assertRaises(PermissionError):identify(dict(self.claims,**change),self.allow)
        with self.assertRaises(PermissionError):identify(self.claims,[])

    def test_isolation_restart_and_removal(self):
        self.store.save_sales(self.a,b'private product')
        self.store.save_rules(self.a,(21,5,3))
        fresh=Store(self.folder,self.key)
        self.assertEqual(fresh.workspace(self.a)['sales'],b'private product')
        self.assertEqual(fresh.workspace(self.a)['lead'],21)
        self.assertEqual(fresh.workspace(self.b)['lead'],7)
        self.assertIsNone(fresh.workspace(self.b)['sales'])
        fresh.remove_sales(self.b)
        self.assertIsNotNone(fresh.workspace(self.a)['sales'])
        fresh.remove_sales(self.a)
        self.assertIsNone(fresh.workspace(self.a)['sales'])

    def test_encryption(self):
        self.store.save_sales(self.a,b'private product')
        disk=self.store.file.read_bytes()
        for item in [b'Business One',b'private product',b'test@example.org']:
            self.assertNotIn(item,disk)
        with self.assertRaises(InvalidTag):
            Store(self.folder,base64.b64encode(os.urandom(32))).read(self.a)
        with self.store.db() as c:
            c.execute("UPDATE records SET owner=? WHERE owner=? AND field='sales'",(self.b,self.a))
        with self.assertRaises(InvalidTag):self.store.workspace(self.b)

    def test_csv(self):
        header=b'Date,Product,Category,Units_Sold,Price,Stock_Level,Note\n'
        row=b'2025-01-01,Tee,Tops,2,5,15,not-retained\n'
        self.assertNotIn(b'not-retained',validated_csv(header+row))
        for data in [b'',header,header+row.replace(b',2,',b',-1,'),b'x'*5242881,b'\0']:
            with self.assertRaises(ValueError):validated_csv(data)

    def test_dashboard_with_mock_identity(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from unittest.mock import patch
        self.store.save_rules(self.a,(21,5,3))
        class MockUser(dict):
            def to_dict(self):return dict(self)
        mock=MockUser(self.claims,is_logged_in=True)
        with patch.object(st,'user',mock),patch.object(st,'secrets',{'pilot':dict(enabled=True,invited=self.allow,folder=self.folder,key=self.key)}):
            app=AppTest.from_file('app.py',default_timeout=30)
            app.run()
            assert not app.exception and app.metric,app.exception
            assert app.session_state.rules==(21,5,3)
            mock['sub']='456'
            app.run()
            assert app.session_state.rules==(7,3,14)
            mock['email_verified']=False
            app.run()
            assert not app.metric and app.warning

if __name__=='__main__':unittest.main(verbosity=2)
