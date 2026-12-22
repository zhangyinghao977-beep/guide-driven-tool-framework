"""Space accounting for the exact prior benchmark fixtures.
Run each arm in a fresh Linux process; no generation model included.
"""
import argparse
from collections.abc import Mapping
import gc
import json
from pathlib import Path
import statistics
import sys
import time
import types

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"prototype"))
from fair_retrieval import base_source,snapshot
from bm25_scale import BM25,doc,query_text
from schema_scale import make_db,catalog,invert

def mem():
    out={}
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(("VmRSS:","VmHWM:")):
            k,v=line.split(":",1)
            out[k+"_bytes"]=int(v.split()[0])*1024
    return out

def deep_size(x,seen=None):
    if seen is None: seen=set()
    if id(x) in seen: return 0
    seen.add(id(x))
    size=sys.getsizeof(x)
    if isinstance(x,types.MappingProxyType):
        return size+sum(deep_size(v,seen) for v in gc.get_referents(x))
    if isinstance(x,dict):
        return size+sum(deep_size(k,seen)+deep_size(v,seen) for k,v in x.items())
    if isinstance(x,(tuple,list,set,frozenset)):
        return size+sum(deep_size(v,seen) for v in x)
    return size

def fixture(scale):
    if scale=="fair63":
        raw,domains=base_source()
        g=snapshot(raw,False)
        fields=tuple(k for k,v in g.objects.items() if v["kind"]=="field")
        docs=[]
        for f in fields:
            node=g.node(f);table=g.node(g.one(f,"belongs_to"))
            docs.append("Physical table "+table["physical"]+". Field "+node["physical"]+
                        ". Meanings: "+"; ".join(node["symbols"])+". Registered aliases: "+"; ".join(node["aliases"])+".")
        scopes=tuple(frozenset(i for i,f in enumerate(fields) if g.one(f,"belongs_to") in ts) for ts in domains)
        return g,fields,docs,scopes,"net amount"
    db=make_db(3000)
    fields,_=catalog(db,3000)
    db.close()
    docs=[doc(f) for f in fields]
    scopes=tuple(frozenset(range(i,i+18)) for i in range(0,len(fields),18))
    return None,fields,docs,scopes,query_text(0,"line","amount")

def run(scale,arm,model,ann):
    start=mem()
    g,fields,docs,scopes,q=fixture(scale)
    baseline=mem()
    common_doc_bytes=sum(len(x.encode("utf-8")) for x in docs)
    scope_bytes=deep_size(scopes)
    extra={}
    t=time.perf_counter()
    if arm=="symbol":
        ix=g.bitmap if g is not None else invert(fields)
        # Small fixture: the complete actual BitmapGraph incl table relations;
        # large fixture: actual scope/role/meaning set-postings from schema_scale.
        after=mem()
        heap=deep_size(ix.__dict__ if g is not None else ix)
        extra.update(index_reachable_python_bytes=heap,index_type="bitmap_graph" if g is not None else "set_postings")
        if g is not None:
            extra["alias_postings_payload_bytes"]=sum((v.bit_length()+7)//8 for k,v in ix.postings.items() if k[:2]==("alias","field"))
            mask=ix.mask(fields[i] for i in scopes[0])
            assert ix.postings["alias","field",q]&mask
        else:
            assert len(ix["scope",0]&ix["role","line"]&ix["meaning","amount"])==1
    elif arm=="bm25":
        ix=BM25(docs)
        after=mem()
        extra["index_reachable_python_bytes"]=deep_size(ix.__dict__)
        extra["index_type"]="bm25_postings_plus_scoped_weights"
        assert ix.search(q,scopes[0])
    else:
        import numpy as np
        from vector_scale import Encoder
        enc=Encoder(model)
        engine=mem()
        # Real corpus encoding, batch-wise into the same density/type as vector_scale.
        mat=np.empty((len(docs),384),dtype=np.float32)
        for i in range(0,len(docs),128):
            mat[i:i+128]=enc.encode(docs[i:i+128])
        after=mem()
        qv=enc.encode([q])[0]
        _=mat[np.array(sorted(scopes[0]))]@qv
        extra.update(model_runtime_after_load=engine,
                     model_files_bytes=sum((model/f).stat().st_size for f in ("model.onnx","tokenizer.json")),
                     model_weight_bytes=(model/"model.onnx").stat().st_size,
                     tokenizer_bytes=(model/"tokenizer.json").stat().st_size,
                     dense_vector_payload_bytes=mat.nbytes,dense_array_object_bytes=sys.getsizeof(mat),
                     after_query=mem())
        if ann:
            import faiss
            faiss.omp_set_num_threads(4)
            v=faiss.IndexHNSWFlat(384,16,faiss.METRIC_INNER_PRODUCT)
            v.hnsw.efConstruction=40
            v.hnsw.efSearch=64
            v.add(mat)
            extra["after_hnsw_also_retained"]=mem()
            # FAISS serialization includes its own copy of vectors and topology.
            extra["hnsw_serialized_bytes"]=faiss.serialize_index(v).nbytes
    return dict(scale=scale,arm=arm,fields=len(fields),common_doc_utf8_bytes=common_doc_bytes,
                common_scope_reachable_bytes=scope_bytes,process_start=start,
                after_common_fixture=baseline,after_index=after,wall_seconds=round(time.perf_counter()-t,4),
                **extra)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--scale",choices=["fair63","schema54000"],required=True)
    p.add_argument("--arm",choices=["symbol","bm25","dense"],required=True)
    p.add_argument("--model",type=Path)
    p.add_argument("--ann",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.scale,a.arm,a.model,a.ann)))

