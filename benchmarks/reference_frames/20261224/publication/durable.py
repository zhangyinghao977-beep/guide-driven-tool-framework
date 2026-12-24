"""Durable release harness using SQLite WAL and actual child-process crashes.
Synthetic fixed source catalog, single-node storage only; not production auth.
"""
import os,sys,sqlite3,json,hashlib,time,pathlib,subprocess,tempfile,statistics
from dataclasses import asdict
from types import MappingProxyType
from collections import Counter
import engine as E
def j(x):return json.dumps(x,separators=(',',':'),sort_keys=True)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def con(path):
    c=sqlite3.connect(path,isolation_level=None,timeout=30)
    c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA synchronous=FULL')
    return c
def head(c):return c.execute('SELECT release FROM head WHERE id=1').fetchone()[0]
def rule_from(x):
    for k in ('domains','types','sites'):
        if x[k] is not None:x[k]=tuple(x[k])
    return E.Rule(**x)
def rule_text(rs):return j([asdict(rs[k]) for k in sorted(rs)])
def load_sources(c):
    rows={k:(d,t,s,e) for k,d,t,s,e in c.execute('SELECT id,domain,typ,site,evidence FROM raw ORDER BY id')}
    E.init_sources(rows)
    assert E.N==54000 and E.raw_sha()==c.execute('SELECT digest FROM raw_meta').fetchone()[0]
def load(c,name):
    parent,raw_sha,rt=c.execute('SELECT parent,raw_sha,rules FROM releases WHERE id=?',(name,)).fetchone()
    assert raw_sha==E.raw_sha()
    rs={r['id']:rule_from(r) for r in json.loads(rt)}
    rows=c.execute('SELECT rb.domain,b.hash,b.payload FROM release_blocks rb JOIN blocks b ON b.hash=rb.hash WHERE rb.release=? ORDER BY rb.domain',(name,)).fetchall()
    assert len(rows)==E.D and [r[0] for r in rows]==list(range(E.D))
    blocks=[];rev={};summaries=[]
    for d,h,p in rows:
        assert digest(p)==h
        block=tuple(tuple(x) for x in json.loads(p));assert len(block)==E.B
        blocks.append(block);c0=Counter()
        for i,x in enumerate(block,d*E.B):
            rev[x[0]]=rev.get(x[0],0)|(1<<i);c0[x[2]]+=1
        summaries.append(tuple(c0[a] for a in E.ACTIONS))
    return E.Snapshot(name,parent,MappingProxyType(rs),tuple(blocks),MappingProxyType(rev),tuple(summaries))
def crash_if(want,point):
    if want==point:os._exit(77)
def save_snapshot(c,new,old=None,crash=None):
    oldrefs=dict(c.execute('SELECT domain,hash FROM release_blocks WHERE release=?',(old.release,))) if old else {}
    refs=[];count=0
    for d,block in enumerate(new.blocks):
        if old is not None and block is old.blocks[d]:
            h=oldrefs[d]
        else:
            p=j(block);h=digest(p)
            count+=c.execute('INSERT OR IGNORE INTO blocks VALUES(?,?)',(h,p)).rowcount
            assert c.execute('SELECT payload FROM blocks WHERE hash=?',(h,)).fetchone()[0]==p
        refs.append((new.release,d,h))
    crash_if(crash,'after_blocks')
    c.execute('INSERT INTO releases VALUES(?,?,?,?)',(new.release,new.parent,E.raw_sha(),rule_text(new.rules)))
    c.executemany('INSERT INTO release_blocks VALUES(?,?,?)',refs)
    crash_if(crash,'after_refs')
    return count
def init(path):
    c=con(path);c.execute('PRAGMA journal_mode=WAL')
    c.executescript("""
    CREATE TABLE raw(id TEXT PRIMARY KEY, domain INT NOT NULL, typ TEXT NOT NULL, site TEXT NOT NULL, evidence TEXT NOT NULL);
    CREATE TABLE raw_meta(digest TEXT NOT NULL);
    CREATE TABLE blocks(hash TEXT PRIMARY KEY,payload TEXT NOT NULL);
    CREATE TABLE releases(id TEXT PRIMARY KEY,parent TEXT REFERENCES releases(id),raw_sha TEXT NOT NULL,rules TEXT NOT NULL);
    CREATE TABLE release_blocks(release TEXT REFERENCES releases(id),domain INT,hash TEXT REFERENCES blocks(hash),PRIMARY KEY(release,domain));
    CREATE TABLE head(id INT PRIMARY KEY CHECK(id=1),release TEXT REFERENCES releases(id));
    CREATE TABLE receipts(request TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,release TEXT UNIQUE REFERENCES releases(id));
    CREATE TRIGGER immutable_raw_update BEFORE UPDATE ON raw BEGIN SELECT RAISE(ABORT,'immutable raw'); END;
    CREATE TRIGGER immutable_raw_delete BEFORE DELETE ON raw BEGIN SELECT RAISE(ABORT,'immutable raw'); END;
    CREATE TRIGGER immutable_blocks BEFORE UPDATE ON blocks BEGIN SELECT RAISE(ABORT,'immutable block'); END;
    CREATE TRIGGER immutable_releases BEFORE UPDATE ON releases BEGIN SELECT RAISE(ABORT,'immutable release'); END;
    """)
    E.init_sources(E.generate_raw())
    c.execute('BEGIN IMMEDIATE')
    c.executemany('INSERT INTO raw VALUES(?,?,?,?,?)',[(k,*v) for k,v in E.raw.items()])
    c.execute('INSERT INTO raw_meta VALUES(?)',(E.raw_sha(),))
    base=E.full(E.rules,'v0',None);save_snapshot(c,base)
    c.execute("INSERT INTO head VALUES(1,'v0')");c.commit();c.close()
