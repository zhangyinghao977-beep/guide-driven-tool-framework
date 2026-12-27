"""Same registered JOIN field-rule cards, exact bitmaps vs MiniLM cosine.
Retrieval comparison is after structured scene selection, not NL-to-SQL.
No LLM calls; hypothetical top-1 decisions are rule-only ablations.
"""
import argparse,collections,copy,json,os,resource,sqlite3,sys,time
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"prototype"))
from test_join_field_sets import POLICY,SCENES,LEGAL,GRANT,catalog,populate,request,expected
from graph_query import Graph,QueryService,client_order

class Encoder:
    def __init__(self,path):
        self.tok=Tokenizer.from_file(str(path/"tokenizer.json")).compile()
        opts=ort.SessionOptions();opts.intra_op_num_threads=4;opts.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.names={x.name for x in self.s.get_inputs()}
    def encode(self,texts):
        enc=self.tok.encode_batch(texts,padding=None,truncation=None)
        width=max(len(e.ids) for e in enc)
        assert width<=192
        def pad(v):return v+[0]*(width-len(v))
        arr={"input_ids":np.array([pad(e.ids) for e in enc],dtype=np.int64),
             "attention_mask":np.array([pad(e.attention_mask) for e in enc],dtype=np.int64),
             "token_type_ids":np.array([pad(e.type_ids) for e in enc],dtype=np.int64)}
        h=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
        mask=arr["attention_mask"][:,:,None].astype(np.float32)
        v=(h*mask).sum(axis=1)/mask.sum(axis=1)
        return np.ascontiguousarray(v/np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-12),dtype=np.float32)

LABELS=list(POLICY)
def card_text(domain,name):
    target,rules=POLICY[name]
    description=[f"operation {r['operation']} on table {r['table']}; permitted fields {','.join(r['allow']) if 'allow' in r else 'all'}; required {','.join(r['require']) or 'none'}; forbidden {','.join(r['deny']) or 'none'}" for r in rules]
    return f"Business domain D{domain:04d}. Registered relationship {name}, B joins {target.upper()}. "+"; ".join(description)+"."
def query_text(domain,name):
    target,_=POLICY[name]
    return f"Business domain D{domain:04d}. Find registered relationship {name}, B joins {target.upper()}."
def proposed_accept(cards,scene):
    # Same field-use semantics as the independent logical oracle.
    # A retrieval-only arm cannot issue SQL; this is a deliberately unbound
    # top-one proposal, NOT a full RAG+LLM agent or a permission decision.
    _,dim,with_filter=SCENES[scene]
    uses={("table.b","project"):{f"field.b.{dim}"},
          ("table.b","aggregate"):{"field.b.amount"},
          ("table.b","filter"):{"field.b.branch","field.b.month"} | ({"field.b.x"} if with_filter else set()),
          ("table.b","join"):{"field.b.bid"},
          ("table.a","join"):{"field.a.bid"},("table.c","join"):{"field.c.bid"}}
    for _,name in cards:
        for r in POLICY[name][1]:
            actual=uses.get((r["table"],r["operation"]),set())
            if "allow" in r and not actual<=set(r["allow"]):return False
            if actual&set(r["deny"]) or not set(r["require"])<=actual:return False
    return True

