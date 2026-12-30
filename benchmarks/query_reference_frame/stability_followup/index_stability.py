"""Controlled MiniLM batch/maintenance stability; no network. Synthetic Tool fixture."""
import argparse, collections, dataclasses, hashlib, json, os, pathlib, random, sys, time
ROOT=pathlib.Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument("--domains",type=int,default=900)
p.add_argument("--model",type=pathlib.Path,default=ROOT.parent/"model")
p.add_argument("--sql-dir",type=pathlib.Path,default=ROOT.parent/"sql")
p.add_argument("--output",type=pathlib.Path,required=True)
a=p.parse_args()
if not 30<=a.domains<=900:raise ValueError("30..900 test domains")
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT.parent/"deps"))
sys.path.insert(0,str(a.sql_dir.resolve()))
from sql_benchmark import generate, records_for, ALIAS, build_db, Case, execute, oracle, symbol_index
from mini_encoder import Encoder
import numpy as np
import psutil
def now():return time.perf_counter()
def hash_file(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def encode_batch(enc,texts,bs):
 t=now();x=np.concatenate([enc.encode(texts[i:i+bs]) for i in range(0,len(texts),bs)])
 return x,now()-t
def rank(matrix,queries):
 # Each query gets strictly the 4 registered eligible measures of its own domain.
 # Floating-score ties broken by stable local field ordering (same in every snapshot).
 m=matrix.reshape(-1,4,384)
 q=queries[:,None,:]
 scores=np.sum(m*q,axis=2,dtype=np.float32)
 ids=np.tile(np.arange(4),(len(queries),1))
 indices=np.lexsort((ids,-scores),axis=1)
 return indices,scores
def diff_rows(x,y):
 assert x.shape==y.shape and x.ndim==2
 dd=np.max(np.abs(x-y),axis=1)
 a,b=x.astype(np.float64),y.astype(np.float64)
 cos=(a*b).sum(axis=1)/(np.linalg.norm(a,axis=1)*np.linalg.norm(b,axis=1))
 cd=np.maximum(0.,1-cos)
 return {"rows":len(dd),"bit_equal":int(np.sum(np.all(x==y,axis=1))),"within_1e_6":int(np.sum(dd<=1e-6)),"within_2e_5":int(np.sum(dd<=2e-5)),"max_abs":float(np.max(dd)) if len(dd) else 0,"median_abs":float(np.median(dd)) if len(dd) else 0,"p95_abs":float(np.quantile(dd,.95)) if len(dd) else 0,"max_cosine_distance":float(np.max(cd)) if len(dd) else 0,"median_cosine_distance":float(np.median(cd)) if len(dd) else 0}
def compare_rank(xr,xs,yr,ys,mask=None):
 if mask is not None:xr,xs,yr,ys=xr[mask],xs[mask],yr[mask],ys[mask]
 score_diff=np.abs(xs-ys)
 def margin(r,s):
  return np.take_along_axis(s,r[:,:1],axis=1)[:,0]-np.take_along_axis(s,r[:,1:2],axis=1)[:,0]
 m1,m2=margin(xr,xs),margin(yr,ys)
 return {"scopes":len(xr),"whole_rank_equal":int(np.sum(np.all(xr==yr,axis=1))),"top1_equal":int(np.sum(xr[:,0]==yr[:,0])),"all_scores_equal":int(np.sum(np.all(xs==ys,axis=1))),"max_score_abs":float(score_diff.max()) if len(xr) else 0,"first_exact_ties":int(np.sum(m1==0)),"second_exact_ties":int(np.sum(m2==0)),"first_top2_margin_le_0_01":int(np.sum(m1<=.01)),"second_top2_margin_le_0_01":int(np.sum(m2<=.01))}
def edited_records(s,changed):
 rec=[r for r in records_for(s,revision=changed) if r.key in ALIAS]
 # Use unique actual domain context in documents, not artificial duplicate record IDs.
 # Identifier suffix binds actual independent scope; it is also present in the query.
 return [(r.idx,r.key,f"{r.document}; account reference {s.d:05}") for r in rec]
def custom(enc,items,width):
 # Same inference + normalization as previous encoder; explicitly control padding
 # and preserve exact token sequence and attention mask.
 def pad(x):return x+[0]*(width-len(x))
 arr={"input_ids":np.array([pad(e.ids) for e in items],dtype=np.int64),"attention_mask":np.array([pad(e.attention_mask) for e in items],dtype=np.int64),"token_type_ids":np.array([pad(e.type_ids) for e in items],dtype=np.int64)}
 out=enc.s.run(None,{k:v for k,v in arr.items() if k in enc.names})[0]
 mask=arr["attention_mask"][:,:,None].astype(np.float32)
 vec=(out*mask).sum(axis=1)/mask.sum(axis=1)
 return np.ascontiguousarray(vec/np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-12),dtype=np.float32)
