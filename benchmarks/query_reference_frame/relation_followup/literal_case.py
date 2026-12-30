"""Literal user case: net unrelated to gross in EVERY registered type/direction, net related to amount.
A separate probe from relation_probe.py's typed-direction distractor control. No additional independent scope count."""
from pathlib import Path
from dataclasses import replace,asdict
import argparse,json,time
import relation_probe as r

def run(model,tool_repo):
    _scopes,s=r.catalogue()
    # The user's literal case excludes even reverse/different typed gross relationships.
    # Preserve equally difficult positive distractors, but move them to independent unrelated fields.
    fixed=[]
    for f in s.facts:
        if f.status=="CONFIRMED" and f.source=="gross": f=replace(f,source="review_state")
        if f.status=="CONFIRMED" and f.target=="gross" and f.relation!=s.relation:f=replace(f,target="reference_code")
        fixed.append(f)
    s=replace(s,facts=tuple(fixed))
    assert not any(f.status=="CONFIRMED" and {f.source,f.target}=={"net","gross"} for f in s.facts)
    alt=r.flip(s)
    arms=("name_similarity","name_relation","descriptions","relation_evidence")
    texts=r.collect([s,alt],arms)
    encoder=r.Dense(model);r.cache={}
    for i in range(0,len(texts),64):
        batch=texts[i:i+64];r.cache.update(zip(batch,encoder.enc(batch)))
    output={}
    for key,scope in [("literal_net_to_amount",s),("flipped_net_to_gross",alt)]:
        result={}
        graph,_,_=r.graph_authority([scope],tool_repo)
        for arm in arms:
            order,scores=r.evaluate(scope,arm)
            result[arm]=[({"fact":asdict(scope.facts[j])} if arm=="relation_evidence" else {"field":scope.fields[1:][j].name})|{"score":round(float(scores[j]),6)} for j in order]
        result["graph"]=r.query_graph(graph,scope)
        output[key]=result
    assert output["literal_net_to_amount"]["graph"]==("CONFIRMED","amount")
    assert output["flipped_net_to_gross"]["graph"]==("CONFIRMED","gross")
    for a in arms[:3]:assert output["literal_net_to_amount"][a]==output["flipped_net_to_gross"][a]
    return output
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--model",type=Path,required=True);p.add_argument("--tool-repo",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    data=run(a.model,a.tool_repo);a.out.write_text(json.dumps(data,indent=2),encoding="utf8");print(json.dumps(data,indent=2))
