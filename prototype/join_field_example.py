"""Synthetic JOIN-field expansion; reuses the installed Query Tool."""
import copy
import sqlite3
from pathlib import Path
from capability_adapters import query_capability
from graph_query import Grant, Graph
from knowledge_catalog import load_catalog

ROOT = Path(__file__).parent
SOURCE = load_catalog(ROOT / "join_field_knowledge.json")
_GRAPH = Graph(SOURCE).seal()
def f(name, table="b"):
    return "field." + table + "." + name

# Read the same registered objects used by the expansion and benchmark.
POLICY = {
    key.split(".", 1)[1]: (_GRAPH.one(_GRAPH.one(key,"join_right"),"belongs_to").split(".",1)[1],
                           copy.deepcopy(obj["field_use_rules"]))
    for key,obj in SOURCE["objects"].items() if obj["kind"]=="join" and "field_use_rules" in obj
}
SCENES = {}
for key,obj in SOURCE["objects"].items():
    if obj["kind"]!="scenario" or key in ("scenario.monthly","scenario.join_combined"):
        continue
    metric = _GRAPH.one(key,"allows_metric")
    dim = _GRAPH.one(key,"allows_dimension").split(".",1)[1]
    SCENES[key.split(".",1)[1]] = (tuple(j.split(".",1)[1] for j in _GRAPH.related(metric,"requires_join")),
                                  dim,"rule.x" in _GRAPH.related(key,"requires_rule"))

GRANT = Grant(frozenset(key for key,obj in SOURCE["objects"].items()
                       if obj["kind"]=="field" and _GRAPH.one(key,"belongs_to") in {"table.a","table.b","table.c"}),
              ("North",),frozenset("metric."+s for s in SCENES),
              frozenset("dimension."+x for x in ("x","y","z")),frozenset())

def catalog(i):
    """One detached synthetic physical coordinate; never mutate the source."""
    raw=copy.deepcopy(SOURCE)
    raw["release"]=f"join-field-{i}"
    for name in "abc":
        raw["objects"]["table."+name]["physical"]=f"{name}tab_{i:04d}"
    return raw

def request(name):
    return {"metric_term":"金额","dimension_term":SCENES[name][1],"month":"2026-01"}

def populate(db,i):
    a,b,c=(f"{n}tab_{i:04d}" for n in "abc")
    for table in (a,c):
        db.execute(f"CREATE TABLE {table}(bid INTEGER PRIMARY KEY,x TEXT)")
        db.executemany(f"INSERT INTO {table} VALUES (?,?)",[(1,"A"),(2,"B"),(3,"C"),(4,"D")])
    db.execute(f"CREATE TABLE {b}(bid INTEGER PRIMARY KEY,amount INTEGER,x TEXT,y TEXT,z TEXT,branch TEXT,month TEXT)")
    db.executemany(f"INSERT INTO {b} VALUES (?,?,?,?,?,?,?)",
        [(1,100+i,"X1","Y","Z","North","2026-01"),(2,200+i,"X2","Y","Z","North","2026-01"),
         (3,9999,"X1","Y","Z","South","2026-01"),(4,9999,"X1","Y","Z","North","2026-02")])

def register(runtime,actor="alice"):
    db=sqlite3.connect(":memory:")
    populate(db,0);db.commit();db.execute("PRAGMA query_only=ON")
    runtime.register("joinfield.query",query_capability(lambda:(db,{actor:GRANT})))
    return db
