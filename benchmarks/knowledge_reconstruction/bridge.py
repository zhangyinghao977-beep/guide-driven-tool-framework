"""One cross-expansion control: layout change vs business rule change.
Use the actual Expansion 3 rule object and Guide, not a second executor.
"""
from pathlib import Path
from contextlib import closing
import argparse,json,sqlite3,sys
from copy import deepcopy
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"governed_invoice"))
from invoice_governance import (catalog,make_graph,check_graph,fixture_db,execute,verify,oracle,
    propose,assemble,activate,review_receipts,affected,canonical)
from reconstruct import graph,restore,project,h,semantic_edges

ID="rule.business.X"
def run():
    base=catalog();g=make_graph(base);check_graph(g)
    r=g.node(ID);b=canonical(r).encode("utf-8")
    layout={"release":"layout-v0","objects":{},"edges":[]}
    nodes=[("root","root",None,"shared",0,b"root"),
           ("asset","item","root","technical",0,b"asset"),
           ("action","current","root","product",1,b"action"),
           (ID,"rule_current","asset",r["owner"],0,b)]
    with closing(sqlite3.connect(":memory:")) as sources, closing(fixture_db(1)) as invoice:
        sources.execute("CREATE TABLE raw(id TEXT PRIMARY KEY,scope INTEGER,body BLOB,sha TEXT)")
        for k,name,parent,role,ordinal,data in nodes:
            source=k+"@0"
            layout["objects"][k]={"kind":"knowledge_node","scope":0,"name":name,"role":role,
                "ordinal":ordinal,"source":source,"source_sha256":h(data)}
            sources.execute("INSERT INTO raw VALUES(?,?,?,?)",(source,0,data,h(data)))
            if parent:layout["edges"].append({"from":k,"relation":"tree_parent","to":parent})
        layout["edges"].extend([{"from":ID,"relation":"uses","to":"asset"},{"from":ID,"relation":"applies","to":"action"}])
        sources.commit()
        original=graph(layout);a,ab,roles=restore(original,sources);assert json.loads(ab[ID])==r
        alternate_tree,_,_=restore(original,sources,"action")
        alternative=graph(project(original,alternate_tree,"layout-action-v1"))
        alt,altbytes,altroles=restore(alternative,sources)
        assert a[ID][0]=="asset" and alt[ID][0]=="action"
        assert ab==altbytes and roles==altroles and semantic_edges(original)==semantic_edges(alternative)
        # Both source addresses resolve to exactly the same authoritative rule.
        assert json.loads(altbytes[ID])==g.node(ID)
        old,cache,_=execute(g,invoice,0);verify(old,oracle(0))
        same,_,_=execute(g,invoice,0,cache,frozenset());verify(same,oracle(0))
        assert old["data"]==same["data"]
        # Only an actual authorized business revision changes its output.
        newraw=assemble(base,[propose(base,"business-editor",{ID:{"label":"New"}})])
        newg=activate(base,newraw,review_receipts(newraw,base))
        impact=affected(base,newraw,g,newg)
        newrule=canonical(newg.node(ID)).encode("utf-8")
        versioned=project(alternative,alt,"layout-rule-v2")
        source=ID+"@1"
        sources.execute("INSERT INTO raw VALUES(?,?,?,?)",(source,0,newrule,h(newrule)));sources.commit()
        versioned["objects"][ID].update(source=source,source_sha256=h(newrule))
        revised=graph(versioned)
        tr,raw,rv=restore(revised,sources)
        assert tr==alt and raw[ID]==newrule and rv==roles
        assert restore(original,sources)[1][ID]==b # history preserved
        result,_,audit=execute(newg,invoice,0,cache,impact);verify(result,oracle(0,"New","104"))
        assert set(audit["touched"])==impact
        return {"layout_only":{"before_parent":a[ID][0],"after_parent":alt[ID][0],"stable_id":ID,
                   "rule_content_sha256":h(b),"business_result_unchanged":True,"semantic_edges_unchanged":True},
                "actual_revision":{"stable_id":ID,"old_sha256":h(b),"new_sha256":h(newrule),
                   "historical_source_retained":True,"impact":sorted(impact),
                   "before_category":old["data"]["lines"][0]["category"],
                   "new_category":result["data"]["lines"][0]["category"],
                   "new_code":result["data"]["lines"][0]["code"],"source_selects":audit["sql_calls"]}}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    result=run();print(json.dumps(result,indent=2));a.out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
