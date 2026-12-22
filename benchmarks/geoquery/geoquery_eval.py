"""External GeoQuery diagnostic for the Guide-Driven Tool Framework.

Input: public text2sql-data v4 geography.json and SQLite file.
The predictor uses only query-train + question-train exemplars, public schema and
value domains. Test gold SQL is used separately by the evaluator, never supplied
to the host or predictor. This is registered template reuse, not model training,
general text-to-SQL or an official leaderboard metric.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "prototype"))

from framework import Step
from graph_query import Graph
from unified_host import RuntimeRegistry, Capability, Session, Publications, UnifiedHost

DOMAIN_COLUMNS = {"state_name":("state","state_name"),"river_name":("river","river_name"),
                  "capital":("state","capital"),"city_name":("city","city_name"),
                  "highest_point":("highlow","highest_point"),"country_name":("state","country_name"),
                  "mountain_name":("mountain","mountain_name")}
TOOL_IDS = frozenset({"tool.geo.prepare","tool.geo.inspect","tool.geo.execute"})
RELATIONS = {"template_field":("template","field"),"template_table":("template","table")}
SAFE_FUNCTIONS = {"count","max","min","sum","avg","total","round","abs","lower","upper","length",
                  "coalesce","ifnull","nullif","like","substr","cast","trim"}

def norm(text):
    return " ".join(str(text).strip().lower().rstrip("?").split())

def qi(name):
    return '"' + name.replace('"','""') + '"'

def connect(path):
    db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    db.execute("PRAGMA query_only=ON")
    return db

def variables_of(entry,sentence):
    values = {v["name"]:v["example"] for v in entry["variables"]}
    values.update(sentence["variables"])
    return values

def render_question(entry,sentence):
    vals = variables_of(entry,sentence)
    if not vals:
        return norm(sentence["text"])
    pattern = re.compile(r"\b(?:"+"|".join(map(re.escape,sorted(vals,key=len,reverse=True)))+r")\b")
    return norm(pattern.sub(lambda m:str(vals[m.group()]),sentence["text"]))

def parameterize(sql,variables):
    if not sql.lstrip().upper().startswith("SELECT"):
        raise ValueError("not a select template")
    if not variables:
        return sql,[]
    names = "|".join(map(re.escape,sorted(variables,key=len,reverse=True)))
    quoted = re.compile(r'(["\'])(?:'+names+r')\1|\b(?:'+names+r')\b')
    args = []
    def bind(m):
        token = m.group().strip('"\'')
        if token not in variables:
            raise ValueError("unknown variable")
        args.append(variables[token])
        return "?"
    return quoted.sub(bind,sql),args

def guarded_sql(db,sql,args,allowed=None,explain=False):
    reads=set()
    def authorize(action,a,b,database,source):
        if action in {sqlite3.SQLITE_SELECT,sqlite3.SQLITE_RECURSIVE}:
            return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_READ:
            ref=(a.lower(),(b or "").lower())
            reads.add(ref)
            if allowed is not None and ref not in allowed:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_FUNCTION and (b or a or "").lower() in SAFE_FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    db.set_authorizer(authorize)
    db.set_progress_handler(lambda:1,3_000_000)  # bounded demonstration
    try:
        rows=db.execute(("EXPLAIN QUERY PLAN " if explain else "")+sql,args).fetchall()
        return rows,reads
    finally:
        db.set_authorizer(None)
        db.set_progress_handler(None,0)

def make_catalog(entries,db):
    objects={};edges=[];training_questions=0;accepted_questions=0;rejected_records=0
    tables=db.execute("select name from sqlite_master where type='table' order by name").fetchall()
    for (table,) in tables:
        t=table.lower()
        objects["table."+t]={"kind":"table","physical":table}
        for column in db.execute("PRAGMA table_info("+qi(table)+")"):
            key=f"field.{t}.{column[1].lower()}"
            objects[key]={"kind":"field","physical":column[1],"type":column[2]}
            edges.append({"from":key,"relation":"belongs_to","to":"table."+t})
    domains={}
    for typ,(table,col) in DOMAIN_COLUMNS.items():
        domains[typ]={norm(v) for (v,) in db.execute("SELECT DISTINCT "+qi(col)+" FROM "+qi(table)) if v is not None}
    # Only training questions are used for reference aliases.
    for e in entries:
        if e["query-split"]!="train":
            continue
        train=[s for s in e["sentences"] if s["question-split"]=="train"]
        for s in train:
            for v in e["variables"]:
                if v["type"] in domains and v["name"] in s["variables"]:
                    domains[v["type"]].add(norm(s["variables"][v["name"]]))
    for idx,e in enumerate(entries):
        if e["query-split"]!="train":
            continue
        train=[s for s in e["sentences"] if s["question-split"]=="train"]
        training_questions+=len(train)
        if not train:
            continue
        try:
            values=variables_of(e,train[0])
            statement,args=parameterize(e["sql"][0],values)
            _,reads=guarded_sql(db,statement,args,explain=True)
            if any("table."+t not in objects or (f and "field."+t+"."+f not in objects) for t,f in reads):
                raise ValueError("unknown schema field")
            if not all(v["type"] in domains for v in e["variables"]):
                raise ValueError("unsupported variable domain")
        except (sqlite3.Error,ValueError,KeyError):
            rejected_records+=1
            continue
        id_=f"template.geo.{idx}"
        objects[id_]={"kind":"template","aliases":sorted({norm(s["text"]) for s in train}),
                      "sql":e["sql"][0],"variables":e["variables"],"allowed_reads":[list(x) for x in sorted(reads)]}
        for t,f in sorted(reads):
            edges.append({"from":id_,"relation":"template_field" if f else "template_table",
                          "to":f"field.{t}.{f}" if f else "table."+t})
        accepted_questions+=len(train)
    for name,inputs,outputs in [("prepare",["request"],{"ready":["matches"]}),
          ("inspect",["request","matches"],{"accepted":["plan"],"unknown":[],"ambiguous":[]}),
          ("execute",["request","plan"],{"done":[],"error":[]})]:
        objects["tool.geo."+name]={"kind":"tool","inputs":inputs,"outputs":outputs}
    objects["guide.geo.main"]={"kind":"guide","guide_type":"main","entry":"prepare","includes":[],
        "nodes":{"prepare":{"tool":"tool.geo.prepare","next":{"ready":"inspect"}},
                 "inspect":{"tool":"tool.geo.inspect","next":{"accepted":"execute","unknown":"unknown","ambiguous":"ambiguous"}},
                 "execute":{"tool":"tool.geo.execute","next":{"done":"confirmed","error":"error"}}},
        "terminals":{"confirmed":["CONFIRMED",None],"unknown":["NEEDS_KNOWLEDGE","review"],
                     "ambiguous":["NEEDS_CLARIFICATION","review"],"error":["DISPATCH_ABNORMAL","review"]}}
    return {"release":"geoquery-train-only","objects":objects,"edges":edges},domains, {
        "eligible_train_questions":training_questions,"registered_train_questions":accepted_questions,
        "registered_templates":sum(o["kind"]=="template" for o in objects.values()),
        "unregistered_train_query_records":rejected_records}

class TemplateIndex:
    def __init__(self,graph,domains):
        self.graph=graph
        self.patterns=[]
        for id_,obj in graph.objects.items():
            if obj["kind"]!="template":
                continue
            slots={v["name"]:v for v in obj["variables"]}
            for alias in obj["aliases"]:
                keys=sorted(slots,key=len,reverse=True)
                parts=[]; seen=set(); start=0
                for m in re.finditer(r"\b(?:"+"|".join(map(re.escape,keys))+r")\b",alias) if keys else []:
                    name=m.group()
                    parts.append(re.escape(alias[start:m.start()]))
                    if name in seen:
                        parts.append("(?P="+name+")")
                    else:
                        choices=sorted(domains[slots[name]["type"]],key=lambda x:(-len(x),x))
                        parts.append("(?P<"+name+">"+"|".join(map(re.escape,choices))+")")
                        seen.add(name)
                    start=m.end()
                parts.append(re.escape(alias[start:]))
                self.patterns.append((id_,re.compile("".join(parts)),slots))
    def match(self,question):
        choices={}
        for id_,pattern,slots in self.patterns:
            m=pattern.fullmatch(question)
            if not m: continue
            values={v:s["example"] for v,s in slots.items()}
            values.update(m.groupdict())
            obj=self.graph.node(id_,"template")
            sql,args=parameterize(obj["sql"],values)
            key=(sql,tuple(args))
            choices.setdefault(key,{"template":id_,"args":args,"sql":sql})
        return list(choices.values())

def register(runtime,db,domains):
    indexes={}
    def validate(scene,graph):
        if scene["guide"]!="guide.geo.main":
            raise ValueError("unexpected template guide")
    def session(qid,actor,request,scene,graph):
        index=indexes.setdefault(id(graph),None)
        if index is None:
            index=TemplateIndex(graph,domains)
            indexes[id(graph)]=index
        result={}
        def prepare(c):
            return Step("ready",{"matches":index.match(c["request"]["question"])})
        def inspect(c):
            current=index.match(c["request"]["question"])
            if current!=c["matches"]:
                return Step("unknown")
            if not current:
                return Step("unknown")
            if len(current)>1:
                return Step("ambiguous")
            return Step("accepted",{"plan":current[0]})
        def execute(c):
            plan=c["plan"]
            current=index.match(c["request"]["question"])
            if current!=[plan]:
                return Step("error")
            obj=graph.node(plan["template"],"template")
            try:
                result["rows"],_=guarded_sql(db,plan["sql"],plan["args"],
                          allowed={tuple(x) for x in obj["allowed_reads"]})
                result["template"]=plan["template"]
            except sqlite3.Error:
                return Step("error")
            return Step("done")
        def finish(receipt):
            reply={"question_id":qid,"status":receipt.status,"next_action":receipt.next_action}
            if receipt.status=="CONFIRMED":
                reply.update(result)
            return reply,{"template":result.get("template")}
        return Session(dict(request),{"tool.geo.prepare":prepare,"tool.geo.inspect":inspect,
                                      "tool.geo.execute":execute},finish)
    runtime.register("geo.template",Capability(TOOL_IDS,session,validate,relation_types=RELATIONS))

def run(path,db_path):
    entries=json.loads(Path(path).read_text(encoding="utf-8"))
    db=connect(db_path)
    gold_db=connect(db_path)
    catalog,domains,registration=make_catalog(entries,db)
    print("FROZEN",registration,flush=True)
    predicted=[]
    batches=collections.defaultdict(collections.Counter)
    with tempfile.TemporaryDirectory() as directory:
        folder=Path(directory); published=folder/"published"; published.mkdir()
        (folder/"knowledge.json").write_text(json.dumps(catalog,ensure_ascii=False),encoding="utf-8")
        manifest={"scene_id":"geoquery","aliases":["geography"],"capability":"geo.template",
                  "catalog":"knowledge.json","release":catalog["release"],"guide":"guide.geo.main","context":{}}
        (published/"geo.json").write_text(json.dumps(manifest),encoding="utf-8")
        runtime=RuntimeRegistry();register(runtime,db,domains)
        host=UnifiedHost(runtime,Publications(published,folder,runtime),{"reader":frozenset({"geo.template"})})
        # Prediction pass: do not pass gold SQL, SQL group identity or variable labels.
        for i,e in enumerate(entries):
            for j,s in enumerate(e["sentences"]):
                if s["question-split"]!="test": continue
                q=render_question(e,s)
                reply=host.dispatch(f"{i}:{j}","reader","geography",{"question":q})
                predicted.append((i,j,reply))
    # Separate post-prediction reference pass.
    for i,j,reply in predicted:
        e=entries[i]; s=e["sentences"][j]; b=batches[e["query-split"]]
        b["total"]+=1;b[reply["status"]]+=1
        try:
            sql,args=parameterize(e["sql"][0],variables_of(e,s))
            gold,_=guarded_sql(gold_db,sql,args)
            b["reference_executable"]+=1
        except (sqlite3.Error,ValueError,KeyError):
            b["reference_error"]+=1
            continue
        if reply["status"]=="CONFIRMED":
            b["answered_and_reference_executable"]+=1
            if collections.Counter(map(tuple,reply["rows"]))==collections.Counter(map(tuple,gold)):
                b["result_match"]+=1
            else:
                b["result_mismatch"]+=1
    db.close();gold_db.close()
    total=collections.Counter()
    for b in batches.values():total.update(b)
    return {"registration":registration,"test_by_query_split":dict(batches),"total":dict(total),
            "sha256":{"questions":hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                      "database":hashlib.sha256(Path(db_path).read_bytes()).hexdigest()}}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--questions",required=True)
    parser.add_argument("--db",required=True)
    args=parser.parse_args()
    print(json.dumps(run(args.questions,args.db),indent=2))
