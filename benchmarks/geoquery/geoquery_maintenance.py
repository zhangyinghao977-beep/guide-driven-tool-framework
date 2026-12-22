"""Incremental symbolic index maintenance diagnostic over the same public corpus.

The authoritative training catalog is frozen. A publication view can select
which definitions or aliases are active without changing their source records.
No gold test query is used to choose the batch or the mechanical withdrawal.
The comparison is between identical symbolic indexes, not between RAG models.
"""
import argparse
import collections
import copy
import hashlib
import json
import statistics
from time import perf_counter_ns

from geoquery_eval import connect,make_catalog,render_question,Graph,RELATIONS
from geoquery_index import Index,EntityLexicon,template_repr,term_set,tags,FIELD_TAGS

def fingerprint(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

class ReadOnlyMissingPostings(dict):
    # Querying an unknown key must not silently register an empty posting.
    def __missing__(self, key):
        return frozenset()

class MutableSymbolIndex(Index):
    def __init__(self,lexicon):
        self.lexicon=lexicon
        self.rows={}
        self.postings=ReadOnlyMissingPostings()
        self.counts=collections.Counter()
    @staticmethod
    def keys(row):
        _,ws,sem,_slots,ss=row
        return {"word:"+w for w in ws}|{"tag:"+t for t in sem}|{"schema:"+t for t in ss}
    def add_record(self, id_, record):
        slot_spec={v["name"]:v["type"] for v in record["variables"]}
        schema_tags={FIELD_TAGS[col] for _,col in record["allowed_reads"] if col in FIELD_TAGS}
        changed=set()
        for alias in record["aliases"]:
            row_id=(id_,alias)
            if row_id in self.rows:
                raise ValueError("duplicate active alias")
            rest,slots=template_repr(alias,slot_spec)
            row=(id_,term_set(rest),tags(rest),slots,schema_tags)
            self.rows[row_id]=row
            self.counts["alias_encodes"]+=1
            self.counts["row_inserts"]+=1
            for key in self.keys(row):
                self.postings.setdefault(key,set()).add(row_id)
                self.counts["posting_inserts"]+=1
                changed.add(key)
        return changed
    def withdraw_alias(self,id_,alias):
        # This is removal from the active projection, not from the source catalog.
        row_id=(id_,alias)
        row=self.rows.pop(row_id)
        changed=self.keys(row)
        for key in changed:
            self.postings[key].remove(row_id)
            self.counts["posting_deletes"]+=1
            if not self.postings[key]:
                del self.postings[key]
        self.counts["row_deletes"]+=1
        return changed
    @classmethod
    def build(cls,lexicon,records):
        idx=cls(lexicon)
        for id_,record in records.items():
            idx.add_record(id_,record)
        return idx
    def same_contents(self,other):
        return self.rows==other.rows and dict(self.postings)==dict(other.postings)
    def rank_all(self,queries):
        return [self.query(q,"symbol") for q in queries]
    def query_keys(self,question):
        rest,_=self.lexicon.extract(question)
        sem=tags(rest)
        return {"word:"+w for w in term_set(rest)}|{"tag:"+t for t in sem}|{"schema:"+t for t in sem}

def footprint(before,after,queries,index,changed_keys):
    affected=[bool(index.query_keys(q)&changed_keys) for q in queries]
    changed=[a!=b for a,b in zip(before,after)]
    assert not any(change and not touch for change,touch in zip(changed,affected))
    return {"queries":len(queries),"potentially_affected":sum(affected),
            "ranking_changed":sum(changed),"unrelated_unchanged":sum(not x for x in affected),
            "changes_outside_dependency_footprint":0}

def measure(fn,repeats=20):
    values=[]
    for _ in range(repeats):
        start=perf_counter_ns();fn();values.append((perf_counter_ns()-start)/1e6)
    return round(statistics.median(values),6)

def run(questions,db_path):
    entries=json.loads(open(questions,encoding="utf-8").read())
    db=connect(db_path)
    catalog,domains,reg=make_catalog(entries,db)
    original_fingerprint=fingerprint(catalog)
    graph=Graph(catalog,relation_types=RELATIONS)
    records={k:v for k,v in graph.objects.items() if v["kind"]=="template"}
    ordered=sorted(records,key=lambda key:int(key.rsplit(".",1)[1]))
    cutoff=int(len(ordered)*.8)
    initial={k:records[k] for k in ordered[:cutoff]}
    added={k:records[k] for k in ordered[cutoff:]}
    queries=[render_question(e,s) for e in entries for s in e["sentences"] if s["question-split"]=="test"]
    lex=EntityLexicon(domains) # Same frozen concrete dictionary for both arms.

    inc=MutableSymbolIndex.build(lex,initial)
    before=inc.rank_all(queries)
    initial_counts=inc.counts.copy()
    changed=set()
    for id_,record in added.items():
        changed.update(inc.add_record(id_,record))
    append_counts=inc.counts-initial_counts
    full=MutableSymbolIndex.build(lex,records)
    official=Index(graph,domains)
    assert inc.same_contents(full)
    after_add=inc.rank_all(queries)
    assert after_add==full.rank_all(queries)==[official.query(q,"symbol") for q in queries]
    append_impact=footprint(before,after_add,queries,inc,changed)

    # Withdraw one alias in a newer projection. We deliberately choose from the
    # largest alias group rather than optimizing against test outcomes.
    target=min(records,key=lambda k:(-len(records[k]["aliases"]),int(k.rsplit(".",1)[1])))
    alias=sorted(records[target]["aliases"])[0]
    patch={"kind":"withdraw_alias","template":target,"alias":alias,
           "source_catalog_fingerprint":original_fingerprint,"version":"diagnostic-projection-v2"}
    projected={**records,target:{**records[target],"aliases":[a for a in records[target]["aliases"] if a!=alias]}}
    prior_counts=inc.counts.copy()
    patch_keys=inc.withdraw_alias(target,alias)
    patch_counts=inc.counts-prior_counts
    patched_full=MutableSymbolIndex.build(lex,projected)
    assert inc.same_contents(patched_full)
    after_patch=inc.rank_all(queries)
    assert after_patch==patched_full.rank_all(queries)
    patch_impact=footprint(after_add,after_patch,queries,inc,patch_keys)
    assert (target,alias) not in inc.rows and (target,alias) in full.rows
    assert alias in records[target]["aliases"] and original_fingerprint==fingerprint(catalog)

    # Positive control: withdrawing a singleton alias necessarily removes that
    # template's candidate path, unlike a redundant alias in a large group.
    one=min((k for k,v in records.items() if len(v["aliases"])==1),key=lambda k:int(k.rsplit(".",1)[1]))
    one_alias=records[one]["aliases"][0]
    control=MutableSymbolIndex.build(lex,records)
    prior=control.counts.copy()
    control_keys=control.withdraw_alias(one,one_alias)
    control_counts=control.counts-prior
    control_view={k:v for k,v in records.items() if k!=one}
    control_full=MutableSymbolIndex.build(lex,control_view)
    assert control.same_contents(control_full)
    control_rank=control.rank_all(queries)
    assert control_rank==control_full.rank_all(queries)
    control_impact=footprint(after_add,control_rank,queries,control,control_keys)
    assert control_impact["ranking_changed"]>0
    assert one in records and original_fingerprint==fingerprint(catalog)

    # Existing common tag footprint; a semantic rule change may also acquire
    # new dependencies, so this is a known-reference count, not a total bound.
    common_key="attr:population"
    shared=set(full.postings.get("tag:"+common_key,()))|set(full.postings.get("schema:"+common_key,()))
    # Time the same materialization implementation, with the same prebuilt lexicon.
    # Setup of prior view is deliberately outside the update timers.
    def append_ms():
        vals=[]
        for _ in range(20):
            working=MutableSymbolIndex.build(lex,initial)
            start=perf_counter_ns()
            for k,v in added.items(): working.add_record(k,v)
            vals.append((perf_counter_ns()-start)/1e6)
        return round(statistics.median(vals),6)
    def patch_ms():
        vals=[]
        for _ in range(20):
            working=MutableSymbolIndex.build(lex,records)
            start=perf_counter_ns();working.withdraw_alias(target,alias)
            vals.append((perf_counter_ns()-start)/1e6)
        return round(statistics.median(vals),6)
    timings={"full_append_view_ms":measure(lambda:MutableSymbolIndex.build(lex,records)),
             "incremental_append_ms":append_ms(),
             "full_patched_view_ms":measure(lambda:MutableSymbolIndex.build(lex,projected)),
             "incremental_withdraw_ms":patch_ms()}
    db.close()
    return {"training":reg,"initial":{"templates":len(initial),"aliases":initial_counts["row_inserts"]},
            "added":{"templates":len(added),"aliases":append_counts["row_inserts"]},
            "append":{"full_rebuild_operations":dict(full.counts),"incremental_operations":dict(append_counts),
                      "rankings_identical":len(queries),"impact":append_impact},
            "patch":{"full_rebuild_operations":dict(patched_full.counts),"incremental_operations":dict(patch_counts),
                     "active_alias_rows_before":len(full.rows),"active_alias_rows_after":len(inc.rows),
                     "rankings_identical":len(queries),"impact":patch_impact,
                     "source_catalog_unchanged":True,"old_projection_retained":True,
                     "patch_record":{k:v for k,v in patch.items() if k!="alias"}},
            "singleton_withdraw_positive_control":{"template":one,
                    "full_rebuild_operations":dict(control_full.counts),
                    "incremental_operations":dict(control_counts),
                    "rankings_identical":len(queries),"impact":control_impact},
            "common_tag_known_footprint":{"tag":common_key,"alias_rows":len(shared),
                                         "templates":len({id_ for id_,_ in shared})},
            "timings_median_ms_20_repeats":timings}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--questions",required=True);p.add_argument("--db",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.questions,a.db),indent=2))
