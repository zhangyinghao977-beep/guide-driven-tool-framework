"""Independent batch impact experiment: scope partition vs shared dependency.
Each arm has an independent SQLite fixture with 3000 scopes. Actual Graph
reverse edges decide the impacted invoice scopes; actual MainGuide reruns work.
Does not implement incremental Graph construction itself.
"""
from collections import Counter
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import argparse,json,time
from invoice_governance import (catalog,make_graph,check_graph,propose,assemble,review_receipts,activate,
    fixture_db,execute,verify,oracle,graph_impact,affected,canonical)

def index_catalog(n):
    raw={"release":"index-v0","objects":{"shared":{"kind":"gov_unit","version":"v0"}},"edges":[]}
    for i in range(n):
        loc=f"local.{i}";scope=f"scope.{i}"
        raw["objects"][loc]={"kind":"gov_unit","version":"v0"}
        raw["objects"][scope]={"kind":"gov_unit","scope":i}
        for d in ("shared",loc):
            raw["edges"].append({"from":scope,"relation":"gov_dep","to":d})
    return raw

def run(n,shared):
    with closing(fixture_db(n)) as db:
        base=catalog();old=make_graph(base);check_graph(old)
        # Independent baseline output and per-scope trusted source cache.
        snapshot={}
        t=time.perf_counter()
        for i in range(n):
            r,c,a=execute(old,db,i);verify(r,oracle(i));snapshot[i]=(r,c)
        baseline_seconds=time.perf_counter()-t
        target=n//2
        old_idx=index_catalog(n);new_idx=deepcopy(old_idx);new_idx["release"]="index-v1"
        new_idx["objects"]["shared" if shared else f"local.{target}"]["version"]="v1"
        t=time.perf_counter();g0=make_graph(old_idx);g1=make_graph(new_idx)
        index_build_seconds=time.perf_counter()-t
        t=time.perf_counter();impact=graph_impact(g0,g1)
        scopes={g1.node(k)["scope"] for k in impact if k.startswith("scope.")}
        impact_seconds=time.perf_counter()-t
        assert scopes==(set(range(n)) if shared else {target})
        if shared:
            codes=deepcopy(base["objects"]["rule.technical.map"]["codes"]);codes["A"]=["201"]
            p=propose(base,"technical-editor",{"rule.technical.map":{"codes":codes}})
        else:p=propose(base,"business-editor",{"rule.business.X":{"label":"New"}})
        raw=assemble(base,[p]);t=time.perf_counter()
        new=activate(base,raw,review_receipts(raw,base));invalid=affected(base,raw,old,new)
        activate_seconds=time.perf_counter()-t
        out={};local_counts=Counter()
        t=time.perf_counter()
        for i in scopes:
            r,c,a=execute(new,db,i,snapshot[i][1],invalid);out[i]=r
            local_counts["nodes"]+=len(a["touched"]);local_counts["source_selects"]+=a["sql_calls"]
        local_seconds=time.perf_counter()-t
        full_counts=Counter();full_outputs={}
        t=time.perf_counter()
        for i in range(n):
            r,c,a=execute(new if i in scopes else old,db,i);full_outputs[i]=r
            full_counts["nodes"]+=len(a["touched"]);full_counts["source_selects"]+=a["sql_calls"]
        full_seconds=time.perf_counter()-t
        for i in range(n):
            r=out.get(i,snapshot[i][0])
            assert r["status"]==full_outputs[i]["status"] and r["data"]==full_outputs[i]["data"]
            expected=oracle(i,"A" if shared else "New","201" if shared else "104") if i in scopes else oracle(i)
            verify(r,expected)
        return {"domains":n,"physical_tables":2,"source_rows":n*4,"index_objects":len(old_idx["objects"]),
          "index_edges":len(old_idx["edges"]),"affected_scopes":len(scopes),"unchanged_scopes":n-len(scopes),
          "exact_match":n,"rules_changed":1,"local_work":dict(local_counts),"full_work":dict(full_counts),
          "baseline_seconds":baseline_seconds,"index_full_build_both_seconds":index_build_seconds,
          "impact_seconds":impact_seconds,"activate_rule_and_impact_seconds":activate_seconds,
          "derived_local_seconds":local_seconds,"derived_full_seconds":full_seconds,
          "sample_scope":target,"sample_new":out[target]["data"]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--domains",type=int,default=3000);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    if a.domains<1:p.error("positive domains required")
    out={}
    for key,shared in (("local",False),("shared",True)):
        out[key]=run(a.domains,shared)
        print(key,canonical({k:v for k,v in out[key].items() if k!="sample_new"}),flush=True)
    a.out.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
