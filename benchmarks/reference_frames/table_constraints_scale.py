"""Physical schema → actual BitmapGraph table constraints. Synthetic, stdlib."""
import json
import statistics
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"prototype"))
from graph_query import Graph
from schema_scale import make_db, catalog

def sym(x): return {"symbol":x}
def AND(*xs): return {"op":"and","args":list(xs)}
def OR(*xs): return {"op":"or","args":list(xs)}
def NOT(x): return {"op":"not","arg":x}

def median_ms(fn):
    ts=[]
    for _ in range(20):
        t=time.perf_counter();fn();ts.append((time.perf_counter()-t)*1000)
    return round(statistics.median(ts),5)

def run(domains):
    db=make_db(domains)
    fields,_=catalog(db,domains)
    db.close()
    objects,edges,tags={},{},{}
    edges=[]
    for d,role,table,physical,semantic in fields:
        t="table."+table
        f="field."+table+"."+physical
        objects[t]={"kind":"table","physical":table,"alias":table}
        objects[f]={"kind":"field","physical":physical,"symbols":[semantic]}
        edges.append({"from":f,"relation":"belongs_to","to":t})
        tags.setdefault(t,set()).update((physical,semantic))
    t=time.perf_counter()
    graph=Graph({"release":"schema-fixture","objects":objects,"edges":edges})
    idx=graph.bitmap
    built=time.perf_counter()-t
    scope=tuple(sorted(tags))
    all_mask=idx.mask(scope)
    cases=[
        ("amount",sym("amount"),lambda s:"amount" in s),
        ("amount_AND_tax",AND(sym("amount"),sym("tax")),lambda s:"amount" in s and "tax" in s),
        ("amount_AND_opened",AND(sym("amount"),sym("opened_month")),lambda s:"amount" in s and "opened_month" in s),
        ("amount_AND_NOT_tax",AND(sym("amount"),NOT(sym("tax"))),lambda s:"amount" in s and "tax" not in s),
        ("amount_OR_region",OR(sym("amount"),sym("region")),lambda s:"amount" in s or "region" in s),
        ("amount_AND_region",AND(sym("amount"),sym("region")),lambda s:"amount" in s and "region" in s),
        ("amount_AND_(tax_OR_opened)",AND(sym("amount"),OR(sym("tax"),sym("opened_month"))),lambda s:"amount" in s and ("tax" in s or "opened_month" in s)),
    ]
    results=[]
    for name,expr,pred in cases:
        def scan(): return tuple(k for k in scope if pred(tags[k]))
        def mask(): return idx.table_mask(expr,all_mask)
        def decoded(): return idx.decode(mask())
        expected=scan()
        got=decoded()
        assert got==expected,(name,len(got),len(expected))
        results.append(dict(expression=name,candidates=len(got),
            mask_ms=median_ms(mask),mask_and_decode_ms=median_ms(decoded),scan_ms=median_ms(scan)))
    one=tuple(k for k in scope if k.startswith("table.d00000_"))
    assert idx.table_candidates(AND(sym("amount"),sym("tax")),one)==("table.d00000_line",)
    return dict(tables=len(scope),fields=len(fields),graph_and_index_build_seconds=round(built,4),
                exact_checks=len(cases)+1,results=results)

if __name__=="__main__":
    for d in (10,100,1000,3000):
        print(json.dumps(run(d)),flush=True)

