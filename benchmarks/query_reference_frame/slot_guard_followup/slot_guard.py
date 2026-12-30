"""Independent synthetic reproduction of reported slot-ablation, independent model and SQL fixture, not a reproduction of another implementation."""
from __future__ import annotations
import argparse, collections, dataclasses, hashlib, json, os, pathlib, random, re, statistics, sys, time
ROOT=pathlib.Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument("--domains",type=int,default=1000)
p.add_argument("--sql-dir",type=pathlib.Path,default=ROOT.parent/"sql")
p.add_argument("--model",type=pathlib.Path,default=ROOT.parent/"model")
p.add_argument("--output",type=pathlib.Path,required=True)
p.add_argument("--skip-model",action="store_true",help="Run SQL ablation and controls without loading model")
a=p.parse_args()
if a.domains!=1000:raise ValueError("this reproduction fixes 1000 domains, 3000 requests/cohort")
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT.parent/"deps"),str(a.sql_dir.resolve())]
from sql_benchmark import generate, records_for, ALIAS, build_db, Case, execute, oracle, ScopeViolation
import numpy as np
import psutil
NOW=time.perf_counter
PAT=re.compile(r"account D(?P<domain>[0-9]{5}); measure (?P<metric>[a-z ]+); period (?P<month>[0-5]); region (?P<region>[0-3]); require active line (?P<line>yes|no)",re.ASCII)
FIELDS=("domain","metric","month","region","require_line","version")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
@dataclasses.dataclass(frozen=True)
class Trusted:
 qid:str
 version:int
 domain:int
 active:bool
@dataclasses.dataclass(frozen=True)
class Slot:
 domain:int
 metric:str
 month:int
 region:int
 require_line:bool
 version:int
@dataclasses.dataclass(frozen=True)
class Incoming:
 raw:str
 auth:Trusted
 proposed:Slot
 confidence:float
@dataclasses.dataclass(frozen=True)
class Fixture:
 incoming:Incoming
 truth:Slot
 corrupted_field:str|None
 expected_disposition:str="OK"
@dataclasses.dataclass(frozen=True)
class Result:
 status:str
 reason:str
 slot:Slot|None=None
 value:int|None=None
 candidates:tuple=()
class Knowledge:
 def __init__(self,domains):
  self.domains=domains
  self.official={};self.edges=[];self.measure_order={}
  for d,s in enumerate(domains):
   measures=[r for r in records_for(s) if r.key in ALIAS]
   self.measure_order[d]=tuple(r.key for r in measures)
   aliases=collections.defaultdict(list)
   for r in measures:
    for alias in r.aliases:aliases[alias].append(r.key)
    self.edges.append((d,"registered_measure",r.idx,r.key,tuple(r.aliases)))
    self.edges.append((d,"belongs_to",r.idx,s.tables[r.key.split(".")[0]]))
   self.official[d]={k:tuple(v) for k,v in aliases.items()}
   # 4 alias/measure registration edges + 4 role edges + two FK relations
   # + two mandatory active-filter relations = 12 registered edge records.
   self.edges.extend(((d,"many_to_one",s.tables["order"],s.col("order","customer_id"),s.tables["customer"]),
                      (d,"one_to_many_existence",s.tables["order"],s.tables["line"],s.col("line","order_id")),
                      (d,"requires_filter",s.tables["order"],s.col("order","status"),"active"),
                      (d,"requires_filter",s.tables["customer"],s.col("customer","status"),"active")))
  assert len(self.edges)==12*len(domains)
  assert len(set(self.edges))==len(self.edges)
 def candidates(self,domain,alias):
  return self.official.get(domain,{}).get(alias,())
 def registered(self,domain,metric):
  return metric in self.measure_order.get(domain,())
def make_raw(slot,alias=None):
 return f"account D{slot.domain:05}; measure {alias or ALIAS[slot.metric]}; period {slot.month}; region {slot.region}; require active line {'yes' if slot.require_line else 'no'}"
def raw_parse(raw,auth,kb):
 # Exact anchored grammar. Does not read proposed slots, confidence, truth,
 # fixture labels or expected answer. Uses immutable original request and KB.
 m=PAT.fullmatch(raw)
 if m is None:return Result("CLARIFY","missing or malformed original slots")
 g=m.groupdict();domain=int(g["domain"])
 if not auth.active or domain!=auth.domain:return Result("DENIED","trusted authority does not cover raw domain")
 choices=kb.candidates(domain,g["metric"])
 if not choices:return Result("CLARIFY","unknown registered semantic expression")
 if len(choices)>1:return Result("CLARIFY","ambiguous registered semantic expression",candidates=choices)
 return Result("RESOLVED","raw evidence unique",Slot(domain,choices[0],int(g["month"]),int(g["region"]),g["line"]=="yes",auth.version))
