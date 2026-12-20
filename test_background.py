import os,base64,json,unittest
from unittest.mock import patch
from cryptography.exceptions import InvalidTag
import background_sync as bg

class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.cfg=dict(owner='A',snapshot_key=base64.b64encode(os.urandom(32)).decode(),dsn='mock')

    def test_encrypted_and_isolated(self):
        blob=bg.seal(self.cfg,b'private test records',0,123)
        self.assertNotIn(b'private test records',blob)
        self.assertEqual(bg.unseal(self.cfg,blob)['content'],b'private test records')
        with self.assertRaises(InvalidTag):
            bg.unseal(dict(self.cfg,owner='B'),blob)

    def test_failed_sync_preserves_data(self):
        with patch.dict(os.environ,STOCKARC_SYNC=json.dumps(self.cfg)), patch.object(bg,'fetch',side_effect=ValueError), patch.object(bg.psycopg,'connect') as db:
            self.assertEqual(bg.run(),1)
            db.assert_not_called()

    def test_worker(self):
        with patch.dict(os.environ,STOCKARC_SYNC=json.dumps(self.cfg)), patch.object(bg,'fetch',return_value=(b'example',0)), patch.object(bg.psycopg,'connect') as db:
            self.assertEqual(bg.run(),0)
            conn=db.return_value.__enter__.return_value
            blob=conn.execute.call_args.args[1][0]
            self.assertEqual(bg.unseal(self.cfg,blob)['content'],b'example')
