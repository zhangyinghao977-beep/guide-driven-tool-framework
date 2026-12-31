"""Controlled three-table quantifier test. No external network or company data."""
import argparse, json, random, sqlite3, statistics, sys, time
from pathlib import Path
from collections import Counter
from dataclasses import dataclass
P=Path(__file__).resolve().parent/'prototype'
import os
if not P.exists(): P=Path(os.environ['TOOL_PROTOTYPE'])
sys.path.insert(0,str(P))
from knowledge_graph import Graph
from graph_query import Grant, identifier
from sql_scope import Reader, ScopeViolation, conjunction, typed

MODES={'NB':(False,False,False),'NG':(True,False,False),'NH':(False,True,False),
       'OB':(False,False,True),'OG':(True,False,True),'OH':(False,True,True)}
COLS={'h':('org','id','branch','status','amount'), 'l':('org','hid','id','state'), 'm':('org','lid','id','posted','code')}
def names(i): return {r:f'{r}_{i:05}' for r in COLS}
def graph(i,posted=1):
    o={}; e=[]
    def edge(a,r,b): e.append({'from':a,'relation':r,'to':b})
    for r,t in names(i).items():
        o['table.'+r]={'kind':'table','physical':t,'alias':r}
        for c in COLS[r]:
            fid=f'field.{r}.{c}';o[fid]={'kind':'field','physical':c};edge(fid,'belongs_to','table.'+r)
    for j,a,b,pairs in [('hl','h','l',[('id','hid'),('org','org')]),('lm','l','m',[('id','lid'),('org','org')])]:
        key='join.'+j
        o[key]={'kind':'join','operator':'eq','join_type':'exists','cardinality':'one_to_many','key_pairs':[(f'field.{a}.{x}',f'field.{b}.{y}') for x,y in pairs]}
        edge(key,'join_left',f'field.{a}.{pairs[0][0]}');edge(key,'join_right',f'field.{b}.{pairs[0][1]}')
        for x,y in pairs[1:]: edge(key,'composite_field',f'field.{a}.{x}');edge(key,'composite_field',f'field.{b}.{y}')
    for mode,(outer,inner,coded) in MODES.items():
        k='metric.'+mode;o[k]={'kind':'metric','operation':'sum','outer_not':outer,'inner_not':inner,'coded':coded}
        edge(k,'uses_field','field.h.amount')
        for j in ('hl','lm'):edge(k,'requires_join','join.'+j)
    # Rules are owned by field; registered per reference frame.
    for key,field,value in [('branch','h.branch','North'),('status','h.status','active'),('state','l.state','eligible'),('posted','m.posted',posted)]:
        k='predicate.'+key;o[k]={'kind':'predicate','operator':'eq','value':value}
        edge(k,'predicate_field','field.'+field);edge('field.'+field,'requires_rule',k)
    o['predicate.code']={'kind':'predicate','operator':'notnull'}
    edge('predicate.code','predicate_field','field.m.code');edge('field.m.code','requires_rule','predicate.code')
    for mode in MODES:
        for rule in ('branch','status','state','posted')+(('code',) if mode[0]=='O' else ()):
            edge('metric.'+mode,'select_rule','predicate.'+rule)
    return Graph({'release':'r1','objects':o,'edges':e},relation_types={'composite_field':('join','field'),'select_rule':('metric','predicate')},dependency_relations=('composite_field','select_rule')).seal()

def field(g,k):
    return (g.node(g.one(k,'belongs_to'),'table')['alias'],g.node(k,'field')['physical'])
def qt(g,r): return (g.node('table.'+r,'table')['physical'],r)
def fmtf(p):return '.'.join(map(identifier,p))
def fmtt(p):return ' '.join(map(identifier,p))
def order(mode,g):return (mode,g.release)
def grant(g):return Grant(frozenset(k for k in g.objects if k.startswith('field.')),('North',),frozenset('metric.'+m for m in MODES),frozenset(),frozenset())
def gate(g,o,a):
    if o[1]!=g.release or 'metric.'+o[0] not in a.metrics or a.branches!=('North',):raise ScopeViolation('wrong scope or revision')
    refs=g.dependency_closure(('metric.'+o[0],))
    needed={k for k in refs if k.startswith('field.')}
    if not needed <= a.fields or needed & a.banned:raise ScopeViolation('denied field')
    if not {'join.hl','join.lm'} <= set(refs):raise ScopeViolation('missing relation')
