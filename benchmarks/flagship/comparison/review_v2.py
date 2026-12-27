"""Repeat independent observations against the supplied fictional v2 demo."""
import argparse, json,sys
from collections import Counter
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('--cases',type=int,default=3000);a=p.parse_args()
sys.path.insert(0,str(a.source.resolve()))
sys.dont_write_bytecode=True
from base.slots import AppendOnlyLog,ResumableLifecycle
from dlc.auth_epoch import TupleEpochAuth
from dlc.invoice_sql import build_synthetic_recon_db,reconcile_amounts,inspect_ocr_quality
from dlc.scoped_jargon import ScopedJargonLayer
from dlc.dual_axis_receipt import evaluate_dual_axis
from dlc.idempotent_readback import IdempotentAttachmentService
from run_demo import run_all_acts
c=Counter();samples={}
def obs(name,i,ok,value):
 if ok:
  c[name]+=1
  if i==0:samples[name]=value
for i in range(a.cases):
 q=f'q-{i}'
 lc=ResumableLifecycle(AppendOnlyLog());wo={'company':'CompanyB'}
 lc.start(q,'finance_b',wo,{'host','client','user'});wo['company']='tampered'
 obs('original_snapshot_fixed',i,lc.log.for_question(q)[0]['detail']['workorder']['company']=='CompanyB',lc.log.for_question(q)[0])
 rev=lc.pause(q,'host','reconcile','ambiguous',True)
 try:lc.resume(q,'unrelated',rev,'reconcile',{})
 except PermissionError:obs('unrelated_actor_rejected',i,True,'AUTH_DENIED')
 lc.resume(q,'client',rev,'reconcile',{'company':'CompanyA'})
 obs('client_can_resume_business_axis',i,lc.state(q)=='RUNNING',lc.log.for_question(q)[-1])
 lc.pause(q,'host','materials','missing');lc.finish(q,'client')
 obs('finish_from_paused_by_client',i,lc.state(q)=='FINISHED',lc.log.for_question(q)[-1])
 try:lc.start(q,'finance_b',{})
 except ValueError:obs('same_id_restart_fixed',i,True,'QUESTION_ID_ALREADY_EXISTS')
 auth=TupleEpochAuth({'clerk_a':{('CompanyA','summary')},'finance_b':{('CompanyB','detail')}},[])
 db=build_synthetic_recon_db()
 try:
  trace=[];db.set_trace_callback(trace.append)
  deny=reconcile_amounts(db,auth,auth.precheck('clerk_a','CompanyA','detail')['receipt'],'CompanyA')
  obs('denied_sql_fixed',i,deny['status']=='AUTH_DENIED' and not trace,deny)
  fake={'actor':'finance_b','company':'CompanyB','action':'detail','epoch':1}
  out=reconcile_amounts(db,auth,fake,'CompanyB')
  obs('receipt_not_bound_to_authenticated_caller',i,out['exists_safe_sum']==159,out)
 finally:db.close()
 reg=ScopedJargonLayer({'有效订单':'baseline'},{'owner_a':{'team_a'},'owner_b':{'team_b'}})
 snap=reg.snapshot
 reg.submit_feedback('owner_a','team_a','有效订单','paid','ev-a',snap,0)
 stale=reg.submit_feedback('owner_a','team_a','有效订单','old-writer','ev-a2',snap,0)
 obs('stale_alias_version_fixed',i,stale['status']=='VERSION_CONFLICT',stale)
 reg.submit_feedback('owner_b','team_b','有效订单','secret','ev-b',snap,0)
 cross=reg.resolve('有效订单',caller_visible_scopes={'team_a'})
 obs('cross_scope_definition_redacted',i,any(x.get('redacted') and 'definition' not in x and 'evidence_ref' not in x for x in cross['candidates']),cross)
 obs('hidden_scope_name_still_exposed',i,any(x.get('scope')=='team_b' for x in cross['candidates']),cross)
 reg.submit_feedback('owner_a','team_a','有效订单','newdef','ev-a2',snap,1)
 obs('prior_local_alias_not_retained',i,reg.resolve('有效订单','team_a',{'team_a'})['version']==2 and len(reg._aliases)==2,reg.resolve('有效订单','team_a',{'team_a'}))
 bad=inspect_ocr_quality({'invoice_id':'x','confidence':float('nan'),'amount':100})
 obs('nan_rejected_fixed',i,bad['status']=='OCR_REVIEW',bad)
 spec={'i':{'status':'verified','material_version':'v2','target':'erp'}}
 rec={'item_id':'i','material_version':'v2','target':'erp'}
 rr=evaluate_dual_axis(spec,[rec,rec])
 obs('duplicate_receipt_fixed',i,not rr['batch_verified'],rr)
 svc=IdempotentAttachmentService()
 try:
  svc.upload_with_idem(q,'k1','h1','t1')
  wrong=svc.readback(q,'k1','h-wrong','t1')
  obs('readback_hash_fixed',i,wrong['kind']=='key_conflict',wrong)
  svc.upload_with_idem(q,'k2','h2','t2')
  r=svc.readback(q,'k1','h1','t1')
  obs('same_qid_distinct_operations_conflated',i,r['kind']=='duplicate_detected',r)
 finally:svc.close()
print(json.dumps({'cases_per_control':a.cases,'original_results_match':run_all_acts()==json.loads((a.source/'results.json').read_text()),'observed':dict(c),'samples':samples},ensure_ascii=False,indent=2))
