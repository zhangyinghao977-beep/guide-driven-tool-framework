"""Separate fault-injection experiment: real precheck -> revoke -> execution gate.
Also replay precheck binds after grant narrowing; no real business data.
"""
import argparse, json
from pathlib import Path
from benchmark import create_db, Request, Rule, gate, Builder, verify, oracle

def main():
    p=argparse.ArgumentParser(); p.add_argument('--domains',type=int,default=3000);p.add_argument('--output',default='permission_control.json');a=p.parse_args()
    db,data,setup=create_db(a.domains); rules=[Rule(0,False)]*a.domains
    b=Builder('template')
    old=[]; prepared=0; blocked=0; unsafe_data=0; narrow_wrong=0; narrow_verified=0; examples=[]
    changed=set(range(0,a.domains,20))
    for d in sorted(changed):
        q=Request(d,'amount_by_region',1,'regional')
        status,sig,params=gate(q,rules,set()); assert status=='OK'
        plan=b.build(sig); assert verify(plan,sig)
        old.append((q,plan,params));prepared+=1
    for q,plan,params in old:
        state,sig,newparams=gate(q,rules,changed)
        assert state=='DENIED' and newparams is None
        # In correct branch no SQL call. Unsafe counterfactual is executed on synthetic fixture only.
        blocked+=1
        bad=db.execute(plan.sql,params).fetchall()
        unsafe_data+=bool(bad)
    for d in range(a.domains):
        wide=Request(d,'dual_distinct',1,'analyst'); narrow=Request(d,'dual_distinct',1,'reader')
        _,sig,p=gate(wide,rules,set()); w=b.build(sig)
        _,sig2,p2=gate(narrow,rules,set()); n=b.build(sig2)
        assert w is n and verify(n,sig2)
        correct=('OK',tuple(db.execute(n.sql,p2).fetchall()))
        exp=oracle(narrow,data,rules,set())
        narrow_verified+=correct==exp
        bad=('OK',tuple(db.execute(w.sql,p).fetchall()))
        if bad!=exp:
            narrow_wrong+=1
            if len(examples)<3: examples.append({'domain':d,'cached_old_params':bad,'current_params':exp})
    assert blocked==prepared and narrow_verified==a.domains
    result={'physical_tables':a.domains*3,'rows':sum(len(c)+len(i)+len(n) for c,i,n in data),
            'prechecked_then_revoked':{'prepared':prepared,'blocked_before_sql':blocked,'unsafe_would_return_rows':unsafe_data},
            'same_template_different_current_grants':{'requests':a.domains,'correct_with_current_params':narrow_verified,
               'wrong_with_reused_wider_params':narrow_wrong,'samples':examples}}
    Path(a.output).write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result))
if __name__=='__main__':main()
