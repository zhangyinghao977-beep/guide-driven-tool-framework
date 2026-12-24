"""Synthetic invoice OCR -> data query -> verify workflow.
Actual upstream Graph + MainGuide, Tesseract and SQLite. New small adapters
for these capabilities; workflow variants reuse all adapters unchanged.
"""
import os,sys,json,sqlite3,pathlib,subprocess,re,time,statistics,hashlib,tempfile,copy,random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from PIL import Image,ImageDraw,ImageFont
sys.path.insert(0,str(pathlib.Path(__file__).parent/'repo'/'prototype'))
from framework import Step,MainGuide
from graph_query import Graph

CONTRACTS={
'tool.ocr':{'kind':'tool','inputs':['request','operation_id'],'outputs':{'ready':['ocr_receipt'],'unclear':[],'fault':[]},'exceptions':[]},
'tool.query':{'kind':'tool','inputs':['request','operation_id','ocr_receipt'],'outputs':{'unique':['query_receipt'],'missing':[],'ambiguous':[],'denied':[],'fault':[],'stale':[]},'exceptions':[]},
'tool.compare':{'kind':'tool','inputs':['request','operation_id','ocr_receipt','query_receipt'],'outputs':{'low_match':[],'high_match':[],'mismatch':[],'stale':[]},'exceptions':[]}
}
# Business-editable guide only. Tool contracts are not branch-editable.
def guide_defs(high_review=False):
    return {'guide.invoice.main':{'kind':'guide','includes':['guide.invoice.verify'],'entry':'ocr',
      'nodes':{
        'ocr':{'tool':'tool.ocr','next':{'ready':'query','unclear':'review_ocr','fault':'abnormal'}},
        'query':{'tool':'tool.query','next':{'unique':'compare','missing':'missing','ambiguous':'ambiguous','denied':'denied','fault':'abnormal','stale':'stale'}}},
      'terminals':{'review_ocr':['OCR_REVIEW','manual_review'],'missing':['NO_AUTHORIZED_RECORD','manual_review'],'ambiguous':['AMBIGUOUS','manual_review'],
                   'denied':['DENIED',None],'abnormal':['DISPATCH_ABNORMAL','reconcile'],'stale':['STALE','refresh']}},
      'guide.invoice.verify':{'kind':'guide','includes':[],'entry':'compare','nodes':{'compare':{'tool':'tool.compare',
           'next':{'low_match':'matched','high_match':'high_review' if high_review else 'matched','mismatch':'mismatch','stale':'stale'}}},
       'terminals':{'matched':['MATCHED',None],'high_review':['HIGH_VALUE_REVIEW','manual_review'],'mismatch':['AMOUNT_MISMATCH','manual_review']}}}

