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
raw={}
for d in range(D):
    i=0
    for t in ('A','B','C'):
        for s in ('east','west','north','south'):
            for e in ('yes','no','unknown'):
                for _ in range(5):
                    raw[f'source:{d:03}:{i:03}']=(d,t,s,e);i+=1
assert len(raw)==D*B==54000
raw_sha=lambda:hashlib.sha256(repr(tuple(raw.items())).encode()).hexdigest()
before_signature=raw_sha()
g=Graph({'release':'raw-coordinate-v1','objects':{k:{'kind':'source','aliases':[f'domain:{d}',f'type:{t}',f'site:{s}']} for k,(d,t,s,e) in raw.items()},'edges':[]})
idx=g.bitmap
assert idx.ids==tuple(raw)
N=len(raw);facts=tuple(raw.values())
universe=idx.postings['kind','source']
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
base=full(rules,'v0',None)
history={'v0':base};signatures={'v0':signature(base)}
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

results=[];current=base
def publish(label,changes):
    global current
    rs=dict(current.rules)
    for k,v in changes.items():
        if v is None:del rs[k]
        else:rs[k]=v
    name=f'v{len(results)+1}'
    t=tic();new,cn,mode,rebuilt=transition(current,rs,name);local_ms=ms(t)
    t=tic();expected=full(rs,name,current.release);full_ms=ms(t)
    verify(new,expected)
    oracle(new)
    ch=changed_mask(current,expected)
    old_static=candidate(current,rs,change_set(current,rs),base.reverse)
    missed=(ch&~old_static).bit_count()
    assert all(current.blocks[d] is new.blocks[d] for d in range(D) if mode=='local' and current.blocks[d]==new.blocks[d])
    actual=ch.bit_count()
    action_changes=sum(current.get(i)[2]!=new.get(i)[2] for i in range(N))
    summary_changes=sum(a!=b for a,b in zip(current.summaries,new.summaries))
    r=dict(release=name,parent=current.release,event=label,candidates=cn,receipts_changed=actual,action_changes=action_changes,summary_changed=summary_changes,rebuilt_blocks=rebuilt,mode=mode,stale_base_reverse_missed=missed,full_ms=full_ms,selected_path_ms=local_ms,receipt_equal=N,summary_equal=D,reverse_equal=True)
    results.append(r);history[name]=new;signatures[name]=signature(new);current=new
    print(json.dumps(r),flush=True)
for batch,d in enumerate((7,42,101,220)):
    a=Rule(f'A:{d}',1,15,(d,),('C',),None,'CONFIRMABLE')
    b=Rule(f'B:{d}',1,27,(d,d+1),('B','C'),('east','west'),'HOLD')
    publish(f'add A {d}',{a.id:a})
    a=replace(a,rev=2,rank=25,domains=(d,d+1),types=('A','C'))
    publish(f'expand A {d}',{a.id:a})
    publish(f'add competing B {d}',{b.id:b})
    a=replace(a,rev=3,domains=(d+1,),types=('C',),rank=26,action='REVIEW')
    publish(f'narrow A {d}',{a.id:a})
    publish(f'remove B {d}',{b.id:None})
    publish(f'remove A {d}',{a.id:None})
    assert current.blocks==base.blocks and current.reverse==base.reverse and current.summaries==base.summaries
globalrule=Rule('global',1,30,None,None,None,'HOLD')
publish('global highest',{globalrule.id:globalrule})
publish('rollback global',{globalrule.id:None})
assert current.blocks==base.blocks and current.reverse==base.reverse and current.summaries==base.summaries
# An additional deterministic publication stream, with overlapping scopes and
# multiple changes at once. Unlike the scripted cycles, it does not reset to
# the base between operations. Every step starts from the actual current head.
rng=random.Random(20261224)
revs={}
for step in range(24):
    changes={}
    for rid in rng.sample([f'mixed:{i}' for i in range(8)],2):
        if rid in current.rules and rng.random()<0.28:
            changes[rid]=None
        else:
            revs[rid]=revs.get(rid,0)+1
            domains=tuple(sorted(rng.sample([7,8,42,43,101,102,220,221],rng.randint(1,4))))
            types=tuple(sorted(rng.sample(['A','B','C'],rng.randint(1,3))))
            sites=None if rng.random()<0.5 else tuple(sorted(rng.sample(['east','west','north','south'],2)))
            changes[rid]=Rule(rid,revs[rid],rng.choice([5,15,21,27,31]),domains,types,sites,rng.choice(['HOLD','REVIEW','CONFIRMABLE']))
    publish(f'mixed stream {step+1}',changes)
# A branch from immutable history, not main. The stale-base publish guard is a
# sequential simulation of compare-and-swap, not a concurrency claim.
fork=history['v3'];rs=dict(fork.rules);r=Rule('branch:7',1,35,(7,),('B',),None,'CONFIRMABLE');rs[r.id]=r
branch,_,_,_=transition(fork,rs,'branch-v3');verify(branch,full(rs,'branch-v3','v3'));oracle(branch)
old_head=current
def publish_guard(expected_parent,new):
    global current
    if current.release!=expected_parent or new.parent!=expected_parent:return False
    current=new;return True
assert not publish_guard('v3',branch)
assert current is old_head
# Reverify ALL history against original immutable config and the initial digest:
# this checks actual historical data after every later edit, not only version numbers.
history_results=[]
for name,s in history.items():
    exp=full(s.rules,name,s.parent)
    verify(s,exp)
    assert signature(s)==signatures[name]
    history_results.append({'release':name,'receipts_equal':N,'summaries_equal':D,'reverse_equal':True,'digest_equal':True})
assert raw_sha()==before_signature
unique_blocks=len({id(block) for s in history.values() for block in s.blocks})
result=dict(source_count=N,domain_count=D,main_releases=len(results),historical_snapshots=len(history),replay=history_results,stale_branch_rejected=True,branch_isolated=True,source_digest_unchanged=True,unique_receipt_blocks=unique_blocks,all_full_copy_blocks=len(history)*D,process_peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,results=results)
pathlib.Path(__file__).with_name('continuous_results.json').write_text(json.dumps(result,indent=2))
print(json.dumps({k:v for k,v in result.items() if k not in ('results','replay')},ensure_ascii=False))
