"""Independent fallback / three-role control experiment. Stdlib, synthetic data.
Design reference: guide-driven-tool-framework@bab611442bc3893df6cae5e0a0ea93530fc86c93.
Verifier parses the ACTUAL generated SQL, but deliberately supports only a closed grammar,
not arbitrary SQL or a general AST equivalence prover. No real MCP/LLM/RAG/identity system.
"""
from dataclasses import dataclass,replace
from collections import Counter
from pathlib import Path
import argparse,json,random,re,sqlite3,time,platform

@dataclass(frozen=True)
class Req:
    domain:int
    case:str
    shape:str
    month:int=1
    branch:str='N'

@dataclass(frozen=True)
class Authority:
    revision:int
    refs:dict
    global_refs:tuple
    amount_refs:tuple
    count_refs:tuple

@dataclass(frozen=True)
class Candidate:
    revision:int
    sql:str
    params:tuple

def names(d):return tuple(f'{x}_{d:04d}' for x in ('invoice','attachment','vendor'))

def knowledge(q):
    # One approved source. Each tuple encodes operation, field/relation, value.
    refs={'month':('param','month','month'),'branch':('param','branch','branch'),
          'nonrefund':('eq','refund',0),'active':('eq','active',1),
          'attachment':('exists','attachment','valid'),'vendor':('exists','vendor','active')}
    common=('month','branch','nonrefund')
    amount=('active',)+((q.shape,) if q.shape in ('attachment','vendor') else ())
    if q.case=='authority_missing':refs.pop('active')
    if q.case=='authority_conflict':
        refs['refund_only']=('eq','refund',1);common+=('refund_only',)
    if q.case=='authority_consistent_wrong':
        refs['active']=('eq','active',0)
    return Authority(2,refs,common,amount,())

def inspect(a):
    # Inspect validates source referential closure and contradictions for each metric.
    for ids in (a.global_refs+a.amount_refs,a.global_refs+a.count_refs):
        eq={}
        for key in ids:
            if key not in a.refs:return 'MISSING_KNOWLEDGE'
            op,field,val=a.refs[key]
            if op=='eq':
                if field in eq and eq[field]!=val:return 'CONFLICTING_KNOWLEDGE'
                eq[field]=val
    return 'READY'

def make_db(n):
    db=sqlite3.connect(':memory:',cached_statements=0)
    fixture=[]
    for d in range(n):
        i,a,v=names(d)
        db.executescript(f"""
        CREATE TABLE {i}(id INTEGER PRIMARY KEY,amount INTEGER,active INTEGER,refund INTEGER,month INTEGER,branch TEXT,vendor_id INTEGER);
        CREATE TABLE {a}(id INTEGER PRIMARY KEY,invoice_id INTEGER,valid INTEGER);
        CREATE TABLE {v}(id INTEGER PRIMARY KEY,active INTEGER);
        """)
        # even domains contain disabled nonrefund documents; odd domains have none.
        inv=[(j,100+j*17+d%29,int((j%4!=2) or d%2==1),int(j%5==0),1,'N' if j%3!=0 else 'S',1+(j+d)%6)
             for j in range(1,25)]
        att=[(j*4+k,j,1 if k<2 else 0) for j in range(1,25) for k in range(j%4)]
        vendor=[(j,int((j+d)%3!=0)) for j in range(1,7)]
        db.executemany(f'INSERT INTO {i} VALUES (?,?,?,?,?,?,?)',inv)
        db.executemany(f'INSERT INTO {a} VALUES (?,?,?)',att)
        db.executemany(f'INSERT INTO {v} VALUES (?,?)',vendor)
        fixture.append((inv,att,vendor))
    db.commit();db.execute('PRAGMA query_only=ON');return db,fixture

