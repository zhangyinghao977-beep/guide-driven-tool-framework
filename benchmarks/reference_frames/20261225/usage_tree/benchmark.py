"""Independent synthetic reference-frame/usage-tree extension, stdlib only.
Public design reference: guide-driven-tool-framework@bab611442bc3893df6cae5e0a0ea93530fc86c93.
No arbitrary SQL/LLM, no company inputs, no edits to the public repository.
"""
from dataclasses import dataclass
from collections import Counter
from pathlib import Path
from statistics import median
import argparse, json, random, sqlite3, sys, time, platform

@dataclass(frozen=True)
class Rule:
    field: str
    op: str
    value: object
RULES={
    'common.month':Rule('month','param','month'),
    'common.branch':Rule('branch','param','branch'),
    'stats.nonrefund':Rule('refund','eq',0),
    'audit.refund':Rule('refund','eq',1),
    'amount.active':Rule('active','eq',1),
    'amount.refund':Rule('refund','eq',1),
    'join.attachment':Rule('attachment','exists','valid'),
    'join.vendor':Rule('vendor','join','active'),
}

# Each registered table has a typed reference-frame subtree and field use leaves.
TABLE={'all':('common.month','common.branch'),
       'stats':('stats.nonrefund',),'detail':(),'audit':('audit.refund',)}
@dataclass(frozen=True)
class Leaf:
    frame: str
    op: str
    refs: tuple
    grain: str='invoice'
FIELDS={
 'amount':{
  'sum':Leaf('stats','sum',('amount.active',)),
  'raw':Leaf('detail','raw',()),
  'refund_raw':Leaf('audit','raw',()),
  'with_attachment':Leaf('stats','sum',('amount.active','join.attachment')),
  'by_vendor':Leaf('stats','sum',('amount.active','join.vendor')),
  'contradiction':Leaf('stats','sum',('amount.refund',)),
 },
 'id':{'count':Leaf('stats','count',()), 'raw':Leaf('detail','raw',()),
       'refund_raw':Leaf('audit','raw',())}
}
# Explicit work-order shapes; no natural-language interpretation in this run.
TASKS={
 'sum':('stats',(('amount','sum'),),'reader'),
 'count':('stats',(('id','count'),),'reader'),
 'mixed':('stats',(('amount','sum'),('id','count')),'reader'),
 'detail':('detail',(('id','raw'),('amount','raw')),'reader'),
 'audit':('audit',(('id','refund_raw'),('amount','refund_raw')),'auditor'),
 'attachment':('stats',(('amount','with_attachment'),),'reader'),
 'vendor':('stats',(('amount','by_vendor'),),'reader'),
 'conflict':('stats',(('amount','contradiction'),),'reader'),
 'wrong_frame':('stats',(('amount','raw'),),'reader'),
 'unknown':('stats',(('amount','unregistered'),),'reader'),
 'denied_audit':('audit',(('id','refund_raw'),('amount','refund_raw')),'reader'),
}
VALID=tuple(list(TASKS)[:7])
@dataclass(frozen=True)
class Req:
    domain:int
    task:str
    month:int=1
    branch:str='N'

def names(d): return tuple(f'{t}_{d:04d}' for t in ('invoice','attachment','vendor'))
def create_db(n):
    c=sqlite3.connect(':memory:',cached_statements=0)
    data=[]
    for d in range(n):
        i,a,v=names(d)
        c.executescript(f"""
         CREATE TABLE {v}(id INTEGER PRIMARY KEY,active INTEGER NOT NULL);
         CREATE TABLE {i}(id INTEGER PRIMARY KEY,amount INTEGER,active INTEGER,refund INTEGER,
                           month INTEGER,branch TEXT,vendor_id INTEGER REFERENCES {v}(id));
         CREATE TABLE {a}(id INTEGER PRIMARY KEY,invoice_id INTEGER REFERENCES {i}(id),valid INTEGER);
        """)
        vendors=[(j,int((j+d)%3!=0)) for j in range(1,7)]
        # Explicit variation, and guaranteed examples distinguishing independent restrictions.
        inv=[(j,((j*137+d*17)%2200)+10, int((j+d)%4!=0), int(j%5==0),
              1+j%2, 'N' if j%3!=0 else 'S', 1+(j+d)%6) for j in range(1,49)]
        att=[(j*4+k,j,int((j+k+d)%3!=0)) for j in range(1,49) for k in range(j%4)]
        c.executemany(f'INSERT INTO {v} VALUES (?,?)',vendors)
        c.executemany(f'INSERT INTO {i} VALUES (?,?,?,?,?,?,?)',inv)
        c.executemany(f'INSERT INTO {a} VALUES (?,?,?)',att)
        data.append((inv,att,vendors))
    c.commit(); c.execute('PRAGMA query_only=ON'); return c,data

