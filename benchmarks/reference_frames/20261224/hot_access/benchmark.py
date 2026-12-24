"""Equivalent access paths on one frozen knowledge catalog.
Actual upstream Graph/BitmapGraph or SQLite: no model/production access claim.
"""
import sys,pathlib,sqlite3,json,time,subprocess,statistics,math,hashlib,random,resource,gc,os
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(pathlib.Path(__file__).parent/'repo'/'prototype'))
from graph_query import Graph
ROOT=pathlib.Path(__file__).parent
DB=ROOT/'knowledge.sqlite3'
N=54000;D=300
COLS='id,domain,typ,site,evidence,rule,revision,action,payload'
def j(x):return json.dumps(x,separators=(',',':'),ensure_ascii=True)
def digest(rows):return hashlib.sha256(j(rows).encode()).hexdigest()
def ms(t):return (time.perf_counter()-t)*1000
def connect():return sqlite3.connect(f'file:{DB}?mode=ro',uri=True)
def generate():
    rows=[]
    for d in range(D):
        for typ in ('A','B','C'):
            for site in ('E','W','N','S'):
                for evidence in ('yes','no','unknown'):
                    for rep in range(5):
                        i=len(rows)
                        rule=f'override:{d}' if site=='E' else (f'special:{d}' if typ=='A' else f'base:{d}')
                        action='WAIT' if evidence=='unknown' else ('HOLD' if site=='E' else ('CONFIRMABLE' if typ=='A' else 'REVIEW'))
                        p=f'Original synthetic text record {i:05d}, domain {d}, evidence {evidence}, role {typ}, location {site}; preserve source bytes.'
                        rows.append((i,d,typ,site,evidence,rule,1,action,p))
    assert len(rows)==N
    return rows
def create_db(rows):
    if DB.exists():raise RuntimeError('fresh benchmark path only')
    c=sqlite3.connect(DB);c.execute('CREATE TABLE knowledge(id INTEGER PRIMARY KEY,domain INTEGER,typ TEXT,site TEXT,evidence TEXT,rule TEXT,revision INTEGER,action TEXT,payload TEXT)')
    c.executemany('INSERT INTO knowledge VALUES(?,?,?,?,?,?,?,?,?)',rows)
    c.execute('CREATE INDEX idx_domain_type_site ON knowledge(domain,typ,site,id)')
    c.execute('CREATE INDEX idx_type_site ON knowledge(typ,site,id)')
    c.execute('ANALYZE');c.commit();c.close()
def inputs():
    rng=random.Random(20261224);reqs=[]
    for i in range(24):
        d=rng.randrange(D); kinds=['A','B','C'];sites=['E','W','N','S']
        reqs.append(dict(id=f'q{i:02}',class_='narrow',domain=[d],typ=[kinds[i%3]] if i%3!=2 else None,site=[sites[i%4]] if i%3==0 else None))
    for i in range(4):
        reqs.append(dict(id=f'q{24+i:02}',class_='broad',domain=sorted(rng.sample(range(D),30)),typ=None,site=None))
    for i in range(2):
        reqs.append(dict(id=f'q{28+i:02}',class_='broad',domain=None,typ=[['A','B','C'][i]],site=None))
    for i in range(2):
        reqs.append(dict(id=f'q{30+i:02}',class_='broad',domain=None,typ=None,site=None))
    rng.shuffle(reqs);return reqs
def oracle(rows,q):
    return [r for r in rows if all(q[k] is None or r[i] in q[k] for i,k in [(1,'domain'),(2,'typ'),(3,'site')])]
def graph_load(payload):
    c=connect()
    try:
        rs=c.execute('SELECT '+(COLS if payload else 'id,domain,typ,site')+' FROM knowledge ORDER BY id').fetchall()
    finally:c.close()
    objects={}
    for row in rs:
        i,d,t,s=row[:4];k=f'k:{i:06}'
        objects[k]={'kind':'source','aliases':[f'domain:{d}',f'typ:{t}',f'site:{s}']}
        if payload:objects[k]['row']=row
    g=Graph({'release':'frozen-v1','objects':objects,'edges':[]})
    _=g.bitmap
    return g
class UnknownScope(ValueError):
    """An unknown or malformed symbol is not an empty registered set."""
VOCABULARY={'domain':frozenset(range(D)),'typ':frozenset(('A','B','C')),'site':frozenset(('E','W','N','S'))}
def validate_scope(q):
    for axis,allowed in VOCABULARY.items():
        if axis not in q:raise UnknownScope('missing scope axis')
        vals=q[axis]
        if vals is None:continue
        if not isinstance(vals,(list,tuple)):raise UnknownScope('malformed scope axis')
        for v in vals:
            if (type(v) is not (int if axis=='domain' else str)) or v not in allowed:
                raise UnknownScope('unregistered scope value')