def propose(q,a,fault=None):
    # Both cached and fresh planning use this SAME translator.
    i,at,v=names(q.domain); params=[]
    def atom(rule_id):
        op,field,val=a.refs[rule_id]
        if op=='param':
            params.append(q.month if val=='month' else q.branch)
            return f'i.{field}=?'
        if op=='eq':return f'i.{field}={val}'
        if field=='attachment':
            return f'EXISTS (SELECT 1 FROM {at} t WHERE t.invoice_id=i.id AND t.valid=1)'
        if field=='vendor':
            return f'EXISTS (SELECT 1 FROM {v} t WHERE t.id=i.vendor_id AND t.active=1)'
        raise ValueError(field)
    common=list(a.global_refs);local=list(a.amount_refs);rev=a.revision
    if fault=='stale_revision':rev-=1
    if fault=='missing_refund':common.remove('nonrefund')
    if fault=='flatten':
        common+=local;local=[]
    if fault=='wrong_table':i=names((q.domain+1)%3000)[0]
    if fault=='drop_relation':local=[x for x in local if x!='attachment']
    amount_cond=' AND '.join(atom(x) for x in local)
    amount='CASE WHEN '+amount_cond+' THEN i.amount END' if local else 'i.amount'
    if fault=='reorder':common.reverse()
    where=' AND '.join(atom(x) for x in common)
    source=i+' i'
    if fault=='join_fanout':
        source+=f' JOIN {at} t ON t.invoice_id=i.id AND t.valid=1'
    sql=f'SELECT COALESCE(SUM({amount}),0) AS amount, COUNT(DISTINCT i.id) AS count FROM {source} WHERE {where}'
    return Candidate(rev,sql,tuple(params))

# Verifier reads emitted SQL structure, NOT builder's rule labels or plan representation.
# Supported SELECT shape is sum (possibly CASE) plus distinct invoice count and a single
# base table, with closed eq/param/EXISTS atoms. Full regex match rejects unsupported syntax.
GRAMMAR=re.compile(r'^SELECT COALESCE\(SUM\((?:(?:CASE WHEN (?P<local>.+?) THEN i\.amount END)|i\.amount)\),0\) AS amount, COUNT\(DISTINCT i\.id\) AS count FROM (?P<table>invoice_[0-9]{4}) i WHERE (?P<global>.+)$')
ATOM=re.compile(r'(?:i\.(?P<field>month|branch|refund|active)=(?P<val>\?|[01])|EXISTS \(SELECT 1 FROM (?P<target>attachment_[0-9]{4}|vendor_[0-9]{4}) t WHERE (?P<relation>t\.invoice_id=i\.id AND t\.valid=1|t\.id=i\.vendor_id AND t\.active=1)\))')

def decode_predicates(raw,domain):
    # Tokenize conjunctions while preserving EXISTS's internal AND.
    if raw is None or raw=='':return []
    pos=0;atoms=[]
    while pos<len(raw):
        m=ATOM.match(raw,pos)
        if not m:raise ValueError('UNSUPPORTED_PREDICATE')
        if m['field']:
            fld=m['field'];val=m['val']
            if val=='?':atoms.append(('param',fld,fld))
            else:atoms.append(('eq',fld,int(val)))
        else:
            _,att,ven=names(domain)
            if m['target']==att and m['relation']=='t.invoice_id=i.id AND t.valid=1':
                atoms.append(('exists','attachment','valid'))
            elif m['target']==ven and m['relation']=='t.id=i.vendor_id AND t.active=1':
                atoms.append(('exists','vendor','active'))
            else:raise ValueError('RELATION_SCOPE')
        pos=m.end()
        if pos==len(raw):break
        if raw[pos:pos+5]!=' AND ':raise ValueError('UNSUPPORTED_CONNECTIVE')
        pos+=5
        if pos==len(raw):raise ValueError('TRAILING_CONNECTIVE')
    return atoms

