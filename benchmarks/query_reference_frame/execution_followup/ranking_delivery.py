from __future__ import annotations
import argparse, hashlib, json, re, sqlite3, sys, time, statistics, math
from collections import Counter, defaultdict
from pathlib import Path
from dataclasses import dataclass, replace, asdict
p=argparse.ArgumentParser()
p.add_argument('--repo',type=Path,required=True)
p.add_argument('--domains',type=int,default=3000)
p.add_argument('--output',type=Path,default=Path('results.json'))
args=p.parse_args()
sys.path.insert(0,str(args.repo.resolve()/'prototype'))
from framework import MainGuide, Guide, Node, Step
from request_ledger import RequestLedger
from recovery_ledger import Rejected, canonical
from sql_scope import ScopeViolation

MONTH='202612'
DATES={'posted':'posted_date','document':'document_date','due':'due_date'}
class Stop(ValueError): pass
@dataclass(frozen=True)
class Contract:
    qid:str; actor:str; company:int; table:str; revision:int; date_basis:str; month:str; n:int; epoch:int
    def validate(self):
        if self.date_basis not in DATES or type(self.n) is not int or not 1<=self.n<=100:
            raise Stop('invalid request contract')
        if not re.fullmatch(r'supplier_[0-9]+',self.table): raise Stop('unregistered table')
    @property
    def key(self): return hashlib.sha256(canonical(asdict(self)).encode()).hexdigest()

def compile_draft(c):
    c.validate()
    return (f'SELECT vendor, SUM(amount) AS total FROM "{c.table}" WHERE company = ? AND "{DATES[c.date_basis]}" = ? GROUP BY vendor ORDER BY total DESC, vendor ASC LIMIT ?', (c.company,c.month,c.n+1))

# Closed ranking grammar only; independently recover actual statement settings,
# with exact structural and bound-value checks, not compiler re-invocation.
PATTERN=re.compile(r'SELECT vendor, SUM\(amount\) AS total FROM "(supplier_[0-9]+)" WHERE company = \? AND "(posted_date|document_date|due_date)" = \? GROUP BY vendor ORDER BY total DESC, vendor ASC LIMIT \?')
def inspect_actual(c, draft):
    c.validate()
    sql, params=draft
    m=PATTERN.fullmatch(sql)
    if not m or len(params)!=3: raise Stop('grammar')
    if m.group(1)!=c.table or m.group(2)!=DATES[c.date_basis]: raise Stop('material mismatch')
    if type(params[0]) is not int or params[0]!=c.company or params[1]!=c.month or type(params[2]) is not int or params[2]!=c.n+1: raise Stop('scope or cap')
    return {'date_basis':c.date_basis,'return_limit':c.n,'probe_limit':params[2]}

def oracle(data,c):
    idx={'posted':2,'document':3,'due':4}[c.date_basis]
    tot=defaultdict(int)
    for r in data:
        if r[0]==c.company and r[idx]==c.month: tot[r[1]]+=r[5]
    z=sorted(tot.items(),key=lambda x:(-x[1],x[0]))
    return z[:c.n],len(z)>c.n

def fetch(db,draft):
    return db.execute(*draft).fetchall()

# A single final contract for all result paths. Cache only delivered rows,
# never accidentally promote a probe row into delivery. Cache scope includes
# question, revision, actor, company, table, date basis, cap and epoch.
def validate_cache(c, cache):
    if cache.get('key')!=c.key or type(cache.get('return_limit')) is not int or cache['return_limit']!=c.n:
        raise Stop('unknown or stale cache contract')
    rows=cache.get('rows')
    if not isinstance(rows,list) or len(rows)>c.n or type(cache.get('has_more')) is not bool:
        raise Stop('cache shape')
    if cache['has_more'] and len(rows)!=c.n: raise Stop('inconsistent boundary')
    return rows,cache['has_more']

def run_guarded(db,c,mode,draft=None,cache=None):
    out={}; reads=[0]
    def prepare(ctx):
        c.validate()
        return Step('ok')
    def inspect(ctx):
        if mode=='hit':
            validate_cache(c,cache)
            return Step('ok')
        d=draft if draft is not None else compile_draft(c)
        meta=inspect_actual(c,d)
        return Step('ok',{'draft':d,'contract':meta})
    def execute(ctx):
        if mode=='hit':
            rows,more=validate_cache(c,cache)
            out.update(rows=rows,has_more=more,read=0,return_limit=c.n,probe_limit=c.n+1)
        else:
            reads[0]+=1
            rows=fetch(db,ctx['draft'])
            if len(rows)>c.n+1: raise Stop('oversized probe')
            out.update(rows=rows[:c.n],has_more=len(rows)>c.n,read=len(rows),return_limit=c.n,probe_limit=c.n+1)
        return Step('ok')
    def deliver(ctx):
        if len(out['rows'])>c.n or out['return_limit']!=c.n: raise Stop('delivery boundary')
        # test-only output collector; the real request ledger retains no result rows
        out['cache']={'key':c.key,'return_limit':c.n,'rows':out['rows'],'has_more':out['has_more']}
        return Step('ok')
    nodes={k:Node(fn,{'ok':n,'stop':'stop'},{Stop:'stop'}) for k,fn,n in [('prepare',prepare,'inspect'),('inspect',inspect,'execute'),('execute',execute,'deliver'),('deliver',deliver,'done')]}
    receipt=MainGuide(Guide('prepare',nodes,{'done':('DELIVERED',None),'stop':('PAUSED','review')})).run(c.qid,{'question_id':c.qid,'revision':c.revision})
    return receipt.status,out,reads[0]

