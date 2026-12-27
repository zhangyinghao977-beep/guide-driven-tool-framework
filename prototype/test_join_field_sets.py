"""Synthetic A-B / C-B field-use contracts, on the existing Query Tool."""
import copy,json,os,random,sqlite3,time,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from graph_query import Graph,Grant,QueryService,client_order,compiler
import graph_query as query
from knowledge_catalog import load_catalog
from capability_adapters import query_capability
from unified_host import RuntimeRegistry,Publications,UnifiedHost

ROOT=Path(__file__).parent
N=int(os.environ.get("JOIN_FIELD_DOMAINS","3"))
from join_field_example import POLICY,SCENES,GRANT,catalog,request,populate,f,register

def rule(operation,allow=None,require=(),deny=(),table="b"):
    obj={"table":"table."+table,"operation":operation,
         "require":[f(x,table) for x in require],"deny":[f(x,table) for x in deny]}
    if allow is not None: obj["allow"]=[f(x,table) for x in allow]
    return obj

# Independent oracle: manually specified for each cohort, not derived from masks.
LEGAL={"a_only","c_only","intersection_y","exclude_y_x","filter_x","other_scope"}
def expected(name,i):
    if name=="filter_x": return [{"group_key":"Y","value":100+i}]
    if SCENES[name][1]=="x": return [{"group_key":"X1","value":100+i},{"group_key":"X2","value":200+i}]
    return [{"group_key":"Y","value":300+2*i}]

