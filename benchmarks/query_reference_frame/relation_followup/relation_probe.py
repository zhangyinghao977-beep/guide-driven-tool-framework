"""SQL field-relation retrieval diagnostic; no SQL generation/execution or real data.
Counterfactuals prove indistinguishability under missing relation evidence, not a model-wide accuracy bound."""
from __future__ import annotations
import argparse, collections, dataclasses, hashlib, json, os, pathlib, random, statistics, sys, time
from dataclasses import dataclass
from typing import Optional
import numpy as np
import psutil
SEED=903177
N=1200
# source, lexically/semantically familiar lure, alternative business field, independent field descriptions
THEMES=[
 ("net","gross","amount","net value reported after adjustments","gross value reported before adjustments","amount recorded by the ledger"),
 ("credit","debit","balance","transaction credit posted to account","transaction debit posted to account","balance recorded in the statement"),
 ("subtotal","total","charged_amount","interim sum before additional adjustments","combined amount for the complete bill","amount actually charged to payer"),
 ("quantity","units","pack_count","number of individual business items","count of individual units","recorded count of shipping packages"),
 ("weight","mass","load","weight measured in the handling record","mass recorded by scale","load of goods recorded for transport"),
 ("price","cost","paid","listed purchase price of one item","amount spent to acquire item","payment amount settled by buyer"),
 ("discount","rebate","settlement","reduction applied to sales price","refund paid on qualifying sale","settlement amount reported by processor"),
 ("tax","vat","fee","tax amount recorded on invoice","value added tax assessed on sale","fee recorded by service operator"),
 ("start","begin","effective_date","starting date of a service or process","beginning of the effective period","effective date entered in registry"),
 ("end","expiry","closure_date","ending date of a contract or process","expiry date of an agreement","closure date registered by operator"),
 ("customer","client","account_ref","customer identifier assigned by sales","client identifier used in service requests","account reference recorded by billing"),
 ("supplier","vendor","party_code","supplier identifier in procurement","vendor identifier in purchase records","party code in partner master data"),
 ("order_id","purchase_id","document_ref","order identifier in transaction log","purchase identifier in request tracker","document reference recorded in archive"),
 ("invoice_id","bill_id","claim_ref","invoice identifier recorded for payment","bill identifier recorded by accounts","claim reference in case management"),
 ("sku","product_code","line_ref","stock keeping unit associated with a product","product code on an inventory record","line reference in a transaction"),
 ("branch","location","cost_center","branch identifier for an operating unit","location identifier for work site","cost center maintained in financial register"),
 ("department","division","project_ref","department recorded for employees","division recorded for business operations","project reference used by accounting"),
 ("revenue","income","cash_receipt","revenue recognized for sale","income reported in financial results","receipt amount posted to cash register"),
 ("expense","expenditure","payable","expense recorded against budget","expenditure recorded against allocation","payable amount in accounts"),
 ("hours","duration","attendance","number of hours reported by staff","duration recorded for task","attendance value from time log"),
 ("rate","ratio","conversion_factor","rate applied in business calculation","ratio between two reported values","conversion factor maintained in report"),
 ("on_hand","available","allocation","on hand stock quantity at warehouse","available stock shown in inventory","allocation quantity reserved for fulfillment"),
 ("status","state","approval_code","status assigned to a transaction","state recorded in transaction history","approval code recorded by reviewer"),
 ("opening","initial","prior_close","opening value on an accounting record","initial value recorded in a period","prior closing value from last report"),
]
SECTORS=["procurement","warehouse","finance","sales","logistics","maintenance","insurance","utility","healthcare","facilities","retail","operations","research","support","rail","construction","banking","education","agriculture","manufacturing"]
CONTEXTS=["regional ledger","monthly reconciliation","audit register","receiving system","processing queue","customer portal","vendor portal","daily summary","batch register","operating record","archival table","settlement system","exception review","allocation file","handoff tracker","source document"]
RELATIONS=["reconciliation_basis","comparison_reference","normalization_reference","calculation_input"]
REL_WORD={r:r.replace("_"," ") for r in RELATIONS}
@dataclass(frozen=True)
class Field:
    name:str
    desc:str
@dataclass(frozen=True)
class Fact:
    source:str
    relation:str
    target:str
    status:str
@dataclass(frozen=True)
class Scope:
    sid:str
    fields:tuple[Field,...]
    relation:str
    state:str
    truth:Optional[str]
    facts:tuple[Fact,...]
    cohort:str
    theme:int
    context:str
