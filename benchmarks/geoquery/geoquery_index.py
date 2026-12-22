"""Compare exact aliases, lexical vectors and explicit inverted tags on GeoQuery.

The data and training template catalog are the same as geoquery_eval.py. The
semantic tag vocabulary is manually authored from public schema and training
linguistic patterns; nothing is learned from held-out reference SQL. This is a
second diagnostic on previously evaluated questions, not a new blind test.
The ranked methods return candidates only; no SQL from them is executed.
"""
from collections import Counter, defaultdict
from fractions import Fraction
import argparse
import json
import math
import re
from time import perf_counter

from geoquery_eval import connect,make_catalog,render_question,Graph,RELATIONS,TemplateIndex

# Word/phrase mappings from common language and the public schema, not test labels.
STOP={"what","which","the","a","an","is","are","in","of","to","on","for","does","do","did",
      "has","have","by","i","me","please","give","tell","about","that","all","us","usa",
      "united","america","and","with","through","state_name0","city_name0"}
PLURAL={"states":"state","cities":"city","rivers":"river","mountains":"mountain",
        "lakes":"lake","capitals":"capital","people":"population","inhabitants":"population",
        "populations":"population","borders":"border","bordering":"border","neighbors":"border",
        "flows":"flow","runs":"run","traverses":"traverse","crosses":"cross","points":"point"}
PHRASES={
 "op:count":("how many","number of","count"),
 "op:max":("largest","biggest","highest","longest","greatest","maximum","most"),
 "op:min":("smallest","lowest","shortest","least","minimum","sparsest"),
 "op:avg":("average","mean"),
 "op:sum":("total","combined","sum"),
 "rel:border":("border","surrounding","surround","adjacent","neighbor","neighbour"),
 "rel:traverse":("run through","runs through","flow through","flows through","traverse","cross","washed by"),
 "attr:population":("population","people","inhabitants"),
 "attr:area":("area","square miles","square km"),
 "attr:density":("density",),
 "attr:length":("length","how long"),
 "attr:elevation":("elevation","altitude","height","how high"),
 "obj:state":("state",),
 "obj:city":("city",),
 "obj:capital":("capital",),
 "obj:river":("river",),
 "obj:lake":("lake",),
 "obj:mountain":("mountain","mount"),
 "obj:point":("point",),
}
FIELD_TAGS={"population":"attr:population","area":"attr:area","density":"attr:density",
           "length":"attr:length","mountain_altitude":"attr:elevation",
           "highest_elevation":"attr:elevation","lowest_elevation":"attr:elevation"}
# Ambiguous common words/country context are not treated as explicit named arguments.
CONTEXT_NAMES={"red","long","little","big","new","us","usa","america","united states"}

def tokens(t):
    return [PLURAL.get(x,x) for x in re.findall(r"[a-z0-9_]+",t.lower())]

def tags(word_list):
    text=" ".join(word_list)
    out=set()
    for key,forms in PHRASES.items():
        if any(re.search(r"\b"+re.escape(" ".join(tokens(phrase)))+r"\b",text) for phrase in forms):
            out.add(key)
    if "attr:density" in out:
        out.discard("attr:population")
    if any(x in word_list for x in ("not","no","without","except","excluding")):
        out.add("negated")
    return out

class EntityLexicon:
    def __init__(self,domains):
        self.names=defaultdict(set)
        for kind,values in domains.items():
            if kind=="country_name":
                continue
            for value in values:
                key=tuple(tokens(value))
                if key and " ".join(key) not in CONTEXT_NAMES:
                    self.names[key].add(kind)
        self.max_len=max(map(len,self.names),default=1)
    def extract(self,text):
        words=tokens(text);rest=[];entities=[];i=0
        while i<len(words):
            match=next((tuple(words[i:i+n]) for n in range(min(self.max_len,len(words)-i),0,-1)
                        if tuple(words[i:i+n]) in self.names),None)
            if match:
                entities.append(frozenset(self.names[match]))
                rest.append("_entity")
                i+=len(match)
            else:
                rest.append(words[i]);i+=1
        return rest,entities

def template_repr(alias,slot_specs):
    words=tokens(alias)
    slots=[];rest=[]
    for w in words:
        if w in slot_specs:
            slots.append(slot_specs[w])
            rest.append("_entity")
        else:
            rest.append(w)
    return rest,slots

def term_set(words):
    return {w for w in words if w not in STOP and w!="_entity"}

def compatible(slots,entities):
    # Do not silently invent an entity. Mentions can support alternative role types.
    if len(slots)!=len(entities):
        return False
    def rec(i,used):
        if i==len(slots): return True
        return any(rec(i+1,used|{j}) for j,x in enumerate(entities) if j not in used and slots[i] in x)
    return rec(0,set())

def jacc(a,b):
    return Fraction(len(a&b),len(a|b)) if a|b else Fraction(0)

