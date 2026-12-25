"""Independent synthetic multi-metric reference-frame composition benchmark.
Guide-driven-tool-framework @ bab611442bc3893df6cae5e0a0ea93530fc86c93 design reference.
Not a MetricFlow benchmark, LLM or vector retrieval test, arbitrary SQL validator, or real company data.
"""
from dataclasses import dataclass
from collections import Counter,defaultdict
from pathlib import Path
import argparse, sqlite3, json, random, time, platform, statistics

LABELS={
 'period':'month', 'account':'customer', 'payer':'customer','buyer':'customer',
 'product_brand':'brand','sales_brand':'brand',
 'account_region':'region','payer_region':'region','buyer_region':'region',
}
BIT={r:1<<i for i,r in enumerate(LABELS)}
@dataclass(frozen=True)
class Use:
    role:str
    field:str
    join:str|None=None
    cardinality:str|None=None
    mandatory:str|None=None
@dataclass(frozen=True)
class Metric:
    name:str
    table:str
    field:str
    uses:tuple

def names(d):return tuple(f'{x}_{d:04d}' for x in ('invoice','orders','customer'))

def registry(d):
    """Role attachment belongs to metric/field usage, not column label.
    A/C share the account role; B/D explicitly distinct payer and purchaser.
    C has common product brand, D has same label but order sales-brand role.
    A/B order hint physically exists but is unregistered for brand aggregation.
    """
    i,o,c=names(d);family=d%4;shared=family in (0,2)
    inv_role='account' if shared else 'payer'
    ord_role='account' if shared else 'buyer'
    def cust_uses(role):
        return (Use(role,'customer_id'),
                Use(role+'_region','region','customer','many_to_one','active=1'))
    inv=Metric('invoice_amount',i,'amount',(Use('period','month'),Use('product_brand','brand'),*cust_uses(inv_role)))
    order_uses=[Use('period','month'),*cust_uses(ord_role)]
    if family==2:order_uses.append(Use('product_brand','brand_hint'))
    if family==3:order_uses.append(Use('sales_brand','brand_hint'))
    return inv,Metric('order_revenue',o,'revenue',tuple(order_uses))

@dataclass(frozen=True)
class Req:
    domain:int
    kind:str
    token:str|None=None

def setup(n):
    db=sqlite3.connect(':memory:',cached_statements=0)
    data=[]
    for d in range(n):
        i,o,c=names(d)
        db.executescript(f"""
        CREATE TABLE {c}(id INTEGER PRIMARY KEY, region TEXT NOT NULL, active INTEGER NOT NULL);
        CREATE TABLE {i}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand TEXT NOT NULL,month INTEGER,amount INTEGER,refund INTEGER);
        CREATE TABLE {o}(id INTEGER PRIMARY KEY,customer_id INTEGER,brand_hint TEXT NOT NULL,month INTEGER,revenue INTEGER,canceled INTEGER);
        """)
        customers=[(x,('East','West','Central')[(x+d)%3],int((x+d)%4!=0)) for x in range(1,7)]
        # 1/2 shared, invoice-only month 3, order-only month 4: explicit absence vs zero.
        invoices=[(j,1+(j*3+d)%6,('A','B','C')[(j+d)%3],1+j%3,
                   (j*107+d*11)%1700+5,int(j%7==0)) for j in range(1,25)]
        orders=[(j,1+(j+d)%6,('A','B','C')[(j*2+d)%3],(1,2,4)[j%3],
                 0 if j%3==2 else (j*79+d*19)%1900+7,int(j%8==0)) for j in range(1,25)]
        db.executemany(f'INSERT INTO {c} VALUES (?,?,?)',customers)
        db.executemany(f'INSERT INTO {i} VALUES (?,?,?,?,?,?)',invoices)
        db.executemany(f'INSERT INTO {o} VALUES (?,?,?,?,?,?)',orders)
        data.append((invoices,orders,customers))
    db.commit();db.execute('PRAGMA query_only=ON');return db,data