class Reject(Exception): pass

def checked_refs(refs):
    seen={}
    for k in refs:
        if k not in RULES: raise Reject('UNKNOWN')
        r=RULES[k]
        if r.op=='eq':
            if r.field in seen and seen[r.field]!=r.value: raise Reject('CONFLICT')
            seen[r.field]=r.value
    return tuple(dict.fromkeys(refs))

@dataclass(frozen=True)
class Plan:
    scope:tuple
    fields:tuple

class Resolver:
    def __init__(self,hot=False):
        self.hot=hot; self.scope_cache={};self.leaf_cache={};self.reads=0
    def scope(self,frame):
        if self.hot and frame in self.scope_cache: return self.scope_cache[frame]
        if frame not in TABLE: raise Reject('UNKNOWN')
        self.reads+=2
        result=checked_refs(TABLE['all']+TABLE[frame])
        if self.hot:self.scope_cache[frame]=result
        return result
    def leaf(self,field,use):
        key=(field,use)
        if self.hot and key in self.leaf_cache:return self.leaf_cache[key]
        self.reads+=2
        try: leaf=FIELDS[field][use]
        except KeyError: raise Reject('UNKNOWN')
        checked_refs(leaf.refs)
        if self.hot:self.leaf_cache[key]=leaf
        return leaf
    def resolve(self,req):
        frame,uses,actor=TASKS[req.task]
        # independent access constraint for refund audit
        if frame=='audit' and actor!='auditor': raise Reject('DENIED')
        s=self.scope(frame); entries=[]
        for field,use in uses:
            leaf=self.leaf(field,use)
            if leaf.frame!=frame: raise Reject('SCOPE_MISMATCH')
            checked_refs(s+leaf.refs) # conflict checked per usage, not across sibling aggregates
            entries.append((field,leaf))
        return Plan(s,tuple(entries))

def render_rule(ref,r,req,a,v):
    if r.op=='param': return f'i.{r.field}=?',[req.month if r.value=='month' else req.branch]
    if r.op=='eq': return f'i.{r.field}=?',[r.value]
    if r.op=='exists':
        return f'EXISTS (SELECT 1 FROM {a} a WHERE a.invoice_id=i.id AND a.valid=1)',[]
    if r.op=='join':
        # one-to-one FK key, active vendor is required as eligibility, not aggregation fanout
        return f'EXISTS (SELECT 1 FROM {v} v WHERE v.id=i.vendor_id AND v.active=1)',[]
    raise Reject('UNKNOWN')

def compile_sql(req,p,ablation=None):
    i,a,v=names(req.domain)
    scope=list(p.scope)
    if ablation=='unscoped_table':
        # deliberately wrong: use stats nonrefund in all frames
        scope=list(dict.fromkeys(scope+['stats.nonrefund']))
    elif ablation=='no_table_usage':
        scope=[r for r in scope if r not in ('stats.nonrefund','audit.refund')]
    where=[];wp=[];pp=[];select=[]
    allraw=all(leaf.op=='raw' for _,leaf in p.fields)
    for ref in scope:
        x,y=render_rule(ref,RULES[ref],req,a,v);where.append(x);wp+=y
    for field,leaf in p.fields:
        if leaf.op=='raw':
            select.append('i.'+field);continue
        pred=[];bind=[]
        for ref in leaf.refs:
            x,y=render_rule(ref,RULES[ref],req,a,v);pred.append(x);bind+=y
        if ablation=='flatten_field':
            where+=pred;wp+=bind;pred=[];bind=[]
        if pred:
            val='CASE WHEN '+' AND '.join(pred)+' THEN i.'+field+' END'
            pp+=bind
        else: val='i.'+field
        if leaf.op=='sum':select.append('COALESCE(SUM('+val+'),0)')
        elif leaf.op=='count':select.append('COUNT(DISTINCT '+val+')')
        else:raise Reject('UNKNOWN')
    source=i+' i'
    if ablation=='unsafe_join' and req.task=='attachment':
        source+=f' JOIN {a} a ON a.invoice_id=i.id AND a.valid=1'
    sql='SELECT '+','.join(select)+' FROM '+source+' WHERE '+' AND '.join(where)
    if allraw:sql+=' ORDER BY i.id'
    return sql,pp+wp