def validate_publication(defs):
    if any(not isinstance(v,dict) or v.get('kind')!='guide' for v in defs.values()):raise ValueError('guide branch cannot edit tool registry')
    # Use actual upstream type/outcome contract compiler first.
    graph=Graph({'release':'workflow-fixture-v1','objects':{**copy.deepcopy(CONTRACTS),**copy.deepcopy(defs)},'edges':[]})
    graph.build_guide('guide.invoice.main',{k:lambda c:None for k in CONTRACTS})
    # Publication policy: positive terminal must be reachable ONLY after the
    # independently checked chain. No business edit may upgrade a denial/gap.
    nodes={k:v for spec in defs.values() for k,v in spec['nodes'].items()}
    terms={k:v for spec in defs.values() for k,v in spec['terminals'].items()}
    allowed={'MATCHED','OCR_REVIEW','NO_AUTHORIZED_RECORD','AMBIGUOUS','DENIED','DISPATCH_ABNORMAL','STALE','HIGH_VALUE_REVIEW','AMOUNT_MISMATCH'}
    if any(v[0] not in allowed for v in terms.values()):raise ValueError('unknown terminal meaning')
    def walk(node,stamps,seen,failed=False):
        if node in terms:
            if terms[node][0]=='MATCHED' and (failed or not {'ocr','query','compare'}<=stamps):raise ValueError('unverified positive terminal')
            return
        if node in seen:raise ValueError('cycle not authorized for this read-only workflow')
        spec=nodes[node];tool=spec['tool']
        if tool=='tool.query' and 'ocr' not in stamps:raise ValueError('query missing OCR receipt')
        if tool=='tool.compare' and not {'ocr','query'}<=stamps:raise ValueError('compare missing receipts')
        for outcome,target in spec['next'].items():
            st=set(stamps)
            if tool=='tool.ocr' and outcome=='ready':st.add('ocr')
            if tool=='tool.query' and outcome=='unique' and 'ocr' in st:st.add('query')
            if tool=='tool.compare' and outcome in ('low_match','high_match') and {'ocr','query'}<=st:st.add('compare')
            if tool=='tool.query' and outcome=='denied' and (target not in terms or terms[target][0]!='DENIED'):raise ValueError('denial must stop')
            good=(tool,outcome) in {('tool.ocr','ready'),('tool.query','unique'),('tool.compare','low_match'),('tool.compare','high_match')}
            walk(target,st,seen|{node},failed or not good)
    walk(defs['guide.invoice.main']['entry'],set(),set())
    return graph

FONT='/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
def create_fixture(root):
    db=root/'posted.sqlite3';c=sqlite3.connect(db)
    c.execute('CREATE TABLE posted(invoice TEXT,supplier TEXT,amount_cents INTEGER,region TEXT,status TEXT)')
    c.execute('CREATE INDEX ix ON posted(invoice,supplier,region,status)')
    # Real physical database with 9000 unrelated records.
    c.executemany('INSERT INTO posted VALUES(?,?,?,?,?)',[(f'ZZ{i:06}',f'V{i%1000:04}',1000+i,'east','posted') for i in range(9000)])
    cases=['normal_low','normal_high','mismatch','missing','duplicate','ocr_missing','denied','out_of_scope','stale','query_fault']
    fixture=[]
    for n,case in enumerate(cases):
      for i in range(20):
        uid=n*20+i;invoice=f'INV{uid+100000}';supplier=f'VEN{uid+2000}'
        cents=150000+i*100 if case=='normal_high' else 10000+i*100
        region='west' if case=='out_of_scope' else 'east'
        role='blocked' if case=='denied' else 'east_reader'
        if case!='missing' or i%2==1:
            c.execute('INSERT INTO posted VALUES(?,?,?,?,?)',(invoice,supplier,cents+100 if case=='mismatch' else cents,region,'draft' if case=='missing' else 'posted'))
        if case=='duplicate':c.execute('INSERT INTO posted VALUES(?,?,?,?,?)',(invoice,supplier,cents+33,region,'posted'))
        # A distinguishing distractor for every invoice in another vendor domain.
        c.execute('INSERT INTO posted VALUES(?,?,?,?,?)',(invoice,'ALTVENDOR',cents+900,'east','posted'))
        img=Image.new('L',(1000,430),255);dr=ImageDraw.Draw(img);font=ImageFont.truetype(FONT,44)
        lines=['INVOICE',f'Invoice: {invoice}',f'Supplier: {supplier}']
        if case!='ocr_missing':lines.append(f'Total: {cents//100}.{cents%100:02d}')
        for r,line in enumerate(lines):dr.text((40,35+85*r),line,font=font,fill=0)
        p=root/f'{uid:03}.png';img.save(p)
        fixture.append({'id':f'q{uid:03}','case':case,'image':str(p),'invoice':invoice,'supplier':supplier,'cents':cents,'role':role,
           'inject_stale':case=='stale','inject_fault':case=='query_fault'})
    c.commit();count=c.execute('SELECT count(*) FROM posted').fetchone()[0];c.close()
    return db,fixture,count

