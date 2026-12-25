"""Independent synthetic multi-table composition policy vs per-path registration.
Explicitly published generalized rule, independently registered pair edges and scoped exceptions.
No arbitrary relation synthesis, no external products/LLM/real business data.
"""
from dataclasses import dataclass,replace
from collections import Counter
from pathlib import Path
import sqlite3,json,time,random,platform,argparse

A,B,C=4,6,20
POLICY=json.loads(Path(__file__).with_name('policy.json').read_text())
@dataclass(frozen=True)
class Edge:
    left:tuple;right:tuple;kind:str;scope:str
    cardinality:str;key_binding:str;active:bool=True;revision:int=1

def ab(d,a,b):
    return Edge((d,'a',a),(d,'b',b),'invoice_to_evidence','statistics','one_to_many','a_slot_and_id')
def bc(d,b,c):
    scope='audit' if (d+b+c)%5==0 else 'statistics'
    return Edge((d,'b',b),(d,'c',c),'evidence_to_event',scope,'one_to_many','b_slot_and_id')

def tb(d,kind,k):return f'd{d:04d}_{kind}{k:02d}'
def path_candidates(n):
    return [(d,a,b,c) for d in range(n) for a in range(A) for b in range(B) for c in range(C)]

def create_db(n):
    db=sqlite3.connect(':memory:',cached_statements=0);data=[];rows=0
    for d in range(n):
        aa=[];bb=[];cc=[]
        for a in range(A):
            t=tb(d,'a',a)
            db.execute(f'CREATE TABLE {t}(id INTEGER PRIMARY KEY,amount INTEGER,active INTEGER,refund INTEGER)')
            ar=[(j,100+13*j+7*a+d%53,int(j%4!=0),int(j%5==0)) for j in range(1,7)]
            db.executemany(f'INSERT INTO {t} VALUES (?,?,?,?)',ar);aa.append(ar);rows+=len(ar)
        for b in range(B):
            t=tb(d,'b',b)
            db.execute(f'CREATE TABLE {t}(id INTEGER PRIMARY KEY,a_slot INTEGER,a_id INTEGER,valid INTEGER)')
            br=[(a*12+(j-1)*2+k+1,a,j,int((d+b+j+k)%5!=0)) for a in range(A) for j in range(1,7) for k in range(2)]
            db.executemany(f'INSERT INTO {t} VALUES (?,?,?,?)',br);bb.append(br);rows+=len(br)
        for c in range(C):
            t=tb(d,'c',c)
            db.execute(f'CREATE TABLE {t}(id INTEGER PRIMARY KEY,b_slot INTEGER,b_id INTEGER,valid INTEGER)')
            cr=[];ident=0
            for b in range(B):
                for j in range(1,A*12+1):
                    # 0,1,2 records per B id. Duplicate valid evidence intentionally included.
                    for k in range((j+c+b+d)%3):
                        ident+=1;cr.append((ident,b,j,int((d+c+j+k)%7!=0)))
            db.executemany(f'INSERT INTO {t} VALUES (?,?,?,?)',cr)
            db.execute(f'CREATE INDEX x_{t} ON {t}(b_slot,b_id,valid)')
            cc.append(cr);rows+=len(cr)
        data.append((aa,bb,cc))
    db.commit();db.execute('PRAGMA query_only=ON');return db,data,rows

def structural_rule(path,edges_a,edges_b,deny,policy=POLICY):
    d,a,b,c=path
    first=edges_a.get((d,a,b));second=edges_b.get((d,b,c))
    if not first or not second or not (first.active and second.active):return 'UNREGISTERED_EDGE'
    if not policy or not policy['active']:return 'UNREGISTERED_COMPOSITION'
    if (policy['metric'],policy['scope'],policy['max_hops'],policy['composition'],policy['root_grain'])!=('invoice_amount','statistics',2,'nested_exists','invoice_id'):
        return 'UNSUPPORTED_POLICY'
    if (first.left,first.right,second.left,second.right)!=((d,'a',a),(d,'b',b),(d,'b',b),(d,'c',c)):return 'DISCONNECTED_PATH'
    if [first.kind,second.kind]!=policy['edge_types'] or [first.cardinality,second.cardinality]!=policy['cardinalities'] or [first.key_binding,second.key_binding]!=policy['key_bindings']:return 'UNSUPPORTED_EDGE_USE'
    if first.scope!=policy['scope'] or second.scope!=policy['scope']:return 'SCOPE_MISMATCH'
    if path in deny:return 'EXPLICIT_CHAIN_PROHIBITION'
    if policy['mandatory_root']!=['active=1','refund=0'] or policy['mandatory_child']!=['b.valid=1','c.valid=1']:
        return 'UNSUPPORTED_POLICY'
    return 'READY'