class Index:
    def __init__(self,domains):
        self.catalog=[registry(d) for d in range(domains)]
        self.masks=[tuple(sum(BIT[u.role] for u in m.uses) for m in group) for group in self.catalog]
        self.label_masks={label:sum(BIT[r] for r,l in LABELS.items() if l==label) for label in set(LABELS.values())}
    def common(self,d,label=None):
        a,b=self.masks[d];mask=a&b
        if label is not None:mask&=self.label_masks.get(label,0)
        return tuple(sorted(r for r,v in BIT.items() if mask&v))
    def common_set(self,d,label=None):
        a,b=self.catalog[d];x={u.role for u in a.uses}&{u.role for u in b.uses}
        return tuple(sorted(r for r in x if label is None or LABELS[r]==label))
    def per_metric(self,d,label):
        return tuple(tuple(u.role for u in m.uses if LABELS[u.role]==label) for m in self.catalog[d])
    def prepare(self,q):
        if q.kind=='list':return ('LIST',self.common(q.domain))
        if q.kind=='split':
            # User explicitly authorized separate brand rollups and a metric total if unsupported.
            options=self.per_metric(q.domain,q.token)
            if any(len(x)>1 for x in options):return ('CLARIFY',self.common(q.domain))
            return ('SPLIT',tuple(x[0] if x else 'total' for x in options))
        roles=self.common(q.domain,q.token)
        if len(roles)==1:return ('COMBINE',roles)
        return ('CLARIFY',self.common(q.domain))

def make_subquery(metric,role,customer):
    source=metric.table+' f'
    where='f.refund=0' if metric.name=='invoice_amount' else 'f.canceled=0'
    if role=='total':
        return f"SELECT 'total' k, SUM(f.{metric.field}) v FROM {source} WHERE {where}"
    matched=[u for u in metric.uses if u.role==role]
    if len(matched)!=1:raise ValueError('unknown/incompatible role')
    u=matched[0]
    if u.join:
        if (u.join,u.cardinality,u.mandatory)!=('customer','many_to_one','active=1'):
            raise ValueError('invalid join contract')
        source+=f' JOIN {customer} c ON c.id=f.customer_id AND c.active=1'
        expr='c.'+u.field
    else:expr='f.'+u.field
    return f'SELECT {expr} k, SUM(f.{metric.field}) v FROM {source} WHERE {where} GROUP BY {expr}'

def execute(q,plan,idx,db):
    state,roles=plan
    if state in ('LIST','CLARIFY'):return (state,roles),0,None
    # Separate execution boundary independently checks the selected roles against the catalog.
    metrics=idx.catalog[q.domain];customer=names(q.domain)[2]
    if state=='COMBINE':
        role=roles[0]
        if not all(any(u.role==role for u in m.uses) for m in metrics):raise ValueError('invalid combined role')
        a,b=[make_subquery(m,role,customer) for m in metrics]
        # Each fact is summarized at the same authorized grain first; keys union
        # preserves missing groups as NULL, not fabricated zero. No raw multi-fact JOIN.
        sql=f'WITH ia AS ({a}), ob AS ({b}), keys AS (SELECT k FROM ia UNION SELECT k FROM ob) SELECT keys.k,ia.v,ob.v FROM keys LEFT JOIN ia ON keys.k=ia.k LEFT JOIN ob ON keys.k=ob.k ORDER BY keys.k'
        return (state,role,tuple(db.execute(sql).fetchall())),1,sql
    if state=='SPLIT':
        reports=[];sqls=[]
        for m,r in zip(metrics,roles):
            sql=make_subquery(m,r,customer)+' ORDER BY k';sqls.append(sql)
            reports.append((m.name,r,tuple(db.execute(sql).fetchall())))
        return (state,tuple(reports)),2,sqls
    raise AssertionError(state)

def expected_roles(d):
    # Independent reference by source specification, not registry/bitmap code.
    return {0:('account','account_region','period'),
            1:('period',),2:('account','account_region','period','product_brand'),
            3:('period',)}[d%4]

def oracle(q,data):
    family=q.domain%4;roles=expected_roles(q.domain)
    if q.kind=='list':return ('LIST',roles)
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
        ord_role='product_brand' if family==2 else 'sales_brand' if family==3 else 'total'
        return ('SPLIT',(('invoice_amount','product_brand',tuple(sorted(summarize(inv,'product_brand').items()))),
                         ('order_revenue',ord_role,tuple(sorted(summarize(orders,ord_role).items())))))
    role={'month':'period','customer':'account','region':'account_region','brand':'product_brand'}.get(q.token)
    if role not in roles:return ('CLARIFY',roles)
    a,b=summarize(inv,role),summarize(orders,role)
    return ('COMBINE',role,tuple((k,a.get(k),b.get(k)) for k in sorted(a.keys()|b.keys())))