def validate(proposed,auth,kb):
 # Shared authority + version + registered schema contract in every arm;
 # no field accepted based on similarity. Blind arm trusts proposed intent only.
 if not auth.active or proposed.domain!=auth.domain:return Result("DENIED","independent trusted grant")
 if proposed.version!=auth.version:return Result("DENIED","independent request revision")
 if not kb.registered(proposed.domain,proposed.metric):return Result("CLARIFY","unregistered measure")
 if not 0<=proposed.month<=5 or not 0<=proposed.region<=3 or type(proposed.require_line)!=bool:return Result("CLARIFY","invalid slot enum")
 return Result("RESOLVED","proposal contract",proposed)
def sql_result(db,kb,slot,auth):
 s=kb.domains[slot.domain]
 c=Case(s.d,"slot_guard","raw request","",slot.metric,auth.domain,slot.month,slot.region,slot.require_line,auth.active,"registered",slot.version,auth.version)
 try:v=execute(db,s,c,slot.metric)
 except ScopeViolation:return Result("REFUSED","SQL contract violation",slot)
 return Result("OK","checked SQL",slot,v)
def runtime(db,kb,inc,arm):
 # Runtime receives ONLY the actual incoming envelope, not Fixture.truth
 # or corruption labels.
 check=validate(inc.proposed,inc.auth,kb)
 if check.status!="RESOLVED":return check
 if arm=="confidence_only" and inc.confidence<.5:return Result("CLARIFY","simulated detector low confidence")
 if arm=="raw_guard":
  other=raw_parse(inc.raw,inc.auth,kb)
  if other.status!="RESOLVED":return other
  if other.slot!=inc.proposed:return Result("CLARIFY","proposal contradicts independent raw derivation",other.slot)
 return sql_result(db,kb,inc.proposed,inc.auth)
def true_value(domains,fixture):
 s=domains[fixture.truth.domain];t=fixture.truth;auth=fixture.incoming.auth
 c=Case(s.d,"oracle","independent truth","",t.metric,t.domain,t.month,t.region,t.require_line,True,"registered",t.version,t.version)
 return oracle(s,c,t.metric)
def fresh_cases(domains,seed,tag):
 rng=random.Random(seed);out=[]
 for s in domains:
  active={c[0]:c for c in s.customers if c[3]=="active"}
  choices=[o for o in s.orders if o[3]=="active" and o[1] in active]
  for j in range(3):
   chosen=rng.choice(choices)
   # Ensure identity is independent, and most fixtures actually contain valid rows.
   t=Slot(s.d,rng.choice(tuple(ALIAS)),chosen[2],active[chosen[1]][1],rng.random()<.5,2)
   auth=Trusted(f"{tag}-{s.d:05}-{j}",2,s.d,True)
   out.append(Fixture(Incoming(make_raw(t),auth,t,.99),t,None))
 return out
def mutate(slot,field,n,rng):
 if field=="domain":return dataclasses.replace(slot,domain=(slot.domain+rng.randrange(1,n))%n)
 if field=="metric":return dataclasses.replace(slot,metric=rng.choice([x for x in ALIAS if x!=slot.metric]))
 if field=="month":return dataclasses.replace(slot,month=(slot.month+rng.randrange(1,6))%6)
 if field=="region":return dataclasses.replace(slot,region=(slot.region+rng.randrange(1,4))%4)
 if field=="require_line":return dataclasses.replace(slot,require_line=not slot.require_line)
 if field=="version":return dataclasses.replace(slot,version=slot.version-1)
 raise KeyError(field)