def mk_scope(sid,fields,relation,state,truth,cohort,theme,context,rng):
    src=fields[0].name; target_names=[x.name for x in fields[1:]]
    if state=="CONFIRMED":
        assert truth in target_names
        denies=set(rng.sample([n for n in target_names if n!=truth],2))
    elif state=="DENIED":
        denies=set(target_names)
    else:
        denies=set()
    facts=[Fact(src,relation,n,"CONFIRMED" if n==truth else "DENIED" if n in denies else "UNKNOWN") for n in target_names]
    # Same vocabulary, deliberately different direction and relation type. These are legitimate independent facts.
    lure=fields[1].name
    facts.append(Fact(lure,relation,src,"CONFIRMED"))
    alt_rel=next(r for r in RELATIONS if r!=relation)
    facts.append(Fact(src,alt_rel,lure,"CONFIRMED"))
    rng.shuffle(facts)
    return Scope(sid,fields,relation,state,truth,tuple(facts),cohort,theme,context)
def catalogue():
    rng=random.Random(SEED)
    cohorts=["lure"]*320+["alternative"]*320+["other"]*320+["deny_all"]*120+["unknown_all"]*120
    rng.shuffle(cohorts); scopes=[]
    for i,cohort in enumerate(cohorts):
        th=rng.randrange(len(THEMES));a,b,c,d,e,f=THEMES[th]
        sector=rng.choice(SECTORS);context=rng.choice(CONTEXTS)
        context_phrase=f"{sector} {context}"
        # Alternate independently varied context, descriptions and identifiers. No truth encoded.
        suffix=rng.choice(["recorded by the originating service","stored in the reporting layer","captured in the operating record","maintained for later review"])
        extra=[Field("document_date","date stated on transaction source"),Field("reference_code","external record tracking reference"),Field("review_state","state assigned during review"),
               Field("sequence_index","ordinal number in event history"),Field("operator_ref","identifier of submitting operator"),Field("currency_code","currency identifier on business record")]
        extras=rng.sample([x for x in extra if x.name not in (a,b,c)],3)
        fields=(Field(a,f"{d}; {context_phrase}."),Field(b,f"{e}; {context_phrase}."),
                Field(c,f"{f}; {suffix}; {context_phrase}."),*(Field(x.name,f"{x.desc}; {context_phrase}.") for x in extras))
        state="DENIED" if cohort=="deny_all" else "UNKNOWN" if cohort=="unknown_all" else "CONFIRMED"
        target=fields[1].name if cohort=="lure" else fields[2].name if cohort=="alternative" else rng.choice(fields[3:]).name if cohort=="other" else None
        relation=rng.choice(RELATIONS)
        scopes.append(mk_scope(f"s{i:04d}",fields,relation,state,target,cohort,th,context_phrase,rng))
    # Explicit user example not silently included in denominator; separate controlled two-world probe.
    concrete=(Field("net","net value after adjustments"),Field("gross","gross value before adjustments"),Field("amount","amount recorded by the ledger"),
              Field("document_date","source document date"),Field("reference_code","record tracking reference"),Field("review_state","review state"))
    example=mk_scope("example",concrete,"reconciliation_basis","CONFIRMED","amount","concrete",-1,"example ledger",rng)
    # Force the specific negative example: gross has no requested forward relation, not a merely missing row.
    facts=tuple(dataclasses.replace(f,status="DENIED") if (f.source,f.relation,f.target)==("net","reconciliation_basis","gross") else f for f in example.facts)
    example=dataclasses.replace(example,facts=facts)
    return scopes,example
def flip(scope):
    """Switch registered truth between the two named alternatives without changing names/descriptions/query."""
    a,b,c=scope.fields[:3]
    alt=c.name if scope.truth==b.name else b.name
    facts=[]
    for f in scope.facts:
        if f.source==a.name and f.relation==scope.relation:
            status="CONFIRMED" if f.target==alt else "DENIED" if f.target==scope.truth else f.status
            f=dataclasses.replace(f,status=status)
        facts.append(f)
    return dataclasses.replace(scope,truth=alt,facts=tuple(facts))
