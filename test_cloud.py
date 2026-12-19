import unittest, sqlite3, os, base64
from contextlib import contextmanager
from accounts import PostgresStore
from cryptography.exceptions import InvalidTag

class AdapterTest(unittest.TestCase):
    def test_encrypted_adapter(self):
        key=base64.b64encode(os.urandom(32))
        store=PostgresStore('postgresql://test:test@example.invalid/test?sslmode=disable',key)
        self.assertEqual(store.params['sslmode'],'verify-full')
        c=sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.execute('CREATE TABLE stockarc_records(owner text,field text,value blob, PRIMARY KEY(owner,field))')
        class FakeConnection:
            def execute(self,query,args):
                return c.execute(query.replace('public.','').replace('%s','?'),args)
        @contextmanager
        def mockdb():
            with c:yield FakeConnection()
        store.db=mockdb
        a,b='a'*64,'b'*64
        store.register(a,'First')
        store.register(b,'Second')
        store.save_rules(a,(3,5,7))
        store.save_sales(a,b'example')
        store.save_sales(a,b'revised')
        self.assertEqual(store.workspace(a)['sales'],b'revised')
        self.assertEqual(store.workspace(b)['lead'],7)
        self.assertIsNone(store.workspace(b)['sales'])
        store.remove_sales(b)
        self.assertEqual(store.workspace(a)['sales'],b'revised')
        c.execute("UPDATE stockarc_records SET owner=? WHERE field='sales'",(b,))
        with self.assertRaises(InvalidTag):store.read(b)
        store.remove_sales(b)
        self.assertIsNone(store.workspace(b)['sales'])

if __name__=='__main__':unittest.main()
