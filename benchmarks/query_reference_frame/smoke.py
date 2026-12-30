"""Fast registered-evidence checks; optional model load is not a full benchmark rerun."""
import argparse, hashlib, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument("--tool-repo",type=pathlib.Path,default=next((d for d in ROOT.parents if (d/"prototype"/"knowledge_graph.py").is_file()),None))
p.add_argument("--model",type=pathlib.Path,help="optional fixed MiniLM model check")
a=p.parse_args()
if a.tool_repo is None:raise SystemExit("Run inside a Tool checkout or use --tool-repo")
sys.dont_write_bytecode=True
for d in ("sql","relation_followup","relation_dimensions","relation_reference_frame"):
 sys.path.insert(0,str(ROOT/d))
import relation_probe as relation
import dimensions
import reference_frame as frame
scopes,literal=relation.catalogue()
graph,objects,edges=relation.graph_authority(scopes,a.tool_repo)
for case in scopes:
 assert relation.query_graph(graph,case)==(case.state,case.truth)
for case in (literal,relation.flip(literal)):
 g,_,_=relation.graph_authority([case],a.tool_repo)
 assert relation.query_graph(g,case)==(case.state,case.truth)
print(f"Graph registered relation: {len(scopes)}/{len(scopes)} + two separate literal controls ({objects} objects/{edges} edges)")
contexts,probe=dimensions.catalog()
for c in contexts:
 dimensions.assert_dimensions(c);dimensions.exact_pair(c)
dimensions.assert_dimensions(probe);dimensions.exact_pair(probe)
print(f"Exact typed pair controls: {len(contexts)} contexts, 7 dimensions/context")
cases=frame.create_cases()
def compare(c,i):
 st,truth=frame.direct_oracle(c,i)
 text=frame.request_text(i)
 parse,slots=frame.parse_request(text,c.authorized,{x.scope for x in c.cards},{(x.condition_key,x.condition_value) for x in c.cards})
 if slots is None:
  assert (parse,set())==(st,truth)
 else:
  got,eligible,_=frame.FrameIndex(c.cards,c.authorized).narrow(slots)
  assert (got,eligible)==(st,truth)
for c in cases:
 compare(c,c.intent)
 if c.prior:compare(c,c.prior)
print(f"Reference-frame exact index: {len(cases)} primary scopes + {sum(c.prior is not None for c in cases)} separate history checks")
if a.model:
 for fn,h in (("model.onnx","afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"),("tokenizer.json","da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0")):
  assert hashlib.sha256((a.model/fn).read_bytes()).hexdigest()==h
 from mini_encoder import Encoder
 import numpy as np
 enc=Encoder(a.model)
 texts=["synthetic field net","synthetic field gross"]
 x=enc.encode(texts);y=enc.encode(texts)
 assert x.shape==(2,384) and np.all(np.isfinite(x)) and np.array_equal(x,y)
 print("Pinned model hashes and identical-batch 2-row encode: OK")
print("SMOKE PASSED (not a rerun of recorded neural scale studies)")