def main(n):
    t=time.perf_counter();db,data=setup(n);setup_s=time.perf_counter()-t
    idx=Index(n)
    kinds={'candidate_list':('list',None),'month':('combine','month'),'brand':('combine','brand'),
           'customer':('combine','customer'),'region':('combine','region'),'split_brand':('split','brand')}
    rng=random.Random(20261225);reqs=[(name,Req(d,k,label)) for d in range(n) for name,(k,label) in kinds.items()]
    rng.shuffle(reqs);result={k:Counter() for k in kinds};samples={};sample_groups={}
    for name,q in reqs:
        p=idx.prepare(q);got,calls,sql=execute(q,p,idx,db);want=oracle(q,data)
        tally=result[name];tally['requests']+=1;tally[got[0]]+=1;tally['sql_calls']+=calls;tally['matches']+=got==want
        assert got==want,(q,got,want)
        if q.domain<4:samples[f'{q.domain}:{name}']={'prepared':p,'result':got,'sql':sql}
    # Scope inference alternatives: label-only falsely treats distinct roles equal.
    # Reachability-only additionally treats invoices as a usable bridge from order customer to brand.
    baselines={}
    for label in ('brand','customer','region'):
        tally=Counter()
        for d in range(n):
            correct=bool(idx.common(d,label))
            label_only=all(idx.per_metric(d,label))
            reachable=True # at least one physical relationship path exists by schema in all families
            tally['requests']+=1;tally['typed_allowed']+=correct
            tally['label_only_allowed']+=label_only;tally['label_only_false_accept']+=label_only and not correct
            tally['reachability_only_allowed']+=reachable;tally['reachability_only_false_accept']+=reachable and not correct
        baselines[label]=dict(tally)
    # Independent unsafe raw JOIN control, even for a legitimate common month:
    # use the physical customer/month link as if it made heterogeneous facts join-safe.
    unsafe=Counter();bad_examples=[]
    for d in range(n):
        i,o,c=names(d);q=Req(d,'combine','month')
        sql=f'SELECT i.month,SUM(i.amount),SUM(o.revenue) FROM {i} i JOIN {o} o ON i.month=o.month AND i.customer_id=o.customer_id WHERE i.refund=0 AND o.canceled=0 GROUP BY i.month ORDER BY i.month'
        got=tuple(db.execute(sql).fetchall());want=oracle(q,data)[2]
        unsafe['attempts']+=1;unsafe['different_result']+=got!=want
        if got!=want and len(bad_examples)<3:bad_examples.append({'domain':d,'raw_join':got,'correct':want,'sql':sql})
    # Discovery path same information / same exact role IDs, no SQL execution.
    queries=[(d,l) for d in range(n) for l in (None,'brand','region','customer','month')];rng.shuffle(queries)
    expected=[idx.common_set(d,l) for d,l in queries]
    times={'set':[],'bitmap':[]}
    for r in range(5):
        for mode in (['set','bitmap'] if r%2==0 else ['bitmap','set']):
            f=idx.common_set if mode=='set' else idx.common
            t=time.perf_counter_ns();vals=[f(d,l) for d,l in queries];elapsed=(time.perf_counter_ns()-t)/1e6
            assert vals==expected;times[mode].append(elapsed)
    output={'physical_tables':db.execute("select count(*) from sqlite_master where type='table'").fetchone()[0],
            'rows':sum(sum(map(len,x)) for x in data),'domains':n,'setup_s':setup_s,
            'family_counts':dict(Counter(d%4 for d in range(n))),
            'cohorts':{k:dict(v) for k,v in result.items()},'baselines':baselines,
            'unsafe_raw_join':{'counts':dict(unsafe),'samples':bad_examples},'samples':samples,
            'discovery':{'requests_per_repeat':len(queries),'repeats':5,'ms':times,'median_ms':{k:statistics.median(v) for k,v in times.items()}},
            'python':platform.python_version(),'sqlite':sqlite3.sqlite_version}
    Path('results.json').write_text(json.dumps(output,indent=2,ensure_ascii=False)+'\n')
    print('DONE',output['physical_tables'],output['rows'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--domains',type=int,default=3000);args=p.parse_args();main(args.domains)
