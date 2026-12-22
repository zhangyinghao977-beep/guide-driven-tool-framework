"""Neural schema retrieval diagnostic: quantized MiniLM, exact cosine, optional FAISS.
Uses same physical database and registered field records as schema_scale.py.
No generation model; measures RAG retrieval stage only.
"""
import argparse, json, random, time, statistics, math, pathlib
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from schema_scale import make_db, catalog, invert, selectors

def ms(xs):
    return round(statistics.median(xs)*1000, 5)

class Encoder:
    def __init__(self, path):
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json")).compile()
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=4
        opt.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opt,providers=["CPUExecutionProvider"])
        self.names={x.name for x in self.s.get_inputs()}
    def encode(self,texts):
        enc=self.tok.encode_batch(texts,padding=None,truncation=None)
        width=max(len(e.ids) for e in enc)
        assert width<=64
        def pad(x):
            return x+[0]*(width-len(x))
        arr={"input_ids":np.array([pad(e.ids) for e in enc],dtype=np.int64),
             "attention_mask":np.array([pad(e.attention_mask) for e in enc],dtype=np.int64),
             "token_type_ids":np.array([pad(e.type_ids) for e in enc],dtype=np.int64)}
        hidden=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
        assert hidden.ndim==3 and hidden.shape[-1]==384
        mask=arr["attention_mask"][:,:,None].astype(np.float32)
        vec=(hidden*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(vec/np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-12),dtype=np.float32)

def doc(field):
    d,role,table,physical,semantic=field
    return f"Business domain D{d:05d}. Table role {role}. Physical table {table}. Field {physical}. Meaning {semantic.replace('_',' ')}."

def query_text(d,role,semantic):
    return f"Business domain D{d:05d}. Table role {role}. Find field with meaning {semantic.replace('_',' ')}."

def top(matrix, q, candidates=None):
    if candidates is None:
        sim=matrix@q
        k=min(5,len(sim))
        j=np.argpartition(-sim,k-1)[:k]
        return j[np.argsort(-sim[j],kind="stable")]
    sim=matrix[candidates]@q
    k=min(5,len(sim))
    j=np.argpartition(-sim,k-1)[:k]
    return candidates[j[np.argsort(-sim[j],kind="stable")]]

def bitplanes(count):
    p=[bytearray((count+7)//8) for _ in range((count-1).bit_length())]
    for i in range(count):
        for k in range(len(p)):
            if (i>>k)&1:
                p[k][i>>3] |= 1<<(i&7)
    return [(int.from_bytes(x,"little")) for x in p]

def address(i,planes,n):
    answer=(1<<n)-1
    for k,p in enumerate(planes):
        answer &= p if (i>>k)&1 else ~p
    return answer

def run(domains, queries, encoder):
    db=make_db(domains)
    fields,_=catalog(db,domains)
    db.close()
    t=time.perf_counter()
    idx=invert(fields)
    symbolic_build=time.perf_counter()-t
    t=time.perf_counter()
    planes=bitplanes(len(fields))
    plane_build=time.perf_counter()-t
    assert 2**len(planes)>=len(fields)
    t=time.perf_counter()
    matrix=np.concatenate([encoder.encode([doc(f) for f in fields[k:k+128]]) for k in range(0,len(fields),128)])
    emb_build=time.perf_counter()-t
    assert matrix.shape==(len(fields),384)
    # Index retrieval includes exact cosine scan and optional ANN with HNSW, both same embeddings.
    ann=None
    ann_build=None
    try:
        import faiss
        faiss.omp_set_num_threads(4)
        t=time.perf_counter()
        ann=faiss.IndexHNSWFlat(384,16,faiss.METRIC_INNER_PRODUCT)
        ann.hnsw.efConstruction=40
        ann.hnsw.efSearch=64
        ann.add(matrix)
        ann_build=time.perf_counter()-t
    except ImportError:
        pass
    print(json.dumps(dict(stage="built",tables=3*domains,fields=len(fields),embedding_seconds=emb_build,
                          vector_bytes=matrix.nbytes,ann_seconds=ann_build)),flush=True)
    rng=random.Random(42)
    all_requests=[]
    for _ in range(queries):
        d=rng.randrange(domains)
        r,s=rng.choice(selectors(rng.choice(("opened","posted"))))
        all_requests.append((d,r,s))
    arms=["symbol","address_given_id","dense_global","dense_scope","dense_scope_role"]
    if ann is not None: arms.append("hnsw_global")
    timings={a:[] for a in arms}
    correct={a:[0,0] for a in arms}
    encode_times=[]
    for d,role,meaning in all_requests:
        t=time.perf_counter()
        exact=idx["scope",d]&idx["role",role]&idx["meaning",meaning]
        timings["symbol"].append(time.perf_counter()-t)
        assert len(exact)==1
        target=next(iter(exact))
        # Independent physical identity assertion (not score-based).
        assert fields[target][0]==d and fields[target][1]==role and fields[target][4]==meaning
        correct["symbol"][0]+=1; correct["symbol"][1]+=1
        t=time.perf_counter()
        result=address(target,planes,len(fields))
        timings["address_given_id"].append(time.perf_counter()-t)
        assert result==(1<<target)
        correct["address_given_id"][0]+=1; correct["address_given_id"][1]+=1
        t=time.perf_counter()
        q=encoder.encode([query_text(d,role,meaning)])[0]
        encode_times.append(time.perf_counter()-t)
        for mode in ("dense_global","dense_scope","dense_scope_role"):
            t=time.perf_counter()
            cand=None if mode=="dense_global" else np.array(sorted(idx["scope",d] if mode=="dense_scope"
                        else idx["scope",d]&idx["role",role]),dtype=np.int64)
            out=top(matrix,q,cand)
            timings[mode].append(time.perf_counter()-t)
            correct[mode][0]+=int(out[0]==target);correct[mode][1]+=int(target in out)
        if ann is not None:
            t=time.perf_counter()
            _,out=ann.search(q.reshape(1,-1),5)
            timings["hnsw_global"].append(time.perf_counter()-t)
            correct["hnsw_global"][0]+=int(out[0,0]==target);correct["hnsw_global"][1]+=int(target in out[0])
    return dict(tables=3*domains,fields=len(fields),queries=queries,
                symbolic_index_seconds=round(symbolic_build,4),dense_embedding_seconds=round(emb_build,4),
                dense_vector_bytes=matrix.nbytes,hnsw_construction_seconds=ann_build,
                query_embedding_median_ms=ms(encode_times),bitplanes=len(planes),
                bitplane_bytes=len(planes)*((len(fields)+7)//8),
                bitplane_build_seconds=round(plane_build,4),
                retrieval_median_ms={a:ms(v) for a,v in timings.items()},
                hits_top1_top5=correct)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--model",required=True,type=pathlib.Path)
    p.add_argument("--domains",nargs="+",type=int,default=[10,100,1000,3000])
    p.add_argument("--queries",type=int,default=150)
    a=p.parse_args()
    t=time.perf_counter()
    enc=Encoder(a.model)
    print(json.dumps(dict(model_load_seconds=time.perf_counter()-t)),flush=True)
    for d in a.domains:
        print(json.dumps(run(d,a.queries,enc)),flush=True)

