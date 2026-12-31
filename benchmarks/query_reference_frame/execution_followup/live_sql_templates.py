"""SQL template reuse under changing source data (independent synthetic study)."""
from __future__ import annotations
import argparse, json, sqlite3, sys, time, statistics
from dataclasses import dataclass, replace
from pathlib import Path
from collections import defaultdict, Counter
p=argparse.ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--domains',type=int,default=3000);p.add_argument('--output',type=Path,default=Path('results.json'));a=p.parse_args()
sys.path.insert(0,str(a.repo.resolve()/'prototype'))
from framework import MainGuide, Guide, Node, Step
from request_ledger import RequestLedger
from sql_scope import Reader, typed, conjunction, ScopeViolation
M='202612'; P='202611'
@dataclass(frozen=True)
class Q:
    table:str; company:int=1; month:str=M; date_field:str='document_month'
    measure:str='net'; exclude_refund:bool=True; kb_version:int=1; allowed:bool=True
    @property
    def shape(self): return (self.table,self.date_field,self.measure,self.exclude_refund)
    @property
    def params(self): return (self.company,self.month)+( (0,) if self.exclude_refund else () )

def draft(q):
    sql=f'SELECT SUM("i"."{q.measure}") AS value FROM "{q.table}" "i" WHERE "i"."company" = ? AND "i"."{q.date_field}" = ?'
    if q.exclude_refund: sql+=' AND "i"."refund" = ?'
    return sql,q.params

def verify(q,compiled):
    # Reuses the actual base parser. Expected structural/typed contract is
    # derived independently from current registered fixture and grant, not draft().
    eq=lambda field,value:('eq',('i',field),('param',typed(value)))
    filters=[eq('company',q.company),eq(q.date_field,q.month)]
    if q.exclude_refund: filters.append(eq('refund',0))
    contract=('sum',('i',q.measure),None,(q.table,'i'),(),conjunction(filters),None,None)
    if Reader(*compiled).statement()!=contract: raise ScopeViolation('scope differs from current approved contract')

def oracle(raw,q):
    idx=2 if q.date_field=='document_month' else 3
    col=4 if q.measure=='net' else 5
    vals=[r[col] for r in raw if r[1]==q.company and r[idx]==q.month and (not q.exclude_refund or r[6]==0)]
    return sum(vals) if vals else None

def run(db,q,log,arm,qid):
    out={}; counts=Counter(); elapsed={}
    def auth(ctx):
        return Step('ok' if q.allowed else 'deny')
    def propose(ctx):
        t=time.perf_counter_ns()
        mode='construct'
        if arm=='template':
            entry=log.get(q.shape)
            if entry is not None:
                compiled=(entry,q.params); mode='reuse'
            else:
                compiled=draft(q); mode='miss_construct'
        else: compiled=draft(q)
        elapsed['proposal_ns']=time.perf_counter_ns()-t
        return Step('ok',{'compiled':compiled,'mode':mode})
    def inspect(ctx):
        t=time.perf_counter_ns(); compiled=ctx['compiled']; mode=ctx['mode']
        try: verify(q,compiled)
        except ScopeViolation:
            counts['rejected_templates']+=1
            # untrusted history cannot grant access or define current semantics.
            if mode!='reuse': return Step('deny')
            compiled=draft(q); verify(q,compiled);mode='rejected_construct'
        elapsed['verify_ns']=time.perf_counter_ns()-t
        return Step('ok',{'compiled':compiled,'mode':mode})
    def execute(ctx):
        t=time.perf_counter_ns(); value=db.execute(*ctx['compiled']).fetchone()[0];elapsed['sql_ns']=time.perf_counter_ns()-t
        counts['source_queries']+=1
        out.update(value=value,mode=ctx['mode'],sql=ctx['compiled'][0],params=ctx['compiled'][1])
        return Step('ok')
    g=Guide('auth',{'auth':Node(auth,{'ok':'propose','deny':'denied'}),'propose':Node(propose,{'ok':'inspect'}),'inspect':Node(inspect,{'ok':'execute','deny':'denied'}),'execute':Node(execute,{'ok':'done'})},{'done':('DELIVERED',None),'denied':('DENIED',None)})
    status=MainGuide(g).run(qid,{'questionid':qid,'kb_version':q.kb_version}).status
    return status,out,counts,elapsed