def gate(db,domains,ranked,desired,cases,keys):
 # Authoritative knowledge/checked SQL, not vector scores, determines eligibility.
 # A conflicting top1 is explicit clarification. This tests a real decision
 # boundary and actual SQL, not just rank comparison.
 result=[];correct=clarify=wrong=0
 for d,c in enumerate(cases):
  k=keys[d][ranked[d,0]]
  if k!=desired[d]:
   result.append(("CLARIFY",None));clarify+=1
  else:
   v=execute(db,domains[d],c,k)
   want=oracle(domains[d],c,desired[d])
   if v==want:correct+=1
   else:wrong+=1
   result.append(("OK",v))
 return result,{"correct_sql":correct,"clarify":clarify,"wrong_sql":wrong}
def factors(enc,docs,domains):
 tokens=enc.tok.encode_batch(docs)
 groups=collections.defaultdict(list)
 for i,e in enumerate(tokens):groups[len(e.ids)].append(i)
 # One target per domain, rotate among the four real measure fields.
 variants={k:[] for k in ("same_batch","reordered_same_members","peer_replaced_same_length","padding_plus_8","duplicated_pair_batch4","single_fixed_padding")}
 base_vectors=[];meta=[];elapsed=collections.Counter()
 for d in range(domains):
  target=d*4+d%4
  rng=random.Random(99117+d*13)
  # Peers in another domain, same length as one another, distinct token IDs;
  # for the same-width comparison both use exactly same physical width.
  choices=[i for i in groups[len(tokens[target].ids)] if i//4!=d]
  if len(choices)<2:raise RuntimeError("insufficient independent equal-length peers")
  ia,ib=rng.sample(choices,2)
  if tokens[ia].ids==tokens[ib].ids:
   ib=next(i for i in choices if tokens[i].ids!=tokens[ia].ids)
  tar,peer,other=tokens[target],tokens[ia],tokens[ib]
  assert len(peer.ids)==len(other.ids)
  w=max(len(tar.ids),len(peer.ids))
  t=now();base=custom(enc,[tar,peer],w)[0];elapsed["base"]+=now()-t;base_vectors.append(base)
  plans={
   "same_batch":([tar,peer],w,0),
   "reordered_same_members":([peer,tar],w,1),
   "peer_replaced_same_length":([tar,other],w,0),
   "padding_plus_8":([tar,peer],w+8,0),
   "duplicated_pair_batch4":([tar,peer,tar,peer],w,0),
   "single_fixed_padding":([tar],w,0)}
  for k,(batch,width,j) in plans.items():
   t=now();v=custom(enc,batch,width)[j];elapsed[k]+=now()-t;variants[k].append(v)
  meta.append({"domain":d,"target":target,"peer_a":ia,"peer_b":ib,"width":w})
  if (d+1)%150==0:print("factor scopes",d+1,flush=True)
 base=np.asarray(base_vectors)
 out={}
 for k,rows in variants.items():
  rows=np.asarray(rows);diag=diff_rows(base,rows)
  dist=np.max(np.abs(rows-base),axis=1);worst=np.argsort(-dist)[:3]
  diag["inference_s"]=elapsed[k];diag["largest_examples"]=[dict(meta[i],max_abs=float(dist[i]),target_text=docs[meta[i]["target"]],peer_a_text=docs[meta[i]["peer_a"]],peer_b_text=docs[meta[i]["peer_b"]]) for i in worst if dist[i]>0]
  out[k]=diag
 return {"independent_targets":domains,"base_inference_s":elapsed["base"],"median_baseline_padding_width":float(np.median([x["width"] for x in meta])),"arms":out}
def run():
 t0=now();domains=[generate(d) for d in range(a.domains)]
 t=now();db,scale=build_db(domains);scale["create_verify_s"]=now()-t
 changed=set(range(0,a.domains,5))
 old_groups=[edited_records(s,False) for s in domains];new_groups=[edited_records(s,s.d in changed) for s in domains]
 old_flat=[r for g in old_groups for r in g];new_flat=[r for g in new_groups for r in g]
 keys=[[r[1] for r in g] for g in old_groups]
 assert [[r[:2] for r in g] for g in old_groups]==[[r[:2] for r in g] for g in new_groups]
 old_docs=[r[2] for r in old_flat];new_docs=[r[2] for r in new_flat]
 assert len(set(old_docs))==len(old_docs)==a.domains*4
 assert len(set(new_docs))==len(new_docs)
 delta=np.array([j for j,(x,y) in enumerate(zip(old_docs,new_docs)) if x!=y])
 rowmask=np.zeros(len(old_docs),dtype=bool);rowmask[delta]=True
 domainmask=np.array([d in changed for d in range(a.domains)])
 assert len(delta)==2*len(changed)
 print("physical",scale,"vector rows",len(old_docs),"changed",len(delta),flush=True)
 t=now();enc=Encoder(a.model);load_s=now()-t
 assert hash_file(a.model/"model.onnx")=="afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"
 assert hash_file(a.model/"tokenizer.json")=="da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"
 # Full old and full new snapshot, stable row order and same batch size.
 base,base_t=encode_batch(enc,old_docs,64);print("base encoded",base_t,flush=True)
 full,full_t=encode_batch(enc,new_docs,64);print("full encoded",full_t,flush=True)
 # Local update touches changed documents only; keep previous values of
 # untouched rows as overlay. Copy is charged separately from selective encode.
 changedvec,local_t=encode_batch(enc,[new_docs[j] for j in delta],64)
 t=now();local=base.copy();local[delta]=changedvec;copy_t=now()-t
 # Some batches change padding width after a single document update.
 old_tok=enc.tok.encode_batch(old_docs);new_tok=enc.tok.encode_batch(new_docs)
 widths=[(max(len(e.ids) for e in old_tok[i:i+64]),max(len(e.ids) for e in new_tok[i:i+64])) for i in range(0,len(old_docs),64)]
 # Query context unique by domain. Authoritative alias identical in each
 # revision, expected metric changes only in the 180 explicit revised scopes.
 qs=[f"recognized total; account reference {s.d:05}" for s in domains]
 q,q_t=encode_batch(enc,qs,64);q2,q2_t=encode_batch(enc,qs,64)
 t=now();r,s=rank(full,q);frozen_t=now()-t
 repeat=[]
 for _ in range(5):
  t=now();rr,ss=rank(full,q);cmp=compare_rank(r,s,rr,ss);cmp["rank_s"]=now()-t;repeat.append(cmp)
 requery_r,requery_s=rank(full,q2)
 rr,rs=rank(local,q)
 # Unknown query explores close candidates only; never execute it.
 amb_qs=[f"invoice amount; account reference {s.d:05}" for s in domains]
 aq,aq_t=encode_batch(enc,amb_qs,64);ar,ass=rank(full,aq);alr,als=rank(local,aq)
 desired=["order.net" if s.d in changed else "order.gross" for s in domains]
 # Independent policy exact aliases, absolute identity, selected case data
 # from independent per-domain row fixtures.
 for d,dom in enumerate(domains):
  recs=records_for(dom,revision=d in changed);mi,_=symbol_index(recs)
  hits=mi[d]["recognized total"]
  assert len(hits)==1 and next(x.key for x in recs if x.idx==hits[0])==desired[d]
 cases=[]
 for d,dom in enumerate(domains):
  rng=random.Random(773+d)
  valid_c={c[0]:c for c in dom.customers if c[3]=="active"}
  orders=[o for o in dom.orders if o[3]=="active" and o[1] in valid_c]
  choice=rng.choice(orders)
  cases.append(Case(d,"stability","recognized total","recognized total",desired[d],d,choice[2],valid_c[choice[1]][1],False,True,"registered",2,2))
 t=now();fg,fm=gate(db,domains,r,desired,cases,keys);full_gate_t=now()-t
 t=now();lg,lm=gate(db,domains,rr,desired,cases,keys);local_gate_t=now()-t
 assert fm["wrong_sql"]==lm["wrong_sql"]==0
 # A *pure exact alias* decision offers an independent semantic baseline; every legal request executes.
 t=now();symbol_sql=0
 for d,case in enumerate(cases):
  assert execute(db,domains[d],case,desired[d])==oracle(domains[d],case,desired[d])
  symbol_sql+=1
 symbol_t=now()-t
 decision={"full":fm,"local":lm,"same":sum(x==y for x,y in zip(fg,lg)),"same_revised":sum(fg[d]==lg[d] for d in changed),"same_unrevised":sum(fg[d]==lg[d] for d in range(a.domains) if d not in changed),"pure_symbol_correct_sql":symbol_sql,"full_gate_s":full_gate_t,"local_gate_s":local_gate_t,"symbol_sql_s":symbol_t}
 # Posthoc examples only after full independent cohort.
 disag=np.where(np.any(r!=rr,axis=1))[0];samples=[]
 for d in disag[:10]:
  samples.append({"domain":int(d),"changed":bool(domainmask[d]),"query":qs[d],"local_rank":[keys[d][i] for i in rr[d]],"full_rank":[keys[d][i] for i in r[d]],"local_scores":rs[d].tolist(),"full_scores":s[d].tolist(),"local_decision":lg[d],"full_decision":fg[d]})
 report={
 "fixture":{"scope_count":a.domains,"scale":scale,"actual_measure_vectors":len(base),"unique_document_texts":len(set(old_docs)),"changed_domains":len(changed),"changed_document_rows":len(delta),"unchanged_document_rows":int(np.sum(~rowmask)),"batch64_count":len(widths),"full_batches_width_changed":sum(i!=j for i,j in widths),"index_matrix_bytes":base.nbytes,"shared_model_bytes":sum(x.stat().st_size for x in a.model.glob("*") if x.is_file())},
 "timing":{"model_load_s":load_s,"full_initial_encode_s":base_t,"full_rebuild_encode_s":full_t,"local_delta_encode_s":local_t,"local_copy_and_patch_s":copy_t,"query_encode_s":q_t,"same_query_reencode_s":q2_t,"frozen_first_rank_s":frozen_t,"ambiguous_query_encode_s":aq_t},
 "frozen":{"five_replays":repeat,"same_query_batch_reencoded":diff_rows(q,q2),"same_query_rank":compare_rank(r,s,requery_r,requery_s)},
 "maintenance":{"all_local_vs_full":diff_rows(local,full),"changed_local_vs_full":diff_rows(local[rowmask],full[rowmask]),"unchanged_local_vs_full":diff_rows(local[~rowmask],full[~rowmask]),"unchanged_original_vs_full":diff_rows(base[~rowmask],full[~rowmask]),"unchanged_original_vs_local":diff_rows(base[~rowmask],local[~rowmask]),"ambiguous_query_rank":compare_rank(ar,ass,alr,als),"registered_query_rank":compare_rank(r,s,rr,rs),"registered_revised_scope_rank":compare_rank(r,s,rr,rs,domainmask),"registered_unrevised_scope_rank":compare_rank(r,s,rr,rs,~domainmask),"decision":decision,"posthoc_samples":samples}}
 print("maintenance done",report["maintenance"]["registered_query_rank"],decision,flush=True)
 report["factor_study"]=factors(enc,old_docs,a.domains)
 report["total_s"]=now()-t0
 report["rss_end_bytes"]=psutil.Process().memory_info().rss
 db.close()
 return report
result=run()
a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
print("done",a.output,result["total_s"],flush=True)
