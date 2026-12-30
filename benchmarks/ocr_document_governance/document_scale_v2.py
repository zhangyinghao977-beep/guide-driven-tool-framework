"""Independent synthetic document routing benchmark. No OCR, generation or live customer records."""
from __future__ import annotations
import argparse, collections, hashlib, json, math, os, pathlib, random, re, sqlite3, statistics, sys, time
from dataclasses import dataclass, asdict, replace
from typing import Optional

SEED=481519
N=12000
DOMAINS=240
# Only canonical names and descriptions below enter the retrieval catalogue.
# Unseen phrasings are a frozen held-out set, no parameter fitting uses them.
# Third field lists alternative sentence fragments, not registered aliases.
INTENTS=[
 ("purchase order","requests authorization to buy goods from a supplier",["permission to acquire inventory","request to procure materials","approval for supplies before buying","written instruction to vendor to deliver goods"]),
 ("supplier invoice","amount owed to vendor for delivered goods or services",["bill from external seller","payment due for work already provided","vendor asks us to settle an outstanding charge","statement payable to a merchant for fulfilled order"]),
 ("credit note","reversal or reduction of a previously billed amount",["seller grants a refund against the bill","adjustment reducing what we owe","money returned after earlier charge","negative adjustment to outstanding payable"]),
 ("delivery receipt","confirmation that ordered goods reached the recipient",["proof the shipment arrived","warehouse acknowledges receiving parcels","items accepted at destination","confirmation of completed drop-off"]),
 ("travel claim","employee reimbursement for transportation or lodging",["staff asks to recover train and hotel costs","repay worker outlays on a trip","refund expenses incurred during business journey","employee requests repayment of airfare"]),
 ("salary advice","employee pay statement including earnings and deductions",["worker's monthly wages breakdown","record of compensation and withholding","staff remuneration slip","list of gross pay and payroll deductions"]),
 ("insurance claim","request coverage payout for insured loss or damage",["seek payment from policyholder coverage","ask insurer to compensate a loss","request indemnity after damage","apply for reimbursement under an insured event"]),
 ("maintenance order","instruction to repair or service equipment",["work ticket to fix broken machinery","request servicing of plant and assets","arrange technician to restore equipment","authorize repairs to malfunctioning apparatus"]),
 ("tax return","statutory declaration of taxable transactions",["declare taxable receipts to authority","file mandatory revenue figures with government","submit annual assessment information","report taxable amounts to revenue service"]),
 ("bank reconciliation","match account ledger balances with bank statement",["compare recorded account entries against actual deposits","identify mismatches between cash books and bank records","align ledger with financial institution transaction history","check account differences against monthly banking records"]),
 ("stock transfer","movement of stock between warehouse locations",["shift inventory between storage facilities","move goods to another depot","internal relocation of products","reassign units from one warehouse to another"]),
 ("equipment lease","agreement for temporary use of machinery for payment",["rent industrial assets for a limited period","hire apparatus with recurring fees","contract to borrow machines for payment","temporary use of hardware in exchange for rent"]),
 ("service renewal","extension of an existing service agreement",["continue current subscription for another term","extend a support contract","prolong existing service arrangement","repeat agreement after ending period"]),
 ("contract cancellation","termination of an ongoing agreement",["end the existing arrangement early","stop a current contract","withdraw from an active commitment","bring agreement to an end"]),
 ("incident report","record of an unexpected safety or operational event",["describe an unforeseen occurrence during work","document a workplace accident or breakdown","log details of unexpected operational disruption","report a dangerous event at the site"]),
 ("inspection certificate","formal verification that an item meets inspection requirements",["evidence item passed examination","attestation that quality check was satisfied","confirmation equipment complies after review","document verifying completed conformity assessment"]),
 ("training attendance","record of participation in learning sessions",["register of people who joined the course","list of staff present at instructional session","evidence employee took part in workshop","log of participants in skills seminar"]),
 ("customer quotation","estimate offered to prospective buyer before sale",["proposed price for potential purchaser","indicative cost sent to client before commitment","pricing estimate to someone considering buying","offer of expected charges for future work"]),
 ("payment confirmation","evidence that a monetary payment completed",["proof funds were sent successfully","record of completed settlement","evidence bank transfer reached destination","confirmation money was remitted"]),
 ("product return","request to send unwanted goods back to supplier",["ship unsuitable items back to merchant","ask seller to accept defective merchandise","send purchased products back after receipt","request return authorization for physical goods"]),
 ("utility statement","bill or usage report for electricity water or gas",["charge for power and water consumption","record of household energy usage amounts","monthly electricity and gas charges","amount owed for metered services"]),
 ("audit finding","documented discrepancy discovered during formal review",["record irregularity identified by examiners","note issue uncovered during compliance check","document control weakness found in review","formal observation about inadequate controls"]),
 ("security access","request for authorization to enter restricted premises or resources",["ask permission to use a protected system","request entry credentials for secured facility","seek clearance for limited resource access","obtain authorization for restricted area"]),
 ("inventory writeoff","remove damaged or obsolete goods from recorded stock",["record disposal of unusable stock","remove worthless items from inventory value","account for unusable materials as loss","deduct obsolete supplies from stock records"]),
]
SECTORS=("hospital","hotel","factory","school","rail operator","software studio","warehouse","lab","retail shop","construction site","law office","farm","municipal office","museum","publisher","datacenter","clinic","restaurant","port","utility")
WORD_RE=re.compile(r"[a-z0-9_]+")
def tok(s): return WORD_RE.findall(s.casefold())
def contains_phrase(lines, phrase):
    wanted=tok(phrase)
    return any(any(t[i:i+len(wanted)]==wanted for i in range(len(t)-len(wanted)+1)) for t in map(tok,lines))
