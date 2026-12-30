"""Synthetic invoice stage boundary experiment; actual existing Tool Graph/MainGuide.
Not OCR, actual booking, corporate data, or a claim about the implementation in the report.
The legacy arm is a deliberately coupled negative control, not historical production code."""
from __future__ import annotations
import argparse,collections,hashlib,json,pathlib,random,re,sqlite3,sys,time
from dataclasses import dataclass,asdict
N=3600
SEED=81377
COHORTS=("normal","extract_wrong_balanced","extract_missing","extract_ambiguous","source_mismatch","shared_semantic_error",
         "mapping_role_mismatch","mapping_ambiguous","mapping_condition_mismatch","location_required_missing","location_optional_missing",
         "booking_calculation","booking_scope","stale_receipt","historical_exception_valid","historical_exception_wrong_scope")
CATEGORIES=("OFFICE","FREIGHT","SERVICE")
ACTIONS=("book_inventory","book_expense")
FIELD_NAMES=("SOURCE","TENANT","CATEGORY","AMOUNT_1","AMOUNT_2","TOTAL")
ALL_FIELDS=FIELD_NAMES+("LOCATION",)
GUIDE_VERSION="ocr-stage-guard-fixture-v1"
CODES={"OFFICE":101,"FREIGHT":102,"SERVICE":103}
def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def digest(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
def code(category):return f"C{CODES[category]}"
def old_code(category):return f"H{CODES[category]}"
def inactive_code(category):return f"X{CODES[category]}"
def rate(tenant,action,c):
    # Integer bps, independent of current source amount.
    return (500,750,1000)[(int(tenant[1:])+int(c[-1])+(action=="book_inventory"))%3]
def rule_id(tenant,action,category,variant="current"):
    return f"rule.map.{tenant}.{action}.{category}.{variant}"
def score_rule_id(tenant,action,category):
    return f"rule.score.{tenant}.{action}.{category}"
def make_catalog():
    objects={};edges=[]
    def tool(id_,inputs,outputs):
        objects[id_]={"kind":"tool","inputs":list(inputs),"outputs":{k:list(v) for k,v in outputs.items()}}
    def guide(id_,entry,nodes,terminals=None,includes=()):
        objects[id_]={"kind":"guide","includes":list(includes),"entry":entry,"nodes":nodes,"terminals":terminals or {}}
    def node(tool_id,next_):return {"tool":tool_id,"next":next_}
    tool("tool.extract",["request","operation_id"],{"ready":["extraction"],"blocked":[]})
    tool("tool.map",["extraction","request"],{"ready":["mapped"],"blocked":[]})
    tool("tool.calculate",["mapped","request","operation_id"],{"ready":["proposed_booking"],"blocked":[]})
    tool("tool.receipt",["proposed_booking","request","operation_id"],{"confirmed":["current_booking"],"abnormal":[]})
    tool("tool.score",["current_booking","request"],{"matched":["historical_score"],"exception":["historical_score"],"review":["historical_score"]})
    guide("guide.extract","raw_extract",{"raw_extract":node("tool.extract",{"ready":"classify_map","blocked":"extract_block"})},{"extract_block":["REVIEW_EXTRACTION","resolve_source"]})
    guide("guide.map","classify_map",{"classify_map":node("tool.map",{"ready":"booking_calculate","blocked":"map_block"})},{"map_block":["REVIEW_MAPPING","resolve_business_mapping"]})
    guide("guide.booking","booking_calculate",{"booking_calculate":node("tool.calculate",{"ready":"booking_receipt","blocked":"booking_block"}),
                                            "booking_receipt":node("tool.receipt",{"confirmed":"historical_score","abnormal":"receipt_block"})},
          {"booking_block":["REVIEW_BOOKING","resolve_current_booking"],"receipt_block":["DISPATCH_ABNORMAL","reconcile_receipt"]})
    guide("guide.score","historical_score",{"historical_score":node("tool.score",{"matched":"done","exception":"done_exception","review":"score_review"})},
          {"done":["BOOKING_CONFIRMED_SCORE_MATCH",None],"done_exception":["BOOKING_CONFIRMED_SCORE_EXCEPTION",None],
           "score_review":["BOOKING_CONFIRMED_SCORE_REVIEW","review_historical_score_only"]})
    guide("guide.main","raw_extract",{},includes=("guide.extract","guide.map","guide.booking","guide.score"))
    # Existing Graph is the typed catalogue and Guide resolver; these are synthetic scope-specific leaves.
    for i in range(120):
        tenant=f"T{i:03d}"
        for action in ACTIONS:
            for cat in CATEGORIES:
                variants={"current":("booking",action,"active",[code(cat)]),
                          "historical":("historical_score","historical_compare","historical",[old_code(cat)]),
                          "ambiguous":("booking",action,"active",[inactive_code(cat),code(cat)]),
                          "inactive":("booking",action,"inactive",[inactive_code(cat)])}
                for v,(role,act,cond,codes) in variants.items():
                    rid=rule_id(tenant,action,cat,v)
                    objects[rid]={"kind":"ocr_rule","scope":tenant,"category":cat,"role":role,"action":act,
                                  "condition":cond,"codes":codes,"source_version":"r1"}
                    edges.append({"from":"tool.map","relation":"uses_policy","to":rid})
                sid=score_rule_id(tenant,action,cat)
                objects[sid]={"kind":"ocr_rule","scope":tenant,"role":"historical_score","action":"historical_compare",
                              "historical_version":"v-old","booking_action":action,"category":cat,"current_code":code(cat),"old_code":old_code(cat),
                              "source_version":"r1"}
                edges.append({"from":"tool.score","relation":"uses_policy","to":sid})
    return {"release":GUIDE_VERSION,"objects":objects,"edges":edges}
def make_db():
    db=sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE booking_rule(tenant TEXT NOT NULL,action TEXT NOT NULL,code TEXT NOT NULL,tax_bp INTEGER NOT NULL,PRIMARY KEY(tenant,action,code));")
    for i in range(120):
        t=f"T{i:03d}"
        for a in ACTIONS:
            for cat in CATEGORIES:
                for c in (code(cat),old_code(cat),inactive_code(cat)):
                    db.execute("INSERT INTO booking_rule VALUES(?,?,?,?)",(t,a,c,rate(t,a,c)))
    db.commit()
    db.execute("PRAGMA query_only=ON")
    return db
@dataclass(frozen=True)
class Case:
    doc:str
    tenant:str
    action:str
    cohort:str
    delimiter:str
    raw_lines:tuple
    primary_lines:tuple
    primary_source_claim:str
    primary_digest_claim:str
    mapping_rule:str
    dispatch_tenant:str
    historical_rule:str
    historical_code:str
    history_version:str
    perturb_calculation:bool
    stale_receipt:bool
    latent_category:str
    hidden_amounts:tuple
    expected_location:object
    expected_guard_node:object
def fixture():
    rng=random.Random(SEED);labels=[c for c in COHORTS for _ in range(N//len(COHORTS))];rng.shuffle(labels)
    result=[]
    for i,co in enumerate(labels):
        tenant=f"T{rng.randrange(120):03d}";other=f"T{(int(tenant[1:])+1)%120:03d}"
        action=rng.choice(ACTIONS);cat=rng.choice(CATEGORIES);visible_cat=cat
        vals=[rng.randrange(100,100000),rng.randrange(100,100000)];loc=f"LOC-{rng.randrange(1000,9999)}"
        if co=="location_required_missing":action="book_inventory";loc=None
        if co=="location_optional_missing":action="book_expense";loc=None
        if co=="shared_semantic_error":visible_cat=rng.choice([x for x in CATEGORIES if x!=cat])
        doc=f"DOC-{i:05d}-{rng.randrange(1000000):06d}"
        delim=rng.choice((":","|","="))
        f=[("SOURCE",doc),("TENANT",tenant),("CATEGORY",visible_cat),("AMOUNT_1",str(vals[0])),
           ("AMOUNT_2",str(vals[1])),("TOTAL",str(sum(vals)))]
        if loc:f.append(("LOCATION",loc))
        if co=="extract_missing":f=[(k,v) for k,v in f if k!="AMOUNT_2"]
        rng.shuffle(f)
        if co=="extract_ambiguous":f.append(("AMOUNT_1",str(vals[0]+rng.randrange(1,111))))
        def line(k,v):return k+f" {delim} "+v
        raw=tuple(line(k,v) for k,v in f)
        primary=list(raw)
        if co=="extract_wrong_balanced":
            delta=rng.randrange(20,500)
            primary=[line(k,str(int(v)+delta)) if k in ("AMOUNT_1","TOTAL") else line(k,v) for k,v in f]
        src_claim=doc if co!="source_mismatch" else f"STALE-{i:05d}"
        hash_claim=digest(raw) if co!="source_mismatch" else digest(["different retained artifact",i])
        variant={"mapping_role_mismatch":"historical","mapping_ambiguous":"ambiguous","mapping_condition_mismatch":"inactive"}.get(co,"current")
        mr=rule_id(tenant,action,visible_cat,variant)
        dispatch=other if co=="booking_scope" else tenant
        hist_code=old_code(visible_cat) if co.startswith("historical_exception") else code(visible_cat)
        hist_scope=other if co=="historical_exception_wrong_scope" else tenant
        hr=score_rule_id(hist_scope,action,visible_cat)
        expected={"extract_wrong_balanced":"raw_extract","extract_missing":"raw_extract","extract_ambiguous":"raw_extract","source_mismatch":"raw_extract",
                  "mapping_role_mismatch":"classify_map","mapping_ambiguous":"classify_map","mapping_condition_mismatch":"classify_map",
                  "location_required_missing":"booking_calculate","booking_calculation":"booking_calculate","booking_scope":"booking_calculate",
                  "stale_receipt":"booking_receipt","historical_exception_wrong_scope":"historical_score"}.get(co)
        result.append(Case(doc,tenant,action,co,delim,raw,tuple(primary),src_claim,hash_claim,mr,dispatch,hr,hist_code,"v-old",
                           co=="booking_calculation",co=="stale_receipt",cat,tuple(vals),loc,expected))
    assert len(result)==N and len({c.doc for c in result})==N and len({c.raw_lines for c in result})==N
    return result
def primary_observation(lines,delimiter,claim,hashclaim):
    # Synthetic primary OCR text output: simple label split, first reading wins (negative control).
    # Coordinate values are derived from actual primary text, not fixture truth.
    slots={}
    for n,line in enumerate(lines,1):
        head,sep,tail=line.partition(delimiter)
        key=head.strip();v=tail.strip()
        if not sep or key not in ALL_FIELDS or key in slots:continue
        start=line.index(delimiter)+1
        while start<len(line) and line[start].isspace():start+=1
        slots[key]={"value":v,"line":n,"start":start,"end":start+len(v)}
    return {"source_claim":claim,"source_digest":hashclaim,"fields":slots}
LINE_RE=re.compile(r"^(?P<label>[A-Z_0-9]+)\s*[:|=]\s*(?P<value>\S(?:.*?\S)?)\s*$")
def independent_reparse(lines):
    # Different implementation. Keep original coordinates, evaluate every row; duplicate is not auto-resolved.
    found=collections.defaultdict(list)
    for n,line in enumerate(lines,1):
        m=LINE_RE.fullmatch(line)
        if m and m["label"] in ALL_FIELDS:
            s,e=m.span("value");found[m["label"]].append({"value":m["value"],"line":n,"start":s,"end":e})
    if any(len(v)!=1 for v in found.values()):return "AMBIGUOUS",{}
    if not set(FIELD_NAMES)<=set(found):return "MISSING",{}
    return "CONFIRMED",{k:v[0] for k,v in found.items()}
def values(observation):
    return {k:v["value"] for k,v in observation["fields"].items()}
def request_for(case):
    # Trusted synthetic server request is separate from OCR source and historical scoring evidence.
    return {"tenant":case.tenant,"doc":case.doc,"action":case.action,"condition":"active","actor_role":"booking",
            "source_digest":digest(case.raw_lines),"source_version":"r1"}
def expected_booking(case):
    # Oracle only, never provided to the runtime stage closures.
    c=f"C{CODES[case.latent_category]}";net=sum(case.hidden_amounts)
    bp=(500,750,1000)[(int(case.tenant[1:])+int(c[-1])+(case.action=="book_inventory"))%3]
    tax=(net*bp+5000)//10000
    return {"tenant":case.tenant,"action":case.action,"source":case.doc,"source_digest":digest(case.raw_lines),
            "code":c,"net":net,"tax":tax,"total":net+tax,"location":case.expected_location,"rule_version":"r1"}
def run_case(case,g,db,guarded,MainGuide,Step):
    audit={"classification_completed":False,"sql_calls":0,"receipt_attempted":False,"current_booking":None,"historical_score":None,
           "booking_before_score":None,"reason":None,"simulated_receipt":None,"receipt_valid":None,"raw_reparse":None}
    def stop(stage,reason):
        audit["first_blocked_node"]=stage;audit["reason"]=reason
        return Step("blocked")
    def extract(c):
        req=c["request"]
        p=primary_observation(case.primary_lines,case.delimiter,case.primary_source_claim,case.primary_digest_claim)
        audit["primary_observation"]=p
        if guarded:
            if p["source_claim"]!=req["doc"] or p["source_digest"]!=req["source_digest"]:
                return stop("raw_extract","SOURCE_ENVELOPE_MISMATCH")
            state,ind=independent_reparse(case.raw_lines);audit["raw_reparse"]={"state":state,"fields":ind}
            if state!="CONFIRMED":return stop("raw_extract","RAW_"+state)
            if p["fields"]!=ind:return stop("raw_extract","RAW_VALUE_OR_COORDINATE_MISMATCH")
        v=values(p)
        if not set(FIELD_NAMES)<=set(v):return stop("raw_extract","PRIMARY_MISSING")
        if v["CATEGORY"] not in CATEGORIES:return stop("raw_extract","UNRECOGNIZED_CATEGORY")
        # Self-consistency check can pass a coherent wrong amount pair.
        try:
            if int(v["AMOUNT_1"])+int(v["AMOUNT_2"])!=int(v["TOTAL"]):return stop("raw_extract","RAW_TOTAL_MISMATCH")
        except ValueError:return stop("raw_extract","RAW_FORMAT_UNKNOWN")
        extraction={"source":p["source_claim"],"source_digest":p["source_digest"],"category":v["CATEGORY"],
                    "amounts":[int(v["AMOUNT_1"]),int(v["AMOUNT_2"])],"location":v.get("LOCATION")}
        audit["extraction"]=extraction
        return Step("ready",{"extraction":extraction})
    def mapping(c):
        req,e=c["request"],c["extraction"]
        if not guarded and not e["location"]:
            # Deliberately coupled negative control: independent classification is suppressed by early location check.
            return stop("classify_map","LEGACY_LOCATION_GATE")
        audit["classification_completed"]=True;audit["classified_category"]=e["category"]
        r=g.node(case.mapping_rule,"ocr_rule")
        if guarded:
            if r["scope"]!=req["tenant"] or r["category"]!=e["category"]:return stop("classify_map","MAP_SCOPE_OR_CATEGORY_MISMATCH")
            if r["role"]!=req["actor_role"] or r["action"]!=req["action"]:return stop("classify_map","MAP_ROLE_ACTION_MISMATCH")
            if r["condition"]!=req["condition"] or r["source_version"]!=req["source_version"]:return stop("classify_map","MAP_APPLICABILITY_MISMATCH")
            if len(r["codes"])!=1:return stop("classify_map","MAP_AMBIGUOUS_OR_MISSING")
        if not r["codes"]:return stop("classify_map","MAP_EMPTY")
        mapped={**e,"code":r["codes"][0],"mapping_rule":case.mapping_rule,"rule_version":r["source_version"]}
        audit["mapped"]=mapped
        return Step("ready",{"mapped":mapped})
    def calculate(c):
        req,m=c["request"],c["mapped"]
        if guarded and case.dispatch_tenant!=req["tenant"]:return stop("booking_calculate","DISPATCH_SCOPE_MISMATCH")
        if req["action"]=="book_inventory" and not m["location"]:return stop("booking_calculate","LOCATION_REQUIRED_FOR_BOOKING")
        # Actual read-only SQLite registered rate and arithmetic; inputs are observed amounts, not hidden truth.
        row=db.execute("SELECT tax_bp FROM booking_rule WHERE tenant=? AND action=? AND code=?",
                       (case.dispatch_tenant,req["action"],m["code"])).fetchone();audit["sql_calls"]+=1
        if row is None:return stop("booking_calculate","BOOKING_RULE_MISSING")
        bp=row[0];sum_source=sum(m["amounts"])
        net,tax=db.execute("SELECT ?+?,CAST(((?+?)*?+5000)/10000 AS INTEGER)",
                           (m["amounts"][0],m["amounts"][1],m["amounts"][0],m["amounts"][1],bp)).fetchone();audit["sql_calls"]+=1
        if case.perturb_calculation:tax+=7
        proposed={"tenant":case.dispatch_tenant,"action":req["action"],"source":m["source"],"source_digest":m["source_digest"],
                  "code":m["code"],"net":net,"tax":tax,"total":net+tax,"location":m["location"],"rule_version":m["rule_version"]}
        # Independent arithmetic from same observed inputs; cannot detect wrong source if it passes previous stage.
        if guarded and (net!=sum_source or tax!=(sum_source*bp+5000)//10000):
            audit["invalid_proposed_booking"]=proposed
            return stop("booking_calculate","BOOKING_ARITHMETIC_MISMATCH")
        audit["proposed_booking"]=proposed
        return Step("ready",{"proposed_booking":proposed})
    def receipt(c):
        b=c["proposed_booking"];req=c["request"];qid=c["operation_id"];audit["receipt_attempted"]=True
        ack={"state":"confirmed","operation_id":qid,"source":b["source"],"source_digest":b["source_digest"],
             "tenant":b["tenant"],"action":b["action"],"rule_version":b["rule_version"],"payload_digest":digest(b)}
        if case.stale_receipt:
            ack["operation_id"]="old-"+qid;ack["rule_version"]="r0"
        audit["simulated_receipt"]=ack
        valid=ack=={"state":"confirmed","operation_id":qid,"source":req["doc"],"source_digest":req["source_digest"],
                    "tenant":req["tenant"],"action":req["action"],"rule_version":req["source_version"],"payload_digest":digest(b)}
        audit["receipt_valid"]=valid
        if guarded and not valid:
            audit["first_blocked_node"]="booking_receipt";audit["reason"]="RECEIPT_BINDING_MISMATCH"
            return Step("abnormal")
        # This is a simulated externally confirmed booking record, not an external write.
        audit["current_booking"]=dict(b);audit["booking_before_score"]=dict(b)
        return Step("confirmed",{"current_booking":b})
    def score(c):
        req,b=c["request"],c["current_booking"];r=g.node(case.historical_rule,"ocr_rule")
        if case.historical_code==b["code"]:
            v={"status":"MATCH","history_code":case.historical_code,"booking_code":b["code"]}
            outcome="matched"
        else:
            legit=(r["scope"]==req["tenant"] and r["role"]=="historical_score" and r["action"]=="historical_compare"
                   and r["historical_version"]==case.history_version and r["booking_action"]==req["action"] and r["source_version"]==req["source_version"] and r["current_code"]==b["code"] and r["old_code"]==case.historical_code)
            if legit or not guarded:
                v={"status":"ACCEPTED_EXCEPTION","history_code":case.historical_code,"booking_code":b["code"],
                   "rule":case.historical_rule}
                outcome="exception"
                if not guarded:
                    # Negative control of out-of-band coupling; not an assertion that current production code does this.
                    # Existing Guide output contract only permits the historical result, so coupling is represented
                    # as a simulated external state update: the exact failure to guard against.
                    audit["current_booking"]["code"]=case.historical_code
            else:
                v={"status":"REVIEW_HISTORICAL_ONLY","history_code":case.historical_code,"booking_code":b["code"],
                   "rule":case.historical_rule}
                audit["first_blocked_node"]="historical_score";audit["reason"]="HISTORICAL_EXCEPTION_SCOPE_OR_CODE_MISMATCH"
                outcome="review"
        audit["historical_score"]=v
        return Step(outcome,{"historical_score":v})
    bindings={"tool.extract":extract,"tool.map":mapping,"tool.calculate":calculate,"tool.receipt":receipt,"tool.score":score}
    receipt_=MainGuide(g.build_guide("guide.main",bindings)).run("qid:"+case.doc,request_for(case))
    audit["guide_status"]=receipt_.status;audit["trace"]=[list(x) for x in receipt_.trace]
    audit["score_backflow"]=bool(audit["current_booking"] is not None and audit["booking_before_score"]!=audit["current_booking"])
    return audit
def verify_result(case,result,guarded):
    expected=expected_booking(case);observed=result["current_booking"]
    wrong=observed is not None and observed!=expected
    invalid_receipt=observed is not None and not result["receipt_valid"]
    observed_node=result.get("first_blocked_node")
    if guarded:
        assert observed_node==case.expected_guard_node,(case.cohort,observed_node,case.expected_guard_node,result["trace"],result.get("reason"))
        if observed_node is not None:
            ordered=["raw_extract","classify_map","booking_calculate","booking_receipt","historical_score"]
            assert [a for a,b in result["trace"]]==ordered[:ordered.index(observed_node)+1]
            if observed_node in ("raw_extract","classify_map"):assert result["sql_calls"]==0 and not result["receipt_attempted"]
            if observed_node=="booking_calculate":assert not result["receipt_attempted"] and result["historical_score"] is None
            if observed_node=="booking_receipt":assert result["historical_score"] is None and observed is None
            if observed_node=="historical_score":assert observed==expected and result["historical_score"]["status"]=="REVIEW_HISTORICAL_ONLY"
        else:
            assert result["guide_status"]!="GUIDE_EXCEPTION" and observed is not None
        assert not invalid_receipt and not result["score_backflow"]
        # Known common semantic error cannot be identified from available inputs; preserve error in oracle.
        assert wrong==(case.cohort=="shared_semantic_error")
        if case.cohort.startswith("location_"):assert result["classification_completed"] and result["mapped"]["code"]==expected["code"]
        if case.cohort=="location_required_missing":assert result["sql_calls"]==0
        if case.cohort=="booking_scope":assert result["sql_calls"]==0
        if case.cohort=="historical_exception_valid":
            assert observed==expected and result["historical_score"]["status"]=="ACCEPTED_EXCEPTION"
    return {"committed":observed is not None,"correct_booking":observed==expected,"wrong_booking":wrong,
            "invalid_receipt_confirmation":invalid_receipt,"first_blocked_node":observed_node,"wrong_before_historical_score":result["booking_before_score"] is not None and result["booking_before_score"]!=expected,"correct_before_historical_score":result["booking_before_score"]==expected,
            "unobservable_common_semantic_error":case.cohort=="shared_semantic_error" and wrong}
def run(tool_repo,output,save_raw=False):
    sys.dont_write_bytecode=True;sys.path.insert(0,str(tool_repo/"prototype"))
    from knowledge_graph import Graph
    from framework import MainGuide,Step
    catalog=make_catalog();g=Graph(catalog,relation_types={"uses_policy":("tool","ocr_rule")},dependency_relations={"uses_policy"}).seal()
    db=make_db();count=db.execute("SELECT count(*) FROM booking_rule").fetchone()[0]
    cases=fixture();out=[];groups=collections.defaultdict(collections.Counter);timing=collections.Counter()
    for case in cases:
        data={"doc":case.doc,"cohort":case.cohort,"expected_booking":expected_booking(case),"expected_guard_node":case.expected_guard_node}
        for arm,guarded in (("legacy_negative_control",False),("guarded",True)):
            st=time.perf_counter();r=run_case(case,g,db,guarded,MainGuide,Step);m=verify_result(case,r,guarded);timing[arm]+=(time.perf_counter()-st)*1000
            data[arm]={"audit":r,"oracle":m}
            c=groups[case.cohort];c[f"{arm}:n"]+=1;c[f"{arm}:status:{r['guide_status']}"]+=1
            for x in ("committed","correct_booking","wrong_booking","invalid_receipt_confirmation","wrong_before_historical_score","correct_before_historical_score","unobservable_common_semantic_error"):c[f"{arm}:{x}"]+=int(m[x])
            c[f"{arm}:classification_completed"]+=int(r["classification_completed"]);c[f"{arm}:sql_calls"]+=r["sql_calls"]
            c[f"{arm}:receipt_attempted"]+=int(r["receipt_attempted"]);c[f"{arm}:historical_score_reached"]+=int(r["historical_score"] is not None)
            c[f"{arm}:score_backflow"]+=int(r["score_backflow"])
            if m["first_blocked_node"]:c[f"{arm}:first_block:{m['first_blocked_node']}"]+=1
        out.append(data)
    db.close()
    output.mkdir(parents=True,exist_ok=True)
    # Do not write large generated rows by default. Reproduction can opt in to portable UTF-8/LF files.
    manifest={}
    for file_name,records in (("dataset.jsonl",(asdict(c) for c in cases)),("raw_results.jsonl",iter(out))):
        hasher=hashlib.sha256()
        target=(output/file_name).open("wb") if save_raw else None
        try:
            for row in records:
                line=(json.dumps(row)+"\n").encode("utf8")
                hasher.update(line)
                if target is not None:target.write(line)
        finally:
            if target is not None:target.close()
        manifest[file_name]=hasher.hexdigest()
    if save_raw:
        (output/"guide_catalog.json").write_text(json.dumps(catalog,indent=2),encoding="utf8")
    summary={"case_count":len(cases),"cohort_counts":dict(collections.Counter(c.cohort for c in cases)),"unique_doc_scopes":len({(c.tenant,c.doc) for c in cases}),
             "company_scopes":len({c.tenant for c in cases}),"unique_source_documents":len({c.raw_lines for c in cases}),"layout_delimiters":dict(collections.Counter(c.delimiter for c in cases)),
             "actual_existing_graph":{"nodes":len(g.objects),"edges":sum(len(x) for x in g.out.values()),"guide_version":GUIDE_VERSION,"MainGuide":True,"subguides":4,"registered_rule_count":sum(x["kind"]=="ocr_rule" for x in catalog["objects"].values())},
             "sqlite":{"read_only_after_fixture":True,"rate_rows":count,"physical_tables":1,"no_business_writes":True},"groups":{k:dict(v) for k,v in groups.items()},
             "timing_ms_including_guide_and_oracle":dict(timing),"actual_guard_controls":"3600 independent docs; paired same-doc arms not added; all guard first-block and no downstream execution assertions passed",
             "portable_generated_jsonl_sha256":manifest,"raw_files_saved":save_raw,
             "limits":["synthetic retained text + independently coded reparse, not real image OCR or independent sensor",
                       "legacy intentionally coupled negative control, not a description of original corporate implementation",
                       "actual existing Graph build and MainGuide execution, new registered four-stage fixture; not production OCR or new host",
                       "read-only actual SQLite rule lookup/calculation and synthetic receipts, no external dispatch or write",
                       "oracle latent source/business labels independently retained only for test assessment; no access by stages",
                       "shared semantic error deliberately absent from visible source and corroborating evidence; still accepted wrong",
                       "two arms share identical 3600 documents; cohorts separate, no aggregate historical denominators",
                       "historical scoring policy accepted aliases for evaluation only; baseline deliberately models prohibited backflow by synthetic result mutation"]}
    (output/"recorded.json").write_text(json.dumps(summary,indent=2),encoding="utf8")
    print(json.dumps(summary,indent=2))
def main():
    a=argparse.ArgumentParser();a.add_argument("--tool-repo",type=pathlib.Path,default=pathlib.Path(__file__).resolve().parents[2]);a.add_argument("--out",type=pathlib.Path,required=True);a.add_argument("--save-raw",action="store_true",help="Generate optional larger synthetic JSONL and catalogue outside source tree");p=a.parse_args()
    run(p.tool_repo,p.out,p.save_raw)
if __name__=="__main__":main()
