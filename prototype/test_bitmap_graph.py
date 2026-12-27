import copy
from knowledge_catalog import load_catalog
import unittest
from pathlib import Path
from dataclasses import replace
from bitmap_graph import UnknownConstraint
from graph_query import Graph, QueryService, prepare, prepare_table_candidates, client_order, inspect
from query_extensions import fixture, EXT_GRANTS

def sym(name):
    return {"symbol":name}
def conjunction(*args):
    return {"op":"and","args":list(args)}
def disjunction(*args):
    return {"op":"or","args":list(args)}
def negate(arg):
    return {"op":"not","arg":arg}

class BitmapGraphTests(unittest.TestCase):
    def setUp(self):
        self.raw=load_catalog(Path(__file__).with_name("query_graph_v3.json"))
        self.graph=Graph(self.raw)
        self.scope=("table.loans","table.books","table.loan_notes")
        self.req={"metric_term":"归还笔数","dimension_term":"总计","month":"2026-01"}

    def test_complete_and_or_not(self):
        idx=self.graph.bitmap
        self.assertEqual(idx.table_candidates(sym("book_id"),self.scope),("table.books","table.loans"))
        self.assertEqual(idx.table_candidates(conjunction(sym("book_id"),sym("category")),self.scope),("table.books",))
        self.assertEqual(idx.table_candidates(disjunction(sym("category"),sym("note_kind")),self.scope),("table.books","table.loan_notes"))
        self.assertEqual(idx.table_candidates(conjunction(sym("book_id"),negate(sym("category"))),self.scope),("table.loans",))

    def test_not_bounded_and_empty_known(self):
        idx=self.graph.bitmap
        self.assertEqual(idx.table_candidates(negate(sym("category")),("table.books",)),())
        self.assertEqual(idx.table_candidates(sym("category"),("table.loans",)),())
        self.assertEqual(idx.table_candidates(negate(sym("category")),("table.loans",)),("table.loans",))

    def test_unknown_never_becomes_universe(self):
        idx=self.graph.bitmap
        for expr in (negate(sym("unknown")),conjunction(sym("category"),sym("unknown")),{"op":"or","args":[]}):
            with self.assertRaises(UnknownConstraint):
                idx.table_candidates(expr,self.scope)
        req={**self.req,"table_constraints":negate(sym("unknown"))}
        self.assertEqual(prepare(req,self.graph)["metric"],())
        self.assertIsNone(client_order("q",req,self.graph))

    def test_reference_release_isolated(self):
        self.raw["objects"]["field.books.book_id"]["symbols"]=["共享编号"]
        self.raw["objects"]["field.loans.book_id"]["symbols"]=["共享编号"]
        self.raw["release"]="new"
        new=Graph(self.raw)
        self.assertEqual(new.bitmap.table_candidates(sym("共享编号"),self.scope),("table.books","table.loans"))
        with self.assertRaises(UnknownConstraint):
            self.graph.bitmap.table_candidates(sym("共享编号"),self.scope)

    def test_prepare_ambiguity_not_hidden(self):
        req={**self.req,"metric_term":"借阅","table_constraints":sym("book_id")}
        options,tables=prepare_table_candidates(req,self.graph)
        self.assertEqual(set(options),{"metric.loan_count","metric.distinct_books"})
        self.assertEqual(tables,("table.loans",))
        self.assertIsNone(client_order("q",req,self.graph))

    def test_join_dependency_not_dropped_by_anchor_filter(self):
        req={**self.req,"dimension_term":"类别","table_constraints":conjunction(sym("book_id"),negate(sym("category")))}
        order=client_order("q",req,self.graph)
        self.assertEqual(prepare_table_candidates(req,self.graph)[1],("table.loans",))
        self.assertEqual(order["requirements"]["table"],["table.books","table.loans"])
        db=fixture()
        try:
            reply=QueryService(db,self.graph,grants=EXT_GRANTS).query("q",req,order,"analyst")
            self.assertEqual(reply["status"],"CONFIRMED")
            self.assertEqual(reply["rows"],[{"group_key":"Fiction","value":1},{"group_key":"Science","value":1}])
        finally:
            db.close()

    def test_two_owners_then_real_query(self):
        m="metric.book_count_from_loans"
        self.raw["objects"][m]={"kind":"metric","operation":"count","aliases":["借阅"]}
        self.raw["edges"] += [
            {"from":m,"relation":"uses_field","to":"field.books.book_id"},
            {"from":m,"relation":"requires_join","to":"join.loan_book"},
            {"from":"scenario.monthly","relation":"allows_metric","to":m}]
        graph=Graph(self.raw)
        req={**self.req,"metric_term":"借阅"}
        self.assertEqual(prepare_table_candidates(req,graph)[1],("table.books","table.loans"))
        self.assertIsNone(client_order("q",req,graph))
        req={**req,"table_constraints":conjunction(sym("book_id"),sym("category"))}
        self.assertEqual(prepare_table_candidates(req,graph),((m,),("table.books",)))
        order=client_order("q",req,graph)
        self.assertEqual(order["metric"],m)
        grants={**EXT_GRANTS,"analyst":replace(EXT_GRANTS["analyst"],metrics=EXT_GRANTS["analyst"].metrics|{m})}
        db=fixture()
        try:
            svc=QueryService(db,graph,grants=grants)
            self.assertEqual(svc.query("q",req,order,"analyst")["status"],"CONFIRMED")
            self.assertEqual(svc.query("q",req,order,"north_reader")["status"],"DENIED")
            self.assertIsNone(svc.audit[-1]["sql"])
        finally:
            db.close()

    def test_inspect_rejects_forged_candidates(self):
        req={**self.req,"table_constraints":sym("category")}
        forged={"metric":("metric.returned_count",),"dimension":("dimension.total",)}
        self.assertIsNone(inspect(req,forged,self.graph))

    def test_conflicting_same_role_table_constraints_yield_empty(self):
        req={**self.req,"table_constraints":conjunction(sym("book_id"),negate(sym("book_id")))}
        self.assertEqual(prepare_table_candidates(req,self.graph),((),()))
        self.assertIsNone(client_order("q",req,self.graph))

class MaskConstraintTests(unittest.TestCase):
    def test_reference_universe_and_order(self):
        from bitmap_graph import MaskConstraints
        root=MaskConstraints.unrestricted(0b1111)
        a=root.conjoin(allow=0b0111,require=0b0010,deny=0b0100)
        b=a.conjoin(allow=0b1010,deny=0b1000)
        self.assertEqual(b.feasible,0b0010)
        self.assertTrue(b.accepts(0b0010))
        self.assertFalse(b.accepts(0))
        self.assertFalse(b.accepts(0b0011))
        self.assertEqual(root.conjoin(allow=0b1010,deny=0b1000)
                         .conjoin(allow=0b0111,require=0b0010,deny=0b0100),b)
        contradiction=b.conjoin(deny=0b0010)
        self.assertEqual(contradiction.feasible,0)
        self.assertFalse(contradiction.accepts(0))

    def test_empty_allow_is_not_omitted(self):
        from bitmap_graph import MaskConstraints
        root=MaskConstraints.unrestricted(0b111)
        self.assertTrue(root.conjoin().accepts(0b010))
        empty=root.conjoin(allow=0)
        self.assertTrue(empty.accepts(0))
        self.assertFalse(empty.accepts(0b010))
        for wrong in (-1,0b1000,True):
            with self.assertRaises(ValueError): root.conjoin(deny=wrong)
            with self.assertRaises(ValueError): root.accepts(wrong)

if __name__=="__main__":
    unittest.main()

