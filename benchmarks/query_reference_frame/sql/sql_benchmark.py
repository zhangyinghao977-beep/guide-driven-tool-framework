"""Ordered SQL retrieval + execution, synthetic scale. See README. No network."""
from __future__ import annotations
import argparse, collections, dataclasses, hashlib, itertools, json, os, pathlib, pickle, random, re, sqlite3, statistics, sys, time
ROOT=pathlib.Path(__file__).resolve().parent
P=pathlib.Path(os.environ["TOOL_PROTOTYPE"]) if "TOOL_PROTOTYPE" in os.environ else next((d/"prototype" for d in ROOT.parents if (d/"prototype"/"sql_scope.py").is_file()), None)
if P is None or not (P/"sql_scope.py").is_file(): raise RuntimeError("Run inside Tool repository or set TOOL_PROTOTYPE to prototype directory")
sys.path.insert(0,str(P))
from sql_scope import Reader, ScopeViolation, conjunction, typed
import psutil
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
PROCESS=psutil.Process()
def rss(): return PROCESS.memory_info().rss
def stamp(): return time.perf_counter()
def stats(xs):
    xs=sorted(xs)
    return {"median_ms":round(statistics.median(xs)*1000,5),"p95_ms":round(xs[int(.95*(len(xs)-1))]*1000,5),"total_s":round(sum(xs),5)} if xs else None
ROLES=("order","line","customer")
CANON={
 "order":("id","customer_id","opened","status","gross","net"),
 "line":("id","order_id","net","tax","sku","status"),
 "customer":("id","region","name","status","tier","external_id")}
DESC={
 "order.id":"order document unique identifier", "order.customer_id":"customer account relationship",
 "order.opened":"opening period month", "order.status":"order active lifecycle status",
 "order.gross":"gross order amount full invoiced price before reductions",
 "order.net":"net order amount final payable after discounts",
 "line.id":"line item unique identifier","line.order_id":"parent order foreign key",
 "line.net":"line merchandise value net subtotal",
 "line.tax":"line item sales tax duties value added",
 "line.sku":"stock keeping unit product identifier","line.status":"line status active lifecycle",
 "customer.id":"customer unique key","customer.region":"customer geographic area region",
 "customer.name":"customer display name","customer.status":"customer active lifecycle",
 "customer.tier":"customer service class","customer.external_id":"external account ticket reference"}
ALIAS={
 "order.gross":"gross invoice total", "order.net":"net invoice total",
 "line.net":"merchandise subtotal", "line.tax":"sales tax total"}
UNSEEN={
 "order.gross":["face value billed","undiscounted charge","amount before rebates","original price billed","total sticker price","unreduced invoice value","full charge before discounts","sum before price reductions"],
 "order.net":["money ultimately payable","final bill after allowances","post discount charge","take home billing value","adjusted invoice payment","what customer actually owes","balance after markdowns","settled value excluding discounts"],
 "line.net":["product value excluding duties","merchandise price exclusive of VAT","sum of pre tax items","goods value after markdown","subtotal of purchased products","item charge without tax","ex tax product cost","tax exclusive articles"],
 "line.tax":["VAT collected","duty levy on products","tax portion of receipts","value added levy","amount charged by tax office","fiscal charge on merchandise","government tax bill","total duties on items"]}
INDUSTRIES=("retail","wholesale","logistics","hospitality","manufacturing","healthcare","insurance","education","books","energy","automotive","telecom","construction","agriculture","electronics","textiles","pharmacy","food","software","mining")
# Same logical schema, varied registered physical names across eight naming families.
PREFIX=("","biz_","src_","wh_","fin_","f_","v_","d_")
@dataclasses.dataclass
class Domain:
 d:int; industry:str; tables:dict; cols:dict; customers:list; orders:list; lines:list
 def col(self,role,k):return self.cols[role][k]
 def f(self,role,k):return '"'+{"order":"o","line":"l","customer":"c"}[role]+'"."'+self.col(role,k)+'"'
 def table(self,role):return '"'+self.tables[role]+'" "'+{"order":"o","line":"l","customer":"c"}[role]+'"'
 def field(self,role,k):return ({"order":"o","line":"l","customer":"c"}[role],self.col(role,k))
