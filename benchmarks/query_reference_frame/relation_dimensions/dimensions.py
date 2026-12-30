"""One-factor SQL relation card contrasts using actual pinned MiniLM embeddings.
Synthetic controlled facts, not SQL execution, OCR, end-to-end RAG, or natural business accuracy."""
from __future__ import annotations
import argparse, collections, hashlib, json, math, pathlib, random, statistics, sys, time
from dataclasses import dataclass, asdict, replace
import numpy as np
N=720
SEED=619583
THEMES=[
("net","gross","amount"),("credit","debit","balance"),("subtotal","total","charged_amount"),
("quantity","units","pack_count"),("weight","mass","load"),("price","cost","paid"),
("discount","rebate","settlement"),("tax","vat","fee"),("start","begin","effective_date"),
("end","expiry","closure_date"),("customer","client","account_ref"),("supplier","vendor","party_code"),
("order_id","purchase_id","document_ref"),("invoice_id","bill_id","claim_ref"),("sku","product_code","line_ref"),
("branch","location","cost_center"),("department","division","project_ref"),("revenue","income","cash_receipt"),
("expense","expenditure","payable"),("hours","duration","attendance"),("rate","ratio","conversion_factor"),
("on_hand","available","allocation"),("status","state","approval_code"),("opening","initial","prior_close")]
RELATIONS=["reconciliation basis","comparison reference","normalization reference","calculation input"]
SECTORS=["procurement","warehouse","finance","sales","logistics","maintenance","insurance","utility","healthcare","facilities","retail","operations","research","support","rail","construction","banking","education","agriculture","manufacturing"]
CONTEXTS=["regional ledger","monthly reconciliation","audit register","receiving system","processing queue","customer portal","vendor portal","daily summary","batch register","operating record","archival table","settlement system","exception review","allocation file","handoff tracker","source document"]
# These are declared discrete values; no generic semantic global interpretation.
CONDITIONS=[("document status","active","cancelled"),("payment status","paid","unpaid"),("review status","approved","rejected"),
            ("period","current","prior"),("delivery status","received","returned"),("market","domestic","foreign"),
            ("tax status","taxable","exempt"),("contract state","open","closed")]
@dataclass(frozen=True)
class Fact:
    source:str
    relation:str
    target:str
    scope:str
    condition_key:str
    condition_value:str
    state:str
@dataclass(frozen=True)
class Context:
    cid:str
    theme:int
    domain:str
    positive:Fact
    different_relation:str
    different_scope:str
    different_condition:str
    query_style:int
