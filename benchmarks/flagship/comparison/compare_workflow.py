"""Substitute only the workflow runner, not business logic/Host/permissions.
Same 9,000 physical SQLite tables, identical structured requests; no LLM.
"""
import argparse, copy, json, os, resource, sqlite3, sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict
from unittest.mock import patch
from collections import Counter
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(Path(os.environ.get('GUIDE_REPO',str(ROOT.parents[2]))).resolve()/'prototype'))
from test_expense_recon import build, run, ACTOR
from expense_recon_example import populate,request
from framework import Step,Receipt,MainGuide
import unified_host

class State(TypedDict):
    context:dict
    trace:list
    target:str

class LangGraphGuide:
    # Test adapter: same declared nodes/mappings, with the real LangGraph runtime
    # replacing only the MainGuide transition loop. Contracts remain ours.
    def __init__(self, guide, max_steps=32):
        from langgraph.graph import StateGraph,START,END
        self.guide=guide
        graph=StateGraph(State)
        ids={name:"node_"+name for name in guide.nodes}
        def make(name,node):
            def invoke(s):
                context=copy.deepcopy(s['context'])
                try:
                    step=node.run(copy.deepcopy(context))
                    if not isinstance(step,Step) or step.outcome not in node.next:
                        outcome='undefined_outcome'
                    elif {'request','operation_id'} & set(step.updates):
                        outcome='reserved_context_key'
                    else:
                        context.update(copy.deepcopy(dict(step.updates)));outcome=step.outcome
                except Exception as exc:
                    outcome=next((node.on_error[k] for k in type(exc).__mro__ if k in node.on_error),'unhandled_exception')
                finally:
                    if node.finally_run:
                        try:node.finally_run(copy.deepcopy(context))
                        except Exception:outcome='cleanup_failed'
                target=node.next.get(outcome,'__error__')
                return {'context':context,'trace':s['trace']+[(name,outcome)],'target':target}
            return invoke
        for name,node in guide.nodes.items():
            graph.add_node(ids[name],make(name,node))
            graph.add_conditional_edges(ids[name],lambda s:ids.get(s['target'],END),{**{v:v for v in ids.values()},END:END})
        graph.add_edge(START,ids[guide.start])
        self.app=graph.compile()
        self.max_steps=max_steps
    def run(self,operation_id,request):
        out=self.app.invoke({'context':{'request':copy.deepcopy(dict(request)),'operation_id':operation_id},'trace':[],'target':self.guide.start},
                            config={'recursion_limit':self.max_steps+2})
        status,action=self.guide.terminals.get(out['target'],('GUIDE_EXCEPTION','manual_review'))
        return Receipt(operation_id,status,action,tuple(tuple(t) for t in out['trace']))

class LangGraphCachedGuide:
    """Cache compiled topology; bind actual per-request callbacks out of state."""
    apps={}
    def __init__(self, guide,max_steps=32):
        from langgraph.graph import StateGraph,START,END
        from langgraph.runtime import Runtime
        class Context(TypedDict):
            guide: object
        self.guide,self.max_steps=guide,max_steps
        key=(guide.start,tuple(sorted(guide.nodes)))
        if key not in self.apps:
            graph=StateGraph(State,context_schema=Context)
            ids={name:"node_"+name for name in guide.nodes}
            def make(name):
                def invoke(s:State,runtime:Runtime[Context]):
                    node=runtime.context['guide'].nodes[name]
                    context=copy.deepcopy(s['context'])
                    try:
                        step=node.run(copy.deepcopy(context))
                        if not isinstance(step,Step) or step.outcome not in node.next:
                            outcome='undefined_outcome'
                        elif {'request','operation_id'} & set(step.updates):
                            outcome='reserved_context_key'
                        else:
                            context.update(copy.deepcopy(dict(step.updates)));outcome=step.outcome
                    except Exception as exc:
                        outcome=next((node.on_error[k] for k in type(exc).__mro__ if k in node.on_error),'unhandled_exception')
                    finally:
                        if node.finally_run:
                            try:node.finally_run(copy.deepcopy(context))
                            except Exception:outcome='cleanup_failed'
                    return {'context':context,'trace':s['trace']+[(name,outcome)],'target':node.next.get(outcome,'__error__')}
                return invoke
            for name in guide.nodes:
                graph.add_node(ids[name],make(name))
                graph.add_conditional_edges(ids[name],lambda s:ids.get(s['target'],END),{**{v:v for v in ids.values()},END:END})
            graph.add_edge(START,ids[guide.start])
            self.apps[key]=graph.compile()
        self.app=self.apps[key]
    def run(self,operation_id,request):
        out=self.app.invoke({'context':{'request':copy.deepcopy(dict(request)),'operation_id':operation_id},'trace':[],'target':self.guide.start},
                            config={'recursion_limit':self.max_steps+2},context={'guide':self.guide})
        status,action=self.guide.terminals.get(out['target'],('GUIDE_EXCEPTION','manual_review'))
        return Receipt(operation_id,status,action,tuple(tuple(t) for t in out['trace']))

