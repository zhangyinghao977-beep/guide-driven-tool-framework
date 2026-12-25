"""Correction: independently published cross-metric merge contracts, not inferred from common roles.
Same 3000-domain SQL fixture as prior reference_composition_20261225.
Explicit fixture manifest is separate from field/use registration. Synthetic, stdlib, no production authorization.
"""
from dataclasses import dataclass,replace,asdict
from collections import Counter,defaultdict
from pathlib import Path
import argparse,sqlite3,json,random,time,platform

LABELS={'period':'month','account':'customer','payer':'customer','buyer':'customer',
        'product_brand':'brand','sales_brand':'brand','account_region':'region','payer_region':'region','buyer_region':'region'}
BIT={r:1<<i for i,r in enumerate(LABELS)}
MANIFEST=json.loads(Path(__file__).with_name('composition_registry.json').read_text())
@dataclass(frozen=True)
class Use:
    role:str;field:str;join:str|None=None
@dataclass(frozen=True)
class Metric:
    name:str;table:str;field:str;uses:tuple
@dataclass(frozen=True)
class Relation:
    id:str;domain:int;role:str;revision:int;active:bool
    left_metric:str;right_metric:str;left_stage:str;right_stage:str;key_binding:str
    cardinality:str;population:str;strategy:str;missing:str
@dataclass(frozen=True)
class Work:
    domain:int;kind:str;label:str|None=None;population:str='union'
@dataclass(frozen=True)
class Plan:
    role:str;relation:Relation

def names(d):return tuple(f'{x}_{d:04d}' for x in ('invoice','orders','customer'))
def registry(d):
    i,o,c=names(d);f=d%4;shared=f in (0,2)
    ir='account' if shared else 'payer';orr='account' if shared else 'buyer'
    def cu(r):return (Use(r,'customer_id'),Use(r+'_region','region','customer_active_many_to_one'))
    inv=Metric('invoice_amount',i,'amount',(Use('period','month'),Use('product_brand','brand'),*cu(ir)))
    ou=[Use('period','month'),*cu(orr)]
    if f==2:ou.append(Use('product_brand','brand_hint'))
    if f==3:ou.append(Use('sales_brand','brand_hint'))
    return inv,Metric('order_revenue',o,'revenue',tuple(ou))

def published_relations(d):
    # Publication is EXPLICIT in JSON: never derived from common-role intersection.
    f=MANIFEST['families'][str(d%4)];out={}
    for pop,name in [('union','all_groups'),('intersection','matched_groups')]:
        for role in f['registered_'+pop]:
            spec=MANIFEST['contracts'][name]
            out[(role,pop)]=Relation(f'relation.{d}.{role}.{pop}',d,role,MANIFEST['revision'],True,**spec)
    return out

def setup(n):
    db=sqlite3.connect(':memory:',cached_statements=0);data=[]
    for d in range(n):
        i,o,c=names(d)
        db.executescript(f"""
        CREATE TABLE {c}(id INTEGER PRIMARY KEY,region TEXT NOT NULL,active INTEGER NOT NULL);
        CREATE TABLE {i}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand TEXT NOT NULL,month INTEGER,amount INTEGER,refund INTEGER);
        CREATE TABLE {o}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand_hint TEXT NOT NULL,month INTEGER,revenue INTEGER,canceled INTEGER);
        """)
        customers=[(x,('East','West','Central')[(x+d)%3],int((x+d)%4!=0)) for x in range(1,7)]
        inv=[(j,1+(j*3+d)%6,('A','B','C')[(j+d)%3],1+j%3,(j*107+d*11)%1700+5,int(j%7==0)) for j in range(1,25)]
        order=[(j,1+(j+d)%6,('A','B','C')[(j*2+d)%3],(1,2,4)[j%3],0 if j%3==2 else (j*79+d*19)%1900+7,int(j%8==0)) for j in range(1,25)]
        db.executemany(f'INSERT INTO {c} VALUES (?,?,?)',customers)
        db.executemany(f'INSERT INTO {i} VALUES (?,?,?,?,?,?)',inv)
        db.executemany(f'INSERT INTO {o} VALUES (?,?,?,?,?,?)',order)
        data.append((inv,order,customers))
    db.commit();db.execute('PRAGMA query_only=ON');return db,data