def compile_sql(g,o):
    m=g.node('metric.'+o[0],'metric')
    def r(j):
        return ' AND '.join(f'{fmtf(field(g,x))} = {fmtf(field(g,y))}' for x,y in g.node('join.'+j,'join')['key_pairs'])
    def pred(k):
        p='predicate.'+k;return fmtf(field(g,g.one(p,'predicate_field')))+' = ?'
    leaf=f"{'NOT ' if m['inner_not'] else ''}EXISTS (SELECT 1 FROM {fmtt(qt(g,'m'))} WHERE {r('lm')} AND {pred('posted')}"
    if m['coded']:leaf+=' AND '+fmtf(field(g,'field.m.code'))+' IS NOT NULL'
    leaf+=')'
    middle=f"{'NOT ' if m['outer_not'] else ''}EXISTS (SELECT 1 FROM {fmtt(qt(g,'l'))} WHERE {r('hl')} AND {pred('state')} AND {leaf})"
    s=f'SELECT SUM({fmtf(field(g,"field.h.amount"))}) AS value FROM {fmtt(qt(g,"h"))} WHERE {pred("branch")} AND {pred("status")} AND {middle}'
    return s,[g.node('predicate.'+k)['value'] for k in ('branch','status','state','posted')]

# Independently written registered templates, used for a same-gate local baseline only.
def template(g,o):
    h,l,m=(fmtt(qt(g,r)) for r in 'hlm')
    head='SELECT SUM("h"."amount") AS value FROM '+h+' WHERE "h"."branch" = ? AND "h"."status" = ? AND '
    middle='EXISTS (SELECT 1 FROM '+l+' WHERE "h"."org" = "l"."org" AND "h"."id" = "l"."hid" AND "l"."state" = ? AND '
    leaf='EXISTS (SELECT 1 FROM '+m+' WHERE "l"."org" = "m"."org" AND "l"."id" = "m"."lid" AND "m"."posted" = ?'
    # Explicit mapping: no parsing of compiler output.
    mode=o[0]
    t={'NB':('','',''),'NG':('NOT ','',''),'NH':('','NOT ',''),'OB':('','',' AND "m"."code" IS NOT NULL'),'OG':('NOT ','',' AND "m"."code" IS NOT NULL'),'OH':('','NOT ',' AND "m"."code" IS NOT NULL')}[mode]
    return head+t[0]+middle+t[1]+leaf+t[2]+'))',['North','active','eligible',1]

# Extend only the closed SQL Reader. No compiler reuse in verifier.
class NestedReader(Reader):
    def condition(self, allow_exists=False):
        if allow_exists:
            neg=self.take('NOT')
            if self.take('EXISTS'):
                self.expect('(');self.expect('SELECT');self.expect('1');self.expect('FROM');t=self.table();self.expect('WHERE')
                cs=self.conditions(True);self.expect(')')
                return ('not_exists' if neg else 'exists',t,cs)
            if neg:raise ScopeViolation('unsupported NOT')
        start=self.pos
        left=self.field()
        if self.take('IS'):
            self.expect('NOT');self.expect('NULL');return ('notnull',left)
        self.pos=start
        return super().condition(False)
def expected(g,o):
    # Independent projection: build AST from registered relations and typed predicates.
    m=g.node('metric.'+o[0],'metric')
    def compare(j):return [('eq',field(g,x),('field',field(g,y))) for x,y in g.node('join.'+j)['key_pairs']]
    def p(k):
        n='predicate.'+k;return ('eq',field(g,g.one(n,'predicate_field')),('param',typed(g.node(n)['value'])))
    i=compare('lm')+[p('posted')]
    if m['coded']:i.append(('notnull',field(g,g.one('predicate.code','predicate_field'))))
    mid=compare('hl')+[p('state'),('not_exists' if m['inner_not'] else 'exists',qt(g,'m'),conjunction(i))]
    return ('sum',field(g,'field.h.amount'),None,qt(g,'h'),(),conjunction([p('branch'),p('status'),('not_exists' if m['outer_not'] else 'exists',qt(g,'l'),conjunction(mid))]),None,None)
