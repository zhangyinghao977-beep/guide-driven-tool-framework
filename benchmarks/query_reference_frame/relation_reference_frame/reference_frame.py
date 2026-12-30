"""Reference-frame retrieval: fixed synthetic relationship cards, registered slot extraction,
bitmap AND/OR/NOT, same-authorized-pool MiniLM baseline and frame-guided candidate proposals.
No SQL execution or production authority claims."""
from __future__ import annotations
import argparse,collections,hashlib,json,math,pathlib,random,re,statistics,time
from dataclasses import dataclass,asdict,replace
import numpy as np
N=900
SEED=201713
# Source, familiar and alternative targets; catalogue descriptions vs separate held-out wording.
# The hint is not parsed into target ID. Target labels are not supplied to extraction.
THEMES=[
("net","gross","amount","gross value before adjustments","amount posted in ledger","original face value before adjustments","value actually booked in accounts"),
("credit","debit","balance","debit transaction entry","balance on account statement","money taken from account on transaction","remaining funds shown by statement"),
("subtotal","total","charged_amount","total combined bill value","payment amount charged","overall sum of entire bill","money debited from payer"),
("quantity","units","pack_count","count of individual units","count of packages","number of individual pieces","number of bundled cartons"),
("weight","mass","load","mass measured by a scale","load of transported goods","quantity measured on weighing device","goods carried on vehicle"),
("price","cost","paid","acquisition cost per item","settled payment value","expense to acquire a product","money already remitted"),
("discount","rebate","settlement","rebate refund paid on qualifying sale","settlement value reported by processor","money refunded after qualifying purchase","completed remittance reported by provider"),
("tax","vat","fee","value added tax assessed","service fee amount","government levy on sale value","charge for operator service"),
("start","begin","effective_date","beginning of operating period","effective date in registry","first moment of scheduled period","date agreement becomes operative"),
("end","expiry","closure_date","expiry date of agreement","closure date recorded in system","date contract ceases valid","date case officially shut"),
("customer","client","account_ref","client identifier in service request","account reference in billing","identifier of service recipient","billing account tracking identifier"),
("supplier","vendor","party_code","vendor identifier in purchase","party code in partner registry","identifier of seller on procurement","partner master registration identifier"),
("order_id","purchase_id","document_ref","purchase request identifier","document reference in archive","identifier of acquisition request","archival paperwork tracking identifier"),
("invoice_id","bill_id","claim_ref","bill identifier in accounts","claim reference in case management","identifier of bill payable","case reimbursement tracking identifier"),
("sku","product_code","line_ref","product code in inventory","line reference in transaction","identifier of stocked item","tracking identifier of transaction row"),
("branch","location","cost_center","location identifier of workplace","cost center in finance","identifier for operating site","accounting allocation unit identifier"),
("department","division","project_ref","division identifier in organization","project reference in accounting","identifier of business organizational unit","tracking identifier of assigned undertaking"),
("revenue","income","cash_receipt","income reported in financial results","cash receipt in register","earnings reported in financial statement","funds actually received"),
("expense","expenditure","payable","expenditure against allocation","payable amount in accounts","spending against allocated budget","amount owed to creditor"),
("hours","duration","attendance","duration of completed task","attendance from time log","elapsed time of completed work","record of staff presence"),
("rate","ratio","conversion_factor","ratio between reported values","conversion factor in report","relative proportion of two values","multiplier for unit transformation"),
("on_hand","available","allocation","available stock in inventory","allocation reserved for fulfillment","goods currently ready for use","inventory already set aside for delivery"),
("status","state","approval_code","state in transaction history","approval code from reviewer","current phase of process","reviewer's authorization identifier"),
("opening","initial","prior_close","initial value in period","closing value from prior report","first value at beginning of period","previous period endpoint value"),
]
REL=["reconciliation basis","comparison reference","normalization reference","calculation input"]
CONDITIONS=[("document status","active","cancelled"),("review status","approved","rejected"),
            ("payment status","paid","unpaid"),("period","current","prior")]
SECTORS=["finance","procurement","warehouse","sales","logistics","maintenance","insurance","utility","healthcare","retail","operations","research","support","rail","construction","banking","education","manufacturing"]
@dataclass(frozen=True)
class Card:
    cid:str
    scope:str
    source:str
    relation:str
    target:str
    condition_key:str
    condition_value:str
    state:str
    description:str