def common(ms,label=None):
    a,b=[sum(BIT[u.role] for u in m.uses) for m in ms];mask=a&b
    return tuple(sorted(r for r,v in BIT.items() if mask&v and (label is None or LABELS[r]==label)))

def contract_check(q,ms,r,role):
    # Distinct from role discovery and relation existence. Closed contract validator.
    if r is None:return 'UNREGISTERED'
    if not r.active:return 'PROHIBITED'
    if (r.domain,r.role,r.left_metric,r.right_metric)!=(q.domain,role,ms[0].name,ms[1].name):return 'WRONG_RELATION_SCOPE'
    if role not in common(ms,q.label):return 'NO_COMMON_ROLE'
    if (r.left_stage,r.right_stage,r.cardinality,r.key_binding)!=('aggregate','aggregate','one_to_one','same_registered_role'):
        return 'GRAIN_OR_KEY_MISMATCH'
    if r.population!=q.population:return 'POPULATION_MISMATCH'
    good={'union':('aggregate_keys_union','null'),'intersection':('aggregate_inner_join','exclude')}
    if good.get(q.population)!=(r.strategy,r.missing):return 'INVALID_STRATEGY'
    return 'READY'

def prepare(q,ms,relations):
    if q.kind=='list':
        candidates=common(ms);eligible=tuple(r for r in candidates if contract_check(q,ms,relations.get((r,q.population)),r)=='READY')
        return ('LIST',candidates,eligible)
    if q.kind=='split':
        # explicitly authorized separate brand reports, total when unsupported
        rr=tuple(next((u.role for u in m.uses if LABELS[u.role]==q.label),'total') for m in ms)
        return ('SPLIT',rr)
    candidates=common(ms,q.label)
    if len(candidates)!=1:return ('NO_COMMON_ROLE',)
    role=candidates[0];r=relations.get((role,q.population))
    state=contract_check(q,ms,r,role)
    if state!='READY':return (state,)
    return ('READY',Plan(role,r))

def subquery(m,role,customer):
    source=m.table+' f';condition='f.refund=0' if m.name=='invoice_amount' else 'f.canceled=0'
    if role=='total':return f"SELECT 'total' k,SUM(f.{m.field}) v FROM {source} WHERE {condition}"
    u=next(u for u in m.uses if u.role==role)
    if u.join:
        assert u.join=='customer_active_many_to_one'
        source+=f' JOIN {customer} c ON c.id=f.customer_id AND c.active=1'
        field='c.'+u.field
    else:field='f.'+u.field
    return f'SELECT {field} k,SUM(f.{m.field}) v FROM {source} WHERE {condition} GROUP BY {field}'

def execute(q,ms,relations,prepared,db):
    state=prepared[0]
    if state=='SPLIT':
        reports=[];sqls=[]
        for m,role in zip(ms,prepared[1]):
            # Per-metric reports do not need a cross-metric relationship.
            sql=subquery(m,role,names(q.domain)[2])+' ORDER BY k'
            reports.append((m.name,role,tuple(db.execute(sql).fetchall())));sqls.append(sql)
        return ('SPLIT',tuple(reports)),2,sqls
    if state!='READY':return prepared,0,None
    p=prepared[1];current=relations.get((p.role,q.population))
    # Fail closed on exact approved relation identity/content change after preparation.
    if current!=p.relation:return ('RELATION_CHANGED',),0,None
    check=contract_check(q,ms,current,p.role)
    if check!='READY':return (check,),0,None
    a,b=[subquery(m,p.role,names(q.domain)[2]) for m in ms]
    if current.strategy=='aggregate_keys_union':
        sql=f'WITH ia AS ({a}), ob AS ({b}), keys AS (SELECT k FROM ia UNION SELECT k FROM ob) SELECT keys.k,ia.v,ob.v FROM keys LEFT JOIN ia ON keys.k=ia.k LEFT JOIN ob ON keys.k=ob.k ORDER BY keys.k'
    elif current.strategy=='aggregate_inner_join':
        sql=f'WITH ia AS ({a}), ob AS ({b}) SELECT ia.k,ia.v,ob.v FROM ia JOIN ob ON ia.k=ob.k ORDER BY ia.k'
    else:raise AssertionError('unvalidated strategy')
    return ('COMBINE',p.role,tuple(db.execute(sql).fetchall())),1,sql

