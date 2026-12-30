"""Expansion 04: stable tree identity, typed graph, projection, reversible memory.
Uses existing Graph; all source records and patch sequences are synthetic.
"""
from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
import argparse, json, sqlite3, sys, time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"prototype"))
from knowledge_graph import Graph

REL={x:("knowledge_node","knowledge_node") for x in ("tree_parent","uses","applies","xref")}
NAMES=("root","assets","actions","item","current","audit","rule_current","rule_audit","example")
PARENTS={"root":None,"assets":"root","actions":"root","item":"assets","current":"actions","audit":"actions",
         "rule_current":"item","rule_audit":"item","example":"rule_current"}
OWNERS={"root":"shared","assets":"technical","actions":"product","item":"business","current":"product",
        "audit":"product","rule_current":"business","rule_audit":"business","example":"product"}
SEM=(("rule_current","uses","item"),("rule_audit","uses","item"),
     ("rule_current","applies","current"),("rule_audit","applies","audit"),
     ("rule_current","xref","rule_audit"),("rule_audit","xref","rule_current"))
def h(b): return sha256(b).hexdigest()
def kid(i,name): return f"k{i:05d}/{name}"
def body(i,name): return f"Original {i} {name}\r\n明细及用途：原始记录。\n".encode("utf-8")
def fixture(n,start=0):
    objects={};edges=[];tree={};raw=[]
    for i in range(start,start+n):
        pos=defaultdict(int)
        for name in NAMES:
            k=kid(i,name);p=PARENTS[name];parent=kid(i,p) if p else None
            ordinal=pos[parent];pos[parent]+=1
            b=body(i,name);raw.append((k,i,b,h(b)))
            objects[k]={"kind":"knowledge_node","scope":i,"role":OWNERS[name],
                        "name":name,"source":k,"source_sha256":h(b),"ordinal":ordinal}
            tree[k]=(parent,ordinal)
            if parent:edges.append({"from":k,"relation":"tree_parent","to":parent})
        edges.extend({"from":kid(i,a),"relation":r,"to":kid(i,b)} for a,r,b in SEM)
    db=sqlite3.connect(":memory:")
    db.execute("CREATE TABLE raw(id TEXT PRIMARY KEY,scope INTEGER NOT NULL,body BLOB NOT NULL,sha TEXT NOT NULL)")
    db.executemany("INSERT INTO raw VALUES(?,?,?,?)",raw);db.commit()
    return {"release":"tree-v0","objects":objects,"edges":edges},tree,db

def graph(raw):
    return Graph(raw,relation_types=REL,dependency_relations={"uses","applies"}).seal()

def restore(g,db,view="original"):
    """Reconstruct a tree representation plus resolve every immutable source."""
    result={};data={};roles={}
    for k in g.objects:
        n=g.node(k,"knowledge_node");parents=g.related(k,"tree_parent")
        if n["name"]=="root":
            if parents:raise ValueError("ROOT_HAS_PARENT")
            parent=None
        else:
            if len(parents)!=1:raise ValueError("PARENT_NOT_UNIQUE")
            parent=parents[0]
        if view=="action" and n["name"] in ("rule_current","rule_audit"):
            candidates=g.related(k,"applies")
            if len(candidates)!=1:raise ValueError("VIEW_UNRESOLVED")
            parent=candidates[0]
        if parent and g.node(parent)["scope"]!=n["scope"]:raise ValueError("CROSS_SCOPE_PARENT")
        result[k]=(parent,n["ordinal"])
        # The graph is an address/identity structure, not an information oracle.
        r=db.execute("SELECT body,sha FROM raw WHERE id=? AND scope=?",(n["source"],n["scope"])).fetchone()
        if not r:raise ValueError("SOURCE_MISSING")
        if h(r[0])!=r[1] or r[1]!=n["source_sha256"]:raise ValueError("SOURCE_HASH_MISMATCH")
        data[k]=r[0];roles[k]=n["role"]
    if view=="action":
        children=defaultdict(list)
        for k,(p,order) in result.items():
            if p is not None:children[p].append(k)
        for p,ks in children.items():
            for i,k in enumerate(sorted(ks)):result[k]=(p,i)
    validate_tree(g,result)
    return result,data,roles

def validate_tree(g,tree):
    paths={};visiting=set();sibling=set()
    roots=defaultdict(int)
    for k,(parent,_) in tree.items():
        if parent is None:roots[g.node(k)["scope"]]+=1
    if set(roots)!={g.node(k)["scope"] for k in g.objects} or any(v!=1 for v in roots.values()):
        raise ValueError("ROOT_NOT_UNIQUE")
    def visit(k):
        if k in paths:return paths[k]
        if k in visiting:raise ValueError("TREE_CYCLE")
        visiting.add(k)
        p,o=tree[k]
        if p is None:
            if g.node(k)["name"]!="root":raise ValueError("NOT_ROOT")
            path=(k,)
        else:
            path=visit(p)+(k,)
        visiting.remove(k);paths[k]=path;return path
    for k,(p,o) in tree.items():
        if p is not None:
            if (p,o) in sibling:raise ValueError("DUPLICATE_SIBLING_ORDER")
            sibling.add((p,o))
        visit(k)
    return paths