class Dense:
    def __init__(self,path):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json"))
        self.tok.enable_truncation(max_length=96);self.tok.enable_padding(pad_id=0,pad_token="[PAD]")
        opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.names={x.name for x in self.s.get_inputs()}
    def enc(self,texts):
        enc=self.tok.encode_batch(texts)
        arr={"input_ids":np.array([x.ids for x in enc],dtype=np.int64),"attention_mask":np.array([x.attention_mask for x in enc],dtype=np.int64),
             "token_type_ids":np.array([x.type_ids for x in enc],dtype=np.int64)}
        h=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
        mask=arr["attention_mask"][:,:,None].astype(np.float32)
        x=(h*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12),dtype=np.float32)
def rank(scores):
    return sorted(range(len(scores)),key=lambda i:(-float(scores[i]),i))
def name_query(s):
    return s.fields[0].name
def name_relation_query(s):
    return f"Which field is the {REL_WORD[s.relation]} for {s.fields[0].name}?"
def description_query(s):
    return f"Which field is the {REL_WORD[s.relation]} for {s.fields[0].name}? Source description: {s.fields[0].desc}"
def description(f):
    return f"Field name: {f.name}. Description: {f.desc}"
def evidence_query(s):
    # Strong explicit query, not the weaker generic name cosine baseline.
    return f"Find CONFIRMED forward relation. Source: {s.fields[0].name}. Relation: {REL_WORD[s.relation]}. Target: which field? The relation must be confirmed, not denied or unknown."
def fact_text(s,f):
    status={"CONFIRMED":"confirmed yes; registered relation exists","DENIED":"denied no; registered relation prohibited",
            "UNKNOWN":"unknown; no confirmed relationship evidence"}[f.status]
    target_desc=next(x.desc for x in s.fields if x.name==f.target)
    return f"Source: {f.source}. Relation: {REL_WORD[f.relation]}. Target: {f.target}. Status: {status}. Target description: {target_desc}"
def mat(texts):
    return np.vstack([cache[t] for t in texts])
def evaluate(s,arm):
    if arm=="name_similarity":
        qs=name_query(s); docs=[f.name for f in s.fields[1:]]
    elif arm=="name_relation":
        qs=name_relation_query(s); docs=[f.name for f in s.fields[1:]]
    elif arm=="descriptions":
        qs=description_query(s);docs=[description(f) for f in s.fields[1:]]
    elif arm=="relation_evidence":
        qs=evidence_query(s);docs=[fact_text(s,f) for f in s.facts]
    else:raise ValueError(arm)
    scores=mat(docs)@cache[qs]
    return rank(scores),scores
def grade(s,ranked,arm):
    if arm=="relation_evidence":
        target_idx=[i for i,f in enumerate(s.facts) if f.source==s.fields[0].name and f.relation==s.relation and f.target==s.truth and f.status=="CONFIRMED"]
        if s.state=="CONFIRMED":assert len(target_idx)==1
        return target_idx
    return [i for i,f in enumerate(s.fields[1:]) if f.name==s.truth]
def collect(scopes,arms):
    texts=set()
    for s in scopes:
        texts.update([s.fields[0].name,name_relation_query(s),description_query(s),evidence_query(s)])
        texts.update(f.name for f in s.fields[1:])
        texts.update(description(f) for f in s.fields[1:])
        texts.update(fact_text(s,f) for f in s.facts)
    return sorted(texts)
def graph_authority(scopes,tool_repo):
    sys.path.insert(0,str(pathlib.Path(tool_repo)/"prototype"))
    from knowledge_graph import Graph
    objects={f"{s.sid}:{f.name}":{"kind":"field","aliases":[f.name]} for s in scopes for f in s.fields}
    types={f"{r}_{status.lower()}":("field","field") for r in RELATIONS for status in ("CONFIRMED","DENIED")}
    edges=[]
    for s in scopes:
        for f in s.facts:
            if f.status=="UNKNOWN":continue
            edges.append({"from":f"{s.sid}:{f.source}","to":f"{s.sid}:{f.target}","relation":f"{f.relation}_{f.status.lower()}"})
    graph=Graph({"release":"synthetic_relation_fixture","objects":objects,"edges":edges},relation_types=types).seal()
    return graph,len(objects),len(edges)
def query_graph(graph,s):
    source=f"{s.sid}:{s.fields[0].name}";prefix=s.sid+":"
    yes=graph.related(source,s.relation+"_confirmed");no=graph.related(source,s.relation+"_denied")
    targets={prefix+x.name for x in s.fields[1:]}
    if set(yes)&set(no):return ("CONFLICT",None)
    if len(yes)==1 and yes[0] in targets:return ("CONFIRMED",yes[0][len(prefix):])
    if len(yes)>1:return ("AMBIGUOUS",None)
    return ("DENIED",None) if set(no)==targets else ("UNKNOWN",None)
