"""Post-hoc derivative test on public GeoQuery; NOT part of the blind score.

Use the observed Washington city/state collision to test a later knowledge
publication while preserving the original training snapshot and host.
"""
import copy
import json
from pathlib import Path
import tempfile
import argparse
from geoquery_eval import (connect,make_catalog,register,guarded_sql,RELATIONS)
from unified_host import RuntimeRegistry,Publications,UnifiedHost

def run(questions,db_path):
    entries=json.loads(Path(questions).read_text(encoding="utf-8"))
    db=connect(db_path)
    catalog,domains,_=make_catalog(entries,db)
    # Independent SQL references to the public schema, not supplied to the predictor.
    city,_=guarded_sql(db,"SELECT population FROM city WHERE city_name = ?",["washington"])
    state,_=guarded_sql(db,"SELECT population FROM state WHERE state_name = ?",["washington"])
    alaska,_=guarded_sql(db,"SELECT population FROM state WHERE state_name = ?",["alaska"])
    assert city!=state and city and state
    with tempfile.TemporaryDirectory() as directory:
        f=Path(directory);p=f/"published";p.mkdir()
        knowledge=f/"knowledge.json"; publication=p/"scene.json"
        m={"scene_id":"geography","aliases":["geography"],"capability":"geo.template",
           "catalog":"knowledge.json","release":catalog["release"],"guide":"guide.geo.main","context":{}}
        knowledge.write_text(json.dumps(catalog),encoding="utf-8")
        publication.write_text(json.dumps(m),encoding="utf-8")
        runtime=RuntimeRegistry();register(runtime,db,domains)
        pubs=Publications(p,f,runtime)
        host=UnifiedHost(runtime,pubs,{"reader":frozenset({"geo.template"})})
        def call(qid,q,actor="reader"):
            return host.dispatch(qid,actor,"geography",{"question":q})
        before=call("1","what is the population of washington")
        explicit_city_before=call("2","how big is the city of washington")
        old_snapshot=pubs.active["geography"][1]
        assert before["status"]=="CONFIRMED" and before["rows"]==city
        assert explicit_city_before["rows"]==city
        # A newly registered domain rule from the schema; this is a targeted change
        # after seeing a diagnostic failure and is never counted in the blind test.
        revised=copy.deepcopy(catalog)
        revised["release"]="geoquery-diagnostic-state-added"
        id_="template.geo.diagnostic.state_population"
        assert id_ not in revised["objects"]
        sql='SELECT population FROM state WHERE state_name = "state_name0"'
        field_key="field.state.population"; filter_key="field.state.state_name"
        assert field_key in revised["objects"] and filter_key in revised["objects"]
        revised["objects"][id_]={"kind":"template",
            "aliases":["what is the population of state_name0","what is the population of the state of state_name0"],
            "sql":sql,"variables":[{"name":"state_name0","type":"state_name","example":"alaska","location":"both"}],
            "allowed_reads":[["state","population"],["state","state_name"]]}
        for key in [field_key,filter_key]:
            revised["edges"].append({"from":id_,"relation":"template_field","to":key})
        # No overwrite of previous objects; one new template and two typed edges.
        assert all(revised["objects"][k]==v for k,v in catalog["objects"].items())
        knowledge.write_text(json.dumps(revised),encoding="utf-8")
        # Catalog changes before its scene manifest: prior published version remains active.
        partial=call("3","what is the population of washington")
        assert partial["rows"]==city and pubs.last_error is not None
        m["release"]=revised["release"]
        publication.write_text(json.dumps(m),encoding="utf-8")
        after=call("4","what is the population of washington")
        explicit_state=call("5","what is the population of the state of washington")
        explicit_city=call("6","how big is the city of washington")
        only_state=call("7","what is the population of alaska")
        excluded=call("8","what is the population of washington",actor="unauthorized")
        assert after["status"]=="NEEDS_CLARIFICATION" and "rows" not in after
        assert explicit_state["rows"]==state and explicit_city["rows"]==city
        assert only_state["rows"]==alaska
        assert excluded["status"]=="NOT_AVAILABLE"
        assert id_ not in old_snapshot.objects and id_ in pubs.active["geography"][1].objects
        assert host.audit[0]["knowledge_release"]=="geoquery-train-only"
        assert host.audit[3]["knowledge_release"]==revised["release"]
        out={"posthoc_only":True,"original_objects_preserved":True,"same_host":True,
             "cases":{"old_broad_query":before["status"],"old_explicit_city":explicit_city_before["status"],
                      "partial_publication":partial["status"],"new_broad_query":after["status"],
                      "new_explicit_state":explicit_state["status"],"new_explicit_city":explicit_city["status"],
                      "new_unambiguous_state":only_state["status"],"unauthorized":excluded["status"]},
             "city_rows":city,"state_rows":state,"alaska_rows":alaska,
             "active_release":pubs.active["geography"][1].release,
             "historical_release":old_snapshot.release}
    db.close()
    return out

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--questions",required=True)
    parser.add_argument("--db",required=True)
    args=parser.parse_args()
    print(json.dumps(run(args.questions,args.db),indent=2))