class JoinFieldSets(unittest.TestCase):
    def test_physical_scale(self):
        start=time.perf_counter()
        db=sqlite3.connect(":memory:",cached_statements=0);self.addCleanup(db.close)
        for i in range(N): populate(db,i)
        db.commit()
        self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],3*N)
        db.execute("PRAGMA query_only=ON");trace=[];db.set_trace_callback(trace.append)
        counts={}
        def add(name): counts[name]=counts.get(name,0)+1
        for i in range(N):
            graph=Graph(catalog(i)).seal()
            svc=QueryService(db,graph,{"alice":GRANT},allowed_scenarios={"scenario."+s for s in SCENES})
            def call(name,actor="alice"):
                scene="scenario."+name;r=request(name);order=client_order(name,r,graph,scene)
                return svc.query(name,r,order,actor,scene)
            for name in SCENES:
                before=len(trace);result=call(name)
                if name in LEGAL:
                    self.assertEqual(result["rows"],expected(name,i),(name,i))
                    self.assertEqual(len(trace),before+1)
                else:
                    self.assertEqual(result["status"],"CONSTRAINT_CONFLICT",(name,i,result))
                    self.assertEqual(result["reason"],"REGISTERED_JOIN_FIELD_CONFLICT")
                    self.assertNotIn("rows",result)
                    self.assertEqual(len(trace),before)
                add(name)
            # Business rules do not grant user access to a field.
            svc.grants["restricted"]=Grant(GRANT.fields,GRANT.branches,GRANT.metrics,GRANT.dimensions,frozenset({f("y")}))
            before=len(trace)
            self.assertEqual(call("intersection_y","restricted")["status"],"DENIED")
            self.assertEqual(len(trace),before);add("independent_access_denied")
            # Forge the physically compiled projection after knowledge approval.
            # Existing independent SQL scope inspector must still reject it.
            def alter(plan,g,grant):
                sql,params=compiler(plan,g,grant)
                sql=sql.replace('"b"."y"','"b"."x"')
                return sql,params
            with patch.object(query,"compiler",side_effect=alter):
                before=len(trace)
                self.assertEqual(call("intersection_y")["status"],"DENIED")
                self.assertEqual(svc.audit[-1]["verification_error"],"SQL_SCOPE_MISMATCH")
                self.assertEqual(len(trace),before);add("forged_sql")
        self.assertEqual(set(counts.values()),{N})
        db.set_trace_callback(None)
        print(json.dumps({"physical_tables":3*N,"rows":12*N,"cohorts":counts,
                          "actual_query_statements":len(trace),"elapsed_seconds":round(time.perf_counter()-start,3)}))

    def test_host_publication_and_scope_validation(self):
        rt=RuntimeRegistry();db=register(rt);self.addCleanup(db.close)
        with TemporaryDirectory() as d:
            folder=Path(d)
            catalog_path=folder/"catalog.json"
            catalog_path.write_text(json.dumps(catalog(0)))
            scenes=folder/"scenes";scenes.mkdir()
            def manifest(name):
                return {"scene_id":name,"aliases":[name],"capability":"joinfield.query",
                        "catalog":"catalog.json","release":"join-field-0","guide":"guide.query.main","context":{"scenario":"scenario."+name}}
            for name in LEGAL|{"hard_conflict","join_combined"}:
                (scenes/(name+".json")).write_text(json.dumps(manifest(name)))
            host=UnifiedHost(rt,Publications(scenes,folder,rt),{"alice":frozenset({"joinfield.query"})})
            self.addCleanup(host.requests.close)
            for name in LEGAL:
                q=host.begin("alice",name,name,request(name))
                self.assertEqual(host.execute_request("alice",q)["rows"],expected(name,0))
            trace=[];db.set_trace_callback(trace.append)
            q=host.begin("alice","known-conflict","hard_conflict",request("hard_conflict"))
            result=host.execute_request("alice",q)
            self.assertEqual(result["reason"],"REGISTERED_JOIN_FIELD_CONFLICT")
            self.assertEqual(result["status"],"CONSTRAINT_CONFLICT")
            self.assertEqual(trace,[])
            # Same question ID: replay disposition, not query rows.
            self.assertEqual(host.execute_request("alice",q)["reason"],result["reason"])
            self.assertEqual(trace,[])
            for dim in ("x","y","z"):
                q=host.begin("alice","choice-"+dim,"join_combined",
                    {"metric_term":"金额","dimension_term":dim,"month":"2026-01"})
                before=len(trace);result=host.execute_request("alice",q)
                if dim=="y":
                    self.assertEqual(result["rows"],[{"group_key":"Y","value":300}])
                    self.assertEqual(len(trace),before+1)
                else:
                    self.assertEqual(result["status"],"CONSTRAINT_CONFLICT")
                    self.assertEqual(len(trace),before)
            current=host.publications.fingerprint
            broken=catalog(0)
            broken["objects"]["join.a_optional"]["field_use_rules"][0]["allow"].append("field.b.nonexistent")
            catalog_path.write_text(json.dumps(broken))
            self.assertFalse(host.publications.refresh())
            self.assertEqual(host.publications.fingerprint,current)
            q=host.begin("alice","still-valid","intersection_y",request("intersection_y"))
            self.assertEqual(host.execute_request("alice",q)["rows"],expected("intersection_y",0))

    def test_builtin_expansion_manifest(self):
        rt=RuntimeRegistry();db=register(rt);self.addCleanup(db.close)
        with TemporaryDirectory() as d:
            folder=Path(d)
            manifest=ROOT/"unified_scenes"/"06_join_field.json"
            (folder/manifest.name).write_bytes(manifest.read_bytes())
            host=UnifiedHost(rt,Publications(folder,ROOT,rt),{"alice":frozenset({"joinfield.query"})})
            self.addCleanup(host.requests.close)
            for dim in ("y","x"):
                q=host.begin("alice","demo-"+dim,"示例关联字段统计",
                     {"metric_term":"金额","dimension_term":dim,"month":"2026-01"})
                result=host.execute_request("alice",q)
                if dim=="y": self.assertEqual(result["rows"],[{"group_key":"Y","value":300}])
                else: self.assertEqual(result["reason"],"REGISTERED_JOIN_FIELD_CONFLICT")

    def test_boolean_oracle_and_registration_order(self):
        # Distinct logic-only experiment: ordinary per-rule predicates are an
        # independent reference, rather than the bitmap implementation.
        n=int(os.environ.get("JOIN_FIELD_ORACLE_CASES","128"))
        rng=random.Random(20261227);counts={"allowed":0,"conflict":0}
        fields=("x","y","z")
        for case in range(n):
            chosen=rng.choice(fields)
            bad_slot=rng.randrange(4)
            fault=rng.randrange(3)
            raw=catalog(0)
            for edge in raw["edges"]:
                if edge["from"]=="scenario.intersection_y" and edge["relation"]=="allows_dimension":
                    edge["to"]="dimension."+chosen
            constraints=[]
            for name in ("a_optional","c_optional"):
                for j in range(2):
                    other=tuple(x for x in fields if x!=chosen)
                    allow=None if rng.randrange(4)==0 else (chosen,*tuple(x for x in other if rng.randrange(2)))
                    require=(chosen,) if rng.randrange(2) else ()
                    deny=tuple(x for x in other if rng.randrange(2))
                    # Balanced legal/illegal cohorts, with one independently
                    # chosen fault in the latter. No easy all-negative sample.
                    if case%2 and len(constraints)==bad_slot:
                        if fault==0: allow=tuple(x for x in other if rng.randrange(2))
                        elif fault==1: require=(chosen,rng.choice(other))
                        else: deny=(*deny,chosen)
                    constraints.append((allow,require,deny))
                    if j==0:
                        raw["objects"]["join."+name]["field_use_rules"]=[]
                    raw["objects"]["join."+name]["field_use_rules"].append(rule("project",allow,require,deny))
            expected=all((allow is None or chosen in allow) and chosen not in deny
                         and all(required==chosen for required in require)
                         for allow,require,deny in constraints)
            def accepted(data):
                try:
                    Graph(data).seal().requirements("metric.intersection_y","dimension."+chosen,"scenario.intersection_y")
                    return True
                except ValueError as exc:
                    from knowledge_graph import JoinFieldConflict
                    if not isinstance(exc,JoinFieldConflict): raise
                    return False
            self.assertEqual(accepted(raw),expected)
            # Reverse object, edge and local rule registration order; the
            # intersection/union/relative-complement result must not change.
            raw["objects"]=dict(reversed(list(raw["objects"].items())))
            raw["edges"].reverse()
            for name in ("a_optional","c_optional"):
                raw["objects"]["join."+name]["field_use_rules"].reverse()
            self.assertEqual(accepted(raw),expected)
            counts["allowed" if expected else "conflict"]+=1
        self.assertEqual(counts,{"allowed":(n+1)//2,"conflict":n//2})
        print(json.dumps({"logic_only_cases":n,"independent_boolean_oracle":counts,"mismatches":0,"registration_order_mismatches":0}))

    def test_unknown_or_cross_table_rule_rejected(self):
        for fault in (f("unknown"),f("x","a")):
            raw=catalog(0)
            raw["objects"]["join.a_required"]["field_use_rules"][0]["allow"].append(fault)
            with self.assertRaises((ValueError,KeyError)): Graph(raw)

if __name__=="__main__": unittest.main()
