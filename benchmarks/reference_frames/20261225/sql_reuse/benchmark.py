"""Standalone synthetic SQL construction benchmark, Python stdlib only.
Reference architecture: guide-driven-tool-framework @ bab611442bc3893df6cae5e0a0ea93530fc86c93.
Not a replay of enterprise data, arbitrary AST checker, RAG or LLM.
"""
from __future__ import annotations
import argparse, collections, dataclasses, json, platform, random, sqlite3, statistics, sys, time
from pathlib import Path

SHAPES = ('doc_by_ref','ref_by_doc','dual_distinct','amount_by_region','noted_amount')
NANO = 1_000_000
COMPONENT_DEFS={
    'doc_by_ref':("i.ref,COUNT(DISTINCT NULLIF(i.doc,''))",'i.ref'),
    'ref_by_doc':("i.doc,COUNT(DISTINCT NULLIF(i.ref,''))",'i.doc'),
    'dual_distinct':("COUNT(DISTINCT NULLIF(i.doc,'')),COUNT(DISTINCT NULLIF(i.ref,''))",None),
    'amount_by_region':('c.region,SUM(i.amount)','c.region'),
    'noted_amount':('c.region,SUM(i.amount)','c.region'),
}

@dataclasses.dataclass(frozen=True)
class Request:
    domain: int
    shape: str
    month: int
    actor: str
    # None = new confirmed request; integer = explicit bound old revision
    revision: int | None = None

@dataclasses.dataclass(frozen=True)
class Rule:
    generation: int
    active_only: bool

def tables(d):
    return tuple(f'{t}_{d:04d}' for t in ('invoice','customer','note'))

def create_db(domains):
    db=sqlite3.connect(':memory:',cached_statements=0)
    db.execute('PRAGMA foreign_keys=ON')
    data=[]
    started=time.perf_counter()
    for d in range(domains):
        a,b,c=tables(d)
        db.executescript(f"""
        CREATE TABLE {b}(id INTEGER PRIMARY KEY, region TEXT NOT NULL, active INTEGER NOT NULL);
        CREATE TABLE {a}(id INTEGER PRIMARY KEY, doc TEXT, ref TEXT, month INTEGER, branch TEXT,
                           customer INTEGER REFERENCES {b}(id), amount INTEGER NOT NULL, status TEXT NOT NULL);
        CREATE TABLE {c}(id INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES {a}(id), valid INTEGER NOT NULL);
        """)
        customers=[(i, ('East','West','Central')[(i+d)%3], int((i+d)%4!=0)) for i in range(1,7)]
        # Different domains share schema, not values; blanks independently distributed, note fanout deliberate.
        invoices=[(i, None if i%11==0 else '' if i%7==0 else f'D{(i+d)%9}',
                   None if i%13==0 else '' if i%5==0 else f'R{(i*3+d)%7}',
                   1+i%3, ('North','South')[i%2], 1+(i+d)%6,
                   ((i*31+d*17)%2300)-300, 'void' if i%7==0 else 'paid')
                  for i in range(1,37)]
        notes=[(i*4+j,i,int((i+j+d)%3!=0)) for i in range(1,37) for j in range(i%4)]
        db.executemany(f'INSERT INTO {b} VALUES (?,?,?)',customers)
        db.executemany(f'INSERT INTO {a} VALUES (?,?,?,?,?,?,?,?)',invoices)
        db.executemany(f'INSERT INTO {c} VALUES (?,?,?)',notes)
        data.append((customers,invoices,notes))
    db.commit(); db.execute('PRAGMA query_only=ON')
    return db,data,time.perf_counter()-started

def grant(actor,domain,revoked):
    if actor=='analyst': return ('North','South'), set(SHAPES)
    if actor=='reader': return ('North',), set(SHAPES[:3])
    if actor=='regional': return (() if domain in revoked else ('South',)), set(SHAPES)
    return (),set()

def gate(req,rules,revoked):
    rule=rules[req.domain]
    if req.revision is not None and req.revision != rule.generation: return 'STALE',None,None
    branches,allowed=grant(req.actor,req.domain,revoked)
    if not branches or req.shape not in allowed: return 'DENIED',None,None
    # Complete shape includes metric, field roles, predicate and grain in this closed vocabulary.
    sig=(req.domain,req.shape,rule.generation,rule.active_only)
    params=(req.month,'paid',branches[0],branches[1] if len(branches)==2 else None)
    return 'OK',sig,params

