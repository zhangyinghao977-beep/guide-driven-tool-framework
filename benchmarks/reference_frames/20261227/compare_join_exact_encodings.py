"""Exact Boolean-vector representation versus integer bitmap of identical facts."""
import json,time,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"prototype"))
from test_join_field_sets import POLICY,SCENES,LEGAL
tables={"table.a":("bid","x"),"table.b":("bid","amount","x","y","z","branch","month"),"table.c":("bid","x")}
atoms=[(table,purpose,"field."+table.split(".")[1]+"."+field)
       for table,fields in tables.items() for purpose in ("project","aggregate","filter","join") for field in fields]
positions={atom:i for i,atom in enumerate(atoms)}
U=(1<<len(atoms))-1
def mask(values):
    out=0
    for x in values:out|=1<<positions[x]
    return out
def arr(m):return np.array([bool(m>>i&1) for i in range(len(atoms))],dtype=np.bool_)
base={}
for name,(_,rules) in POLICY.items():
    allow,require,deny=U,0,0
    for r in rules:
        scope=mask(a for a in atoms if a[:2]==(r["table"],r["operation"]))
        if "allow" in r:
            allow&=(U^scope)|mask((r["table"],r["operation"],f) for f in r["allow"])
        require|=mask((r["table"],r["operation"],f) for f in r["require"])
        deny|=mask((r["table"],r["operation"],f) for f in r["deny"])
    base[name]=(allow,require,deny)
vectors={k:tuple(arr(x) for x in v) for k,v in base.items()}
actual={}
for scene,(joins,dim,filter_x) in SCENES.items():
    used=[("table.b","project","field.b."+dim),("table.b","aggregate","field.b.amount"),
          ("table.b","filter","field.b.branch"),("table.b","filter","field.b.month"),("table.b","join","field.b.bid")]
    if filter_x:used.append(("table.b","filter","field.b.x"))
    for j in joins:
        side=POLICY[j][0];used.append(("table."+side,"join","field."+side+".bid"))
    actual[scene]=mask(used)
actual_vec={k:arr(v) for k,v in actual.items()}
def bitcheck(name):
    allow,required,denied=U,0,0
    for j in SCENES[name][0]:
        a,r,d=base[j];allow&=a;required|=r;denied|=d
    possible=allow&~denied&U;m=actual[name]
    return not ((required&~possible)|(m&~possible)|(required&~m))
def veccheck(name):
    allow=np.ones(len(atoms),dtype=np.bool_);required=np.zeros(len(atoms),dtype=np.bool_);denied=np.zeros(len(atoms),dtype=np.bool_)
    for j in SCENES[name][0]:
        a,r,d=vectors[j];allow&=a;required|=r;denied|=d
    feasible=allow&~denied;m=actual_vec[name]
    return not np.any((required&~feasible)|(m&~feasible)|(required&~m))
# Separate logic-only run, repeated 3000 per scene, no claims about SQL latency.
summary={}
for label,fn in (("integer_bitmap",bitcheck),("boolean_vector",veccheck)):
    start=time.perf_counter()
    for i in range(3000):
        for scene in SCENES:
            assert fn(scene)==(scene in LEGAL)
    summary[label]={"seconds":time.perf_counter()-start,"cases_per_scene":3000,"mismatches":0}
print(json.dumps({"atoms":len(atoms),"rule_contracts":len(base),"bitmap_payload_bits":len(atoms)*3*len(base),
                  "dense_boolean_payload_bytes":sum(x.nbytes for v in vectors.values() for x in v),"results":summary}))
