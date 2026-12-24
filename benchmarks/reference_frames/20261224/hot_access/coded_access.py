"""Additional compact encoding control; same frozen database and query outputs.
Does not use textual Graph objects to hold common source IDs: dense integer code
directly maps to immutable row position. This is a new isolated implementation.
"""
import benchmark as B
import sys,json,time,statistics,resource,gc,os
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from types import MappingProxyType
def build_compact(mode):
    c=B.connect()
    try:
        rs=c.execute('SELECT '+(B.COLS if mode=='coded_hot' else 'id,domain,typ,site')+' FROM knowledge ORDER BY id').fetchall()
    finally:c.close()
    posts=defaultdict(int)
    for row in rs:
        i,d,typ,site=row[:4]
        for key in [('domain',d),('typ',typ),('site',site)]:posts[key]|=1<<i
    universe=(1<<B.N)-1
    records=tuple(rs) if mode=='coded_hot' else None
    return MappingProxyType(dict(posts)),universe,records

def locate_codes(posts,universe,q):
    B.validate_scope(q)
    mask=universe
    for axis in ('domain','typ','site'):
        if q[axis] is None:continue
        m=0
        for val in q[axis]:m|=posts[axis,val]
        mask&=m
    ids=[]
    for byte_i,byte in enumerate(mask.to_bytes((mask.bit_length()+7)//8,'little')):
        while byte:
            low=byte&-byte;ids.append(8*byte_i+low.bit_length()-1);byte^=low
    return ids

def run(mode):
    gc.collect();before=B.rss();t=time.perf_counter()
    posts,universe,records=build_compact(mode)
    gc.collect();startup=B.ms(t);resident=B.rss()
    def execute(q):
        t=time.perf_counter();ids=locate_codes(posts,universe,q)
        rows=[records[i] for i in ids] if records is not None else B.fetch_codes(ids)
        return {'id':q['id'],'class':q['class_'],'count':len(rows),'digest':B.digest(rows),'ms':B.ms(t)}
    qs=json.loads((B.ROOT/'queries.json').read_text());t=time.perf_counter()
    with ThreadPoolExecutor(max_workers=int(os.environ.get('BENCH_WORKERS','8'))) as pool:result=list(pool.map(execute,qs))
    batch=B.ms(t);n=[r['ms'] for r in result if r['class']=='narrow'];b=[r['ms'] for r in result if r['class']=='broad']
    # Page-cache prep done by outer invocation as in four-way experiment.
    print(B.j({'mode':mode,'startup_ms':startup,'base_rss_mib':before,'resident_after_start_mib':resident,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'batch_ms':batch,'narrow_p50_ms':statistics.median(n),'narrow_p95_ms':B.pct(n,.95),'broad_p50_ms':statistics.median(b),'broad_p95_ms':B.pct(b,.95),'requests':result}))
if __name__=='__main__':run(sys.argv[1])