def main(n,model):
    cards=[(i,name) for i in range(n) for name in LABELS]
    t=time.perf_counter()
    domain_masks=collections.defaultdict(int);relation_masks=collections.defaultdict(int)
    for pos,(d,name) in enumerate(cards):
        domain_masks[d]|=1<<pos;relation_masks[name]|=1<<pos
    bitmap_build=time.perf_counter()-t
    bitmap_bytes=sum(sys.getsizeof(x) for x in domain_masks.values())+sum(sys.getsizeof(x) for x in relation_masks.values())+sys.getsizeof(domain_masks)+sys.getsizeof(relation_masks)
    # One selected registered business request per actual domain; rotate all
    # 13 scenarios. The original physical-scale experiment used 3,000 per scene.
    requests=[(i,list(SCENES)[i%len(SCENES)]) for i in range(n)]
    queries=[];groups=[]
    for d,scene in requests:
        starts=len(queries)
        queries.extend((d,name) for name in SCENES[scene][0])
        groups.append(range(starts,len(queries)))
    t=time.perf_counter();enc=Encoder(model);load_seconds=time.perf_counter()-t
    def encode_batch(items,converter):
        t=time.perf_counter()
        out=[]
        for start in range(0,len(items),128):
            out.append(enc.encode([converter(*x) for x in items[start:start+128]]))
            if start and start%4096==0:print("embedding",start,"of",len(items),flush=True)
        return np.concatenate(out),time.perf_counter()-t
    matrix,doc_seconds=encode_batch(cards,card_text)
    query_mat,query_seconds=encode_batch(queries,query_text)
    print(json.dumps({"phase":"embeddings_done","cards":len(cards),"relation_queries":len(queries),"doc_s":doc_seconds,"query_s":query_seconds}),flush=True)
    symbols=[]
    t=time.perf_counter()
    for d,name in queries:
        mask=domain_masks[d]&relation_masks[name]
        assert mask.bit_count()==1
        symbols.append(mask.bit_length()-1)
    symbol_seconds=time.perf_counter()-t
    assert [cards[i] for i in symbols]==queries
    # Exact cosine over same vectors, no approximate ANN losses.
    global_rank=[]
    t=time.perf_counter()
    for block in range(0,len(queries),64):
        sims=query_mat[block:block+64]@matrix.T
        best=np.argpartition(-sims,4,axis=1)[:,:5]
        vals=np.take_along_axis(sims,best,axis=1)
        ordered=np.take_along_axis(best,np.argsort(-vals,axis=1,kind="stable"),axis=1)
        global_rank.extend(ordered.tolist())
    global_seconds=time.perf_counter()-t
    scoped_rank=[]
    t=time.perf_counter()
    for q,(d,name) in zip(query_mat,queries):
        start=d*len(LABELS);sim=matrix[start:start+len(LABELS)]@q
        scoped_rank.append((np.argsort(-sim,kind="stable")[:5]+start).tolist())
    scoped_seconds=time.perf_counter()-t
    result={"physical_domains":n,"business_requests":len(requests),"rule_queries":len(queries),"rule_cards":len(cards),
            "vector_model":"Xenova/all-MiniLM-L6-v2 quantized ONNX 384d",
            "model_bytes":sum(p.stat().st_size for p in model.iterdir() if p.is_file()),
            "vectors_bytes":matrix.nbytes,"symbol_bitmap_bytes":bitmap_bytes,
            "model_load_s":load_seconds,"doc_embedding_s":doc_seconds,"query_embedding_s":query_seconds,
            "bitmap_build_s":bitmap_build,"symbol_lookup_s":symbol_seconds,
            "cosine_global_search_s":global_seconds,"cosine_scope_search_s":scoped_seconds,
            "retrieval":{}}
    for arm,ranks in (("global",global_rank),("scope",scoped_rank)):
        stats=collections.Counter()
        for idxs,(d,name) in zip(groups,requests):
            truth=name in LEGAL
            perfect1=all(ranks[j][0]==symbols[j] for j in idxs)
            complete5=all(symbols[j] in ranks[j] for j in idxs)
            stats["all_required_top1"]+=perfect1
            stats["all_required_top5"]+=complete5
            proposed=proposed_accept([cards[ranks[j][0]] for j in idxs],name)
            stats["top1_proposal_correct"]+=proposed==truth
            stats["top1_false_allow"]+=proposed and not truth
            stats["top1_false_refuse"]+=not proposed and truth
            stats["verified_hybrid_unresolved"]+=not complete5
            stats["verified_hybrid_correct"]+=complete5
        stats["relation_hit_top1"]=sum(r[0]==i for r,i in zip(ranks,symbols))
        stats["relation_hit_top5"]=sum(i in r for r,i in zip(ranks,symbols))
        result["retrieval"][arm]=dict(stats)
    print(json.dumps({"phase":"retrieval_done",**result},ensure_ascii=False),flush=True)
    # Actual physical SQL control. Both current and older no-field-rule query
    # engines use identical data/scene/permission. The older cardinality idea
    # is applied individually to every registered join in the proposal.
    db=sqlite3.connect(":memory:",cached_statements=0)
    for i in range(n):populate(db,i)
    db.commit();result["physical_tables"]=db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    result["physical_rows"]=sum(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
    db.execute("PRAGMA query_only=ON")
    controls=collections.Counter();dur=collections.Counter()
    for i,scene in requests:
        raw=catalog(i);current=Graph(raw).seal()
        prior=copy.deepcopy(raw)
        for obj in prior["objects"].values():
            if obj["kind"]=="join":obj.pop("field_use_rules",None)
        older=Graph(prior).seal()
        r=request(scene);sc="scenario."+scene
        truth=scene in LEGAL
        t=time.perf_counter()
        svc=QueryService(db,current,{"alice":GRANT},allowed_scenarios={sc})
        reply=svc.query(scene,r,client_order(scene,r,current,sc),"alice",sc)
        dur["field_set_s"]+=time.perf_counter()-t
        assert (reply["status"]=="CONFIRMED")==truth
        if truth:assert reply["rows"]==expected(scene,i)
        controls["field_set_correct"]+=1
        # Prior exact-one mechanism is not a field-use policy. Both physical
        # relationships in this fixture in fact satisfy their cardinality.
        t=time.perf_counter()
        for rel in SCENES[scene][0]:
            target=POLICY[rel][0]
            fault=db.execute(f'SELECT 1 FROM btab_{i:04d} b WHERE b.branch=? AND b.month=? AND (SELECT COUNT(*) FROM {target}tab_{i:04d} x WHERE x.bid=b.bid)<>1 LIMIT 1',("North","2026-01")).fetchone()
            assert fault is None
        svc=QueryService(db,older,{"alice":GRANT},allowed_scenarios={sc})
        reply=svc.query(scene,r,client_order(scene,r,older,sc),"alice",sc)
        dur["pairwise_cardinality_old_query_s"]+=time.perf_counter()-t
        assert reply["status"]=="CONFIRMED"
        controls["pairwise_cardinality_pass"]+=1
        controls["prior_correct"]+=truth
        controls["prior_false_allow"]+=not truth
    db.close()
    result["physical_control"]=dict(controls)
    result["physical_query_seconds"]=dict(dur)
    result["max_process_rss_kib_combined"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps({"phase":"complete",**result},ensure_ascii=False),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--domains",type=int,default=3000);p.add_argument("--model",type=Path,required=True)
    a=p.parse_args();main(a.domains,a.model)