def expected_roles(d):return {0:('account','account_region','period'),1:('period',),2:('account','account_region','period','product_brand'),3:('period',)}[d%4]
def oracle(q,data):
    family=q.domain%4;roles=expected_roles(q.domain)
    if q.kind=='list':return ('LIST',roles,roles)
    inv,orders,customers=data[q.domain];cust={x[0]:(x[1],x[2]) for x in customers}
    def summarize(rows,role):
        out=defaultdict(int)
        for _,customer,brand,month,amount,invalid in rows:
            if invalid:continue
            if role.endswith('_region'):
                if not cust[customer][1]:continue
                key=cust[customer][0]
            elif role=='period':key=month
            elif role in ('account','buyer','payer'):key=customer
            elif role in ('product_brand','sales_brand'):key=brand
            elif role=='total':key='total'
            else:raise AssertionError(role)
            out[key]+=amount
        return out
    if q.kind=='split':
        r='product_brand' if family==2 else 'sales_brand' if family==3 else 'total'
        return ('SPLIT',(('invoice_amount','product_brand',tuple(sorted(summarize(inv,'product_brand').items()))),
                         ('order_revenue',r,tuple(sorted(summarize(orders,r).items())))))
    role={'month':'period','customer':'account','region':'account_region','brand':'product_brand'}.get(q.label)
    if role not in roles:return ('NO_COMMON_ROLE',)
    a,b=summarize(inv,role),summarize(orders,role)
    keys=a.keys()|b.keys() if q.population=='union' else a.keys()&b.keys()
    return ('COMBINE',role,tuple((k,a.get(k),b.get(k)) for k in sorted(keys)))

