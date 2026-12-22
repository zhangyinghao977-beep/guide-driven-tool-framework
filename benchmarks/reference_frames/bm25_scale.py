"""BM25 keyword retrieval on the exact vector_scale.py schema/request fixture.
No embedding/model or third-party package; comparison is retrieval only.
"""
import argparse
from collections import Counter, defaultdict
import heapq
import json
import math
import random
import re
import statistics
import time
from schema_scale import make_db, catalog, invert, selectors

def doc(field):
    d,role,table,physical,semantic=field
    return f"Business domain D{d:05d}. Table role {role}. Physical table {table}. Field {physical}. Meaning {semantic.replace('_',' ')}."

def query_text(d,role,semantic):
    return f"Business domain D{d:05d}. Table role {role}. Find field with meaning {semantic.replace('_',' ')}."

def tokens(s):
    # Preserve exact business IDs (d00042), split physical underscore names.
    return re.findall(r"[a-z]+[0-9]*|[0-9]+",s.lower())

class BM25:
    def __init__(self,docs,k1=1.5,b=.75):
        counts=[Counter(tokens(d)) for d in docs]
        n=len(counts)
        avg=sum(sum(c.values()) for c in counts)/n
        postings=defaultdict(list)
        for i,c in enumerate(counts):
            norm=k1*(1-b+b*sum(c.values())/avg)
            for term,tf in c.items():
                postings[term].append((i,tf*(k1+1)/(tf+norm)))
        self.postings={term:tuple((i,w*math.log1p((n-len(rows)+.5)/(len(rows)+.5))) for i,w in rows)
                       for term,rows in postings.items()}
        self.weights=[{} for _ in docs]
        for term,rows in self.postings.items():
            for i,w in rows:
                self.weights[i][term]=w

    def search(self,q,scope=None):
        # Scope variant scores only the requested document IDs, using the same IDF.
        terms=sorted(set(tokens(q)))
        scores=defaultdict(float)
        if scope is None:
            for term in terms:
                for i,w in self.postings.get(term,()):
                    scores[i]+=w
        else:
            for i in scope:
                score=sum(self.weights[i].get(term,0.) for term in terms)
                if score>0:
                    scores[i]=score
        return tuple(heapq.nlargest(5,scores,key=lambda i:(scores[i],-i)))

def run(domains,queries):
    db=make_db(domains)
    fields,_=catalog(db,domains)
    db.close()
    idx=invert(fields)
    t=time.perf_counter()
    bm=BM25([doc(f) for f in fields])
    build=time.perf_counter()-t
    rng=random.Random(42)
    requests=[]
    for _ in range(queries):
        d=rng.randrange(domains)
        role,meaning=rng.choice(selectors(rng.choice(("opened","posted"))))
        requests.append((d,role,meaning))
    hits={a:[0,0] for a in ("bm25_global","bm25_scope","symbol")}
    times={a:[] for a in hits}
    for d,role,meaning in requests:
        t=time.perf_counter()
        match=idx["scope",d]&idx["role",role]&idx["meaning",meaning]
        times["symbol"].append(time.perf_counter()-t)
        assert len(match)==1
        target=next(iter(match))
        hits["symbol"][0]+=1;hits["symbol"][1]+=1
        q=query_text(d,role,meaning)
        for mode,scope in (("bm25_global",None),("bm25_scope",idx["scope",d])):
            t=time.perf_counter()
            result=bm.search(q,scope)
            times[mode].append(time.perf_counter()-t)
            hits[mode][0]+=bool(result and result[0]==target)
            hits[mode][1]+=target in result
    return dict(tables=3*domains,fields=len(fields),queries=queries,
                bm25_build_seconds=round(build,4),
                median_ms={k:round(statistics.median(v)*1000,5) for k,v in times.items()},
                hits_top1_top5=hits)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--domains",nargs="+",type=int,default=[10,100,1000,3000])
    p.add_argument("--queries",type=int,default=150)
    a=p.parse_args()
    for d in a.domains:
        print(json.dumps(run(d,a.queries)),flush=True)