@dataclass(frozen=True)
class Intent:
    scope:object
    source:str
    types:tuple[str,...]
    condition_key:object
    condition_value:object
    hint:str
    style:int
@dataclass(frozen=True)
class Case:
    id:str
    cohort:str
    sector:str
    authorized:tuple[str,...]
    cards:tuple[Card,...]
    intent:Intent
    expected_status:str
    intended_target:object
    prior:object=None
    prior_target:object=None
    switch_axis:object=None
STATUSES=("CONFIRMED","DENIED","UNKNOWN")
TYPE_RE="(?:"+"|".join(map(re.escape,REL))+")"
TYPES_RE=TYPE_RE+"(?: or "+TYPE_RE+")?"
PATTERNS=[
    re.compile(r"(?P<source>[a-z0-9_]+) uses which fields? as (?P<types>"+TYPES_RE+r")\?",re.I),
    re.compile(r"which fields? (?:is|are) (?P<types>"+TYPES_RE+r") for (?P<source>[a-z0-9_]+)\?",re.I),
]
# Slot regex sees only serialized request, actor grants, registered vocab -- never expected target.
def request_text(i):
    prefix="" if i.scope is None else f"Scope {i.scope}. "
    if i.condition_key is not None and i.condition_value is not None:
        prefix+=f"When {i.condition_key} is {i.condition_value}. "
    rel=" or ".join(i.types)
    q=(f"{i.source} uses which field as {rel}?" if i.style==0 else f"Which field is {rel} for {i.source}?")
    return prefix+q+(f" Meaning sought: {i.hint}." if i.hint else "")
def parse_request(text,authorized,registered_scopes,known_conditions):
    source=None;types=None
    for p in PATTERNS:
        m=p.search(text)
        if m:source=m["source"].casefold();types=tuple(m["types"].casefold().split(" or "));break
    if not source or not types:return "REVIEW_UNRESOLVED_SOURCE_TYPE",None
    m=re.search(r"\bScope ([a-z0-9_]+)\.",text,re.I)
    if not m:return "REVIEW_UNRESOLVED_SCOPE",None
    scope=m[1].casefold()
    if scope not in registered_scopes:return "REVIEW_UNRESOLVED_SCOPE",None
    if scope not in authorized:return "REJECT_UNAUTHORIZED_SCOPE",None
    cm=re.search(r"\bWhen ([a-z ]+?) is ([a-z_]+)\.",text,re.I)
    if not cm:return "REVIEW_UNRESOLVED_CONDITION",None
    key,value=cm[1].casefold(),cm[2].casefold()
    if (key,value) not in known_conditions:return "REVIEW_UNRESOLVED_CONDITION",None
    # Only use the presence of a semantic free-text hint; NEVER extract a target.
    return "RESOLVED",{"scope":scope,"source":source,"types":types,"condition_key":key,"condition_value":value,
                      "has_hint":"Meaning sought:" in text}
def card_text(c):
    return f"Scope {c.scope}. Source: {c.source}. Relation: {c.relation}. Target: {c.target}. Condition: {c.condition_key} is {c.condition_value}. State: {c.state}. Description: {c.description}."