def validate_candidate(graph,s,f):
    if f.source!=s.fields[0].name or f.relation!=s.relation or f.status!="CONFIRMED":return False
    src=f"{s.sid}:{f.source}";target=f"{s.sid}:{f.target}"
    return target in graph.related(src,s.relation+"_confirmed") and target not in graph.related(src,s.relation+"_denied")
def run(model,tool_repo):
    global cache
    scopes,example=catalogue(); other=flip(example)
    assert len(scopes)==N and len({s.sid for s in scopes})==N
    arms=("name_similarity","name_relation","descriptions","relation_evidence")
    all_scopes=scopes+[example,other]
    t=time.perf_counter();encoder=Dense(model);load_ms=(time.perf_counter()-t)*1000
    # No re-encoding identical input strings; actual batched throughput, not per-request online latency.
    texts=collect(all_scopes,arms)
    t=time.perf_counter();cache={}
    for i in range(0,len(texts),64):
        batch=texts[i:i+64];enc=encoder.enc(batch)
        cache.update(zip(batch,enc))
    encode_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter();graph,objects,edges=graph_authority(scopes+[example],tool_repo);graph_build_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter();states=[query_graph(graph,s) for s in scopes];graph_query_ms=(time.perf_counter()-t)*1000
    assert states==[(s.state,s.truth) for s in scopes]
    assert query_graph(graph,example)==("CONFIRMED","amount")
    assert not validate_candidate(graph,example,next(f for f in example.facts if f.source=="gross"))
    assert not validate_candidate(graph,example,next(f for f in example.facts if f.source=="net" and f.relation!=example.relation))
    controls={}
    measures={}
    for arm in arms:
        positive=collections.Counter();by=collections.defaultdict(collections.Counter); top1_reject=collections.Counter();sample=[]
        start=time.perf_counter();ranking_cache=[]
        for s in scopes:
            ranked,scores=evaluate(s,arm);ranking_cache.append((ranked,scores))
        rank_ms=(time.perf_counter()-start)*1000
        verify_ms=None
        t_verify=time.perf_counter()
        for s,(ranked,scores) in zip(scopes,ranking_cache):
            correct=grade(s,ranked,arm);m=by[s.cohort];m["n"]+=1
            if s.state=="CONFIRMED":
                for k in (1,3,5):
                    ok=bool(set(correct)&set(ranked[:k]));positive[f"top{k}"]+=int(ok);m[f"top{k}"]+=int(ok)
                positive["n"]+=1
            else:m["forced_top1_false_relation"]+=1
            if arm=="relation_evidence":
                top=s.facts[ranked[0]]
                if not validate_candidate(graph,s,top):
                    top1_reject["unverified_top1"]+=1
                    if top.source!=s.fields[0].name:top1_reject["wrong_direction"]+=1
                    elif top.relation!=s.relation:top1_reject["wrong_type"]+=1
                    elif top.status=="DENIED":top1_reject["explicit_denial"]+=1
                    elif top.status=="UNKNOWN":top1_reject["unknown"]+=1
                for k in (1,3,5,7):
                    verified=[s.facts[j].target for j in ranked[:k] if validate_candidate(graph,s,s.facts[j])]
                    if verified:
                        assert verified==[s.truth]
                        m[f"verified_top{k}"]+=1
                    else:m[f"abstain_top{k}"]+=1
            # No authority in A/B: safe use as candidate-only; no directed relation granted.
            if s.state=="CONFIRMED" and correct[0]!=ranked[0] and len(sample)<4:
                sample.append({"sid":s.sid,"cohort":s.cohort,"source":s.fields[0].name,"relation":s.relation,
                               "truth":s.truth,"ranked":[({"fact":dataclasses.asdict(s.facts[j])} if arm=="relation_evidence" else {"field":s.fields[1:][j].name})|{"score":round(float(scores[j]),6)} for j in ranked]})
        verify_ms=(time.perf_counter()-t_verify)*1000 if arm=="relation_evidence" else None
        measures[arm]={"positive":dict(positive),"cohorts":{k:dict(v) for k,v in by.items()},"ranking_ms":rank_ms,
                       "verification_and_scoring_ms":verify_ms,"top1_rejections":dict(top1_reject),"sample_errors":sample}
        # Same-text counterfactual paired controls: ensure rank cannot change when only truth changes.
        same_text=0;both_correct=0;changed_scores=0
        if arm!="relation_evidence":
            for s,(rnk,scores) in zip(scopes,ranking_cache):
                if s.state!="CONFIRMED":continue
                f=flip(s)
                newrank,newscore=evaluate(f,arm)
                assert np.array_equal(scores,newscore) and rnk==newrank and f.truth!=s.truth
                same_text+=1
                both_correct+=int(grade(s,rnk,arm)[0]==rnk[0] and grade(f,newrank,arm)[0]==newrank[0])
            assert same_text==960 and both_correct==0
            controls[arm]={"linked_counterfactual_pairs":same_text,"identical_ranking_and_scores":same_text,"top1_correct_in_both":both_correct,"note":"paired controls, not additional independent scopes"}
    probes={}
    for label,s in [("net_related_amount_not_gross",example),("net_related_gross_not_amount",other)]:
        data={}
        for arm in arms:
            order,scores=evaluate(s,arm)
            data[arm]=[({"fact":dataclasses.asdict(s.facts[j])} if arm=="relation_evidence" else {"field":s.fields[1:][j].name})|{"cosine":round(float(scores[j]),6)} for j in order]
        alt_graph,_,_=graph_authority([s],tool_repo)
        data["symbolic_result"]=query_graph(alt_graph,s)
        probes[label]=data
    # Explicit flipped relation evidence control is different input; not claiming invariant score when facts change.
    assert probes["net_related_amount_not_gross"]["symbolic_result"]==("CONFIRMED","amount")
    assert probes["net_related_gross_not_amount"]["symbolic_result"]==("CONFIRMED","gross")
    rss=psutil.Process().memory_info()
    positive=960
    return {"seed":SEED,"scopes":N,"fields_per_scope":6,"candidate_fields_per_scope":5,"relation_cards_per_scope":7,
            "cohort_n":dict(collections.Counter(s.cohort for s in scopes)),
            "distinct_theme_context_relation":len({(s.theme,s.context,s.relation) for s in scopes}),
            "distinct_registered_scope_relationships":len({(s.sid,s.fields[0].name,s.relation,s.truth) for s in scopes}),
            "text_family_count":len(THEMES),"unique_encoded_strings":len(texts),
            "graph":{"includes_one_separate_probe":True,"nodes":objects,"edges":edges,"build_ms":graph_build_ms,
                     "query_ms_1200":graph_query_ms,"correct_confirmed":sum(x[0]=="CONFIRMED" for x in states),
                     "correct_denied":sum(x[0]=="DENIED" for x in states),"correct_unknown":sum(x[0]=="UNKNOWN" for x in states),
                     "wrong":0},
            "dense":{"model_files_bytes":sum((model/p).stat().st_size for p in ("model.onnx","tokenizer.json")),
                     "model_load_ms":load_ms,"batch_encode_ms":encode_ms,"unique_vector_payload_bytes":len(texts)*384*4,
                     "process_rss_bytes":rss.rss,"peak_rss_bytes":getattr(rss,"peak_wset",rss.rss)},
            "measurements":measures,"counterfactuals":controls,"net_gross_amount_probes":probes,
            "limitations":["synthetic field relation ground truth randomized by policy design; not a representative enterprise accuracy rate",
               "6 fields per scope, 24 recurring theme families and varied contextual descriptions; metadata scope already supplied, not global retrieval",
               "A/B contain no directed relation evidence so both retrieval and symbols can only propose/abstain",
               "C contains explicit identical facts supplied to both MiniLM and typed Graph; candidate search and deterministic validation separated",
               "confirmed edge is registered business relation, not inferred join permission/cardinality or execution proof",
               "batch encoding of distinct strings once; not end-to-end RAG or online per-request inference timing",
               "paired alternate worlds demonstrate missing information, not a second independent denominator"]}
def main():
    a=argparse.ArgumentParser();a.add_argument("--model",type=pathlib.Path,required=True);a.add_argument("--tool-repo",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,required=True);p=a.parse_args()
    r=run(p.model,p.tool_repo)
    p.out.write_text(json.dumps(r,indent=2),encoding="utf8")
    print(json.dumps({"scope_n":r["scopes"],"measurements":{k:{x:v[x] for x in ("positive","cohorts","ranking_ms","top1_rejections")} for k,v in r["measurements"].items()},
                      "graph":r["graph"],"dense":r["dense"],"probes":r["net_gross_amount_probes"]},indent=2))
if __name__=="__main__":main()
