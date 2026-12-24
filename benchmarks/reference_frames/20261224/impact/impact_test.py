"""Registered scope change impact test, isolated synthetic model.
Actual repository Graph/BitmapGraph. No LLM, RAG, production or automatic
understanding of prose. Each test starts from the same immutable snapshot.
"""
import sys,json,time,hashlib,pathlib,random,statistics,resource
from dataclasses import dataclass,replace
from collections import Counter,ChainMap
sys.path.insert(0,str(pathlib.Path(__file__).parent/'repo'/'prototype'))
from graph_query import Graph
D=300
ACTIONS=('REVIEW','CONFIRMABLE','HOLD','WAIT')
@dataclass(frozen=True)
class Rule:
    id:str
    rev:int
    rank:int
    domains:tuple|None
    types:tuple|None
    sites:tuple|None
    action:str
    def order(self): return self.rank,self.id
    def matches(self,f):
        d,t,s,e=f
        return (self.domains is None or d in self.domains) and (self.types is None or t in self.types) and (self.sites is None or s in self.sites)
    def result(self,f): return self.id,self.rev,('WAIT' if f[3]=='unknown' else self.action)

raw={}
for d in range(D):
    for t in ('A','B','C'):
        for s in ('east','west','north','south'):
            for e in ('yes','no','unknown'):
                for repetition in range(5):
                    k=f'source:{d:03}:{t}:{s}:{e}:{repetition}'
                    raw[k]=(d,t,s,e)
assert len(raw)==54000
raw_digest=lambda: hashlib.sha256(repr(tuple(raw.items())).encode()).hexdigest()
digest=raw_digest()
rules={}
for d in range(D):
    for r in (Rule(f'base:{d}',1,0,(d,),None,None,'REVIEW'),
              Rule(f'special:{d}',1,10,(d,),('A',),None,'CONFIRMABLE'),
              Rule(f'override:{d}',1,20,(d,),None,('east',),'HOLD')):
        rules[r.id]=r
def compile_rules(rs):
    out=[[] for _ in range(D)]
    for r in rs.values():
        for d in range(D) if r.domains is None else r.domains:
            out[d].append(r)
    return [sorted(v,key=lambda r:r.order(),reverse=True) for v in out]
def eval_one(f,cr):
    return next(r.result(f) for r in cr[f[0]] if r.matches(f))
def summaries(out):
    c=Counter()
    for k,receipt in out.items(): c[raw[k][0],receipt[2]]+=1
    return {d:tuple(c[d,a] for a in ACTIONS) for d in range(D)}
def full(rs):
    cr=compile_rules(rs)
    out={k:eval_one(f,cr) for k,f in raw.items()}
    return out,summaries(out)
def oracle(rs):
    # Independent selection path: compare all relevant predicates explicitly
    # and use max instead of first match; independent aggregate calculation.
    by=[[] for _ in range(D)]
    for r in rs.values():
        for d in range(D):
            if r.domains is None or d in r.domains: by[d].append(r)
    out={}
    buckets=[[0]*len(ACTIONS) for _ in range(D)]
    for k,(d,t,s,e) in raw.items():
        candidates=[r for r in by[d] if (r.types is None or t in r.types) and (r.sites is None or s in r.sites)]
        winner=max(candidates,key=lambda r:(r.rank,r.id))
        action='WAIT' if e=='unknown' else winner.action
        out[k]=(winner.id,winner.rev,action)
        buckets[d][ACTIONS.index(action)]+=1
    return out,{d:tuple(buckets[d]) for d in range(D)}

def tic():return time.perf_counter()
def ms(t):return (time.perf_counter()-t)*1000
t=tic()
old,old_sum=full(rules)
objects={r.id:{'kind':'rule'} for r in rules.values()}
objects.update({k:{'kind':'source','aliases':[f'domain:{d}',f'type:{t}',f'site:{s}']} for k,(d,t,s,e) in raw.items()})
edges=[{'from':k,'relation':'winning_rule','to':receipt[0]} for k,receipt in old.items()]
g=Graph({'release':'frozen-old','objects':objects,'edges':edges},relation_types={'winning_rule':('source','rule')})
idx=g.bitmap
base_build_ms=ms(t)
universe=idx.postings['kind','source']
def scope_mask(r):
    m=universe
    for axis,vals in (('domain',r.domains),('type',r.types),('site',r.sites)):
        if vals is None:continue
        part=0
        for val in vals:
            key=('alias','source',f'{axis}:{val}')
            if key not in idx.postings: raise ValueError('unregistered scope')
            part|=idx.postings[key]
        m&=part
    return m
def winners(rid):
    return {k for relation,k in g.back.get(rid,()) if relation=='winning_rule'}