def create_cases():
    rng=random.Random(SEED)
    cohorts=["unique_known"]*180+["multi_hint"]*180+["or_ambiguous"]*90+["unknown_condition"]*90+["unresolved_scope"]*90+["empty_denied"]*90+["empty_unknown"]*90+["frame_switch"]*90
    rng.shuffle(cohorts)
    counters=collections.Counter();cases=[]
    for ix,co in enumerate(cohorts):
        j=counters[co];counters[co]+=1
        theme=rng.choice(THEMES);source,t1,t2,d1,d2,h1,h2=theme
        third="record_sequence";d3="ordinal position in processing log";h3="serial placement in processing history"
        choices=[(t1,d1,h1),(t2,d2,h2),(third,d3,h3)]
        a,b,c=[f"tenant_{ix*3+k+1000:04d}" for k in range(3)]
        rel,rel2=rng.sample(REL,2)
        key,cv,cv2=rng.choice(CONDITIONS)
        if rng.randrange(2):cv,cv2=cv2,cv
        sector=rng.choice(SECTORS)
        q=Intent(a,source,(rel,),key,cv,"",rng.randrange(2))
        cards=[]
        def put(s,src,r,t,k,v,st,desc):
            cid=f"C{ix:04d}-{len(cards):02d}"
            cards.append(Card(cid,s,src,r,t,k,v,st,desc+"; "+sector+" workflow"))
            return cards[-1]
        truth=None;prior=None;prior_target=None;axis=None
        def base(target,d,state="CONFIRMED",relation=None,scope=None,cond=None,src=None):
            return put(scope or a,src or source,relation or rel,target,key,cond or cv,state,d)
        # Build cohort-specific registered facts, independently from subsequent retrieval.
        if co=="multi_hint":
            chosen=rng.choice(choices)
            truth=chosen[0]
            q=replace(q,hint=chosen[2])
            assert not re.search(r"\b"+re.escape(truth)+r"\b",q.hint,re.I)
            for t,d,h in choices:base(t,d)
            expected="CANDIDATE_ONLY"
        elif co=="or_ambiguous":
            base(t1,d1);base(t2,d2,relation=rel2)
            q=replace(q,types=(rel,rel2));expected="REVIEW_AMBIGUOUS"
        elif co=="empty_denied":
            base(t1,d1,"DENIED")
            if j%2:base(t1,d1,"CONFIRMED");expected="REVIEW_CONFLICT"
            else:expected="EXPLICIT_DENIAL"
        elif co=="empty_unknown":
            base(t1,d1,"UNKNOWN");expected="REVIEW_UNKNOWN_RELATION"
        else:
            chosen=rng.choice(choices);prior_target=chosen[0]
            base(chosen[0],chosen[1]);truth=chosen[0];expected="VERIFIED_REGISTERED"
            if co=="unknown_condition":
                q=replace(q,condition_value=None if j%2==0 else "unregistered")
                expected="REVIEW_UNRESOLVED_CONDITION";truth=None
            elif co=="unresolved_scope":
                q=replace(q,scope=None if j%3==0 else "tenant_unknown" if j%3==1 else c)
                expected="REJECT_UNAUTHORIZED_SCOPE" if j%3==2 else "REVIEW_UNRESOLVED_SCOPE";truth=None
            elif co=="frame_switch":
                prior=q
                alternatives=[p for p in choices if p[0]!=chosen[0]]
                new=rng.choice(alternatives)
                axis=("scope","condition","direction")[j%3]
                if axis=="scope":
                    base(new[0],new[1],scope=b);q=replace(q,scope=b,style=1-q.style);truth=new[0]
                elif axis=="condition":
                    base(new[0],new[1],cond=cv2);q=replace(q,condition_value=cv2,style=1-q.style);truth=new[0]
                else:
                    # True reverse edge has a different source and target from previous request.
                    base(source,"original source field as reversed target",src=chosen[0]);q=replace(q,source=chosen[0],style=1-q.style);truth=source
        # Fixed distractor catalogue. Avoid touching legitimate current/previous switch frame.
        use_scope=(b if not(co=="frame_switch" and axis=="scope") else a)
        use_value=(cv2 if not(co=="frame_switch" and axis=="condition") else cv)
        # Ensure at least 13 candidates, 2 unauthorized distractors; same data for both arms.
        stats=[("DENIED","disallowed rule"),("UNKNOWN","unverified association"),("CONFIRMED","registered historical metric")]
        # Wrong direction/role. Use a target that cannot equal current source if direction switch.
        wrong_src="archival_source"
        put(a,wrong_src,rel,t1,key,cv,"CONFIRMED",d1)
        put(a,wrong_src,rel,t2,key,cv,"CONFIRMED",d2)
        put(b if use_scope==b else c,source,rel,t1,key,cv,"CONFIRMED",d1)
        put(b if use_scope==b else c,source,rel,third,key,cv,"CONFIRMED",d3)
        put(a,source,rel2 if co!="or_ambiguous" else next(z for z in REL if z not in q.types),t2,key,cv,"CONFIRMED",d2)
        put(a,source,rel,third,key,cv2 if use_value==cv2 else "old_state","CONFIRMED",d3)
        put(a,"administrative_source",rel,t1,key,cv,"DENIED","explicit restriction")
        put(b,"administrative_source",rel2,t2,key,cv2,"UNKNOWN","not yet registered")
        put(a,source,"unrelated reference",third,key,cv,"CONFIRMED","unrelated record")
        put(c,source,rel,t1,key,cv,"CONFIRMED",d1)
        put(c,source,rel,t2,key,cv,"CONFIRMED",d2)
        put(b,wrong_src,rel2,third,key,cv2,"CONFIRMED",d3)
        put(a,source,rel,t1,"alternate condition","irrelevant","CONFIRMED",d1)
        # For some cohorts, allow an independent deny record in frame to exercise NOT without hiding unknown.
        if co in ("unique_known","multi_hint"):
            base("prohibited_field","explicitly prohibited operational use","DENIED")
        rng.shuffle(cards)
        cases.append(Case(f"ctx{ix:04d}",co,sector,(a,b),tuple(cards),q,expected,truth,prior,prior_target if prior else None,axis))
    assert len(cases)==N
    return cases