class Index:
    def __init__(self,graph,domains):
        self.lexicon=EntityLexicon(domains)
        self.rows=[]
        self.postings=defaultdict(set)
        self.df=Counter()
        for id_,obj in graph.objects.items():
            if obj["kind"]!="template": continue
            slotspec={v["name"]:v["type"] for v in obj["variables"]}
            schema_tags={FIELD_TAGS[f] for _,f in obj["allowed_reads"] if f in FIELD_TAGS}
            for alias in obj["aliases"]:
                rest,slots=template_repr(alias,slotspec)
                ws=term_set(rest);sem=tags(rest)
                row=(id_,ws,sem,slots,schema_tags)
                ix=len(self.rows);self.rows.append(row)
                for k in ws: self.postings["word:"+k].add(ix);self.df[k]+=1
                for k in sem: self.postings["tag:"+k].add(ix)
                for k in schema_tags: self.postings["schema:"+k].add(ix)
        n=len(self.rows)
        self.idf={k:math.log((1+n)/(1+v))+1 for k,v in self.df.items()}

    def query(self,question,method):
        rest,entities=self.lexicon.extract(question)
        words=term_set(rest);sem=tags(rest)
        # Both arms use the same normalized words and same frozen alias records.
        ids=set()
        for w in words: ids.update(self.postings["word:"+w])
        if method=="symbol":
            for t in sem:
                ids.update(self.postings["tag:"+t]);ids.update(self.postings["schema:"+t])
        result={}
        for index in ids:
            id_,ws,ts,slots,ss=self.rows[index]
            if method=="lexical":
                denom=math.sqrt(sum(self.idf.get(x,1)**2 for x in words)*sum(self.idf[x]**2 for x in ws))
                score=sum(self.idf.get(x,1)**2 for x in words&ws)/denom if denom else 0
            else:
                if ("negated" in sem)!=("negated" in ts): continue
                explicit={x for x in sem if x.startswith(("op:","rel:"))}
                if not explicit<=ts: continue
                # No unbound placeholder; named mentions may each have multiple typed interpretations.
                if not compatible(slots,entities): continue
                schema_bonus=Fraction(len({x for x in sem if x.startswith("attr:")}&ss),4)
                score=3*jacc(sem,ts)+jacc(words,ws)+schema_bonus
            if score>0:
                result[id_]=max(score,result.get(id_,0))
        return sorted(result.items(),key=lambda x:(-x[1],x[0]))

def boundary(ranked,k):
    if not ranked:return set(),False
    cutoff=ranked[min(k,len(ranked))-1][1]
    ids={id_ for id_,score in ranked if score>=cutoff}
    return ids,len(ids)>min(k,len(ranked))

def run(questions,db_path):
    entries=json.loads(open(questions,encoding="utf-8").read())
    db=connect(db_path)
    catalog,domains,reg=make_catalog(entries,db)
    graph=Graph(catalog,relation_types=RELATIONS)
    exact=TemplateIndex(graph,domains)
    start=perf_counter();idx=Index(graph,domains);elapsed=perf_counter()-start
    # All candidate prediction happens before using reference group IDs in scoring.
    predictions=[]
    for i,e in enumerate(entries):
        for j,s in enumerate(e["sentences"]):
            if s["question-split"]!="test":continue
            q=render_question(e,s)
            exact_ids=sorted({r["template"] for r in exact.match(q)})
            predictions.append((i,e["query-split"],{
                "exact":[(id_,1) for id_ in exact_ids],
                "lexical":idx.query(q,"lexical"),"symbol":idx.query(q,"symbol")}))
    report={m:Counter() for m in ("exact","lexical","symbol")}
    for i,split,by_method in predictions:
        target=f"template.geo.{i}";known=target in graph.objects
        for m,ranked in by_method.items():
            stats=report[m];stats["total"]+=1;stats["total_candidates"]+=len(ranked)
            stats["known" if known else "unregistered"]+=1
            if ranked:
                stats["with_candidate"]+=1
                if not known:stats["unregistered_with_candidate"]+=1
            if known and target in dict(ranked):stats["known_recall_any"]+=1
            if len(ranked)==1:
                stats["unique"]+=1
                stats["unique_target" if ranked[0][0]==target else "unique_not_target"]+=1
            for k in [1,3,5]:
                top,tie=boundary(ranked,k)
                stats[f"top{k}_candidate_count_with_ties"]+=len(top)
                if tie:stats[f"top{k}_boundary_ties"]+=1
                if known and target in top:stats[f"known_top{k}_with_ties"]+=1
    for m,v in report.items():
        for k in ("known_recall_any","known_top1_with_ties","known_top3_with_ties","known_top5_with_ties",
                  "unique","unique_target","unique_not_target","unregistered_with_candidate"):
            v.setdefault(k,0)
    db.close()
    return {"training":reg,"indexed_alias_rows":len(idx.rows),"posting_keys":len(idx.postings),
            "index_build_seconds":round(elapsed,6),"results":report}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--questions",required=True);p.add_argument("--db",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.questions,a.db),indent=2))