def make_fragment(shape,active_only):
    # Ordered SQL fragments generated from a registered closed contract, not a user SQL string.
    group=None
    if shape=='doc_by_ref':
        group='i.ref'; project="i.ref,COUNT(DISTINCT NULLIF(i.doc,''))"; extra=["i.ref IS NOT NULL","i.ref<>''"]
    elif shape=='ref_by_doc':
        group='i.doc'; project="i.doc,COUNT(DISTINCT NULLIF(i.ref,''))"; extra=["i.doc IS NOT NULL","i.doc<>''"]
    elif shape=='dual_distinct':
        project="COUNT(DISTINCT NULLIF(i.doc,'')),COUNT(DISTINCT NULLIF(i.ref,''))"; extra=[]
    elif shape in ('amount_by_region','noted_amount'):
        group='c.region'; project='c.region,SUM(i.amount)'; extra=[]
    else: raise ValueError(shape)
    if active_only: extra.append('c.active=1')
    if shape=='noted_amount':
        extra.append('EXISTS (SELECT 1 FROM {note} n WHERE n.invoice_id=i.id AND n.valid=1)')
    where=' AND '.join(['i.month=?','i.status=?','i.branch IN (?,?)',*extra])
    suffix=f' GROUP BY {group} ORDER BY {group}' if group else ''
    return f'SELECT {project} FROM {{invoice}} i JOIN {{customer}} c ON c.id=i.customer WHERE {where}{suffix}'

def physical(fragment,domain):
    a,b,c=tables(domain)
    return fragment.format(invoice=a,customer=b,note=c)

@dataclasses.dataclass(frozen=True)
class Plan:
    signature: tuple
    sql: str

class Builder:
    def __init__(self,mode):
        self.mode=mode
        self.fragments={}
        self.templates=collections.defaultdict(dict)
        self.hits=0; self.misses=0
    def invalidate(self,changed):
        # Partitioned cache: only changed domains need eviction; fragments remain
        # reusable if their structural rule (active_only) still matches.
        evicted=0
        for domain in changed:
            if domain in self.templates:
                evicted+=len(self.templates.pop(domain))
        return evicted
    def build(self,sig):
        d,shape,rev,active=sig
        if self.mode=='fresh':
            self.misses+=1
            return Plan(sig,physical(make_fragment(shape,active),d))
        if self.mode=='fragment':
            key=(shape,active)
            if key in self.fragments: self.hits+=1
            else: self.fragments[key]=make_fragment(*key); self.misses+=1
            return Plan(sig,physical(self.fragments[key],d))
        if self.mode=='components':
            # Actual independently reusable SQL components; shared FROM, filters and
            # group suffixes. No pre-composed logical query stored.
            before=len(self.fragments)
            def get(key,make):
                if key not in self.fragments: self.fragments[key]=make()
                return self.fragments[key]
            expr,group=COMPONENT_DEFS[shape]
            projection=get(('projection',expr),lambda: 'SELECT '+expr)
            source=get(('source','base'),lambda:' FROM {invoice} i JOIN {customer} c ON c.id=i.customer')
            base=get(('predicate','base'),lambda:' WHERE i.month=? AND i.status=? AND i.branch IN (?,?)')
            blank=get(('blank',group),lambda: f" AND {group} IS NOT NULL AND {group}<>''" if group in ('i.ref','i.doc') else '')
            active_pred=get(('active',active),lambda:' AND c.active=1' if active else '')
            existence=get(('exists',shape=='noted_amount'),lambda:' AND EXISTS (SELECT 1 FROM {note} n WHERE n.invoice_id=i.id AND n.valid=1)' if shape=='noted_amount' else '')
            suffix=get(('group',group),lambda:f' GROUP BY {group} ORDER BY {group}' if group else '')
            sql=physical(projection+source+base+blank+active_pred+existence+suffix,d)
            if len(self.fragments)==before: self.hits+=1
            else: self.misses+=1
            return Plan(sig,sql)
        if self.mode=='template':
            cache=self.templates[d]
            key=(shape,rev,active)
            if key in cache:
                self.hits+=1
                return cache[key]
            self.misses+=1
            # Complete prepared SQL template, identifiers baked; no cached data or grants.
            plan=Plan(sig,physical(make_fragment(shape,active),d))
            cache[key]=plan
            return plan
        raise ValueError(self.mode)

def verify(plan,sig):
    # Independent check of trusted compiled artifact's scope and version.
    # Not an arbitrary SQL parser. Artifact content integrity is a trust premise.
    return plan.signature==sig

