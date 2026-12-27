import json,base64
from wren_core import SessionContext
import duckdb
from pathlib import Path
import sys,os
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(Path(os.environ.get("GUIDE_REPO",str(ROOT.parents[2]))).resolve()/"prototype"))
from expense_recon_example import populate
def model(name,physical,cols,pk):
    return {'name':name,'tableReference':{'catalog':'memory','schema':'main','table':physical},'primaryKey':pk,'columns':[{'name':x,'type':t,'isCalculated':False,'notNull':True} for x,t in cols]}
def mdl(d=0,protected=False):
    m=model('invoices',f'expense_invoice_{d:04d}',[('invoice_id','INTEGER'),('amount','INTEGER'),('company','VARCHAR'),('month','VARCHAR'),('status','VARCHAR')],'invoice_id')
    a=model('attachments',f'expense_attachment_{d:04d}',[('id','INTEGER'),('invoice_id','INTEGER'),('tag','VARCHAR')],'id')
    p=model('approvals',f'expense_approval_{d:04d}',[('id','INTEGER'),('invoice_id','INTEGER'),('state','VARCHAR')],'id')
    for n,t,r,expr in [('attachment','attachments','invoice_attachment',"SUM(CASE WHEN attachment.tag = 'receipt' THEN 1 ELSE 0 END)"),('approval','approvals','invoice_approval',"SUM(CASE WHEN approval.state = 'accepted' THEN 1 ELSE 0 END)")]:
        m['columns'].append({'name':n,'type':t,'relationship':r})
        m['columns'].append({'name':n+'_matches','type':'INTEGER','isCalculated':True,'expression':expr})
    if protected:
        m['rowLevelAccessControls']=[{'name':'company_scope','condition':'company = @company','requiredProperties':[{'name':'company','required':True}]}]
    return {'catalog':'wren','schema':'public','models':[m,a,p],
            'relationships':[{'name':'invoice_attachment','models':['invoices','attachments'],'joinType':'ONE_TO_MANY','condition':'invoices.invoice_id = attachments.invoice_id'},
                             {'name':'invoice_approval','models':['invoices','approvals'],'joinType':'ONE_TO_MANY','condition':'invoices.invoice_id = approvals.invoice_id'}],
            'views':[],'dataSource':'DUCKDB'}
def ctx(m,props=None):
    return SessionContext(base64.b64encode(json.dumps(m).encode()).decode(),properties=props,data_source="DUCKDB")
def fill(db,i):
    # identical rows generated in SQLite, copy to DuckDB without using engine results as oracle.
    import sqlite3
    s=sqlite3.connect(':memory:');populate(s,i)
    for name,columns in [('invoice','invoice_id INTEGER,amount INTEGER,company VARCHAR,month VARCHAR,status VARCHAR'),('attachment','id INTEGER,invoice_id INTEGER,tag VARCHAR'),('approval','id INTEGER,invoice_id INTEGER,state VARCHAR')]:
        table=f'expense_{name}_{i:04d}'
        vals=s.execute(f'SELECT * FROM {table}').fetchall()
        db.execute(f'CREATE TABLE {table}({columns})')
        db.executemany(f'INSERT INTO {table} VALUES ({",".join("?" for _ in vals[0])})',vals)
    s.close()
if __name__=='__main__':
    db=duckdb.connect();fill(db,0)
    c=ctx(mdl())
    for q in ["SELECT SUM(amount) FROM invoices WHERE company='A' AND month='2026-01' AND status='paid' AND attachment_matches>0 AND approval_matches>0", "SELECT SUM(i.amount) FROM invoices i JOIN attachments a ON i.invoice_id=a.invoice_id JOIN approvals p ON i.invoice_id=p.invoice_id WHERE i.company='A' AND i.month='2026-01' AND i.status='paid' AND a.tag='receipt' AND p.state='accepted'"]:
        try:
            sql=c.transform_sql(q);print(sql);print(db.execute(sql).fetchall())
        except Exception as e: print(type(e).__name__,str(e))
    for props in ({'company':'A'}, {'company':['A']},None):
        try:
            c=ctx(mdl(protected=True),props)
            sql=c.transform_sql("SELECT SUM(amount) FROM invoices WHERE month='2026-01' AND status='paid'");print(props,sql,db.execute(sql).fetchall())
        except Exception as e:print(props,type(e).__name__,str(e)[:300])
