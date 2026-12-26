"""Replay the continuous-release experiment using the shared publication engine.

The original standalone implementation and observations are preserved at be9620c.
"""
import json, pathlib, random, resource
from dataclasses import replace
import engine as E

E.init_sources(E.generate_raw())
from engine import (D, N, rules, Rule, raw_sha, full, signature, change_set,
                    candidate, transition, verify, oracle, changed_mask, tic, ms)

assert N == 54000
before_signature = raw_sha()
base = full(rules, 'v0', None)
history = {'v0': base}
signatures = {'v0': signature(base)}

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