def read_receipt(c,request,fingerprint):
    row=c.execute('SELECT fingerprint,release FROM receipts WHERE request=?',(request,)).fetchone()
    if row:return {'status':'REPLAY' if row[0]==fingerprint else 'KEY_CONFLICT','release':row[1] if row[0]==fingerprint else None}
def worker(path,expected,request,changes,crash=None,barrier=None):
    t=time.perf_counter();c=con(path);fp=digest(j([expected,changes]))
    old_receipt=read_receipt(c,request,fp)
    if old_receipt:return old_receipt
    # Pin an immutable parent inside a read transaction. The publisher computes
    # its candidate outside the write lock, then must recheck the head.
    c.execute('BEGIN')
    if head(c)!=expected:c.rollback();return {'status':'STALE'}
    load_sources(c);old=load(c,expected);c.commit()
    rs=dict(old.rules)
    for k,v in changes.items():
        if v is None:del rs[k]
        else:rs[k]=rule_from(dict(v))
    candidate,n,mode,rebuilt=E.transition(old,rs,request)
    E.oracle(candidate)
    if barrier:
        root=pathlib.Path(barrier)
        (root/(request+'.ready')).write_text('ready')
        deadline=time.monotonic()+30
        while not (root/'go').exists():
            if time.monotonic()>deadline:raise TimeoutError('barrier')
            time.sleep(.005)
    prep_ms=(time.perf_counter()-t)*1000
    t=time.perf_counter()
    c.execute('BEGIN IMMEDIATE')
    race_receipt=read_receipt(c,request,fp)
    if race_receipt:c.rollback();return race_receipt
    if head(c)!=expected:c.rollback();return {'status':'STALE','preparation_ms':prep_ms}
    blocks=save_snapshot(c,candidate,old,crash)
    c.execute('INSERT INTO receipts VALUES(?,?,?)',(request,fp,request))
    c.execute('UPDATE head SET release=? WHERE id=1 AND release=?',(request,expected))
    assert head(c)==request
    crash_if(crash,'after_head')
    c.commit()
    crash_if(crash,'after_commit')
    commit_ms=(time.perf_counter()-t)*1000
    c.close()
    return {'status':'COMMITTED','release':request,'candidates':n,'mode':mode,'new_content_blocks':blocks,'rebuilt_blocks':rebuilt,'prep_ms':prep_ms,'commit_ms':commit_ms}
def change(rid,d,rank=25):
    return {rid:asdict(E.Rule(rid,1,rank,(d,),('B','C'),None,'CONFIRMABLE'))}
def cmd(path,expected,request,changes,crash=None,barrier=None):
    return [sys.executable,__file__,'worker',str(path),expected,request,j(changes),crash or '-',str(barrier or '-')]
def call(path,expected,request,changes,crash=None):
    x=subprocess.run(cmd(path,expected,request,changes,crash),capture_output=True,text=True,timeout=60)
    if crash:assert x.returncode==77,(x.returncode,x.stderr);return {'status':'PROCESS_EXIT','exit_code':x.returncode}
    assert x.returncode==0,x.stderr
    return json.loads(x.stdout)
def recover(path,exp=None,check_all=False):
    t=time.perf_counter();c=con(path);c.execute('BEGIN')
    load_sources(c);name=head(c)
    if exp is not None:assert name==exp
    names=[r[0] for r in c.execute('SELECT id FROM releases ORDER BY rowid')]
    snaps=names if check_all else [name]
    for rid in snaps:
        s=load(c,rid);E.verify(s,E.full(s.rules,rid,s.parent));E.oracle(s)
    counts={k:c.execute(f'SELECT COUNT(*) FROM {k}').fetchone()[0] for k in ('raw','releases','blocks','release_blocks','receipts')}
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not c.execute('PRAGMA foreign_key_check').fetchall()
    c.commit();c.close()
    return {'head':name,'counts':counts,'history_verified':len(snaps),'recover_and_full_verify_ms':(time.perf_counter()-t)*1000,'receipts_per_version':54000}
