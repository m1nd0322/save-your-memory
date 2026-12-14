import tempfile
import unittest
from pathlib import Path
import zipfile
from save_your_memory.context_bundle import *

class BundleTests(unittest.TestCase):
    def setUp(self):
        self.obj=envelope([dict(path='guide.md',content='한글',sha256=digest('한글'.encode()))])
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            for suffix in ('.json','.zip','.md'):
                p=Path(d)/('bundle'+suffix)
                write_new(p,self.obj)
                self.assertEqual(load(p),self.obj)
                with self.assertRaises((FileExistsError,ValueError)): write_new(p,self.obj)
    def test_tamper(self):
        self.obj['body']['records'][0]['content']='changed'
        with self.assertRaises(ValueError): validate(canonical(self.obj))
    def test_paths(self):
        for p in ('../x','/x','C:/x','a\\b','CON.txt','a/../b'):
            with self.subTest(p=p), self.assertRaises(ValueError): safe_path(p)
    def test_collision(self):
        r=self.obj['body']['records'][0]
        with self.assertRaises(ValueError): validate(canonical(envelope([r,dict(r,path='GUIDE.md')])))
    def test_zip_escape(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.zip'
            with zipfile.ZipFile(p,'w') as z: z.writestr('../escape','x')
            with self.assertRaises(ValueError): load(p)
    def test_absolute_body(self):
        r=dict(path='guide.md',content='C:\\private\\file',sha256=digest(b'C:\\private\\file'))
        with self.assertRaises(ValueError): validate(canonical(envelope([r])))

    def test_search(self):
        self.assertEqual(search(self.obj,'한글')[0]['path'],'guide.md')

    def test_dry_run(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'root'; root.mkdir()
            p=Path(d)/'in.json'; write_new(p,self.obj)
            out=Path(d)/'out.json'
            before=p.read_bytes()
            run(SimpleNamespace(action='import',file=p,output=out,dry_run=True),SimpleNamespace(root=root,home=Path(d)))
            self.assertFalse(out.exists())
            self.assertEqual(p.read_bytes(),before)

    def test_v5_readonly_and_conflicts(self):
        import sqlite3
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            home=Path(d); root=home/'root'; root.mkdir()
            db=home/'index.sqlite3'
            with sqlite3.connect(db) as conn:
                conn.executescript("""PRAGMA user_version=5;
                CREATE TABLE catalog_entries(id INTEGER, relative_path TEXT, kind TEXT, status TEXT);
                CREATE TABLE catalog_chunks(id INTEGER, entry_id INTEGER, chunk_index INTEGER, content TEXT);
                INSERT INTO catalog_entries VALUES(1,'guide.md','file','extracted');
                INSERT INTO catalog_chunks VALUES(1,1,0,'한글');""")
            conn.close()
            before=db.read_bytes()
            out=home/'export.zip'
            args=SimpleNamespace(action='export',file=out,path=['guide.md'],dry_run=True)
            settings=SimpleNamespace(root=root,home=home)
            run(args,settings)
            self.assertFalse(out.exists())
            args.dry_run=False
            run(args,settings)
            self.assertEqual(load(out),self.obj)
            with self.assertRaises(ValueError): check_conflicts(db,self.obj)
            child=dict(self.obj['body']['records'][0],path='guide.md/child.md')
            with self.assertRaises(ValueError): check_conflicts(db,envelope([child]))
            self.assertEqual(db.read_bytes(),before)
            self.assertEqual(list(root.iterdir()),[])

    def test_prefix_collision(self):
        r=self.obj['body']['records'][0]
        with self.assertRaises(ValueError):
            validate(canonical(envelope([r,dict(r,path='guide.md/child.md')])))

    def test_korean_spacing(self):
        for body, query in [('온도보정알고리즘','온도 보정 알고리즘'), ('온도 보정 알고리즘','온도보정알고리즘')]:
            obj=envelope([dict(path='guide.md',content=body,sha256=digest(body.encode()))])
            self.assertEqual(search(obj,query)[0]['path'],'guide.md')

    def test_empty_search(self):
        with self.assertRaises(ValueError): search(self.obj,' ')

    def test_windows_reserved_names(self):
        for path in ('CON .txt', 'COM¹.md', 'LPT9.txt', 'CONIN$', 'nul.md'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_path(path)
        self.assertEqual(safe_path('COM10.md'), 'com10.md')