def expected_disposition(path,changed=set()):
    # Independently specified business fixture, not derived from structural_rule.
    d,a,b,c=path
    if (d,b,c) in changed or (d+b+c)%5==0:return 'SCOPE_MISMATCH'
    if (d+3*a+b+c)%17==0:return 'EXPLICIT_CHAIN_PROHIBITION'
    return 'READY'

def oracle(path,data):
    d,a,b,c=path;aa,bb,cc=data[d]
    eligible_c={bid for _,bs,bid,v in cc[c] if bs==b and v==1}
    eligible_a={aid for bid,aslot,aid,v in bb[b] if aslot==a and v==1 and bid in eligible_c}
    return sum(amount for aid,amount,active,refund in aa[a] if active and not refund and aid in eligible_a)

def compile_safe(p):
    d,a,b,c=p
    return (f'SELECT COALESCE(SUM(a.amount),0) FROM {tb(d,"a",a)} a WHERE a.active=1 AND a.refund=0 '
            f'AND EXISTS (SELECT 1 FROM {tb(d,"b",b)} b WHERE b.a_slot=? AND b.a_id=a.id AND b.valid=1 '
            f'AND EXISTS (SELECT 1 FROM {tb(d,"c",c)} c WHERE c.b_slot=? AND c.b_id=b.id AND c.valid=1))'),(a,b)

def compile_raw(p):
    d,a,b,c=p
    return (f'SELECT COALESCE(SUM(a.amount),0) FROM {tb(d,"a",a)} a JOIN {tb(d,"b",b)} b '
            f'ON b.a_slot=? AND b.a_id=a.id AND b.valid=1 JOIN {tb(d,"c",c)} c '
            f'ON c.b_slot=? AND c.b_id=b.id AND c.valid=1 WHERE a.active=1 AND a.refund=0'),(a,b)