def oracle(req,data,rules,revoked):
    # Independently implements task meaning in plain Python, no SQL generation or gate functions.
    rule=rules[req.domain]
    if req.revision is not None and req.revision!=rule.generation: return 'STALE',()
    if req.actor=='reader' and req.shape in ('amount_by_region','noted_amount'): return 'DENIED',()
    if req.actor=='regional' and req.domain in revoked: return 'DENIED',()
    if req.actor not in ('reader','regional','analyst'): return 'DENIED',()
    scope={'reader':{'North'},'regional':{'South'},'analyst':{'North','South'}}[req.actor]
    cust,inv,notes=data[req.domain]; c={x[0]:x[1:] for x in cust}
    valid={i for _,i,v in notes if v}
    rows=[]
    for pk,doc,ref,month,branch,customer,amount,status in inv:
        region,active=c[customer]
        if month!=req.month or branch not in scope or status!='paid': continue
        if rule.active_only and not active: continue
        rows.append((pk,doc,ref,region,amount))
    if req.shape=='dual_distinct':
        return 'OK',((len({r[1] for r in rows if r[1]}),len({r[2] for r in rows if r[2]})),)
    if req.shape in ('doc_by_ref','ref_by_doc'):
        group_idx,measure_idx=(2,1) if req.shape=='doc_by_ref' else (1,2)
        grouped=collections.defaultdict(set)
        for r in rows:
            if not r[group_idx]: continue
            m=grouped[r[group_idx]]
            if r[measure_idx]: m.add(r[measure_idx])
        return 'OK',tuple((k,len(v)) for k,v in sorted(grouped.items()))
    grouped=collections.Counter()
    for pk,doc,ref,region,amount in rows:
        if req.shape=='noted_amount' and pk not in valid: continue
        grouped[region]+=amount
    return 'OK',tuple(sorted(grouped.items()))

def deep_size(x,seen=None):
    if seen is None: seen=set()
    if id(x) in seen: return 0
    seen.add(id(x)); size=sys.getsizeof(x)
    if isinstance(x,dict):
        return size+sum(deep_size(k,seen)+deep_size(v,seen) for k,v in x.items())
    if isinstance(x,(tuple,list,set,frozenset)):
        return size+sum(deep_size(v,seen) for v in x)
    if dataclasses.is_dataclass(x):
        return size+deep_size(vars(x),seen)
    return size

def run_phase(db,builder,requests,expected,rules,revoked):
    before=(builder.hits,builder.misses)
    builds=[]; execs=[]; gates=[]; counts=collections.Counter(); mismatches=[]
    total=0
    for req,want in zip(requests,expected):
        t=time.perf_counter_ns()
        state,sig,params=gate(req,rules,revoked)
        t1=time.perf_counter_ns(); gates.append(t1-t)
        got=(state,())
        if state=='OK':
            plan=builder.build(sig)
            if not verify(plan,sig): raise AssertionError('trusted artifact scope mismatch')
            t2=time.perf_counter_ns(); builds.append(t2-t1)
            got=('OK',tuple(db.execute(plan.sql,params).fetchall()))
            t3=time.perf_counter_ns(); execs.append(t3-t2); total+=t3-t
        else: total+=t1-t
        counts[got[0]]+=1
        if got!=want and len(mismatches)<10: mismatches.append({'request':dataclasses.asdict(req),'expected':want,'actual':got})
        if got!=want: counts['mismatch']+=1
    return {'requests':len(requests),'counts':dict(counts),'hit':builder.hits-before[0],
            'miss':builder.misses-before[1],
            'construction_ms':sum(builds)/NANO,'construction_median_us':statistics.median(builds)/1000 if builds else None,
            'construction_p95_us':sorted(builds)[int(.95*(len(builds)-1))]/1000 if builds else None,
            'gate_ms':sum(gates)/NANO,'execute_fetch_ms':sum(execs)/NANO,'measured_pipeline_ms':total/NANO,
            'cache_bytes':deep_size((builder.fragments,builder.templates)),
            'cache_entries':len(builder.fragments)+sum(map(len,builder.templates.values())),
            'mismatches':mismatches}

