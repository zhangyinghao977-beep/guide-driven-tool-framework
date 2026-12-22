"""Matched-reference, matched-annotation retrieval on real synthetic hetero schemas.
Candidate ranking and authoritative acceptance are deliberately measured separately.
"""
import argparse
from collections import defaultdict, Counter
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import sys
import time
import statistics

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"prototype"))
from graph_query import Graph
from test_heterogeneous_schema import LAYOUTS, register
from bm25_scale import BM25

BASE_ALIASES={
    "line_amount":["net amount","amount"],
    "document_amount":["invoice total","amount"],
    "item_category":["item category"],
    "approval_state":["approval status","status"],
    "quality_state":["quality status","status"],
    "month":["period"],
    "document_fk":["document foreign key"],
    "document_id":["document identifier"],
    "line_id":["line identifier"],
}
PATCH_ALIASES={
    "line_amount":["money charged for each individual item"],
    "month":["time the transaction was booked"],
    "item_category":["kind of product or service"],
    "approval_state":["whether whole document was accepted"],
}
# Ground truth is specified before ranking, never passed to the retrieval arms.
CASES=[
    ("registered","net amount",("line_amount",)),
    ("registered","invoice total",("document_amount",)),
    ("registered","item category",("item_category",)),
    ("registered","approval status",("approval_state",)),
    ("registered","quality status",("quality_state",)),
    ("registered","period",("month",)),
    ("registered","document foreign key",("document_fk",)),
    ("registered","document identifier",("document_id",)),
    ("registered","line identifier",("line_id",)),
    ("ambiguous","amount",("line_amount","document_amount")),
    ("ambiguous","status",("approval_state","quality_state")),
    ("withheld","money charged for each individual item",("line_amount",)),
    ("withheld","time the transaction was booked",("month",)),
    ("withheld","kind of product or service",("item_category",)),
    ("withheld","whether whole document was accepted",("approval_state",)),
    ("negative","employee salary",()),
]

def base_source():
    db=sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    raw={"release":"fair-base","objects":{},"edges":[]}
    domains=[register(db,x,raw) for x in LAYOUTS]
    db.close()
    return raw,domains

def snapshot(raw,patched):
    x=deepcopy(raw)
    x["release"]="fair-patch" if patched else "fair-base"
    for field in x["objects"].values():
        if field["kind"]!="field": continue
        aliases=set()
        for key in field.get("symbols",()):
            aliases.update(BASE_ALIASES.get(key,()))
            if patched: aliases.update(PATCH_ALIASES.get(key,()))
        field["aliases"]=sorted(aliases)
    return Graph(x)

def summarize(groups):
    return {kind:dict(v) for kind,v in groups.items()}

def run(graph,domains,encoder,patched):
    import numpy as np
    fields=tuple(k for k,v in graph.objects.items() if v["kind"]=="field")
    scopes=[frozenset(i for i,f in enumerate(fields) if graph.one(f,"belongs_to") in tables) for tables in domains]
    docs=[]
    for f in fields:
        node=graph.node(f)
        table=graph.node(graph.one(f,"belongs_to"))
        # Shared authoritative information, exposed identically to every arm.
        docs.append("Physical table "+table["physical"]+". Field "+node["physical"]+
                    ". Meanings: "+"; ".join(node["symbols"])+". Registered aliases: "+"; ".join(node["aliases"])+".")
    t=time.perf_counter()
    bm=BM25(docs)
    bm_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter();idx=graph.bitmap; sym_ms=(time.perf_counter()-t)*1000
    arms=["symbol","bm25"]
    if encoder is not None:
        t=time.perf_counter();mat=encoder.encode(docs);dense_ms=(time.perf_counter()-t)*1000
        arms.append("dense")
    else:
        dense_ms=None
    groups={arm:defaultdict(Counter) for arm in arms}
    times={arm:[] for arm in arms}
    q_enc=[]
    registration_errors=0
    raw_signature=[]
    for scope in scopes:
        fscope=idx.mask(fields[i] for i in scope)
        for kind,phrase,expected_meanings in CASES:
            expected={i for i in scope if set(graph.node(fields[i])["symbols"])&set(expected_meanings)}
            # Exact symbolic membership is from the same alias declarations visible
            # in every field document. Unknown and ambiguous remain distinct.
            t=time.perf_counter()
            exact=idx.postings.get(("alias","field",phrase),0)&fscope
            ids=set(idx.decode(exact))
            authority={i for i in scope if fields[i] in ids}
            symbolic=tuple(sorted(authority))
            times["symbol"].append(time.perf_counter()-t)
            expected_authority=expected if kind in ("registered","ambiguous") or (patched and kind=="withheld") else set()
            registration_errors+=authority!=expected_authority
            raw_signature.append((kind,phrase,tuple(sorted(authority))))
            orders={"symbol":symbolic}
            t=time.perf_counter();orders["bm25"]=bm.search(phrase,scope)
            times["bm25"].append(time.perf_counter()-t)
            if encoder is not None:
                t=time.perf_counter();q=encoder.encode([phrase])[0];q_enc.append((time.perf_counter()-t)*1000)
                t=time.perf_counter();c=np.array(sorted(scope),dtype=np.int64)
                sim=mat[c]@q
                orders["dense"]=tuple(int(c[j]) for j in np.argsort(-sim,kind="stable")[:5])
                times["dense"].append(time.perf_counter()-t)
            # Same candidate budget; the symbol method has no intrinsic ranking.
            # Its complete exact set is returned without padding to 5.
            for arm,rank in orders.items():
                rank=rank[:5]
                counts=groups[arm][kind]
                counts["questions"]+=1
                counts["raw_candidates"]+=len(rank)
                counts["first_hit"]+=bool(expected and rank and rank[0] in expected)
                counts["complete_top3"]+=bool(expected and expected<=set(rank[:3]))
                counts["complete_top5"]+=bool(expected and expected<=set(rank))
                counts["unverified_suggestion"]+=bool(not authority and rank)
                # Verify all arms against identical authoritative scope/relations.
                if not authority:
                    status="needs_knowledge"
                elif len(authority)>1:
                    status="needs_clarification"
                elif not authority<=set(rank):
                    status="retrieval_incomplete"
                else:
                    status="verified_candidate"
                counts[status]+=1
                if status=="verified_candidate":
                    counts["wrong_verified"]+=authority!=expected
    assert registration_errors==0
    assert all(c.get("wrong_verified",0)==0 for g in groups.values() for c in g.values())
    return dict(patched=patched,fields=len(fields),domains=len(domains),queries=len(domains)*len(CASES),
                build_ms=dict(symbol=round(sym_ms,4),bm25=round(bm_ms,4),dense=round(dense_ms,4) if dense_ms is not None else None),
                median_retrieval_ms={a:round(statistics.median(v)*1000,5) for a,v in times.items()},
                median_query_embedding_ms=round(statistics.median(q_enc),5) if q_enc else None,
                groups={a:summarize(g) for a,g in groups.items()}),raw_signature

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--model",type=Path)
    a=p.parse_args()
    if a.model:
        from vector_scale import Encoder
        enc=Encoder(a.model)
    else:
        enc=None
    raw,domains=base_source()
    g=snapshot(raw,False);before=deepcopy(g.objects)
    first,sig=run(g,domains,enc,False)
    print(json.dumps(first),flush=True)
    post=snapshot(raw,True)
    second,sig2=run(post,domains,enc,True)
    assert g.objects==before
    assert [x for x in sig if x[0]!="withheld"]==[x for x in sig2 if x[0]!="withheld"]
    print(json.dumps(second),flush=True)