def main(n):
    t=time.perf_counter();db,data,row_count=create_db(n);setup_s=time.perf_counter()-t
    paths=path_candidates(n);rng=random.Random(20261225);rng.shuffle(paths)
    edges_a={(d,a,b):ab(d,a,b) for d in range(n) for a in range(A) for b in range(B)}
    edges_b={(d,b,c):bc(d,b,c) for d in range(n) for b in range(B) for c in range(C)}
    # Explicit chain-level prohibition registrations needed only for applicable exceptions.
    deny={p for p in paths if (p[0]+p[2]+p[3])%5!=0 and (p[0]+3*p[1]+p[2]+p[3])%17==0}
    # Independent per-path whitelist reference: enumerated from separately specified
    # fixture oracle, not by calling the generalized composition policy.
    flat={p for p in paths if expected_disposition(p)=='READY'}
    counts=Counter();sql_calls=0;wrong=0;examples={}
    for p in paths:
        got=structural_rule(p,edges_a,edges_b,deny);want=expected_disposition(p)
        assert got==want and (got=='READY')==(p in flat),(p,got,want)
        counts[got]+=1
        if got=='READY':
            sql,params=compile_safe(p);actual=db.execute(sql,params).fetchone()[0];sql_calls+=1
            expected=oracle(p,data);assert actual==expected,(p,actual,expected)
            if 'legal' not in examples:examples['legal']={'path':p,'amount':actual,'sql':sql,'params':params}
        elif got not in examples:
            examples[got]={'path':p,'first_edge':repr(edges_a[p[:3]]),'second_edge':repr(edges_b[(p[0],p[2],p[3])])}
    # Independently exercise EVERY individually registered edge in its own named scope.
    pair=Counter()
    for (d,a,b),edge in edges_a.items():
        ar,br,_=data[d];valid_a={j for j,_,act,ref in ar[a] if act and not ref}
        eligible={aid for _,aslot,aid,v in br[b] if aslot==a and v and aid in valid_a}
        sql=f'SELECT COUNT(DISTINCT a.id) FROM {tb(d,"a",a)} a JOIN {tb(d,"b",b)} b ON b.a_slot=? AND b.a_id=a.id AND b.valid=1 WHERE a.active=1 AND a.refund=0'
        got=db.execute(sql,(a,)).fetchone()[0];assert got==len(eligible)
        pair['ab_requests']+=1;pair['ab_matches']+=1
    for (d,b,c),edge in edges_b.items():
        _,br,cr=data[d];valid_b={bid for bid,_,_,v in br[b] if v}
        eligible={bid for _,bs,bid,v in cr[c] if bs==b and v and bid in valid_b}
        # This is valid for the edge's OWN registered scope; not automatically eligible for root statistics.
        sql=f'SELECT COUNT(DISTINCT b.id) FROM {tb(d,"b",b)} b JOIN {tb(d,"c",c)} c ON c.b_slot=? AND c.b_id=b.id AND c.valid=1 WHERE b.valid=1'
        got=db.execute(sql,(b,)).fetchone()[0];assert got==len(eligible)
        pair['bc_'+edge.scope+'_requests']+=1;pair['bc_'+edge.scope+'_matches']+=1
    # No registered composition policy: still legal pair edges, no authorization to compose.
    no_policy=0
    for p in paths:
        no_policy+=structural_rule(p,edges_a,edges_b,deny,None)=='UNREGISTERED_COMPOSITION'
    assert no_policy==len(paths)
    # Counterfactual raw join on legal paths; standalone synthetic control.
    raw=Counter();raw_sample=None
    for p in flat:
        sql,params=compile_raw(p);actual=db.execute(sql,params).fetchone()[0];want=oracle(p,data)
        raw['attempts']+=1;raw['different_result']+=actual!=want
        if actual!=want and raw_sample is None:raw_sample={'path':p,'raw':actual,'correct':want,'sql':sql,'params':params}
    # Local edge revision: one statistics edge per domain changes scope to audit.
    # Maintain enumerated reference via explicit per-path removals; generalized
    # policy needs only update registered edge, retaining same policy and exceptions.
    changed=set()
    for d in range(n):
        b,c=next((b,c) for b in range(B) for c in range(C) if (d+b+c)%5!=0)
        changed.add((d,b,c))
    affected=[(d,a,b,c) for d,b,c in changed for a in range(A)]
    removed=[p for p in affected if p in flat]
    t=time.perf_counter_ns()
    for p in removed:flat.remove(p)
    flat_update_ms=(time.perf_counter_ns()-t)/1e6
    t=time.perf_counter_ns()
    for k in changed:edges_b[k]=replace(edges_b[k],scope='audit',revision=2)
    edge_update_ms=(time.perf_counter_ns()-t)/1e6
    recheck=Counter()
    for p in paths:
        got=structural_rule(p,edges_a,edges_b,deny)
        want=expected_disposition(p,changed)
        assert got==want and (got=='READY')==(p in flat)
        recheck[got]+=1
    out={'physical_tables':db.execute("select count(*) from sqlite_master where type='table'").fetchone()[0],
         'domains':n,'rows':row_count,'setup_s':setup_s,'pair_registrations':len(edges_a)+len(edges_b),
         'pair_tests':dict(pair),'chain_tests':dict(counts),'chain_requests':len(paths),'chain_sql_calls':sql_calls,
         'composition_policy_registrations':1,'explicit_exception_registrations':len(deny),
         'explicit_positive_path_registrations_before':counts['READY'],'no_policy_blocked':no_policy,
         'raw_join':{'counts':dict(raw),'sample':raw_sample},'examples':examples,
         'maintenance':{'changed_pair_edges':len(changed),'affected_paths':len(affected),'positive_path_entries_removed':len(removed),
                        'flat_incremental_update_ms':flat_update_ms,'edge_update_ms':edge_update_ms,
                        'new_general_policy_entries':0,'new_chain_exception_entries':0,'full_recheck_counts':dict(recheck)},
         'python':platform.python_version(),'sqlite':sqlite3.sqlite_version}
    Path('results.json').write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')
    print('DONE',out['physical_tables'],out['rows'],out['chain_requests'],flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--domains',type=int,default=300);a=p.parse_args();main(a.domains)