def run():
    root=pathlib.Path(tempfile.mkdtemp(prefix='durable_run_',dir=pathlib.Path(__file__).parent));path=root/'store.sqlite3'
    init(path);base=recover(path,'v0')
    tests=[]
    # Faults occur inside actual uncommitted SQLite transactions, child exits
    # abruptly: do not call rollback/close in the crashing worker.
    for point in ('after_blocks','after_refs','after_head'):
        request='crash_'+point
        call(path,'v0',request,change(request,42),point)
        r=recover(path,'v0')
        assert r['counts']==base['counts']
        tests.append({'case':point,'outcome':'UNCOMMITTED_ROLLBACK','verified':r})
        print(point,'passed',flush=True)
    # Lost acknowledgement after commit: same operation ID/payload is idempotent.
    changes=change('lost',42)
    call(path,'v0','lost',changes,'after_commit')
    r=recover(path,'lost')
    assert r['counts']['releases']==base['counts']['releases']+1 and r['counts']['receipts']==1
    assert call(path,'v0','lost',changes)=={'status':'REPLAY','release':'lost'}
    assert call(path,'v0','lost',change('lost',43))['status']=='KEY_CONFLICT'
    tests.append({'case':'after_commit','outcome':'COMMITTED_REPLAY_NO_DUPLICATE','verified':r})
    # Two truly separate processes, both prepare against same base and wait
    # at barrier. Only one may publish that base. Repeat on successive heads.
    current='lost';race_rounds=[]
    for i in range(5):
        barrier=root/f'race{i}';barrier.mkdir()
        reqs=[f'race{i}_a',f'race{i}_b']
        ps=[subprocess.Popen(cmd(path,current,req,change(req,(7 if a==0 else 8)+i),barrier=barrier),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for a,req in enumerate(reqs)]
        end=time.monotonic()+45
        while not all((barrier/(req+'.ready')).exists() for req in reqs):
            if any(p.poll() is not None for p in ps) or time.monotonic()>end:
                for p in ps:
                    if p.poll() is None:p.kill()
                raise RuntimeError('race startup failed')
            time.sleep(.01)
        (barrier/'go').touch()
        both=[]
        for p in ps:
            out,err=p.communicate(timeout=45);assert p.returncode==0,err;both.append(json.loads(out))
        assert sorted(z['status'] for z in both)==['COMMITTED','STALE']
        current=next(z['release'] for z in both if z['status']=='COMMITTED')
        r=recover(path,current)
        race_rounds.append({'round':i+1,'writers':both,'head':current,'counts':r['counts']})
        print('race',i+1,'passed',flush=True)
    # Reader starts before a writer's commit and stays in its original view;
    # a new transaction sees the new head. Actual WAL reader/writer test.
    rc=con(path);rc.execute('BEGIN');assert head(rc)==current
    load_sources(rc);old=load(rc,current);old_sig=E.signature(old)
    outcome=call(path,current,'reader_change',change('reader_change',101))
    assert outcome['status']=='COMMITTED'
    assert head(rc)==current and E.signature(load(rc,current))==old_sig
    rc.commit();assert head(rc)=='reader_change';rc.close();current='reader_change'
    r=recover(path,current);tests.append({'case':'pinned_reader','outcome':'OLD_THEN_NEW','verified':r,'writer':outcome})
    # Large scope chooses full rebuild; rollback publishes new immutable head.
    global_rule=E.Rule('all',1,99,None,None,None,'HOLD')
    z=call(path,current,'global',{'all':asdict(global_rule)});assert z['status']=='COMMITTED' and z['mode']=='full'
    r=recover(path,'global');tests.append({'case':'global','writer':z,'verified':r})
    z=call(path,'global','revert_global',{'all':None});assert z['status']=='COMMITTED' and z['mode']=='full'
    r=recover(path,'revert_global',check_all=True)
    # Reverted business projection equals the pre-global version including rule provenance.
    c=con(path);load_sources(c)
    pre=load(c,'reader_change');reverted=load(c,'revert_global')
    assert pre.blocks==reverted.blocks and pre.reverse==reverted.reverse and pre.summaries==reverted.summaries
    assert E.raw_sha()==base_raw_digest(c)
    assert r['counts']['releases']==10 and r['counts']['receipts']==9
    assert len(race_rounds)==5
    # Source immutability is checked at application SQL boundary only.
    try:c.execute("UPDATE raw SET evidence='no' WHERE id=(SELECT MIN(id) FROM raw)")
    except sqlite3.IntegrityError: update_rejected=True
    else:raise AssertionError('raw mutable')
    c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    db_bytes=path.stat().st_size
    c.close()
    tests.append({'case':'revert_global','writer':z,'verified':r})
    out={'source_count':54000,'domain_count':300,'crashes_before_commit':3,'lost_ack_after_commit':1,'race_rounds':race_rounds,'tests':tests,'all_history':r,'raw_update_rejected':update_rejected,'database_bytes_after_checkpoint':db_bytes,'sqlite_version':sqlite3.sqlite_version}
    pathlib.Path(__file__).with_name('durable_results.json').write_text(json.dumps(out,indent=2))
    print(j({k:v for k,v in out.items() if k not in ('tests','race_rounds')}),flush=True)
def base_raw_digest(c):return c.execute('SELECT digest FROM raw_meta').fetchone()[0]
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='worker':
        _,_,path,expected,request,changes,crash,barrier=sys.argv
        print(j(worker(path,expected,request,json.loads(changes),None if crash=='-' else crash,None if barrier=='-' else barrier)),flush=True)
    else:run()
