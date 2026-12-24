"""Independent branch worker. Input only projected SQLite file and action.
Does not import main engine, open main SQLite, receive other branch data.
Same OS account is NOT a security sandbox.
"""
import sys,sqlite3,json,pathlib
path=pathlib.Path(sys.argv[1]);typ=sys.argv[2];action=sys.argv[3]
b=sqlite3.connect(path)
bid,base,d=b.execute('SELECT * FROM manifest').fetchone()
rows=b.execute('SELECT id,domain,typ,site,evidence FROM raw ORDER BY id').fetchall()
rs={k:json.loads(p) for k,p in b.execute('SELECT * FROM rules')}
assert len(rows)==180 and {r[1] for r in rows}=={d} and len(rs)==3
assert all(v['domains']==[d] for v in rs.values())
key=f'{typ}:{d}';old=rs[key];new={**old,'rev':old['rev']+1,'action':action}
b.execute('INSERT INTO patch VALUES(?,?)',(key,json.dumps(new,sort_keys=True)));b.commit();b.close()
rs[key]=new
receipts={}
for k,dom,t,s,e in rows:
    cand=[r for r in rs.values() if (r['domains'] is None or dom in r['domains']) and (r['types'] is None or t in r['types']) and (r['sites'] is None or s in r['sites'])]
    w=max(cand,key=lambda r:(r['rank'],r['id']))
    receipts[k]=[w['id'],w['rev'],'WAIT' if e=='unknown' else w['action']]
print(json.dumps({'bid':bid,'base':base,'domain':d,'patch':{key:new},'visible_rows':len(rows),'visible_rules':len(rs),'local_receipts':receipts,'file_bytes':path.stat().st_size}))