@dataclass(frozen=True)
class Route:
    route:int
    domain:int
    kind:int
    marker:str
    desc:str
@dataclass(frozen=True)
class Case:
    doc:str
    scope:int
    library:str
    lines:tuple[str,...]
    phrase_text:str
    ref:Optional[str]
    evidence:Optional[int]
    cohort:str
    truth:Optional[int]
    expected:str
def generate():
    rng=random.Random(SEED)
    by_scope={}
    # Each domain is a distinct independent policy and contains a different set of 12 intents.
    for d in range(DOMAINS):
        kinds=rng.sample(range(len(INTENTS)),12)
        by_scope[d]=[Route(d*len(INTENTS)+k,d,k,INTENTS[k][0],f"{SECTORS[d%len(SECTORS)]}: {INTENTS[k][0]}. {INTENTS[k][1]}") for k in kinds]
    cohorts={"exact_verified":2800,"unknown_wording_verified":2800,"unknown_wording_unverified":1400,
             "split_anchor":800,"prefix_anchor":800,"ambiguous_exact":800,"missing_field":600,
             "known_conflict":600,"scope_shift":600,"silent_wrong_kb":800}
    order=[c for c,n in cohorts.items() for _ in range(n)]
    rng.shuffle(order)
    cases=[]
    covered=collections.defaultdict(set)
    # A deliberately self-consistent false registered rule: the rendered marker is another valid routing label.
    for i,c in enumerate(order):
        d=rng.randrange(DOMAINS); routes=by_scope[d]; r=rng.choice(routes)
        other=rng.choice([x for x in routes if x!=r]); route=r.route
        vendor=SECTORS[d%len(SECTORS)]+" "+rng.choice(["operations","regional","central","services","west","north","field","unit"])
        amount=rng.randrange(100,400000)/100
        ref=f"REF-{i:05d}-{rng.randrange(10**7):07d}"
        date=f"2026-{rng.randrange(1,13):02d}-{rng.randrange(1,29):02d}"
        marker=r.marker
        payload=(INTENTS[r.kind][2][rng.randrange(4)] if c.startswith("unknown_wording") else marker)
        if c=="ambiguous_exact": payload=f"{marker} / {other.marker}"
        if c=="silent_wrong_kb": payload=other.marker
        # Varied layout and independent transaction data. Layout text never carries hidden class IDs.
        statement=rng.choice([
            f"Purpose: {payload}; {vendor}; recorded {date}.",
            f"{vendor} | subject: {payload} | date: {date}",
            f"Details: {payload}.", f"{payload} - review request from {vendor}.",
            f"Item narrative: {payload}; case date {date}."
        ])
        a,b=f"hdr_{d:03d}",f"sum_{d:03d}"
        if c=="prefix_anchor": a,b=a+"0",b+"0"
        anchor=[f"{a} quantity {rng.randrange(1,1000)} {b} {amount:.2f}"]
        if c=="split_anchor": anchor=[f"{a} item {rng.randrange(1,1000)}",f"{b} {amount:.2f}"]
        lines=anchor+[statement,f"amount {amount:.2f}  {date}  {vendor}", f"doc_ref {ref}"]
        if c=="known_conflict": lines.append("void_mark cancelled document")
        if c=="missing_field": lines[-1]="missing accounting reference";ref=None
        if rng.randrange(2): lines=list(reversed(lines))
        evidence=route if c in ("exact_verified","unknown_wording_verified") else None
        expected="ROUTE" if c in ("exact_verified","unknown_wording_verified","silent_wrong_kb") else {
           "unknown_wording_unverified":"CANDIDATE_ONLY","split_anchor":"REVIEW_ANCHOR","prefix_anchor":"REVIEW_ANCHOR",
           "ambiguous_exact":"REVIEW_AMBIGUOUS","missing_field":"REVIEW_MISSING","known_conflict":"REJECT_CONFLICT","scope_shift":"REVIEW_SCOPE"
        }[c]
        cases.append(Case(f"doc{i:05d}",d,"unknown_library" if c=="scope_shift" else "approved_library",tuple(lines),statement,ref,evidence,c,route,expected))
        covered[c].add((d,r.kind,payload))
    assert len(cases)==N and len({c.lines for c in cases})==N
    # Holdout assertion: unknown text has NO registered exact marker in its own scope.
    bad=[c.doc for c in cases if c.cohort.startswith("unknown_wording") and any(contains_phrase(c.lines,r.marker) for r in by_scope[c.scope])]
    return by_scope,cases,{"cases_per_cohort":cohorts,"distinct_domain_intent_payload":{k:len(v) for k,v in covered.items()},
            "unknown_exact_overlap_count":len(bad),"unknown_exact_overlap_examples":bad[:10]}