def impact(rs):
    # Candidate set: previously selected rules (removal, narrowing, edits) plus
    # new scope where a new/changed rule could outrank the frozen winner.
    changed={k for k in rules.keys()|rs.keys() if rules.get(k)!=rs.get(k)}
    prior=set().union(*(winners(k) for k in changed))
    coarse=set(prior); candidates=set(prior)
    for rid in changed:
        r=rs.get(rid)
        if not r: continue
        scope=idx.decode(scope_mask(r))
        coarse.update(scope)
        for k in scope:
            if r.order()>rules[old[k][0]].order():
                candidates.add(k)
    cr=compile_rules(rs)
    delta={}
    counters=Counter()
    for k in candidates:
        result=eval_one(raw[k],cr)
        if result==old[k]:continue
        delta[k]=result
        if result[2]!=old[k][2]:
            d=raw[k][0]
            counters[d,ACTIONS.index(old[k][2])]-=1
            counters[d,ACTIONS.index(result[2])]+=1
    patch_sum={}
    for d in {d for d,i in counters}:
        new=tuple(v+counters[d,i] for i,v in enumerate(old_sum[d]))
        if new!=old_sum[d]:patch_sum[d]=new
    return prior,coarse,candidates,delta,patch_sum
def variant(name,changes):
    rs=dict(rules)
    for rid,r in changes.items():
        if r is None: del rs[rid]
        else: rs[rid]=r
    t=tic(); f,fs=full(rs); full_times=[ms(t)]
    t=tic(); prior,coarse,candidates,delta,patch_sum=impact(rs); partial_times=[ms(t)]
    for i in range(4):
        t=tic(); temp=full(rs);full_times.append(ms(t));del temp
        t=tic();temp=impact(rs);partial_times.append(ms(t));del temp
    o,os=oracle(rs)
    assert o==f and os==fs
    true={k for k in raw if o[k]!=old[k]}
    true_summary={d for d in range(D) if os[d]!=old_sum[d]}
    overlay=ChainMap(delta,old);sum_overlay=ChainMap(patch_sum,old_sum)
    matches=sum(overlay[k]==o[k] for k in raw)
    summary_matches=sum(sum_overlay[d]==os[d] for d in range(D))
    assert matches==len(raw) and summary_matches==D
    assert set(delta)==true and set(patch_sum)==true_summary
    rng=random.Random(20261224)
    samples=[]
    for k in rng.sample(sorted(true),min(3,len(true))):
        samples.append({'source':k,'facts':raw[k],'before':old[k],'after':o[k]})
    return dict(case=name,changed_rule_count=len(changes),old_reverse_only=len(prior),old_reverse_missed=len(true-prior),
        scope_candidates=len(coarse),precedence_candidates=len(candidates),writes=len(delta),action_changes=sum(old[k][2]!=v[2] for k,v in delta.items()),
        summary_writes=len(patch_sum),all_receipts_equal=matches,all_summaries_equal=summary_matches,
        full_median_ms=statistics.median(full_times),local_median_ms=statistics.median(partial_times),full_times_ms=full_times,local_times_ms=partial_times,samples=samples)

a=rules['special:42']
cases=[
('edit_existing',{'special:42':replace(a,rev=2,action='REVIEW')}),
('new_rule',{'new:42':Rule('new:42',1,15,(42,),('C',),None,'CONFIRMABLE')}),
('expand_scope_and_priority',{'special:42':replace(a,rev=2,rank=25,domains=(42,43,44),types=('A','B'))}),
('delete_rule',{'override:42':None}),
('shadowed_insertion',{'shadowed:42':Rule('shadowed:42',1,5,(42,),('A',),None,'HOLD')}),
('mixed_publish',{'special:42':replace(a,rev=2,domains=(42,43),types=('A','C'),rank=21),'override:43':None,'new:44':Rule('new:44',1,12,(44,),('B',),None,'HOLD')}),
('global_highest',{'global':Rule('global',1,30,None,None,None,'HOLD')})
]
# Sweep a newly registered priority rule over increasing known domains.
# Each starts from the frozen base. Domain selection is deterministic and
# unrelated to outputs, not inferred from the oracle.
for size in (1,3,10,30,90,150,225,300):
    rr=Rule(f'sweep:{size}',1,30,tuple(range(size)),None,None,'HOLD')
    cases.append((f'scope_sweep_{size}',{rr.id:rr}))
results=[]
for case,changes in cases:
    r=variant(case,changes)
    results.append(r)
    print(json.dumps({k:v for k,v in r.items() if k not in ('samples','full_times_ms','local_times_ms')}),flush=True)
# Unregistered scope must not silently mean "no affected records".
try: scope_mask(Rule('invalid',1,1,(999,),None,None,'HOLD'))
except ValueError: rejected_unknown_scope=True
else: raise AssertionError('unknown scope accepted')
assert raw_digest()==digest and old==full(rules)[0]
out=dict(source_count=len(raw),domain_count=D,rule_count=len(rules),base_build_ms=base_build_ms,unknown_scope_rejected=rejected_unknown_scope,raw_and_old_unchanged=True,max_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,results=results)
pathlib.Path(__file__).with_name('impact_results.json').write_text(json.dumps(out,indent=2))
