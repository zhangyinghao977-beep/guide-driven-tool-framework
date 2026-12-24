"""Run an isolated Dec 24 experiment in a fresh temporary directory."""
import argparse, pathlib, shutil, subprocess, sys, tempfile, os
here=pathlib.Path(__file__).resolve().parent
repo=here.parents[2]
experiments={
    'collision':('collision','collision_test.py'),
    'impact':('impact','impact_test.py'),
    'continuous':('continuous','continuous.py'),
    'publication':('publication','durable.py'),
    'branches':('branches','branches.py'),
    'ocr_query':('ocr_query','workflow.py'),
    'hot_access':('hot_access','benchmark.py'),
    'hot_scope_check':('hot_access','test_scope_contract.py'),
}
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('experiment',choices=experiments)
args=p.parse_args()
folder,entry=experiments[args.experiment]
work=pathlib.Path(tempfile.mkdtemp(prefix='guide_driven_'+args.experiment+'_'))
for f in (here/folder).glob('*.py'):shutil.copy2(f,work/f.name)
if folder=='branches':
    for name in ('engine.py','durable.py'):shutil.copy2(here/'publication'/name,work/name)
proto=work/'repo'/'prototype';proto.mkdir(parents=True)
for name in ('graph_query.py','bitmap_graph.py','framework.py'):
    shutil.copy2(repo/'prototype'/name,proto/name)
env={**os.environ,'PYTHONHASHSEED':'0'}
print(f'Output directory: {work}',flush=True)
subprocess.run([sys.executable,str(work/entry)],cwd=work,env=env,check=True)
if args.experiment=='hot_access':
    subprocess.run([sys.executable,str(work/'coded_driver.py')],cwd=work,env=env,check=True)
    subprocess.run([sys.executable,str(work/'serial_driver.py')],cwd=work,env={**env,'BENCH_WORKERS':'1'},check=True)