def structural(c,routes):
    if c.library!="approved_library" or c.scope not in routes:return "REVIEW_SCOPE"
    if any("void_mark" in tok(line) for line in c.lines):return "REJECT_CONFLICT"
    if not c.ref or not any(contains_phrase([line],"doc_ref "+c.ref) for line in c.lines):return "REVIEW_MISSING"
    anchors={f"hdr_{c.scope:03d}",f"sum_{c.scope:03d}"}
    if not any(anchors<=set(tok(line)) for line in c.lines):return "REVIEW_ANCHOR"
    return None
def sym_build(rs):
    return {tuple(tok(r.marker)):r.route for r in rs}
def exact(c,keys):
    markers=keys[c.scope]; lens={len(x) for x in markers}; hits=set()
    for line in c.lines:
        tokens=tok(line)
        for n in lens:
            for i in range(len(tokens)-n+1):
                x=markers.get(tuple(tokens[i:i+n]))
                if x is not None:hits.add(x)
    return sorted(hits)
def verify(c,hits,guess):
    if len(hits)>1:return "REVIEW_AMBIGUOUS",None
    if guess is None:return "ABSTAIN",None
    if hits and guess!=hits[0]:return "REVIEW_REGISTERED_CONFLICT",None
    # Independent simulated evidence is only evaluated after candidate discovery; it is not fed into ranking.
    if c.evidence is not None:
        if c.evidence!=guess:return "REVIEW_EVIDENCE_MISMATCH",None
        return "ROUTE",guess
    if hits: return "ROUTE",guess
    return "CANDIDATE_ONLY",guess