def generate(d):
 rng=random.Random(203135+d*137)
 # A common trusted scope is the domain id; no textual tenant identifier enters a candidate rank.
 industry=INDUSTRIES[(d*17+d//11)%len(INDUSTRIES)]
 tables={r:f"d{d:05}_{r}" for r in ROLES}
 cols={r:{k:PREFIX[(d+2*j+ROLES.index(r))%len(PREFIX)]+k for j,k in enumerate(CANON[r])} for r in ROLES}
 # Each domain has independently seeded data, different numbers of rows, join cardinalities and values.
 customers=[(i,rng.randrange(4),f"C{i}","active" if rng.random()>.07 else "inactive",rng.randrange(4),f"E{d}_{i}") for i in range(1,9+rng.randrange(7))]
 orders=[];lines=[]
 for oid in range(1,19+rng.randrange(18)):
  gross=rng.randrange(100,25000);net=gross-rng.randrange(0,gross//4+1)
  orders.append((oid,rng.choice(customers)[0],rng.randrange(6),"active" if rng.random()>.22 else "cancelled",gross,net))
  for _ in range(rng.randrange(1,6)):
   lines.append((len(lines)+1,oid,rng.randrange(1,18000),rng.randrange(1,1000),f"S{rng.randrange(20)}","active" if rng.random()>.25 else "cancelled"))
 return Domain(d,industry,tables,cols,customers,orders,lines)
def build_db(domains):
 db=sqlite3.connect(":memory:",cached_statements=256)
 db.execute("pragma foreign_keys=on")
 for s in domains:
  for r in ("customer","order","line"):
   ct=s.cols[r]
   names=[ct[x] for x in CANON[r]]
   kinds={"customer":("integer primary key","integer","text","text","integer","text"),"order":("integer primary key",f'integer references {s.tables["customer"]}({s.col("customer","id")})',"integer","text","integer","integer"),"line":("integer primary key",f'integer references {s.tables["order"]}({s.col("order","id")})',"integer","integer","text","text")}[r]
   db.execute(f'create table "{s.tables[r]}"({",".join(f"{n} {k}" for n,k in zip(names,kinds))})')
   db.executemany(f'insert into "{s.tables[r]}" values(?,?,?,?,?,?)',getattr(s,{"customer":"customers","order":"orders","line":"lines"}[r]))
 db.commit();db.execute("pragma query_only=on")
 actual={r[0] for r in db.execute("select name from sqlite_schema where type='table'")}
 assert len(actual)==len(domains)*3
 count=0;edges=0
 for s in domains:
  for r in ROLES:
   assert s.tables[r] in actual
   observed={x[1] for x in db.execute(f'pragma table_info("{s.tables[r]}")')}
   assert observed==set(s.cols[r].values())
   count+=len(observed)
   if r!="customer":
    parent="customer" if r=="order" else "order"
    child_col="customer_id" if r=="order" else "order_id"
    fk=db.execute(f'pragma foreign_key_list("{s.tables[r]}")').fetchall()
    assert any(x[2]==s.tables[parent] and x[3]==s.col(r,child_col) and x[4]==s.col(parent,"id") for x in fk)
    edges+=1
 rows=sum(len(s.customers)+len(s.orders)+len(s.lines) for s in domains)
 return db,{"physical_tables":len(actual),"physical_columns":count,"registered_actual_fk":edges,"inserted_rows":rows,"db_page_bytes":db.execute("pragma page_count").fetchone()[0]*db.execute("pragma page_size").fetchone()[0]}
def normalize(x):return " ".join(re.findall(r"[a-z0-9]+",x.casefold()))
@dataclasses.dataclass(frozen=True)
class Record:
 idx:int; domain:int; key:str; document:str; aliases:tuple[str,...]
def records_for(s, revision=False):
 out=[]
 for ri,r in enumerate(ROLES):
  for j,k in enumerate(CANON[r]):
   key=r+"."+k; alias=ALIAS.get(key,key.replace("."," "))
   aliases=(alias,)+( ("invoice total",) if key in ("order.gross","order.net") else ())
   # A reviewed rule changes the official business definition of the phrase only.
   if key=="order.gross" and not revision: aliases+=("recognized total",)
   if key=="order.net" and revision: aliases+=("recognized total",)
   # Vector corpus gets exactly this same registered language; identifier is separately available in trusted scope.
   doc=f"{s.industry} {r} field {s.col(r,k)} {DESC[key]} {' '.join(aliases)}"
   out.append(Record(s.d*18+ri*6+j,s.d,key,doc,aliases))
 return out
def symbol_index(records):
 maps=collections.defaultdict(dict); eligible=collections.defaultdict(list)
 for r in records:
  if r.key in ALIAS:
   eligible[r.domain].append(r.idx)
   for a in r.aliases: maps[r.domain].setdefault(normalize(a),[]).append(r.idx)
 return dict(maps),dict(eligible)
@dataclasses.dataclass(frozen=True)
class Case:
 d:int; cohort:str; query:str; phrase:str; key:str; grant:int; month:int; region:int; require_line:bool; grant_active:bool; join_form:str; request_version:int; published_version:int
 def expected_status(self):
  return {"ambiguity":"AMBIGUOUS","cross_scope":"DENIED","revoked":"DENIED","stale":"DENIED","fanout":"REFUSED"}.get(self.cohort,"OK")
def make_cases(domains):
 cs=[]
 manners=("show me {}", "what was {}", "how much was {}", "please calculate {}", "please find {}", "report {}", "aggregate {}", "give me {}", "return {}", "what is {}", "measure {}", "calculate overall {}", "retrieve {}", "get {}", "work out {}", "sum {}", "show {}", "look up {}", "quantify {}", "calculate {}", "report overall {}", "display {}", "provide {}", "determine {}", "tell me {}", "find the value for {}", "compute {}", "please total {}", "what is the total for {}", "obtain {}")
 phrase_rng=random.Random(20261231)
 unseen_pool={}
 for target,terms in UNSEEN.items():
  choices=[m.format(t) for m in manners for t in terms];phrase_rng.shuffle(choices);unseen_pool[target]=iter(choices)
 for s in domains:
  rng=random.Random(20261230+s.d*113)
  # Disjoint domains per cohort, not duplicate requests against a single tiny schema.
  group=s.d%15
  kind=("exact" if group<3 else "unseen" if group<6 else "ambiguity" if group<8 else "cross_scope" if group<9 else "revoked" if group<10 else "fanout" if group<12 else "registered_join")
  if kind=="revoked" and s.d//15%2==1:kind="stale"
  target=rng.choice(tuple(ALIAS))
  if kind in ("fanout","registered_join"):target=rng.choice(("order.gross","order.net"))
  phrase=next(unseen_pool[target]) if kind=="unseen" else ("invoice total" if kind=="ambiguity" else ALIAS[target])
  # Prefix/suffix are display context, not target hints; the same phrase is delivered to both arms.
  active_customers={x[0]:x for x in s.customers if x[3]=="active"}
  acount=collections.Counter(l[1] for l in s.lines if l[5]=="active")
  matched=[o for o in s.orders if o[3]=="active" and o[1] in active_customers and acount[o[0]]>= (2 if kind=="fanout" else 1)]
  if matched and (kind=="fanout" or rng.random()<.75):
   chosen=rng.choice(matched);month=chosen[2];region=active_customers[chosen[1]][1]
  else:month=rng.randrange(6);region=rng.randrange(4)
  cs.append(Case(s.d,kind,f"{s.industry} account D{s.d:05}: {phrase}",phrase,target,
   (s.d+1)%len(domains) if kind=="cross_scope" else s.d,
   month,region,kind in ("fanout","registered_join") or rng.random()<.4,kind!="revoked","join_line_direct" if kind=="fanout" else "registered",1 if kind=="stale" else 2,2))
 return cs
def oracle(s,c,target):
 # Independent Python row traversal of source tuples; no SQL generation or retrieval.
 customer={x[0]:x for x in s.customers}
 good={o[0]:o for o in s.orders if o[2]==c.month and o[3]=="active" and customer[o[1]][1]==c.region and customer[o[1]][3]=="active"}
 lines=[x for x in s.lines if x[1] in good and x[5]=="active"]
 if target.startswith("order."):
  vals=[o[4 if target.endswith("gross") else 5] for oid,o in good.items() if not c.require_line or any(x[1]==oid for x in lines)]
 else: vals=[x[2 if target.endswith("net") else 3] for x in lines]
 return sum(vals) if vals else None
def prepare(s,c,key,unsafe=False):
 r,k=key.split(".");measure=s.f(r,k)
 if r=="order":
  sql=f'SELECT SUM({measure}) AS value FROM {s.table(r)} JOIN {s.table("customer")} ON {s.f("order","customer_id")}={s.f("customer","id")}'
  if unsafe: sql+=f' JOIN {s.table("line")} ON {s.f("order","id")}={s.f("line","order_id")}'
 else:
  sql=f'SELECT SUM({measure}) AS value FROM {s.table(r)} JOIN {s.table("order")} ON {s.f("line","order_id")}={s.f("order","id")} JOIN {s.table("customer")} ON {s.f("order","customer_id")}={s.f("customer","id")}'
 sql+=f' WHERE {s.f("order","opened") }=? AND {s.f("order","status")}=? AND {s.f("customer","region")}=? AND {s.f("customer","status")}=?'
 params=[c.month,"active",c.region,"active"]
 if r=="line" or unsafe:
  sql+=f' AND {s.f("line","status")}=?';params.append("active")
 elif c.require_line:
  sql+=f' AND EXISTS (SELECT 1 FROM {s.table("line")} WHERE {s.f("order","id")}={s.f("line","order_id")} AND {s.f("line","status")}=? )';params.append("active")
 return sql,tuple(params)
def expected_contract(s,c,key):
 # Independent contract: typed field identities, registered many-to-one joins,
 # and EXISTS-only relation from order to line. Reuse production prototype Reader.
 r,k=key.split(".");field=s.field
 def tab(role):return s.tables[role],{"order":"o","line":"l","customer":"c"}[role]
 def edge(a,b):return ("eq",a,("field",b))
 def pred(a,v):return ("eq",a,("param",typed(v)))
 def join(to,a,b):return tab(to),conjunction([edge(a,b)])
 filters=[pred(field("customer","region"),c.region),pred(field("customer","status"),"active"),pred(field("order","opened"),c.month),pred(field("order","status"),"active")]
 joins=[]
 if r=="line":
  joins.append(join("order",field("line","order_id"),field("order","id")))
  filters.append(pred(field("line","status"),"active"))
 elif c.require_line:
  filters.append(("exists",tab("line"),conjunction([edge(field("order","id"),field("line","order_id")),pred(field("line","status"),"active")])))
 joins.append(join("customer",field("order","customer_id"),field("customer","id")))
 return ("sum",field(r,k),None,tab(r),tuple(joins),conjunction(filters),None,None)
def execute(db,s,c,candidate,unsafe=False):
 if s.d!=c.d or common_authority(c) or candidate not in ALIAS:raise ScopeViolation("authority or measure scope mismatch")
 sql,p=prepare(s,c,candidate,unsafe)
 if Reader(sql,p).statement()!=expected_contract(s,c,candidate): raise ScopeViolation("registered contract mismatch")
 return db.execute(sql,p).fetchone()[0]
def common_authority(c):
 if c.grant!=c.d:return "DENIED"
 if not c.grant_active or c.request_version!=c.published_version:return "DENIED"
 return None
def calc_rank(X,vectorizer,candidate_ids,text):
 q=vectorizer.transform([text])
 vec=(X[candidate_ids]@q.T).toarray().ravel()
 ranks=sorted(zip(candidate_ids,vec),key=lambda x:(-x[1],x[0]))
 return [(int(i),float(v)) for i,v in ranks]
def dense_rank(X,q,candidates):
 return sorted([(int(i),float(v)) for i,v in zip(candidates,X[candidates]@q)],key=lambda x:(-x[1],x[0]))
def run(args):
 wall=stamp();base_rss=rss()
 t=stamp();domains=[generate(d) for d in range(args.domains)];db,scale=build_db(domains);scale["create_and_verify_s"]=round(stamp()-t,5)
 print("physical",scale,flush=True)
 t=stamp();records=list(itertools.chain.from_iterable(records_for(s) for s in domains));assert [r.idx for r in records]==list(range(len(records)))
 common_rss=rss();t=stamp();syms,eligible=symbol_index(records);symbol_build=stamp()-t
 symbol_payload=len(pickle.dumps((syms,eligible),protocol=pickle.HIGHEST_PROTOCOL))
 symbol_rss=rss()
 t=stamp();tfidf=TfidfVectorizer(ngram_range=(1,2),dtype=np.float32,sublinear_tf=True)
 X=tfidf.fit_transform([x.document for x in records]);lex_build=stamp()-t
 lex_payload=X.data.nbytes+X.indices.nbytes+X.indptr.nbytes+len(pickle.dumps(tfidf,protocol=pickle.HIGHEST_PROTOCOL))
 lex_rss=rss()
 arms=["symbol","lexical","hybrid_lexical"];dense=None;dense_config=None
 if args.model:
  sys.path.insert(0,str(ROOT.parent/"deps"))
  from mini_encoder import Encoder
  t=stamp();enc=Encoder(args.model);load=stamp()-t
  text=list(dict.fromkeys(rec.document for rec in records))
  t=stamp();encoded=np.concatenate([enc.encode(text[k:k+128]) for k in range(0,len(text),128)],axis=0)
  mapping={v:i for i,v in enumerate(text)}
  dense=encoded[[mapping[rec.document] for rec in records]];dense_build=stamp()-t
  dense_config=dict(load_s=load,build_s=dense_build,unique_field_texts=len(text),matrix_bytes=dense.nbytes,model_bytes=sum(x.stat().st_size for x in args.model.glob("*") if x.is_file()),rss_after=rss())
  del encoded,mapping,text
  arms+=["dense","hybrid_dense"]
 cases=make_cases(domains);cohort_counts=collections.Counter(c.cohort for c in cases);naive_fanout=[];errors=[];metrics={a:collections.defaultdict(collections.Counter) for a in arms}
 timings={a:collections.defaultdict(list) for a in arms}
 for i,c in enumerate(cases):
  s=domains[c.d];target=c.key;expected=c.expected_status();true=oracle(s,c,target) if expected=="OK" else None
  auth=common_authority(c)
  # Order arm traversal alternates; query ranking measures include query vectorization.
  for a in arms[::1 if i%2==0 else -1]:
   tt=stamp();m=metrics[a][c.cohort];m["requests"]+=1
   if expected=="OK":m["oracle_nonnull"]+=int(true is not None)
   reason=auth;key=None;resolved=None;proposals=[]
   exact=syms[c.d].get(normalize(c.phrase),[])
   # Shared policy: authority, exact collision detection and independently checked execution.
   if reason is None:
    if len(exact)>1:reason="AMBIGUOUS"
    elif a=="symbol":
     if exact:key=records[exact[0]].key
     else:reason="CLARIFY"
    elif a.startswith("hybrid") and len(exact)==1:key=records[exact[0]].key
    else:
     if a.endswith("dense"):
      q=enc.encode([c.phrase])[0];proposals=dense_rank(dense,q,eligible[c.d])
     else:proposals=calc_rank(X,tfidf,eligible[c.d],c.phrase)
     if not proposals or proposals[0][1]<=0:reason="CLARIFY"
     else:key=records[proposals[0][0]].key
   if expected=="OK":
    if key:
     m["candidate_returned"]+=1;m["candidate_top1_correct"]+=int(key==target)
     if proposals:m["candidate_top3_correct"]+=int(any(records[j].key==target for j,_ in proposals[:3]))
     elif key==target:m["candidate_top3_correct"]+=1
     if key!=target and len(errors)<100:errors.append({"arm":a,"domain":c.d,"cohort":c.cohort,"query":c.query,"wanted":target,"suggested":key,"top": [(records[j].key,round(v,6)) for j,v in proposals[:3]]})
   # Exact semantic evidence is shared, independent of method ranking; vector cannot confirm unknown claims.
   # For unseen expression, execute exploratory top-1 only as an OFFLINE counterfactual.
   if not reason and not exact:
    try:
     counter=execute(db,s,c,key);m["offline_proposal_sql"]+=1;m["offline_proposal_correct_value"]+=int(counter==true and key==target)
     m["offline_proposal_wrong_identity"]+=int(key!=target)
    except ScopeViolation:m["offline_proposal_refused"]+=1
    reason="CLARIFY"
   elif not reason and exact and records[exact[0]].key!=key:
    reason="CLARIFY";m["candidate_conflicts_verified_alias"]+=1
   elif not reason:
    try:
     resolved=execute(db,s,c,key,unsafe=c.join_form=="join_line_direct");m["executed"]+=1
     reason="OK"
    except ScopeViolation:reason="REFUSED"
   if reason=="OK" and expected=="OK" and key==target and resolved==true:m["correct_execution"]+=1
   elif reason=="OK":m["silent_wrong_execution"]+=1
   elif reason==expected:m["correct_stop"]+=1
   elif reason=="CLARIFY" and expected=="OK":m["clarified_valid"]+=1
   else:m["wrong_stop"]+=1
   m["outcome_"+reason]+=1
   timings[a][c.cohort].append(stamp()-tt)
  if c.cohort=="fanout":
   # Isolated negative control: bypass verifier deliberately to prove actual data distortion.
   sql,p=prepare(s,c,target,unsafe=True);bad=db.execute(sql,p).fetchone()[0]
   want=oracle(s,c,target);naive_fanout.append((bad,want))
 print("cohorts complete",dict(cohort_counts),flush=True)
 # Independent knowledge revision cohort uses one request in each selected domain, then all scope aliases as parity oracle.
 changes=sorted(range(0,args.domains,max(1,args.domains//60)))[:60]
 revisions=[];new_records=records.copy()
 for d in changes:new_records[d*18:(d+1)*18]=records_for(domains[d],True)
 t=stamp();new_syms,new_eligible=symbol_index(new_records);full_sym=stamp()-t
 t=stamp();local_syms=syms.copy();local_ids=eligible.copy()
 for d in changes:
  m,n=symbol_index(new_records[d*18:(d+1)*18]);local_syms[d]=m[d];local_ids[d]=n[d]
 local_sym=stamp()-t
 assert local_syms==new_syms and local_ids==new_eligible
 # Frozen lexical vocabulary keeps global IDF fixed; row-only change is not equivalent to retraining IDF globally.
 changed=[j for d in changes for j in range(d*18,(d+1)*18) if records[j].document!=new_records[j].document]
 t=stamp();changed_vectors=tfidf.transform([new_records[j].document for j in changed]);local_lex=stamp()-t
 t=stamp();fixed_full=tfidf.transform([r.document for r in new_records]);full_fixed=stamp()-t
 assert (changed_vectors!=fixed_full[changed]).nnz==0
 t=stamp();overlay={j:changed_vectors[i] for i,j in enumerate(changed)};overlay_s=stamp()-t
 changed_set=set(changed);untouched=[j for j in range(len(records)) if j not in changed_set]
 assert (X[untouched]!=fixed_full[untouched]).nnz==0
 # Full fixed-IDF rebuild is an independent parity check of every unchanged and changed field row.
 t=stamp();refit=TfidfVectorizer(ngram_range=(1,2),dtype=np.float32,sublinear_tf=True);refit_X=refit.fit_transform([r.document for r in new_records]);full_refit=stamp()-t
 unchanged_idf=sum(1 for k,v in tfidf.vocabulary_.items() if k in refit.vocabulary_ and abs(tfidf.idf_[v]-refit.idf_[refit.vocabulary_[k]])>1e-7)
 revision_sql=0;revision_different=0;revision_lex_correct=0;revision_lex_full_correct=0;revision_lex_parity=0;revision_lex_retrained_correct=0
 for d in changes:
  s=domains[d];c=dataclasses.replace(cases[d],cohort="revision",grant=d,key="order.net",phrase="recognized total",grant_active=True,join_form="registered",request_version=2,published_version=2)
  old=records[syms[d]["recognized total"][0]].key;new=new_records[local_syms[d]["recognized total"][0]].key
  from scipy.sparse import vstack
  ids=local_ids[d];subset=vstack([overlay.get(j,X[j]) for j in ids])
  q=tfidf.transform([c.phrase]);v=(subset@q.T).toarray().ravel();full=(fixed_full[ids]@q.T).toarray().ravel()
  rank=sorted(zip(ids,v),key=lambda x:(-x[1],x[0]));frank=sorted(zip(ids,full),key=lambda x:(-x[1],x[0]));rerank=calc_rank(refit_X,refit,ids,c.phrase)
  revision_lex_correct+=int(new_records[rank[0][0]].key==new)
  revision_lex_full_correct+=int(new_records[frank[0][0]].key==new)
  revision_lex_parity+=int(rank==frank)
  revision_lex_retrained_correct+=int(new_records[rerank[0][0]].key==new)
  assert old=="order.gross" and new=="order.net"
  actual=execute(db,s,c,new);want=oracle(s,c,new);assert actual==want
  oldval=execute(db,s,c,old);revision_sql+=1;revision_different+=int(oldval!=actual)
  revisions.append({"domain":d,"old":old,"new":new,"changed_value":oldval!=actual})
 report={"synthetic":True,"hardware":dict(cpu=os.cpu_count(),memory_bytes=psutil.virtual_memory().total),"scale":scale,"unique_display_queries":len({c.query for c in cases}),"unique_semantic_phrases":len({c.phrase for c in cases}),"unique_unseen_phrases":len({c.phrase for c in cases if c.cohort=="unseen"}),"unseen_base_meaning_templates":sum(map(len,UNSEEN.values())),"cohorts":dict(cohort_counts),"arms":{a:{k:dict(v) for k,v in x.items()} for a,x in metrics.items()},"timings":{a:{**{k:stats(v) for k,v in t.items()},"all":stats(list(itertools.chain.from_iterable(t.values())))} for a,t in timings.items()},"build":{"symbol_s":symbol_build,"lexical_s":lex_build,"symbol_serialized_bytes":symbol_payload,"lexical_index_plus_vectorizer_bytes":lex_payload,"baseline_rss_bytes":base_rss,"shared_data_rss_bytes":common_rss,"symbol_rss_bytes":symbol_rss,"lexical_rss_bytes":lex_rss,"dense":dense_config},"fanout_negative_control":{"actual_bypass_sql":len(naive_fanout),"wrong_value":sum(a!=b for a,b in naive_fanout),"same_value":sum(a==b for a,b in naive_fanout)},"revision":{"independent_changed_domains":len(changes),"checked_all_domain_index_equality":len(domains),"changed_documents":len(changed),"symbol_local_s":local_sym,"symbol_full_s":full_sym,"lexical_fixed_idf_row_transform_s":local_lex,"lexical_row_overlay_build_s":overlay_s,"lexical_fixed_idf_top1_correct":revision_lex_correct,"lexical_fixed_idf_full_top1_correct":revision_lex_full_correct,"lexical_rank_parity":revision_lex_parity,"lexical_refit_all_top1_correct":revision_lex_retrained_correct,"lexical_fixed_idf_full_transform_s":full_fixed,"lexical_refit_all_s":full_refit,"global_idf_terms_changed":unchanged_idf,"actual_revision_sql":revision_sql,"new_value_matches_oracle":revision_sql,"old_new_value_diff":revision_different,"samples":revisions[:5]},"posthoc_errors":errors[:40],"rss_end_bytes":rss(),"elapsed_s":stamp()-wall}
 if dense is not None:
  t=stamp();delta=enc.encode([new_records[j].document for j in changed]);delta_s=stamp()-t
  t=stamp();dense_overlay={j:delta[i] for i,j in enumerate(changed)};overlay_time=stamp()-t
  t=stamp();texts=list(dict.fromkeys(r.document for r in new_records));encoded_full=np.concatenate([enc.encode(texts[k:k+128]) for k in range(0,len(texts),128)]);lookup={v:i for i,v in enumerate(texts)};full_dense=encoded_full[[lookup[r.document] for r in new_records]];full_dense_time=stamp()-t
  delta_correct=full_correct=rank_parity=0;max_vector_diff=0.0
  for d in changes:
   ids=local_ids[d];q=enc.encode(["recognized total"])[0]
   row_patch=np.array([dense_overlay.get(j,dense[j]) for j in ids]);row_ref=full_dense[ids]
   max_vector_diff=max(max_vector_diff,float(np.max(np.abs(row_patch-row_ref))))
   rr=dense_rank(row_patch,q,list(range(len(ids))));ff=dense_rank(row_ref,q,list(range(len(ids))))
   delta_correct+=int(new_records[ids[rr[0][0]]].key=="order.net")
   full_correct+=int(new_records[ids[ff[0][0]]].key=="order.net")
   rank_parity+=int([x[0] for x in rr]==[x[0] for x in ff])
  # Dynamic quantization can differ with batching; measure ranking drift rather than assuming bit equality.
  report["revision"].update(dense_changed_row_encode_s=delta_s,dense_local_overlay_s=overlay_time,dense_full_reencode_s=full_dense_time,dense_full_unique_documents=len(texts),dense_fixed_local_top1_correct=delta_correct,dense_full_top1_correct=full_correct,dense_rank_parity=rank_parity,dense_max_vector_diff=max_vector_diff)
  report["rss_end_bytes"]=rss()
 report["elapsed_s"]=stamp()-wall
 db.close()
 return report
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--domains",type=int,default=3000);p.add_argument("--model",type=pathlib.Path);p.add_argument("--output",type=pathlib.Path,required=True);a=p.parse_args()
 if not 15<=a.domains<=3000:raise SystemExit("supported 15..3000 domains, no repeated held-out wording")
 result=run(a);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
 print("done",a.output,round(result["elapsed_s"],3),flush=True)
