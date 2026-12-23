"""Same public schema, same inputs, distinct candidate-list vs data-query contract.
Actual MiniLM dense retrieval; no model-generated SQL/answer or agent inference.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from geoquery_eval import connect, guarded_sql, qi
from graph_query import Graph

DB_SHA="98955372123cd9a8e761b00c2c67fbf221f1b8699927add538b53154c702dd3c"
MODEL_SHA="afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"
TOKEN_SHA="da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"
# Authored held-out paraphrases: no additional authoritative aliases.
HELD={
    "number of inhabitants":{"city.population","state.population"},
    "surface extent":{"state.area","lake.area"},
    "vertical height above sea level":{"highlow.highest_elevation","highlow.lowest_elevation","mountain.mountain_altitude"},
    "nation identifier":{"city.country_name","lake.country_name","mountain.country_name","river.country_name","state.country_name"},
    "watercourse length":{"river.length"},
    "capital city":{"state.capital"},
}
NEGATIVE=("employee salary","payment due date")
SCOPES=("all","restricted","state_scope")
K=3
EPS=1e-6
NEAR=0.9999 # identity-like dense threshold, not semantic confidence


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Encoder:
    def __init__(self,model,batch_size=1):
        assert sha(model/"model_quantized.onnx")==MODEL_SHA
        assert sha(model/"tokenizer.json")==TOKEN_SHA
        self.tok=Tokenizer.from_file(str(model/"tokenizer.json")).compile()
        opt=ort.SessionOptions();opt.intra_op_num_threads=4;opt.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(model/"model_quantized.onnx"),sess_options=opt,
                                         providers=["CPUExecutionProvider"])
        self.names={v.name for v in self.session.get_inputs()}
        self.batch_size=batch_size
    def encode(self,texts):
        outputs=[]
        for i in range(0,len(texts),self.batch_size):
            batch=texts[i:i+self.batch_size]
            enc=self.tok.encode_batch(batch,padding=None,truncation=None)
            assert max(len(e.ids) for e in enc)<=64
            width=64  # same padding for query and corpus, avoid shape-dependent confound
            def pad(x): return x+[0]*(width-len(x))
            arr={"input_ids":np.array([pad(e.ids) for e in enc],dtype=np.int64),
                 "attention_mask":np.array([pad(e.attention_mask) for e in enc],dtype=np.int64),
                 "token_type_ids":np.array([pad(e.type_ids) for e in enc],dtype=np.int64)}
            hidden=self.session.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
            mask=arr["attention_mask"][:,:,None].astype(np.float32)
            vec=(hidden*mask).sum(axis=1)/mask.sum(axis=1)
            outputs.extend(vec/np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-12))
        return np.asarray(outputs,dtype=np.float32)


def catalog(db):
    records={}
    objects={};edges=[]
    for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        tid="table."+table
        objects[tid]={"kind":"table","physical":table}
        for row in db.execute("PRAGMA table_info("+qi(table)+")"):
            field=row[1];key=table+"."+field
            plain=field.replace("_"," ")
            aliases={plain,table+" "+plain}
            if field.endswith("_name"): aliases.add("name")
            if field=="country_name": aliases.add("country")
            if field=="state_name": aliases.add("state")
            if field.endswith("_elevation") or field=="mountain_altitude": aliases.add("elevation")
            if field=="mountain_altitude": aliases.add("altitude")
            if field=="density": aliases.add("population density")
            records[key]={"table":table,"field":field,"aliases":sorted(aliases)}
            objects[key]={"kind":"field","physical":field,"aliases":sorted(aliases)}
            edges.append({"from":key,"relation":"belongs_to","to":tid})
    return records,Graph({"release":"candidate-intent-v1","objects":objects,"edges":edges})


def scope_ids(records,scope):
    # Separate trusted fixture grant and requested table scope. No hidden
    # candidates are used by either symbol or vector ranking.
    if scope=="all": return set(records)
    if scope=="restricted": return {k for k,v in records.items() if v["table"] in {"city","state"}}
    if scope=="state_scope": return {k for k,v in records.items() if v["table"]=="state"}
    raise ValueError("unknown scope")


def expected_data(ids):
    return "CONFIRMED" if len(ids)==1 else "NEEDS_CLARIFICATION" if ids else "NEEDS_KNOWLEDGE"


def read_count(db,record):
    t,f=record["table"],record["field"]
    rows,_=guarded_sql(db,"SELECT COUNT("+qi(f)+") FROM "+qi(t),[],allowed={(t,f),(t,"")})
    return rows[0][0]


def rank(scores,eligible,*,ties=False):
    ranked=sorted(eligible,key=lambda k:(-scores[k],k))
    if len(ranked)<=K:return set(ranked)
    cutoff=scores[ranked[K-1]]
    return {k for k in ranked if scores[k]>=cutoff-EPS} if ties else set(ranked[:K])


def experiment(db_path,model,batch_size=1):
    assert sha(db_path)==DB_SHA
    db=connect(db_path);gold=connect(db_path)
    try:
        records,graph=catalog(db);keys=sorted(records)
        encoder=Encoder(model,batch_size)
        aliases=sorted({a for v in records.values() for a in v["aliases"]})
        assert not set(aliases)&set(HELD) and not set(aliases)&set(NEGATIVE)
        assert all(targets<=set(keys) for targets in HELD.values())
        questions=[(a,"registered") for a in aliases]+[(a,"withheld") for a in HELD]+[(a,"negative") for a in NEGATIVE]
        # Same catalog input. Conventional document embeddings and alias-level
        # vectors are two explicit vector representations, not different truth.
        docs=["Table "+records[k]["table"]+". Field "+records[k]["field"].replace("_"," ")+
              ". Aliases: "+"; ".join(records[k]["aliases"])+"." for k in keys]
        docmat=encoder.encode(docs)
        aliasmat=encoder.encode(aliases)
        qmat=encoder.encode([p for p,_ in questions])
        alias_index={a:i for i,a in enumerate(aliases)}
        per_field={k:[alias_index[a] for a in records[k]["aliases"]] for k in keys}
        bitmap=graph.bitmap
        # Independent reference for actual data, not the issued count query.
        gold_counts={k:sum(v is not None for v, in gold.execute(
                      "SELECT "+qi(r["field"])+" FROM "+qi(r["table"]))) for k,r in records.items()}
        groups=defaultdict(lambda:defaultdict(Counter))
        examples={}
        for phrase_index,(phrase,kind) in enumerate(questions):
            q=qmat[phrase_index];ds=docmat@q;av=aliasmat@q
            doc_scores=dict(zip(keys,map(float,ds)))
            alias_scores={k:float(max(av[i] for i in per_field[k])) for k in keys}
            for scope in SCOPES:
                eligible=scope_ids(records,scope)
                # Independent direct scan over the declared aliases is the
                # oracle for the registered candidate-list task (not a claim
                # about unregistered meanings or real-world truth).
                expected={k for k,r in records.items() if k in eligible and phrase in r["aliases"]}
                held=set(HELD.get(phrase,set()))&eligible
                symbol=set(bitmap.decode(bitmap.postings.get(("alias","field",phrase),0)&bitmap.mask(eligible)))
                assert symbol==expected
                arms={"symbol":symbol,
                    "doc_top1":set(sorted(eligible,key=lambda k:(-doc_scores[k],k))[:1]),
                    "doc_top3":rank(doc_scores,eligible),
                    "alias_top3":rank(alias_scores,eligible),
                    "alias_top3_with_ties":rank(alias_scores,eligible,ties=True),
                    "alias_full_near_exact":{k for k in eligible if alias_scores[k]>=NEAR}}
                # Explicit hybrid: dense proposals + exact complete registered
                # index. Proposals never silently acquire authority.
                arms["hybrid_complete"]=symbol
                for arm,raw in arms.items():
                    assert raw<=eligible
                    c=groups[arm][kind]
                    c["paired_inputs"]+=1
                    c["raw_candidates"]+=len(raw)
                    c["exact_raw_set"]+=int(raw==expected)
                    c["exact_raw_count"]+=int(len(raw)==len(expected))
                    c["raw_missing_known"]+=int(bool(expected-raw))
                    c["raw_extra_unregistered"]+=int(bool(raw-expected))
                    c["raw_equal_count_wrong_set"]+=int(len(raw)==len(expected) and raw!=expected)
                    if held:
                        proposal=arms["doc_top3"] if arm=="hybrid_complete" else raw
                        c["held_target_cases"]+=1
                        c["held_any_proposed"]+=int(bool(held&proposal))
                        c["held_all_proposed"]+=int(held<=proposal)
                    # Two tasks on exactly the same candidate input. A raw
                    # list count is measured, but not certified by the vector.
                    c["candidate_count_exact"]+=int(len(raw)==len(expected))
                    raw_status=expected_data(raw);truth=expected_data(expected)
                    c["raw_data_status_exact"]+=int(raw_status==truth)
                    if raw_status=="CONFIRMED":
                        key=next(iter(raw))
                        value=read_count(db,records[key])
                        correct=(raw==expected and value==gold_counts[key])
                        c["raw_data_confirmed"]+=1;c["raw_data_correct"]+=int(correct)
                        c["raw_wrong_confirmation"]+=int(not correct)
                    # Same independent complete verifier for every arm.
                    # For truncated candidates, validating each returned
                    # candidate is insufficient to certify completeness.
                    verified=raw&symbol
                    local_status=expected_data(verified)
                    c["local_count_exact"]+=int(len(verified)==len(expected))
                    c["local_false_unique"]+=int(local_status=="CONFIRMED" and truth!="CONFIRMED")
                    if phrase in {"name","population","country","state population","number of inhabitants"}:
                        examples.setdefault(phrase+"|"+scope,{})[arm]={"registered_count":len(expected),"raw_count":len(raw),
                            "raw_status":raw_status,"local_count":len(verified),"local_status":local_status,
                            "verified_status":local_status if verified==symbol else "INCOMPLETE",
                            "verified_data_value":gold_counts[next(iter(verified))] if verified==symbol and len(verified)==1 else None}
                    if verified!=symbol:
                        c["verifier_incomplete"]+=1
                        continue
                    c["verified_count_correct"]+=1
                    status=expected_data(verified)
                    assert status==truth
                    c["verified_"+status.lower()]+=1
                    if status=="CONFIRMED":
                        key=next(iter(verified))
                        assert read_count(db,records[key])==gold_counts[key]
                        c["verified_data_correct"]+=1
        summary={arm:{kind:dict(c) for kind,c in kinds.items()} for arm,kinds in groups.items()}
        return {"schema_fields":len(keys),"alias_strings":len(aliases),"scopes":list(SCOPES),
                "registered_phrases":len(aliases),"held_phrases":len(HELD),"negative_phrases":len(NEGATIVE),
                "paired_inputs":len(questions)*len(SCOPES),"tasks_per_arm":2*len(questions)*len(SCOPES),
                "model":{"weights_sha256":MODEL_SHA,"tokenizer_sha256":TOKEN_SHA,
                         "numpy":np.__version__,"onnxruntime":ort.__version__,"max_padded_tokens":64,"batch_size":batch_size},
                "database_sha256":sha(db_path),"groups":summary,"examples":examples}
    finally:
        gold.close();db.close()


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--db",required=True);p.add_argument("--model",type=Path,required=True);p.add_argument("--batch-size",type=int,choices=(1,32),default=1)
    a=p.parse_args()
    print(json.dumps(experiment(a.db,a.model,a.batch_size),indent=2))
