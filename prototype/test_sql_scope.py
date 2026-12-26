"""Regression of the actual query execution guard, using synthetic SQLite only."""
import copy
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import graph_query as m
from framework import MainGuide
from knowledge_catalog import load_catalog
from query_extensions import fixture, load_graph, EXT_GRANTS

ROOT = Path(__file__).parent
REQ = {"metric_term":"借阅笔数","dimension_term":"总计","month":"2026-01"}
COMPOSITE = {"metric_term":"曾催还且归还的借阅笔数","dimension_term":"类别","month":"2026-01"}
COMPILER = m.compiler


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.db=fixture()
        self.addCleanup(self.db.close)
        self.graph=load_graph()
        self.service=m.QueryService(self.db,self.graph,dict(EXT_GRANTS))
        self.selected=[]
        self.db.set_trace_callback(self.selected.append)

    def call(self, req=REQ, actor="north_reader", service=None, graph=None):
        svc=self.service if service is None else service
        g=self.graph if graph is None else graph
        return svc.query("Q",req,m.client_order("Q",req,g),actor)

    def rejected(self, alter, req=REQ, actor="north_reader", service=None, graph=None,
                 disposition="DENIED"):
        svc=self.service if service is None else service
        before=len(self.selected)
        with patch.object(m,"compiler",side_effect=lambda p,g,a: alter(*COMPILER(p,g,a))):
            reply=self.call(req,actor,svc,graph)
        self.assertEqual(reply["status"],disposition)
        self.assertNotIn("rows",reply)
        self.assertIsNone(svc.audit[-1]["sql"])
        self.assertEqual(svc.audit[-1]["verification_error"],"SQL_SCOPE_MISMATCH")
        self.assertEqual(len(self.selected),before)

    def test_actual_sql_scope_and_parameters(self):
        self.assertEqual(self.call()["rows"],[{"value":3}])
        for name,alter in {
            "wrong branch": lambda s,p:(s,["South",p[1]]),
            "widen branch": lambda s,p:(s.replace('IN (?)','IN (?,?)'),["North","South",p[1]]),
            "wrong month": lambda s,p:(s,[p[0],"2026-02"]),
            "missing row constraint": lambda s,p:(s.replace('"l"."branch" IN (?) AND ',''),p[1:]),
            "unregistered field": lambda s,p:(s.replace('COUNT("l"."loan_id")','COUNT("l"."member_id")'),p),
            "unregistered table": lambda s,p:(s.replace('FROM "loans"','FROM "books"'),p),
            "or instead of and": lambda s,p:(s.replace(' AND ',' OR '),p),
            "trailing statement": lambda s,p:(s+'; SELECT 1',p),
            "extra parameter": lambda s,p:(s,[*p,999]),
        }.items():
            with self.subTest(fault=name):
                self.rejected(alter)

    def test_independent_relationship_and_group_scope(self):
        self.assertEqual(self.call(COMPOSITE,"analyst")["rows"],[{"group_key":"Fiction","value":1}])
        for name,alter in {
            "lost join filter": lambda s,p:(s.replace(' AND "b"."active" = ?',''),p[1:]),
            "lost exists filter": lambda s,p:(s.replace(' AND "n"."note_kind" = ?',''),p[:-1]),
            "changed relation key":lambda s,p:(s.replace('"l"."loan_id" = "n"."loan_id"','"l"."book_id" = "n"."loan_id"'),p),
            "changed grouping":lambda s,p:(s.replace('GROUP BY "b"."category"','GROUP BY "l"."branch"'),p),
        }.items():
            with self.subTest(fault=name):
                self.rejected(alter,COMPOSITE,"analyst")

    def test_equivalent_and_reorder_is_accepted_and_compiles_once(self):
        def reordered(plan,graph,grant):
            sql,params=COMPILER(plan,graph,grant)
            sql=sql.replace('"l"."branch" IN (?) AND "l"."month" = ?',
                            '"l"."month" = ? AND "l"."branch" IN (?)')
            return sql,list(reversed(params))
        with patch.object(m,"compiler",side_effect=reordered) as compile_once:
            self.assertEqual(self.call()["rows"],[{"value":3}])
            self.assertEqual(compile_once.call_count,1)

    def test_skip_verify_cannot_bypass_actual_sql_scope(self):
        raw=load_catalog(ROOT/"query_graph_v3.json")
        raw["objects"]["guide.query.execute"]["nodes"]["plan"]["next"]["proposed"]="execute"
        graph=m.Graph(raw)
        svc=m.QueryService(self.db,graph,dict(EXT_GRANTS))
        self.rejected(lambda s,p:('SELECT COUNT(loan_id) AS value FROM loans',[]),
                      service=svc,graph=graph,disposition="GUIDE_EXCEPTION")

    def test_authorization_snapshot_taken_at_check_not_prepare(self):
        grants=dict(EXT_GRANTS)
        svc=m.QueryService(self.db,self.graph,grants)
        qid="before"
        order=m.client_order(qid,REQ,self.graph)
        bindings,finish=svc.bind_query(qid,order,"analyst","scenario.monthly")
        grants.pop("analyst")  # Before Access, even though bindings exist.
        guide=self.graph.build_guide("guide.query.main",bindings)
        before=finish(MainGuide(guide).run(qid,REQ))
        self.assertEqual(before["status"],"DENIED")
        self.assertIsNone(svc.audit[-1]["sql"])
        grants["analyst"]=EXT_GRANTS["analyst"]
        def revoke_after_access(plan_order):
            grants.pop("analyst")
            return m.plan_for(plan_order)
        svc.planner=revoke_after_access
        self.assertEqual(self.call(actor="analyst",service=svc)["rows"],[{"value":5}])
        after=self.call(actor="analyst",service=svc)
        self.assertEqual(after["status"],"DENIED")
        self.assertIsNone(svc.audit[-1]["sql"])
        # A mutable adapter fixture must not mutate the already-checked grant
        # in place; the next operation sees the current narrower field set.
        fields=set(EXT_GRANTS["analyst"].fields)
        grants["analyst"]=replace(EXT_GRANTS["analyst"],fields=fields)
        def narrow_in_place(plan_order):
            fields.remove("field.loans.loan_id")
            return m.plan_for(plan_order)
        svc.planner=narrow_in_place
        self.assertEqual(self.call(actor="analyst",service=svc)["rows"],[{"value":5}])
        self.assertEqual(self.call(actor="analyst",service=svc)["status"],"DENIED")
        self.assertIsNone(svc.audit[-1]["sql"])


