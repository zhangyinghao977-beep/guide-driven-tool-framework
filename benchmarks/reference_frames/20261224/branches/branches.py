"""DLC-style independent projected branch files and controlled three-way merge.
Application-scope simulation, not Git sparse checkout or production identity.
Uses actual SQLite storage + shared Graph/BitmapGraph engine.
"""
import json,sqlite3,tempfile,pathlib,time,statistics,random,subprocess,sys
from dataclasses import asdict,replace
from concurrent.futures import ThreadPoolExecutor
import engine as E
import durable as D
class Reject(Exception):
    pass
def reject(reason):raise Reject(reason)
def init_main(path):
    D.init(path); c=D.con(path); D.load_sources(c)
    c.executescript("""
    CREATE TABLE branch_acl(branch TEXT PRIMARY KEY,author TEXT NOT NULL,base TEXT NOT NULL REFERENCES releases(id),domain INTEGER NOT NULL,active INTEGER NOT NULL);
    CREATE TABLE branch_commits(branch TEXT NOT NULL,commit_id TEXT PRIMARY KEY,base TEXT NOT NULL,patch TEXT NOT NULL,author TEXT NOT NULL);
    CREATE TABLE merge_constraint(id TEXT PRIMARY KEY,domain_a INTEGER NOT NULL,domain_b INTEGER NOT NULL,max_confirmable INTEGER NOT NULL);
    CREATE TABLE merge_log(release TEXT NOT NULL REFERENCES releases(id),commit_id TEXT NOT NULL REFERENCES branch_commits(commit_id),PRIMARY KEY(release,commit_id));
    """)
    return c
def register(c,bid,domain,author='editor',base='v0'):
    c.execute('INSERT INTO branch_acl VALUES(?,?,?,?,1)',(bid,author,base,domain))
def auth(c,bid,author):
    r=c.execute('SELECT base,domain,author,active FROM branch_acl WHERE branch=?',(bid,)).fetchone()
    if not r or r[2]!=author or r[3]!=1:reject('BRANCH_SCOPE_DENIED')
    return r[0],r[1]
def release_rules(c,rel):
    x=c.execute('SELECT rules FROM releases WHERE id=?',(rel,)).fetchone()
    if not x:reject('MISSING_BASE')
    return {r['id']:D.rule_from(r) for r in json.loads(x[0])}
def export(c,path,bid,author):
    base,d=auth(c,bid,author)
    rs=release_rules(c,base)
    visible={k:r for k,r in rs.items() if r.domains==(d,)}
    rows=c.execute('SELECT id,domain,typ,site,evidence FROM raw WHERE domain=? ORDER BY id',(d,)).fetchall()
    b=sqlite3.connect(path)
    b.executescript("""
    CREATE TABLE manifest(branch TEXT,base TEXT,domain INTEGER);
    CREATE TABLE raw(id TEXT PRIMARY KEY,domain INTEGER,typ TEXT,site TEXT,evidence TEXT);
    CREATE TABLE rules(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
    CREATE TABLE patch(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
    """)
    b.execute('INSERT INTO manifest VALUES(?,?,?)',(bid,base,d))
    b.executemany('INSERT INTO raw VALUES(?,?,?,?,?)',rows)
    b.executemany('INSERT INTO rules VALUES(?,?)',[(k,D.j(asdict(v))) for k,v in visible.items()])
    b.commit();b.close()
def local_edit(path,target_kind='special',action='REVIEW'):
    # Actual separate process; only projected branch path is passed.
    worker=pathlib.Path(__file__).with_name('branch_editor.py')
    res=subprocess.run([sys.executable,str(worker),str(path),target_kind,action],capture_output=True,text=True,timeout=15)
    assert res.returncode==0,res.stderr
    out=json.loads(res.stdout)
    out['local_receipts']={k:tuple(v) for k,v in out['local_receipts'].items()}
    return out
def validate_patch(c,bid,author,base,patch):
    assigned,d=auth(c,bid,author)
    if base!=assigned:reject('UNTRUSTED_BASE')
    br=release_rules(c,base)
    if not patch:reject('EMPTY_COMMIT')
    for k,raw in patch.items():
        orig=br.get(k)
        if orig is None or orig.domains!=(d,) or k.startswith('base:'):reject('OBJECT_SCOPE_DENIED')
        new=D.rule_from(dict(raw))
        if new.id!=k or new.domains!=(d,):reject('WRITE_SCOPE_DENIED')
        if new.rev!=orig.rev+1:reject('INVALID_REVISION')
        try:E.scope(new)
        except ValueError:reject('UNKNOWN_SCOPE')
    return br
def stage(c,bid,author,base,patch):
    validate_patch(c,bid,author,base,patch)
    cid=D.digest(D.j([bid,author,base,patch]))
    c.execute('INSERT OR IGNORE INTO branch_commits VALUES(?,?,?,?,?)',(bid,cid,base,D.j(patch),author))
    return cid