def semantic_edges(g):
    return {(src,rel,dst) for src,edges in g.out.items() for rel,dst in edges if rel!="tree_parent"}

def project(g,tree,release):
    # A new tree projection is a new version, and non-tree relations are
    # explicitly transferred. A pure bare tree would lose those relations.
    objs={k:g.node(k) for k in g.objects}
    ed=[{"from":f,"relation":r,"to":t} for f,r,t in sorted(semantic_edges(g))]
    for k,(parent,order) in tree.items():
        objs[k]["ordinal"]=order
        if parent:ed.append({"from":k,"relation":"tree_parent","to":parent})
    return {"release":release,"objects":objs,"edges":ed}

def reconstruction(n):
    start=time.perf_counter()
    raw,expected,db=fixture(n)
    with closing(db):
        t=time.perf_counter();g=graph(raw);build=time.perf_counter()-t
        t=time.perf_counter();old,sources,roles=restore(g,db);restore_s=time.perf_counter()-t
        assert old==expected
        for i in range(n):
            for name in NAMES:assert sources[kid(i,name)]==body(i,name) and roles[kid(i,name)]==OWNERS[name]
        t=time.perf_counter();new,other_sources,other_roles=restore(g,db,"action");view_s=time.perf_counter()-t
        for i in range(n):
            for name,frame in (("rule_current","current"),("rule_audit","audit")):
                assert new[kid(i,name)][0]==kid(i,frame)
            assert new[kid(i,"example")][0]==kid(i,"rule_current")
        assert sources==other_sources and roles==other_roles
        alternate=graph(project(g,new,"tree-action-v1"))
        restored,rr,rr_roles=restore(alternate,db)
        assert restored==new and rr==sources and rr_roles==roles
        assert semantic_edges(alternate)==semantic_edges(g)
        # Without the versioned hierarchy edge/order, both layouts give identical
        # relationship index; that projection alone cannot uniquely restore history.
        assert old!=new and all(g.node(k)["source"]==alternate.node(k)["source"] for k in old)
        assert restore(g,db)[0]==expected
        # Only paths for two rules and the example are changed per scope.
        op,np=validate_tree(g,old),validate_tree(alternate,new)
        changed={k for k in old if op[k]!=np[k]}
        assert changed=={kid(i,x) for i in range(n) for x in ("rule_current","rule_audit","example")}
        # An explicit stable ID reference continues to identify the same bytes.
        paths={p:k for k,p in np.items()}
        path_miss=sum(op[k] not in paths for k in changed)
        assert path_miss==len(changed)
        # Single rule projection change, including its example descendant.
        local=dict(old);target=n//2
        k=kid(target,"rule_current")
        local[k]=(kid(target,"current"),0)
        loc_graph=graph(project(g,local,"tree-local-v1"))
        loc_paths=validate_tree(loc_graph,local)
        loc_changed={k for k in old if op[k]!=loc_paths[k]}
        assert loc_changed=={kid(target,"rule_current"),kid(target,"example")}
        assert semantic_edges(loc_graph)==semantic_edges(g)
        return {"domains":n,"source_rows":len(sources),"graph_nodes":len(old),"tree_edges":len(old)-n,
                "semantic_edges":len(semantic_edges(g)),"exact_original_trees":n,"alternate_roundtrips":n,
                "raw_byte_matches":len(sources),"stable_id_refs_preserved":len(changed),
                "old_path_refs_miss_after_reprojection":path_miss,"one_move_path_impacts":len(loc_changed),
                "graph_build_s":build,"original_restore_s":restore_s,"alternate_restore_s":view_s,
                "seconds":time.perf_counter()-start,
                "sample":{"original_rule_parent":old[kid(0,"rule_current")],"alternate_rule_parent":new[kid(0,"rule_current")],
                          "source_sha256":h(sources[kid(0,"rule_current")]),"local_changed_ids":sorted(loc_changed)}}

def must_reject(reason,fn):
    try:fn()
    except ValueError as e:
        assert str(e)==reason,(str(e),reason);return
    raise AssertionError("accepted "+reason)