def verify(g,o,a,s,p):
    gate(g,o,a)
    if NestedReader(s,p).statement()!=expected(g,o):raise ScopeViolation('actual SQL does not match registered contract')

def fixture(i):
    rng=random.Random(3811+i);hs=[];ls=[];ms=[]
    # 2 orgs with intentionally reused ids, duplicate leaf matches, and empty/ineligible/mixed groups.
    for org in (1,2):
        for hid in range(1,13):
            hs.append((org,hid,'North' if hid!=11 else 'South','active' if hid!=12 else 'void',rng.randrange(10,20000)))
            if hid==1:continue
            for k in range(1,4):
                lid=hid*10+k
                ls.append((org,hid,lid,'ineligible' if hid==2 or k==3 else 'eligible'))
                typ=(hid+k+org+i)%6
                if typ==0:continue
                for z in range(1,3 if typ in (1,2) else 2):
                    ms.append((org,lid,lid*10+z,0 if typ==3 else 1,None if typ==4 else '' if typ==5 else 'X'))
            # ensure conflict across organization when composite key omitted
    return hs,ls,ms

def oracle(data,mode):
    hs,ls,ms=data;vals=[]
    for org,hid,branch,status,amt in hs:
        if branch!='North' or status!='active':continue
        matches=[]
        for l in ls:
            if l[0]!=org or l[1]!=hid or l[3]!='eligible':continue
            matches.append(any(x[0]==org and x[1]==l[2] and x[3]==1 and (mode[0]=='N' or x[4] is not None) for x in ms))
        selected={'B':any(matches),'G':not any(matches),'H':any(not b for b in matches)}[mode[1]]
        if selected:vals.append(amt)
    return sum(vals) if vals else None

def build(db,i,data):
    h,l,m=(identifier(names(i)[r]) for r in 'hlm')
    db.execute(f'CREATE TABLE {h}(org INTEGER,id INTEGER,branch TEXT,status TEXT,amount INTEGER,PRIMARY KEY(org,id))')
    db.execute(f'CREATE TABLE {l}(org INTEGER,hid INTEGER,id INTEGER,state TEXT,PRIMARY KEY(org,id), FOREIGN KEY(org,hid) REFERENCES {h}(org,id))')
    db.execute(f'CREATE TABLE {m}(org INTEGER,lid INTEGER,id INTEGER,posted INTEGER,code TEXT,PRIMARY KEY(org,id), FOREIGN KEY(org,lid) REFERENCES {l}(org,id))')
    for table,rows in zip((h,l,m),data):db.executemany(f'INSERT INTO {table} VALUES ({",".join("?" for _ in rows[0])})',rows)
def timed(g,o,a,source,db):
    t=time.perf_counter_ns();gate(g,o,a);t1=time.perf_counter_ns()
    s,p=source(g,o);t2=time.perf_counter_ns();verify(g,o,a,s,p);t3=time.perf_counter_ns()
    got=db.execute(s,p).fetchone()[0];t4=time.perf_counter_ns()
    return got,[t1-t,t2-t1,t3-t2,t4-t3,t4-t],s,p