def verify(q,a,c):
    if c.revision!=a.revision:return 'STALE'
    m=GRAMMAR.fullmatch(c.sql)
    if not m:return 'UNSUPPORTED_SQL_SHAPE'
    if m['table']!=names(q.domain)[0]:return 'WRONG_TABLE'
    try:
        gl=decode_predicates(m['global'],q.domain)
        lo=decode_predicates(m['local'],q.domain)
    except ValueError as e:return str(e)
    # Independent source read, not proposer-generated plan/control receipt.
    want_global=Counter(a.refs[k] for k in a.global_refs)
    want_amount=Counter(a.refs[k] for k in a.amount_refs)
    want_count=Counter(a.refs[k] for k in a.count_refs)
    if Counter(gl)!=want_global:return 'GLOBAL_SCOPE_MISMATCH'
    if Counter(lo)!=want_amount:return 'AMOUNT_SCOPE_MISMATCH'
    # Grammar fixes COUNT(DISTINCT i.id) with no local filter; its scope is global.
    if want_count:return 'COUNT_SCOPE_UNSUPPORTED'
    # Compare the ACTUAL bound parameters in SQL order, not stale cached grant values.
    want_params=tuple(q.month if x[2]=='month' else q.branch for x in lo+gl if x[0]=='param')
    if c.params!=want_params:return 'BINDING_MISMATCH'
    return 'APPROVED'

def oracle(q,data):
    # External, independently specified intended meaning; does not read approved rules.
    inv,att,vendor=data[q.domain]
    rows=[r for r in inv if r[4]==q.month and r[5]==q.branch and r[3]==0]
    amount=[r for r in rows if r[2]==1]
    if q.shape=='attachment':
        good={r[1] for r in att if r[2]};amount=[r for r in amount if r[0] in good]
    if q.shape=='vendor':
        good={r[0] for r in vendor if r[1]};amount=[r for r in amount if r[6] in good]
    return (sum(r[1] for r in amount),len({r[0] for r in rows}))

CASES={
 'clean_cached':('mixed',None,None),
 'clean_reordered':('vendor','reorder',None),
 'cache_missing':('mixed','absent',None),
 'cache_stale':('mixed','stale_revision',None),
 'cache_forged_current':('mixed','missing_refund',None),
 'cache_flattened':('mixed','flatten',None),
 'cache_lost_relation':('attachment','drop_relation',None),
 'shared_flatten':('mixed','flatten','flatten'),
 'shared_bad_join':('attachment','join_fanout','join_fanout'),
 'authority_missing':('mixed',None,None),
 'authority_conflict':('mixed',None,None),
 'authority_consistent_wrong':('mixed',None,None),
 'revoked_after_verify':('mixed',None,None)
}

def service(q,db,a,cache):
    r={'proposals':0,'verifications':0,'sql_calls':0,'fresh':0,'review_rejections':[]}
    checked=inspect(a)
    if checked!='READY':return {**r,'disposition':checked,'result':None}
    _,cache_fault,fresh_fault=CASES[q.case]
    # Previously prepared immutable artifact, taken from a populated cache.
    # It is NOT exempt from independent review.
    cached=cache.get((q.domain,q.case))
    if cached is not None:
        r['proposals']+=1;r['verifications']+=1
        check=verify(q,a,cached)
        if check=='APPROVED':chosen=cached
        else:r['review_rejections'].append(check);chosen=None
    else:chosen=None
    if chosen is None:
        r['fresh']+=1;r['proposals']+=1;r['verifications']+=1
        fresh=propose(q,a,fresh_fault)
        check=verify(q,a,fresh)
        if check!='APPROVED':
            r['review_rejections'].append(check)
            return {**r,'disposition':'STOP_AFTER_FRESH_REJECT','result':None}
        chosen=fresh
    # Mock current access gate is independent of plan review. Check AFTER verification.
    allowed=q.case!='revoked_after_verify'
    if not allowed:return {**r,'disposition':'DENIED_AT_EXECUTE','result':None}
    r['sql_calls']+=1
    got=tuple(db.execute(chosen.sql,chosen.params).fetchone())
    return {**r,'disposition':'RECOVERED' if r['fresh'] else 'CONFIRMED','result':got}

def expected_disposition(c):
    if c=='authority_missing':return 'MISSING_KNOWLEDGE'
    if c=='authority_conflict':return 'CONFLICTING_KNOWLEDGE'
    if c.startswith('shared_'):return 'STOP_AFTER_FRESH_REJECT'
    if c=='revoked_after_verify':return 'DENIED_AT_EXECUTE'
    if c.startswith('cache_'):return 'RECOVERED'
    return 'CONFIRMED'

