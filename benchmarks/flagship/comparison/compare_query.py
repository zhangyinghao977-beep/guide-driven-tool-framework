"""Known-domain semantic query layer comparison on identical DuckDB fixtures.
Wren native MDL calculated relationship expressions + native RLS. Our existing
QueryService and verifier on DuckDB. No LLM, no external auth server, no workflow.
"""
import argparse, json,time,resource,sys,sqlite3,os
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(Path(os.environ.get('GUIDE_REPO',str(ROOT.parents[2]))).resolve()/'prototype'))
from expense_recon_example import populate,catalog,RELATION_TYPES,SOURCE
from graph_query import Graph,Grant,QueryService,client_order
import duckdb

def load_fixture(db,n):
    count=0
    for i in range(n):
        s=sqlite3.connect(":memory:");count+=populate(s,i)
        for name,columns in [('invoice','invoice_id INTEGER,amount INTEGER,company VARCHAR,month VARCHAR,status VARCHAR'),
                             ('attachment','id INTEGER,invoice_id INTEGER,tag VARCHAR'),('approval','id INTEGER,invoice_id INTEGER,state VARCHAR')]:
            table=f'expense_{name}_{i:04d}'
            vals=s.execute(f'SELECT * FROM {table}').fetchall()
            db.execute(f'CREATE TABLE {table}({columns})')
            # Single multirow statement to avoid unrelated driver round trips.
            q='('+','.join('?' for _ in vals[0])+')'
            db.execute(f'INSERT INTO {table} VALUES '+','.join(q for _ in vals),[v for row in vals for v in row])
        s.close()
    assert db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='main'").fetchone()[0]==n*3
    return count

def canonical_mdl(m):
    m["views"]=[
        {"name":"paid_invoices","statement":"SELECT invoice_id, amount, month FROM invoices WHERE status='paid'"},
        {"name":"verified_invoices","statement":"SELECT invoice_id, amount, month FROM invoices WHERE status='paid' AND attachment_matches>0 AND approval_matches>0"}
    ]
    return m

def compare(arm,n):
    start=time.perf_counter()
    if arm=='wren':
        from wren_smoke import mdl,ctx
    imported=time.perf_counter()
    db=duckdb.connect(':memory:',config={'threads':1})
    rows=load_fixture(db,n);prepared=time.perf_counter()
    fields=frozenset(k for k,v in SOURCE['objects'].items() if k.startswith("field.expense.") and v['kind']=='field')
    counts=Counter();expected_counts=Counter();errors=[];setup=0.;run=0.;sql_len=0;samples={}
    for i in range(n):
        name,company,month,action,metric,expected=(
            ('a_jan','A','2026-01','reconcile','verified',159+2*i),
            ('a_feb','A','2026-02','reconcile','verified',98+2*i),
            ('b_summary','B','2026-01','summary','paid',890+2*i),
            ('a_summary','A','2026-01','summary','paid',559+2*i),
            ('b_reconcile','B','2026-01','reconcile','verified',90+2*i),
        )[i%5]
        expected_counts[name]+=1
        t=time.perf_counter()
        try:
            if arm=='wren':
                # Native session property is assigned by the trusted test
                # fixture; the user's SQL does not choose its own property.
                c=ctx(canonical_mdl(mdl(i,protected=True)),frozenset({('company',f"'{company}'")}))
                setup+=time.perf_counter()-t;t=time.perf_counter()
                view="verified_invoices" if action=="reconcile" else "paid_invoices"
                q=f"SELECT SUM(amount) FROM {view} WHERE month='{month}'"
                plan=c.transform_sql(q)
                actual=db.execute(plan).fetchone()[0]
            else:
                g=Graph(catalog(i),relation_types=RELATION_TYPES).seal()
                sid=f"scenario.expense.{action}";mid=f"metric.expense.{metric}"
                grant=Grant(fields,(company,),frozenset({mid}),frozenset({'dimension.expense.total'}),frozenset())
                service=QueryService(db,g,grants={'fixture_actor':grant},allowed_scenarios={sid})
                setup+=time.perf_counter()-t;t=time.perf_counter()
                req={'metric_term':g.node(mid)['aliases'][0],'dimension_term':'总计','month':month}
                reply=service.query(f'q-{i}',req,client_order(f'q-{i}',req,g,sid),'fixture_actor',sid)
                actual=reply['rows'][0]['value'] if reply['status']=='CONFIRMED' else reply
                plan=service.audit[-1]['sql'] or ''
            run+=time.perf_counter()-t
            sql_len+=len(plan)
            if actual==expected:counts[name]+=1
            elif len(errors)<12:errors.append({'domain':i,'name':name,'actual':str(actual),'expected':expected})
            if name not in samples:samples[name]={'domain':i,'value':actual,'expected':expected,'expanded_sql_length':len(plan)}
        except Exception as e:
            if len(errors)<12:errors.append({'domain':i,'name':name,'error':str(e)[:500]})
    end=time.perf_counter()
    print(json.dumps({'arm':arm,'physical_tables':3*n,'rows':rows,'independent_requests':n,'expected':dict(expected_counts),'correct':dict(counts),
                      'correct_total':sum(counts.values()),'errors':errors,'setup_s':round(setup,4),'query_plan_execute_s':round(run,4),
                      'import_s':round(imported-start,4),'db_setup_s':round(prepared-imported,4),'whole_test_s':round(end-start,4),
                      'mean_expanded_sql_chars':round(sql_len/n,2),'peak_rss_mib':round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),
                      'samples':samples},ensure_ascii=False,default=str))
    db.close()

def controls():
    from wren_smoke import mdl,ctx
    db=duckdb.connect(':memory:',config={'threads':1});load_fixture(db,1)
    out={}
    # Native row rule: missing required property errors before execution.
    for label,props,query in (
       ('missing_property',None,"SELECT SUM(amount) FROM invoices WHERE month='2026-01' AND status='paid'"),
       ('a_summary',frozenset({('company',"'A'")}),"SELECT SUM(amount) FROM invoices WHERE month='2026-01' AND status='paid'"),
       ('conflicting_requested_company',frozenset({('company',"'A'")}),"SELECT SUM(amount) FROM invoices WHERE company='B' AND month='2026-01' AND status='paid'"),
       ('a_reconcile_registered',frozenset({('company',"'A'")}),"SELECT SUM(amount) FROM verified_invoices WHERE month='2026-01'"),
       ('a_reconcile_raw_join',frozenset({('company',"'A'")}),"SELECT SUM(i.amount) FROM invoices i JOIN attachments a ON i.invoice_id=a.invoice_id JOIN approvals p ON i.invoice_id=p.invoice_id WHERE i.month='2026-01' AND i.status='paid' AND a.tag='receipt' AND p.state='accepted'"),
       ('a_reconcile_missing_approval',frozenset({('company',"'A'")}),"SELECT SUM(amount) FROM invoices WHERE month='2026-01' AND status='paid' AND attachment_matches>0"),
    ):
        try:
            sql=ctx(canonical_mdl(mdl(protected=True)),props).transform_sql(query)
            out[label]={'executed':True,'value':db.execute(sql).fetchone()[0]}
        except Exception as e:out[label]={'executed':False,'message':str(e)[:500]}
    print(json.dumps(out,ensure_ascii=False));db.close()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('arm',choices=['native','wren','controls']);p.add_argument('--domains',type=int,default=3000);a=p.parse_args()
    if a.arm=='controls':controls()
    else:compare(a.arm,a.domains)
