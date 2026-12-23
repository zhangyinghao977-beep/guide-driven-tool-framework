"""Large exact same-information relation representations; not neural RAG.

Same actual physical schema, identical relation IDs, fixed row orientation,
scope, operations and mutation. Each density is a separate fixture.
"""
import argparse
import gc
import json
import statistics
import sys
import time

import numpy as np
from schema_scale import make_db, catalog

METHODS=("sparse_u32","symbol_bitmap","packed_matrix","dense_u8","dense_f32")
OPS=("and","or","and_not","not")
DENSITIES=(0.001,0.01,0.10,0.50)


def elapsed_ms(t): return (time.perf_counter_ns()-t)/1e6


def pack(ids,n):
    if len(ids)>n//16:
        dense=np.zeros(n,dtype=np.uint8);dense[ids]=1
        return np.packbits(dense,bitorder="little")
    raw=np.zeros((n+7)//8,dtype=np.uint8)
    np.bitwise_or.at(raw,ids//8,np.left_shift(np.uint8(1),(ids%8).astype(np.uint8)))
    return raw


def mask_ids(raw,n):
    return np.flatnonzero(np.unpackbits(raw,bitorder="little",count=n))


def build(rows,n,method):
    if method=="sparse_u32": return [r.copy() for r in rows]
    if method=="symbol_bitmap": return [int.from_bytes(pack(r,n).tobytes(),"little") for r in rows]
    if method=="packed_matrix": return np.stack([pack(r,n) for r in rows])
    arr=np.zeros((len(rows),n),dtype=np.uint8 if method=="dense_u8" else np.float32)
    for i,r in enumerate(rows): arr[i,r]=1
    return arr


def sizes(obj,method):
    if method=="sparse_u32":
        return sum(r.nbytes for r in obj),sys.getsizeof(obj)+sum(sys.getsizeof(r) for r in obj)
    if method=="symbol_bitmap":
        return sum((r.bit_length()+7)//8 for r in obj),sys.getsizeof(obj)+sum(sys.getsizeof(r) for r in obj)
    return obj.nbytes,sys.getsizeof(obj)


def decode_row(obj,method,i,n):
    if method=="sparse_u32":return obj[i]
    if method=="symbol_bitmap":
        return mask_ids(np.frombuffer(obj[i].to_bytes((n+7)//8,"little"),dtype=np.uint8),n)
    if method=="packed_matrix":return mask_ids(obj[i],n)
    return np.flatnonzero(obj[i])


def verify_rows(obj,method,rows,n):
    for i,ref in enumerate(rows):
        assert np.array_equal(decode_row(obj,method,i,n),ref),(method,i)


def scopes_for(n,method):
    # two equally specified reference scopes, full fields and first 10% of
    # physical domains. Scope arrays are common auxiliary inputs.
    ids=[np.arange(n,dtype=np.uint32),np.arange(n//10,dtype=np.uint32)]
    if method=="sparse_u32":return ids
    if method=="symbol_bitmap":return [int.from_bytes(pack(r,n).tobytes(),"little") for r in ids]
    if method=="packed_matrix":return [pack(r,n) for r in ids]
    a=[]
    for r in ids:
        arr=np.zeros(n,dtype=np.bool_);arr[r]=True;a.append(arr)
    return a


def raw_result(obj,method,q,scopes):
    op,a,b,s=q;left=obj[a];right=obj[b];scope=scopes[s]
    if method=="sparse_u32":
        # Both scopes are contiguous prefixes, so preserve sorted order and
        # slice by binary search; no unnecessary global intersection.
        if s:
            left=left[:np.searchsorted(left,len(scope))]
            right=right[:np.searchsorted(right,len(scope))]
        if op=="and": return np.intersect1d(left,right,assume_unique=True)
        if op=="or": return np.union1d(left,right)
        if op=="and_not": return np.setdiff1d(left,right,assume_unique=True)
        return np.setdiff1d(scope,left,assume_unique=True)
    if method in {"symbol_bitmap","packed_matrix"}:
        if op=="and":r=left&right
        elif op=="or":r=left|right
        elif op=="and_not":r=left&~right
        else:r=~left
        return r&scope
    if op=="and":r=np.logical_and(left,right)
    elif op=="or":r=np.logical_or(left,right)
    elif op=="and_not":r=np.logical_and(left,np.logical_not(right))
    else:r=np.logical_not(left)
    return np.logical_and(r,scope)


POPCOUNT=np.array([i.bit_count() for i in range(256)],dtype=np.uint8)

def query_count(obj,method,q,scopes):
    if method!="sparse_u32":return count_result(raw_result(obj,method,q,scopes),method)
    op,a,b,s=q;left=obj[a];right=obj[b];scope=scopes[s]
    if s:
        left=left[:np.searchsorted(left,len(scope))]
        right=right[:np.searchsorted(right,len(scope))]
    if op=="not":return len(scope)-len(left)
    common=np.intersect1d(left,right,assume_unique=True).size
    if op=="and":return common
    if op=="or":return len(left)+len(right)-common
    return len(left)-common

def count_result(raw,method):
    if method=="sparse_u32":return int(raw.size)
    if method=="symbol_bitmap":return raw.bit_count()
    if method=="packed_matrix":return int(POPCOUNT[raw].sum())
    return int(np.count_nonzero(raw))


def ids_result(raw,method,n):
    if method=="sparse_u32":return raw.astype(np.int64)
    if method=="symbol_bitmap":
        return mask_ids(np.frombuffer(raw.to_bytes((n+7)//8,"little"),dtype=np.uint8),n)
    if method=="packed_matrix":return mask_ids(raw,n)
    return np.flatnonzero(raw)


def expected_sets(rows,queries,n):
    scopes=[set(range(n)),set(range(n//10))]
    used={i for _,a,b,_ in queries for i in (a,b)}
    r={i:set(map(int,rows[i])) for i in used} # independent ordinary set oracle
    out=[]
    for op,a,b,s in queries:
        if op=="and":v=r[a]&r[b]
        elif op=="or":v=r[a]|r[b]
        elif op=="and_not":v=r[a]-r[b]
        else:v=scopes[s]-r[a]
        out.append(np.array(sorted(v&scopes[s]),dtype=np.int64))
    return out


def check_queries(obj,method,queries,scopes,expected,n):
    for q,ref in zip(queries,expected):
        raw=raw_result(obj,method,q,scopes)
        assert count_result(raw,method)==ref.size
        assert query_count(obj,method,q,scopes)==ref.size
        assert np.array_equal(ids_result(raw,method,n),ref),(method,q)


def patch(obj,method,updates,n):
    for i,toggles in updates:
        if method=="sparse_u32":
            obj[i]=np.setxor1d(obj[i],toggles,assume_unique=True).astype(np.uint32,copy=False)
        elif method=="symbol_bitmap":obj[i]^=int.from_bytes(pack(toggles,n).tobytes(),"little")
        elif method=="packed_matrix":obj[i]^=pack(toggles,n)
        elif method=="dense_u8":obj[i,toggles]^=1
        else:obj[i,toggles]=1-obj[i,toggles]


def batch_timing(obj,method,queries,scope,expected,n,repeats):
    count_ms=[];ids_ms=[];total=sum(x.size for x in expected)
    for repeat in range(repeats):
        for contract in (("count","ids") if repeat%2==0 else ("ids","count")):
            t=time.perf_counter_ns()
            if contract=="count":
                got=sum(query_count(obj,method,q,scope) for q in queries)
            else:
                got=sum(ids_result(raw_result(obj,method,q,scope),method,n).size for q in queries)
            ms=elapsed_ms(t)
            assert got==total
            (count_ms if contract=="count" else ids_ms).append(ms)
    return statistics.median(count_ms),statistics.median(ids_ms)


def fixture(n,m,density,repeats):
    rng=np.random.default_rng(20261223+round(density*100000))
    k=round(n*density)
    if k<32 or n-k<32: raise ValueError("fixture needs at least 32 present and absent per row")
    rows=[np.sort(rng.choice(n,k,replace=False)).astype(np.uint32) for _ in range(m)]
    # Every density has a fixed cohort of 64 operation/scope requests.
    # Across the representations, the same request IDs and ordering are used.
    seed=np.random.default_rng(711)
    update_rows=sorted(rng.choice(m,8,replace=False))
    queries=[(op,int(update_rows[j]) if j<2 else int(seed.integers(m)),int(seed.integers(m)),s)
             for op in OPS for s in (0,1) for j in range(8)]
    assert len(set(queries))==64
    updates=[];patched=list(rows)
    for i in update_rows:
        existing=rows[i]
        missing=np.setdiff1d(np.arange(n,dtype=np.uint32),existing,assume_unique=True)
        remove=rng.choice(existing,32,replace=False)
        add=rng.choice(missing,32,replace=False)
        toggles=np.sort(np.concatenate([remove,add])).astype(np.uint32)
        updates.append((int(i),toggles))
        patched[i]=np.setxor1d(existing,toggles,assume_unique=True).astype(np.uint32,copy=False)
    assert sum(len(t) for _,t in updates)==512
    expected=expected_sets(rows,queries,n)
    expected_patched=expected_sets(patched,queries,n)
    records={}
    # Separate representation lifetimes: this is not a total-RSS comparison.
    for method in METHODS:
        gc.collect()
        t=time.perf_counter_ns();obj=build(rows,n,method);build_ms=elapsed_ms(t)
        payload,resident=sizes(obj,method)
        verify_rows(obj,method,rows,n)
        scope=scopes_for(n,method)
        check_queries(obj,method,queries,scope,expected,n)
        count_ms,ids_ms=batch_timing(obj,method,queries,scope,expected,n,repeats)
        patch_ms=[]
        # Reversible same-size update: odd repetitions leave the patched state.
        for _ in range(repeats):
            t=time.perf_counter_ns();patch(obj,method,updates,n);patch_ms.append(elapsed_ms(t))
        assert repeats%2==1
        verify_rows(obj,method,patched,n) # all 512 rows, not only touched rows
        check_queries(obj,method,queries,scope,expected_patched,n)
        del obj;gc.collect()
        t=time.perf_counter_ns();rebuilt=build(patched,n,method);rebuild_ms=elapsed_ms(t)
        verify_rows(rebuilt,method,patched,n)
        del rebuilt
        records[method]={"payload_bytes":payload,"reachable_representation_bytes":resident,
                         "build_ms":build_ms,"rebuild_patched_ms":rebuild_ms,
                         "count_batch_median_ms":count_ms,"ids_batch_median_ms":ids_ms,
                         "patch_median_ms":statistics.median(patch_ms),
                         "exact_queries_before":len(queries),"exact_queries_after":len(queries),
                         "all_rows_exact_before_after":m}
    return {"density":density,"memberships_per_concept":k,"total_relations":m*k,
            "concepts":m,"fields":n,"unique_queries":len(queries),"timing_repeats":repeats,
            "changed_concepts":len(update_rows),"added_relations":256,"removed_relations":256,
            "queries_with_changed_results":sum(not np.array_equal(x,y) for x,y in zip(expected,expected_patched)),
            "methods":records}


def run(domains,concepts,repeats):
    db=make_db(domains)
    try:fields,joins=catalog(db,domains)
    finally:db.close()
    n=len(fields);assert n==domains*18
    # Real physical field identities; synthetic additional concepts relate to
    # these IDs at controlled densities, not inferred enterprise semantics.
    assert len({(f[2],f[3]) for f in fields})==n
    return {"tables":domains*3,"fields":n,"fk_edges":len(joins),
            "numpy_version":np.__version__,"fixtures":[fixture(n,concepts,d,repeats) for d in DENSITIES]}


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--domains",type=int,default=3000)
    p.add_argument("--concepts",type=int,default=512);p.add_argument("--repeats",type=int,default=5)
    a=p.parse_args();assert a.repeats>0 and a.repeats%2==1 and a.concepts>=8
    print(json.dumps(run(a.domains,a.concepts,a.repeats),indent=2))