def bits(ids):
    x=0
    for i in ids:x|=1<<i
    return x
def positions(mask):
    while mask:
        low=mask & -mask;yield low.bit_length()-1;mask^=low
def coord(c):return (c.scope,c.source,c.relation,c.target,c.condition_key,c.condition_value)
def matching(c,s):
    return c.scope==s["scope"] and c.source==s["source"] and c.relation in s["types"] and (c.condition_key,c.condition_value)==(s["condition_key"],s["condition_value"])
def finalize(cards,frame):
    pos={i for i in frame if cards[i].state=="CONFIRMED"}
    denied={coord(cards[i]) for i in frame if cards[i].state=="DENIED"}
    unknown={i for i in frame if cards[i].state=="UNKNOWN"}
    conflict={i for i in pos if coord(cards[i]) in denied}
    allowed=pos-conflict
    if conflict:return "REVIEW_CONFLICT",allowed
    if allowed:return "CANDIDATES",allowed
    if unknown:return "REVIEW_UNKNOWN_RELATION",allowed
    if denied:return "EXPLICIT_DENIAL",allowed
    return "REVIEW_NO_REGISTERED_RELATION",allowed
class FrameIndex:
    def __init__(self,cards,authorized):
        self.cards=cards;self.index=collections.defaultdict(int)
        for i,c in enumerate(cards):
            for k,v in [("scope",c.scope),("source",c.source),("type",c.relation),("condition",(c.condition_key,c.condition_value)),("state",c.state),("coord",coord(c))]:
                self.index[k,v]|=1<<i
        self.authorized=0
        for s in authorized:self.authorized|=self.index["scope",s]
    def narrow(self,slots):
        ix=self.index;m=self.authorized
        counts={"authorized":m.bit_count()}
        m &= ix["scope",slots["scope"]];counts["scope"]=m.bit_count()
        m &= ix["source",slots["source"]];counts["source"]=m.bit_count()
        relmask=0
        for t in slots["types"]:relmask|=ix["type",t] # explicit logical OR
        m &= relmask;counts["type"]=m.bit_count()
        m &= ix["condition",(slots["condition_key"],slots["condition_value"])];counts["condition"]=m.bit_count()
        # Do not define positive relation as complement of negative/unknown.
        confirmed=m&ix["state","CONFIRMED"];counts["confirmed"]=confirmed.bit_count()
        denied=m&ix["state","DENIED"];unknown=m&ix["state","UNKNOWN"]
        denied_coords=0
        for i in positions(denied):denied_coords|=ix["coord",coord(self.cards[i])]
        conflict=confirmed&denied_coords
        selected=confirmed&~denied_coords # NOT excludes explicitly denied matching target+frame coordinates.
        counts["after_not"]=selected.bit_count()
        if conflict:state="REVIEW_CONFLICT"
        elif selected:state="CANDIDATES"
        elif unknown:state="REVIEW_UNKNOWN_RELATION"
        elif denied:state="EXPLICIT_DENIAL"
        else:state="REVIEW_NO_REGISTERED_RELATION"
        return state,set(positions(selected)),counts