def oracle(req,data):
    # Separate business-answer implementation; no tree, rule IDs, compiler, or cache used.
    if req.task=='conflict':return 'CONFLICT',()
    if req.task=='wrong_frame':return 'SCOPE_MISMATCH',()
    if req.task=='unknown':return 'UNKNOWN',()
    if req.task=='denied_audit':return 'DENIED',()
    inv,att,vendor=data[req.domain]
    rows=[r for r in inv if r[4]==req.month and r[5]==req.branch]
    if req.task=='detail':return 'OK',tuple((r[0],r[1]) for r in rows)
    if req.task=='audit':return 'OK',tuple((r[0],r[1]) for r in rows if r[3]==1)
    rows=[r for r in rows if r[3]==0]
    if req.task=='count':return 'OK',((len({r[0] for r in rows}),),)
    active=[r for r in rows if r[2]==1]
    if req.task=='attachment':
        eligible={r[1] for r in att if r[2]==1}
        active=[r for r in active if r[0] in eligible]
    elif req.task=='vendor':
        eligible={r[0] for r in vendor if r[1]==1}
        active=[r for r in active if r[6] in eligible]
    amount=sum(r[1] for r in active)
    if req.task=='mixed':return 'OK',((amount,len({r[0] for r in rows})),)
    return 'OK',((amount,),)

def call(req,db,resolver,ablation=None):
    t=time.perf_counter_ns()
    try:p=resolver.resolve(req)
    except Reject as e:return (str(e),()),time.perf_counter_ns()-t,0,False
    elapsed=time.perf_counter_ns()-t;t=time.perf_counter_ns()
    sql,params=compile_sql(req,p,ablation)
    got=('OK',tuple(db.execute(sql,params).fetchall()))
    return got,elapsed,time.perf_counter_ns()-t,True

def experiment(n):
    t=time.perf_counter();db,data=create_db(n)
    setup=time.perf_counter()-t
    rng=random.Random(20261225)
    reqs=[Req(d,k,1+(d%2),('N','S')[d%3==0]) for d in range(n) for k in TASKS];rng.shuffle(reqs)
    want=[oracle(q,data) for q in reqs]
    output={'physical_tables':db.execute("select count(*) from sqlite_master where type='table'").fetchone()[0],
        'rows':sum(sum(map(len,x)) for x in data),'domains':n,'setup_s':setup,'requests_per_arm':len(reqs),
        'rules':{k:vars(v) for k,v in RULES.items()},'table_tree':TABLE,
        'field_use_tree':{f:{u:vars(leaf) for u,leaf in k.items()} for f,k in FIELDS.items()},
        'main':{},'ablations':{}}
    for rep in range(3):
        for hot in ([False,True] if rep%2==0 else [True,False]):
            name='cached_tree' if hot else 'direct_tree';res=Resolver(hot)
            status=Counter();by_task=Counter();resolve=compile=0;calls=0;wrong=0
            for q,w in zip(reqs,want):
                g,dt,sqlt,ran=call(q,db,res);status[g[0]]+=1;resolve+=dt;compile+=sqlt;calls+=ran
                wrong+=g!=w
                if g==w:by_task[q.task]+=1
            assert wrong==0,(name,wrong)
            output['main'].setdefault(name,[]).append({'statuses':dict(status),'oracle_matches':dict(by_task),
                'wrong':wrong,'sql_calls':calls,'resolve_ms':resolve/1e6,'compile_execute_ms':compile/1e6,
                'tree_node_reads':res.reads,'scope_cache_entries':len(res.scope_cache),'leaf_cache_entries':len(res.leaf_cache)})
        print('complete repeat',rep+1,flush=True)
    # One ablation at a time; each uses its own independently reported cohort.
    for mode,select in [('unscoped_table',('detail','audit')),('no_table_usage',('sum','count','mixed','audit')),
                        ('flatten_field',('mixed',)),('unsafe_join',('attachment',))]:
        stats=Counter();samples=[];res=Resolver(True)
        for q,w in zip(reqs,want):
            if q.task not in select:continue
            g,_,_,_=call(q,db,res,mode)
            stats['tested']+=1;stats['wrong']+=g!=w;stats[q.task+'_wrong']+=g!=w
            if g!=w and len(samples)<3:samples.append({'domain':q.domain,'task':q.task,'expected':w,'actual':g})
        output['ablations'][mode]={'counts':dict(stats),'sample':samples}
    # Sample AFTER large-scale validation. Show SQL and resulting rows.
    sample={}
    res=Resolver()
    for k in VALID:
        q=Req(0,k,1,'N');p=res.resolve(q);sql,params=compile_sql(q,p)
        sample[k]={'global_rule_ids':p.scope,'field_use_rule_ids':[(f,x.refs) for f,x in p.fields],
                   'sql':sql,'params':params,'rows':db.execute(sql,params).fetchall()}
    output['sample_domain_0']=sample
    db.close();return output

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--domains',type=int,default=3000);a=ap.parse_args()
    o=experiment(a.domains);o['python']=platform.python_version();o['sqlite']=sqlite3.sqlite_version
    Path('results.json').write_text(json.dumps(o,indent=2,ensure_ascii=False)+'\n')
    print('DONE',o['physical_tables'],o['rows'])