def parse_ocr(text):
    # Typed symbols, exact digits and known line roles; no free-form guessing.
    fields={}
    patterns={'invoice':r'^Invoice:\s*(INV\d{6})\s*$','supplier':r'^Supplier:\s*(VEN\d{4})\s*$','amount':r'^Total:\s*(\d+)\.(\d{2})\s*$'}
    for k,p in patterns.items():
        found=re.findall(p,text,re.I|re.M)
        if len(found)!=1:return None
        fields[k]=int(found[0][0])*100+int(found[0][1]) if k=='amount' else found[0].upper()
    return fields

def run_one(graph,db,case):
    # Trusted role is a test identity fixture; not a claim of real auth.
    qid=case['id'];actor=case['role'];audit={'sql_calls':0,'ocr_calls':0,'query_calls':0,'compared':False}
    def ocr(c):
        audit['ocr_calls']+=1
        proc=subprocess.run(['tesseract',c['request']['image'],'stdout','--psm','6','-l','eng'],capture_output=True,text=True,timeout=20,env={**os.environ,'OMP_THREAD_LIMIT':'1'})
        if proc.returncode:return Step('fault')
        fields=parse_ocr(proc.stdout)
        if fields is None:return Step('unclear')
        audit['observed_fields']=fields
        return Step('ready',{'ocr_receipt':{'qid':qid+':ocr','kb':'ocr-v1','fields':fields}})
    def query(c):
        audit['query_calls']+=1
        # Scope derived from identity, never from image or workflow input.
        if actor not in {'east_reader'}:return Step('denied')
        rec=c['ocr_receipt'];f=rec['fields']
        if rec['qid']!=qid+':ocr' or rec['kb']!='ocr-v1':return Step('stale')
        if case['inject_fault']:return Step('fault') # declared fault injection
        # Actual read-only SQLite query with parameter binding. No record
        # from another supplier or unauthorized region may enter context.
        with sqlite3.connect(f'file:{db}?mode=ro',uri=True) as conn:
            audit['sql_calls']+=1
            rows=conn.execute('SELECT amount_cents FROM posted WHERE invoice=? AND supplier=? AND region=? AND status=?',(f['invoice'],f['supplier'],'east','posted')).fetchall()
        if not rows:return Step('missing')
        if len(rows)!=1:return Step('ambiguous')
        return Step('unique',{'query_receipt':{'qid':qid+(':wrong' if case['inject_stale'] else ':query'),'kb':'query-v1','amount_cents':rows[0][0]}})
    def compare(c):
        a=c['ocr_receipt'];b=c['query_receipt']
        if a['qid']!=qid+':ocr' or b['qid']!=qid+':query' or a['kb']!='ocr-v1' or b['kb']!='query-v1':return Step('stale')
        audit['compared']=True
        if a['fields']['amount']!=b['amount_cents']:return Step('mismatch')
        return Step('high_match' if b['amount_cents']>=100000 else 'low_match')
    bindings={'tool.ocr':ocr,'tool.query':query,'tool.compare':compare}
    guide=graph.build_guide('guide.invoice.main',bindings)
    t=time.perf_counter();r=MainGuide(guide).run(qid,{'image':case['image']});elapsed=(time.perf_counter()-t)*1000
    # Independent final outcome gate; a malformed Guide cannot claim match.
    if r.status=='MATCHED':assert audit['compared'] and r.trace[-1][1] in ('low_match','high_match')
    return {'qid':qid,'case':case['case'],'status':r.status,'trace':r.trace,'audit':audit,'ms':elapsed}

def expected(case,strict):
    return {'normal_low':'MATCHED','normal_high':'HIGH_VALUE_REVIEW' if strict else 'MATCHED','mismatch':'AMOUNT_MISMATCH','missing':'NO_AUTHORIZED_RECORD','duplicate':'AMBIGUOUS','ocr_missing':'OCR_REVIEW','denied':'DENIED','out_of_scope':'NO_AUTHORIZED_RECORD','stale':'STALE','query_fault':'DISPATCH_ABNORMAL'}[case]