def catalog():
    rng=random.Random(SEED)
    # Balance 24 theme families × 30 contexts, independently varied scopes/conditions/type and direction.
    order=[i for i in range(len(THEMES)) for _ in range(N//len(THEMES))]
    rng.shuffle(order)
    result=[]
    for i,theme in enumerate(order):
        a,b,c=THEMES[theme]
        source,target=(a,c) if rng.randrange(2)==0 else (c,a)
        domain=rng.choice(SECTORS)+" "+rng.choice(CONTEXTS)
        # Scope strings preserve exact format; paired numeric identifiers same width (not same sector shift).
        scope_a,scope_b=rng.sample(range(1000,9999),2)
        rel_a,rel_b=rng.sample(RELATIONS,2)
        key,value_a,value_b=rng.choice(CONDITIONS)
        if rng.randrange(2):value_a,value_b=value_b,value_a
        p=Fact(source,rel_a,target,f"tenant_{scope_a} {domain}",key,value_a,"confirmed")
        result.append(Context(f"ctx{i:04d}",theme,domain,p,rel_b,f"tenant_{scope_b} {domain}",value_b,rng.randrange(3)))
    # User literal example, not included in denominator.
    example=Context("literal_net_amount",-1,"finance ledger",Fact("net","reconciliation basis","amount","tenant_1234 finance ledger","document status","active","confirmed"),
                    "comparison reference","tenant_5678 finance ledger","cancelled",0)
    assert len(result)==N and len({c.positive for c in result})==N
    return result,example
def cards(c):
    p=c.positive
    return {
      "confirmed":p,
      "reverse":replace(p,source=p.target,target=p.source),
      "type":replace(p,relation=c.different_relation),
      "denied":replace(p,state="denied"),
      "unknown":replace(p,state="unknown"),
      "scope":replace(p,scope=c.different_scope),
      "condition":replace(p,condition_value=c.different_condition),
    }
PAIRS={
 "direction":("confirmed","reverse"),
 "relation_type":("confirmed","type"),
 "confirmed_vs_denied":("confirmed","denied"),
 "confirmed_vs_unknown":("confirmed","unknown"),
 "denied_vs_unknown":("denied","unknown"),
 "scope":("confirmed","scope"),
 "condition":("confirmed","condition")
}
def card_text(f):
    # Fixed serialization and field order; only the named dimension differs.
    return f"Source: {f.source}. Relation: {f.relation}. Target: {f.target}. Scope: {f.scope}. Condition: {f.condition_key}={f.condition_value}. State: {f.state}."
def query(f,style):
    # The text is deliberately not identical to the catalogue card. The same query template is used for both worlds.
    if style==0:
        return f"Find the {f.state} {f.relation} from {f.source} to {f.target} within {f.scope} when {f.condition_key} is {f.condition_value}."
    if style==1:
        return f"In {f.scope}, where {f.condition_key} equals {f.condition_value}, is there a {f.state} link from {f.source} to {f.target} for {f.relation}?"
    return f"Check a {f.state} relationship: {f.source} to {f.target} for {f.relation}, subject to {f.condition_key} being {f.condition_value}, in {f.scope}."
def assert_dimensions(c):
    fs=cards(c); p=fs["confirmed"]
    differences={}
    for key,alt in fs.items():
        d={k for k in asdict(p) if getattr(p,k)!=getattr(alt,k)}
        exp={"confirmed":set(),"reverse":{"source","target"},"type":{"relation"},"denied":{"state"},"unknown":{"state"},"scope":{"scope"},"condition":{"condition_value"}}[key]
        assert d==exp
        differences[key]=sorted(d)
    a,b=fs["denied"],fs["unknown"]
    assert {k for k in asdict(a) if getattr(a,k)!=getattr(b,k)}=={"state"}
    return differences
def actual_record_disposition(request,record):
    """Independent exact typed certificate check; not an LLM verdict.
    Query asks about a state; matching a denial or unknown fact never grants execution."""
    attrs=("source","relation","target","scope","condition_key","condition_value")
    if any(getattr(request,k)!=getattr(record,k) for k in attrs):return "NOT_APPLICABLE"
    if record.state=="denied":return "DENIED"
    if record.state=="unknown":return "UNKNOWN"
    if record.state=="confirmed":return "CONFIRMED"
    raise ValueError(record.state)
def actual_state_match(request,record):
    state=actual_record_disposition(request,record)
    return state==request.state.upper()
def exact_pair(c):
    fs=cards(c)
    for dim,(left,right) in PAIRS.items():
        f,g=fs[left],fs[right]
        assert actual_state_match(f,f) and not actual_state_match(f,g)
        assert actual_state_match(g,g) and not actual_state_match(g,f)
        # Primary question seeks left fact; for denied-v-unknown it seeks denial, not authorization.
        if dim in ("confirmed_vs_denied","confirmed_vs_unknown","denied_vs_unknown"):
            assert actual_record_disposition(f,g)==g.state.upper()
        else:
            assert actual_record_disposition(f,g)=="NOT_APPLICABLE"
class Dense:
    def __init__(self,path):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json"))
        self.tok.enable_truncation(max_length=128)
        self.tok.enable_padding(pad_id=0,pad_token="[PAD]")
        opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.names={x.name for x in self.s.get_inputs()}
    def encode(self,texts):
        enc=self.tok.encode_batch(texts)
        arr={"input_ids":np.array([x.ids for x in enc],dtype=np.int64),
             "attention_mask":np.array([x.attention_mask for x in enc],dtype=np.int64),
             "token_type_ids":np.array([x.type_ids for x in enc],dtype=np.int64)}
        h=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
        mask=arr["attention_mask"][:,:,None].astype(np.float32)
        x=(h*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12),dtype=np.float32)
def choice(margin,eps=1e-6):
    return "preferred" if margin>eps else "reversal" if margin < -eps else "tie"
def score(c,cache):
    fs=cards(c);ret={}
    for dim,(l,r) in PAIRS.items():
        f,g=fs[l],fs[r]
        # 2×2 matrix: identical card texts and paired inverse queries.
        # Margin sign is defined in favor of the correct answer in each world.
        qf,qg=query(f,c.query_style),query(g,c.query_style)
        cf,cg=card_text(f),card_text(g)
        a=float(cache[qf]@cache[cf]);b=float(cache[qf]@cache[cg])
        d=float(cache[qg]@cache[cf]);e=float(cache[qg]@cache[cg])
        m1=a-b;m2=e-d
        ret[dim]={"left":l,"right":r,"scores":{"left_query_left_card":a,"left_query_right_card":b,"right_query_left_card":d,"right_query_right_card":e},
                  "margins":{"left_query":m1,"right_query":m2},"preference":{"left_query":choice(m1),"right_query":choice(m2)},
                  "actual":{"left_query_left_card":actual_record_disposition(f,f),"left_query_right_card":actual_record_disposition(f,g),
                            "right_query_left_card":actual_record_disposition(g,f),"right_query_right_card":actual_record_disposition(g,g)}}
    return ret
def margin_summary(xs):
    arr=sorted(xs)
    percentile=lambda p:arr[min(len(arr)-1,math.ceil(p*len(arr))-1)]
    return {"n":len(xs),"mean":statistics.fmean(xs),"median":statistics.median(xs),
            "p05":percentile(.05),"p95":percentile(.95),"strict_preference":sum(choice(x)=="preferred" for x in xs),
            "numeric_tie_eps_1e-6":sum(choice(x)=="tie" for x in xs),"reversal":sum(choice(x)=="reversal" for x in xs),
            "near_tie_abs_le_0_005":sum(abs(x)<=.005 for x in xs)}
def summarize(rows):
    out={}
    for dim in PAIRS:
        vals=[x["pairs"][dim] for x in rows]
        l=[x["margins"]["left_query"] for x in vals];r=[x["margins"]["right_query"] for x in vals]
        out[dim]={"left_query":margin_summary(l),"inverse_query":margin_summary(r),
                  "both_preferred":sum(choice(a)==choice(b)=="preferred" for a,b in zip(l,r)),
                  "same_top_card_under_inverse_query":sum((choice(a)=="preferred" and choice(b)=="reversal") or (choice(a)=="reversal" and choice(b)=="preferred") for a,b in zip(l,r)),
                  "both_reversed":sum(choice(a)==choice(b)=="reversal" for a,b in zip(l,r)),
                  "exact_checks_both_queries":len(vals)*2,
                  "sample_reversed":[{"cid":row["cid"],"context":row["context"],"evidence":row["pairs"][dim]} for row in rows if row["pairs"][dim]["preference"]["left_query"]=="reversal"][:3]}
    return out
def run(model,output):
    import psutil
    scopes,probe=catalog();contexts=scopes+[probe]
    texts=set()
    for c in contexts:
        assert_dimensions(c);exact_pair(c)
        for f in cards(c).values():
            texts.add(card_text(f));texts.add(query(f,c.query_style))
    texts=sorted(texts)
    t=time.perf_counter();encoder=Dense(model);load_ms=(time.perf_counter()-t)*1000
    # Validate no truncation of case text: tokenizer configured at 128, all records substantially shorter.
    # Use untruncated tokenizer state briefly to inspect lengths before restoring it.
    encoder.tok.no_truncation()
    max_tokens=max(len(encoder.tok.encode(x,add_special_tokens=True).ids) for x in texts)
    assert max_tokens <=128
    encoder.tok.enable_truncation(max_length=128)
    cache={};t=time.perf_counter()
    for i in range(0,len(texts),64):
        b=texts[i:i+64];cache.update(zip(b,encoder.encode(b)))
    encode_ms=(time.perf_counter()-t)*1000
    start=time.perf_counter()
    rows=[{"cid":c.cid,"context":asdict(c),"pairs":score(c,cache)} for c in scopes]
    rank_ms=(time.perf_counter()-start)*1000
    probe_row={"context":asdict(probe),"cards":{k:card_text(f) for k,f in cards(probe).items()},"queries":{k:query(f,probe.query_style) for k,f in cards(probe).items()},"pairs":score(probe,cache)}
    output.mkdir(parents=True,exist_ok=True)
    fixture=output/"dataset.jsonl"
    with fixture.open("w",encoding="utf8",newline="\n") as h:
        for c in contexts:
            h.write(json.dumps({"context":asdict(c),"cards":{k:card_text(f) for k,f in cards(c).items()},
                                "queries":{k:query(f,c.query_style) for k,f in cards(c).items()}},ensure_ascii=False)+"\n")
    raw=output/"pair_scores.jsonl"
    with raw.open("w",encoding="utf8",newline="\n") as h:
        for row in rows:h.write(json.dumps(row,ensure_ascii=False)+"\n")
    rss=psutil.Process().memory_info()
    result={"n_independent_contexts":len(scopes),"separate_literal_probe":True,"theme_families":len(THEMES),
            "theme_context_relation_condition_combinations":len({(c.theme,c.domain,c.positive.relation,c.positive.condition_key,c.positive.condition_value) for c in scopes}),
            "seed":SEED,"query_template_counts":dict(collections.Counter(c.query_style for c in scopes)),
            "state_disposition_note":"The paired status queries ask about confirmed/denied/unknown fact state, not authorization; DENIED and UNKNOWN never authorize.",
            "numeric_tie_tolerance":1e-6,"near_tie_threshold":.005,"dimensions":summarize(rows),
            "net_amount_probe":probe_row,
            "dense":{"model_files_bytes":sum((model/p).stat().st_size for p in ("model.onnx","tokenizer.json")),
                     "unique_input_strings":len(texts),"max_tokens_no_truncation":max_tokens,
                     "load_ms":load_ms,"encode_ms":encode_ms,"cached_pair_scoring_ms":rank_ms,
                     "vector_payload_bytes":len(texts)*384*4,"peak_rss_bytes":getattr(rss,"peak_wset",rss.rss)},
            "exact_controls":{"state_and_applicability_checks":len(scopes)*len(PAIRS)*4,"all_pass":True,
                              "note":"A simple exact predicate checks all named types/slots and separate states; no new Tool core or graph implementation."},
            "files":{"dataset.jsonl":hashlib.sha256(fixture.read_bytes()).hexdigest(),
                     "pair_scores.jsonl":hashlib.sha256(raw.read_bytes()).hexdigest()},
            "limitations":["synthetic controlled field facts, known explicit input slots and scope; actual pretrained model inference",
                           "all 7 contrast dimensions and inversions run on same 720 contexts; not 5,040 independent contexts",
                           "template families recur, so not a representative enterprise schema benchmark",
                           "card order and query wording fixed, no LLM generation, specialized relation extractor, reranker, or SQL execution",
                           "cosine similarity not a calibrated truth probability; these measures compare local minimal contrasts only",
                           "cached cosine scoring excludes online inference, policy publication and human review"]}
    (output/"recorded.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print(json.dumps({"n":len(scopes),"dimensions":{k:{x:v[x] for x in ("left_query","inverse_query","both_preferred","same_top_card_under_inverse_query")} for k,v in result["dimensions"].items()},
                      "dense":result["dense"],"net_amount_probe":{k:v["scores"] for k,v in probe_row["pairs"].items()}},indent=2))
    return result
def main():
    p=argparse.ArgumentParser();p.add_argument("--model",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args()
    run(a.model,a.out)
if __name__=="__main__":main()