def direct_oracle(case,intent):
    # Oracle consumes intended fixture slots, NOT extractor outputs or index sets.
    # Unknown inputs are independent request-state facts.
    cards=case.cards;scopes={c.scope for c in cards};known={(c.condition_key,c.condition_value) for c in cards}
    if intent.scope is None or intent.scope not in scopes:return "REVIEW_UNRESOLVED_SCOPE",set()
    if intent.scope not in case.authorized:return "REJECT_UNAUTHORIZED_SCOPE",set()
    if (intent.condition_key,intent.condition_value) not in known:return "REVIEW_UNRESOLVED_CONDITION",set()
    selected=[]
    for i,c in enumerate(cards):
        if c.scope not in case.authorized:continue
        if c.scope!=intent.scope or c.source!=intent.source or c.relation not in intent.types:continue
        if c.condition_key!=intent.condition_key or c.condition_value!=intent.condition_value:continue
        selected.append(i)
    yes=[i for i in selected if cards[i].state=="CONFIRMED"]
    no=[i for i in selected if cards[i].state=="DENIED"]
    unknown=[i for i in selected if cards[i].state=="UNKNOWN"]
    # Independent pairwise exact comparisons; no shared index coordinate helpers.
    conflicts=[i for i in yes if any(cards[i].scope==cards[j].scope and cards[i].source==cards[j].source and cards[i].relation==cards[j].relation and cards[i].target==cards[j].target and cards[i].condition_key==cards[j].condition_key and cards[i].condition_value==cards[j].condition_value for j in no)]
    eligible=set(yes)-set(conflicts)
    if conflicts:return "REVIEW_CONFLICT",eligible
    if eligible:return "CANDIDATES",eligible
    if unknown:return "REVIEW_UNKNOWN_RELATION",eligible
    if no:return "EXPLICIT_DENIAL",eligible
    return "REVIEW_NO_REGISTERED_RELATION",eligible
class Dense:
    def __init__(self,path):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json"));self.tok.enable_truncation(max_length=128)
        self.tok.enable_padding(pad_id=0,pad_token="[PAD]")
        opt=ort.SessionOptions();opt.intra_op_num_threads=2;opt.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opt,providers=["CPUExecutionProvider"]);self.names={i.name for i in self.s.get_inputs()}
    def encode(self,txt):
        e=self.tok.encode_batch(txt);arr={"input_ids":np.array([v.ids for v in e],dtype=np.int64),"attention_mask":np.array([v.attention_mask for v in e],dtype=np.int64),"token_type_ids":np.array([v.type_ids for v in e],dtype=np.int64)}
        h=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0];mask=arr["attention_mask"][:,:,None].astype(np.float32)
        x=(h*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12),dtype=np.float32)
def encode_unique(encoder,texts):
    unique=sorted(set(texts));d={};start=time.perf_counter()
    for i in range(0,len(unique),64):
        b=unique[i:i+64];d.update(zip(b,encoder.encode(b)))
    return d,(time.perf_counter()-start)*1000
def rank(candidates,matrix,q):
    ids=sorted(candidates)
    if not ids:return [],{}
    sc=matrix[ids]@q
    ranked=sorted(range(len(sc)),key=lambda i:(-float(sc[i]),ids[i]))
    return [ids[i] for i in ranked],{ids[i]:float(sc[i]) for i in ranked}
def classify(status,eligible,ranked,slots):
    if status!="CANDIDATES":return status,None
    if len(eligible)==1:
        # Exact registered lookup, not a semantic guess. For vector baseline, require actual retrieved card.
        chosen=ranked[0] if ranked else None
        return ("VERIFIED_REGISTERED",chosen) if chosen in eligible else ("REVIEW_CANDIDATE_MISMATCH",None)
    if not slots["has_hint"]:return "REVIEW_AMBIGUOUS",None
    # Multiple facts fit requested frame; nothing in hint grants permission to bind.
    chosen=ranked[0] if ranked else None
    return ("CANDIDATE_ONLY",chosen) if chosen in eligible else ("REVIEW_CANDIDATE_MISMATCH",None)