def summary(ns):return {'median_us':round(statistics.median(ns)/1000,3),'p95_us':round(sorted(ns)[int(.95*(len(ns)-1))]/1000,3),'total_s':round(sum(ns)/1e9,3)}
def run(n):
    t=time.perf_counter();db=sqlite3.connect(':memory:',cached_statements=0);db.execute('PRAGMA foreign_keys=ON');data=[fixture(i) for i in range(n)]
    for i,d in enumerate(data):build(db,i,d)
    db.commit();db.execute('PRAGMA query_only=ON')
    ntable=db.execute("select count(*) from sqlite_schema where type='table'").fetchone()[0]
    setup=time.perf_counter()-t;checks={m:Counter() for m in MODES};timings={k:[[] for _ in range(5)] for k in ('constructor','template')};denials=Counter();samples=[];old=0;shared_wrong=0;shared_checked=0;unsafe_wrong=Counter();unsafe_count=Counter()
    for i,d in enumerate(data):
        g=graph(i);a=grant(g)
        for j,mode in enumerate(MODES):
            o=order(mode,g);want=oracle(d,mode)
            arms=[('constructor',compile_sql),('template',template)]
            if (i+j)%2:arms.reverse()
            for label,src in arms:
                got,ms,s,p=timed(g,o,a,src,db)
                assert got==want,(i,mode,label,got,want)
                checks[mode][label]+=1
                for values,x in zip(timings[label],ms):values.append(x)
            if j==0:
                badg=graph(i,posted=0);bado=order(mode,badg)
                v,_,_,_=timed(badg,bado,grant(badg),compile_sql,db)
                shared_checked+=1;shared_wrong+=v!=want
                try:Reader(*compile_sql(g,o)).statement()
                except ScopeViolation:old+=1
            # Evaluate controls before execution, not by trying a wrong query against the DB.
            s,p=compile_sql(g,o)
            for name,ss,pp,oo,aa in [
                ('outer_flip',s.replace('AND NOT EXISTS (SELECT 1 FROM '+fmtt(qt(g,'l')),'AND EXISTS (SELECT 1 FROM '+fmtt(qt(g,'l')),1) if MODES[mode][0] else s.replace('AND EXISTS (SELECT 1 FROM '+fmtt(qt(g,'l')),'AND NOT EXISTS (SELECT 1 FROM '+fmtt(qt(g,'l')),1),p,o,a),
                ('inner_flip',s.replace('AND NOT EXISTS (SELECT 1 FROM '+fmtt(qt(g,'m')),'AND EXISTS (SELECT 1 FROM '+fmtt(qt(g,'m')),1) if MODES[mode][1] else s.replace('AND EXISTS (SELECT 1 FROM '+fmtt(qt(g,'m')),'AND NOT EXISTS (SELECT 1 FROM '+fmtt(qt(g,'m')),1),p,o,a),
                ('drop_composite',s.replace(' AND "l"."org" = "m"."org"',''),p,o,a),
                ('null_scope',s.replace(' AND "m"."code" IS NOT NULL','') if MODES[mode][2] else s[:-2]+' AND "m"."code" IS NOT NULL))',p,o,a),
                ('wrong_branch',s,['South',*p[1:]],o,a),
                ('stale_order',s,p,(mode,'r0'),a),
                ('denied_field',s,p,o,Grant(a.fields-{'field.h.amount'},a.branches,a.metrics,a.dimensions,a.banned))
            ]:
                try:verify(g,oo,aa,ss,pp)
                except ScopeViolation:denials[name]+=1
                else:raise AssertionError((i,mode,name))
                if name in ('outer_flip','inner_flip','drop_composite','null_scope'):
                    unsafe_count[name]+=1
                    unsafe_wrong[name]+=db.execute(ss,pp).fetchone()[0]!=want
            if i<2:samples.append({'domain':i,'mode':mode,'amount':want,'sql':s,'params':p})
    result={'domains':n,'tables':ntable,'rows':sum(sum(map(len,d)) for d in data),'setup_seconds':round(setup,3),'old_flat_reader_rejects_NB':old,'cohorts':checks,'scope_negative_controls':denials,'shared_bad_registration':{'accepted':shared_checked,'wrong_amount':shared_wrong},'unguarded_fault_controls':{k:{'count':unsafe_count[k],'wrong_amount':unsafe_wrong[k]} for k in unsafe_count},'timings':{k:dict(zip(('gate','construct','verify_with_gate','sql_execute','local_total'),map(summary,vs))) for k,vs in timings.items()},'samples':samples,'sqlite_version':sqlite3.sqlite_version,'python':sys.version}
    print(json.dumps(result,indent=2));return result
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--domains',type=int,default=3000);ap.add_argument('--out',default='results.json');a=ap.parse_args()
    Path(a.out).write_text(json.dumps(run(a.domains),indent=2),encoding='utf-8')