class PhysicalScopeScale(unittest.TestCase):
    def test_independent_bound_scope_at_physical_table_scale(self):
        n=int(os.environ.get("GUIDE_SQL_SCOPE_DOMAINS","3"))
        self.assertGreater(n,1)
        source=fixture()
        self.addCleanup(source.close)
        db=sqlite3.connect(":memory:",cached_statements=0)
        self.addCleanup(db.close)
        tables=("books","loans","loan_notes")
        definitions={
            "books":"book_id INTEGER PRIMARY KEY,category TEXT,active INTEGER,title TEXT",
            "loans":"loan_id INTEGER PRIMARY KEY,book_id INTEGER,branch TEXT,month TEXT,status TEXT,returned_at TEXT,member_id TEXT",
            "loan_notes":"note_id INTEGER PRIMARY KEY,loan_id INTEGER,note_kind TEXT",
        }
        records={t:source.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
        for d in range(n):
            for t in tables:
                physical=f"{t}_{d:04}"
                db.execute(f"CREATE TABLE {physical} ({definitions[t]})")
                columns=",".join("?" for _ in records[t][0])
                db.executemany(f"INSERT INTO {physical} VALUES ({columns})",records[t])
        db.commit()
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0],3*n)
        db.execute("PRAGMA query_only=ON")
        raw=load_catalog(ROOT/"query_graph_v3.json")
        counts={key:0 for key in ("north","composite","wrong_branch","cross_domain","missing_branch")}
        seen=[]
        db.set_trace_callback(seen.append)
        for d in range(n):
            data=copy.deepcopy(raw)
            data["release"]=f"scope-domain-{d}"
            for t in tables:
                data["objects"]["table."+t]["physical"]=f"{t}_{d:04}"
            graph=m.Graph(data)
            service=m.QueryService(db,graph,dict(EXT_GRANTS))
            for key,req,actor in (("north",REQ,"north_reader"),("composite",COMPOSITE,"analyst")):
                order=m.client_order(key,req,graph)
                before=len(seen)
                out=service.query(key,req,order,actor)
                expected=[{"value":3}] if key=="north" else [{"group_key":"Fiction","value":1}]
                self.assertEqual(out["rows"],expected,(d,key))
                self.assertEqual(len(seen),before+1)
                counts[key]+=1
            for key,alter in (
                ("wrong_branch",lambda s,p:(s,["South",p[1]])),
                ("cross_domain",lambda s,p:(s.replace(f'"loans_{d:04}"',f'"loans_{(d+1)%n:04}"'),p)),
                ("missing_branch",lambda s,p:(s.replace('"l"."branch" IN (?) AND ',''),p[1:])),
            ):
                order=m.client_order(key,REQ,graph)
                before=len(seen)
                with patch.object(m,"compiler",side_effect=lambda p,g,a: alter(*COMPILER(p,g,a))):
                    out=service.query(key,REQ,order,"north_reader")
                self.assertEqual(out["status"],"DENIED",(d,key))
                self.assertEqual(service.audit[-1]["verification_error"],"SQL_SCOPE_MISMATCH")
                self.assertIsNone(service.audit[-1]["sql"])
                self.assertEqual(len(seen),before,(d,key))
                counts[key]+=1
        self.assertEqual(counts,dict.fromkeys(counts,n))
        print(f"SQL scope: {3*n} actual physical tables, {sum(map(len,records.values()))*n} rows, "
              f"independent cohorts {counts}, actual SQL executions {len(seen)}")


if __name__=="__main__":
    unittest.main()