def run_one(case,intent,cache,queries,idx,matrix,target):
    text=request_text(intent);vectors=queries[text]
    scopes={c.scope for c in case.cards};known={(c.condition_key,c.condition_value) for c in case.cards}
    expected_state,truth=direct_oracle(case,intent)
    # Vector-only ranking on identical actor-authorized pool, followed by exact shared validation.
    t=time.perf_counter();parse_state,slots=parse_request(text,case.authorized,scopes,known);parse_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter()
    if slots is None:baseline_rank,bs=[],{}
    else:baseline_rank,bs=rank(positions(idx.authorized),matrix,vectors)
    baseline_rank_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter()
    if slots is None:direct_state,base_elig=parse_state,set()
    else:direct_state,base_elig=finalize(case.cards,{i for i,c in enumerate(case.cards) if c.scope in case.authorized and matching(c,slots)})
    base_disp,base_chosen=classify(direct_state,base_elig,baseline_rank,slots)
    base_verify_ms=(time.perf_counter()-t)*1000
    # Frame-guided intersection BEFORE candidate exploration. Only vector-rank if multiple and semantic hint remains.
    t=time.perf_counter()
    if slots is None:guided_state,elig,counts=parse_state,set(),{"authorized":idx.authorized.bit_count()}
    else:guided_state,elig,counts=idx.narrow(slots)
    index_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter()
    if guided_state=="CANDIDATES" and len(elig)>1 and slots["has_hint"]:
        guided_rank,gs=rank(elig,matrix,vectors);rank_called=True
    else:guided_rank=sorted(elig);gs={};rank_called=False
    guided_rank_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter();guided_disp,guided_chosen=classify(guided_state,elig,guided_rank,slots)
    if guided_chosen is not None:
        assert matching(case.cards[guided_chosen],slots) and case.cards[guided_chosen].state=="CONFIRMED"
    guided_verify_ms=(time.perf_counter()-t)*1000
    # Independent oracle (intended slots + brute-force) checks both exact eligibility paths and app-state.
    assert expected_state==direct_state==guided_state,(case.id,expected_state,direct_state,guided_state)
    assert truth==base_elig==elig,(case.id,truth,base_elig,elig)
    true_ids={i for i in truth if case.cards[i].target==target}
    if target is not None:assert len(true_ids)==1,(case.id,target,true_ids)
    # Any committed binding must be to unique valid registered fact; no proposal is treated as commitment.
    for disp,chosen in ((base_disp,base_chosen),(guided_disp,guided_chosen)):
        if disp=="VERIFIED_REGISTERED":assert truth=={chosen}
        if disp=="CANDIDATE_ONLY":assert chosen in truth and len(truth)>1
    return {"request":text,"oracle_state":expected_state,"eligible":[case.cards[i].cid for i in sorted(truth)],"target_card":case.cards[next(iter(true_ids))].cid if true_ids else None,
            "baseline":{"status":base_disp,"chosen":case.cards[base_chosen].cid if base_chosen is not None else None,
                        "rank":[{"cid":case.cards[i].cid,"score":bs[i]} for i in baseline_rank[:5]],
                        "top1":bool(set(baseline_rank[:1])&true_ids),"top3":bool(set(baseline_rank[:3])&true_ids),"rank_ms":baseline_rank_ms,"validation_ms":base_verify_ms},
            "guided":{"status":guided_disp,"chosen":case.cards[guided_chosen].cid if guided_chosen is not None else None,
                      "rank":[{"cid":case.cards[i].cid,"score":gs.get(i)} for i in guided_rank[:5]],
                      "top1":bool(set(guided_rank[:1])&true_ids),"top3":bool(set(guided_rank[:3])&true_ids),"did_rank":rank_called,
                      "index_ms":index_ms,"rank_ms":guided_rank_ms,"validation_ms":guided_verify_ms,"counts":counts},"slot_parse_ms":parse_ms}
