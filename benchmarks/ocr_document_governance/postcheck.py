"""Independent deterministic negative controls and result-file consistency checks."""
from pathlib import Path
from dataclasses import replace
import argparse,collections,hashlib,json
from document_scale_v2 import generate,structural,exact,sym_build,verify,contains_phrase,N
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--result-dir',type=Path,required=True)
    parser.add_argument('--require-all',action='store_true')
    a=parser.parse_args()
    routes,cases,coverage=generate()
    keys={d:sym_build(rs) for d,rs in routes.items()}
    assert len(cases)==N
    # Strong separate-source correction signal. Deliberately incorrect labels were indistinguishable
    # before evidence appears. Now all are flagged; do not silently overwrite registered global routes.
    alerted=0
    for c in cases:
        if c.cohort!="silent_wrong_kb":continue
        assert structural(c,routes) is None
        hits=exact(c,keys);assert len(hits)==1 and hits[0]!=c.truth
        assert verify(c,hits,hits[0])==("ROUTE",hits[0])
        new=replace(c,evidence=c.truth)
        assert verify(new,hits,hits[0])==("REVIEW_EVIDENCE_MISMATCH",None)
        alerted+=1
    assert alerted==800
    # Token boundary controls, one per known cohort not sample denominator.
    probe=next(c for c in cases if c.cohort=="exact_verified")
    assert structural(probe,routes) is None
    assert structural(replace(probe,lines=probe.lines+("void_marker not a registered cancellation",)),routes) is None
    assert structural(replace(probe,lines=probe.lines+("void_mark",)),routes)=="REJECT_CONFLICT"
    assert not contains_phrase(["route_01_mode_10"],"route_01_mode_1")
    assert contains_phrase(["route_01_mode_1"],"route_01_mode_1")
    assert all(structural(c,routes)=="REVIEW_ANCHOR" for c in cases if c.cohort in ("split_anchor","prefix_anchor"))
    assert all(len(exact(c,keys))==2 for c in cases if c.cohort=="ambiguous_exact")
    assert all(not exact(c,keys) for c in cases if c.cohort.startswith("unknown_wording"))
    files=sorted(a.result_dir.glob("v2_*.json"))
    assert files, "No strategy result files found"
    if a.require_all:
        assert {p.stem for p in files}=={"v2_symbol","v2_tfidf","v2_hybrid_tfidf","v2_dense","v2_hybrid_dense"}
    for p in files:
        r=json.loads(p.read_text("utf8"))
        assert r["counts"]=={"catalogue":2880,"documents":12000,"unique_documents":12000}
        assert sum(c["n"] for c in r["metrics"].values())==N
        assert r["maintenance"]["all_index_entries_equivalent"]
        for k,x in r["metrics"].items():
            assert sum(v for k,v in x.items() if k.startswith("status:"))==x["n"]
            if k!="silent_wrong_kb":assert x.get("silent_wrong_route",0)==0
    out={"external_evidence_replays":alerted,"confirmed_conflict":alerted,"new_business_routes":0,
         "token_boundary_probes":4,"ambiguous_controls":800,"anchor_controls":1600,"unknown_exact_overlap":0,
         "source_manifest_hash":hashlib.sha256(json.dumps([vars(c) for c in cases],sort_keys=True).encode()).hexdigest(),
         "note":"same 800 case replays are not a new independent denominator; external evidence is a simulated source"}
    (a.result_dir/"postcheck.json").write_text(json.dumps(out,indent=2),encoding="utf8");print(out)
if __name__=="__main__":main()