def make_data(i,n,kind):
    size=[0,max(0,n-1),n,n+1,n+7][kind]
    data=[]
    for v in range(size):
        # duplicate invoice lines, tied totals, independent dates
        data.append((1,f'V{v:03}',MONTH if v%2==0 else '202611',MONTH,'202611',100-(v//2)*3))
        data.append((1,f'V{v:03}','202611',MONTH,MONTH,5))
    # same company, wrong month; another company, same month
    for v in range(7):
        data.append((1,f'OLD{v}',MONTH,'202611',MONTH,200+v))
        data.append((2,f'OTH{v}',MONTH,MONTH,MONTH,10000+v))
    return data

def legacy(db,c,mode):
    sql,params=compile_draft(c)
    if mode=='template':
        # Reported reproduction hypothesis: persisted probe cap N+1 treated
        # as delivery cap; another probe added.
        r=fetch(db,(sql,params[:2]+(c.n+2,)))
        return r[:c.n+1],len(r)
    r=fetch(db,(sql,params))
    return (r[:c.n] if mode=='fresh' else r),len(r)

def main():
    db=sqlite3.connect(':memory:')
    ledger=RequestLedger()
    counters=defaultdict(Counter); durations=defaultdict(list); samples={}
    physical_rows=0; admissions=0; revisions=0
    started=time.perf_counter()
    for i in range(args.domains):
        n=1+i%10; kind=i%5; table=f'supplier_{i}'
        data=make_data(i,n,kind)
        db.execute(f'CREATE TABLE "{table}"(company INTEGER,vendor TEXT,posted_date TEXT,document_date TEXT,due_date TEXT,amount INTEGER)')
        db.executemany(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?)',data); physical_rows+=len(data)
        orig={'intent':'rank suppliers by amount in current month','initial_date':None,'initial_limit':None}
        actor=f'user_{i%120}'
        qid=ledger.begin(actor,str(i),'rank_supplier',orig); admissions+=1
        # Original admission is the actual common-core ledger. Client supplies
        # typed confirmed slots; local extension verifies owner & revision.
        assert ledger.materials(actor,qid)[1]==orig
        old=Contract(qid,actor,1,table,0,'due',MONTH,7,1)
        # Independently fixed objective for this controlled test.
        c=replace(old,revision=1,date_basis='document',n=n)
        direct=compile_draft(c)
        old_draft=compile_draft(old)
        try: inspect_actual(c,old_draft)
        except Stop: counters['revision']['old_draft_blocked']+=1
        else: raise AssertionError('stale draft accepted')
        # Independent old-SQL patch, rather than compiling both arms with
        # the same constructor. The confirmation slots come from the fixture.
        match=PATTERN.fullmatch(old_draft[0])
        assert match and match.group(1)==table and match.group(2)=='due_date'
        amended_sql=old_draft[0].replace('"due_date"','"document_date"',1)
        amended_params=(old_draft[1][0],old_draft[1][1],n+1)
        revised=(amended_sql,amended_params)
        assert direct==revised and ledger.materials(actor,qid)[1]==orig
        counters['revision']['direct_equals_revised']+=1; revisions+=1
        expected,more=oracle(data,c)
        assert len(expected)<=n
        for mode in ['fresh','template','recompute']:
            t=time.perf_counter_ns(); rows,read=legacy(db,c,mode); durations['legacy_'+mode].append(time.perf_counter_ns()-t)
            counters['legacy_'+mode]['correct' if rows==expected else 'wrong']+=1
            counters['legacy_'+mode]['over_return']+=len(rows)>n
            counters['legacy_'+mode]['probe_over']+=read>n+1
            t=time.perf_counter_ns(); status,out,executions=run_guarded(db,c,mode,direct if mode=='fresh' else revised); durations['guard_'+mode].append(time.perf_counter_ns()-t)
            assert status=='DELIVERED' and executions==1 and out['rows']==expected and out['has_more']==more and out['read']<=n+1
            counters['guard_'+mode]['correct']+=1
            counters['guard_'+mode]['over_return']+=len(out['rows'])>n
            counters['guard_'+mode]['probe_over']+=out['read']>n+1
            if kind not in samples: samples[kind]={'n':n,'oracle_rows':len(expected),'has_more':more}
        t=time.perf_counter_ns(); status,hit,executions=run_guarded(db,c,'hit',cache=out['cache']);durations['guard_hit'].append(time.perf_counter_ns()-t)
        assert status=='DELIVERED' and executions==0 and hit['rows']==expected and hit['has_more']==more
        counters['guard_hit']['correct']+=1
        # Adversarial negatives: cache or statement lacks current contract.
        for tag,stale in [
            ('old_revision',replace(c,revision=0)),
            ('other_actor',replace(c,actor='other')),
            ('other_company',replace(c,company=2)),
            ('changed_epoch',replace(c,epoch=2)),
            ('changed_limit',replace(c,n=c.n+1)),
            ('changed_date',replace(c,date_basis='due'))]:
            s,_,e=run_guarded(db,stale,'hit',cache=out['cache'])
            assert s=='PAUSED' and e==0
            counters[tag]['blocked']+=1
        for tag,bad in [('unknown_cache_cap',dict(out['cache'],return_limit=None)),('probe_as_cap',dict(out['cache'],return_limit=n+1)),('oversized_cache',dict(out['cache'],rows=expected+[(f'X{j}',0) for j in range(n+1)]))]:
            s,_,e=run_guarded(db,c,'hit',cache=bad)
            assert s=='PAUSED' and e==0
            counters[tag]['blocked']+=1
        for tag,bad in [('wrong_sql_date',old_draft),('wrong_sql_cap',(direct[0],direct[1][:2]+(n+2,))),('wrong_sql_company',(direct[0],(2,)+direct[1][1:]))]:
            s,_,e=run_guarded(db,c,'fresh',draft=bad)
            assert s=='PAUSED' and e==0
            counters[tag]['blocked']+=1
        counters['boundary_groups'][['empty','below','exact','one_extra','many_extra'][kind]]+=1
        if i%250==249: db.commit()
    db.commit()
    # Seven-row report-shaped fixture, performed after the scale experiment.
    db.execute('CREATE TABLE supplier_999999(company INTEGER,vendor TEXT,posted_date TEXT,document_date TEXT,due_date TEXT,amount INTEGER)')
    seven=[(1,f'V{v}',MONTH,MONTH,MONTH,70-v*10) for v in range(7)]
    db.executemany('INSERT INTO supplier_999999 VALUES (?,?,?,?,?,?)',seven)
    c=Contract('seven','reviewer',1,'supplier_999999',1,'document',MONTH,4,1)
    seven_results={}
    for mode in ['fresh','template','recompute']:
        lr,nread=legacy(db,c,mode)
        s,o,_=run_guarded(db,c,mode)
        assert s=='DELIVERED'
        seven_results[mode]={'legacy_read':nread,'legacy_return':len(lr),'guard_read':o['read'],'guard_return':len(o['rows'])}
    assert seven_results=={'fresh':{'legacy_read':5,'legacy_return':4,'guard_read':5,'guard_return':4},'template':{'legacy_read':6,'legacy_return':5,'guard_read':5,'guard_return':4},'recompute':{'legacy_read':5,'legacy_return':5,'guard_read':5,'guard_return':4}}
    # Negative controls kept separate from the scaled cohorts: a valid
    # contract authenticates the requested boundary, not arbitrary cache values.
    s,o,_=run_guarded(db,c,'fresh')
    false_cache=dict(o['cache'],rows=[(r[0],r[1]+999) for r in o['rows']])
    fs,fo,fe=run_guarded(db,c,'hit',cache=false_cache)
    assert fs=='DELIVERED' and fo['rows']!=o['rows'] and fe==0
    boundary_controls={'same_key_wrong_amount_cache_accepted':True,'note':'Cache content/provenance is trusted in this fixture; shape check is not independent evidence of numeric correctness.'}
    for n_invalid in (0,-1,True,101,2.5):
        s,_,e=run_guarded(db,replace(c,n=n_invalid),'fresh')
        assert s=='PAUSED' and e==0
    boundary_controls['invalid_limits_blocked']=5
    result={'domains':args.domains,'physical_tables_scale':args.domains,'physical_rows_scale':physical_rows,'fields_per_table':6,'admissions':admissions,'revisions':revisions,'counters':{k:dict(v) for k,v in counters.items()},'samples':samples,'separate_boundary_controls':boundary_controls,'seven_rows':seven_results,'median_us':{k:round(statistics.median(v)/1000,3) for k,v in durations.items()},'duration_seconds':round(time.perf_counter()-started,3),'python':sys.version,'sqlite':sqlite3.sqlite_version}
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))
    ledger.close()
    db.close()

if __name__=='__main__':main()