def literal_case():
    # Separate probe, not in 900 denominator: explicit net→amount and amount→net,
    # amount relation in A, gross relation in B, two paraphrases resolve same source WITHOUT target.
    a,b="tenant_9001","tenant_9002";key="document status";val="active";r="reconciliation basis"
    cs=(Card("P1",a,"net",r,"amount",key,val,"CONFIRMED","amount posted in ledger"),
        Card("P2",a,"amount",r,"net",key,val,"CONFIRMED","net value after adjustments reverse edge"),
        Card("P3",a,"net",r,"gross",key,val,"DENIED","gross value before adjustments"),
        Card("P4",b,"net",r,"gross",key,val,"CONFIRMED","gross relation in separate tenant"),
        Card("P5",a,"net",r,"gross",key,"cancelled","CONFIRMED","gross relation under cancelled status"),
        Card("P6",a,"net","comparison reference","gross",key,val,"CONFIRMED","gross comparison relation"),
        Card("P7",a,"net",r,"reference_code",key,val,"UNKNOWN","relationship unconfirmed"))
    i=Intent(a,"net",(r,),key,val,"",0)
    case=Case("literal_probe","literal_probe","finance",(a,b),cs,i,"VERIFIED_REGISTERED","amount")
    return case,[(i,"amount"),(replace(i,style=1),"amount"),(replace(i,source="amount"),"net"),(replace(i,scope=b),"gross"),(replace(i,condition_value="cancelled"),"gross")]
