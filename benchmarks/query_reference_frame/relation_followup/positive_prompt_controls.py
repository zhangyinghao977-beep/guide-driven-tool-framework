"""Positive-only query controls over identical explicit evidence cards.
No new independent cases; holds scope, catalogue, graph and model fixed."""
import argparse,collections,json,time
from pathlib import Path
import numpy as np
import relation_probe as r
def query(s,style):
    src=s.fields[0].name;rel=r.REL_WORD[s.relation]
    if style=="positive_natural":return f"Which target field has a confirmed {rel} from source {src}?"
    if style=="positive_serialized":return f"Source: {src}. Relation: {rel}. Target: which field? Status: confirmed yes; registered relation exists."
    raise ValueError(style)
def main():
    p=argparse.ArgumentParser();p.add_argument("--model",type=Path,required=True);p.add_argument("--tool-repo",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    scopes,example=r.catalogue()
    # Literal net↔gross unrelated control, same as literal_case.py.
    from dataclasses import replace
    literal=replace(example,facts=tuple(replace(f,source="review_state") if (f.status=="CONFIRMED" and f.source=="gross") else replace(f,target="reference_code") if (f.status=="CONFIRMED" and f.target=="gross" and f.relation!=example.relation) else f for f in example.facts))
    styles=("positive_natural","positive_serialized")
    texts=sorted({r.fact_text(s,f) for s in scopes+[literal] for f in s.facts}|{query(s,style) for s in scopes+[literal] for style in styles})
    enc=r.Dense(a.model);cache={};t=time.perf_counter()
    for i in range(0,len(texts),64):
        batch=texts[i:i+64];cache.update(zip(batch,enc.enc(batch)))
    encode_ms=(time.perf_counter()-t)*1000
    graph,_,_=r.graph_authority(scopes+[literal],a.tool_repo);result={}
    for style in styles:
        count=collections.Counter();samples=[];by=collections.defaultdict(collections.Counter)
        t=time.perf_counter()
        for s in scopes+[literal]:
            scores=np.vstack([cache[r.fact_text(s,f)] for f in s.facts])@cache[query(s,style)]
            order=r.rank(scores)
            if s.sid==literal.sid:
                samples=[{"fact":r.dataclasses.asdict(s.facts[i]),"score":round(float(scores[i]),6)} for i in order]
                continue
            valid=[r.validate_candidate(graph,s,s.facts[i]) for i in order]
            m=by[s.cohort];m["n"]+=1
            if s.state=="CONFIRMED":
                count["positive_n"]+=1
                for k in (1,3,5,7):
                    m[f"verified_top{k}"]+=int(any(valid[:k]));count[f"top{k}"]+=int(any(valid[:k]))
            else:
                assert not any(valid);count["safe_no_relation"]+=1
            if not valid[0]:
                top=s.facts[order[0]]
                count["unverified_top1"]+=1
                if top.source!=s.fields[0].name:count["wrong_direction"]+=1
                elif top.relation!=s.relation:count["wrong_type"]+=1
                else:count[top.status.lower()]+=1
        result[style]={"counts":dict(count),"cohorts":{k:dict(v) for k,v in by.items()},"literal_probe":samples,
                       "cached_ranking_validation_ms":(time.perf_counter()-t)*1000}
    out={"n":len(scopes),"note":"Same exact 1200 cases, extra prompt-control arms, not new denominator. No prompt chosen using held-out scores. Same identical model and facts.","unique_texts":len(texts),"batch_encode_ms":encode_ms,"results":result}
    a.out.write_text(json.dumps(out,indent=2),encoding="utf8");print(json.dumps(out,indent=2))
if __name__=="__main__":main()
