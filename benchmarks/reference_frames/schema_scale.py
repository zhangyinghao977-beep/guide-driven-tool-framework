"""Scale physical SQLite schema, not row count. Synthetic data/registered semantics.
Run: python benchmarks/reference_frames/schema_scale.py --domains 10 100 1000 3000
"""
import argparse
import collections
import json
import random
import sqlite3
import statistics
import time

# Identical field meanings deliberately repeat in independent business domains.
FIELDS = {
    "order": {"id": "id", "customer_id": "customer_fk", "opened": "opened_month",
              "posted": "posted_month", "status": "order_status", "gross": "amount"},
    "line": {"id": "id", "order_id": "order_fk", "net": "amount", "tax": "tax",
             "sku": "sku", "status": "line_status"},
    "customer": {"id": "id", "region": "region", "name": "name", "status": "customer_status",
                 "tier": "tier", "external_id": "external_id"},
}
def names(d):
    return {role: f"d{d:05d}_{role}" for role in FIELDS}

def make_db(domains):
    db = sqlite3.connect(":memory:", cached_statements=128)
    db.execute("pragma foreign_keys=on")
    for d in range(domains):
        t = names(d)
        o,l,c = t["order"],t["line"],t["customer"]
        db.execute(f"create table {c}(id integer primary key, region int not null, name text, status text, tier int, external_id text)")
        db.execute(f"create table {o}(id integer primary key, customer_id int references {c}(id), opened int not null, posted int, status text, gross int)")
        db.execute(f"create table {l}(id integer primary key, order_id int references {o}(id), net int, tax int, sku text, status text)")
        db.executemany(f"insert into {c} values(?,?,?,?,?,?)",
                       [(i,i%2,f"c{i}","active",i%3,f"e{i}") for i in range(5)])
        db.executemany(f"insert into {o} values(?,?,?,?,?,?)",
                       [(i,i%5,i%12,None if i%7==0 else (i+1)%12,
                         "cancelled" if i%4==0 else "active", 100+i)
                        for i in range(1,21)])
        db.executemany(f"insert into {l} values(?,?,?,?,?,?)",
                       [(2*i+j,i, d%101+i+j, j, f"s{j}","active")
                        for i in range(1,21) for j in range(2)])
    db.commit()
    db.execute("pragma query_only=on")
    return db

def catalog(db, domains):
    fields = []
    joins = {}
    actual = {x[0] for x in db.execute("select name from sqlite_schema where type='table'")}
    assert len(actual)==3*domains
    for d in range(domains):
        t=names(d)
        for role,table in t.items():
            assert table in actual
            cols={r[1] for r in db.execute(f"pragma table_info({table})")}
            assert cols == set(FIELDS[role])
            for physical,semantic in FIELDS[role].items():
                fields.append((d,role,table,physical,semantic))
        for child,parent,col in (("line","order","order_id"),("order","customer","customer_id")):
            rows=db.execute(f"pragma foreign_key_list({t[child]})").fetchall()
            assert any(r[2]==t[parent] and r[3]==col and r[4]=="id" for r in rows)
            joins[t[child]]=(t[parent],col,"id")
    return tuple(fields), joins

def invert(fields):
    idx=collections.defaultdict(set)
    for i,(d,role,table,physical,semantic) in enumerate(fields):
        for key in (("scope",d),("role",role),("meaning",semantic),("table",table)):
            idx[key].add(i)
    return {k:frozenset(v) for k,v in idx.items()}

def selectors(frame):
    return (("line","amount"), ("order",frame + "_month"),
            ("order","order_status"), ("customer","region"))

def linear(fields,d,frame):
    wanted=set(selectors(frame))
    found=collections.defaultdict(list)
    # One pass, not four separate scans.
    for i,(scope,role,table,physical,semantic) in enumerate(fields):
        if scope==d and (role,semantic) in wanted:
            found[role,semantic].append(i)
    return tuple(found[k][0] if len(found[k])==1 else None for k in selectors(frame))

def indexed(idx,d,frame):
    scope=idx.get(("scope",d),frozenset())
    hits=[scope & idx.get(("role",role),frozenset()) &
          idx.get(("meaning",meaning),frozenset()) for role,meaning in selectors(frame)]
    return tuple(next(iter(h)) if len(h)==1 else None for h in hits)