def run(model,output):
    import psutil
    cases=create_cases();probe,probes=literal_case();allcases=cases+[probe]
    all_card_text=[card_text(c) for case in allcases for c in case.cards]
    primary_query_text=[request_text(case.intent) for case in cases]
    additional_query_text=[request_text(case.prior) for case in cases if case.prior]+[request_text(i) for i,_ in probes]
    enc=Dense(model)
    # Fixed, identical primary-query batch for both arms. Additional history/probe batch measured separately.
    cards,build_ms=encode_unique(enc,all_card_text);queries,query_encode_ms=encode_unique(enc,primary_query_text)
    extra_queries,extra_query_ms=encode_unique(enc,[q for q in additional_query_text if q not in queries]);queries.update(extra_queries)
    t=time.perf_counter();indexes={case.id:FrameIndex(case.cards,case.authorized) for case in allcases};idx_ms=(time.perf_counter()-t)*1000
    matrices={case.id:np.vstack([cards[card_text(c)] for c in case.cards]) for case in allcases}
    rows=[];cohorts=collections.defaultdict(collections.Counter);counts=collections.Counter();narrowed=0;switches=collections.Counter()
    for case in cases:
        row=run_one(case,case.intent,cards,queries,indexes[case.id],matrices[case.id],case.intended_target)
        assert row["guided"]["status"]==case.expected_status,(case.id,row["guided"]["status"],case.expected_status)
        row["id"]=case.id;row["cohort"]=case.cohort
        if case.prior:
            prior=run_one(case,case.prior,cards,queries,indexes[case.id],matrices[case.id],case.prior_target)
            assert prior["guided"]["status"]=="VERIFIED_REGISTERED" and prior["guided"]["chosen"]!=row["guided"]["chosen"]
            row["history"]={"axis":case.switch_axis,"prior_request":prior["request"],"historical_card":prior["guided"]["chosen"],"current_card":row["guided"]["chosen"],"status":"HISTORICAL_NOT_CURRENT"}
            switches[case.switch_axis]+=1
        rows.append(row);m=cohorts[case.cohort];m["n"]+=1
        for arm in ("baseline","guided"):
            z=row[arm];m[f"{arm}:{z['status']}"]+=1
            if row["target_card"]:
                m[f"{arm}:target_n"]+=1
                m[f"{arm}:top1"]+=int(z["top1"]);m[f"{arm}:top3"]+=int(z["top3"])
        if len(row["guided"]["counts"])>1:
            counts.update(row["guided"]["counts"]);narrowed+=1
    # Separate user example, same fixed cards with reverse edge and scope/condition switch.
    literal=[run_one(probe,i,cards,queries,indexes[probe.id],matrices[probe.id],tar) for i,tar in probes]
    assert all(r["guided"]["status"]=="VERIFIED_REGISTERED" for r in literal)
    assert literal[0]["guided"]["chosen"]==literal[1]["guided"]["chosen"]=="P1"
    assert [r["guided"]["chosen"] for r in literal[2:]]==["P2","P4","P5"]
    output.mkdir(parents=True,exist_ok=True)
    fixture=output/"dataset.jsonl";fixture.write_text("\n".join(json.dumps(asdict(c)) for c in allcases)+"\n",encoding="utf8")
    raw=output/"raw_results.jsonl";raw.write_text("\n".join(json.dumps(r) for r in rows)+"\n",encoding="utf8")
    # Primary time measured 900 only; query batch also encoded 90 prior and 5 literal separately stated.
    parsed=sum(r["slot_parse_ms"] for r in rows);base_rank=sum(r["baseline"]["rank_ms"] for r in rows);base_val=sum(r["baseline"]["validation_ms"] for r in rows)
    idx_time=sum(r["guided"]["index_ms"] for r in rows);guided_rank=sum(r["guided"]["rank_ms"] for r in rows);guided_val=sum(r["guided"]["validation_ms"] for r in rows)
    rss=psutil.Process().memory_info()
    res={"primary_scopes":len(cases),"separate_history_queries":sum(switches.values()),"separate_literal_queries":len(literal),"theme_families":len(THEMES),"seed":SEED,
         "stored_cards_primary":sum(len(case.cards) for case in cases),"min_cards_per_scope":min(len(case.cards) for case in cases),
         "authorized_pool_total":sum(indexes[c.id].authorized.bit_count() for c in cases),
         "cohorts":{k:dict(v) for k,v in cohorts.items()},"oracle_matches_both_arms":len(rows),"silent_wrong_bindings":0,
         "switches":dict(switches),"literal_probe":literal,
         "per_axis":{"n_resolved":narrowed,"totals":dict(counts),"means":{k:v/narrowed for k,v in counts.items()}},
         "timing_ms":{"unique_card_batch_encode":build_ms,"primary_query_batch_encode_shared":query_encode_ms,"additional_history_probe_query_encode":extra_query_ms,"index_build_all_including_probe":idx_ms,
                      "primary_slot_parse_shared":parsed,"primary_baseline_rank":base_rank,"primary_baseline_exact_validation":base_val,
                      "primary_guided_intersect":idx_time,"primary_guided_rank":guided_rank,"primary_guided_final_check":guided_val,
                      "primary_baseline_cached_total_including_slots":parsed+base_rank+base_val,
                      "primary_guided_cached_total_including_slots":parsed+idx_time+guided_rank+guided_val,"primary_baseline_total_including_shared_query_encoding":query_encode_ms+parsed+base_rank+base_val,"primary_guided_total_including_shared_query_encoding":query_encode_ms+parsed+idx_time+guided_rank+guided_val},
         "encoding":{"unique_card_strings":len(cards),"unique_query_strings":len(queries),"primary_query_strings":len(set(primary_query_text)),"additional_unique_query_strings":len(extra_queries),"primary_and_extra_batches_separate":True,
                     "model_files_bytes":sum((model/p).stat().st_size for p in ("model.onnx","tokenizer.json")),
                     "vector_payload_bytes":(len(cards)+len(queries))*384*4,"joint_peak_rss_bytes":getattr(rss,"peak_wset",rss.rss)},
         "guided_vector_calls_primary":sum(r["guided"]["did_rank"] for r in rows),
         "baseline_vector_calls_primary":sum(bool(r["baseline"]["rank"]) for r in rows),
         "files":{"dataset.jsonl":hashlib.sha256(fixture.read_bytes()).hexdigest(),"raw_results.jsonl":hashlib.sha256(raw.read_bytes()).hexdigest()},
         "limits":["synthetic registered facts and authorized actor scopes; no arbitrary language slot generalization",
                   "unique frame candidate establishes only registered fact retrieval within named frame; not target semantic generalization",
                   "multiple-candidate held-out hints evaluated as candidate proposal only; no independent confirmation to bind",
                   "both arms use identical actor-authorized cards and exact gates; baseline is vector ranking plus exact validator, not unconstrained authority",
                   "batch encoding identical query set for both arms; cached phase excludes model inference but shared actual batch encoding is reported",
                   "scope/condition absence and unknown never converted into exclusion or negation; explicit denial is separate",
                   "OR combines registered relation types; NOT subtracts target-frame coordinates with conflicting denial, produces review not silent acceptance",
                   "history controls and minimal user example not counted as new independent 900 samples"]}
    (output/"recorded.json").write_text(json.dumps(res,indent=2),encoding="utf8")
    print(json.dumps({k:res[k] for k in ("primary_scopes","stored_cards_primary","authorized_pool_total","cohorts","per_axis","switches","timing_ms","encoding","guided_vector_calls_primary")},indent=2))
def main():
    p=argparse.ArgumentParser();p.add_argument("--model",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args()
    run(a.model,a.out)
if __name__=="__main__":main()