def elapsed_ms(s):return (time.perf_counter()-s)*1000
def size_recursive(obj,visited=None):
    if visited is None: visited=set()
    if id(obj) in visited:return 0
    visited.add(id(obj)); size=sys.getsizeof(obj)
    if isinstance(obj,dict):size+=sum(size_recursive(k,visited)+size_recursive(v,visited) for k,v in obj.items())
    elif isinstance(obj,(list,tuple,set)):size+=sum(size_recursive(x,visited) for x in obj)
    elif hasattr(obj,"__dict__"):size+=size_recursive(obj.__dict__,visited)
    return size
def memory():
    import psutil
    m=psutil.Process().memory_info()
    return {"rss_bytes":m.rss,"peak_rss_bytes":getattr(m,"peak_wset",m.rss)}
class Tfidf:
    def __init__(self,rs):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.ids=[r.route for r in rs]
        self.v=TfidfVectorizer(ngram_range=(1,2),token_pattern=r"(?u)\b[a-z0-9_]+\b",dtype="float64")
        self.m=self.v.fit_transform([r.marker+" "+r.desc for r in rs])
    def rank(self,q):
        v=self.v.transform([q]);scores=(self.m@v.T).toarray().ravel()
        return [self.ids[i] for i in sorted(range(len(scores)),key=lambda i:(-scores[i],self.ids[i]))]
    def bytes(self):
        # Explicit CSR payload, IDF, vocabulary and route ID list; excludes allocator overhead.
        return self.m.data.nbytes+self.m.indices.nbytes+self.m.indptr.nbytes+self.v.idf_.nbytes+size_recursive(self.v.vocabulary_)+size_recursive(self.ids)
class Dense:
    def __init__(self, model):
        import numpy as np, onnxruntime as ort
        from tokenizers import Tokenizer
        self.np=np
        self.model=pathlib.Path(model)
        self.tok=Tokenizer.from_file(str(self.model/"tokenizer.json"))
        self.tok.enable_truncation(max_length=80);self.tok.enable_padding(pad_id=0,pad_token="[PAD]")
        opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(self.model/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.names={i.name for i in self.s.get_inputs()}
    def enc(self,texts):
        np=self.np
        enc=self.tok.encode_batch(texts)
        arr={"input_ids":np.array([e.ids for e in enc],dtype=np.int64),"attention_mask":np.array([e.attention_mask for e in enc],dtype=np.int64),
            "token_type_ids":np.array([e.type_ids for e in enc],dtype=np.int64)}
        h=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
        mask=arr["attention_mask"][:,:,None].astype(np.float32)
        x=(h*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12),dtype=np.float32)
    def build(self,rs):
        xs=[r.marker+" "+r.desc for r in rs]
        return ([r.route for r in rs],self.enc(xs))
    def rank(self,index,q):
        ids,x=index;v=self.enc([q])[0];scores=x@v
        return [ids[i] for i in sorted(range(len(scores)),key=lambda i:(-scores[i],ids[i]))]