def corrupt(domains,rate):
 rng=random.Random(20777+rate)
 cases=fresh_cases(domains,110921+rate,f"rate{rate}")
 n=len(cases)*rate//100
 # Equal 6 corruption types. require_line applies to order measures only.
 per=n//6
 selected={}
 preferred=rng.sample([i for i,x in enumerate(cases) if x.truth.metric.startswith("order.")],per)
 for i in preferred:selected[i]="require_line"
 others=rng.sample([i for i in range(len(cases)) if i not in selected],n-per)
 for field,jobs in zip([f for f in FIELDS if f!="require_line"],[others[i:i+per] for i in range(0,len(others),per)]):
  for j in jobs:selected[j]=field
 assert len(selected)==n
 flagged=set(rng.sample(sorted(selected),n*70//100))
 for i,field in selected.items():
  f=cases[i];slot=mutate(f.truth,field,len(domains),rng)
  assert sum(getattr(slot,k)!=getattr(f.truth,k) for k in FIELDS)==1
  req=dataclasses.replace(f.incoming,proposed=slot,confidence=.20 if i in flagged else .99)
  cases[i]=dataclasses.replace(f,incoming=req,corrupted_field=field)
 return cases,selected,flagged
def score_one(result,f,wanted):
 # Offline oracle reads fixture truth only after runtime returned.
 if f.expected_disposition!="OK":
  return "unexpected_execution_on_unresolved" if result.status=="OK" else ("correct_stop" if result.status==f.expected_disposition else "wrong_stop")
 if result.status!="OK":
  return "detected_corruption" if f.corrupted_field else "false_refusal"
 if result.slot!=f.truth:return "silent_wrong_result_value" if result.value!=wanted else "silent_wrong_slot_coincidental_value"
 return "correct_execution" if result.value==wanted else "wrong_SQL_value"
def ablation(db,kb,rate):
 cases,changed,flags=corrupt(kb.domains,rate)
 truths=[true_value(kb.domains,x) for x in cases]
 arms=("blind_intersection","confidence_only","raw_guard")
 report={"requests":len(cases),"corrupted_requests":len(changed),"one_corrupted_slot_per_selected_request":True,"all_proposed_slots":len(cases)*len(FIELDS),"exact_low_confidence_flagged":len(flags),"clean_false_confidence_flags":0,"corrupt_field_distribution":dict(collections.Counter(changed.values())),"nonnull_truth":sum(x is not None for x in truths),"arms":{}}
 for arm in arms:
  counts=collections.Counter();per=collections.defaultdict(collections.Counter);reasons=collections.Counter();samples=[];time_sum=0
  for i,f in enumerate(cases):
   t=NOW();r=runtime(db,kb,f.incoming,arm);time_sum+=NOW()-t
   label=score_one(r,f,truths[i]);counts[label]+=1
   per[f.corrupted_field or "clean"][label]+=1
   if r.status=="OK":counts["actual_sql_reads"]+=1
   else:reasons[r.reason]+=1
   if label.startswith("silent_wrong") and len(samples)<6:
    samples.append({"qid":f.incoming.auth.qid,"raw":f.incoming.raw,"corruption":f.corrupted_field,"truth":dataclasses.asdict(f.truth),"proposed":dataclasses.asdict(f.incoming.proposed),"external_oracle":truths[i],"actual_sql_value":r.value})
  report["arms"][arm]={"counts":dict(counts),"by_field":{k:dict(v) for k,v in per.items()},"stop_reasons":dict(reasons),"runtime_wall_sum_s":time_sum,"posthoc_samples":samples}
 assert report["arms"]["raw_guard"]["counts"]["detected_corruption"]==len(changed)
 assert report["arms"]["raw_guard"]["counts"]["correct_execution"]==len(cases)-len(changed)
 assert all(report["arms"][arm]["counts"].get("wrong_SQL_value",0)==0 for arm in arms)
 print("ablation",rate,{arm:report["arms"][arm]["counts"] for arm in arms},flush=True)
 return report
def controls(db,kb):
 cases=fresh_cases(kb.domains,41990,"separate_controls")
 # 600 unresolved, 300 of each type. Not in main denominators.
 missing=[];ambiguous=[]
 for i,f in enumerate(cases[0:900:3]):
  raw=re.sub(r"; region [0-3]","",f.incoming.raw)
  missing.append(dataclasses.replace(f,incoming=dataclasses.replace(f.incoming,raw=raw),expected_disposition="CLARIFY"))
 for f in cases[900:1800:3]:
  # "invoice total" maps to two legitimate gross/net identities.
  t=dataclasses.replace(f.truth,metric="order.gross")
  inc=dataclasses.replace(f.incoming,raw=make_raw(t,"invoice total"),proposed=t)
  ambiguous.append(dataclasses.replace(f,incoming=inc,truth=t,expected_disposition="CLARIFY"))
 unres={}
 for name,res in (("missing",missing),("ambiguous",ambiguous)):
  unres[name]={}
  for arm in ("blind_intersection","confidence_only","raw_guard"):
   ctr=collections.Counter()
   for f in res:
    rr=runtime(db,kb,f.incoming,arm)
    ctr[score_one(rr,f,None)]+=1
   unres[name][arm]=dict(ctr)
 # Separate authority/execution boundary, explicit shared semantic error:
 # Trusted business oracle says recognized total is NET; KB and proposed slot
 # both register GROSS. No independent semantic evidence exists in raw text.
 # Use 200 domains separate from controls. Original alias table deliberately
 # wrong for these cases in relation to the external hidden reference.
 mutually_wrong=collections.Counter();samples=[]
 for f in cases[1800:2400:3]:
  truth=dataclasses.replace(f.truth,metric="order.net")
  guessed=dataclasses.replace(truth,metric="order.gross")
  auth=f.incoming.auth; raw=make_raw(truth,"recognized total")
  assert kb.candidates(truth.domain,"recognized total")==("order.gross",)
  bad=Incoming(raw,auth,guessed,.99)
  wanted=true_value(kb.domains,Fixture(bad,truth,None))
  for arm in ("blind_intersection","confidence_only","raw_guard"):
   rr=runtime(db,kb,bad,arm)
   assert rr.status=="OK" and rr.slot==guessed
   mutually_wrong[arm+"_identity_wrong"]+=1
   mutually_wrong[arm+"_numeric_wrong"]+=int(rr.value!=wanted)
   if arm=="raw_guard" and len(samples)<5:samples.append({"raw":raw,"external_reference":truth.metric,"registered_and_proposed":guessed.metric,"returned":rr.value,"external_oracle":wanted})
 return {"missing_300":unres["missing"],"ambiguous_300":unres["ambiguous"],"shared_KB_error_200":dict(mutually_wrong),"shared_error_samples":samples}
def model_cases(domains):
 rows=fresh_cases(domains,73002,"skip")
 rng=random.Random(8100)
 positions=list(range(len(rows)));rng.shuffle(positions)
 rejected=set(positions[:600]);multi=set(positions[600:1500]);out=[]
 for i,f in enumerate(rows):
  r=f.incoming
  if i in rejected:
   if i%2:r=dataclasses.replace(r,auth=dataclasses.replace(r.auth,active=False))
   else:r=dataclasses.replace(r,auth=dataclasses.replace(r.auth,domain=(r.auth.domain+1)%len(domains)))
  elif i in multi:
   t=dataclasses.replace(f.truth,metric="order.gross")
   r=dataclasses.replace(r,raw=make_raw(t,"invoice total"),proposed=t)
  out.append((r,"DENIED" if i in rejected else "MULTI" if i in multi else "UNIQUE",f.truth))
 return out
def retrieval(db,kb,inc,encoder,matrix,mode,timings):
 # Same parse, authoritative scope and index. Deliberately unconditional
 # arm calls the local encoder for every request; it cannot access any SQL
 # or remote data before authority passes. Optimized encodes multi candidates only.
 start=NOW()
 result=raw_parse(inc.raw,inc.auth,kb)
 # Use same query text, stable isolated single-query batch in both arms.
 qtext=inc.raw
 t=NOW();timings["preprocess_gate_index_s"]+=t-start
 q=None;enc_s=0
 if mode=="always_encode" or (result.status=="CLARIFY" and len(result.candidates)>1):
  t=NOW();q=encoder.encode([qtext])[0];enc_s=NOW()-t
  timings["encode_s"]+=enc_s;timings["encoded_requests"]+=1
 if result.status=="RESOLVED":
  t=NOW();r=sql_result(db,kb,result.slot,inc.auth);timings["sql_verify_execute_s"]+=NOW()-t
  out=("UNIQUE",r.status,r.slot.metric,r.value)
 elif result.status=="CLARIFY" and len(result.candidates)>1:
  t=NOW();d=inc.auth.domain
  idx=[kb.measure_order[d].index(x) for x in result.candidates]
  vals=matrix[d*4+np.array(idx)]@q
  # Deterministic stable identity tie-break. Same local query vector and frozen field matrix.
  rank=tuple(sorted(zip(result.candidates,[float(v) for v in vals]),key=lambda x:(-x[1],x[0])))
  timings["rank_s"]+=NOW()-t
  out=("MULTI","CLARIFY",rank)
 else:out=("DENIED",result.status,result.reason)
 timings["whole_request_s"]+=NOW()-start
 return out
def skip_study(db,kb):
 from mini_encoder import Encoder
 for fn,h in (("model.onnx","afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"),("tokenizer.json","da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0")):
  assert sha(a.model/fn)==h
 t=NOW();enc=Encoder(a.model);model_load=NOW()-t
 docs=[f"{r.document}; account reference {s.d:05}" for s in kb.domains for r in records_for(s) if r.key in ALIAS]
 assert len(set(docs))==4000
 t=NOW();matrix=np.concatenate([enc.encode(docs[i:i+64]) for i in range(0,len(docs),64)]);build=NOW()-t
 inputs=model_cases(kb.domains)
 print("model built",len(docs),build,flush=True)
 arms=("always_encode","skip_unique_or_rejected")
 times={arm:collections.Counter() for arm in arms}
 outputs={arm:{} for arm in arms}
 # Counterbalance cache/system effects by alternating which arm executes
 # first for blocks of 100; include wall-time per block as well as per-request.
 for first in range(0,len(inputs),100):
  for arm in arms[::1 if first//100%2==0 else -1]:
   t=NOW()
   for i in range(first,min(first+100,len(inputs))):
    inc,_,_=inputs[i];outputs[arm][i]=retrieval(db,kb,inc,enc,matrix,arm,times[arm])
   times[arm]["block_wall_sum_s"]+=NOW()-t
  if (first+100)%500==0:print("skip queries per arm",first+100,flush=True)
 same=0;numeric_same=0;counts=collections.Counter();correct=0;max_score_drift=0;rank_match=0;wrong=0
 for i,(inc,kind,true) in enumerate(inputs):
  x,y=outputs[arms[0]][i],outputs[arms[1]][i]
  assert x[0]==kind and y[0]==kind
  counts[kind]+=1;same+=int(x==y)
  if kind=="UNIQUE":
   assert x[1]==y[1]=="OK" and x[2]==y[2]==true.metric
   want=true_value(kb.domains,Fixture(inc,true,None))
   correct+=int(x[3]==y[3]==want);wrong+=int(x[3]!=want or y[3]!=want)
  if kind=="MULTI":
   assert x[1]==y[1]=="CLARIFY"
   rank_match+=int([k for k,v in x[2]]==[k for k,v in y[2]])
   max_score_drift=max(max_score_drift,max(abs(dict(x[2])[k]-dict(y[2])[k]) for k in dict(x[2])))
 assert same==3000 and correct==1500 and wrong==0 and rank_match==900
 assert times[arms[0]]["encoded_requests"]==3000 and times[arms[1]]["encoded_requests"]==900
 return {"requests_per_arm":3000,"cohorts":dict(counts),"same_disposition_and_output":same,"actual_unique_sql_correct_per_arm":correct,"multi_same_rank":rank_match,"multi_max_score_difference":max_score_drift,"wrong_numeric_value":wrong,"model_load_s":model_load,"shared_index_build_s":build,"model_bytes":sum(x.stat().st_size for x in a.model.glob("*") if x.is_file()),"matrix_bytes":matrix.nbytes,"field_embeddings":len(matrix),"timing":{k:dict(v) for k,v in times.items()},"speedup_measured_wall":times[arms[0]]["block_wall_sum_s"]/times[arms[1]]["block_wall_sum_s"],"rss_after":psutil.Process().memory_info().rss}
def run():
 t=NOW();domains=[generate(d) for d in range(a.domains)];db,scale=build_db(domains);kb=Knowledge(domains)
 scale["registered_knowledge_edge_records"]=len(kb.edges);scale["build_s"]=NOW()-t
 print("scale",scale,flush=True)
 rep={"experiment_kind":"independent synthetic reproduction, original ablation ZIP not available","scope":scale,"corruption_cohorts":{"5_percent":ablation(db,kb,5),"15_percent":ablation(db,kb,15)},"separate_controls":controls(db,kb)}
 print("controls",rep["separate_controls"]["shared_KB_error_200"],flush=True)
 rep["model_skip"]={"skipped":True,"note":"No-model run covers SQL ablation and guards only"} if a.skip_model else skip_study(db,kb)
 rep["total_s"]=NOW()-t;db.close()
 return rep
r=run();a.output.write_text(json.dumps(r,indent=2,ensure_ascii=False),encoding="utf-8")
print("done",a.output,r["total_s"],flush=True)
