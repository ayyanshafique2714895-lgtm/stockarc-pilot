"""One verified identity per pilot workspace, on a single persistent volume."""
import os, sqlite3, json, hashlib, time, base64
from contextlib import contextmanager
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def identify(claims, invited, now=None, *, open_signup=False):
    now=time.time() if now is None else now
    sub=claims.get('sub')
    email=claims.get('email')
    exp=claims.get('exp')
    if (claims.get('iss')!='https://accounts.google.com'
            or claims.get('email_verified') is not True
            or not isinstance(sub,str) or not sub.strip()
            or not isinstance(email,str) or not email.strip()
            or (not open_signup and email.strip().casefold() not in {s.strip().casefold() for s in invited})
            or type(exp) not in (float,int) or not exp>now):
        raise PermissionError('Invalid or expired invitation')
    return hashlib.sha256(('google:'+sub).encode()).hexdigest()

def workspace_identity(claims,cfg):
    if not cfg.get('enabled',False):
        raise PermissionError
    return identify(claims,cfg.get('invited',[]),open_signup=cfg.get('open_signup',True) is True)

class Store:
    def __init__(self,folder,key):
        path=Path(folder)
        if not path.is_absolute() or not path.is_dir() or path.stat().st_mode & 0o077:
            raise ValueError('Private storage unavailable')
        if path.resolve().is_relative_to(Path(__file__).resolve().parent):
            raise ValueError('Use a separate private volume')
        self.file=path/'stockarc.sqlite3'
        raw=base64.b64decode(key,validate=True)
        if len(raw)!=32: raise ValueError('Invalid key length')
        self.cipher=AESGCM(raw)
        with self.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS records(owner TEXT, field TEXT, value BLOB NOT NULL, PRIMARY KEY(owner,field))')

    @contextmanager
    def db(self):
        c=sqlite3.connect(self.file,timeout=5)
        try:
            with c: yield c
        finally: c.close()

    def put(self,owner,field,value):
        nonce=os.urandom(12)
        blob=nonce+self.cipher.encrypt(nonce,value,(owner+'/'+field).encode())
        with self.db() as c:
            c.execute('INSERT OR REPLACE INTO records VALUES(?,?,?)',(owner,field,blob))

    def read(self,owner):
        with self.db() as c:
            rows=c.execute('SELECT field,value FROM records WHERE owner=?',(owner,)).fetchall()
        return {k:self.cipher.decrypt(v[:12],v[12:],(owner+'/'+k).encode()) for k,v in rows}

    def workspace(self,owner):
        d=self.read(owner)
        if 'name' not in d:return None
        rules=json.loads(d.get('rules',b'[7,3,14]'))
        return dict(business=d['name'].decode(),sales=d.get('sales'),lead=rules[0],safety=rules[1],cycle=rules[2])

    def register(self,owner,name):
        name=name.strip()
        if not name or len(name)>90 or not name.isprintable():raise ValueError('Invalid name')
        if not self.workspace(owner):self.put(owner,'name',name.encode())

    def save_rules(self,owner,rules):
        self.put(owner,'rules',json.dumps(rules).encode())

    def save_sales(self,owner,data):
        self.put(owner,'sales',data)

    def remove_sales(self,owner):
        with self.db() as c:
            c.execute("DELETE FROM records WHERE owner=? AND field='sales'",(owner,))


class PostgresStore(Store):
    """Encrypted records for a dedicated PostgreSQL database."""
    def __init__(self,dsn,key):
        from psycopg.conninfo import conninfo_to_dict
        import certifi
        params=conninfo_to_dict(dsn)
        if not all(params.get(k) for k in ('host','dbname','user','password')):
            raise ValueError('Missing database configuration')
        self.params={k:params[k] for k in ('host','dbname','user','password','port') if k in params}
        self.params.update(sslmode='verify-full',sslrootcert=certifi.where(),connect_timeout=8,
                           options='-c statement_timeout=10000',prepare_threshold=None)
        raw=base64.b64decode(key,validate=True)
        if len(raw)!=32:raise ValueError('Invalid key length')
        self.cipher=AESGCM(raw)

    @contextmanager
    def db(self):
        import psycopg
        with psycopg.connect(**self.params) as c:
            yield c

    def put(self,owner,field,value):
        nonce=os.urandom(12)
        blob=nonce+self.cipher.encrypt(nonce,value,(owner+'/'+field).encode())
        with self.db() as c:
            c.execute('''INSERT INTO public.stockarc_records(owner,field,value) VALUES (%s,%s,%s)
                         ON CONFLICT(owner,field) DO UPDATE SET value=EXCLUDED.value''',(owner,field,blob))

    def read(self,owner):
        with self.db() as c:
            rows=c.execute('SELECT field,value FROM public.stockarc_records WHERE owner=%s',(owner,)).fetchall()
        return {k:self.cipher.decrypt(v[:12],v[12:],(owner+'/'+k).encode()) for k,v in rows}

    def remove_sales(self,owner):
        with self.db() as c:
            c.execute("DELETE FROM public.stockarc_records WHERE owner=%s AND field='sales'",(owner,))
