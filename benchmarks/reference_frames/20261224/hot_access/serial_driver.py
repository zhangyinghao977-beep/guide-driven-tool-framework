import benchmark as B
import pathlib,subprocess,json,sys
root=B.ROOT;qs=json.loads((root/'queries.json').read_text())
rows=B.generate()
expected={q['id']:(len(selected),B.digest(selected)) for q in qs for selected in [B.oracle(rows,q)]}
results=[]
for mode in ('hot','sql','hybrid','coded_hot','coded_hybrid'):
    with open(B.DB,'rb') as f:
        while f.read(1024*1024):pass
    cmd=[sys.executable,str(root/'coded_access.py'),mode] if mode.startswith('coded_') else [sys.executable,str(root/'benchmark.py'),'worker',mode]
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    assert p.returncode==0,(mode,p.stderr)
    r=json.loads(p.stdout);r['correct']=sum((x['count'],x['digest'])==expected[x['id']] for x in r['requests'])
    assert r['correct']==len(qs)
    results.append(r);print(B.j({k:v for k,v in r.items() if k!='requests'}),flush=True)
(root/'serial_results.json').write_text(json.dumps({'sources':B.N,'domains':B.D,'queries':len(qs),'workers':int(__import__('os').environ.get('BENCH_WORKERS','8')),'db_bytes':B.DB.stat().st_size,'results':results,'expected':expected},indent=2))