def main(n):
    t=time.perf_counter();db,data=make_db(n);setup=time.perf_counter()-t
    rng=random.Random(20261225)
    qs=[Req(d,c,shape) for d in range(n) for c,(shape,_,_) in CASES.items()];rng.shuffle(qs)
    # Build authorities and prepare the cache BEFORE the request batch starts.
    # Missing/conflicting current authorities deliberately have an OLD valid cached
    # artifact: it must not bypass Inspect. Fault injections modify prepared artifacts.
    authorities={(q.domain,q.case):knowledge(q) for q in qs}
    cache={}
    for q in qs:
        key=(q.domain,q.case);a=authorities[key];fault=CASES[q.case][1]
        if fault=='absent':continue
        if inspect(a)!='READY':
            a=knowledge(replace(q,case='clean_cached'))
            artifact=propose(q,a,'stale_revision')
        else:artifact=propose(q,a,fault)
        cache[key]=artifact
    results={c:Counter() for c in CASES};samples={}
    for q in qs:
        r=service(q,db,authorities[(q.domain,q.case)],cache);p=results[q.case]
        intended=oracle(q,data)
        correct=r['disposition']==expected_disposition(q.case)
        p['requests']+=1;p['disposition_'+r['disposition']]+=1;p['wrong_disposition']+=not correct
        for k in ('proposals','verifications','sql_calls','fresh'):p[k]+=r[k]
        for why in r['review_rejections']:p['rejected_'+why]+=1
        if r['result'] is not None:
            p['executed_matches_external_oracle']+=r['result']==intended
            p['executed_differs_external_oracle']+=r['result']!=intended
        if q.domain==0:samples[q.case]={'receipt':r,'external_oracle':intended}
        assert correct,(q,r)
        if q.case!='authority_consistent_wrong' and r['result'] is not None:assert r['result']==intended,(q,r,intended)
        if r['disposition'].startswith(('STOP','DENIED','MISSING','CONFLICTING')):assert r['sql_calls']==0
    # Independent counterfactual cohorts: only execute deliberately invalid SQL on synthetic fixtures.
    controls={}
    for case,fault in [('shared_flatten','flatten'),('shared_bad_join','join_fanout')]:
        stats=Counter();examples={}
        for d in range(n):
            q=Req(d,case,CASES[case][0]);a=knowledge(q)
            c=propose(q,a,fault)
            rejection=verify(q,a,c);assert rejection!='APPROVED'
            actual=tuple(db.execute(c.sql,c.params).fetchone());want=oracle(q,data)
            stats['attempts']+=1;stats['structurally_rejected']+=1
            key='same_result' if actual==want else 'different_result'
            stats[key]+=1
            if key not in examples:examples[key]={'domain':d,'wrong_sql':c.sql,'would_return':actual,'correct':want,'why_rejected':rejection}
        controls[case]={'counts':dict(stats),'samples':examples}
    # Extra negative controls: same SQL but stale parameters; table name corrupted.
    controls['binding_and_table']={}
    for fault in ('binding','table'):
        count=Counter()
        for d in range(n):
            q=Req(d,'clean_cached','mixed');a=knowledge(q);c=propose(q,a)
            if fault=='binding':c=replace(c,params=(1,'S'))
            else:c=replace(c,sql=c.sql.replace(names(d)[0],names((d+1)%n)[0]))
            count['attempts']+=1;count['rejected']+=verify(q,a,c)!='APPROVED'
        controls['binding_and_table'][fault]=dict(count)
    output={'physical_tables':db.execute("select count(*) from sqlite_master where type='table'").fetchone()[0],
        'rows':sum(sum(map(len,r)) for r in data),'domains':n,'setup_s':setup,'prepared_cache_entries':len(cache),
        'cohorts':{k:dict(v) for k,v in results.items()},'counterfactuals':controls,'samples_domain_0':samples,
        'python':platform.python_version(),'sqlite':sqlite3.sqlite_version}
    Path('results.json').write_text(json.dumps(output,indent=2,ensure_ascii=False)+'\n')
    print('DONE',output['physical_tables'],output['rows'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--domains',type=int,default=3000);a=p.parse_args();main(a.domains)