def compare(arm,n):
    start=time.perf_counter()
    runner={'native':MainGuide,'langgraph':LangGraphGuide,'langgraph_cached':LangGraphCachedGuide}[arm]
    if arm!='native':
        # Prevent telemetry; local graph only, no connected services.
        os.environ['LANGSMITH_TRACING']='false'
        import langgraph.graph
    imported=time.perf_counter()
    db=sqlite3.connect(':memory:',cached_statements=0)
    rows=sum(populate(db,i) for i in range(n));db.commit()
    assert db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]==3*n
    db.execute("PRAGMA query_only=ON");trace=[];db.set_trace_callback(trace.append)
    prepared=time.perf_counter();counts=Counter();expected_counts=Counter();errors=[];execution_time=0
    with patch.object(unified_host,'MainGuide',runner),TemporaryDirectory() as d:
        for i in range(n):
            host=build(db,Path(d),i)
            try:
                cohorts=(
                    ("a_jan",request("A","reconcile",amount=159+2*i),ACTOR,"CONFIRMED",159+2*i,None),
                    ("a_feb",request("A","reconcile","2026-02",98+2*i),ACTOR,"CONFIRMED",98+2*i,None),
                    ("month_mismatch",request("A","reconcile","2026-02",159+2*i),ACTOR,"NEEDS_REVIEW",98+2*i,"TOTAL_MISMATCH"),
                    ("b_summary",request("B","summary",amount=890+2*i),ACTOR,"CONFIRMED",890+2*i,None),
                    ("a_summary",request("A","summary",amount=559+2*i),"a_reader","CONFIRMED",559+2*i,None),
                    ("wrong_tuple",request("B","reconcile"),ACTOR,"DENIED",None,"SCOPE_DENIED"),
                    ("wrong_material",dict(request("A","reconcile"),material=request("B","summary")["material"]),ACTOR,"DENIED",None,"MATERIAL_SCOPE_MISMATCH"),
                    ("bad_ocr",dict(request("A","reconcile"),material={**request("A","reconcile")["material"],"confidence":float("nan")}),ACTOR,"NEEDS_REVIEW",None,"REVIEW_EXTRACTED_MATERIAL"),
                    ("jargon_conflict",{"term":"有效金额"},ACTOR,"NEEDS_CLARIFICATION",None,"SCOPED_JARGON_CONFLICT"),
                    ("unknown_jargon",request("A","reconcile",term="黑话未知"),ACTOR,"NEEDS_CLARIFICATION",None,"UNKNOWN_SCOPED_TERM"),
                    ("amount_mismatch",request("A","reconcile",amount=999999),ACTOR,"NEEDS_REVIEW",159+2*i,"TOTAL_MISMATCH"),
                    ("direct_child_denied",{"metric_term":"有附件及审核的过账金额","dimension_term":"总计","month":"2026-01"},ACTOR,"NOT_AVAILABLE",None,None),
                )
                name,payload,actor,status,total,reason=cohorts[i%len(cohorts)]
                alias="expense_a_reconcile" if name=="direct_child_denied" else "多公司发票核对"
                expected_counts[name]+=1;before=len(trace)
                t=time.perf_counter()
                q,out=run(host,name,payload,actor,alias)
                execution_time+=time.perf_counter()-t
                good=(out["question_id"]==q and out["status"]==status and out.get("observed_total")==total and out.get("reason")==reason and len(trace)-before==int(total is not None)
                    and all(a['question_id']==q for a in host.audit))
                if good:counts[name]+=1
                elif len(errors)<8:errors.append({'domain':i,'name':name,'out':out,'expected':(status,total,reason),'sql':len(trace)-before})
            finally:host.requests.close()
    end=time.perf_counter()
    result={'arm':arm,'physical_tables':3*n,'rows':rows,'independent_requests':n,'expected':dict(expected_counts),'correct':dict(counts),
            'correct_total':sum(counts.values()),'business_selects':len(trace),'errors':errors,
            'import_s':round(imported-start,4),'db_setup_s':round(prepared-imported,4),'whole_test_s':round(end-start,4),
            'request_execution_s':round(execution_time,4),'max_rss_mib':round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2)}
    db.close()
    print(json.dumps(result,ensure_ascii=False))

def resume_demo(n):
    os.environ['LANGSMITH_TRACING']='false'
    from langgraph.graph import StateGraph,START,END
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import interrupt,Command
    class ResumeState(TypedDict):
        original:str
        clarification:str
    graph=StateGraph(ResumeState)
    def wait(s):
        answer=interrupt({'question':s['original']})
        return {'clarification':answer}
    graph.add_node("wait",wait);graph.add_edge(START,"wait");graph.add_edge("wait",END)
    app=graph.compile(checkpointer=InMemorySaver())
    succeeded=0;t=time.perf_counter()
    for i in range(n):
        cfg={'configurable':{'thread_id':f'q-{i}'}}
        before=app.invoke({'original':f'original-{i}','clarification':''},cfg)
        after=app.invoke(Command(resume='new-scope'),cfg)
        if before.get('__interrupt__') and after['original']==f'original-{i}' and after['clarification']=='new-scope':
            succeeded+=1
    print(json.dumps({'native_langgraph_pause_resume':succeeded,'independent_threads':n,'seconds':round(time.perf_counter()-t,4),'storage':'InMemorySaver; no production identity or side effect test'}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('arm',choices=['native','langgraph','langgraph_cached','resume']);p.add_argument('--domains',type=int,default=3000);a=p.parse_args()
    if a.arm=='resume':resume_demo(a.domains)
    else:compare(a.arm,a.domains)
