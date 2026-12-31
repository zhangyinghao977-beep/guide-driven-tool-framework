"""Controlled cache reuse study; no company system or data."""
from __future__ import annotations
import argparse, json, sqlite3, sys, time, statistics
from pathlib import Path
from dataclasses import dataclass, replace
from collections import defaultdict, Counter
p=argparse.ArgumentParser()
p.add_argument('--repo',type=Path,required=True)
p.add_argument('--domains',type=int,default=3000)
p.add_argument('--output',type=Path,default=Path('results.json'))
a=p.parse_args()
sys.path.insert(0,str(a.repo.resolve()/'prototype'))
from framework import MainGuide, Guide, Node, Step
from request_ledger import RequestLedger
from recovery_ledger import canonical
M='202612'; P='202611'
@dataclass(frozen=True)
class Q:
    actor:str; company:int; table:str; date:str='document_date'; month:str=M
    refund:str='all'; n:int=10; force:bool=False; age:int=60; ttl:int=1800; max_age:int|None=None
    allowed:bool=True; detail_allowed:bool=True
    @property
    def signature(self): return (self.actor,self.company,self.table,self.date,self.month,self.refund)
    @property
    def fresh_enough(self):
        # Configurable server TTL; caller may request tighter freshness, not expand server max.
        return not self.force and 0<=self.age<min(self.ttl,self.max_age if self.max_age is not None else self.ttl)

def base_rows():
    rows=[]
    for v in range(20):
        vendor=f'V{v:02}'
        # V00..09 top by gross, V10..19 top when refund excluded.
        rows.append((1,vendor,M,M,0,10+v))
        rows.append((1,vendor,M,M,1,200-v if v<10 else 1))
        # Row outside document-month cache can enter via posting-date or prior month.
        rows.append((1,vendor,P,M,0,500+v))
        # Other company same natural keys, different amounts.
        rows.append((2,vendor,M,M,0,900+v))
    return rows

def sql_rank(db,q,limit=None):
    assert q.date in ('document_date','posted_date') and q.refund in ('all','no')
    where='company=? AND '+q.date+'=?'+(' AND refunded=0' if q.refund=='no' else '')
    sql=f'SELECT vendor,SUM(amount) total FROM "{q.table}" WHERE {where} GROUP BY vendor ORDER BY total DESC,vendor ASC LIMIT ?'
    n=q.n if limit is None else limit
    return db.execute(sql,(q.company,q.month,n+1)).fetchall()

def oracle(raw,q):
    idx=2 if q.date=='document_date' else 3
    totals=defaultdict(int)
    for company,vendor,d,p,r,amt in raw:
        if company==q.company and (d if idx==2 else p)==q.month and (q.refund=='all' or r==0):
            totals[vendor]+=amt
    z=sorted(totals.items(),key=lambda r:(-r[1],r[0]))
    return z[:q.n],len(z)>q.n

def detail_rank(raw,q):
    # independent SQLite aggregation of the cached material, instead of
    # sharing the expected-answer Python oracle.
    conn=sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE material(company,vendor,document_date,posted_date,refunded,amount)')
    conn.executemany('INSERT INTO material VALUES (?,?,?,?,?,?)',raw)
    z=sql_rank(conn,replace(q,table='material'))
    conn.close()
    return z[:q.n],len(z)>q.n

def run(db,q,rank,detail,arm,qid,hot_db=None):
    receipt={}
    calls=[0]; local_sql=[0]
    def auth(ctx):
        return Step('ok' if q.allowed else 'deny')
    def route(ctx):
        # All arms respect current simulated authorization and cache owner/company.
        # Naive negative control intentionally treats fresh age+actor/company/table
        # as sufficient for rank reuse, ignoring date/refunds and prefix size.
        fresh=q.fresh_enough
        same_identity=q.signature[:3]==rank['signature'][:3]
        mode='live'
        if fresh and same_identity:
            if arm=='ttl_only': mode='rank'
            elif rank['signature']==q.signature and (q.n==rank['k'] or arm in ('coverage','hot') and (q.n<=len(rank['rows']) or not rank['more'])):
                mode='rank'
            elif arm in ('coverage','hot') and detail is not None and q.detail_allowed and detail['scope']==(q.actor,q.company,q.table,q.date,q.month):
                # Complete raw rows for this date universe, with refund and amount
                # fields; new refund filter is a subset. No claim about other months/date axes.
                mode='detail'
        return Step(mode,{'mode':mode})
    def deliver(ctx):
        mode=ctx['mode']
        if mode=='live':
            calls[0]+=1; z=sql_rank(db,q); rows=z[:q.n]; more=len(z)>q.n; version=2
        elif mode=='rank':
            rows=rank['rows'][:q.n]; more=len(rank['rows'])>q.n or rank['more']; version=1
        else:
            local_sql[0]+=1; version=1
            if arm=='hot':
                z=sql_rank(hot_db,q); rows,more=z[:q.n],len(z)>q.n
            else:
                rows,more=detail_rank(detail['rows'],q)
        receipt.update(rows=rows,more=more,version=version,mode=mode,age=q.age if version==1 else 0)
        return Step('ok')
    g=Guide('auth',{'auth':Node(auth,{'ok':'route','deny':'denied'}),'route':Node(route,{'live':'deliver','rank':'deliver','detail':'deliver'}),'deliver':Node(deliver,{'ok':'done'})},{'denied':('DENIED',None),'done':('DELIVERED',None)})
    status=MainGuide(g).run(qid,{'questionid':qid}).status
    return status,receipt,calls[0],local_sql[0]