def check_registered_constraints(c,new):
    for d1,d2,limit in c.execute('SELECT domain_a,domain_b,max_confirmable FROM merge_constraint'):
        total=sum(new.summaries[d][E.ACTIONS.index('CONFIRMABLE')] for d in (d1,d2))
        if total>limit:reject('COMBINED_RULE_CONSTRAINT')
def merge(c,commit_ids,publisher,release,dry=False):
    # Server-side role fixture; stage is not merge. Main is checked, not
    # overwritten by a full branch copy. Atomic CAS under the write transaction.
    if publisher!='maintainer':reject('MERGE_DENIED')
    expected=D.head(c);old=D.load(c,expected);rs=dict(old.rules)
    for cid in commit_ids:
        row=c.execute('SELECT branch,base,patch,author FROM branch_commits WHERE commit_id=?',(cid,)).fetchone()
        if not row:reject('UNKNOWN_COMMIT')
        bid,base,patch,author=row;patch=json.loads(patch)
        br=validate_patch(c,bid,author,base,patch)
        for k,raw in patch.items():
            proposed=D.rule_from(dict(raw))
            if rs.get(k)!=br.get(k) and rs.get(k)!=proposed:reject('THREE_WAY_CONFLICT')
            rs[k]=proposed
    new,n,mode,rebuilt=E.transition(old,rs,release)
    E.verify(new,E.full(rs,release,old.release));E.oracle(new)
    check_registered_constraints(c,new)
    if dry:return new
    c.execute('BEGIN IMMEDIATE')
    try:
        if D.head(c)!=expected:reject('STALE_MAIN')
        # Recheck current branch ACL now under transaction.
        for cid in commit_ids:
            bid,base,patch,author=c.execute('SELECT branch,base,patch,author FROM branch_commits WHERE commit_id=?',(cid,)).fetchone()
            validate_patch(c,bid,author,base,json.loads(patch))
        check_registered_constraints(c,new)
        blocks=D.save_snapshot(c,new,old)
        c.executemany('INSERT INTO merge_log VALUES(?,?)',[(release,cid) for cid in commit_ids])
        c.execute('UPDATE head SET release=? WHERE id=1 AND release=?',(release,expected));c.commit()
    except BaseException:c.rollback();raise
    return {'release':release,'parent':expected,'commits':len(commit_ids),'impact_candidates':n,'new_blocks':blocks,'mode':mode,'rebuilt_domains':rebuilt}
def expect(reason,fn):
    try:fn()
    except Reject as e:assert str(e)==reason,(reason,str(e));return reason
    raise AssertionError('accepted '+reason)
def create_edit(c,root,bid,d,typ='special',action='REVIEW'):
    owner='author:'+bid;register(c,bid,d,owner)
    path=root/(bid+'.sqlite3');export(c,path,bid,owner)
    item=local_edit(path,typ,action)
    return stage(c,bid,owner,item['base'],item['patch']),item