def main():
    db=sqlite3.connect(':memory:',cached_statements=0); ledger=RequestLedger()
    metrics=defaultdict(lambda: defaultdict(Counter)); times=defaultdict(lambda:defaultdict(list)); stage=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    sizes=[]; samples={}; historical_rows=0; current_rows=0; start=time.perf_counter()
    for i in range(a.domains):
        t=f'invoice_{i}'; q=Q(t); actor=f'user{i%120}'; qid=ledger.begin(actor,str(i),'amount_query',{'intent':'current amount'})
        # 28 initial lines: qualified, refunds, alternate date role, alternate tenant.
        raw=[]
        for j in range(28):
            company=1 if j<20 else 2
            doc=M if j%4!=0 else P; post=M if j%3!=0 else P
            refund=int(j%5==0)
            val=100+i%13+j*7
            raw.append((j,company,doc,post,val,val+17,refund))
        db.execute(f'CREATE TABLE "{t}"(id INTEGER PRIMARY KEY, company INTEGER,document_month TEXT,posted_month TEXT,net INTEGER,gross INTEGER,refund INTEGER)')
        db.executemany(f'INSERT INTO "{t}" VALUES (?,?,?,?,?,?,?)',raw);historical_rows+=len(raw)
        base_sql=draft(q); verify(q,base_sql)
        old_value=db.execute(*base_sql).fetchone()[0];assert old_value==oracle(raw,q)
        # Historical log SQL only, no saved result rows. An unrelated executed
        # template demonstrates explicit shape lookup, not natural-language recognition.
        other2=replace(q,measure='gross',date_field='posted_month')
        decoy=draft(other2);verify(other2,decoy);assert db.execute(*decoy).fetchone()[0]==oracle(raw,other2)
        log={q.shape:base_sql[0],other2.shape:draft(other2)[0]}
        sizes.append(sum(len(s.encode()) for s in log.values()))
        assert ledger.materials(actor,qid)[1]=={'intent':'current amount'}
        def cohort(name,req,log_override=None,unchanged_request=False,stale_shape=False):
            logs=log if log_override is None else log_override
            exp=oracle(raw,req) if req.allowed else None
            for arm in (['fresh','template'] if i%2==0 else ['template','fresh']):
                ts=time.perf_counter_ns()
                status,out,cnts,parts=run(db,req,logs,arm,qid)
                times[name][arm].append(time.perf_counter_ns()-ts)
                c=metrics[name][arm];c.update(cnts)
                for k,v in parts.items():stage[name][arm][k].append(v)
                if req.allowed:
                    assert status=='DELIVERED' and out['value']==exp and cnts['source_queries']==1
                    c['correct']+=1;c[out['mode']]+=1
                else:
                    assert status=='DENIED' and cnts['source_queries']==0 and not out
                    c['correct']+=1;c['denied']+=1
                if i==0: samples.setdefault(name,{})[arm]={'status':status,**out}
            if unchanged_request:
                # Separate negative control: force-current request, return historical numeric result.
                # Even when number coincides, no fresh-read evidence exists.
                b=metrics[name]['historical_result'];b['numeric_equal' if old_value==exp else 'numeric_wrong']+=1
                b['no_current_read_evidence']+=1
                if i==0: samples[name]['historical_result']={'value':old_value,'actual':exp}
            if stale_shape:
                # Separate bypass: reuse old SQL structure without independent gate,
                # rebinding only current company and month. Run read-only on synthetic data.
                sql,params=base_sql[0],(req.company,req.month,0)
                v=db.execute(sql,params).fetchone()[0]
                b=metrics[name]['unchecked_template'];b['numeric_equal' if v==exp else 'numeric_wrong']+=1
                try: verify(req,(sql,params))
                except ScopeViolation: b['would_be_blocked']+=1
                else: raise AssertionError('stale structure accepted')
        cohort('no_data_change',q,unchanged_request=True)
        # Real SQLite mutations, with independent Python row state. Choose actual
        # matching record: j=1 and j=2 qualify at snapshot zero.
        row=(100,1,M,M,1000+i%31,1100+i%31,0)
        db.execute(f'INSERT INTO "{t}" VALUES (?,?,?,?,?,?,?)',row);raw.append(row)
        cohort('insert_current',q,unchanged_request=True)
        idx=next(k for k,r in enumerate(raw) if r[0]==1)
        row=raw[idx];new=row[:4]+(row[4]+901,row[5]+901,row[6]);raw[idx]=new
        db.execute(f'UPDATE "{t}" SET net=?,gross=? WHERE id=?',(new[4],new[5],1))
        cohort('update_current',q,unchanged_request=True)
        raw=[r for r in raw if r[0]!=2];db.execute(f'DELETE FROM "{t}" WHERE id=?',(2,))
        cohort('delete_current',q,unchanged_request=True)
        current_rows+=len(raw)
        cohort('new_month_same_structure',replace(q,month=P))
        cohort('new_company_authorized',replace(q,company=2))
        cohort('kb_version_unrelated_change',replace(q,kb_version=2))
        # Same shape can still be safely reused after a new knowledge version:
        # re-check current contract, not just a blanket version equality.
        cohort('changed_metric',replace(q,measure='gross',kb_version=2),stale_shape=True)
        cohort('changed_date_role',replace(q,date_field='posted_month',kb_version=2),stale_shape=True)
        cohort('changed_refund_policy',replace(q,exclude_refund=False,kb_version=2),stale_shape=True)
        # No re-execution, even with a previously valid log.
        cohort('revoked_before_execution',replace(q,allowed=False))
        # Explicit intentionally wrong index assignment: verify then regenerate.
        req=replace(q,measure='gross',kb_version=2)
        badlog=dict(log,**{});badlog[req.shape]=base_sql[0]
        cohort('misindexed_history',req,badlog,stale_shape=True)
        if i%250==249:db.commit()
    db.commit()
    result={'domains_per_cohort':a.domains,'physical_tables':a.domains,'rows_initial':historical_rows,'rows_final':current_rows,'actual_source_mutations_each':a.domains,'cohorts':{k:{m:dict(v) for m,v in arms.items()} for k,arms in metrics.items()},'median_total_us':{k:{m:round(statistics.median(v)/1000,3) for m,v in arms.items()} for k,arms in times.items()},'median_stage_us':{k:{m:{s:round(statistics.median(v)/1000,3) for s,v in stages.items()} for m,stages in arms.items()} for k,arms in stage.items()},'median_history_sql_text_bytes_per_domain':statistics.median(sizes),'sample_first_domain':samples,'runtime_s':round(time.perf_counter()-start,3),'python':sys.version,'sqlite':sqlite3.sqlite_version}
    a.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k not in ('sample_first_domain','median_stage_us')},indent=2))
    ledger.close();db.close()

if __name__=='__main__':main()