def main():
    db=sqlite3.connect(':memory:'); hot_db=sqlite3.connect(':memory:'); ledger=RequestLedger(); raw1=base_rows()
    raw2=raw1+[(1,'NEW',M,M,0,9999)]
    assert oracle(raw1,Q('x',1,'x',n=4,refund='no'))[0][0][0]=='V19'
    assert oracle(raw1,Q('x',1,'x',n=4))[0][0][0]=='V00'
    metrics=defaultdict(lambda:defaultdict(Counter)); elapsed=defaultdict(lambda:defaultdict(list))
    size=defaultdict(list); sample={}; start=time.perf_counter()
    # All cohorts run on the same fixture separately. Each has its own denominator.
    for i in range(a.domains):
        table=f'cache_{i}'; actor=f'actor{i%120}'; q=Q(actor,1,table)
        db.execute(f'CREATE TABLE "{table}"(company INTEGER,vendor TEXT,document_date TEXT,posted_date TEXT,refunded INTEGER,amount INTEGER)')
        db.executemany(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?)',raw1)
        original=sql_rank(db,q)
        rank={'signature':q.signature,'k':10,'rows':original[:10],'more':len(original)>10}
        # Complete scoped raw query against the actual database at snapshot 1.
        detail={'scope':(actor,1,table,'document_date',M),'rows':db.execute(f'SELECT company,vendor,document_date,posted_date,refunded,amount FROM "{table}" WHERE company=? AND document_date=?',(1,M)).fetchall()}
        hot_db.execute(f'CREATE TABLE "{table}"(company INTEGER,vendor TEXT,document_date TEXT,posted_date TEXT,refunded INTEGER,amount INTEGER)')
        hot_db.executemany(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?)',detail['rows'])
        size['rank'].append(len(canonical(rank).encode()))
        size['detail'].append(len(canonical(detail).encode()))
        db.execute(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?)',raw2[-1])
        qid=ledger.begin(actor,str(i),'cache_study',{'request':'rank supplier'})
        cohorts={
           'same_top10':(q,False),
           'top4_from_top10':(replace(q,n=4),False),
           'top15_rank_only':(replace(q,n=15),False),
           'top15_full_detail':(replace(q,n=15),True),
           'no_refund_rank_only':(replace(q,n=4,refund='no'),False),
           'no_refund_full_detail':(replace(q,n=4,refund='no'),True),
           'changed_date_axis':(replace(q,date='posted_date',n=4),True),
           'changed_month':(replace(q,month=P,n=4),True),
           'force_current':(replace(q,force=True),True),
           'expired_30min':(replace(q,age=1800),True),
           'configured_ttl_10min':(replace(q,ttl=600,age=601),True),
           'caller_max_age_5min':(replace(q,max_age=300,age=301),True),
           'configured_ttl_60min':(replace(q,ttl=3600,age=1800),True),
           'other_company':(replace(q,company=2),True),
           'denied_current_permission':(replace(q,allowed=False),True),
           'detail_access_denied':(replace(q,refund='no',n=4,detail_allowed=False),True),
        }
        for name,(req,have_detail) in cohorts.items():
            for arm in ('ttl_only','exact','coverage','hot'):
                t=time.perf_counter_ns()
                status,res,network,local=run(db,req,rank,detail if have_detail else None,arm,qid,hot_db)
                elapsed[name][arm].append(time.perf_counter_ns()-t)
                count=metrics[name][arm]
                count['source_queries']+=network;count['local_queries']+=local
                if not req.allowed:
                    assert status=='DENIED' and network==0 and not res
                    count['correct']+=1;count['denied']+=1;continue
                assert status=='DELIVERED'
                version=res['version']
                exp=oracle(raw1 if version==1 else raw2,req)
                ok=(res['rows'],res['more'])==exp and (req.fresh_enough or version==2)
                count['correct' if ok else 'wrong']+=1
                count[res['mode']]+=1
                count['snapshot_'+str(version)]+=1
                if arm!='ttl_only': assert ok,(name,arm,res,exp)
                if i==0: sample.setdefault(name,{})[arm]={'mode':res['mode'],'version':version,'top':res['rows'][0] if res['rows'] else None,'count':len(res['rows']),'has_more':res['more'],'correct':ok}
        if i%250==249: db.commit()
    db.commit(); hot_db.commit()
    result={'domains_per_cohort':a.domains,'physical_tables':a.domains,'rows_v1':len(raw1)*a.domains,'rows_v2':len(raw2)*a.domains,'hot_cache_tables':a.domains,'hot_cache_rows':40*a.domains,'source_db_page_bytes':db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0],'hot_cache_page_bytes':hot_db.execute('PRAGMA page_count').fetchone()[0]*hot_db.execute('PRAGMA page_size').fetchone()[0],
       'cohorts':{k:{arm:dict(v) for arm,v in arms.items()} for k,arms in metrics.items()},
       'median_us':{k:{arm:round(statistics.median(v)/1000,3) for arm,v in arms.items()} for k,arms in elapsed.items()},
       'median_serialized_cache_bytes':{k:statistics.median(v) for k,v in size.items()},'sample_first_domain':sample,
       'runtime_s':round(time.perf_counter()-start,3),'python':sys.version,'sqlite':sqlite3.sqlite_version}
    a.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('sample_first_domain','median_us')},indent=2))
    ledger.close();db.close();hot_db.close()

if __name__=='__main__': main()