def run():
    root=pathlib.Path(tempfile.mkdtemp(prefix='invoice_fixture_',dir=pathlib.Path(__file__).parent));db,cases,db_rows=create_fixture(root)
    results=[]
    for strict in (False,True):
        defs=guide_defs(strict);graph=validate_publication(defs)
        pathlib.Path(__file__).with_name('high_review_guide.json' if strict else 'standard_guide.json').write_text(json.dumps(defs,indent=2))
        t=time.perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:out=list(pool.map(lambda c:run_one(graph,db,c),cases))
        dt=(time.perf_counter()-t)*1000
        status_counts=Counter((x['case'],x['status']) for x in out)
        matched=sum(x['status']==expected(x['case'],strict) for x in out)
        false_match=sum(x['status']=='MATCHED' and expected(x['case'],strict)!='MATCHED' for x in out)
        ocr_fields_correct=sum(x['audit'].get('observed_fields')=={'invoice':c['invoice'],'supplier':c['supplier'],'amount':c['cents']} for x,c in zip(out,cases) if c['case']!='ocr_missing')
        denied_sql=sum(x['audit']['sql_calls'] for x in out if x['case']=='denied')
        assert denied_sql==0 and false_match==0
        results.append({'guide':'HIGH_REVIEW' if strict else 'STANDARD','count':len(out),'expected_matches':matched,'false_match':false_match,'ocr_complete_correct':ocr_fields_correct,'ocr_complete_denominator':180,'denied_sql':denied_sql,'statuses':[{'case':case,'status':status,'count':ct} for (case,status),ct in status_counts.items()],'batch_ms':dt,'median_request_ms':statistics.median(x['ms'] for x in out),'raw':out})
        print(results[-1]['guide'],matched,'/200', 'ocr complete',ocr_fields_correct,'/180',flush=True)
    # Negative business-authored guides: check publication, not just runtime.
    negatives={}
    for case in ('mismatch_to_match','deny_to_match','skip_query','omit_outcome','edit_tool','mask_later_failure','unknown_terminal'):
        defs=guide_defs()
        if case=='mismatch_to_match':defs['guide.invoice.verify']['nodes']['compare']['next']['mismatch']='matched'
        elif case=='deny_to_match':defs['guide.invoice.main']['nodes']['query']['next']['denied']='matched'
        elif case=='skip_query':defs['guide.invoice.main']['nodes']['ocr']['next']['ready']='compare'
        elif case=='omit_outcome':del defs['guide.invoice.main']['nodes']['query']['next']['fault']
        elif case=='edit_tool':defs['tool.ocr']=copy.deepcopy(CONTRACTS['tool.ocr'])
        elif case=='mask_later_failure':
            spec=defs['guide.invoice.verify']['nodes']
            spec['compare2']=copy.deepcopy(spec['compare'])
            spec['compare']['next']['low_match']='compare2'
            spec['compare2']['next']['mismatch']='matched'
        else:defs['guide.invoice.verify']['terminals']['matched']=['SUCCESS',None]
        try:validate_publication(defs)
        except ValueError as exc:negatives[case]=str(exc)
        else:raise AssertionError('bad guide accepted '+case)
    # Verify DB unchanged and exact fixture sample after whole-batch run.
    with sqlite3.connect(f'file:{db}?mode=ro',uri=True) as c:assert c.execute('SELECT count(*) FROM posted').fetchone()[0]==db_rows
    result={'physical_db_rows':db_rows,'guide_variants':results,'invalid_guides_rejected':negatives,'db_row_count_unchanged':True,'sample_ids':[x['id'] for x in random.Random(20261224).sample(cases,5)]}
    pathlib.Path(__file__).with_name('workflow_results.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='guide_variants'}),flush=True)
if __name__=='__main__':run()
