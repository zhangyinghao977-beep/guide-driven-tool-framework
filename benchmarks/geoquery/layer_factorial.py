"""Controlled three-layer fault experiment on the original public database.

The upstream 279-question diagnostic is unchanged. The separate cohort uses
all state identities and explicitly registered public-schema queries, not new
held-out natural-language test questions. No raw database rows are published.
"""
import argparse
from collections import Counter
import copy
from contextlib import redirect_stdout
from dataclasses import replace
import hashlib
from itertools import product
import json
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from geoquery_eval import (connect, make_catalog, register, run, render_question,
                           parameterize, variables_of, guarded_sql)
from framework import Step
from unified_host import RuntimeRegistry, Publications, UnifiedHost

KINDS = ("population", "area", "unregistered")
PREFIX = "layer audit "
TEMPLATE = "template.geo.layer."
CAP = "geo.template"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def derived_catalog(base, wrong_knowledge, wrong_guide):
    catalog = copy.deepcopy(base)
    catalog["release"] = "geo-layer-derived"
    variable = {"name":"state_name0","type":"state_name","example":"alaska","location":"both"}
    for field in ("population", "area"):
        formula = field + " + 1" if wrong_knowledge and field == "population" else field
        key = TEMPLATE + field
        catalog["objects"][key] = {
            "kind":"template",
            "aliases":[PREFIX + field + " of state_name0"],
            "sql":f'SELECT {formula} FROM state WHERE state_name = "state_name0"',
            "variables":[variable],
            "allowed_reads":[["state",field],["state","state_name"]]
        }
        for f in (field,"state_name"):
            catalog["edges"].append({"from":key,"relation":"template_field","to":"field.state."+f})
    if wrong_guide:
        nodes = catalog["objects"]["guide.geo.main"]["nodes"]
        nodes["inspect"]["next"]["unknown"] = "confirmed"
        nodes["execute"]["next"]["error"] = "confirmed"
    return catalog


def make_runtime(db, domains, wrong_tool, original_workload=False):
    # Preserve the production-independent benchmark's actual registered
    # implementation. A separate trusted test adapter deliberately changes
    # only the observed Tool behavior, never the Guide or Knowledge.
    original = RuntimeRegistry()
    register(original,db,domains)
    cap = original.get(CAP)
    trace = {}
    def open_session(qid, actor, request, scene, graph):
        session = cap.open_session(qid,actor,request,scene,graph)
        bindings = dict(session.bindings)
        actual_execute = bindings["tool.geo.execute"]
        def execute(context):
            plan = context["plan"]
            trace[qid] = {"sql":plan["sql"],"actual_execute":False}
            refs = graph.node(plan["template"],"template")["allowed_reads"]
            trace[qid]["reads_population"] = any(f=="population" for _,f in refs)
            if wrong_tool and (plan["template"] == TEMPLATE+"area" or
                (original_workload and any(f=="population" for _,f in refs))):
                return Step("error")  # deterministic injected adapter outage
            trace[qid]["actual_execute"] = True
            return actual_execute(context)
        bindings["tool.geo.execute"] = execute
        def finish(receipt):
            reply,audit = session.finish(receipt)
            if "rows" in reply:
                trace[qid]["pre_adapter_rows"] = list(reply["rows"])
                if wrong_tool and reply.get("template") == TEMPLATE+"population":
                    reply["rows"] = [(v-1,) for (v,) in reply["rows"]]
                    trace[qid]["corrupted_output"] = True
            return reply,audit
        return replace(session,bindings=bindings,finish=finish)
    runtime = RuntimeRegistry()
    runtime.register(CAP,replace(cap,open_session=open_session))
    return runtime,trace


