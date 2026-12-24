"""Isolated, synthetic experiment; no deployed rule or learned embedding.
Uses the upstream Graph and BitmapGraph. Exact hash-feature vector keys,
not semantic kNN or end-to-end RAG. All raw sources remain unchanged.
"""
import sys, pathlib, json, hashlib, time, resource, collections, random, statistics
sys.path.insert(0,str(pathlib.Path(__file__).parent/'repo'/'prototype'))
from graph_query import Graph
from sklearn.feature_extraction.text import HashingVectorizer

N=27000
SHARD_SIZE=90
AFFECTED={0,101,299}
rng=random.Random(20261224)
def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def tic(): return time.perf_counter()
def ms(t): return (time.perf_counter()-t)*1000
raw={}
group_ids={}
for g in range(N):
    ids=[]
    for r in ('A','B'):
        # A and B intentionally share human-readable version and projected title.
        payload=json.dumps(dict(group=g,source_revision=r,human_version="3.3",title=f"facility routine_{g//10}",clause=("STAGE_FOR_REVIEW" if r=='A' else "ELIGIBLE_TO_CONFIRM")),sort_keys=True)
        k=sha(payload)
        raw[k]=payload
        ids.append(k)
    group_ids[g]=tuple(ids)
hash_before=sha(''.join(raw.values()))
keys=list(raw)
t=tic()
vec=HashingVectorizer(n_features=2**20,alternate_sign=False,norm=None,dtype='float32',token_pattern=r'(?u)\b\w+\b')
arr=vec.transform(json.loads(raw[k])['title'] for k in keys).tocsr()
encode_ms=ms(t)
# Exact encoded vector signature, verified against actual sparse row indices and counts.
def key(i):
    lo,hi=arr.indptr[i:i+2]
    return 'v:'+','.join(f'{int(j)}={int(v)}' for j,v in zip(arr.indices[lo:hi],arr.data[lo:hi]))
codes=dict(zip(keys,(key(i) for i in range(len(keys)))))
assert all(codes[a]==codes[b] for a,b in group_ids.values())
# Genuine distinct raw IDs can share one computed vector encoding.
global_posts=collections.defaultdict(set); overwrite={}
for k in keys:
    global_posts[codes[k]].add(k)
    overwrite[codes[k]]=k
assert sum(map(len,global_posts.values()))==len(raw)

def build_shard(shard, revised):
    objects={}
    for g in range(shard*SHARD_SIZE,(shard+1)*SHARD_SIZE):
        for k in group_ids[g]:
            doc=json.loads(raw[k])
            # Old view intentionally collapses action. New view reads original clause.
            action=doc['clause'] if revised and shard in AFFECTED else 'LOCATION_CANDIDATE'
            objects[k]={'kind':'source','aliases':[codes[k],f'group:{g}',f'rev:{doc["source_revision"]}'],'action':action,'raw_ref':k}
    graph=Graph({'release':'isolated-ref-v2' if revised else 'isolated-ref-v1','objects':objects,'edges':[]})
    _=graph.bitmap
    return graph