def compile_execute(db, fields, joins, selected, m, region):
    if any(i is None for i in selected):
        return None
    amount,date,status,reg=(fields[i] for i in selected)
    l,o,c=amount[2],date[2],reg[2]
    assert status[2]==o and joins[l][0]==o and joins[o][0]==c
    # Scope/field identities resolved from registered graph; physical FKs validated at ingestion.
    sql=(f"select coalesce(sum(l.{amount[3]}),0) from {l} l "
         f"join {o} o on l.{joins[l][1]}=o.{joins[l][2]} "
         f"join {c} c on o.{joins[o][1]}=c.{joins[o][2]} "
         f"where o.{date[3]}=? and o.{status[3]}='active' and c.{reg[3]}=?")
    return db.execute(sql,(m,region)).fetchone()[0]

def oracle(d,frame,m,region):
    total=0
    for i in range(1,21):
        date=i%12 if frame=="opened" else (None if i%7==0 else (i+1)%12)
        if date==m and i%4!=0 and (i%5)%2==region:
            total+=2*(d%101+i)+1
    return total

def ms_stats(xs):
    xs=sorted(xs)
    return [round(statistics.median(xs)*1000,5),round(xs[int(.95*(len(xs)-1))]*1000,5)]

def run(domains,queries):
    t=time.perf_counter()
    db=make_db(domains)
    ddl_s=time.perf_counter()-t
    t=time.perf_counter()
    fields,joins=catalog(db,domains)
    register_s=time.perf_counter()-t
    t=time.perf_counter()
    idx=invert(fields)
    index_s=time.perf_counter()-t
    rng=random.Random(42)
    requests=[(rng.randrange(domains),rng.choice(("opened","posted")),rng.randrange(12),rng.randrange(2))
              for _ in range(queries)]
    # Verify both reference systems via same graph without modifying registrations.
    for d in (0,domains-1):
        for frame in ("opened","posted"):
            for m in range(12):
                ids=indexed(idx,d,frame)
                assert ids==linear(fields,d,frame)
                assert compile_execute(db,fields,joins,ids,m,0)==oracle(d,frame,m,0)
    assert indexed(idx,domains,"opened")== (None,None,None,None)
    # Line and header amount intentionally coexist; unscoped lookup is ambiguous.
    assert len(idx["meaning","amount"])==2*domains
    # Query times with actual prepared SQL, interleaved order to reduce caching bias.
    timings={mode:{"resolve":[],"end_to_end":[]} for mode in ("scan","index")}
    nonzero=0
    for i,(d,frame,m,region) in enumerate(requests):
        expected=oracle(d,frame,m,region)
        nonzero+=bool(expected)
        found={}
        for mode in (("scan","index") if i%2==0 else ("index","scan")):
            start=time.perf_counter()
            ids=linear(fields,d,frame) if mode=="scan" else indexed(idx,d,frame)
            mid=time.perf_counter()
            got=compile_execute(db,fields,joins,ids,m,region)
            end=time.perf_counter()
            assert got==expected,(d,frame,m,region,got,expected)
            found[mode]=ids
            timings[mode]["resolve"].append(mid-start)
            timings[mode]["end_to_end"].append(end-start)
        assert found["scan"]==found["index"]
    out=dict(tables=3*domains,fields=len(fields),fk_edges=len(joins),
             index_keys=len(idx),index_memberships=sum(map(len,idx.values())),
             data_rows=domains*65,ddl_insert_seconds=round(ddl_s,4),
             schema_registration_seconds=round(register_s,4),index_construction_seconds=round(index_s,4),
             requests=queries,nonzero=nonzero,exact_answers=queries,extra_frame_checks=48,
             scan_resolve_ms=ms_stats(timings["scan"]["resolve"]),
             index_resolve_ms=ms_stats(timings["index"]["resolve"]),
             scan_end_to_end_ms=ms_stats(timings["scan"]["end_to_end"]),
             index_end_to_end_ms=ms_stats(timings["index"]["end_to_end"]))
    db.close()
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--domains",nargs="+",type=int,default=[10,100,1000,3000])
    p.add_argument("--queries",type=int,default=300)
    a=p.parse_args()
    for d in a.domains:
        print(json.dumps(run(d,a.queries)),flush=True)