def experiment(domains,seed):
    db,data,setup=create_db(domains)
    rng=random.Random(seed)
    rules0=[Rule(0,False) for _ in range(domains)]
    cold=[Request(d,s,1,'analyst') for d in range(domains) for s in SHAPES]
    rng.shuffle(cold)
    hot=[Request(d,s,rng.randrange(1,4),rng.choice(('analyst','reader','regional'))) for _ in range(2) for d in range(domains) for s in SHAPES]
    rng.shuffle(hot)
    sparse=set(rng.sample(range(domains),max(1,domains//100)))
    broad=set(rng.sample(range(domains),max(1,domains*3//10)))
    rules1=[Rule(1,True) if d in sparse else r for d,r in enumerate(rules0)]
    rules2=[Rule(r.generation+1,not r.active_only) if d in broad else r for d,r in enumerate(rules1)]
    revoked=set(rng.sample(range(domains),max(1,domains//20)))
    after=[Request(d,s,2,'analyst') for d in range(domains) for s in SHAPES]
    rng.shuffle(after)
    # Revocation from prechecked regional grant and stale orders are independent explicit cases.
    negative=[Request(d,'amount_by_region',1,'regional') for d in sorted(revoked)]
    negative.extend(Request(d,'dual_distinct',1,'analyst',0) for d,r in enumerate(rules2) if r.generation>0)
    phases=[('cold',cold,rules0,set(),set()),('hot',hot,rules0,set(),set()),
            ('sparse_update',after,rules1,set(),sparse),('broad_update',after,rules2,set(),broad),
            ('revoked_stale',negative,rules2,revoked,set())]
    answers={name:[oracle(q,data,rules,denied) for q in qs] for name,qs,rules,denied,_ in phases}
    output={'domains':domains,'physical_tables':db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],
            'rows':sum(len(c)+len(i)+len(n) for c,i,n in data),'setup_s':setup,'sparse_changed':len(sparse),
            'broad_changed':len(broad),'revoked_domains':len(revoked),'modes':{}}
    # Order rotated by repeat so phase timing is not always biased in one direction.
    for rep in range(4):
        modes=['fresh','components','fragment','template']
        modes=modes[rep:]+modes[:rep]
        for mode in modes:
            builder=Builder(mode); result={}
            for name,qs,rules,denied,changed in phases:
                t=time.perf_counter_ns()
                ev=builder.invalidate(changed)
                inv=(time.perf_counter_ns()-t)/NANO
                res=run_phase(db,builder,qs,answers[name],rules,denied)
                res.update(evicted=ev,invalidation_ms=inv)
                assert not res['mismatches'],res['mismatches']
                result[name]=res
            output['modes'].setdefault(mode,[]).append(result)
        print(f'{domains} domains repeat {rep+1} complete',flush=True)
    # Fault injection, not a competing production framework: trusted old artefact
    # is deliberately offered against updated validated work order. Compare old vs new
    # results to quantify silent wrong answers if signature checks had been omitted.
    stale_total=stale_wrong=stale_rejected=0; examples=[]
    for d,r in enumerate(rules2):
        if r.generation==0: continue
        for s in SHAPES:
            req=Request(d,s,1,'analyst')
            oldsig=(d,s,0,False)
            oldplan=Plan(oldsig,physical(make_fragment(s,False),d))
            _,newsig,p=gate(req,rules2,set())
            stale_total+=1; stale_rejected+=not verify(oldplan,newsig)
            old=('OK',tuple(db.execute(oldplan.sql,p).fetchall()))
            exp=oracle(req,data,rules2,set())
            if old!=exp:
                stale_wrong+=1
                if len(examples)<3: examples.append({'domain':d,'shape':s,'old':old,'correct':exp})
    shape_wrong=shape_total=shape_rejected=0
    for d in range(domains):
        q=Request(d,'ref_by_doc',1,'analyst')
        _,sig,p=gate(q,rules0,set())
        plan=Plan((d,'doc_by_ref',0,False),physical(make_fragment('doc_by_ref',False),d))
        shape_total+=1; shape_rejected+=not verify(plan,sig)
        shape_wrong+=('OK',tuple(db.execute(plan.sql,p).fetchall()))!=oracle(q,data,rules0,set())
    output['fault_injection']={'stale':{'attempts':stale_total,'wrong_if_executed':stale_wrong,'rejected':stale_rejected,'samples':examples},
                               'swapped_roles':{'attempts':shape_total,'wrong_if_executed':shape_wrong,'rejected':shape_rejected}}
    db.close(); return output

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--domains',type=int,nargs='+',default=[100,1000,3000])
    ap.add_argument('--seed',type=int,default=20261225);ap.add_argument('--output',default='results.json')
    a=ap.parse_args()
    result={'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),
            'seed':a.seed,'sqlite_cached_statements':0,'repeats':4,'evaluations':[]}
    for n in a.domains:
        result['evaluations'].append(experiment(n,a.seed))
        Path(a.output).write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print('Done',flush=True)
if __name__=='__main__': main()