def full(revised):
    return {s:build_shard(s,revised) for s in range(N//SHARD_SIZE)}

def lookup(graph,code,g,rev=None):
    idx=graph.bitmap
    mask=idx.postings.get(('alias','source',code),0)&idx.postings.get(('alias','source',f'group:{g}'),0)
    if rev is not None: mask &= idx.postings.get(('alias','source',f'rev:{rev}'),0)
    return idx.decode(mask)

t=tic();old=full(False);old_build_ms=ms(t)
# All groups, not samples, checked before sampling. Compare return sets and action
# to independently generated fixture expectations, not cache-derived output.
t=tic()
coarse=0; precise=0; missing_revision=0; overwrite_correct=0
for g,(a,b) in group_ids.items():
    gr=old[g//SHARD_SIZE]
    actual=lookup(gr,codes[a],g)
    coarse+=set(actual)=={a,b}
    missing_revision+=len(actual)==2
    for rev,k in [('A',a),('B',b)]:
        precise+=lookup(gr,codes[k],g,rev)==(k,)
        overwrite_correct+=overwrite[codes[k]]==k
lookup_ms=ms(t)
# Same encoded candidate set, equal access; top-k merely truncates tied scores.
top5={c:set(sorted(ids)[:5]) for c,ids in global_posts.items()}
top5_recall=sum(k in top5[codes[k]] for k in keys)
symbol_posts=collections.defaultdict(set)
for k in keys: symbol_posts[json.loads(raw[k])['title']].add(k)
symbol_title_recall=sum(k in symbol_posts[json.loads(raw[k])['title']] for k in keys)
vector_all_recall=sum(k in global_posts[codes[k]] for k in keys)
# Scope BEFORE truncation returns both sources; no permission or current-revision
# authority is conferred by retrieval itself.
assert vector_all_recall==symbol_title_recall==len(raw)

assert (coarse,precise,missing_revision)==(N,2*N,N)
# Repeat separate full and partial rebuild on same snapshot. Only 3 shards have a
# registered reference change. Shard-level sharing preserves untouched graph objects.
t=tic();complete=full(True);full_ms=ms(t)
t=tic();partial=dict(old)
for s in AFFECTED: partial[s]=build_shard(s,True)
partial_ms=ms(t)
assert sha(''.join(raw.values()))==hash_before
assert all(partial[s] is old[s] for s in old if s not in AFFECTED)
# Independently timed rebuild repeats on the same frozen inputs, no accumulating
# trial counts. Calls allocate new graph objects and retain no extra snapshots.
full_repeats=[full_ms]; local_repeats=[partial_ms]
for _ in range(4):
    t=tic(); temp=full(True); full_repeats.append(ms(t)); del temp
    t=tic(); temp=dict(old)
    for s0 in AFFECTED: temp[s0]=build_shard(s0,True)
    local_repeats.append(ms(t)); del temp
full_equal=0; old_unchanged=0; changed_correct=0; untouched_correct=0
for g,(a,b) in group_ids.items():
    s=g//SHARD_SIZE
    for rev,k in [('A',a),('B',b)]:
        got=lookup(partial[s],codes[k],g,rev)
        expected='STAGE_FOR_REVIEW' if rev=='A' else 'ELIGIBLE_TO_CONFIRM'
        if s not in AFFECTED: expected='LOCATION_CANDIDATE'
        full_equal+=got==lookup(complete[s],codes[k],g,rev) and partial[s].node(k)==complete[s].node(k)
        old_unchanged+=old[s].node(k)['action']=='LOCATION_CANDIDATE'
        correct=got==(k,) and partial[s].node(k)['action']==expected
        if s in AFFECTED: changed_correct+=correct
        else: untouched_correct+=correct
assert full_equal==old_unchanged==2*N
assert changed_correct==len(AFFECTED)*SHARD_SIZE*2
assert untouched_correct==2*N-changed_correct
# Negative control: an incomplete impact declaration omits one changed shard.
# Compare the intentionally missed scope with the full rebuild, not an invented
# expected failure alone. No modification to either successful release.
omitted=min(AFFECTED)
wrong=dict(partial);wrong[omitted]=old[omitted]
omitted_mismatch=sum(wrong[g//SHARD_SIZE].node(k)!=complete[g//SHARD_SIZE].node(k)
                     for g,ids in group_ids.items() for k in ids)
assert omitted_mismatch==SHARD_SIZE*2
sample=[]
for g in [rng.randrange(s*SHARD_SIZE,(s+1)*SHARD_SIZE) for s in sorted(AFFECTED)]+[rng.randrange(90,180)]:
    a,b=group_ids[g];s=g//SHARD_SIZE
    sample.append(dict(group=g,shard=s,vector_key=codes[a],raw_sha=[a,b],old_actions=[old[s].node(k)['action'] for k in (a,b)],new_actions=[partial[s].node(k)['action'] for k in (a,b)],global_candidates=len(global_posts[codes[a]])))
result=dict(raw_sources=len(raw),groups=N,shards=N//SHARD_SIZE,unique_vector_codes=len(global_posts),encoded_csr_bytes=arr.data.nbytes+arr.indices.nbytes+arr.indptr.nbytes,vector_encode_ms=encode_ms,scalar_overwrite_recoveries=overwrite_correct,coarse_pair_recoveries=coarse,scoped_revision_recoveries=precise,unknown_revision_kept_both=missing_revision,old_build_ms=old_build_ms,combined_lookup_ms=lookup_ms,full_rebuild_ms=full_ms,local_rebuild_ms=partial_ms,rebuilt_shards=len(AFFECTED),rebuilt_sources=changed_correct,unaffected_sources=untouched_correct,local_vs_full_equal=full_equal,old_view_unchanged=old_unchanged,omitted_scope_mismatches=omitted_mismatch,raw_digest_unchanged=True,top5_tied_recall=top5_recall,exact_symbol_title_recall=symbol_title_recall,vector_full_posting_recall=vector_all_recall,distinct_symbol_titles=len(symbol_posts),full_rebuild_median_ms=statistics.median(full_repeats),local_rebuild_median_ms=statistics.median(local_repeats),full_rebuild_repeats_ms=full_repeats,local_rebuild_repeats_ms=local_repeats,max_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,sample=sample)
pathlib.Path(__file__).with_name('result.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