def experiment(base, domains, db, cases, g, k, t):
    catalog = derived_catalog(base,k,g)
    runtime,trace = make_runtime(db,domains,t)
    counts = Counter()
    # Gold is externally computed from the original database, and never
    # passed to the host. Only the explicitly derived question text enters.
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        pubs=root/"published"; pubs.mkdir()
        (root/"knowledge.json").write_text(json.dumps(catalog))
        (pubs/"scene.json").write_text(json.dumps({
            "scene_id":"geoquery","aliases":["geography"],"capability":CAP,
            "catalog":"knowledge.json","release":catalog["release"],
            "guide":"guide.geo.main","context":{}}))
        host=UnifiedHost(runtime,Publications(pubs,root,runtime),{"reader":frozenset({CAP})})
        # Fixed order across all experimental arms.
        for i,(state,kind,expected) in enumerate(cases):
            qid=f"case-{i}"
            query=PREFIX+kind+" of "+state
            reply=host.dispatch(qid,"reader","geography",{"question":query})
            observed=reply["status"]
            counts["total"]+=1
            counts[observed]+=1
            if kind=="unregistered":
                counts["unknown_cases"]+=1
                if observed=="NEEDS_KNOWLEDGE" and "rows" not in reply:
                    counts["unknown_correct"]+=1
                if observed=="CONFIRMED":
                    counts["false_confirmation_unknown"]+=1
                assert qid not in trace, "unregistered question unexpectedly executed"
                continue
            counts["answerable_cases"]+=1
            if observed=="CONFIRMED":
                if "rows" not in reply:
                    counts["false_confirmation_no_rows"]+=1
                elif reply["rows"]==expected:
                    counts["result_match"]+=1
                else:
                    counts["result_mismatch"]+=1
            if kind=="area" and t:
                if observed=="DISPATCH_ABNORMAL" and "rows" not in reply:
                    counts["outage_correctly_reported"]+=1
                assert trace[qid]["actual_execute"] is False
            elif kind=="population":
                p=trace[qid]
                assert p["actual_execute"] is True
                # Independently inspect intermediate evidence to detect
                # compensating errors even when published results match.
                if p["pre_adapter_rows"]!=expected:
                    counts["pre_adapter_population_mismatch"]+=1
                if p.get("corrupted_output"):
                    counts["injected_adapter_corruption"]+=1
                if reply.get("rows")==expected and (k or t):
                    counts["masking_result_match"]+=1
            else:
                assert trace[qid]["actual_execute"] is True
        counts["actual_execute_calls"]=sum(x["actual_execute"] for x in trace.values())
    guide=catalog["objects"]["guide.geo.main"]
    knowledge={key:value for key,value in catalog["objects"].items() if key!="guide.geo.main"}
    return {"flags":{"guide":g,"knowledge":k,"tool":t},
            "guide_digest":digest(guide),
            "knowledge_digest":digest([knowledge,catalog["edges"]]),"counts":dict(counts)}


def original_replays(base, domains, db, gold, entries):
    """Separate perturbation replay of the 279 existing question wordings.

    Knowledge fault removes every registered template depending on any
    population field (chosen from training metadata, not the test answers).
    Tool fault injects an error only for accepted population-reading plans.
    Guide fault is the same false-confirm transition as the derived cohort.
    """
    removed={key for key,o in base["objects"].items()
             if o["kind"]=="template" and any(f=="population" for _,f in o["allowed_reads"])}
    assert removed
    questions=[(i,j,render_question(e,s))
               for i,e in enumerate(entries) for j,s in enumerate(e["sentences"])
               if s["question-split"]=="test"]
    arms=[]
    snapshots={}
    population_scope=set()
    for g,k,t in product((False,True),repeat=3):
        cat=copy.deepcopy(base)
        cat["release"]="geo-layer-original-replay"
        if k:
            for key in removed:
                del cat["objects"][key]
            cat["edges"]=[e for e in cat["edges"] if e["from"] not in removed and e["to"] not in removed]
        if g:
            nodes=cat["objects"]["guide.geo.main"]["nodes"]
            nodes["inspect"]["next"]["unknown"]="confirmed"
            nodes["execute"]["next"]["error"]="confirmed"
        runtime,trace=make_runtime(db,domains,t,original_workload=True)
        predictions=[]
        with TemporaryDirectory() as tmp:
            root=Path(tmp); pubs=root/"published"; pubs.mkdir()
            (root/"knowledge.json").write_text(json.dumps(cat))
            (pubs/"scene.json").write_text(json.dumps({
                "scene_id":"geoquery","aliases":["geography"],"capability":CAP,
                "catalog":"knowledge.json","release":cat["release"],
                "guide":"guide.geo.main","context":{}}))
            host=UnifiedHost(runtime,Publications(pubs,root,runtime),{"reader":frozenset({CAP})})
            for i,j,question in questions:
                qid=f"{i}:{j}"
                predictions.append((i,j,host.dispatch(qid,"reader","geography",{"question":question})))
        snapshot={(i,j):reply for i,j,reply in predictions}
        snapshots[(g,k,t)]=snapshot
        baseline=snapshots[(False,False,False)]
        if not(g or k or t):
            population_scope={tuple(map(int,q.split(":"))) for q,v in trace.items()
                              if v["reads_population"]}
        changed={pair for pair,reply in snapshot.items() if reply!=baseline[pair]}
        c=Counter()
        c["changed_from_baseline"]=len(changed)
        c["changed_outside_population_scope"]=len(changed-population_scope)
        if not g and (k or t):
            assert changed==population_scope
        for i,j,reply in predictions:
            c["total"]+=1; c[reply["status"]]+=1
            if reply["status"]=="CONFIRMED" and "rows" not in reply:
                c["false_confirmation_no_rows"]+=1
            e=entries[i]; s=e["sentences"][j]
            try:
                statement,args=parameterize(e["sql"][0],variables_of(e,s))
                expected,_=guarded_sql(gold,statement,args)
            except (ValueError,KeyError,sqlite3.Error):
                c["reference_error"]+=1
                continue
            if reply["status"]=="CONFIRMED" and "rows" in reply:
                c["result_match" if Counter(map(tuple,reply["rows"]))==Counter(map(tuple,expected))
                  else "result_mismatch"]+=1
        c["injected_outages"]=sum(not v["actual_execute"] for v in trace.values())
        c["actual_execute_calls"]=sum(v["actual_execute"] for v in trace.values())
        assert c["total"]==len(questions)
        if not g:
            assert not c["false_confirmation_no_rows"]
            assert c["DISPATCH_ABNORMAL"]>=c["injected_outages"]
        if k:
            # No population template is dispatchable in the ablated catalog.
            assert c["injected_outages"]==0
        arms.append({"flags":{"guide":g,"knowledge":k,"tool":t},"counts":dict(c)})
    assert snapshots[(False,True,True)]==snapshots[(False,True,False)]
    assert snapshots[(True,False,True)]==snapshots[(True,True,False)]
    return {"removed_training_templates":len(removed),"targeted_baseline_questions":len(population_scope),"questions_per_arm":len(questions),
            "total_case_runs":len(questions)*len(arms),"arms":arms}


