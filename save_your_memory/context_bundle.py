"""Offline, explicitly scoped context exchange; never opens Catalog for writing."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import unicodedata
import zipfile
import tempfile
import base64
from contextlib import closing

LIMIT = 32 * 1024 * 1024
VERSION = 1
ABS = re.compile(r'(?i)(?:file://|[a-z]:[\\/]|\\\\|(?<![\w:/])/(?!/)[^\s])')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')


def safe_path(value):
    require(isinstance(value, str) and 0 < len(value) <= 1024, 'Invalid path')
    for part in value.split('/'):
        require(part not in ('', '.', '..') and not part.endswith((' ', '.'))
                and not re.fullmatch(r"(?i:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])", part.split(".", 1)[0].rstrip(" "))
                and not re.search(r'[\\:*?"<>|\x00-\x1f]', part), 'Unsafe path')
    return unicodedata.normalize('NFC', value).casefold()


def no_links(path):
    for p in (path, *path.parents):
        try:
            s = p.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s, 'st_file_attributes', 0) & 1024, 'Linked path refused')


def read_db(path):
    no_links(path.absolute())
    return sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)


def collect(db, paths):
    records = []
    with closing(read_db(db)) as conn:
        conn.execute('BEGIN')
        require(conn.execute('PRAGMA user_version').fetchone()[0] == 5, 'Expected schema 5')
        for path in paths:
            safe_path(path)
            row = conn.execute("SELECT id FROM catalog_entries WHERE relative_path=? AND kind='file' AND status='extracted'", (path,)).fetchone()
            require(row is not None, 'Selected extracted record not found')
            content = ''.join(r[0] for r in conn.execute('SELECT content FROM catalog_chunks WHERE entry_id=? ORDER BY chunk_index,id', row))
            require(not ABS.search(content), 'Possible absolute path in body; review before export')
            records.append(dict(path=path, content=content, sha256=digest(content.encode('utf-8'))))
    return envelope(records)


def envelope(records):
    body = dict(version=VERSION, records=records)
    return dict(body=body, sha256=digest(canonical(body)))


def unique(pairs):
    result = {}
    for k,v in pairs:
        require(k not in result, 'Duplicate JSON key')
        result[k]=v
    return result


def validate(raw):
    require(len(raw)<=LIMIT, 'Bundle too large')
    obj=json.loads(raw, object_pairs_hook=unique)
    require(isinstance(obj,dict) and set(obj)=={'body','sha256'}, 'Invalid envelope')
    body=obj['body']
    require(isinstance(body,dict) and set(body)=={'version','records'} and type(body['version']) is int and body['version']==VERSION, 'Unsupported format')
    require(obj['sha256']==digest(canonical(body)), 'Manifest checksum mismatch')
    require(isinstance(body['records'],list) and 0<len(body['records'])<=10000, 'Invalid records')
    seen=set()
    for r in body['records']:
        require(isinstance(r,dict) and set(r)=={'path','content','sha256'}, 'Invalid record')
        key=safe_path(r['path'])
        require(not any(key == old or key.startswith(old + '/') or old.startswith(key + '/') for old in seen), 'Path collision')
        seen.add(key)
        require(isinstance(r['content'],str) and not ABS.search(r['content']), 'Unsafe content')
        require(r['sha256']==digest(r['content'].encode('utf-8')), 'Content checksum mismatch')
    return obj


def markdown(obj):
    return '# Context Bundle v1\n\n<!-- bundle-json: '+base64.b64encode(canonical(obj)).decode('ascii')+' -->\n\n' + '\n\n'.join('## '+r['path']+'\n\n'+r['content'] for r in obj['body']['records'])


def load(path):
    no_links(path.absolute())
    require(path.stat().st_size<=LIMIT, 'Bundle too large')
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as z:
            infos=z.infolist()
            require(len(infos)==2 and {i.filename for i in infos}=={'manifest.json','context.md'}, 'Unexpected ZIP members')
            require(sum(i.file_size for i in infos)<=LIMIT, 'ZIP too large')
            for i in infos:
                require(i.orig_filename==i.filename and not i.is_dir() and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG) and not i.flag_bits&1, 'Unsafe ZIP member')
            obj=validate(z.read('manifest.json'))
            require(z.read('context.md')==markdown(obj).encode('utf-8'), 'Markdown mismatch')
            return obj
    if path.suffix.lower()=='.md':
        raw=path.read_bytes()
        match=re.match(rb'# Context Bundle v1\n\n<!-- bundle-json: ([A-Za-z0-9+/=]+) -->\n\n',raw)
        require(match is not None, 'Missing Markdown envelope')
        obj=validate(base64.b64decode(match[1],validate=True))
        require(raw==markdown(obj).encode('utf-8'), 'Markdown mismatch')
        return obj
    require(path.suffix.lower()=='.json', 'Expected JSON, Markdown or ZIP')
    return validate(path.read_bytes())


def prepare(path,obj):
    no_links(path.absolute())
    raw=canonical(obj)
    validate(raw)
    md=markdown(obj).encode('utf-8')
    require(len(raw)+len(md)<=LIMIT, 'Bundle too large')
    require(path.suffix.lower() in ('.json','.zip','.md'), 'Unsupported output')
    require(path.parent.is_dir(), 'Destination parent missing')
    require(not os.path.lexists(path), 'Output already exists')
    return raw,md


def write_new(path,obj):
    raw,md=prepare(path,obj)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.bundle-')
    try:
        with os.fdopen(fd,'wb') as f:
            if path.suffix.lower()=='.zip':
                with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
                    z.writestr('manifest.json',raw)
                    z.writestr('context.md',md)
            else:
                f.write(md if path.suffix.lower()=='.md' else raw)
            f.flush()
            os.fsync(f.fileno())
        os.link(name,path)
    finally:
        os.unlink(name)


_CJK = re.compile(r"[\u1100-\u11ff\u3130-\u318f\ua960-\ua97f\uac00-\ud7a3\u2e80-\u9fff\uf900-\ufaff]+")


def _grams(text):
    return " ".join(run[i:i+2] for run in _CJK.findall(text) for i in range(len(run)-1))


def search(obj, question):
    require(bool(question.strip()), 'Empty search question')
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.execute('CREATE VIRTUAL TABLE docs USING fts5(path, content, ngrams)')
        conn.executemany('INSERT INTO docs VALUES (?,?,?)', (
            (r['path'], r['content'], _grams(r['path'])+' '+_grams(r['content']))
            for r in obj['body']['records']))
        sql = "SELECT path,snippet(docs,1,'[',']','...',24) FROM docs WHERE docs MATCH ? ORDER BY bm25(docs,8,4,2) LIMIT 20"
        phrase = '"'+question.replace('"','""')+'"'
        rows = conn.execute(sql, (phrase,)).fetchall()
        if not rows:
            grams = [run[i:i+2] for run in _CJK.findall(question) for i in range(0,len(run)-1,2)]
            if grams:
                rows = conn.execute(sql, (' AND '.join('ngrams:"'+g+'"' for g in grams),)).fetchall()
        return [dict(path=p, excerpt=e) for p,e in rows]


def check_conflicts(db,obj):
    if not db.exists():
        return
    incoming={safe_path(r['path']) for r in obj['body']['records']}
    with closing(read_db(db)) as conn:
        require(conn.execute('PRAGMA user_version').fetchone()[0]==5,'Expected schema 5')
        for path, kind in conn.execute('SELECT relative_path, kind FROM catalog_entries'):
            key = unicodedata.normalize('NFC', path).casefold()
            require(not any(key == item or key.startswith(item + '/') or (kind == 'file' and item.startswith(key + '/')) for item in incoming), 'Local catalog path collision')


def outside(path,root):
    no_links(path.absolute())
    require(not path.resolve().is_relative_to(root.resolve()), 'Output inside source root refused')


def run(args,settings):
    if args.action=='validate':
        obj=load(args.file)
    elif args.action=='search':
        return dict(command='bundle',action='search',results=search(load(args.file),args.question))
    elif args.action=='export':
        obj=collect(settings.home/'index.sqlite3',args.path)
        outside(args.file,settings.root)
        prepare(args.file,obj)
        if not args.dry_run:
            write_new(args.file,obj)
    else:
        obj=load(args.file)
        outside(args.output,settings.root)
        require(args.output.suffix.lower()=='.json', 'Import destination must be JSON')
        check_conflicts(settings.home/'index.sqlite3',obj)
        prepare(args.output,obj)
        if not args.dry_run:
            write_new(args.output,obj)
    return dict(command='bundle',action=args.action,ok=True,records=len(obj['body']['records']),sha256=obj['sha256'],dry_run=getattr(args,'dry_run',False))


def add_parser(subparsers):
    p=subparsers.add_parser('bundle',help='Exchange selected context offline')
    actions=p.add_subparsers(dest='action',required=True)
    for action in ('export','import','validate','search'):
        a=actions.add_parser(action)
        a.add_argument('file',type=Path)
        a.add_argument('--json',action='store_true',dest='as_json')
        if action in ('export','import'):
            a.add_argument('--dry-run',action='store_true')
        if action=='search':
            a.add_argument('question')
        if action=='export':
            a.add_argument('--path',action='append',required=True)
        if action=='import':
            a.add_argument('--output',type=Path,required=True)