def malformed(n):
    t=time.perf_counter();counts=defaultdict(int)
    for i in range(n):
        raw,_,db=fixture(1,i)
        with closing(db):
            # Cyclic semantic crossrefs are valid. The containment tree must not cycle.
            target=kid(i,"rule_current");other=kid(i,"rule_audit")
            bad=deepcopy(raw)
            bad["edges"]=[e for e in bad["edges"] if not(e["from"]==target and e["relation"]=="tree_parent")]
            must_reject("PARENT_NOT_UNIQUE",lambda:restore(graph(bad),db));counts["missing_parent_rejected"]+=1
            dup=deepcopy(raw);dup["edges"].append({"from":target,"relation":"tree_parent","to":kid(i,"current")})
            must_reject("PARENT_NOT_UNIQUE",lambda:restore(graph(dup),db));counts["ambiguous_parent_rejected"]+=1
            cyc=deepcopy(bad);cyc["edges"].append({"from":target,"relation":"tree_parent","to":kid(i,"example")})
            must_reject("TREE_CYCLE",lambda:restore(graph(cyc),db));counts["cycle_rejected"]+=1
            g=graph(raw);db.execute("DELETE FROM raw WHERE id=?",(target,));db.commit()
            must_reject("SOURCE_MISSING",lambda:restore(g,db));counts["lossy_index_rejected"]+=1
            db.execute("INSERT INTO raw VALUES(?,?,?,?)",(target,i,b"changed",h(body(i,"rule_current"))));db.commit()
            must_reject("SOURCE_HASH_MISMATCH",lambda:restore(g,db));counts["changed_source_rejected"]+=1
    return {"cases":n,**counts,"seconds":time.perf_counter()-t}

@dataclass(frozen=True)
class Patch:
    scope:int
    rev:int
    offset:int
    removed:bytes
    inserted:bytes
    before:str
    after:str

def edit(scope,rev,data,old,new):
    if data.count(old)!=1:raise ValueError("EDIT_AMBIGUOUS")
    at=data.index(old)
    result=data[:at]+new+data[at+len(old):]
    return result,Patch(scope,rev,at,old,new,h(data),h(result))

def apply(data,p,scope,revision,reverse=False):
    if p.scope!=scope or p.rev!=revision:raise ValueError("WRONG_PATCH_ID")
    old,new,before,after=(p.inserted,p.removed,p.after,p.before) if reverse else (p.removed,p.inserted,p.before,p.after)
    if h(data)!=before or data[p.offset:p.offset+len(old)]!=old:raise ValueError("WRONG_PATCH_BASE")
    result=data[:p.offset]+new+data[p.offset+len(old):]
    if h(result)!=after:raise ValueError("WRONG_PATCH_RESULT")
    return result

def patches(n):
    t=time.perf_counter();counts=defaultdict(int);sample=None
    for i in range(n):
        original=f"source={i}\r\n".encode()+("原文保留\n").encode()+b"label=A; fixed=12; tail=end."
        latest=original;ps=[]
        for rev,(old,new) in enumerate(((b"label=A",b"label=BCD"),(b"fixed=12",b"fixed=7"),
                             (b"tail=end",b"tail=changed"),(b"label=BCD",b"label=Q"),
                             (b"fixed=7",b"fixed=31"),(b"tail=changed",b"tail=final")),1):
            latest,p=edit(i,rev,latest,old,new);ps.append(p)
        # New perspective reconstructs from latest plus only the reversible ordered
        # delta sequence; original bytes are held separately as independent oracle.
        v=latest
        for rev,p in zip(range(len(ps),0,-1),reversed(ps)):v=apply(v,p,i,rev,reverse=True)
        assert v==original and h(v)==h(original)
        restored_hash=h(v)
        x=original
        for rev,p in enumerate(ps,1):x=apply(x,p,i,rev)
        assert x==latest
        counts["exact_forward"]+=1;counts["exact_reverse"]+=1;counts["patches_performed"]+=len(ps)
        # Missing intermediate, wrong scope, or tampered old bytes cannot be silently accepted.
        v=apply(latest,ps[-1],i,ps[-1].rev,True)
        must_reject("WRONG_PATCH_ID",lambda:apply(v,ps[-3],i,ps[-2].rev,True))
        must_reject("WRONG_PATCH_BASE",lambda:apply(v,replace(ps[-3],rev=ps[-2].rev),i,ps[-2].rev,True))
        must_reject("WRONG_PATCH_ID",lambda:apply(latest,ps[-1],i+1,ps[-1].rev,True))
        must_reject("WRONG_PATCH_RESULT",lambda:apply(latest,replace(ps[-1],removed=b"fake"),i,ps[-1].rev,True))
        counts["invalid_chain_rejected"]+=1
        # Distinct old texts with a lossy replacement can have exactly the same
        # final text, even if many subsequent patches are identical.
        a,b=b"label=A",b"label=B"
        a=a[:6]+b"Z";b=b[:6]+b"Z";assert a==b
        for j in range(12):a+=b"+";b+=b"+"
        assert a==b;counts["lossy_nonunique_history"]+=1
        if i==0:sample={"original_sha256":h(original),"latest_sha256":h(latest),
                        "forward_replay_sha256":h(x),"patch_count":len(ps),"reconstructed_original_sha256":restored_hash}
    return {"cases":n,**counts,"seconds":time.perf_counter()-t,"sample":sample}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--domains",type=int,default=3000);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    if a.domains<1:p.error("positive domains required")
    result={}
    for name,fn in (("tree_graph_roundtrip",reconstruction),("negative_controls",malformed),("patch_roundtrip",patches)):
        result[name]=fn(a.domains)
        print(name,json.dumps(result[name],ensure_ascii=False),flush=True)
    a.out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