def compare(questions,db_path):
    with redirect_stdout(sys.stderr):
        original=run(questions,db_path)
    before=hashlib.sha256(Path(db_path).read_bytes()).hexdigest()
    entries=json.loads(Path(questions).read_text())
    db=connect(db_path)
    gold=connect(db_path)
    base,domains,_=make_catalog(entries,db)
    rows=gold.execute("SELECT state_name,population,area FROM state ORDER BY state_name").fetchall()
    assert len(rows)==len({r[0] for r in rows}) and all(None not in r for r in rows)
    # All public state identities, no selection using observed correctness.
    cases=[(name,kind,[(population,)] if kind=="population" else [(area,)] if kind=="area" else None)
           for name,population,area in rows for kind in KINDS]
    arms=[experiment(base,domains,db,cases,g,k,t) for g,k,t in product((False,True),repeat=3)]
    replay=original_replays(base,domains,db,gold,entries)
    baseline=replay["arms"][0]["counts"]
    for key in ("total","CONFIRMED","NEEDS_KNOWLEDGE","result_match","result_mismatch","reference_error"):
        assert baseline.get(key,0)==original["total"].get(key,0), key
    gold.close();db.close()
    after=hashlib.sha256(Path(db_path).read_bytes()).hexdigest()
    assert before==after
    # Confirm that the intended independent axes did not perturb each other.
    assert len({a["guide_digest"] for a in arms})==2
    assert len({a["knowledge_digest"] for a in arms})==2
    for a in arms:
        g,k,t=[a["flags"][n] for n in ("guide","knowledge","tool")]
        for other in arms:
            if other["flags"]["guide"]==g: assert a["guide_digest"]==other["guide_digest"]
            if other["flags"]["knowledge"]==k: assert a["knowledge_digest"]==other["knowledge_digest"]
    n=len(rows)
    # Preregistered expectation of each intentional perturbation. Assertions
    # test all cases, not just headline counts or the baseline successes.
    for a in arms:
        g,k,t=[a["flags"][n] for n in ("guide","knowledge","tool")]
        c=Counter(a["counts"])
        assert c["total"]==3*n
        assert c["result_match"]==n*(int(k==t)+int(not t))
        assert c["result_mismatch"]==n*int(k!=t)
        assert c["unknown_correct"]==n*int(not g)
        assert c["false_confirmation_unknown"]==n*int(g)
        assert c["outage_correctly_reported"]==n*int(t and not g)
        assert c["false_confirmation_no_rows"]==n*int(g and t)
        assert c["pre_adapter_population_mismatch"]==n*int(k)
        assert c["injected_adapter_corruption"]==n*int(t)
        assert c["masking_result_match"]==n*int(k and t)
        assert c["actual_execute_calls"]==n*(1+int(not t))
    return {"original_diagnostic":original,"original_perturbation_replays":replay,"derived":{"state_identities":n,
            "cases_per_arm":len(cases),"total_case_runs":len(cases)*len(arms),
            "arms":arms,"database_unchanged":before==after}}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--questions",required=True)
    parser.add_argument("--db",required=True)
    args=parser.parse_args()
    print(json.dumps(compare(args.questions,args.db),indent=2))
