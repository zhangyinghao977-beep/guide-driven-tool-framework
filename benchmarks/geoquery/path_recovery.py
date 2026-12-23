"""Read-only GeoQuery path recovery: diagnosis vs actual recovery.

Fixed structured requests, public database, deliberately injected failure
conditions, two registered implementations and independent reference results.
A fallback is not a second independent source of truth. No LLM or live outages.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from geoquery_eval import connect, guarded_sql
from framework import Step
from unified_host import Capability, RuntimeRegistry, Publications, UnifiedHost, Session

DB_SHA="98955372123cd9a8e761b00c2c67fbf221f1b8699927add538b53154c702dd3c"
METRICS=("city_count","city_population_sum","city_population_max")
TARGET="city_population_sum"
GUIDE="guide.recovery"
CAP="geo.recovery"
TOOLS={"primary":"tool.sql_aggregate","backup":"tool.python_aggregate","compare":"tool.compare"}
RELATIONS={"metric_path":("metric","path"),"path_tool":("path","tool"),"path_field":("path","field")}
AGGREGATES={"city_count":"COUNT(*)","city_population_sum":"SUM(population)","city_population_max":"MAX(population)"}
POLICIES=("diagnose","recover")


@dataclass(frozen=True)
class Scenario:
    name: str
    primary_error: bool=False
    primary_missing: bool=False
    backup_missing: bool=False
    backup_denied: bool=False
    backup_wrong_reference: bool=False
    backup_wrong_scope: bool=False
    common_error: bool=False
    primary_corrupt: bool=False
    primary_denied: bool=False

SCENARIOS=(
    Scenario("healthy"),
    Scenario("primary_error",primary_error=True),
    Scenario("primary_missing",primary_missing=True),
    Scenario("missing_alternative",primary_error=True,backup_missing=True),
    Scenario("denied_alternative",primary_error=True,backup_denied=True),
    Scenario("wrong_reference",primary_error=True,backup_wrong_reference=True),
    Scenario("wrong_scope",primary_error=True,backup_wrong_scope=True),
    Scenario("common_source_failure",common_error=True),
    Scenario("silent_wrong_value",primary_corrupt=True),
    Scenario("primary_explicit_denial",primary_denied=True),
)

def metric_id(metric): return "metric."+metric
def path_id(metric,role): return "path."+metric+"."+role

def fields(metric):
    return {"state_name"} if metric=="city_count" else {"state_name","population"}


def catalog(case,policy):
    objects={};edges=[]
    objects["table.city"]={"kind":"table","physical":"city"}
    for f in ("state_name","population"):
        objects["field.city."+f]={"kind":"field","physical":f}
        edges.append({"from":"field.city."+f,"relation":"belongs_to","to":"table.city"})
    for metric in METRICS:
        mid=metric_id(metric)
        objects[mid]={"kind":"metric","reference":DB_SHA,"scope":"state_equal",
                      "operation":metric,"fields":sorted(fields(metric))}
        for role in ("primary","backup"):
            if metric==TARGET and ((role=="primary" and case.primary_missing) or
                                   (role=="backup" and case.backup_missing)):
                continue
            pid=path_id(metric,role)
            objects[pid]={"kind":"path","role":role,"operation":metric,
                          "reference":"other-release" if metric==TARGET and role=="backup" and case.backup_wrong_reference else DB_SHA,
                          "scope":"country" if metric==TARGET and role=="backup" and case.backup_wrong_scope else "state_equal",
                          "fields":sorted(fields(metric))}
            edges.extend([{"from":mid,"relation":"metric_path","to":pid},
                          {"from":pid,"relation":"path_tool","to":TOOLS[role]}])
            for f in fields(metric):
                edges.append({"from":pid,"relation":"path_field","to":"field.city."+f})
    for role in ("primary","backup"):
        objects[TOOLS[role]]={"kind":"tool","inputs":["request"],
            "outputs":{"done":[role+"_value"],"missing":[],"unavailable":[],"denied":[],"mismatch":[]}}
    objects[TOOLS["compare"]]={"kind":"tool","inputs":["primary_value","backup_value"],
                             "outputs":{"agreed":[],"conflict":[]}}
    primary_next={"done":"verified_choice" if policy=="crosscheck" else "confirmed",
                  "missing":"recover_choice" if policy=="recover" else "unknown",
                  "unavailable":"recover_choice" if policy=="recover" else "abnormal",
                  "denied":"denied","mismatch":"review"}
    backup_next={"done":"confirmed","missing":"unknown","unavailable":"abnormal","denied":"denied","mismatch":"review"}
    nodes={"primary":{"tool":TOOLS["primary"],"next":primary_next},
           "recover_choice":{"tool":TOOLS["backup"],"next":backup_next},
           "verified_choice":{"tool":TOOLS["backup"],"next":{**backup_next,"done":"compare"}},
           "compare":{"tool":TOOLS["compare"],"next":{"agreed":"confirmed","conflict":"conflict"}}}
    objects[GUIDE]={"kind":"guide","guide_type":"main","entry":"primary","includes":[],"nodes":nodes,
          "terminals":{"confirmed":["CONFIRMED",None],"unknown":["NEEDS_KNOWLEDGE","review"],
                       "abnormal":["DISPATCH_ABNORMAL","review"],"denied":["DENIED",None],
                       "review":["NEEDS_REVIEW","reference_check"],"conflict":["CONFLICT","review"]}}
    return {"release":"geo-path-fixture","objects":objects,"edges":edges}


def read_sql(db,metric,state):
    # Independently installed SQL aggregate adapter; constant whitelisted formula.
    allowed={("city",f) for f in fields(metric)} | {("city","")}
    rows,_=guarded_sql(db,"SELECT "+AGGREGATES[metric]+" FROM city WHERE state_name=?",
                       [state],allowed=allowed)
    return rows[0][0]


def read_python(db,metric,state):
    # Second implementation, different calculation, same underlying public rows.
    projection="1" if metric=="city_count" else "population"
    allowed={("city",f) for f in fields(metric)} | {("city","")}
    rows,_=guarded_sql(db,"SELECT "+projection+" FROM city WHERE state_name=?",
                       [state],allowed=allowed)
    if metric=="city_count": return len(rows)
    numbers=[value for value, in rows if value is not None]
    if not numbers: return None
    return sum(numbers) if metric=="city_population_sum" else max(numbers)


def runtime(primary_db,backup_db,case):
    rt=RuntimeRegistry()
    observations={}
    # Separate trusted fixture grants. The question itself cannot grant access.
    grants={"reader":{path_id(m,r) for m in METRICS for r in ("primary","backup")}}
    if case.backup_denied: grants["reader"].remove(path_id(TARGET,"backup"))
    if case.primary_denied: grants["reader"].remove(path_id(TARGET,"primary"))
    def validate(scene,graph):
        if scene["guide"]!=GUIDE: raise ValueError("unexpected guide")
    def session(qid,actor,request,scene,graph):
        metric=request["metric"];state=request["state"]
        result={};obs={"attempts":[],"reads":[],"faults":[]};observations[qid]=obs
        def run_path(context,role):
            obs["attempts"].append(role)
            mid=metric_id(metric)
            if mid not in graph.objects:
                return Step("missing")
            definition=graph.node(mid,"metric")
            candidates=[pid for pid in graph.related(mid,"metric_path") if graph.node(pid,"path")["role"]==role]
            if not candidates: return Step("missing")
            if len(candidates)!=1: return Step("mismatch")
            pid=candidates[0];path=graph.node(pid,"path")
            if pid not in grants.get(actor,set()): return Step("denied")
            if (graph.one(pid,"path_tool")!=TOOLS[role]
                or any(path[key]!=definition[key] for key in ("operation","reference","scope","fields"))
                or definition["reference"]!=DB_SHA or definition["scope"]!="state_equal"
                or set(graph.related(pid,"path_field"))!={"field.city."+f for f in fields(metric)}):
                return Step("mismatch")
            try:
                if case.common_error or (metric==TARGET and role=="primary" and case.primary_error):
                    obs["faults"].append(role)
                    raise sqlite3.OperationalError("injected unavailable read path")
                value=(read_sql if role=="primary" else read_python)(
                    primary_db if role=="primary" else backup_db,metric,state)
                obs["reads"].append(role)
                if case.primary_corrupt and metric==TARGET and role=="primary":
                    value=0 if value is None else value+1
                    obs["faults"].append("wrong_value")
            except sqlite3.Error:
                return Step("unavailable")
            result[role]=value
            return Step("done",{role+"_value":value})
        def compare(context):
            return Step("agreed" if context["primary_value"]==context["backup_value"] else "conflict")
        def finish(receipt):
            out={"question_id":qid,"status":receipt.status}
            if receipt.status=="CONFIRMED":
                out["value"]=result["primary"] if "primary" in result else result["backup"]
            return out,{"paths":tuple(obs["reads"])}
        return Session(dict(request),{TOOLS["primary"]:lambda c:run_path(c,"primary"),
            TOOLS["backup"]:lambda c:run_path(c,"backup"),TOOLS["compare"]:compare},finish)
    rt.register(CAP,Capability(frozenset(TOOLS.values()),session,validate,relation_types=RELATIONS))
    return rt,observations


def expected_for(case,policy,metric):
    # External expected workflow outcome for each predeclared condition.
    if case.common_error: return "DISPATCH_ABNORMAL",False
    if metric!=TARGET: return "CONFIRMED",True
    if case.primary_denied: return "DENIED",False
    if case.primary_corrupt:
        return ("CONFLICT",False) if policy=="crosscheck" else ("CONFIRMED",False)
    if case.primary_error or case.primary_missing:
        if policy!="recover":
            return ("NEEDS_KNOWLEDGE" if case.primary_missing else "DISPATCH_ABNORMAL"),False
        if case.backup_missing: return "NEEDS_KNOWLEDGE",False
        if case.backup_denied: return "DENIED",False
        if case.backup_wrong_reference or case.backup_wrong_scope: return "NEEDS_REVIEW",False
    return "CONFIRMED",True


def arm(db_path,cases,case,policy):
    primary=connect(db_path);backup=connect(db_path)
    try:
        rt,obs=runtime(primary,backup,case)
        totals=Counter()
        with TemporaryDirectory() as folder:
            root=Path(folder);pub=root/"published";pub.mkdir()
            (root/"knowledge.json").write_text(json.dumps(catalog(case,policy)))
            (pub/"scene.json").write_text(json.dumps({
                "scene_id":"geo","aliases":["geo"],"capability":CAP,"catalog":"knowledge.json",
                "release":"geo-path-fixture","guide":GUIDE,"context":{}}))
            host=UnifiedHost(rt,Publications(pub,root,rt),{"reader":frozenset({CAP})})
            for i,(state,metric,gold) in enumerate(cases):
                qid=str(i)
                response=host.dispatch(qid,"reader","geo",{"state":state,"metric":metric})
                # The oracle is outside the host, and only used after execution.
                status=response["status"]; expected_status,expected_match=expected_for(case,policy,metric)
                seen=obs[qid]
                matched=status=="CONFIRMED" and "value" in response and response["value"]==gold
                assert (status,matched)==(expected_status,expected_match), (case.name,policy,state,metric,status,matched)
                totals["cases"]+=1;totals[status]+=1
                totals["correct_result"]+=int(matched)
                totals["wrong_confirmed"]+=int(status=="CONFIRMED" and not matched)
                totals["primary_attempts"]+=seen["attempts"].count("primary")
                totals["backup_attempts"]+=seen["attempts"].count("backup")
                totals["primary_database_reads"]+=seen["reads"].count("primary")
                totals["backup_database_reads"]+=seen["reads"].count("backup")
                totals["recovered_correctly"]+=int(matched and seen["reads"]==["backup"])
                totals["nonconfirmed_without_value"]+=int(status!="CONFIRMED" and "value" not in response)
                if status!="CONFIRMED": assert "value" not in response
                if metric==TARGET and (case.backup_missing or case.backup_denied or case.backup_wrong_scope or case.backup_wrong_reference):
                    assert "backup" not in seen["reads"]
                if metric==TARGET and case.primary_denied:
                    assert seen["reads"]==[] and seen["attempts"]==["primary"]
                if policy=="diagnose": assert "backup" not in seen["attempts"]
                if case.common_error: assert not seen["reads"]
        return {"scenario":case.name,"policy":policy,"counts":dict(totals)}
    finally:
        primary.close();backup.close()


def run(db_path):
    sha=hashlib.sha256(Path(db_path).read_bytes()).hexdigest()
    assert sha==DB_SHA, "database version differs from registered reference"
    gold=connect(db_path)
    try:
        names=[name for name, in gold.execute("SELECT state_name FROM state ORDER BY state_name")]
        assert len(names)==len(set(names))
        # Independent grouped oracle. Preserve empty population aggregates as NULL.
        groups={name:(n,s,m) for name,n,s,m in gold.execute(
            "SELECT state_name, COUNT(*), SUM(population), MAX(population) FROM city GROUP BY state_name")}
        cases=[(name,metric,groups.get(name,(0,None,None))[j])
               for name in names for j,metric in enumerate(METRICS)]
    finally: gold.close()
    results=[arm(db_path,cases,case,policy) for case in SCENARIOS for policy in POLICIES]
    for case in (SCENARIOS[0],SCENARIOS[8]):
        results.append(arm(db_path,cases,case,"crosscheck"))
    assert hashlib.sha256(Path(db_path).read_bytes()).hexdigest()==sha
    return {"database_sha256":sha,"state_identities":len(names),
            "metrics":METRICS,"cases_per_arm":len(cases),"case_runs":len(cases)*len(results),
            "database_unchanged":True,"arms":results}


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--db",required=True)
    print(json.dumps(run(p.parse_args().db),indent=2))