def run():
    root=pathlib.Path(tempfile.mkdtemp(prefix='branch_run_',dir=pathlib.Path(__file__).parent))
    path=root/'main.sqlite3';c=init_main(path)
    t=time.perf_counter()
    paths=[]
    for d in range(E.D):
        bid=f'branch_{d:03}';owner=f'editor:{d}'
        register(c,bid,d,owner)
        p=root/(bid+'.sqlite3');export(c,p,bid,owner);paths.append(p)
    export_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter()
    # Independent editors operate on exact disjoint local DBs concurrently.
    with ThreadPoolExecutor(max_workers=12) as pool:
        edits=list(pool.map(local_edit,paths))
    edit_ms=(time.perf_counter()-t)*1000
    assert len(edits)==300 and {e['domain'] for e in edits}==set(range(E.D))
    cids=[stage(c,e['bid'],f"editor:{e['domain']}",e['base'],e['patch']) for e in edits]
    assert D.head(c)=='v0' # branch edits and separate stage don't publish
    base_sig=E.signature(D.load(c,'v0'))
    merged=[]
    for i in range(10):
        t=time.perf_counter();m=merge(c,cids[i*30:(i+1)*30],'maintainer',f'main_{i+1}')
        m['elapsed_ms']=(time.perf_counter()-t)*1000;merged.append(m)
        print('merge',i+1,m['parent'],flush=True)
    final=D.load(c,D.head(c));oracle=E.full(final.rules,final.release,final.parent);E.verify(final,oracle)
    # Verify ALL branch-local outputs against final authoritative view.
    matched=sum(final.get(E.idx.positions[k])==receipt for e in edits for k,receipt in e['local_receipts'].items())
    assert matched==54000
    assert E.signature(D.load(c,'v0'))==base_sig
    assert c.execute('SELECT COUNT(*) FROM merge_log').fetchone()[0]==300
    history_names=[r[0] for r in c.execute('SELECT id FROM releases')]
    for name in history_names:
        s=D.load(c,name);E.verify(s,E.full(s.rules,name,s.parent));E.oracle(s)
    assert not c.execute('PRAGMA foreign_key_check').fetchall()
    c.close()
    # Independent conflict fixture on fresh baseline, no accumulated counts.
    negpath=root/'negative.sqlite3';n=init_main(negpath)
    before=E.signature(D.load(n,'v0'))
    ca,ea=create_edit(n,root,'cap_a',7,'override','CONFIRMABLE')
    cb,eb=create_edit(n,root,'cap_b',8,'override','CONFIRMABLE')
    n.execute("INSERT INTO merge_constraint VALUES('shared_cap',7,8,100)")
    sa=merge(n,[ca],'maintainer','dry_a',True)
    sb=merge(n,[cb],'maintainer','dry_b',True)
    def confirm(s):return sum(s.summaries[d][E.ACTIONS.index('CONFIRMABLE')] for d in (7,8))
    old=D.load(n,'v0')
    # Independent diagnostic only, no publish path bypass.
    combined_rules=dict(old.rules)
    for item in (ea,eb):
        combined_rules.update({k:D.rule_from(dict(v)) for k,v in item['patch'].items()})
    combined=E.full(combined_rules,'diagnostic_only','v0')
    assert (confirm(old),confirm(sa),confirm(sb),confirm(combined))==(60,90,90,120)
    rejection={}
    rejection['global_constraint']=expect('COMBINED_RULE_CONSTRAINT',lambda:merge(n,[ca,cb],'maintainer','bad_capacity'))
    # Same target, divergent edits from same base; both authors genuinely own d=42.
    cx,ex=create_edit(n,root,'conflict_a',42,'special','HOLD')
    cy,ey=create_edit(n,root,'conflict_b',42,'special','REVIEW')
    rejection['same_rule_conflict']=expect('THREE_WAY_CONFLICT',lambda:merge(n,[cx,cy],'maintainer','bad_conflict'))
    # Branch lacks scope even if it lies about what it saw or tries to expand.
    forged=asdict(replace(E.rules['special:43'],rev=2,action='HOLD'))
    rejection['foreign_object']=expect('OBJECT_SCOPE_DENIED',lambda:stage(n,'conflict_a','author:conflict_a','v0',{'special:43':forged}))
    broaden=asdict(replace(E.rules['special:42'],rev=2,domains=(42,43),action='HOLD'))
    rejection['scope_expansion']=expect('WRITE_SCOPE_DENIED',lambda:stage(n,'conflict_a','author:conflict_a','v0',{'special:42':broaden}))
    rejection['unauthorized_merge']=expect('MERGE_DENIED',lambda:merge(n,[cx],'author:conflict_a','bad_author'))
    cc,ec=create_edit(n,root,'revoked_branch',99)
    n.execute("UPDATE branch_acl SET active=0 WHERE branch='revoked_branch'")
    rejection['revoked_before_merge']=expect('BRANCH_SCOPE_DENIED',lambda:merge(n,[cc],'maintainer','bad_revoked'))
    assert D.head(n)=='v0' and E.signature(D.load(n,'v0'))==before
    assert n.execute('SELECT COUNT(*) FROM releases').fetchone()[0]==1
    # A valid merge then a divergent older same-object patch must still reject.
    good=merge(n,[cx],'maintainer','new_main');assert D.head(n)=='new_main'
    rejection['stale_overlap']=expect('THREE_WAY_CONFLICT',lambda:merge(n,[cy],'maintainer','bad_stale'))
    assert D.head(n)=='new_main' and n.execute('SELECT COUNT(*) FROM releases').fetchone()[0]==2
    n.close()
    sample=random.Random(20261224).sample(edits,3)
    result={'raw_count':54000,'main_rule_count':900,'independent_branches':300,'separate_editor_processes':300,'rows_per_branch':180,'rules_per_branch':3,'merge_batches':merged,'branch_local_receipts_equal':matched,'main_versions_verified':len(history_names),'all_branches_v0':all(e['base']=='v0' for e in edits),'main_v0_unchanged':True,'export_ms':export_ms,'parallel_edit_ms':edit_ms,'branch_file_bytes_min':min(e['file_bytes'] for e in edits),'branch_file_bytes_max':max(e['file_bytes'] for e in edits),'negative_fixture':{'rejections':rejection,'base_confirmable':confirm(old),'each_alone':[confirm(sa),confirm(sb)],'combined':confirm(combined),'limit':100,'main_unchanged_before_valid_publish':True},'samples':[{'branch':e['bid'],'domain':e['domain'],'visible_rows':e['visible_rows'],'visible_rules':e['visible_rules'],'patch':e['patch']} for e in sample]}
    pathlib.Path(__file__).with_name('branch_results.json').write_text(json.dumps(result,indent=2))
    print(D.j({k:v for k,v in result.items() if k not in ('merge_batches','samples')}),flush=True)
if __name__=='__main__':run()