def main(n):
    t=time.perf_counter();db,data=setup(n);setup_s=time.perf_counter()-t
    metrics=[registry(d) for d in range(n)]
    rels=[published_relations(d) for d in range(n)]
    kinds={'candidate_list':('list',None),'month':('combine','month'),'brand':('combine','brand'),
           'customer':('combine','customer'),'region':('combine','region'),'split_brand':('split','brand')}
    rng=random.Random(20261225);reqs=[(name,Work(d,k,label)) for d in range(n) for name,(k,label) in kinds.items()];rng.shuffle(reqs)
    reg={k:Counter() for k in kinds};samples={}
    for name,q in reqs:
        ms=metrics[q.domain];rel=rels[q.domain];p=prepare(q,ms,rel)
        got,calls,sql=execute(q,ms,rel,p,db);want=oracle(q,data)
        assert got==want,(q,got,want)
        t=reg[name];t['requests']+=1;t[got[0]]+=1;t['sql_calls']+=calls;t['matches']+=got==want
        if q.domain<4:samples[f'{q.domain}:{name}']={'result':got,'sql':sql}
    # Each fault class independently uses 3000 compatible month requests, and
    # only one deliberately changed published relation. NO raw SQL is emitted for refusals.
    faults={
       'unregistered':'UNREGISTERED','prohibited':'PROHIBITED','wrong_scope':'WRONG_RELATION_SCOPE',
       'raw_grain':'GRAIN_OR_KEY_MISMATCH','bad_key':'GRAIN_OR_KEY_MISMATCH',
       'population_mismatch':'POPULATION_MISMATCH','wrong_strategy':'INVALID_STRATEGY',
       'withdraw_after_prepare':'RELATION_CHANGED','revision_change_after_prepare':'RELATION_CHANGED',
    }
    test={k:Counter() for k in faults};fault_samples={}
    for case,expected in faults.items():
        for d in range(n):
            q=Work(d,'combine','month');ms=metrics[d];rr=rels[d].copy();key=('period','union');base=rr[key]
            assert common(ms,'month')==('period',)
            stale=None
            if case.startswith(('withdraw','revision')):stale=prepare(q,ms,rr);assert stale[0]=='READY'
            if case=='unregistered':rr.pop(key)
            elif case in ('prohibited','withdraw_after_prepare'):rr[key]=replace(base,active=False)
            elif case=='wrong_scope':rr[key]=replace(base,right_metric='another_metric')
            elif case=='raw_grain':rr[key]=replace(base,right_stage='raw',cardinality='many_to_many')
            elif case=='bad_key':rr[key]=replace(base,key_binding='same_label')
            elif case=='population_mismatch':rr[key]=replace(base,population='intersection')
            elif case=='wrong_strategy':rr[key]=replace(base,strategy='raw_join')
            elif case=='revision_change_after_prepare':rr[key]=replace(base,revision=base.revision+1)
            p=stale if stale is not None else prepare(q,ms,rr)
            got,calls,sql=execute(q,ms,rr,p,db)
            t=test[case];t['requests']+=1;t['correctly_stopped']+=got[0]==expected;t['sql_calls']+=calls
            assert got[0]==expected and calls==0 and sql is None,(case,got)
            if d==0:fault_samples[case]={'disposition':got,'common_role':common(ms,'month'),'relation':asdict(rr[key]) if key in rr else None}
    # Legitimately registered intersection plan only when the request explicitly selects
    # matching groups, contrasted with registered union full result population.
    matched=Counter();sample={}
    for d in range(n):
        q=Work(d,'combine','month','intersection');ms=metrics[d];rr=rels[d]
        got,calls,sql=execute(q,ms,rr,prepare(q,ms,rr),db);want=oracle(q,data)
        assert got==want
        matched['requests']+=1;matched['matches']+=got==want;matched['sql_calls']+=calls
        if d==0:sample={'union':samples['0:month'],'intersection':{'result':got,'sql':sql}}
    # Explicit bad relation does not authorize missing per-metric role.
    inconsistent=Counter()
    for d in range(n):
        if d%4!=3:continue
        q=Work(d,'combine','brand');ms=metrics[d];rr=rels[d].copy()
        spec=MANIFEST['contracts']['all_groups']
        rr[('product_brand','union')]=Relation(f'bad.{d}',d,'product_brand',1,True,**spec)
        got,calls,_=execute(q,ms,rr,prepare(q,ms,rr),db)
        assert got==('NO_COMMON_ROLE',) and calls==0
        inconsistent['requests']+=1;inconsistent['correctly_stopped']+=1
    # Discovery list explicitly distinguishes common role from published usable relationship.
    lists=Counter()
    for d in range(n):
        rr=rels[d].copy();rr.pop(('period','union'))
        q=Work(d,'list');p=prepare(q,metrics[d],rr)
        assert 'period' in p[1] and 'period' not in p[2]
        lists['requests']+=1;lists['correct']+=1
    out={'physical_tables':db.execute("select count(*) from sqlite_master where type='table'").fetchone()[0],
         'rows':sum(sum(map(len,x)) for x in data),'domains':n,'setup_s':setup_s,'published_relations':sum(map(len,rels)),
         'regression':{k:dict(v) for k,v in reg.items()},'negative':{k:dict(v) for k,v in test.items()},
         'matched':dict(matched),'inconsistent_registration':dict(inconsistent),'discovery_difference':dict(lists),
         'samples':samples,'fault_samples':fault_samples,'population_sample':sample,'python':platform.python_version(),'sqlite':sqlite3.sqlite_version}
    Path('results.json').write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')
    print('DONE',out['physical_tables'],out['rows'],out['published_relations'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--domains',type=int,default=3000);a=p.parse_args();main(a.domains)