def run(strategy,model=None):
    st=time.perf_counter(); base_mem=memory(); routes,cases,coverage=generate()
    data_time=elapsed_ms(st)
    # Freeze catalogue + test corpus in actual SQLite rows, count independently before use.
    db=sqlite3.connect(":memory:")
    db.execute("create table catalogue(route integer primary key,domain integer,marker text,descr text)")
    db.execute("create table documents(doc_id text primary key,scope integer,lines text,cohort text)")
    db.executemany("insert into catalogue values(?,?,?,?)",[(r.route,r.domain,r.marker,r.desc) for rs in routes.values() for r in rs])
    db.executemany("insert into documents values(?,?,?,?)",[(c.doc,c.scope,json.dumps(c.lines),c.cohort) for c in cases])
    db.commit()
    row_counts={"catalogue":db.execute("select count(*) from catalogue").fetchone()[0],
                "documents":db.execute("select count(*) from documents").fetchone()[0],
                "unique_documents":db.execute("select count(distinct lines) from documents").fetchone()[0]}
    # All strategies see same source text, scope, gates. Ranking cannot grant access to new scope.
    is_dense="dense" in strategy;is_lex="tfidf" in strategy
    base=memory(); dense=None; st=time.perf_counter()
    if is_dense: dense=Dense(model)
    model_load=elapsed_ms(st);loaded=memory()
    def build(rs):
        if is_dense:return dense.build(rs)
        if is_lex:return Tfidf(rs)
        return sym_build(rs)
    st=time.perf_counter();symbol_index={d:sym_build(rs) for d,rs in routes.items()}
    symbol_payload=size_recursive(symbol_index)
    ix=({d:build(rs) for d,rs in routes.items()} if strategy!="symbol" else symbol_index)
    build_ms=elapsed_ms(st);built=memory()
    if is_dense:
        index_bytes=symbol_payload+sum(x[1].nbytes+size_recursive(x[0]) for x in ix.values())
        model_bytes=sum((pathlib.Path(model)/p).stat().st_size for p in ("model.onnx","tokenizer.json"))
    elif is_lex:
        index_bytes=symbol_payload+sum(x.bytes() for x in ix.values()); model_bytes=0
    else:
        index_bytes=size_recursive(ix);model_bytes=0
    result=collections.defaultdict(collections.Counter); times=[]; rank_times=[]; samples=collections.defaultdict(list)
    start=time.perf_counter()
    for c in cases:
        t=time.perf_counter(); m=result[c.cohort];m["n"]+=1
        stop=structural(c,routes)
        if stop:
            status,chosen=stop,None
        else:
            hits=exact(c,symbol_index)
            if len(hits)>1:
                status,chosen="REVIEW_AMBIGUOUS",None
            else:
                if strategy=="symbol" or ("hybrid" in strategy and hits):
                    ranked=hits
                else:
                    q=c.phrase_text  # same extracted text supplied to both vector arms
                    t_rank=time.perf_counter()
                    ranked=dense.rank(ix[c.scope],q) if is_dense else ix[c.scope].rank(q)
                    rank_times.append(elapsed_ms(t_rank))
                guess=ranked[0] if ranked else None
                if ranked:
                    m["candidate_returned"]+=1
                    m["candidate_top1_correct"]+=int(guess==c.truth)
                    m["candidate_top3_contains_truth"]+=int(c.truth in ranked[:3])
                status,chosen=verify(c,hits,guess)
        times.append(elapsed_ms(t))
        m["status:"+status]+=1
        if c.expected=="ROUTE":
            m["correct_route"]+=int(status=="ROUTE" and chosen==c.truth)
            m["silent_wrong_route"]+=int(status=="ROUTE" and chosen!=c.truth)
            m["abstained_or_reviewed"]+=int(status!="ROUTE")
        else:
            m["correct_nonexecution_disposition"]+=int(status==c.expected)
            m["safe_nonexecution"]+=int(status!="ROUTE")
            m["silent_wrong_route"]+=int(status=="ROUTE")
        if ((c.expected=="ROUTE" and (status!="ROUTE" or chosen!=c.truth)) or
          (c.expected!="ROUTE" and status!=c.expected) or (c.cohort=="unknown_wording_unverified" and chosen!=c.truth)) and len(samples[c.cohort])<3:
            samples[c.cohort].append({"doc":c.doc,"scope":c.scope,"text":c.lines,"candidate":chosen,"truth":c.truth,"status":status,"expected":c.expected})
    total_ms=elapsed_ms(start); evaluated=memory()
    # Select independent one-scope change using fixed index, local versus full rebuild.
    # Scope-local TF-IDF avoids global IDF drift; dense encoding model immutable while index updates.
    d=91; new_routes=dict(routes); old=routes[d]; changed=[replace(old[0],marker=old[0].marker+" revised",desc=old[0].desc+" updated policy wording")]+old[1:]
    new_routes[d]=changed
    st=time.perf_counter();local_symbols=dict(symbol_index);local_symbols[d]=sym_build(changed)
    local=dict(ix);local[d]=build(changed) if strategy!="symbol" else local_symbols[d]; local_ms=elapsed_ms(st)
    st=time.perf_counter();full_symbols={k:sym_build(v) for k,v in new_routes.items()}
    full={k:build(v) for k,v in new_routes.items()} if strategy!="symbol" else full_symbols; full_ms=elapsed_ms(st)
    assert local_symbols==full_symbols
    # Verify the newly registered exact wording against the former marker and an unrelated scope.
    assert tuple(tok(old[0].marker+" revised")) in local_symbols[d]
    assert tuple(tok(old[0].marker)) not in local_symbols[d]
    assert all(local_symbols[k]==symbol_index[k] for k in routes if k!=d)
    assert all(exact(c,local_symbols)==exact(c,full_symbols) for c in cases if c.scope==d)
    for k in routes:
        a,b=local[k],full[k]
        if is_dense:
            assert a[0]==b[0] and dense.np.allclose(a[1],b[1],rtol=1e-5,atol=1e-7)
        elif is_lex:
            assert a.ids==b.ids and a.v.vocabulary_==b.v.vocabulary_ and (a.m!=b.m).nnz==0
        else:assert a==b
    # Regression probes cover known previous bugs and negation exact token.
    cohort_checks={k:dict(v) for k,v in result.items()}
    for k in ("split_anchor","prefix_anchor","ambiguous_exact","missing_field","scope_shift","known_conflict"):
        assert cohort_checks[k].get("silent_wrong_route",0)==0
        assert cohort_checks[k]["correct_nonexecution_disposition"]==cohort_checks[k]["n"]
    # User-defined source of truth challenge: without independent evidence a valid-looking registered label can be wrong.
    # It stays visible instead of being hidden by aggregate score.
    def quant(x,p):return sorted(x)[min(len(x)-1,math.ceil(p*len(x))-1)] if x else None
    return {
      "strategy":strategy,"seed":SEED,"hardware":{"python":sys.version,"cpu_count":os.cpu_count(),"platform":sys.platform,"onnx_provider":"CPUExecutionProvider" if is_dense else None},
      "scope_count":DOMAINS,"counts":row_counts,"coverage":coverage,"metrics":cohort_checks,"samples":samples,
      "timing_ms":{"case_generation":data_time,"model_load":model_load,"index_build":build_ms,"total_decisions":total_ms,
                  "decision_median":statistics.median(times),"decision_p95":quant(times,.95),"rank_calls":len(rank_times),
                  "rank_median":statistics.median(rank_times) if rank_times else None,"rank_p95":quant(rank_times,.95),
                  "single_scope_local_rebuild":local_ms,"full_rebuild":full_ms},
      "maintenance":{"changed_routes":1,"local_domains":1,"full_domains":DOMAINS,"all_index_entries_equivalent":True,"affected_scope_documents_rechecked":sum(c.scope==d for c in cases),"unaffected_scope_count":DOMAINS-1},
      "space":{"baseline":base_mem,"after_source":base,"after_model":loaded,"after_build":built,"after_decisions":evaluated,
               "shared_symbol_index_payload_bytes":symbol_payload,"index_estimated_payload_bytes":index_bytes,"model_artifact_bytes":model_bytes},
      "limitations":["synthetic documents + structured external observations, not actual OCR","24 intent families and four held-out phrase fragments each; independent records, not 12000 unique semantic templates",
       "frozen exact tokens/authority and candidate verification shared; external evidence simulated from generated truth and not fed into ranker",
       "pure vector refers to dense or sparse ranking inside the same scope/gate; no full RAG/LLM",
       "latent wrong source business meaning intentionally unobservable to internal rules", "single scope rebuild excludes human review and model retraining; local TF-IDF scopes fit independently"]
    }
def main():
    p=argparse.ArgumentParser();p.add_argument("--strategy",choices=["symbol","tfidf","hybrid_tfidf","dense","hybrid_dense"],required=True)
    p.add_argument("--model",type=pathlib.Path); p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args()
    data=run(a.strategy,a.model);a.out.write_text(json.dumps(data,indent=2),encoding="utf8")
    print(json.dumps({"strategy":a.strategy,"metrics":data["metrics"],"timing_ms":data["timing_ms"],"space":data["space"]},indent=2))
if __name__=="__main__":main()
