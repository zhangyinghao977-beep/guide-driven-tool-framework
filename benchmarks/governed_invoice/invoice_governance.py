"""Third expansion: synthetic governed invoice, actual Graph/MainGuide/SQLite.
Evidence fixture, not production policy engine or another host.
Run with --cases 3000; use existing Host for a separate publication control.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import argparse, json, sqlite3, sys, tempfile, time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "prototype"))
from knowledge_graph import Graph
from framework import MainGuide, Step
from unified_host import Capability, Session, RuntimeRegistry, Publications, UnifiedHost

GUIDE = json.loads((HERE / "invoice_guide.json").read_text(encoding="utf-8"))
REL = {"gov_dep": ("gov_unit", "gov_unit")}
CAP = "governed.invoice"
TOOL_IDS = frozenset(k for k in GUIDE["objects"] if k.startswith("tool."))
ROLES = {"business-editor": "business", "product-editor": "product", "technical-editor": "technical"}
REVIEWERS = {"business-review": "business", "product-review": "product", "technical-review": "technical"}
ITEMS = ("X", "Y", "S")

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def digest(x):
    return sha256(canonical(x).encode()).hexdigest()

def catalog():
    raw = deepcopy(GUIDE)
    raw["release"] = "v0"
    def unit(id_, op, deps=(), **data):
        raw["objects"][id_] = dict(kind="gov_unit", op=op, **data)
        raw["edges"].extend({"from": id_, "relation": "gov_dep", "to": d} for d in deps)
    unit("header", "header")
    unit("rule.business.group", "rule", owner="business", allowed=["category", "department"])
    unit("rule.product.group", "rule", owner="product", fields=["category"], frame="current")
    unit("rule.technical.map", "rule", owner="technical",
         codes={"A":["101"], "B":["102"], "Freight":["103"], "New":["104"], "Missing":[]})
    unit("rule.business.due", "rule", owner="business", days=30)
    for key, label in zip(ITEMS, ("A","B","Freight")):
        unit("raw."+key, "source", line=key)
        unit("rule.business."+key, "rule", owner="business", label=label, required="sku")
        unit("class."+key, "classify", ("raw."+key,"rule.business."+key), line=key)
        unit("map."+key, "map", ("class."+key,"rule.technical.map"), line=key)
    unit("groups", "groups", tuple("map."+k for k in ITEMS) +
         ("rule.business.group","rule.product.group"))
    unit("due", "due", ("header", "rule.business.due"))
    unit("delivery", "delivery", ("groups","due","header"))
    return raw

def make_graph(raw):
    return Graph(raw, relation_types=REL, dependency_relations={"gov_dep"}).seal()

def check_graph(g):
    biz, prod = g.node("rule.business.group"), g.node("rule.product.group")
    if (prod["frame"] != "current" or not prod["fields"]
            or not set(prod["fields"]) <= set(biz["allowed"])):
        raise ValueError("GROUP_USAGE_CONFLICT")
    # Complete candidate validation. Fixed installed operations are not editable.
    for key in ITEMS:
        r = g.node("rule.business."+key)
        if r["required"] not in {"sku","lot"} or not isinstance(r["label"], str) or not r["label"]:
            raise ValueError("INVALID_CLASS_RULE")
    m = g.node("rule.technical.map")["codes"]
    if not isinstance(m,dict) or any(not isinstance(v,list) or not all(isinstance(x,str) and x for x in v) for v in m.values()):
        raise ValueError("INVALID_MASTER_MAPPING")
    if type(g.node("rule.business.due")["days"]) is not int:
        raise ValueError("INVALID_DUE_RULE")
    g.build_guide("guide.governed.main", {k:lambda c: None for k in TOOL_IDS})

def propose(base, editor, changes):
    role = ROLES.get(editor)
    if not changes or role is None:
        raise ValueError("EDIT_SCOPE_DENIED")
    patch = {}
    for key, update in changes.items():
        node = base["objects"].get(key,{})
        if node.get("owner") != role or node.get("op") != "rule":
            raise ValueError("EDIT_SCOPE_DENIED")
        allowed = {"label","required"} if key in ("rule.business.X","rule.business.Y","rule.business.S") else (
            {"allowed"} if key == "rule.business.group" else {"fields"} if key == "rule.product.group" else
            {"codes"} if key == "rule.technical.map" else {"days"})
        if not update or not set(update) <= allowed:
            raise ValueError("EDIT_SCOPE_DENIED")
        # Copy only the modifiable leaves; tool/guide and topology are not editable here.
        patch[key] = deepcopy(update)
    return {"base":digest(base),"editor":editor,"changes":patch,"id":digest([digest(base),editor,patch])}

def assemble(base, proposals):
    if not proposals:
        raise ValueError("NO_PATCH")
    raw = deepcopy(base)
    modified = set()
    for p in proposals:
        if p["base"] != digest(base):
            raise ValueError("STALE_BASE")
        if p != propose(base,p["editor"],p["changes"]):
            raise ValueError("UNBOUND_PATCH")
        for key, diff in p["changes"].items():
            for field, val in diff.items():
                pair = (key,field)
                if pair in modified and raw["objects"][key][field] != val:
                    raise ValueError("THREE_WAY_CONFLICT")
                raw["objects"][key][field] = deepcopy(val)
                modified.add(pair)
    raw["release"] = "v-" + digest([digest(base), [p["id"] for p in proposals]])[:16]
    return raw

def review(candidate, base, reviewer, evidence):
    if REVIEWERS.get(reviewer) != evidence.get("role") or evidence.get("decision") != "approved" or not evidence.get("ref"):
        raise ValueError("REVIEW_DENIED")
    return {"reviewer":reviewer,"role":evidence["role"],"base":digest(base),"candidate":digest(candidate),"evidence_ref":evidence["ref"]}

def review_receipts(candidate, base):
    # These are independently assigned synthetic review identities and evidence.
    # The fixture never interprets these as real enterprise approvals.
    return [review(candidate,base,r,{"role":role,"decision":"approved","ref":"fixture-review:"+role})
            for r,role in REVIEWERS.items()]

def activate(base, candidate, receipts):
    # Exact source and target digest, required independent role checks.
    if (len(receipts)!=3 or set(r["reviewer"] for r in receipts)!=set(REVIEWERS)
        or any(REVIEWERS.get(r["reviewer"])!=r["role"] or r["base"]!=digest(base)
               or r["candidate"]!=digest(candidate) or not r["evidence_ref"] for r in receipts)):
        raise ValueError("STALE_OR_MISSING_REVIEW")
    g = make_graph(candidate); check_graph(g)
    return g

def affected(old_raw,new_raw,old_g,new_g):
    # Relative to explicitly registered dependency graph, use both old/new
    # edges if topology changes. No assertion of unknown-dependency completeness.
    a,b=old_raw["objects"],new_raw["objects"]
    changed={k for k in set(a)|set(b) if a.get(k)!=b.get(k)}
    e1,e2=({(e["from"],e["relation"],e["to"]) for e in x["edges"]} for x in (old_raw,new_raw))
    for f,r,t in e1^e2:
        changed.add(f);changed.add(t)
    done=set();todo=list(changed)
    while todo:
        k=todo.pop()
        if k in done:continue
        done.add(k)
        for g in (old_g,new_g):
            todo.extend(src for rel,src in g.back.get(k,()) if rel=="gov_dep")
    return done

def fixture_db(count):
    db=sqlite3.connect(":memory:")
    db.executescript("""
    CREATE TABLE invoice_header(scope INTEGER PRIMARY KEY, total INTEGER NOT NULL, due_base INTEGER NOT NULL);
    CREATE TABLE invoice_line(scope INTEGER NOT NULL, item TEXT NOT NULL, sku TEXT, amount INTEGER NOT NULL,
      department TEXT NOT NULL, lot TEXT, PRIMARY KEY(scope,item));
    """)
    db.executemany("INSERT INTO invoice_header VALUES(?,?,?)",[(i,120+3*i,1000+i) for i in range(count)])
    db.executemany("INSERT INTO invoice_line VALUES(?,?,?,?,?,?)",
        [(i,k,k,amount+i,"D" if k!="Y" else "E",None)
         for i in range(count) for k,amount in zip(ITEMS,(40,60,20))])
    db.commit();db.execute("PRAGMA query_only=ON")
    return db

@dataclass(frozen=True)
class CacheEnvelope:
    # Trusted read-only source handle, not a network or persisted version token.
    source: object
    scope: int
    graph: object
    values: dict

def graph_impact(old,new):
    # Recompute the impact check from the actually pinned Graphs, not from a
    # supposed caller-provided affected list. Compare both edge sets.
    changed={k for k in set(old.objects)|set(new.objects)
             if old.objects.get(k)!=new.objects.get(k)}
    def edges(g):
        return {(f,t) for f,rs in g.out.items() for r,t in rs if r=="gov_dep"}
    for f,t in edges(old)^edges(new):
        changed.update((f,t))
    done=set();todo=list(changed)
    while todo:
        k=todo.pop()
        if k in done:continue
        done.add(k)
        for g in (old,new):
            todo.extend(src for rel,src in g.back.get(k,()) if rel=="gov_dep")
    return done

def evaluator(g, db, scope, cached=None, invalidate=frozenset()):
    cache = {} if cached is None else {k:deepcopy(v) for k,v in cached.values.items() if k not in invalidate}
    touched=[]; sql_calls=0
    visiting=set()
    def get(k):
        nonlocal sql_calls
        if k in cache:return cache[k]
        if k in visiting:raise ValueError("CYCLIC_DEPENDENCY")
        visiting.add(k)
        n=g.node(k,"gov_unit")
        dep={d:get(d) for d in g.related(k,"gov_dep")}
        op=n["op"]
        if op=="rule":v=n
        elif op=="header":
            sql_calls+=1
            total,base=db.execute("SELECT total,due_base FROM invoice_header WHERE scope=?",(scope,)).fetchone()
            v={"total":total,"base":base}
        elif op=="source":
            sql_calls+=1
            sku,amt,dept,lot=db.execute("SELECT sku,amount,department,lot FROM invoice_line WHERE scope=? AND item=?", (scope,n["line"])).fetchone()
            v={"sku":sku,"amount":amt,"department":dept,"lot":lot,"line":n["line"]}
        elif op=="classify":
            key=n["line"];r=dep["rule.business."+key];p=dep["raw."+key]
            v={**p,"category":r["label"] if p.get(r["required"]) is not None else None,
               "classification":"confirmed" if p.get(r["required"]) is not None else "unknown"}
        elif op=="map":
            c=dep["class."+n["line"]];codes=dep["rule.technical.map"]["codes"].get(c["category"],[])
            v={**c,"code":codes[0] if len(codes)==1 else None,
               "mapping":"confirmed" if len(codes)==1 else ("ambiguous" if codes else "unknown")}
        elif op=="groups":
            f=dep["rule.product.group"]["fields"]
            lines=[dep["map."+x] for x in ITEMS]
            totals=defaultdict(int)
            for line in lines:totals[tuple(line.get(x) for x in f)]+=line["amount"]
            v={"lines":lines,"totals":[[list(key),val] for key,val in sorted(totals.items(),key=lambda p:canonical(p[0]))],
               "total":sum(x["amount"] for x in lines)}
        elif op=="due":v=dep["header"]["base"]+dep["rule.business.due"]["days"]
        elif op=="delivery":
            groups=dep["groups"];lines=groups["lines"]
            status=("conflict" if groups["total"]!=dep["header"]["total"] else
                    "missing" if any(l["classification"]!="confirmed" for l in lines) else
                    "partial" if any(l["mapping"]!="confirmed" for l in lines) else "complete")
            v={**groups,"due":dep["due"],"status":status}
        else:raise ValueError("UNREGISTERED_OPERATION")
        visiting.remove(k);cache[k]=v;touched.append(k)
        return v
    def finish():
        return get("delivery"),CacheEnvelope(db,scope,g,cache),touched,sql_calls
    return get,finish

def session(g, db, scope, allowed, qid, cached=None, invalidate=frozenset()):
    audit={"sql_calls":0,"touched":[]};out={};runtime={}
    def prepare(c):
        if c["request"].get("scope")!=scope or not allowed:return Step("denied")
        if cached is not None and (cached.scope!=scope or cached.source is not db
                                  or graph_impact(cached.graph,g)!=set(invalidate)):
            audit["cache_rejected"]=True
            return Step("denied")
        runtime["get"],runtime["finish"]=evaluator(g,db,scope,cached,invalidate)
        return Step("ready",{"admitted":True})
    def source(c):
        assert c["admitted"]
        runtime["get"]("header")
        for key in ITEMS:runtime["get"]("raw."+key)
        return Step("ready",{"source_ready":True})
    def classify(c):
        assert c["source_ready"]
        for key in ITEMS:runtime["get"]("class."+key)
        return Step("ready",{"classified":True})
    def map_fields(c):
        assert c["classified"]
        for key in ITEMS:runtime["get"]("map."+key)
        return Step("ready",{"mapped":True})
    def run(c):
        assert c["mapped"]
        result, cache, touched, calls=runtime["finish"]()
        audit.update(sql_calls=calls,touched=touched)
        out.update(result=result,cache=cache)
        return Step(result["status"],{"evaluated":True})
    def receipt(c):
        assert c["evaluated"]
        v=out["result"]
        # Only a real evaluated outcome can complete; readiness is not inferred from
        # the presence of a label or a successful SQL query.
        return Step(v["status"])
    def finish(r):
        return {"question_id":qid,"status":r.status,"next_action":r.next_action,
                "data":out.get("result"),"trace":list(r.trace)},audit
    return Session({"scope":scope},{"tool.governed.prepare":prepare,"tool.governed.source":source,
                    "tool.governed.classify":classify,"tool.governed.map":map_fields,
                    "tool.governed.evaluate":run,"tool.governed.receipt":receipt},finish),out,audit

def execute(g, db, scope, cached=None, invalid=frozenset(), *, allowed=True, query_scope=None):
    qid=uuid4().hex
    s,out,audit=session(g,db,scope,allowed,qid,cached,invalid)
    r=MainGuide(g.build_guide("guide.governed.main",s.bindings)).run(qid,{"scope":scope if query_scope is None else query_scope})
    data,_=s.finish(r)
    return data,out.get("cache"),audit

def must_reject(expected, fn):
    try:fn()
    except ValueError as e:
        assert str(e)==expected,(str(e),expected)
        return
    raise AssertionError("Accepted "+expected)

def oracle(scope,label="A",code="101",status="CONFIRMED"):
    # Independent explicit fixture expectation, not read from the candidate graph.
    return dict(status=status, labels=[label,"B","Freight"], codes=[code,"102","103"],
                amounts=[40+scope,60+scope,20+scope], total=120+3*scope,due=1030+scope)

def verify(result, expectation):
    assert result["status"]==expectation["status"],(result,expectation)
    data=result["data"]; lines=data["lines"]
    assert [l["category"] for l in lines]==expectation["labels"]
    assert [l["code"] for l in lines]==expectation["codes"]
    assert [l["amount"] for l in lines]==expectation["amounts"]
    assert (data["total"],data["due"])==(expectation["total"],expectation["due"])
    # Compare exact group identities and amounts, not just the conserved total.
    expected_groups={}
    for label,amount in zip(expectation["labels"],expectation["amounts"]):
        key=(label,)
        expected_groups[key]=expected_groups.get(key,0)+amount
    assert {tuple(key):value for key,value in data["totals"]}==expected_groups
    assert sum(v for _,v in data["totals"])==expectation["total"]

GROUPS=("normal","rule_instance_conflict","merge_conflict","local_rebuild","missing_dependency",
        "partial_mapping","external_feedback","review_scope_and_version","score_scope")

def run_group(name,count,base):
    begin=time.perf_counter()
    with closing(fixture_db(count)) as db:
        # Scope identities vary; each independent data domain has its own receipt,
        # candidate and check. Graph instances immutable; shared v0 is not changed.
        old=make_graph(base);check_graph(old); h=digest(base)
        counts=Counter(); totals=Counter(); elapsed=Counter(); sample=None
        for i in range(count):
            before, cache, aud=execute(old,db,i)
            verify(before,oracle(i)); assert aud["sql_calls"]==4
            if name=="normal":
                # Same scope and render under original Guide; all lines matched.
                assert len(before["data"]["totals"])==3
            elif name=="rule_instance_conflict":
                p=propose(base,"product-editor",{"rule.product.group":{"fields":["sku"]}})
                candidate=assemble(base,[p])
                must_reject("GROUP_USAGE_CONFLICT",lambda:activate(base,candidate,review_receipts(candidate,base)))
                assert digest(base)==h;counts["rejected"]+=1
                assert execute(old,db,i)[0]["data"]==before["data"]
            elif name=="merge_conflict":
                p=propose(base,"business-editor",{"rule.business.group":{"allowed":["category"]}})
                q=propose(base,"product-editor",{"rule.product.group":{"fields":["category","department"]}})
                for one in (p,q):
                    c=assemble(base,[one]);activate(base,c,review_receipts(c,base))
                c=assemble(base,[p,q])
                must_reject("GROUP_USAGE_CONFLICT",lambda:activate(base,c,review_receipts(c,base)))
                counts["rejected"]+=1
                assert digest(base)==h
            elif name in ("local_rebuild","missing_dependency","partial_mapping"):
                label,code,state=("New","104","CONFIRMED") if name=="local_rebuild" else (
                    (None,None,"WAITING_EVIDENCE") if name=="missing_dependency" else ("Missing",None,"PARTIAL"))
                update={"required":"lot"} if name=="missing_dependency" else {"label":label}
                p=propose(base,"business-editor",{"rule.business.X":update})
                candidate=assemble(base,[p]); t=time.perf_counter()
                g=activate(base,candidate,review_receipts(candidate,base))
                invalid=affected(base,candidate,old,g)
                elapsed["activate_and_impact_seconds"]+=time.perf_counter()-t
                assert invalid=={"rule.business.X","class.X","map.X","groups","delivery"}
                t=time.perf_counter();local,newcache,la=execute(g,db,i,cache,invalid);elapsed["local_seconds"]+=time.perf_counter()-t
                t=time.perf_counter();full,fullcache,fa=execute(g,db,i);elapsed["full_seconds"]+=time.perf_counter()-t
                verify(local,oracle(i,label,code,state))
                assert local["data"]==full["data"] and local["status"]==full["status"] and newcache.values==fullcache.values
                assert set(la["touched"])==invalid and la["sql_calls"]==0 and fa["sql_calls"]==4
                assert all(cache.values[k]==newcache.values[k] for k in cache.values if k not in invalid)
                assert digest(base)==h;counts["full_equivalent"]+=1
                totals["local_nodes"]+=len(la["touched"]);totals["full_nodes"]+=len(fa["touched"])
                totals["local_sql"]+=la["sql_calls"];totals["full_sql"]+=fa["sql_calls"]
            elif name=="external_feedback":
                # Wrong but internally consistent business registration: changes X
                # into B. It passes structural/approval checks; outside truth differs.
                bad=assemble(base,[propose(base,"business-editor",{"rule.business.X":{"label":"B"}})])
                badg=activate(base,bad,review_receipts(bad,base))
                wrong,wc,_=execute(badg,db,i)
                assert wrong["status"]=="CONFIRMED" and wrong["data"]["lines"][0]["category"]=="B"
                verify(wrong,dict(oracle(i,"B","102"))) # deliberately wrong semantic reference, total intact
                assert len(wrong["data"]["totals"])==2
                assert wrong["data"]["total"]==oracle(i)["total"]
                counts["silent_wrong_before_external_evidence"]+=1
                # New independent source expectation triggers challenge, not self-correction.
                assert wrong["data"]["lines"][0]["category"]!=oracle(i)["labels"][0]
                repair=assemble(bad,[propose(bad,"business-editor",{"rule.business.X":{"label":"A"}})])
                fixed=activate(bad,repair,review_receipts(repair,bad))
                invalid=affected(bad,repair,badg,fixed)
                recovered,_,_=execute(fixed,db,i,wc,invalid)
                verify(recovered,oracle(i))
                counts["corrected_after_explicit_feedback"]+=1
            elif name=="review_scope_and_version":
                must_reject("EDIT_SCOPE_DENIED",lambda:propose(base,"business-editor",
                              {"rule.technical.map":{"codes":{}}}))
                p=propose(base,"business-editor",{"rule.business.X":{"label":"New"}})
                c=assemble(base,[p]); signed=review_receipts(c,base)
                newer=assemble(base,[propose(base,"business-editor",{"rule.business.X":{"label":"Missing"}})])
                must_reject("STALE_OR_MISSING_REVIEW",lambda:activate(base,newer,signed))
                must_reject("STALE_BASE",lambda:assemble(newer,[p]))
                deny,_,denyaud=execute(old,db,i,allowed=True,query_scope=i+count)
                assert deny["status"]=="DENIED" and denyaud["sql_calls"]==0 and deny["data"] is None
                # Wrong cached scope and omitted affected nodes are independently
                # rejected before evaluation, even when the requester is authorized.
                good=activate(base,c,signed)
                incomplete,_,ia=execute(good,db,i,cache,frozenset())
                assert incomplete["status"]=="DENIED" and ia["cache_rejected"] and ia["sql_calls"]==0
                if count>1:
                    wrong_scope=(i+1)%count
                    wrong_cache,_,wa=execute(old,db,wrong_scope,cache,frozenset())
                    assert wrong_cache["status"]=="DENIED" and wa["cache_rejected"] and wa["sql_calls"]==0
                counts["rejected"]+=1
            elif name=="score_scope":
                # The observed outputs do not change, only the declared denominator.
                observed=sum(l["code"] is not None for l in before["data"]["lines"])
                assert observed==3
                narrow={"numerator":observed,"denominator":3,"ratio":observed/3}
                broad={"numerator":observed,"denominator":4,"ratio":observed/4}
                assert narrow["numerator"]==broad["numerator"] and narrow["ratio"]!=broad["ratio"]
                counts["denominator_only_changes"]+=1
            else:raise ValueError(name)
            # Base snapshot remains unchanged in all independent domains.
            assert digest(base)==h
            counts["passed"]+=1
            if i==0:
                sample={"scope":i,"current":before["data"],"case":name,"trace":before["trace"]}
                if name in ("local_rebuild","missing_dependency","partial_mapping"):
                    sample.update(after=local["data"],after_status=local["status"],impact=sorted(invalid),after_trace=local["trace"])
                if name=="external_feedback":
                    sample.update(wrong=wrong["data"],repaired=recovered["data"])
        return {"cases":count,**counts,"physical_tables":2,"source_headers":count,
                "source_lines":3*count,"derived_work":dict(totals),"timing":dict(elapsed),
                "seconds":round(time.perf_counter()-begin,4),"sample":sample}

def host_control(base):
    """Actual registered host publication and request API; not a second host."""
    with tempfile.TemporaryDirectory() as tmp, closing(fixture_db(1)) as db:
        p=Path(tmp); catdir=p/"catalog";pubdir=p/"published";catdir.mkdir();pubdir.mkdir()
        rt=RuntimeRegistry()
        def validate(scene,g):
            if scene["guide"]!="guide.governed.main" or scene["context"]!={"scope":0}:
                raise ValueError("INVALID_SCENE")
            check_graph(g)
        def open_session(qid,actor,req,scene,g):
            s,_,_=session(g,db,scene["context"]["scope"],actor=="analyst",qid)
            return Session(dict(req),s.bindings,s.finish)
        rt.register(CAP,Capability(TOOL_IDS,open_session,validate,relation_types=REL,dependency_relations=frozenset({"gov_dep"})))
        def write_candidate(raw):
            fname=raw["release"]+".json"
            (catdir/fname).write_text(canonical(raw),encoding="utf-8")
            m={"scene_id":"governed","aliases":["governed-invoice"],"capability":CAP,"catalog":fname,
               "release":raw["release"],"guide":"guide.governed.main","context":{"scope":0}}
            (pubdir/"scene.json").write_text(canonical(m),encoding="utf-8")
        write_candidate(base)
        pubs=Publications(pubdir,catdir,rt)
        host=UnifiedHost(rt,pubs,{"analyst":frozenset({CAP}),"intruder":frozenset()})
        try:
            def run(actor, nonce, scope=0):
                q=host.begin(actor,nonce,"governed-invoice",{"scope":scope})
                return host.execute_request(actor,q)
            original=run("analyst","r0"); verify(original,oracle(0))
            oldfp=pubs.fingerprint
            # Existing Publications independently rejects structurally contradictory candidate.
            bad=assemble(base,[propose(base,"product-editor",{"rule.product.group":{"fields":["sku"]}})])
            write_candidate(bad);assert not pubs.refresh() and pubs.fingerprint==oldfp
            verify(run("analyst","r1"),oracle(0))
            good=assemble(base,[propose(base,"business-editor",{"rule.business.X":{"label":"New"}})])
            activate(base,good,review_receipts(good,base));write_candidate(good)
            assert pubs.refresh() and pubs.fingerprint!=oldfp
            verify(run("analyst","r2"),oracle(0,"New","104"))
            denied=run("analyst","r3",999);assert denied["status"]=="DENIED"
            blocked=run("intruder","r4");assert blocked["status"] in {"DENIED","NOT_AVAILABLE"}
            return {"old_result":original["data"],"new_result":run("analyst","r5")["data"],
                    "conflict_retained_old_snapshot":True,"wrong_scope":denied["status"],
                    "ungranted_actor":blocked["status"],"publication_receipts":pubs.publication_receipts}
        finally:host.requests.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases",type=int,default=3000)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--group",choices=GROUPS)
    args=parser.parse_args()
    if args.cases<1:parser.error("positive cases required")
    base=catalog(); result={"groups":{},"knowledge_units":sum(o["kind"]=="gov_unit" for o in base["objects"].values())}
    for k in (GROUPS if args.group is None else (args.group,)):
        v=run_group(k,args.cases,base)
        result["groups"][k]=v
        print(k,canonical({a:b for a,b in v.items() if a!="sample"}),flush=True)
    result["host_control"]=host_control(base)
    args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
if __name__=="__main__":main()