def locate(g,q):
    validate_scope(q)
    idx=g.bitmap;m=idx.postings['kind','source']
    for axis in ('domain','typ','site'):
        if q[axis] is None:continue
        x=0
        for v in q[axis]:x|=idx.postings['alias','source',f'{axis}:{v}']
        m&=x
    return idx.decode(m)
def sql(q):
    validate_scope(q)
    if any(q[k]==[] or q[k]==() for k in VOCABULARY):return []
    where=[];args=[]
    for k in ('domain','typ','site'):
        if q[k] is not None:
            where.append(k+' IN ('+','.join('?' for _ in q[k])+')');args.extend(q[k])
    c=connect()
    try:return c.execute('SELECT '+COLS+' FROM knowledge'+(' WHERE '+' AND '.join(where) if where else '')+' ORDER BY id',args).fetchall()
    finally:c.close()
def fetch_codes(ids):
    if not ids:return []
    c=connect()
    try:
        out=[]
        for i in range(0,len(ids),900):
            vals=ids[i:i+900]
            out.extend(c.execute('SELECT '+COLS+' FROM knowledge WHERE id IN ('+','.join('?' for _ in vals)+') ORDER BY id',vals).fetchall())
        return out
    finally:c.close()
def rss():
    return int(next(line.split()[1] for line in open('/proc/self/status') if line.startswith('VmRSS:')))/1024
def pct(xs,p):return sorted(xs)[max(0,math.ceil(len(xs)*p)-1)]
def worker(mode):
    gc.collect();before=rss();t=time.perf_counter()
    shared=graph_load(mode=='hot') if mode in ('hot','hybrid') else None
    start_ms=ms(t);gc.collect();resident=rss()
    def execute(q):
        t=time.perf_counter()
        if mode=='sql':rows=sql(q)
        else:
            g=graph_load(True) if mode=='repeat' else shared
            ids=locate(g,q)
            if mode=='hybrid':rows=fetch_codes([int(k[2:]) for k in ids])
            else:rows=[g.node(k)['row'] for k in ids]
        count=len(rows);h=digest(rows)
        return {'id':q['id'],'class':q['class_'],'count':count,'digest':h,'ms':ms(t)}
    # Same request order, same 8 workers, exact output serialization.
    # No extra case included in measured data.
    qs=json.loads((ROOT/'queries.json').read_text())
    t=time.perf_counter()
    with ThreadPoolExecutor(max_workers=int(os.environ.get('BENCH_WORKERS','8'))) as pool:
        result=list(pool.map(execute,qs))
    batch=ms(t)
    narrow=[r['ms'] for r in result if r['class']=='narrow']
    broad=[r['ms'] for r in result if r['class']=='broad']
    print(j({'mode':mode,'startup_ms':start_ms,'base_rss_mib':before,'resident_after_start_mib':resident,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'batch_ms':batch,'narrow_p50_ms':statistics.median(narrow),'narrow_p95_ms':pct(narrow,.95),'broad_p50_ms':statistics.median(broad),'broad_p95_ms':pct(broad,.95),'requests':result}))
def main():
    rows=generate();create_db(rows);qs=inputs();(ROOT/'queries.json').write_text(j(qs))
    expected={q['id']:(len(selected),digest(selected)) for q in qs for selected in [oracle(rows,q)]}
    results=[]
    for mode in ('repeat','hot','sql','hybrid'):
        # Warm OS file pages consistently; repeat still constructs a new
        # application index for each request. No disk-cache flushing claim.
        with open(DB,'rb') as f:
            while f.read(1024*1024):pass
        p=subprocess.run([sys.executable,__file__,'worker',mode],capture_output=True,text=True,timeout=900)
        assert p.returncode==0,(mode,p.returncode,p.stderr)
        r=json.loads(p.stdout);r['correct']=sum((x['count'],x['digest'])==expected[x['id']] for x in r['requests'])
        assert r['correct']==len(qs)
        results.append(r);print(j({k:v for k,v in r.items() if k!='requests'}),flush=True)
    (ROOT/'warm_results.json').write_text(json.dumps({'sources':N,'domains':D,'queries':len(qs),'workers':8,'db_bytes':DB.stat().st_size,'results':results,'expected':expected},indent=2))
if __name__=='__main__':
    if len(sys.argv)>1:worker(sys.argv[2])
    else:main()
