"""Isolated multi-release experiment on frozen synthetic sources.
Uses upstream Graph/BitmapGraph for immutable scope index. Versioned rule
resolution, reverse winner masks and copy-on-write blocks are experiment code.
"""
import sys,pathlib,json,hashlib,random,time,resource,statistics
from dataclasses import dataclass,replace
from types import MappingProxyType
from collections import Counter
sys.path.insert(0,str(pathlib.Path(__file__).parent/'repo'/'prototype'))
from graph_query import Graph
D=300;B=180
ACTIONS=('REVIEW','CONFIRMABLE','HOLD','WAIT')
def generate_raw():
    rows={}
    for d in range(D):
        i=0
        for t in ('A','B','C'):
            for site in ('east','west','north','south'):
                for e in ('yes','no','unknown'):
                    for _ in range(5):
                        rows[f'source:{d:03}:{i:03}']=(d,t,site,e);i+=1
    return rows
def init_sources(rows):
    global raw,g,idx,N,facts,universe
    raw=dict(rows)
    g=Graph({'release':'raw-coordinate-v1','objects':{k:{'kind':'source','aliases':[f'domain:{d}',f'type:{t}',f'site:{s}']} for k,(d,t,s,e) in raw.items()},'edges':[]})
    idx=g.bitmap
    assert idx.ids==tuple(raw)
    N=len(raw);facts=tuple(raw.values())
    universe=idx.postings['kind','source']
def raw_sha():
    return hashlib.sha256(repr(tuple(raw.items())).encode()).hexdigest()
@dataclass(frozen=True)
class Rule:
    id:str; rev:int; rank:int; domains:tuple|None; types:tuple|None; sites:tuple|None; action:str
    def order(self):return self.rank,self.id
    def matches(self,f):
        d,t,s,e=f
        return (self.domains is None or d in self.domains) and (self.types is None or t in self.types) and (self.sites is None or s in self.sites)
    def receipt(self,f):return self.id,self.rev,'WAIT' if f[3]=='unknown' else self.action
rules={}
for d in range(D):
    for r in (Rule(f'base:{d}',1,0,(d,),None,None,'REVIEW'),
              Rule(f'special:{d}',1,10,(d,),('A',),None,'CONFIRMABLE'),
              Rule(f'override:{d}',1,20,(d,),None,('east',),'HOLD')):
        rules[r.id]=r
def compile_rules(rs):
    dd=[[] for _ in range(D)]
    for r in rs.values():
        for d in range(D) if r.domains is None else r.domains:dd[d].append(r)
    return [sorted(x,key=lambda r:r.order(),reverse=True) for x in dd]
def evaluate(i,compiled):
    f=facts[i]
    return next(r.receipt(f) for r in compiled[f[0]] if r.matches(f))
def scope(r):
    m=universe
    for axis,vals in (('domain',r.domains),('type',r.types),('site',r.sites)):
        if vals is None:continue
        p=0
        for v in vals:
            k=('alias','source',f'{axis}:{v}')
            if k not in idx.postings:raise ValueError('unregistered scope')
            p|=idx.postings[k]
        m&=p
    return m
@dataclass(frozen=True)
class Snapshot:
    release:str
    parent:str|None
    rules:object
    blocks:tuple
    reverse:object
    summaries:tuple
    def get(self,i):return self.blocks[i//B][i%B]
def full(rs,release,parent):
    cr=compile_rules(rs)
    blocks=[]; reverse={}; sums=[]
    for d in range(D):
        rows=[];counts=Counter()
        for i in range(d*B,(d+1)*B):
            x=evaluate(i,cr);rows.append(x);counts[x[2]]+=1
            reverse[x[0]]=reverse.get(x[0],0)|(1<<i)
        blocks.append(tuple(rows));sums.append(tuple(counts[a] for a in ACTIONS))
    return Snapshot(release,parent,MappingProxyType(dict(rs)),tuple(blocks),MappingProxyType(reverse),tuple(sums))
def signature(s):
    # Hash the actual rule definitions, receipt contents and summaries, not
    # just a version number. Reverse masks are independently checked.
    h=hashlib.sha256(repr((sorted(s.rules.items()),s.blocks,s.summaries)).encode())
    for k,v in sorted(s.reverse.items()):
        h.update(k.encode());h.update(b'\0');h.update(v.to_bytes((N+7)//8,'little'))
    return h.hexdigest()
def verify(s,expected):
    assert s.rules==expected.rules and s.blocks==expected.blocks and s.reverse==expected.reverse and s.summaries==expected.summaries
    return N,D
def oracle(s):
    # independent max-based evaluation of known raw facts, not the winner cache.
    dd=[[] for _ in range(D)]
    for r in s.rules.values():
        for d in range(D):
            if r.domains is None or d in r.domains:dd[d].append(r)
    computed=[];counts=[Counter() for _ in range(D)]
    for i,(d,t,site,e) in enumerate(facts):
        v=max((r for r in dd[d] if (r.types is None or t in r.types) and (r.sites is None or site in r.sites)),key=lambda r:(r.rank,r.id))
        x=v.id,v.rev,'WAIT' if e=='unknown' else v.action
        assert x==s.get(i)
        counts[d][x[2]]+=1
    assert tuple(tuple(c[a] for a in ACTIONS) for c in counts)==s.summaries

def tic():return time.perf_counter()
def ms(t):return (time.perf_counter()-t)*1000
def change_set(old,rs):
    return {k for k in old.rules.keys()|rs.keys() if old.rules.get(k)!=rs.get(k)}
def candidate(old,rs,changed,reverse):
    mask=0
    for k in changed:
        mask|=reverse.get(k,0)
        if k in rs:mask|=scope(rs[k])
    return mask

def transition(old,rs,name):
    changed=change_set(old,rs)
    mask=candidate(old,rs,changed,old.reverse)
    n=mask.bit_count()
    # Threshold is a chosen policy from preceding experiment, NOT claimed
    # optimal. Both paths preserve raw facts and historical snapshots.
    if n>N*0.4:
        return full(rs,name,old.release),n,'full',D
    cr=compile_rules(rs)
    blocks=list(old.blocks); reverse=dict(old.reverse); sums=list(old.summaries)
    changed_blocks={}; count_delta=Counter()
    for k in idx.decode(mask):
        i=idx.positions[k]
        old_receipt=old.get(i);new_receipt=evaluate(i,cr)
        if old_receipt==new_receipt:continue
        d,j=divmod(i,B)
        if d not in changed_blocks:changed_blocks[d]=list(blocks[d])
        changed_blocks[d][j]=new_receipt
        if old_receipt[0]!=new_receipt[0]:
            oldwin,newwin=old_receipt[0],new_receipt[0]
            reverse[oldwin]&=~(1<<i)
            if not reverse[oldwin]:del reverse[oldwin]
            reverse[newwin]=reverse.get(newwin,0)|(1<<i)
        if old_receipt[2]!=new_receipt[2]:
            count_delta[d,ACTIONS.index(old_receipt[2])]-=1
            count_delta[d,ACTIONS.index(new_receipt[2])]+=1
    for d,rows in changed_blocks.items():blocks[d]=tuple(rows)
    for d in {d for d,a in count_delta}:
        sums[d]=tuple(v+count_delta[d,j] for j,v in enumerate(sums[d]))
    return Snapshot(name,old.release,MappingProxyType(dict(rs)),tuple(blocks),MappingProxyType(reverse),tuple(sums)),n,'local',len(changed_blocks)
def changed_mask(old,new):
    m=0
    for i in range(N):
        if old.get(i)!=new.get(i):m|=1<<i
    return m
