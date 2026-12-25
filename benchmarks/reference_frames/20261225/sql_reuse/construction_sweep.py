"""Isolate construction+invalidation cost; no execution or SQL engine time."""
import json, random, time, statistics, gc
from pathlib import Path
from benchmark import SHAPES, Builder, verify, deep_size
N=3000
RATES=[0,1,10,30,50,75,90,100]
MODES=['fresh','components','fragment','template']
def main():
    rng=random.Random(20261225)
    order=list(range(N));rng.shuffle(order)
    pairs=[(d,s) for d in range(N) for s in SHAPES];rng.shuffle(pairs)
    base=[(d,s,0,False) for d,s in pairs]
    data={}
    for rate in RATES:
        changed=set(order[:N*rate//100])
        new=[(d,s,int(d in changed),d in changed) for d,s in pairs]
        measurements={m:[] for m in MODES}
        for i in range(4):
            for m in MODES[i%4:]+MODES[:i%4]:
                b=Builder(m)
                for sig in base: assert verify(b.build(sig),sig)
                hits=b.hits; misses=b.misses
                gc.collect()
                t=time.perf_counter_ns()
                evicted=b.invalidate(changed)
                t1=time.perf_counter_ns()
                for sig in new:
                    p=b.build(sig)
                    if not verify(p,sig): raise AssertionError('bad signature')
                t2=time.perf_counter_ns()
                measurements[m].append(dict(total_ms=(t2-t)/1e6,invalidate_ms=(t1-t)/1e6,
                        build_ms=(t2-t1)/1e6,hits=b.hits-hits,misses=b.misses-misses,evicted=evicted,
                        bytes=deep_size((b.fragments,b.templates))))
        data[str(rate)]={m: {'runs':v,'median_total_ms':statistics.median(x['total_ms'] for x in v),
                      'median_build_ms':statistics.median(x['build_ms'] for x in v)} for m,v in measurements.items()}
        print(rate,{m:round(v['median_total_ms'],2) for m,v in data[str(rate)].items()},flush=True)
    Path('construction_sweep.json').write_text(json.dumps({'domains':N,'logical_table_identifiers':3*N,
        'constructs_per_arm_per_repeat':len(pairs),'repeats':4,'results':data},indent=2)+'\n')
if __name__=='__main__':main()
